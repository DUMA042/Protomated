from dataclasses import FrozenInstanceError
from datetime import date, datetime
from decimal import Decimal

import pytest

from billing import (
    BillingRegistry,
    BillingRuleError,
    DiscardConfirmationRequired,
    FlatFeeAlreadyInvoiced,
    ImmutableInvoiceError,
    InvalidDiscardState,
    InvoiceStatus,
    Matter,
    MatterKind,
    Role,
    StaleDiscardPreview,
    TimeEntry,
    UnknownDiscardToken,
    ValidationError,
)

D = Decimal


def entry(
    matter,
    minutes=1,
    role=Role.PARALEGAL,
    description="Reviewed documents",
    worker="Alex",
    on=date(2026, 1, 5),
):
    return TimeEntry(worker, role, matter, on, minutes, description)


def hourly(**kwargs):
    name = kwargs.pop("name", "Matter")
    return Matter(MatterKind.HOURLY, name, **kwargs)


def flat(fee=D("5000"), **kwargs):
    name = kwargs.pop("name", "Matter")
    return Matter(MatterKind.FLAT_FEE, name, flat_fee=fee, **kwargs)


def draft(registry, matter):
    return registry.create_invoice(matter)


def test_time_rounding_is_per_entry():
    matter = hourly(name="Time")
    expected = {
        1: (1, D("0.1")),
        6: (1, D("0.1")),
        7: (2, D("0.2")),
        10: (2, D("0.2")),
        12: (2, D("0.2")),
    }
    for minutes, (blocks, hours) in expected.items():
        work = entry(matter, minutes=minutes)
        assert work.blocks == blocks
        assert work.hours == hours

    registry = BillingRegistry()
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter, minutes=1))
    invoice.add_entry(entry(matter, minutes=1))
    assert invoice.subtotal == D("24.00")


def test_money_rounding_and_discount_reconciliation():
    registry = BillingRegistry()
    matter = hourly(rate_overrides={Role.PARALEGAL: D("120.05")})
    invoice = draft(registry, matter)
    for _ in range(3):
        invoice.add_entry(entry(matter, minutes=1))

    assert [line.amount for line in invoice.line_items] == [
        D("12.01"),
        D("12.01"),
        D("12.01"),
    ]
    assert invoice.subtotal == D("36.03")

    registry = BillingRegistry()
    matter = hourly(rate_overrides={Role.PARALEGAL: D("100.10")})
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter, minutes=1))
    invoice.set_discount(D("50"))
    assert invoice.subtotal == D("10.01")
    assert invoice.discount_amount == D("5.01")
    assert invoice.total == D("5.00")

    registry = BillingRegistry()
    matter = flat(D("0.01"))
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter))
    invoice.set_discount(D("50"))
    invoice.finalize(on=date(2026, 1, 1))
    assert invoice.subtotal == D("0.01")
    assert invoice.discount_amount == D("0.01")
    assert invoice.total == D("0.00")


def test_double_entry_total_rounds_and_sums():
    registry = BillingRegistry()
    matter = hourly(rate_overrides={Role.PARALEGAL: D("121.05")})
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter, minutes=1, role=Role.PARALEGAL))
    invoice.add_entry(entry(matter, minutes=7, role=Role.PARTNER))

    assert [line.amount for line in invoice.line_items] == [
        D("12.11"),
        D("80.00"),
    ]
    assert invoice.subtotal == D("92.11")

    invoice.set_discount(D("5"))
    assert invoice.discount_amount == D("4.61")
    assert invoice.total == D("87.50")

    invoice.finalize(on=date(2026, 1, 1))
    assert invoice.number == "INV-2026-0001"
    assert invoice.total == D("87.50")


def test_minutes_validation():
    matter = hourly()
    with pytest.raises(ValidationError):
        entry(matter, minutes=0)
    with pytest.raises(ValidationError):
        entry(matter, minutes=-1)
    with pytest.raises(ValidationError):
        entry(matter, minutes=1.5)


def test_one_minute_is_valid():
    work = entry(hourly(), minutes=1)
    assert work.blocks == 1
    assert work.hours == D("0.1")


def test_description_validation():
    matter = hourly()
    for bad in (None, "   ", "x" * 201):
        with pytest.raises(ValidationError):
            entry(matter, description=bad)

    valid = entry(matter, description="  " + "x" * 200 + "  ")
    assert valid.description == "x" * 200


def test_role_and_date_validation():
    matter = hourly()
    with pytest.raises(ValidationError):
        TimeEntry("Alex", "Attorney", matter, date(2026, 1, 5), 1, "Work")
    with pytest.raises(ValidationError):
        entry(matter, on=datetime(2026, 1, 5, 9, 0))
    with pytest.raises(ValidationError):
        entry(matter, on=None)


