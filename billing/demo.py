"""Deterministic, self-checking scripted billing cases for secondmain.py."""

from datetime import date
from decimal import Decimal
from enum import Enum

from .constants import CENT
from .errors import (
    BillingRuleError,
    DiscardConfirmationRequired,
    FlatFeeAlreadyInvoiced,
    ImmutableInvoiceError,
    StaleDiscardPreview,
    ValidationError,
)
from .invoice_status import InvoiceStatus
from .matter import Matter
from .matter_kind import MatterKind
from .registry import BillingRegistry
from .role import Role
from .time_entry import TimeEntry

D = Decimal


def _usd(value):
    return f"USD {value.quantize(CENT):.2f}"


def _pretty(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (tuple, list)):
        if not value:
            return "()"
        noun = "item" if len(value) == 1 else "items"
        return f"<{len(value)} {noun}>"
    return repr(value)


class _CaseRunner:
    def __init__(self, output_func):
        self.output = output_func
        self.failures = []
        self.failed_cases = []
        self.case_count = 0
        self.passed_cases = 0

    def run_case(self, title, func):
        self.case_count += 1
        start = len(self.failures)
        self.output(f"\n=== Case {self.case_count}: {title} ===")
        try:
            func(self)
        except Exception as exc:
            self.failures.append(
                f"case {self.case_count} unexpected {type(exc).__name__}: {exc}"
            )
            self.output(f"  FAIL unexpected {type(exc).__name__}: {exc}")
        if len(self.failures) == start:
            self.passed_cases += 1
        else:
            self.failed_cases.append(self.case_count)

    def check(self, label, actual, expected):
        ok = actual == expected
        self.output(
            f"  {'PASS' if ok else 'FAIL'} {label}: "
            f"{_pretty(actual)} (expected {_pretty(expected)})"
        )
        if not ok:
            self.failures.append(
                f"{label}: got {_pretty(actual)}, expected {_pretty(expected)}"
            )

    def check_raises(self, label, func, exc_type):
        try:
            func()
        except exc_type as exc:
            self.output(f"  PASS {label}: raised {type(exc).__name__}: {exc}")
            return
        except Exception as exc:
            self.output(
                f"  FAIL {label}: raised {type(exc).__name__}, "
                f"expected {exc_type.__name__}"
            )
            self.failures.append(
                f"{label}: raised {type(exc).__name__}, expected {exc_type.__name__}"
            )
            return
        self.output(f"  FAIL {label}: did not raise {exc_type.__name__}")
        self.failures.append(f"{label}: did not raise {exc_type.__name__}")

    def summary(self):
        passed = self.passed_cases
        total = self.case_count
        self.output(f"\n{passed}/{total} cases passed")
        if self.failed_cases:
            self.output(
                "Failed cases: " + ", ".join(map(str, self.failed_cases))
            )
            raise AssertionError(
                f"{len(self.failed_cases)} demo case(s) failed: "
                f"{self.failed_cases}"
            )


def _case_hourly_happy_path(r):
    registry = BillingRegistry()
    matter = Matter(
        MatterKind.HOURLY,
        name="Smith v. Jones",
        rate_overrides={Role.PARTNER: D("450")},
    )
    invoice = registry.create_invoice(matter)
    partner = TimeEntry(
        "Dana", Role.PARTNER, matter, date(2026, 6, 1), 60, "Draft motion"
    )
    associate = TimeEntry(
        "Riley", Role.ASSOCIATE, matter, date(2026, 6, 1), 12, "Research"
    )
    paralegal = TimeEntry(
        "Sam", Role.PARALEGAL, matter, date(2026, 6, 1), 7, "File documents"
    )
    for entry in (partner, associate, paralegal):
        invoice.add_entry(entry)
    invoice.set_discount(D("10"))
    invoice.finalize(on=date(2026, 6, 2))

    r.output(
        f"  {invoice.number}: subtotal={_usd(invoice.subtotal)} "
        f"discount={_usd(invoice.discount_amount)} total={_usd(invoice.total)}"
    )
    r.check("Partner blocks", partner.blocks, 10)
    r.check("Associate blocks", associate.blocks, 2)
    r.check("Paralegal blocks", paralegal.blocks, 2)
    r.check("subtotal", invoice.subtotal, D("524.00"))
    r.check("discount", invoice.discount_amount, D("52.40"))
    r.check("total", invoice.total, D("471.60"))
    r.check("number", invoice.number, "INV-2026-0001")


