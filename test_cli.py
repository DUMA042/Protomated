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
            "6", "1", "y", "10",
            "5", "1", "2026-06-02",
            "10",
            "0",
        ]
    )

    assert "Created hourly matter #1." in text
    assert "Recorded time entry #1." in text
    assert "Created draft invoice for Acme." in text
    assert "Finalized INV-2026-0001." in text
    assert "Subtotal: USD 400.00" in text
    assert "Discount: 10% (-USD 40.00)" in text
    assert "Total: USD 360.00" in text
    assert "billed: INV-2026-0001" in text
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


def test_interactive_modifies_a_free_entry():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-06-01", "60", "Draft motion",
            "4", "1", "Dana2", "2", "", "30", "Corrected",
            "10",
            "0",
        ]
    )

    assert "Modified time entry; old entry replaced." in text
    assert "Dana2 | Associate | M | 30m" in text


def test_interactive_billed_entry_cannot_be_selected_for_a_draft():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "60", "First",
            "3", "1", "Riley", "2", "2026-01-01", "30", "Second",
            "6", "1", "n",
            "5", "1", "2026-01-02",
            "6", "1", "2", "n",
            "10",
            "0",
        ]
    )

    assert "Error: Only free entries can be selected" in text
    assert "billed: INV-2026-0001" in text
    assert "draft: M" in text


def test_interactive_modify_draft_replaces_entry_and_saves_new_draft():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "60", "Work",
            "6", "1", "n",
            "7", "1", "3", "1", "", "2", "30", "", "", "6",
            "5", "1", "2026-01-02",
            "10",
            "0",
        ]
    )

    assert "Entry replacement staged." in text
    assert "Saved new draft for M." in text
    assert "Finalized INV-2026-0001." in text
    assert "Total: USD 125.00" in text
    assert "billed: INV-2026-0001" in text


def test_interactive_entry_on_a_draft_cannot_join_another_draft():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "60", "First",
            "3", "1", "Riley", "2", "2026-01-01", "30", "Second",
            "6", "1", "n",
            "6", "1", "2", "n",
            "10",
            "0",
        ]
    )

    assert "Error: Only free entries can be selected" in text
    assert "draft: M" in text


def test_interactive_void_releases_entry_for_a_new_draft():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "60", "Work",
            "6", "1", "n",
            "5", "1", "2026-01-02",
            "8", "1",
            "6", "1", "n",
            "10",
            "0",
        ]
    )

    assert "Voided INV-2026-0001; entries released." in text
    assert text.count("Created draft invoice for M.") == 2
    assert "draft: M" in text


def test_interactive_discard_confirmation_keeps_entries_usable():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "6", "Work",
            "6", "1", "n",
            "9", "1", "y",
            "10",
            "0",
        ]
    )

    assert "Discard preview: 1 entry in this draft." in text
    assert "Discarded draft; its entries are free to use again." in text
    assert "[free]" in text


def test_interactive_discard_refusal_keeps_the_draft():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "6", "Work",
            "6", "1", "n",
            "9", "1", "n",
            "10",
            "0",
        ]
    )

    assert "Kept draft; nothing changed." in text
    assert "[draft: M]" in text


def test_interactive_exits_cleanly_on_eof():
    output = []

    def no_input(_prompt=""):
        raise EOFError

    run_interactive(input_func=no_input, output_func=output.append)
    assert "Goodbye." in "\n".join(output)

def test_interactive_matter_name_is_required_and_reprompts():
    text = run_scripted(["1", "", "M", "", "", "", "0"])

    assert "Error: Matter name is required" in text
    assert "Created hourly matter #1." in text


def test_interactive_option_4_updates_a_draft_entry():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "60", "Work",
            "6", "1", "n",
            "4", "1", "y", "", "2", "", "30", "",
            "5", "1", "2026-01-02",
            "10",
            "0",
        ]
    )

    assert "This entry is used by the draft for M." in text
    assert "Modified time entry; old entry replaced." in text
    assert "Total: USD 125.00" in text


def test_interactive_option_7_displays_full_draft_labels():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "60", "Work",
            "6", "1", "n",
            "7", "1", "0",
            "0",
        ]
    )

    assert "Matter name: M" in text
    assert (
        "Worker name: Dana | Role: Partner | Date: 2026-01-01 | "
        "Time: 60 min (1.0 h) | Description: Work"
    ) in text
    assert "Discount: none" in text
    assert "Subtotal: USD 400.00" in text
    assert "Total: USD 400.00" in text

def test_interactive_creates_multi_entry_draft():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "60", "First",
            "3", "1", "Riley", "2", "2026-01-01", "30", "Second",
            "6", "1,2", "y", "10",
            "5", "1", "2026-01-02",
            "10",
            "0",
        ]
    )

    assert "Created draft invoice for M." in text
    assert (
        "Worker name: Dana | Role: Partner | Date: 2026-01-01 | "
        "Time: 60 min (1.0 h) | Description: First"
    ) in text
    assert (
        "Worker name: Riley | Role: Associate | Date: 2026-01-01 | "
        "Time: 30 min (0.5 h) | Description: Second"
    ) in text
    assert "Subtotal: USD 525.00" in text
    assert "Discount: 10% (-USD 52.50)" in text
    assert "Total: USD 472.50" in text
    assert "INV-2026-0001" in text
    assert "finalized" in text
    assert "Matter name: M" in text


def test_interactive_modify_draft_adds_and_removes_entries():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "60", "First",
            "3", "1", "Riley", "2", "2026-01-01", "30", "Second",
            "3", "1", "Sam", "3", "2026-01-01", "6", "Third",
            "6", "1", "n",
            "7", "1", "4", "1,2", "5", "1", "6",
            "5", "1", "2026-01-02",
            "10",
            "0",
        ]
    )

    assert "Entries added to the staged draft." in text
    assert "Entries removed from the staged draft." in text
    assert "Saved new draft for M." in text
    assert "Subtotal: USD 137.00" in text
    assert "Total: USD 137.00" in text
    assert "INV-2026-0001" in text
    assert "finalized" in text
    assert "Matter name: M" in text

def test_interactive_void_releases_entries_for_modification_and_rebill():
    text = run_scripted(
        [
            "1", "M", "", "", "",
            "3", "1", "Dana", "1", "2026-01-01", "60", "First",
            "3", "1", "Riley", "2", "2026-01-01", "30", "Second",
            "6", "1,2", "n",
            "5", "1", "2026-01-02",
            "8", "1",
            "4", "1", "", "2", "", "30", "",
            "6", "1,2", "n",
            "5", "1", "2026-01-03",
            "10",
            "0",
        ]
    )

    assert "Finalized INV-2026-0001." in text
    assert "Voided INV-2026-0001; entries released." in text
    assert "Modified time entry; old entry replaced." in text
    assert "Finalized INV-2026-0002." in text
    assert "Total: USD 250.00" in text
    assert "billed: INV-2026-0002" in text
