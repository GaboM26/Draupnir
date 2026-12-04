from draupnir.services import rendered_reports

from tests.services.test_ingest import BRK_BALANCE_SHEET, FILING_SUMMARY

DEBT = {"us-gaap_DebtAndCapitalLeaseObligations"}


def test_balance_sheet_file_skips_cover_and_parenthetical():
    assert rendered_reports.balance_sheet_file(FILING_SUMMARY) == "R3.htm"
    assert rendered_reports.balance_sheet_file("<FilingSummary></FilingSummary>") is None


def test_segment_totals_sum_one_axis_in_the_period_column():
    assert rendered_reports.segment_totals(BRK_BALANCE_SHEET, DEBT, "2026-09-30") == {
        "us-gaap_DebtAndCapitalLeaseObligations": 130_783e6}
    assert rendered_reports.segment_totals(BRK_BALANCE_SHEET, DEBT, "2025-12-31") == {
        "us-gaap_DebtAndCapitalLeaseObligations": 129_081e6}
    assert rendered_reports.segment_totals(BRK_BALANCE_SHEET, DEBT, "2024-12-31") == {}     # no such column


def test_co_registrant_members_are_not_summed():
    page = BRK_BALANCE_SHEET.replace("srt_ProductOrServiceAxis", "dei_LegalEntityAxis")
    assert rendered_reports.segment_totals(page, DEBT, "2026-09-30") == {}


def test_number():
    assert rendered_reports.number("$ 45,767") == 45767.0
    assert rendered_reports.number("(1,234)") == -1234.0
    assert rendered_reports.number("") is None
    assert rendered_reports.number("58,198 us-gaap_Cash / brka_FinancialSegmentsAxis = brka_InsuranceAndOtherMember") == 58198.0
    assert rendered_reports.number("BRK.A") is None
