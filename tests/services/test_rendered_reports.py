from draupnir.services import rendered_reports

from tests.services.test_ingest import BRK_BALANCE_SHEET, FILING_SUMMARY, MTH_INCOME_STATEMENT

DEBT = {"us-gaap_DebtAndCapitalLeaseObligations"}


def test_balance_sheet_file_skips_cover_and_parenthetical():
    assert rendered_reports.statement_file(FILING_SUMMARY, rendered_reports.BALANCE_SHEET) == "R3.htm"
    assert rendered_reports.statement_file(FILING_SUMMARY, rendered_reports.INCOME_STATEMENT) == "R2.htm"
    assert rendered_reports.statement_file("<FilingSummary></FilingSummary>", rendered_reports.BALANCE_SHEET) is None


def test_statement_file_skips_notes_named_after_the_statement():
    def report(name, category, page):
        return (f"<Report><MenuCategory>{category}</MenuCategory><HtmlFileName>{page}</HtmlFileName>"
                f"<ShortName>{name}</ShortName></Report>")
    note = report("Derivatives in the Condensed Consolidated Statements of Income", "Details", "R40.htm")
    statement = report("CONSOLIDATED STATEMENTS OF NET (LOSS) INCOME", "Statements", "R5.htm")
    assert rendered_reports.statement_file(note + statement, rendered_reports.INCOME_STATEMENT) == "R5.htm"
    assert rendered_reports.statement_file(note, rendered_reports.INCOME_STATEMENT) is None


def test_segment_totals_sum_one_axis_in_the_period_column():
    assert rendered_reports.segment_totals(BRK_BALANCE_SHEET, DEBT, "2026-09-30") == {
        "us-gaap_DebtAndCapitalLeaseObligations": 130_783e6}
    assert rendered_reports.segment_totals(BRK_BALANCE_SHEET, DEBT, "2025-12-31") == {
        "us-gaap_DebtAndCapitalLeaseObligations": 129_081e6}
    assert rendered_reports.segment_totals(BRK_BALANCE_SHEET, DEBT, "2024-12-31") == {}     # no such column


SALES = "us-gaap_RevenueFromContractWithCustomerExcludingAssessedTax"


def test_segment_totals_take_the_column_of_the_duration_and_leave_out_subtotals():
    page = MTH_INCOME_STATEMENT
    assert rendered_reports.segment_totals(page, {SALES}, "2026-09-30", 3) == {SALES: 1_175_930e3}   # 1,168,433 + 7,497
    assert rendered_reports.segment_totals(page, {SALES}, "2026-09-30", 9) == {SALES: 3_707_813e3}
    assert rendered_reports.segment_totals(page, {SALES}, "2026-09-30", 12) == {}                    # no such column


def test_subtotals_are_found_before_or_after_their_parts_and_nested():
    def left(*members):
        return rendered_reports._without_subtotals([list(m) for m in members])
    home, land, finance = [30, 50], [5, 7], [2, 3]
    assert left([35, 57], home, land, finance) == [home, land, finance]
    assert left(home, land, [35, 57], finance) == [home, land, finance]
    assert left([35, 57], home, land, finance, [37, 60]) == [home, land, finance]
    assert left([36, 57], home, land) == [home, land]                       # rounding
    assert left([35, 60], home, land) == [[35, 60], home, land]             # adds up in one column only
    assert left([35], [30], [5]) == [[35], [30], [5]]                       # a single column could be chance
    assert left([5, 7], [5, 7]) == [[5, 7], [5, 7]]


def test_an_undivided_revenue_line_is_told_from_split_ones_and_costs():
    assert not rendered_reports.states_undivided_sales(MTH_INCOME_STATEMENT)
    cost = "defref_us-gaap_SellingAndMarketingExpense"
    assert not rendered_reports.states_undivided_sales(MTH_INCOME_STATEMENT.replace(cost, "defref_us-gaap_CostOfRevenue"))
    assert rendered_reports.states_undivided_sales(
        MTH_INCOME_STATEMENT.replace(cost, "defref_us-gaap_RevenueFromContractWithCustomerIncludingAssessedTax"))


def test_co_registrant_members_are_not_summed():
    page = BRK_BALANCE_SHEET.replace("srt_ProductOrServiceAxis", "dei_LegalEntityAxis")
    assert rendered_reports.segment_totals(page, DEBT, "2026-09-30") == {}


def test_number():
    assert rendered_reports.number("$ 45,767") == 45767.0
    assert rendered_reports.number("(1,234)") == -1234.0
    assert rendered_reports.number("") is None
    assert rendered_reports.number("58,198 us-gaap_Cash / brka_FinancialSegmentsAxis = brka_InsuranceAndOtherMember") == 58198.0
    assert rendered_reports.number("BRK.A") is None
