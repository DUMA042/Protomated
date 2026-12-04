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


# ---------------------------------------------------------------------------
# Time and money
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "minutes,blocks",
    [(1, 1), (6, 1), (7, 2), (10, 2), (12, 2)],
)
def test_time_rounds_up_per_entry(minutes, blocks):
    work = entry(hourly(), minutes=minutes)
    assert work.blocks == blocks
    assert work.hours == D(blocks) / D(10)


def test_two_short_entries_are_rounded_separately():
    registry = BillingRegistry()
    matter = hourly()
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter, minutes=1))
    invoice.add_entry(entry(matter, minutes=1))

    assert invoice.subtotal == D("24.00")
    invoice.finalize(on=date(2026, 5, 1))
    assert invoice.subtotal == D("24.00")


def test_line_amounts_round_half_up_then_subtotal_sums_the_lines():
    matter = hourly(rate_overrides={Role.PARALEGAL: D("120.05")})
    registry = BillingRegistry()
    invoice = draft(registry, matter)
    for _ in range(3):
        invoice.add_entry(entry(matter, minutes=1))

    amounts = [line.amount for line in invoice.line_items]
    assert amounts == [D("12.01"), D("12.01"), D("12.01")]
    assert invoice.subtotal == D("36.03")


def test_discount_is_computed_from_the_rounded_subtotal():
    matter = hourly(rate_overrides={Role.PARALEGAL: D("100.10")})
    registry = BillingRegistry()
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter, minutes=1))
    invoice.set_discount(D("50"))

    assert invoice.subtotal == D("10.01")
    assert invoice.discount_amount == D("5.01")
    assert invoice.total == D("5.00")


def test_discount_half_cent_rounds_up_and_total_reconciles():
    matter = flat(D("0.01"))
    registry = BillingRegistry()
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter))
    invoice.set_discount(D("50"))
    invoice.finalize(on=date(2026, 1, 1))

    assert invoice.subtotal == D("0.01")
    assert invoice.discount_amount == D("0.01")
    assert invoice.total == D("0.00")
    assert invoice.total == invoice.subtotal - invoice.discount_amount


# ---------------------------------------------------------------------------
# Invalid input
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [0, -1, 1.5, 2.0, "10", True, None])
def test_invalid_minutes_are_rejected(bad):
    with pytest.raises(ValidationError):
        entry(hourly(), minutes=bad)


@pytest.mark.parametrize("bad", [None, "", "   ", "x" * 201])
def test_missing_or_too_long_description_is_rejected(bad):
    with pytest.raises(ValidationError):
        entry(hourly(), description=bad)


def test_description_is_trimmed_and_two_hundred_characters_are_allowed():
    description = "  " + "x" * 200 + "  "
    work = entry(hourly(), description=description)
    assert work.description == "x" * 200


@pytest.mark.parametrize("bad", ["Partner", None, "Attorney", 3])
def test_unknown_role_is_rejected(bad):
    with pytest.raises(ValidationError):
        TimeEntry("Alex", bad, hourly(), date(2026, 1, 5), 1, "Work")


@pytest.mark.parametrize(
    "bad",
    [D("-0.01"), D("100.01"), D("NaN"), D("Infinity"), "10"],
)
def test_invalid_discount_is_rejected(bad):
    invoice = draft(BillingRegistry(), hourly())
    with pytest.raises(ValidationError):
        invoice.set_discount(bad)


@pytest.mark.parametrize("good", [D("0"), D("100"), 0, 100])
def test_discount_bounds_are_inclusive(good):
    invoice = draft(BillingRegistry(), hourly())
    invoice.set_discount(good)
    assert invoice.discount == D(good)


@pytest.mark.parametrize("bad", [None, 0, -5, 100.0, D("1.001")])
def test_flat_fee_matter_requires_a_valid_fee(bad):
    with pytest.raises(ValidationError):
        Matter(MatterKind.FLAT_FEE, "Matter", flat_fee=bad)


def test_hourly_matter_must_not_have_a_flat_fee():
    with pytest.raises(ValidationError):
        Matter(MatterKind.HOURLY, "Matter", flat_fee=D("100"))


@pytest.mark.parametrize(
    "bad", [D("0"), D("-1"), D("NaN"), D("Infinity"), D("1.001")]
)
def test_invalid_rate_override_is_rejected(bad):
    with pytest.raises(ValidationError):
        hourly(rate_overrides={Role.PARTNER: bad})


def test_work_date_must_be_a_date_not_a_datetime():
    with pytest.raises(ValidationError):
        entry(hourly(), on=datetime(2026, 1, 5, 9, 0))
    with pytest.raises(ValidationError):
        entry(hourly(), on=None)


