from __future__ import annotations

from decimal import ROUND_HALF_UP
from uuid import uuid4

from .billed_line import BilledLine
from .constants import CENT, D0, HUNDRED
from .errors import BillingRuleError, ImmutableInvoiceError, ValidationError
from .invoice_status import InvoiceStatus
from .matter import Matter
from .matter_kind import MatterKind
from .validators import _percentage


class Invoice:
    def __init__(self, matter, registry):
        if not isinstance(matter, Matter):
            raise ValidationError("An invoice must belong to a matter")
        self._matter, self._registry, self._id = matter, registry, uuid4().hex
        self._entries = []
        self._discount = None
        self._status = InvoiceStatus.DRAFT
        self._number = self._finalized_on = self._lines = None
        self._subtotal = self._discount_amount = self._total = D0

    @property
    def id(self):
        return self._id

    @property
    def matter(self):
        return self._matter

    @property
    def status(self):
        return self._status

    @property
    def number(self):
        return self._number

    @property
    def finalized_on(self):
        return self._finalized_on

    @property
    def discount(self):
        return self._discount

    @property
    def entries(self):
        return tuple(self._entries)

    @property
    # Use frozen lines when finalized, otherwise compute live.
    def line_items(self):
        if self._lines is not None:
            return self._lines
        if self._status is not InvoiceStatus.DRAFT:
            return ()
        return tuple(self._build_line(entry) for entry in self._entries)

    @property
    # Sum rounded hourly lines; flat fee uses the fee.
    def subtotal(self):
        if self._lines is not None:
            return self._subtotal
        if self._status is not InvoiceStatus.DRAFT:
            return D0
        if self._matter.kind is MatterKind.FLAT_FEE:
            return self._matter.flat_fee
        return sum(
            (line.amount for line in self.line_items if line.amount is not None),
            D0,
        )

    @property
    def discount_amount(self):
        if self._lines is not None:
            return self._discount_amount
        if self._status is not InvoiceStatus.DRAFT:
            return D0
        return self._calc_discount(self.subtotal)

    @property
    def total(self):
        if self._lines is not None:
            return self._total
        if self._status is not InvoiceStatus.DRAFT:
            return D0
        return self.subtotal - self.discount_amount

    def add_entry(self, entry):
        return self._registry.add_entry(self, entry)

    def remove_entry(self, entry):
        return self._registry.remove_entry(self, entry)

    def set_discount(self, percentage):
        self._assert_draft()
        self._discount = None if percentage is None else _percentage(percentage)

    def finalize(self, on=None):
        return self._registry.finalize(self, on)

    def void(self):
        return self._registry.void(self)

    def _assert_draft(self):
        if self._status is not InvoiceStatus.DRAFT:
            raise ImmutableInvoiceError(
                f"Invoice is {self._status.value}; only a draft can be changed"
            )

    def _require_finalized(self):
        if self._status is not InvoiceStatus.FINALIZED:
            raise BillingRuleError("Only a finalized invoice can be voided")

    # Apply per-entry time and per-line cent rounding.
    def _build_line(self, entry):
        if self._matter.kind is MatterKind.FLAT_FEE:
            rate = amount = None
        else:
            rate = self._matter.rate_for(entry.role)
            amount = (entry.hours * rate).quantize(CENT, ROUND_HALF_UP)
        return BilledLine(
            entry.id,
            entry.worker,
            entry.role,
            entry.work_date,
            entry.minutes,
            entry.blocks,
            entry.description,
            rate,
            amount,
        )

    # Round the discount from the rounded subtotal.
    def _calc_discount(self, subtotal):
        if self._discount is None:
            return D0
        return (subtotal * self._discount / HUNDRED).quantize(
            CENT, ROUND_HALF_UP
        )

    # Freeze lines, totals, number, and date.
    def _apply_finalization(
        self, number, on, lines, subtotal, discount_amount, total
    ):
        self._entries = tuple(self._entries)
        self._lines = tuple(lines)
        self._subtotal, self._discount_amount, self._total = (
            subtotal,
            discount_amount,
            total,
        )
        self._number, self._finalized_on, self._status = (
            number,
            on,
            InvoiceStatus.FINALIZED,
        )

    def _mark_voided(self):
        self._status = InvoiceStatus.VOIDED

    def _mark_discarded(self):
        self._status = InvoiceStatus.DISCARDED