def test_matter_and_name_validation():
    with pytest.raises(ValidationError):
        Matter(MatterKind.HOURLY, "")
    with pytest.raises(ValidationError):
        Matter(MatterKind.HOURLY, "   ")
    assert Matter(MatterKind.HOURLY, "  Named matter  ").name == "Named matter"

    with pytest.raises(ValidationError):
        TimeEntry("   ", Role.PARTNER, hourly(), date(2026, 1, 5), 1, "Work")

    with pytest.raises(ValidationError):
        Matter(MatterKind.FLAT_FEE, "Flat")
    with pytest.raises(ValidationError):
        Matter(MatterKind.FLAT_FEE, "Flat", flat_fee=D("0"))
    with pytest.raises(ValidationError):
        Matter(MatterKind.HOURLY, "Hourly", flat_fee=D("100"))


def test_discount_validation():
    invoice = draft(BillingRegistry(), hourly())
    with pytest.raises(ValidationError):
        invoice.set_discount(D("101"))
    invoice.set_discount(D("0"))
    assert invoice.discount == D("0")
    invoice.set_discount(D("100"))
    assert invoice.discount == D("100")


def test_rate_defaults_and_overrides():
    matter = hourly(name="Rates")
    assert matter.rate_for(Role.PARTNER) == D("400")
    assert matter.rate_for(Role.ASSOCIATE) == D("250")
    assert matter.rate_for(Role.PARALEGAL) == D("120")

    matter = hourly(rate_overrides={Role.PARTNER: D("450")})
    assert matter.rate_for(Role.PARTNER) == D("450")
    assert matter.rate_for(Role.ASSOCIATE) == D("250")
    assert matter.rate_for(Role.PARALEGAL) == D("120")

    with pytest.raises(ValidationError):
        Matter(
            MatterKind.HOURLY,
            "Bad override",
            rate_overrides={Role.PARTNER: D("0")},
        )


def test_invoice_numbering():
    registry = BillingRegistry()
    matter = hourly()
    first = draft(registry, matter)
    first.add_entry(entry(matter))
    first.finalize(on=date(2026, 3, 1))
    second = draft(registry, matter)
    second.add_entry(entry(matter))
    second.finalize(on=date(2026, 4, 1))
    new_year = draft(registry, matter)
    new_year.add_entry(entry(matter))
    new_year.finalize(on=date(2027, 1, 2))

    assert first.number == "INV-2026-0001"
    assert second.number == "INV-2026-0002"
    assert new_year.number == "INV-2027-0001"

    growth = BillingRegistry()
    growth._counters[2026] = 9999
    matter = hourly()
    first = draft(growth, matter)
    first.add_entry(entry(matter))
    first.finalize(on=date(2026, 1, 1))
    second = draft(growth, matter)
    second.add_entry(entry(matter))
    second.finalize(on=date(2026, 1, 2))
    assert first.number == "INV-2026-10000"
    assert second.number == "INV-2026-10001"


def test_failed_flat_fee_finalization_consumes_no_number():
    registry = BillingRegistry()
    matter = flat()
    first = draft(registry, matter)
    first.add_entry(entry(matter))
    first.finalize(on=date(2026, 1, 1))

    second = draft(registry, matter)
    second.add_entry(entry(matter))
    with pytest.raises(FlatFeeAlreadyInvoiced):
        second.finalize(on=date(2026, 1, 2))
    assert second.status is InvoiceStatus.DRAFT

    registry.void(first)
    second.finalize(on=date(2026, 1, 3))
    assert second.number == "INV-2026-0002"


def test_void_consumes_number_and_releases_entry():
    registry = BillingRegistry()
    matter = hourly()
    work = entry(matter)
    first = draft(registry, matter)
    first.add_entry(work)
    first.finalize(on=date(2026, 1, 1))
    registry.void(first)

    second = draft(registry, matter)
    second.add_entry(work)
    second.finalize(on=date(2026, 1, 2))
    assert first.number == "INV-2026-0001"
    assert second.number == "INV-2026-0002"


def test_discarded_draft_consumes_no_number():
    registry = BillingRegistry()
    matter = hourly()
    registry.discard(draft(registry, matter))

    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter))
    invoice.finalize(on=date(2026, 1, 1))
    assert invoice.number == "INV-2026-0001"


def test_one_active_invoice_per_entry():
    registry = BillingRegistry()
    matter = hourly()
    work = entry(matter)
    first = draft(registry, matter)
    second = draft(registry, matter)

    first.add_entry(work)
    assert work.id in registry.claimed_entry_ids
    with pytest.raises(BillingRuleError):
        first.add_entry(work)
    with pytest.raises(BillingRuleError):
        second.add_entry(work)

    first.remove_entry(work)
    assert work.id not in registry.claimed_entry_ids
    second.add_entry(work)

    other_matter = hourly()
    other_entry = entry(other_matter)
    with pytest.raises(BillingRuleError):
        second.add_entry(other_entry)

    second.finalize(on=date(2026, 1, 1))
    registry.void(second)
    assert work.id not in registry.claimed_entry_ids