def test_worker_name_is_required():
    with pytest.raises(ValidationError):
        TimeEntry("   ", Role.PARTNER, hourly(), date(2026, 1, 5), 1, "Work")


def test_matter_name_is_required_and_trimmed():
    with pytest.raises(ValidationError):
        Matter(MatterKind.HOURLY, "")
    with pytest.raises(ValidationError):
        Matter(MatterKind.HOURLY, "   ")
    assert Matter(MatterKind.HOURLY, "  Named matter  ").name == "Named matter"


# ---------------------------------------------------------------------------
# Rates
# ---------------------------------------------------------------------------


def test_default_rates():
    matter = hourly()
    assert matter.rate_for(Role.PARTNER) == D("400")
    assert matter.rate_for(Role.ASSOCIATE) == D("250")
    assert matter.rate_for(Role.PARALEGAL) == D("120")


def test_override_beats_default_for_its_role_only():
    matter = hourly(rate_overrides={Role.PARTNER: D("450")})
    assert matter.rate_for(Role.PARTNER) == D("450")
    assert matter.rate_for(Role.ASSOCIATE) == D("250")
    assert matter.rate_for(Role.PARALEGAL) == D("120")


# ---------------------------------------------------------------------------
# Invoices and numbers
# ---------------------------------------------------------------------------


def test_invoice_numbers_climb_within_a_year():
    registry = BillingRegistry()
    matter = hourly()
    first = draft(registry, matter)
    first.add_entry(entry(matter))
    first.finalize(on=date(2026, 3, 1))
    second = draft(registry, matter)
    second.add_entry(entry(matter))
    second.finalize(on=date(2026, 4, 1))

    assert first.number == "INV-2026-0001"
    assert second.number == "INV-2026-0002"


def test_counter_restarts_in_a_new_year_and_uses_finalization_year():
    registry = BillingRegistry()
    matter = hourly()

    old = draft(registry, matter)
    old.add_entry(entry(matter))
    old.finalize(on=date(2026, 12, 31))

    new_year = draft(registry, matter)
    new_year.add_entry(entry(matter))
    new_year.finalize(on=date(2027, 1, 2))

    assert old.number == "INV-2026-0001"
    assert new_year.number == "INV-2027-0001"


def test_number_grows_past_9999_without_repeating():
    registry = BillingRegistry()
    registry._counters[2026] = 9999
    matter = hourly()

    first = draft(registry, matter)
    first.add_entry(entry(matter))
    first.finalize(on=date(2026, 1, 1))
    second = draft(registry, matter)
    second.add_entry(entry(matter))
    second.finalize(on=date(2026, 1, 2))

    assert first.number == "INV-2026-10000"
    assert second.number == "INV-2026-10001"


def test_void_consumes_the_number_but_releases_the_entry():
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


def test_discarded_draft_does_not_consume_a_number():
    registry = BillingRegistry()
    matter = hourly()
    registry.discard(draft(registry, matter))

    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter))
    invoice.finalize(on=date(2026, 1, 1))

    assert invoice.number == "INV-2026-0001"


def test_failed_finalization_does_not_consume_a_number():
    registry = BillingRegistry()
    matter = hourly()
    invoice = draft(registry, matter)

    with pytest.raises(BillingRuleError):
        invoice.finalize(on=date(2026, 1, 1))

    invoice.add_entry(entry(matter))
    invoice.finalize(on=date(2026, 1, 1))
    assert invoice.number == "INV-2026-0001"


def test_failed_flat_fee_finalization_does_not_consume_a_number():
    registry = BillingRegistry()
    matter = flat()
    first = draft(registry, matter)
    first.add_entry(entry(matter))
    second = draft(registry, matter)
    second.add_entry(entry(matter))

    first.finalize(on=date(2026, 1, 1))
    with pytest.raises(FlatFeeAlreadyInvoiced):
        second.finalize(on=date(2026, 1, 2))
    registry.void(first)
    second.finalize(on=date(2026, 1, 3))

    assert first.number == "INV-2026-0001"
    assert second.number == "INV-2026-0002"


# ---------------------------------------------------------------------------
# Locking and double billing
# ---------------------------------------------------------------------------


def test_entry_can_only_be_on_one_active_invoice():
    registry = BillingRegistry()
    matter = hourly()
    work = entry(matter)
    first = draft(registry, matter)
    second = draft(registry, matter)

    first.add_entry(work)
    assert work.id in registry.claimed_entry_ids
    with pytest.raises(BillingRuleError):
        second.add_entry(work)
    assert second.entries == ()

    first.finalize(on=date(2026, 1, 1))
    with pytest.raises(BillingRuleError):
        second.add_entry(work)

    registry.void(first)
    assert work.id not in registry.claimed_entry_ids
    second.add_entry(work)
    second.finalize(on=date(2026, 1, 2))
    assert second.number == "INV-2026-0002"


