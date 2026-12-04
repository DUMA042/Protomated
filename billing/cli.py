"""Terminal-driven interactive flow for the billing module."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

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


def _entry_label(entry):
    return (
        f"{entry.work_date} {entry.worker} {entry.role.value} "
        f"{entry.minutes}m: {entry.description}"
    )


def _invoice_label(invoice):
    number = invoice.number or "draft"
    return f"{number} {invoice.status.value} ({invoice.matter.name or 'matter'})"


def _owner(registry, entry):
    for invoice in registry.invoices:
        if invoice.status in (InvoiceStatus.DRAFT, InvoiceStatus.FINALIZED):
            if any(item.id == entry.id for item in invoice.entries):
                return invoice
    return None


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
        owner = _owner(registry, entry)
        where = "free" if owner is None else f"on {owner.number or 'draft'}"
        output_func(f"  {index}) {_entry_label(entry)} [{where}]")
    output_func("Invoices:")
    if not registry.invoices:
        output_func("  (none)")
    for index, invoice in enumerate(registry.invoices, 1):
        number = invoice.number or "(draft)"
        output_func(
            f"  {index}) {number} {invoice.status.value} "
            f"total={invoice.total} matter={invoice.matter.name or 'Matter'}"
        )


def _create_matter(registry, matters, kind, input_func, output_func):
    name = input_func("Matter name (optional): ").strip()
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


def _create_invoice(registry, matters, input_func, output_func):
    matter = _choose(
        "Matter number: ", matters, _matter_label, input_func, output_func
    )
    registry.create_invoice(matter)
    output_func(f"Created draft invoice #{len(registry.invoices)}.")


def _add_entry(registry, entries, input_func, output_func):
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
    eligible = [
        entry
        for entry in entries
        if entry.matter is invoice.matter
        and entry.id not in registry.claimed_entry_ids
    ]
    if not eligible:
        raise BillingError("No free entries exist for that invoice's matter")
    entry = _choose(
        "Entry number: ",
        eligible,
        _entry_label,
        input_func,
        output_func,
    )
    invoice.add_entry(entry)
    output_func("Added entry to draft invoice.")


def _set_discount(registry, input_func, output_func):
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
    percentage = _ask_optional(
        "Discount percent (blank to clear): ",
        parse_discount,
        input_func,
        output_func,
    )
    invoice.set_discount(percentage)
    output_func("Discount updated.")


def _finalize(registry, input_func, output_func):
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
    on = _ask_optional(
        "Finalization date (YYYY-MM-DD, blank for today): ",
        lambda text: parse_date(text, name="Finalization date"),
        input_func,
        output_func,
    )
    invoice.finalize(on=on)
    output_func(
        f"Finalized {invoice.number}: subtotal={invoice.subtotal} "
        f"discount={invoice.discount_amount} total={invoice.total}"
    )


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
            f"entr{'y' if preview.entry_count == 1 else 'ies'} would be released."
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
            output_func("Discarded draft; entries released.")
        else:
            output_func("Kept draft; nothing changed.")
        return
    registry.discard(invoice)
    output_func("Discarded empty draft.")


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
            "4) Create invoice\n"
            "5) Add entry to invoice\n"
            "6) Set/clear discount\n"
            "7) Finalize invoice\n"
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
                _create_invoice(registry, matters, input_func, output_func)
            elif choice == "5":
                _add_entry(registry, entries, input_func, output_func)
            elif choice == "6":
                _set_discount(registry, input_func, output_func)
            elif choice == "7":
                _finalize(registry, input_func, output_func)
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