def _case_time_rounding(r):
    matter = Matter(MatterKind.HOURLY, "Hourly matter")
    expected = {
        1: (1, D("0.1")),
        6: (1, D("0.1")),
        7: (2, D("0.2")),
        10: (2, D("0.2")),
        12: (2, D("0.2")),
    }
    for minutes, (blocks, hours) in expected.items():
        entry = TimeEntry(
            "Dana", Role.PARALEGAL, matter, date(2026, 1, 1), minutes, "Work"
        )
        r.check(f"{minutes} min blocks", entry.blocks, blocks)
        r.check(f"{minutes} min hours", entry.hours, hours)

    registry = BillingRegistry()
    short_matter = Matter(MatterKind.HOURLY, "Hourly matter")
    invoice = registry.create_invoice(short_matter)
    invoice.add_entry(
        TimeEntry("Dana", Role.PARALEGAL, short_matter, date(2026, 1, 1), 1, "Call")
    )
    invoice.add_entry(
        TimeEntry("Dana", Role.PARALEGAL, short_matter, date(2026, 1, 1), 1, "Call")
    )
    invoice.finalize(on=date(2026, 1, 2))
    r.check("two 1-minute entries subtotal", invoice.subtotal, D("24.00"))


def _case_money_rounding(r):
    registry = BillingRegistry()
    matter = Matter(
        MatterKind.HOURLY,
        "Money matter",
        rate_overrides={Role.PARALEGAL: D("120.05")},
    )
    invoice = registry.create_invoice(matter)
    for _ in range(3):
        invoice.add_entry(
            TimeEntry(
                "Sam", Role.PARALEGAL, matter, date(2026, 1, 1), 1, "Filing"
            )
        )
    for line in invoice.line_items:
        r.check("line rounds half up", line.amount, D("12.01"))
    r.check("subtotal sums rounded lines", invoice.subtotal, D("36.03"))

    small_registry = BillingRegistry()
    small_matter = Matter(MatterKind.FLAT_FEE, "Small flat", flat_fee=D("0.01"))
    small_invoice = small_registry.create_invoice(small_matter)
    small_invoice.add_entry(
        TimeEntry(
            "Sam", Role.PARALEGAL, small_matter, date(2026, 1, 1), 1, "Call"
        )
    )
    small_invoice.set_discount(D("50"))
    small_invoice.finalize(on=date(2026, 1, 1))
    r.check("half-cent discount", small_invoice.discount_amount, D("0.01"))
    r.check("half-cent total", small_invoice.total, D("0.00"))


def _case_flat_fee(r):
    registry = BillingRegistry()
    matter = Matter(
        MatterKind.FLAT_FEE, flat_fee=D("3000"), name="Estate plan"
    )
    invoice = registry.create_invoice(matter)
    invoice.add_entry(
        TimeEntry(
            "Dana", Role.PARTNER, matter, date(2026, 6, 3), 30, "Client meeting"
        )
    )
    line = invoice.line_items[0]
    r.check("flat line hours", line.hours, D("0.5"))
    r.check("flat line rate", line.rate, None)
    r.check("flat line amount", line.amount, None)
    invoice.set_discount(D("10"))
    invoice.finalize(on=date(2026, 6, 4))
    r.check("flat subtotal", invoice.subtotal, D("3000"))
    r.check("flat discount", invoice.discount_amount, D("300"))
    r.check("flat total", invoice.total, D("2700.00"))
    r.check("flat number", invoice.number, "INV-2026-0001")

    second_matter = Matter(
        MatterKind.FLAT_FEE, flat_fee=D("2500"), name="Second flat"
    )
    second_invoice = registry.create_invoice(second_matter)
    second_invoice.add_entry(
        TimeEntry(
            "Dana", Role.PARTNER, second_matter, date(2026, 6, 5), 15, "Call"
        )
    )
    second_invoice.finalize(on=date(2026, 6, 5))
    r.check("second flat subtotal", second_invoice.subtotal, D("2500"))
    r.check("second flat total", second_invoice.total, D("2500"))
    r.check("second flat number", second_invoice.number, "INV-2026-0002")

    zero_matter = Matter(
        MatterKind.FLAT_FEE, flat_fee=D("1500"), name="Zero-entry flat"
    )
    zero_invoice = registry.create_invoice(zero_matter)
    r.check_raises(
        "zero-entry flat refused",
        lambda: zero_invoice.finalize(on=date(2026, 6, 6)),
        BillingRuleError,
    )
    r.check("zero-entry draft unchanged", zero_invoice.status, InvoiceStatus.DRAFT)


