from billing.demo import CASES, run_demo


def test_demo_runs_all_cases_and_self_checks():
    output = []
    run_demo(output_func=output.append)
    text = "\n".join(output)

    assert len(CASES) == 13
    assert "13/13 cases passed" in text
    assert "FAIL" not in text
    assert "PASS" in text

    assert "INV-2026-0001" in text
    assert "INV-2026-0002" in text
    assert "INV-2027-0001" in text
    assert "471.60" in text
    assert "524.00" in text
    assert "36.03" in text
    assert "2700.00" in text
    assert "DiscardConfirmationRequired" in text
    assert "FlatFeeAlreadyInvoiced" in text
    assert "StaleDiscardPreview" in text
    assert "ValidationError" in text