def test_same_entry_cannot_be_added_twice():
    registry = BillingRegistry()
    matter = hourly()
    invoice = draft(registry, matter)
    work = entry(matter)
    invoice.add_entry(work)

    with pytest.raises(BillingRuleError):
        invoice.add_entry(work)


def test_entry_cannot_join_an_invoice_for_another_matter():
    registry = BillingRegistry()
    matter_a = hourly()
    matter_b = hourly()
    work = entry(matter_a)
    invoice_b = draft(registry, matter_b)

    with pytest.raises(BillingRuleError):
        invoice_b.add_entry(work)
    assert work.id not in registry.claimed_entry_ids


def test_removed_entry_can_join_another_invoice():
    registry = BillingRegistry()
    matter = hourly()
    work = entry(matter)
    first = draft(registry, matter)
    second = draft(registry, matter)

    first.add_entry(work)
    first.remove_entry(work)
    second.add_entry(work)
    assert second.entries == (work,)


def test_finalized_invoice_refuses_every_change_except_voiding():
    registry = BillingRegistry()
    matter = hourly()
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter))
    invoice.finalize(on=date(2026, 1, 1))

    number = invoice.number
    total = invoice.total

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


def test_finalized_snapshot_is_immune_to_later_rate_changes():
    registry = BillingRegistry()
    matter = hourly()
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter, minutes=60, role=Role.PARTNER))
    invoice.finalize(on=date(2026, 1, 1))

    matter.set_rate_override(Role.PARTNER, D("999"))

    assert invoice.total == D("400.00")
    assert invoice.line_items[0].rate == D("400")
    assert invoice.line_items[0].amount == D("400.00")

    later = draft(registry, matter)
    later.add_entry(entry(matter, minutes=60, role=Role.PARTNER))
    assert later.subtotal == D("999.00")


def test_second_flat_fee_invoice_is_refused_and_losing_draft_is_untouched():
    registry = BillingRegistry()
    matter = flat()
    first = draft(registry, matter)
    first.add_entry(entry(matter))
    first.finalize(on=date(2026, 1, 1))

    work = entry(matter)
    second = draft(registry, matter)
    second.add_entry(work)

    with pytest.raises(FlatFeeAlreadyInvoiced):
        second.finalize(on=date(2026, 1, 2))

    assert second.status is InvoiceStatus.DRAFT
    assert second.entries == (work,)
    assert work.id in registry.claimed_entry_ids


def test_flat_fee_uniqueness_is_per_matter_not_per_amount():
    registry = BillingRegistry()
    first_matter = flat(D("1000"))
    second_matter = flat(D("1000"))

    first = draft(registry, first_matter)
    first.add_entry(entry(first_matter))
    first.finalize(on=date(2026, 1, 1))
    second = draft(registry, second_matter)
    second.add_entry(entry(second_matter))
    second.finalize(on=date(2026, 1, 1))

    assert first.number == "INV-2026-0001"
    assert second.number == "INV-2026-0002"


# ---------------------------------------------------------------------------
# Flat fee
# ---------------------------------------------------------------------------


def test_flat_fee_bills_the_fee_not_the_hours():
    registry = BillingRegistry()
    matter = flat(D("5000"))
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter, minutes=60, role=Role.PARTNER))

    assert invoice.subtotal == D("5000")
    assert invoice.line_items[0].hours == D("1")
    assert invoice.line_items[0].rate is None
    assert invoice.line_items[0].amount is None

    invoice.finalize(on=date(2026, 1, 1))
    assert invoice.total == D("5000")


def test_flat_fee_discount_applies_to_the_fee():
    registry = BillingRegistry()
    matter = flat(D("5000"))
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter))
    invoice.set_discount(D("10"))
    invoice.finalize(on=date(2026, 1, 1))

    assert invoice.subtotal == D("5000")
    assert invoice.discount_amount == D("500")
    assert invoice.total == D("4500")


def test_flat_fee_invoice_needs_at_least_one_entry():
    registry = BillingRegistry()
    invoice = draft(registry, flat(D("2500")))
    with pytest.raises(BillingRuleError):
        invoice.finalize(on=date(2026, 1, 1))


def test_hourly_invoice_needs_at_least_one_entry():
    registry = BillingRegistry()
    invoice = draft(registry, hourly())
    with pytest.raises(BillingRuleError):
        invoice.finalize(on=date(2026, 1, 1))


# ---------------------------------------------------------------------------
# Drafts and discards
# ---------------------------------------------------------------------------


def test_empty_draft_discards_without_confirmation():
    registry = BillingRegistry()
    invoice = draft(registry, hourly())
    registry.discard(invoice)

    assert invoice.status is InvoiceStatus.DISCARDED
    assert invoice not in registry.invoices


