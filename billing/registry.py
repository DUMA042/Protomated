from datetime import date
from uuid import uuid4

from .constants import D0
from .discard_preview import DiscardPreview
from .discard_token import DiscardToken
from .errors import (
    BillingRuleError,
    DiscardConfirmationRequired,
    FlatFeeAlreadyInvoiced,
    InvalidDiscardState,
    StaleDiscardPreview,
    UnknownDiscardToken,
    ValidationError,
)
from .invoice import Invoice
from .invoice_status import InvoiceStatus
from .matter import Matter
from .matter_kind import MatterKind
from .time_entry import TimeEntry
from .validators import _date_value


class BillingRegistry:
    def __init__(self):
        self._invoices = []
        self._claims = {}
        self._counters = {}
        self._pending_discards = {}

    @property
    def invoices(self):
        return tuple(self._invoices)

    @property
    def claimed_entry_ids(self):
        """Entries locked by an active draft or finalized invoice."""
        return frozenset(self._claims)

    @property
    def draft_entry_ids(self):
        result = set()
        for invoice in self._invoices:
            if invoice.status is InvoiceStatus.DRAFT:
                result.update(entry.id for entry in invoice.entries)
        return frozenset(result)

    def owner_for(self, entry):
        return self._claims.get(entry.id)

    def create_invoice(self, matter):
        if not isinstance(matter, Matter):
            raise ValidationError("An invoice must belong to a matter")
        invoice = Invoice(matter, self)
        self._invoices.append(invoice)
        return invoice

    # Claim a free entry for this draft.
    def add_entry(self, invoice, entry):
        self._validate_invoice(invoice)
        if not isinstance(entry, TimeEntry):
            raise ValidationError("Only a TimeEntry can be added to an invoice")
        invoice._assert_draft()
        if entry.matter is not invoice.matter:
            raise BillingRuleError(
                "A time entry can only be added to an invoice for its own matter"
            )
        if any(item.id == entry.id for item in invoice._entries):
            raise BillingRuleError("That time entry is already on this invoice")
        owner = self._claims.get(entry.id)
        if owner is not None:
            raise BillingRuleError(
                "That time entry is already on another active invoice"
            )
        self._claims[entry.id] = invoice
        invoice._entries.append(entry)
        return invoice

    # Release an entry from this draft.
    def remove_entry(self, invoice, entry):
        self._validate_invoice(invoice)
        invoice._assert_draft()
        if not isinstance(entry, TimeEntry):
            raise ValidationError(
                "Only a TimeEntry can be removed from an invoice"
            )
        if not any(item.id == entry.id for item in invoice._entries):
            raise BillingRuleError("That time entry is not on this invoice")
        if self._claims.get(entry.id) is invoice:
            del self._claims[entry.id]
        invoice._entries.remove(entry)
        return invoice

    # Replace one draft entry and transfer its claim.
    def replace_entry(self, invoice, old_entry, new_entry):
        """Replace one draft entry in place, transferring the claim."""
        self._validate_invoice(invoice)
        invoice._assert_draft()
        if not isinstance(new_entry, TimeEntry):
            raise ValidationError("A replacement must be a TimeEntry")
        if not any(item.id == old_entry.id for item in invoice._entries):
            raise BillingRuleError("That entry is not on this draft")
        if new_entry.matter is not invoice.matter:
            raise BillingRuleError(
                "A replacement entry must belong to the same matter"
            )
        owner = self._claims.get(new_entry.id)
        if owner is not None:
            raise BillingRuleError(
                "That replacement entry is already on another active invoice"
            )
        if self._claims.get(old_entry.id) is not invoice:
            raise BillingRuleError("That entry is not claimed by this draft")
        del self._claims[old_entry.id]
        invoice._entries.remove(old_entry)
        self._claims[new_entry.id] = invoice
        invoice._entries.append(new_entry)
        return invoice

    # Validate, number, claim, and freeze atomically.
    def finalize(self, invoice, on=None):
        self._validate_invoice(invoice)
        invoice._assert_draft()
        if on is None:
            on = date.today()
        on = _date_value(on, "Finalization date")

        if not invoice._entries:
            raise BillingRuleError(
                "An invoice must have at least one time entry"
            )
        if invoice.matter.kind is MatterKind.FLAT_FEE:
            self._ensure_flat_fee_is_unbilled(invoice)
        for entry in invoice._entries:
            if self._claims.get(entry.id) is not invoice:
                raise BillingRuleError(
                    f"Time entry '{entry.description}' is already billed on "
                    "another invoice"
                )

        lines = tuple(invoice._build_line(entry) for entry in invoice._entries)
        if invoice.matter.kind is MatterKind.FLAT_FEE:
            subtotal = invoice.matter.flat_fee
        else:
            subtotal = sum(
                (line.amount for line in lines if line.amount is not None),
                D0,
            )
        discount_amount = invoice._calc_discount(subtotal)
        total = subtotal - discount_amount
        number = self._next_number(on.year)
        invoice._apply_finalization(
            number, on, lines, subtotal, discount_amount, total
        )
        return invoice

    # Release claims and mark the invoice voided.
    def void(self, invoice):
        self._validate_invoice(invoice)
        invoice._require_finalized()
        self._release_claims(invoice)
        invoice._mark_voided()
        return invoice

    # Save edits as a new draft and transfer claims.
    def replace_draft(self, invoice, entries, discount):
        """Create a new draft with the given entries/discount, replacing old."""
        self._validate_invoice(invoice)
        invoice._assert_draft()
        entries = tuple(entries)
        if not entries:
            raise BillingRuleError(
                "A draft must have at least one time entry"
            )
        for entry in entries:
            if not isinstance(entry, TimeEntry):
                raise ValidationError("A draft entry must be a TimeEntry")
            if entry.matter is not invoice.matter:
                raise BillingRuleError(
                    "A draft entry must belong to the same matter"
                )
            owner = self._claims.get(entry.id)
            if owner is not None and owner is not invoice:
                raise BillingRuleError(
                    "That time entry is already on another active invoice"
                )

        replacement = Invoice(invoice.matter, self)
        self._invoices.append(replacement)
        moved = []
        try:
            for entry in entries:
                if self._claims.get(entry.id) is invoice:
                    del self._claims[entry.id]
                    moved.append(entry.id)
                self._claims[entry.id] = replacement
                replacement._entries.append(entry)
            replacement.set_discount(discount)
        except Exception:
            for entry in replacement._entries:
                if self._claims.get(entry.id) is replacement:
                    del self._claims[entry.id]
            for entry_id in moved:
                self._claims[entry_id] = invoice
            replacement._mark_discarded()
            self._invoices.remove(replacement)
            raise

        self._release_claims(invoice)
        invoice._mark_discarded()
        self._invoices.remove(invoice)
        return replacement

    def discard(self, invoice):
        self._validate_invoice(invoice)
        if invoice._status is not InvoiceStatus.DRAFT:
            raise InvalidDiscardState("Only a draft invoice can be discarded")
        if invoice._entries:
            count = len(invoice._entries)
            noun = "entry" if count == 1 else "entries"
            raise DiscardConfirmationRequired(
                f"This draft has {count} {noun}; call preview_discard() and "
                "then commit_discard() to confirm"
            )
        return self._discard_now(invoice)

    # Preview what a confirmed discard would release.
    def preview_discard(self, invoice):
        self._validate_invoice(invoice)
        if invoice._status is not InvoiceStatus.DRAFT:
            raise InvalidDiscardState("Only a draft invoice can be discarded")
        token = DiscardToken(uuid4().hex)
        fingerprint = (
            invoice.id,
            tuple(entry.id for entry in invoice._entries),
            invoice._discount,
        )
        self._pending_discards[token.id] = (invoice, fingerprint)
        return DiscardPreview(
            token=token, invoice=invoice, entries=tuple(invoice._entries)
        )

    # Confirm a discard with a single-use token.
    def commit_discard(self, token):
        if not isinstance(token, DiscardToken):
            raise UnknownDiscardToken(
                "A discard token from preview_discard() is required"
            )
        pending = self._pending_discards.pop(token.id, None)
        if pending is None:
            raise UnknownDiscardToken("Unknown or already used discard token")
        invoice, fingerprint = pending
        if invoice._status is not InvoiceStatus.DRAFT:
            raise StaleDiscardPreview("The draft changed since it was previewed")
        current = (
            invoice.id,
            tuple(entry.id for entry in invoice._entries),
            invoice._discount,
        )
        if current != fingerprint:
            raise StaleDiscardPreview(
                "The draft changed since it was previewed; preview again"
            )
        return self._discard_now(invoice)

    def _ensure_flat_fee_is_unbilled(self, invoice):
        for other in self._invoices:
            if (
                other is not invoice
                and other.matter is invoice.matter
                and other.status is InvoiceStatus.FINALIZED
            ):
                raise FlatFeeAlreadyInvoiced(
                    "That matter already has a finalized flat-fee invoice; "
                    "void it first"
                )

    def _validate_invoice(self, invoice):
        if not isinstance(invoice, Invoice) or invoice._registry is not self:
            raise BillingRuleError("Invoice does not belong to this registry")

    def _release_claims(self, invoice):
        for entry in invoice._entries:
            if self._claims.get(entry.id) is invoice:
                del self._claims[entry.id]

    def _discard_now(self, invoice):
        self._release_claims(invoice)
        invoice._mark_discarded()
        if invoice in self._invoices:
            self._invoices.remove(invoice)
        return invoice

    # Increment the per-year invoice sequence.
    def _next_number(self, year):
        sequence = self._counters.get(year, 0) + 1
        self._counters[year] = sequence
        return f"INV-{year:04d}-{sequence:04d}"