def _case_void_and_rebill(r):
    registry = BillingRegistry()
    matter = Matter(MatterKind.HOURLY, "Hourly matter")
    work = TimeEntry(
        "Dana", Role.PARTNER, matter, date(2026, 6, 1), 60, "Draft motion"
    )
    first = registry.create_invoice(matter)
    first.add_entry(work)
    first.finalize(on=date(2026, 6, 1))
    r.check("first number", first.number, "INV-2026-0001")
    r.check("first total", first.total, D("400.00"))

    registry.void(first)
    r.check("void status", first.status, InvoiceStatus.VOIDED)

    second = registry.create_invoice(matter)
    second.add_entry(work)
    second.finalize(on=date(2026, 6, 2))
    r.check("second number", second.number, "INV-2026-0002")
    r.check("second total", second.total, D("400.00"))


def _case_double_billing(r):
    registry = BillingRegistry()
    matter = Matter(MatterKind.HOURLY, "Hourly matter")
    work = TimeEntry(
        "Dana", Role.PARTNER, matter, date(2026, 6, 1), 60, "Draft motion"
    )
    first = registry.create_invoice(matter)
    second = registry.create_invoice(matter)
    first.add_entry(work)

    r.check("draft claims its entry", work.id in registry.claimed_entry_ids, True)
    r.check_raises(
        "second active invoice refuses",
        lambda: second.add_entry(work),
        BillingRuleError,
    )
    r.check("second stays empty", second.entries, ())

    first.finalize(on=date(2026, 6, 1))
    r.check_raises(
        "second still refuses after finalization",
        lambda: second.add_entry(work),
        BillingRuleError,
    )

    registry.void(first)
    r.check("void releases claim", work.id in registry.claimed_entry_ids, False)
    second.add_entry(work)
    r.check("second accepts after void", second.entries, (work,))
    second.finalize(on=date(2026, 6, 2))
    r.check("second finalizes after void", second.number, "INV-2026-0002")


def _case_immutability_and_rate_snapshot(r):
    registry = BillingRegistry()
    matter = Matter(MatterKind.HOURLY, "Hourly matter")
    invoice = registry.create_invoice(matter)
    invoice.add_entry(
        TimeEntry(
            "Dana", Role.PARTNER, matter, date(2026, 6, 1), 60, "Draft motion"
        )
    )
    invoice.finalize(on=date(2026, 6, 1))
    r.check("frozen total", invoice.total, D("400.00"))
    r.check("frozen line rate", invoice.line_items[0].rate, D("400"))

    matter.set_rate_override(Role.PARTNER, D("999"))
    r.check("total after rate change", invoice.total, D("400.00"))
    r.check("line rate after change", invoice.line_items[0].rate, D("400"))

    r.check_raises(
        "add entry after final",
        lambda: invoice.add_entry(
            TimeEntry(
                "Riley", Role.ASSOCIATE, matter, date(2026, 6, 2), 6, "Later"
            )
        ),
        ImmutableInvoiceError,
    )
    r.check_raises(
        "change discount after final",
        lambda: invoice.set_discount(D("5")),
        ImmutableInvoiceError,
    )
    r.check_raises(
        "finalize twice",
        lambda: invoice.finalize(on=date(2026, 6, 2)),
        ImmutableInvoiceError,
    )

    new_draft = registry.create_invoice(matter)
    new_draft.add_entry(
        TimeEntry(
            "Dana", Role.PARTNER, matter, date(2026, 6, 3), 60, "New rate"
        )
    )
    r.check("new draft uses new rate", new_draft.subtotal, D("999.00"))


def _case_numbering(r):
    registry = BillingRegistry()
    matter = Matter(MatterKind.HOURLY, "Hourly matter")
    first = registry.create_invoice(matter)
    first.add_entry(
        TimeEntry("Dana", Role.PARTNER, matter, date(2026, 12, 31), 60, "One")
    )
    first.finalize(on=date(2026, 12, 31))

    second = registry.create_invoice(matter)
    second.add_entry(
        TimeEntry("Dana", Role.PARTNER, matter, date(2026, 12, 31), 60, "Two")
    )
    second.finalize(on=date(2026, 12, 31))

    third = registry.create_invoice(matter)
    third.add_entry(
        TimeEntry("Dana", Role.PARTNER, matter, date(2027, 1, 2), 60, "Three")
    )
    third.finalize(on=date(2027, 1, 2))

    r.check("first 2026 number", first.number, "INV-2026-0001")
    r.check("second 2026 number", second.number, "INV-2026-0002")
    r.check("first 2027 number", third.number, "INV-2027-0001")