def test_finalized_invoice_immutability():
    registry = BillingRegistry()
    matter = hourly()
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter, minutes=60, role=Role.PARTNER))
    invoice.finalize(on=date(2026, 1, 1))
    number = invoice.number
    total = invoice.total

    matter.set_rate_override(Role.PARTNER, D("999"))
    assert invoice.total == D("400.00")
    assert invoice.line_items[0].rate == D("400")

    with pytest.raises(ImmutableInvoiceError):
        invoice.add_entry(entry(matter))
    with pytest.raises(ImmutableInvoiceError):
        invoice.remove_entry(invoice.entries[0])
    with pytest.raises(ImmutableInvoiceError):
        invoice.set_discount(D("10"))
    with pytest.raises(ImmutableInvoiceError):
        invoice.finalize(on=date(2026, 1, 2))
    with pytest.raises(InvalidDiscardState):
        registry.discard(invoice)
    with pytest.raises(InvalidDiscardState):
        registry.preview_discard(invoice)

    registry.void(invoice)
    assert invoice.status is InvoiceStatus.VOIDED
    assert invoice.number == number
    assert invoice.total == total
    with pytest.raises(ImmutableInvoiceError):
        invoice.finalize(on=date(2026, 1, 3))
    with pytest.raises(BillingRuleError):
        registry.void(invoice)


def test_invoice_supports_multiple_entries():
    registry = BillingRegistry()
    matter = hourly()
    first = entry(matter, minutes=60, role=Role.PARTNER)
    second = entry(matter, minutes=30, role=Role.ASSOCIATE)

    invoice = draft(registry, matter)
    invoice.add_entry(first)
    invoice.add_entry(second)

    assert invoice.entries == (first, second)
    assert [line.amount for line in invoice.line_items] == [
        D("400.00"),
        D("125.00"),
    ]
    assert invoice.subtotal == D("525.00")

    invoice.finalize(on=date(2026, 1, 1))
    assert invoice.number == "INV-2026-0001"
    assert first.id in registry.claimed_entry_ids
    assert second.id in registry.claimed_entry_ids


def test_finalized_invoice_entries_cannot_be_modified():
    registry = BillingRegistry()
    matter = hourly()
    first = entry(matter, minutes=60, role=Role.PARTNER)
    second = entry(matter, minutes=30, role=Role.ASSOCIATE)
    invoice = draft(registry, matter)
    invoice.add_entry(first)
    invoice.add_entry(second)
    invoice.finalize(on=date(2026, 1, 1))

    entries_before = invoice.entries
    total_before = invoice.total

    with pytest.raises(ImmutableInvoiceError):
        invoice.add_entry(entry(matter))
    with pytest.raises(ImmutableInvoiceError):
        invoice.remove_entry(first)
    with pytest.raises(ImmutableInvoiceError):
        registry.replace_entry(invoice, first, entry(matter))
    with pytest.raises(ImmutableInvoiceError):
        invoice.set_discount(D("10"))
    with pytest.raises(ImmutableInvoiceError):
        invoice.finalize(on=date(2026, 1, 2))
    with pytest.raises(FrozenInstanceError):
        setattr(first, "minutes", 30)

    assert invoice.entries == entries_before
    assert invoice.total == total_before


def test_flat_fee_billing_and_discount():
    registry = BillingRegistry()
    matter = flat(D("5000"))
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter, minutes=60, role=Role.PARTNER))

    assert invoice.subtotal == D("5000")
    assert invoice.line_items[0].hours == D("1")
    assert invoice.line_items[0].rate is None
    assert invoice.line_items[0].amount is None

    invoice.set_discount(D("10"))
    invoice.finalize(on=date(2026, 1, 1))
    assert invoice.subtotal == D("5000")
    assert invoice.discount_amount == D("500")
    assert invoice.total == D("4500")


def test_flat_fee_uniqueness():
    registry = BillingRegistry()
    matter = flat(D("1000"))
    first = draft(registry, matter)
    first.add_entry(entry(matter))
    first.finalize(on=date(2026, 1, 1))

    second = draft(registry, matter)
    second.add_entry(entry(matter))
    with pytest.raises(FlatFeeAlreadyInvoiced):
        second.finalize(on=date(2026, 1, 2))
    assert second.status is InvoiceStatus.DRAFT

    registry.void(first)
    second.finalize(on=date(2026, 1, 3))
    assert second.number == "INV-2026-0002"

    other = BillingRegistry()
    matter_a = flat(D("1000"), name="A")
    matter_b = flat(D("1000"), name="B")
    invoice_a = draft(other, matter_a)
    invoice_a.add_entry(entry(matter_a))
    invoice_b = draft(other, matter_b)
    invoice_b.add_entry(entry(matter_b))
    invoice_a.finalize(on=date(2026, 2, 1))
    invoice_b.finalize(on=date(2026, 2, 1))
    assert invoice_a.number == "INV-2026-0001"
    assert invoice_b.number == "INV-2026-0002"


