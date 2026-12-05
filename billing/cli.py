"""Terminal-driven interactive flow for the billing module."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from .constants import CENT
from .errors import BillingError, ValidationError
from .invoice_status import InvoiceStatus
from .matter import Matter
from .matter_kind import MatterKind
from .registry import BillingRegistry
from .role import Role
from .time_entry import TimeEntry
from .validators import _money, _percentage

_ROLE_ALIASES = {
    "1": Role.PARTNER,
    "partner": Role.PARTNER,
    "2": Role.ASSOCIATE,
    "associate": Role.ASSOCIATE,
    "3": Role.PARALEGAL,
    "paralegal": Role.PARALEGAL,
}
_KIND_ALIASES = {
    "1": MatterKind.HOURLY,
    "hourly": MatterKind.HOURLY,
    "2": MatterKind.FLAT_FEE,
    "flat": MatterKind.FLAT_FEE,
    "flat fee": MatterKind.FLAT_FEE,
    "flat_fee": MatterKind.FLAT_FEE,
}


def parse_decimal(text, name="Amount"):
    value = text.strip()
    if not value:
        raise ValidationError(f"{name} is required")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValidationError(f"{name} must be a number") from exc
    if not number.is_finite():
        raise ValidationError(f"{name} must be a finite number")
    return number


def parse_money(text, name, *, positive=False):
    return _money(parse_decimal(text, name), name, positive=positive)


def parse_discount(text):
    return _percentage(parse_decimal(text, "Discount"))


def parse_minutes(text):
    value = text.strip()
    try:
        minutes = int(value)
    except ValueError as exc:
        raise ValidationError("Minutes must be a whole number") from exc
    if minutes <= 0:
        raise ValidationError("Minutes must be greater than 0")
    return minutes


def parse_date(text, *, name="Date", allow_blank=False, today=None):
    value = text.strip()
    if not value:
        if allow_blank:
            return today or date.today()
        raise ValidationError(f"{name} is required")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(f"{name} must be in YYYY-MM-DD format") from exc


def parse_role(text):
    role = _ROLE_ALIASES.get(text.strip().lower())
    if role is None:
        raise ValidationError(
            "Role must be 1 (Partner), 2 (Associate), or 3 (Paralegal)"
        )
    return role


def parse_matter_kind(text):
    kind = _KIND_ALIASES.get(text.strip().lower())
    if kind is None:
        raise ValidationError("Matter kind must be 1 (hourly) or 2 (flat fee)")
    return kind


def parse_yes_no(text):
    answer = text.strip().lower()
    if answer in {"y", "yes"}:
        return True
    if answer in {"n", "no", ""}:
        return False
    raise ValidationError("Please answer y or n")


def parse_text(text, name):
    value = text.strip()
    if not value:
        raise ValidationError(f"{name} is required")
    return value


def _ask(prompt, parser, input_func, output_func):
    while True:
        try:
            return parser(input_func(prompt))
        except (BillingError, ValueError, InvalidOperation) as exc:
            output_func(f"  Error: {exc}")


def _ask_optional(prompt, parser, input_func, output_func):
    while True:
        text = input_func(prompt)
        if not text.strip():
            return None
        try:
            return parser(text)
        except (BillingError, ValueError, InvalidOperation) as exc:
            output_func(f"  Error: {exc}")


def _ask_default(prompt, parser, default, input_func, output_func):
    while True:
        text = input_func(prompt)
        if not text.strip():
            return default
        try:
            return parser(text)
        except (BillingError, ValueError, InvalidOperation) as exc:
            output_func(f"  Error: {exc}")


def _choose(prompt, items, label, input_func, output_func):
    if not items:
        raise BillingError("Nothing is available to choose from")
    for index, item in enumerate(items, 1):
        output_func(f"  {index}) {label(item)}")

    def parse_index(text):
        value = int(text.strip())
        if not 1 <= value <= len(items):
            raise ValidationError(
                f"Choose a number between 1 and {len(items)}"
            )
        return value

    return items[_ask(prompt, parse_index, input_func, output_func) - 1]


def _matter_label(matter):
    name = matter.name or "Matter"
    if matter.kind is MatterKind.FLAT_FEE:
        detail = f"flat fee {matter.flat_fee}"
    else:
        detail = "hourly"
    return f"{name} ({detail})"


def _entry_row(entry):
    return (
        f"{entry.work_date.year} | {entry.worker} | {entry.role.value} | "
        f"{entry.matter.name or 'Matter'} | {entry.minutes}m"
    )


def _entry_label(entry):
    return f"{_entry_row(entry)}: {entry.description}"


def _invoice_label(invoice):
    matter = invoice.matter.name or "Matter"
    if invoice.status is InvoiceStatus.DRAFT:
        return f"Draft for {matter}"
    return f"{invoice.number} {invoice.status.value} ({matter})"


def _billed_owner(registry, entry):
    owner = registry.owner_for(entry)
    if owner is not None and owner.status is InvoiceStatus.FINALIZED:
        return owner
    return None


def _draft_owner(registry, entry):
    owner = registry.owner_for(entry)
    if owner is not None and owner.status is InvoiceStatus.DRAFT:
        return owner
    return None


def _entry_tag(registry, entry):
    owner = registry.owner_for(entry)
    if owner is None:
        return "free"
    if owner.status is InvoiceStatus.DRAFT:
        return f"draft: {owner.matter.name}"
    if owner.status is InvoiceStatus.FINALIZED:
        return f"billed: {owner.number}"
    return "free"


def _is_free(registry, entry):
    return registry.owner_for(entry) is None


def _usd(value):
    return f"USD {value.quantize(CENT):.2f}"


# Print the full invoice with USD amounts.
def _show_invoice(invoice, output_func):
    if invoice.number:
        output_func(f"{invoice.number} ({invoice.status.value})")
    else:
        output_func("Draft invoice")
    output_func(f"  Matter name: {invoice.matter.name}")
    if invoice.finalized_on is not None:
        output_func(f"  Finalized: {invoice.finalized_on.isoformat()}")
    lines = invoice.line_items
    if not lines:
        output_func("  (no entries)")
    for index, line in enumerate(lines, 1):
        output_func(
            f"  {index}) Worker name: {line.worker} | Role: {line.role.value} | "
            f"Date: {line.work_date.isoformat()} | "
            f"Time: {line.minutes} min ({line.hours:.1f} h) | "
            f"Description: {line.description}"
        )
    discount = (
        "none"
        if invoice.discount is None
        else f"{invoice.discount}% (-{_usd(invoice.discount_amount)})"
    )
    output_func(f"  Subtotal: {_usd(invoice.subtotal)}")
    output_func(f"  Discount: {discount}")
    output_func(f"  Total: {_usd(invoice.total)}")


# Show matters, entries, and full invoices.
def _show_status(registry, matters, entries, output_func):
    output_func("Matters:")
    if not matters:
        output_func("  (none)")
    for index, matter in enumerate(matters, 1):
        output_func(f"  {index}) {_matter_label(matter)}")
    output_func("Entries:")
    if not entries:
        output_func("  (none)")
    for index, entry in enumerate(entries, 1):
        output_func(
            f"  {index}) {_entry_row(entry)} "
            f"[{_entry_tag(registry, entry)}]"
        )
    output_func("Invoices:")
    if not registry.invoices:
        output_func("  (none)")
    for index, invoice in enumerate(registry.invoices, 1):
        output_func(f"\n  Invoice {index}:")
        _show_invoice(invoice, lambda text: output_func(f"  {text}"))


# Collect and validate matter details.
def _create_matter(registry, matters, kind, input_func, output_func):
    name = _ask(
        "Matter name: ",
        lambda text: parse_text(text, "Matter name"),
        input_func,
        output_func,
    )
    flat_fee = None
    if kind is MatterKind.FLAT_FEE:
        flat_fee = _ask(
            "Flat fee (USD): ",
            lambda text: parse_money(text, "Flat fee", positive=True),
            input_func,
            output_func,
        )
    overrides = {}
    output_func("Optional rate overrides (blank keeps the default):")
    for role in Role:
        rate = _ask_optional(
            f"  {role.value} rate: ",
            lambda text, role=role: parse_money(
                text, f"{role.value} rate", positive=True
            ),
            input_func,
            output_func,
        )
        if rate is not None:
            overrides[role] = rate
    matter = Matter(
        kind, flat_fee=flat_fee, rate_overrides=overrides, name=name
    )
    matters.append(matter)
    output_func(f"Created {kind.value} matter #{len(matters)}.")


# Collect and validate time-entry details.
def _record_entry(registry, matters, entries, input_func, output_func):
    matter = _choose(
        "Matter number: ", matters, _matter_label, input_func, output_func
    )
    worker = _ask(
        "Worker name: ",
        lambda text: parse_text(text, "Worker name"),
        input_func,
        output_func,
    )
    role = _ask(
        "Role [1=Partner, 2=Associate, 3=Paralegal]: ",
        parse_role,
        input_func,
        output_func,
    )
    work_date = _ask(
        "Work date (YYYY-MM-DD): ",
        lambda text: parse_date(text, name="Work date"),
        input_func,
        output_func,
    )
    minutes = _ask("Minutes: ", parse_minutes, input_func, output_func)
    description = _ask(
        "Description: ",
        lambda text: parse_text(text, "Description"),
        input_func,
        output_func,
    )
    entries.append(
        TimeEntry(worker, role, matter, work_date, minutes, description)
    )
    output_func(f"Recorded time entry #{len(entries)}.")


# Replace an entry and update its draft if needed.
def _modify_time_entry(registry, entries, input_func, output_func):
    if not entries:
        raise BillingError("No time entries exist; record one with option 3 first")
    for index, item in enumerate(entries, 1):
        output_func(
            f"  {index}) {_entry_label(item)} [{_entry_tag(registry, item)}]"
        )

    def parse_index(text):
        value = int(text.strip())
        if not 1 <= value <= len(entries):
            raise ValidationError(
                f"Choose a number between 1 and {len(entries)}"
            )
        candidate = entries[value - 1]
        if _billed_owner(registry, candidate) is not None:
            raise ValidationError(
                "That entry is billed on a finalized invoice and cannot be "
                "modified"
            )
        return value

    entry = entries[
        _ask("Entry number: ", parse_index, input_func, output_func) - 1
    ]
    owner = _draft_owner(registry, entry)
    if owner is not None:
        output_func(
            f"This entry is used by the draft for {owner.matter.name}. "
            "Modifying it will replace the entry in that draft."
        )
        if not _ask(
            "Continue? [y/N]: ",
            parse_yes_no,
            input_func,
            output_func,
        ):
            output_func("Entry unchanged.")
            return

    worker = _ask_default(
        f"Worker name [{entry.worker}]: ",
        lambda text: parse_text(text, "Worker name"),
        entry.worker,
        input_func,
        output_func,
    )
    role = _ask_default(
        f"Role [1=Partner, 2=Associate, 3=Paralegal] "
        f"[{entry.role.value}]: ",
        parse_role,
        entry.role,
        input_func,
        output_func,
    )
    work_date = _ask_default(
        f"Work date (YYYY-MM-DD) [{entry.work_date.isoformat()}]: ",
        lambda text: parse_date(text, name="Work date"),
        entry.work_date,
        input_func,
        output_func,
    )
    minutes = _ask_default(
        f"Minutes [{entry.minutes}]: ",
        parse_minutes,
        entry.minutes,
        input_func,
        output_func,
    )
    description = _ask_default(
        f"Description [{entry.description}]: ",
        lambda text: parse_text(text, "Description"),
        entry.description,
        input_func,
        output_func,
    )
    replacement = TimeEntry(
        worker, role, entry.matter, work_date, minutes, description
    )
    if owner is not None:
        registry.replace_entry(owner, entry, replacement)
    entries[entries.index(entry)] = replacement
    output_func("Modified time entry; old entry replaced.")


# Show the draft, then finalize it.
def _finalize_draft(registry, input_func, output_func):
    drafts = [
        invoice
        for invoice in registry.invoices
        if invoice.status is InvoiceStatus.DRAFT
    ]
    invoice = _choose(
        "Draft invoice number: ",
        drafts,
        _invoice_label,
        input_func,
        output_func,
    )
    _show_invoice(invoice, output_func)
    on = _ask_optional(
        "Finalization date (YYYY-MM-DD, blank for today): ",
        lambda text: parse_date(text, name="Finalization date"),
        input_func,
        output_func,
    )
    invoice.finalize(on=on)
    output_func(f"Finalized {invoice.number}.")
    _show_invoice(invoice, output_func)


def _parse_entry_numbers(text, count):
    indices = []
    for part in text.replace(" ", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            value = int(part)
        except ValueError as exc:
            raise ValidationError(
                "Entry numbers must be whole numbers"
            ) from exc
        if not 1 <= value <= count:
            raise ValidationError(f"Choose numbers between 1 and {count}")
        if value not in indices:
            indices.append(value)
    if not indices:
        raise ValidationError("Select at least one entry")
    return indices


# Build a draft from selected same-matter entries.
def _create_draft_invoice(registry, entries, input_func, output_func):
    if not entries:
        raise BillingError(
            "No time entries exist; record one with option 3 first"
        )
    for index, entry in enumerate(entries, 1):
        output_func(
            f"  {index}) {_entry_row(entry)} [{_entry_tag(registry, entry)}]"
        )

    def parse_selection(text):
        indices = _parse_entry_numbers(text, len(entries))
        selected = [entries[index - 1] for index in indices]
        for candidate in selected:
            if registry.owner_for(candidate) is not None:
                raise ValidationError(
                    "Only free entries can be selected"
                )
        matters = {candidate.matter for candidate in selected}
        if len(matters) != 1:
            raise ValidationError(
                "All selected entries must belong to the same matter"
            )
        return indices

    indices = _ask(
        "Entry numbers (comma-separated): ",
        parse_selection,
        input_func,
        output_func,
    )
    selected = [entries[index - 1] for index in indices]
    apply_discount = _ask(
        "Apply a discount? [y/N]: ",
        parse_yes_no,
        input_func,
        output_func,
    )
    discount = None
    if apply_discount:
        discount = _ask(
            "Discount percent (0-100): ",
            parse_discount,
            input_func,
            output_func,
        )
    invoice = registry.create_invoice(selected[0].matter)
    for entry in selected:
        invoice.add_entry(entry)
    invoice.set_discount(discount)
    output_func(f"Created draft invoice for {selected[0].matter.name}.")
    _show_invoice(invoice, output_func)


# Stage draft edits and save a replacement draft.
def _modify_draft_invoice(registry, entries, input_func, output_func):
    drafts = [
        invoice
        for invoice in registry.invoices
        if invoice.status is InvoiceStatus.DRAFT
    ]
    invoice = _choose(
        "Draft invoice number: ",
        drafts,
        _invoice_label,
        input_func,
        output_func,
    )
    if not invoice.entries:
        raise BillingError("That draft has no entries to modify")
    _show_invoice(invoice, output_func)

    working_entries = list(invoice.entries)
    working_discount = invoice.discount
    original_entries = {entry.id: entry for entry in invoice.entries}
    replaced_ids = set()

    while True:
        output_func(
            f"\nStaged draft for {invoice.matter.name}: "
            f"{len(working_entries)} entr"
            f"{'y' if len(working_entries) == 1 else 'ies'}, "
            f"discount={working_discount}"
        )
        for index, entry in enumerate(working_entries, 1):
            output_func(f"  {index}) {_entry_label(entry)}")
        output_func(
            "1) Set/change discount\n"
            "2) Remove discount\n"
            "3) Replace an entry\n"
            "4) Add entries\n"
            "5) Remove entries\n"
            "6) Save as new draft\n"
            "0) Cancel"
        )
        choice = input_func("Choose: ").strip()
        if choice == "0":
            output_func("Draft unchanged.")
            return
        if choice == "1":
            working_discount = _ask(
                "Discount percent (0-100): ",
                parse_discount,
                input_func,
                output_func,
            )
        elif choice == "2":
            working_discount = None
            output_func("Discount removed.")
        elif choice == "3":
            if not working_entries:
                output_func("  Error: there is no entry to replace.")
                continue
            target = _choose(
                "Entry number to replace: ",
                working_entries,
                _entry_label,
                input_func,
                output_func,
            )
            worker = _ask_default(
                f"Worker name [{target.worker}]: ",
                lambda text: parse_text(text, "Worker name"),
                target.worker,
                input_func,
                output_func,
            )
            role = _ask_default(
                f"Role [1=Partner, 2=Associate, 3=Paralegal] "
                f"[{target.role.value}]: ",
                parse_role,
                target.role,
                input_func,
                output_func,
            )
            minutes = _ask_default(
                f"Minutes [{target.minutes}]: ",
                parse_minutes,
                target.minutes,
                input_func,
                output_func,
            )
            work_date = _ask_default(
                f"Work date [{target.work_date.isoformat()}]: ",
                lambda text: parse_date(text, name="Work date"),
                target.work_date,
                input_func,
                output_func,
            )
            description = _ask_default(
                f"Description [{target.description}]: ",
                lambda text: parse_text(text, "Description"),
                target.description,
                input_func,
                output_func,
            )
            replacement = TimeEntry(
                worker, role, target.matter, work_date, minutes, description
            )
            working_entries[working_entries.index(target)] = replacement
            if target.id in original_entries:
                replaced_ids.add(target.id)
            output_func("Entry replacement staged.")
        elif choice == "4":
            available = [
                entry
                for entry in entries
                if entry.matter is invoice.matter
                and registry.owner_for(entry) is None
                and entry not in working_entries
            ]
            if not available:
                output_func("  No free entries are available for this matter.")
                continue
            for index, entry in enumerate(available, 1):
                output_func(f"  {index}) {_entry_label(entry)}")
            indices = _ask(
                "Entry numbers to add (comma-separated): ",
                lambda text: _parse_entry_numbers(text, len(available)),
                input_func,
                output_func,
            )
            for index in indices:
                working_entries.append(available[index - 1])
            output_func("Entries added to the staged draft.")
        elif choice == "5":
            if not working_entries:
                output_func("  Error: there are no entries to remove.")
                continue
            for index, entry in enumerate(working_entries, 1):
                output_func(f"  {index}) {_entry_label(entry)}")
            indices = _ask(
                "Entry numbers to remove (comma-separated): ",
                lambda text: _parse_entry_numbers(text, len(working_entries)),
                input_func,
                output_func,
            )
            for index in sorted(indices, reverse=True):
                del working_entries[index - 1]
            output_func("Entries removed from the staged draft.")
        elif choice == "6":
            if not working_entries:
                output_func(
                    "  Error: a draft must keep at least one entry."
                )
                continue
            replacement = registry.replace_draft(
                invoice, tuple(working_entries), working_discount
            )
            for entry_id in replaced_ids:
                old_entry = original_entries[entry_id]
                if old_entry in entries:
                    entries.remove(old_entry)
            for entry in working_entries:
                if entry not in entries:
                    entries.append(entry)
            output_func(f"Saved new draft for {replacement.matter.name}.")
            _show_invoice(replacement, output_func)
            return
        else:
            output_func("  Error: choose 0-6.")


# Void a finalized invoice and release its entries.
def _void(registry, input_func, output_func):
    finalized = [
        invoice
        for invoice in registry.invoices
        if invoice.status is InvoiceStatus.FINALIZED
    ]
    invoice = _choose(
        "Finalized invoice number: ",
        finalized,
        _invoice_label,
        input_func,
        output_func,
    )
    registry.void(invoice)
    output_func(f"Voided {invoice.number}; entries released.")


# Discard a draft with confirmation when it has entries.
def _discard(registry, input_func, output_func):
    drafts = [
        invoice
        for invoice in registry.invoices
        if invoice.status is InvoiceStatus.DRAFT
    ]
    invoice = _choose(
        "Draft invoice number: ",
        drafts,
        _invoice_label,
        input_func,
        output_func,
    )
    if invoice.entries:
        preview = registry.preview_discard(invoice)
        output_func(
            f"Discard preview: {preview.entry_count} "
            f"entr{'y' if preview.entry_count == 1 else 'ies'} in this draft."
        )
        for entry in preview.entries:
            output_func(f"  - {_entry_label(entry)}")
        confirm = _ask(
            "Confirm discard? [y/N]: ",
            parse_yes_no,
            input_func,
            output_func,
        )
        if confirm:
            registry.commit_discard(preview.token)
            output_func("Discarded draft; its entries are free to use again.")
        else:
            output_func("Kept draft; nothing changed.")
        return
    registry.discard(invoice)
    output_func("Discarded empty draft.")


# Run the terminal menu loop.
def run_interactive(input_func=input, output_func=print):
    registry = BillingRegistry()
    matters: list[Matter] = []
    entries: list[TimeEntry] = []
    output_func("Harbor & Finch time and billing (terminal)")
    while True:
        output_func(
            "\n1) Create hourly matter\n"
            "2) Create flat-fee matter\n"
            "3) Record time entry\n"
            "4) Modify time entry\n"
            "5) Create invoice\n"
            "6) Create draft invoice\n"
            "7) Modify draft invoice\n"
            "8) Void invoice\n"
            "9) Discard draft\n"
            "10) Show status\n"
            "0) Exit"
        )
        try:
            choice = input_func("Choose: ").strip()
        except (EOFError, KeyboardInterrupt):
            output_func("\nGoodbye.")
            return
        if choice in {"0", "q", "quit", "exit"}:
            output_func("Goodbye.")
            return
        try:
            if choice == "1":
                _create_matter(
                    registry, matters, MatterKind.HOURLY, input_func, output_func
                )
            elif choice == "2":
                _create_matter(
                    registry, matters, MatterKind.FLAT_FEE, input_func, output_func
                )
            elif choice == "3":
                _record_entry(
                    registry, matters, entries, input_func, output_func
                )
            elif choice == "4":
                _modify_time_entry(registry, entries, input_func, output_func)
            elif choice == "5":
                _finalize_draft(registry, input_func, output_func)
            elif choice == "6":
                _create_draft_invoice(registry, entries, input_func, output_func)
            elif choice == "7":
                _modify_draft_invoice(
                    registry, entries, input_func, output_func
                )
            elif choice == "8":
                _void(registry, input_func, output_func)
            elif choice == "9":
                _discard(registry, input_func, output_func)
            elif choice == "10":
                _show_status(registry, matters, entries, output_func)
            else:
                output_func("  Error: choose a number from the menu.")
        except (BillingError, ValueError) as exc:
            output_func(f"  Error: {exc}")
        except (EOFError, KeyboardInterrupt):
            output_func("\nGoodbye.")
            return