def _case_flat_fee_uniqueness(r):
    registry = BillingRegistry()
    matter = Matter(MatterKind.FLAT_FEE, "Flat matter", flat_fee=D("1000"))
    work = TimeEntry(
        "Dana", Role.PARTNER, matter, date(2026, 1, 1), 30, "Work"
    )
    first = registry.create_invoice(matter)
    first.add_entry(work)
    first.finalize(on=date(2026, 1, 1))
    r.check("first flat number", first.number, "INV-2026-0001")

    second = registry.create_invoice(matter)
    second.add_entry(
        TimeEntry(
            "Dana", Role.PARTNER, matter, date(2026, 1, 2), 15, "More work"
        )
    )
    r.check_raises(
        "second flat refused",
        lambda: second.finalize(on=date(2026, 1, 2)),
        FlatFeeAlreadyInvoiced,
    )
    r.check("losing draft unchanged", second.status, InvoiceStatus.DRAFT)

    registry.void(first)
    second.finalize(on=date(2026, 1, 3))
    r.check("second flat number after void", second.number, "INV-2026-0002")

    other_registry = BillingRegistry()
    matter_a = Matter(MatterKind.FLAT_FEE, flat_fee=D("1000"), name="A")
    matter_b = Matter(MatterKind.FLAT_FEE, flat_fee=D("1000"), name="B")
    invoice_a = other_registry.create_invoice(matter_a)
    invoice_a.add_entry(
        TimeEntry("Dana", Role.PARTNER, matter_a, date(2026, 2, 1), 15, "A")
    )
    invoice_b = other_registry.create_invoice(matter_b)
    invoice_b.add_entry(
        TimeEntry("Dana", Role.PARTNER, matter_b, date(2026, 2, 1), 15, "B")
    )
    invoice_a.finalize(on=date(2026, 2, 1))
    invoice_b.finalize(on=date(2026, 2, 1))
    r.check("same fee different matter A", invoice_a.number, "INV-2026-0001")
    r.check("same fee different matter B", invoice_b.number, "INV-2026-0002")


def _case_discards(r):
    registry = BillingRegistry()
    matter = Matter(MatterKind.HOURLY, "Hourly matter")

    empty = registry.create_invoice(matter)
    registry.discard(empty)
    r.check("empty draft status", empty.status, InvoiceStatus.DISCARDED)
    r.check("empty draft removed", empty not in registry.invoices, True)

    draft = registry.create_invoice(matter)
    work = TimeEntry(
        "Dana", Role.PARALEGAL, matter, date(2026, 1, 1), 6, "Work"
    )
    draft.add_entry(work)
    r.check_raises(
        "discard without confirmation",
        lambda: registry.discard(draft),
        DiscardConfirmationRequired,
    )
    r.check("draft unchanged", draft.status, InvoiceStatus.DRAFT)

    preview = registry.preview_discard(draft)
    r.check("preview entry count", preview.entry_count, 1)
    registry.commit_discard(preview.token)
    r.check("draft discarded", draft.status, InvoiceStatus.DISCARDED)
    r.check(
        "entry released",
        work.id not in registry.claimed_entry_ids,
        True,
    )

    reusable = registry.create_invoice(matter)
    reusable.add_entry(work)
    r.check("released entry reusable", reusable.entries, (work,))

    stale = registry.create_invoice(matter)
    stale_entry = TimeEntry(
        "Riley", Role.ASSOCIATE, matter, date(2026, 1, 2), 6, "Stale"
    )
    stale.add_entry(stale_entry)
    stale_preview = registry.preview_discard(stale)
    stale.add_entry(
        TimeEntry(
            "Riley", Role.ASSOCIATE, matter, date(2026, 1, 2), 7, "Added later"
        )
    )
    r.check_raises(
        "stale preview refuses",
        lambda: registry.commit_discard(stale_preview.token),
        StaleDiscardPreview,
    )
    r.check("stale draft unchanged", stale.status, InvoiceStatus.DRAFT)