def test_every_invoice_needs_at_least_one_entry():
    registry = BillingRegistry()
    with pytest.raises(BillingRuleError):
        draft(registry, hourly()).finalize(on=date(2026, 1, 1))
    with pytest.raises(BillingRuleError):
        draft(registry, flat(D("2500"))).finalize(on=date(2026, 1, 1))


def test_discard_protocol():
    registry = BillingRegistry()
    matter = hourly()

    empty = draft(registry, matter)
    registry.discard(empty)
    assert empty.status is InvoiceStatus.DISCARDED
    assert empty not in registry.invoices

    invoice = draft(registry, matter)
    work = entry(matter)
    invoice.add_entry(work)
    with pytest.raises(DiscardConfirmationRequired):
        registry.discard(invoice)
    assert invoice.status is InvoiceStatus.DRAFT
    assert work.id in registry.claimed_entry_ids

    preview = registry.preview_discard(invoice)
    assert preview.entry_count == 1
    registry.commit_discard(preview.token)
    assert invoice.status is InvoiceStatus.DISCARDED
    assert work.id not in registry.claimed_entry_ids
    with pytest.raises(UnknownDiscardToken):
        registry.commit_discard(preview.token)

    stale = draft(registry, matter)
    stale_entry = entry(matter)
    stale.add_entry(stale_entry)
    stale_preview = registry.preview_discard(stale)
    extra = entry(matter)
    stale.add_entry(extra)
    with pytest.raises(StaleDiscardPreview):
        registry.commit_discard(stale_preview.token)
    assert stale.status is InvoiceStatus.DRAFT
    assert extra.id in registry.claimed_entry_ids
    with pytest.raises(UnknownDiscardToken):
        registry.commit_discard(stale_preview.token)

    finished = draft(registry, matter)
    finished.add_entry(work)
    finished.finalize(on=date(2026, 1, 1))
    with pytest.raises(InvalidDiscardState):
        registry.discard(finished)
    with pytest.raises(InvalidDiscardState):
        registry.preview_discard(finished)


def test_replace_draft():
    registry = BillingRegistry()
    matter = hourly()
    replaced = entry(matter, minutes=60, role=Role.PARTNER)
    kept = entry(matter, minutes=12, role=Role.ASSOCIATE)
    old = draft(registry, matter)
    old.add_entry(replaced)
    old.add_entry(kept)
    old.set_discount(D("10"))

    replacement = entry(matter, minutes=30, role=Role.ASSOCIATE)
    new = registry.replace_draft(old, (replacement, kept), D("5"))

    assert old.status is InvoiceStatus.DISCARDED
    assert old not in registry.invoices
    assert new in registry.invoices
    assert new.entries == (replacement, kept)
    assert new.discount == D("5")
    assert new.subtotal == D("175.00")
    assert new.discount_amount == D("8.75")
    assert new.total == D("166.25")
    assert replaced.id not in registry.claimed_entry_ids
    assert kept.id in registry.claimed_entry_ids
    assert replacement.id in registry.claimed_entry_ids

    with pytest.raises(BillingRuleError):
        registry.replace_draft(new, (), None)
    assert new.status is InvoiceStatus.DRAFT
    assert new in registry.invoices


def test_happy_path():
    registry = BillingRegistry()
    matter = hourly()
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter, minutes=60, role=Role.PARTNER))
    invoice.add_entry(entry(matter, minutes=12, role=Role.ASSOCIATE))
    invoice.add_entry(entry(matter, minutes=7, role=Role.PARALEGAL))
    invoice.set_discount(D("10"))
    invoice.finalize(on=date(2026, 6, 1))

    assert invoice.subtotal == D("474.00")
    assert invoice.discount_amount == D("47.40")
    assert invoice.total == D("426.60")
    assert invoice.number == "INV-2026-0001"
    assert all(
        work.id in registry.claimed_entry_ids for work in invoice.entries
    )

    registry.void(invoice)
    assert invoice.status is InvoiceStatus.VOIDED
    assert all(
        work.id not in registry.claimed_entry_ids for work in invoice.entries
    )

    replacement = draft(registry, matter)
    for work in invoice.entries:
        replacement.add_entry(work)
    replacement.set_discount(D("10"))
    replacement.finalize(on=date(2026, 6, 2))

    assert replacement.number == "INV-2026-0002"
    assert replacement.total == D("426.60")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
