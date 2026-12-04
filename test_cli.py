from datetime import date
from decimal import Decimal

import pytest

from billing import ValidationError
from billing.cli import (
    parse_date,
    parse_decimal,
    parse_discount,
    parse_matter_kind,
    parse_minutes,
    parse_money,
    parse_role,
    parse_text,
    parse_yes_no,
    run_interactive,
)
from billing.matter_kind import MatterKind
from billing.role import Role


def run_scripted(answers):
    remaining = iter(answers)
    output = []

    def fake_input(_prompt=""):
        try:
            return next(remaining)
        except StopIteration as exc:
            raise EOFError from exc

    run_interactive(input_func=fake_input, output_func=output.append)
    return "\n".join(output)


def test_parse_date():
    assert parse_date("2026-06-01") == date(2026, 6, 1)
    assert parse_date("", allow_blank=True, today=date(2026, 1, 2)) == date(
        2026, 1, 2
    )
    with pytest.raises(ValidationError):
        parse_date("")
    with pytest.raises(ValidationError):
        parse_date("June 1, 2026")


def test_parse_decimal_and_money():
    assert parse_decimal("12.34") == Decimal("12.34")
    assert parse_money("10.50", "Amount", positive=True) == Decimal("10.50")
    for bad in ("", "abc", "NaN", "Infinity"):
        with pytest.raises(ValidationError):
            parse_decimal(bad)
    for bad in ("0", "-1", "1.001"):
        with pytest.raises(ValidationError):
            parse_money(bad, "Amount", positive=True)


def test_parse_discount():
    assert parse_discount("50") == Decimal("50")
    for bad in ("-1", "100.01"):
        with pytest.raises(ValidationError):
            parse_discount(bad)


def test_parse_minutes():
    assert parse_minutes("7") == 7
    for bad in ("0", "-1", "1.5", "abc"):
        with pytest.raises(ValidationError):
            parse_minutes(bad)


def test_parse_role_and_matter_kind():
    assert parse_role("1") is Role.PARTNER
    assert parse_role("Associate") is Role.ASSOCIATE
    assert parse_role("3") is Role.PARALEGAL
    with pytest.raises(ValidationError):
        parse_role("attorney")

    assert parse_matter_kind("1") is MatterKind.HOURLY
    assert parse_matter_kind("flat fee") is MatterKind.FLAT_FEE
    with pytest.raises(ValidationError):
        parse_matter_kind("contingency")


def test_parse_yes_no_and_text():
    assert parse_yes_no("y") is True
    assert parse_yes_no("YES") is True
    assert parse_yes_no("n") is False
    assert parse_yes_no("") is False
    with pytest.raises(ValidationError):
        parse_yes_no("maybe")

    assert parse_text("  Dana  ", "Worker name") == "Dana"
    with pytest.raises(ValidationError):
        parse_text("   ", "Worker name")


def test_interactive_happy_path():
    text = run_scripted(
        [
            "1", "Acme", "", "", "",
            "3", "1", "Dana", "1", "2026-06-01", "60", "Draft motion",
            "4", "1",
            "5", "1", "1",
            "6", "1", "10",
            "7", "1", "2026-06-02",
            "10",
            "0",
        ]
    )

    assert "Created hourly matter #1." in text
    assert "Recorded time entry #1." in text
    assert (
        "Finalized INV-2026-0001: subtotal=400.00 "
        "discount=40.00 total=360.00"
    ) in text
    assert "INV-2026-0001 finalized total=360.00" in text
    assert "Goodbye." in text


def test_interactive_reprompts_after_invalid_minutes():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "1.5", "7", "Work",
            "10",
            "0",
        ]
    )

    assert "Error: Minutes must be a whole number" in text
    assert "Recorded time entry #1." in text
    assert "7m" in text


def test_interactive_discard_confirmation_releases_entries():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "6", "Work",
            "4", "1",
            "5", "1", "1",
            "9", "1", "y",
            "10",
            "0",
        ]
    )

    assert "Discard preview: 1 entry would be released." in text
    assert "Discarded draft; entries released." in text
    assert "[free]" in text
    assert "Invoices:\n  (none)" in text


def test_interactive_discard_refusal_keeps_the_draft():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "6", "Work",
            "4", "1",
            "5", "1", "1",
            "9", "1", "n",
            "10",
            "0",
        ]
    )

    assert "Kept draft; nothing changed." in text
    assert "[on draft]" in text


def test_interactive_exits_cleanly_on_eof():
    output = []

    def no_input(_prompt=""):
        raise EOFError

    run_interactive(input_func=no_input, output_func=output.append)
    assert "Goodbye." in "\n".join(output)