def _case_validation(r):
    matter = Matter(MatterKind.HOURLY, "Hourly matter")
    discount_registry = BillingRegistry()
    discount_invoice = discount_registry.create_invoice(matter)

    checks = [
        (
            "zero minutes",
            lambda: TimeEntry(
                "Dana", Role.PARTNER, matter, date(2026, 1, 1), 0, "Work"
            ),
        ),
        (
            "negative minutes",
            lambda: TimeEntry(
                "Dana", Role.PARTNER, matter, date(2026, 1, 1), -1, "Work"
            ),
        ),
        (
            "fractional minutes",
            lambda: TimeEntry(
                "Dana", Role.PARTNER, matter, date(2026, 1, 1), 1.5, "Work"
            ),
        ),
        (
            "empty description",
            lambda: TimeEntry(
                "Dana", Role.PARTNER, matter, date(2026, 1, 1), 1, ""
            ),
        ),
        (
            "over-200 description",
            lambda: TimeEntry(
                "Dana", Role.PARTNER, matter, date(2026, 1, 1), 1, "x" * 201
            ),
        ),
        (
            "unknown role",
            lambda: TimeEntry(
                "Dana", "Attorney", matter, date(2026, 1, 1), 1, "Work"
            ),
        ),
        (
            "discount below 0",
            lambda: discount_invoice.set_discount(D("-1")),
        ),
        (
            "discount above 100",
            lambda: discount_invoice.set_discount(D("101")),
        ),
        ("flat fee missing", lambda: Matter(MatterKind.FLAT_FEE, "Flat matter")),
        (
            "flat fee zero",
            lambda: Matter(MatterKind.FLAT_FEE, "Flat matter", flat_fee=D("0")),
        ),
        (
            "override zero",
            lambda: Matter(
                MatterKind.HOURLY,
                "Override test",
                rate_overrides={Role.PARTNER: D("0")},
            ),
        ),
        (
            "override negative",
            lambda: Matter(
                MatterKind.HOURLY,
                "Override test",
                rate_overrides={Role.PARTNER: D("-1")},
            ),
        ),
    ]
    for label, func in checks:
        r.check_raises(label, func, ValidationError)


def _case_entry_replacement(r):
    registry = BillingRegistry()
    matter = Matter(MatterKind.HOURLY, "Hourly matter")
    invoice = registry.create_invoice(matter)
    wrong = TimeEntry(
        "Dana", Role.PARTNER, matter, date(2026, 7, 1), 60, "Wrong entry"
    )
    invoice.add_entry(wrong)
    r.check("draft subtotal before", invoice.subtotal, D("400.00"))

    invoice.remove_entry(wrong)
    r.check("draft subtotal after removal", invoice.subtotal, D("0.00"))

    corrected = TimeEntry(
        "Dana", Role.ASSOCIATE, matter, date(2026, 7, 1), 30, "Corrected entry"
    )
    invoice.add_entry(corrected)
    invoice.finalize(on=date(2026, 7, 2))
    r.check("replacement total", invoice.total, D("125.00"))

    other = registry.create_invoice(matter)
    other.add_entry(wrong)
    r.check("removed entry reusable", other.entries, (wrong,))


def _case_replace_draft(r):
    registry = BillingRegistry()
    matter = Matter(MatterKind.HOURLY, "Hourly matter")
    original = TimeEntry(
        "Dana", Role.PARTNER, matter, date(2026, 8, 1), 60, "Original"
    )
    draft = registry.create_invoice(matter)
    draft.add_entry(original)
    draft.set_discount(D("10"))

    replacement_entry = TimeEntry(
        "Dana", Role.ASSOCIATE, matter, date(2026, 8, 1), 30, "Corrected"
    )
    new_draft = registry.replace_draft(
        draft, (replacement_entry,), D("5")
    )

    r.check("old draft discarded", draft.status, InvoiceStatus.DISCARDED)
    r.check("old draft removed", draft in registry.invoices, False)
    r.check("new draft present", new_draft in registry.invoices, True)
    r.check("new draft entry", new_draft.entries, (replacement_entry,))
    r.check("new draft discount", new_draft.discount, D("5"))
    r.check("new draft subtotal", new_draft.subtotal, D("125.00"))
    r.check("new draft total", new_draft.total, D("118.75"))


CASES = [
    ("Hourly happy path with roles and discount", _case_hourly_happy_path),
    ("Time rounding", _case_time_rounding),
    ("Money rounding", _case_money_rounding),
    ("Flat-fee billing", _case_flat_fee),
    ("Void and re-bill", _case_void_and_rebill),
    ("Double-billing refusal", _case_double_billing),
    ("Finalized immutability and rate snapshot", _case_immutability_and_rate_snapshot),
    ("Invoice numbering", _case_numbering),
    ("Flat-fee uniqueness", _case_flat_fee_uniqueness),
    ("Drafts and discards", _case_discards),
    ("Validation failures", _case_validation),
    ("Entry replacement on a draft", _case_entry_replacement),
    ("Replace a draft with a new draft object", _case_replace_draft),
]


# Run all self-checking demo cases.
def run_demo(output_func=print):
    output_func("=== Harbor & Finch scripted billing cases ===")
    runner = _CaseRunner(output_func)
    for title, case in CASES:
        runner.run_case(title, case)
    runner.summary()