def test_draft_with_entries_requires_confirmation_and_changes_nothing():
    registry = BillingRegistry()
    matter = hourly()
    invoice = draft(registry, matter)
    work = entry(matter)
    invoice.add_entry(work)

    with pytest.raises(DiscardConfirmationRequired):
        registry.discard(invoice)

    assert invoice.status is InvoiceStatus.DRAFT
    assert work.id in registry.claimed_entry_ids
    assert invoice.entries == (work,)


def test_preview_and_commit_release_entries():
    registry = BillingRegistry()
    matter = hourly()
    invoice = draft(registry, matter)
    work = entry(matter)
    invoice.add_entry(work)

    preview = registry.preview_discard(invoice)
    assert preview.entry_count == 1
    assert preview.requires_confirmation is True
    assert invoice.status is InvoiceStatus.DRAFT

    registry.commit_discard(preview.token)
    assert invoice.status is InvoiceStatus.DISCARDED
    assert work.id not in registry.claimed_entry_ids

    replacement = draft(registry, matter)
    replacement.add_entry(work)
    assert replacement.entries == (work,)


def test_stale_preview_is_refused_and_changes_nothing():
    registry = BillingRegistry()
    matter = hourly()
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter))

    preview = registry.preview_discard(invoice)
    extra = entry(matter)
    invoice.add_entry(extra)

    with pytest.raises(StaleDiscardPreview):
        registry.commit_discard(preview.token)

    assert invoice.status is InvoiceStatus.DRAFT
    assert extra in invoice.entries
    assert extra.id in registry.claimed_entry_ids
    with pytest.raises(UnknownDiscardToken):
        registry.commit_discard(preview.token)


def test_discard_token_is_single_use():
    registry = BillingRegistry()
    invoice = draft(registry, hourly())
    preview = registry.preview_discard(invoice)
    registry.commit_discard(preview.token)

    with pytest.raises(UnknownDiscardToken):
        registry.commit_discard(preview.token)


def test_only_drafts_can_be_previewed_or_discarded():
    registry = BillingRegistry()
    matter = flat()
    invoice = draft(registry, matter)
    invoice.add_entry(entry(matter))
    invoice.finalize(on=date(2026, 1, 1))

    with pytest.raises(InvalidDiscardState):
        registry.preview_discard(invoice)
    with pytest.raises(InvalidDiscardState):
        registry.discard(invoice)


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_happy_path_records_bills_finalizes_and_voids():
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

    registry.void(invoice)
    assert invoice.status is InvoiceStatus.VOIDED

    replacement = draft(registry, matter)
    for work in invoice.entries:
        replacement.add_entry(work)
    replacement.set_discount(D("10"))
    replacement.finalize(on=date(2026, 6, 2))

    assert replacement.number == "INV-2026-0002"
    assert replacement.total == D("426.60")

# ---------------------------------------------------------------------------
# Draft replacement
# ---------------------------------------------------------------------------


def test_replace_draft_creates_a_new_draft_and_removes_the_old():
    registry = BillingRegistry()
    matter = hourly()
    original = entry(matter, minutes=60, role=Role.PARTNER)
    old = draft(registry, matter)
    old.add_entry(original)
    old.set_discount(D("10"))

    replacement = entry(matter, minutes=30, role=Role.ASSOCIATE)
    new = registry.replace_draft(old, (replacement,), D("5"))

    assert old.status is InvoiceStatus.DISCARDED
    assert old not in registry.invoices
    assert new in registry.invoices
    assert new.entries == (replacement,)
    assert new.discount == D("5")
    assert new.subtotal == D("125.00")
    assert new.discount_amount == D("6.25")
    assert new.total == D("118.75")
    assert original.id not in registry.claimed_entry_ids
    assert replacement.id in registry.claimed_entry_ids


def test_replace_draft_requires_at_least_one_entry():
    registry = BillingRegistry()
    matter = hourly()
    old = draft(registry, matter)
    old.add_entry(entry(matter))

    with pytest.raises(BillingRuleError):
        registry.replace_draft(old, (), None)

    assert old.status is InvoiceStatus.DRAFT
    assert old in registry.invoices

def test_replace_entry_in_place_transfers_the_claim():
    registry = BillingRegistry()
    matter = hourly()
    original = entry(matter)
    draft = registry.create_invoice(matter)
    draft.add_entry(original)

    replacement = TimeEntry(
        "Dana", Role.PARTNER, matter, date(2026, 1, 5), 60, "Corrected"
    )
    registry.replace_entry(draft, original, replacement)

    assert draft.entries == (replacement,)
    assert original.id not in registry.claimed_entry_ids
    assert replacement.id in registry.claimed_entry_ids
    assert registry.owner_for(replacement) is draft
