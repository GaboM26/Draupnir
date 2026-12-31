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


def test_a_combined_statement_is_used_when_there_is_no_income_statement():
    report = "<Report><ShortName>{}</ShortName><HtmlFileName>{}</HtmlFileName><MenuCategory>Statements</MenuCategory></Report>"
    combined = report.format("CONSOLIDATED STATEMENTS OF COMPREHENSIVE INCOME", "R4.htm")
    income = rendered_reports.INCOME_STATEMENT
    assert rendered_reports.statement_file(combined, income) == "R4.htm"
    assert rendered_reports.statement_file(combined + report.format("CONSOLIDATED STATEMENTS OF INCOME", "R5.htm"), income) == "R5.htm"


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


def test_a_blank_or_missing_part_does_not_double_the_total():
    blank = MTH_INCOME_STATEMENT.replace("6,081<", "<").replace("1,162,352", "1,168,433")     # no land sold in the quarter
    assert rendered_reports.segment_totals(blank, {SALES}, "2026-09-30", 3) == {SALES: 1_175_930e3}
    start = MTH_INCOME_STATEMENT.index('<tr class="rh"', MTH_INCOME_STATEMENT.index("HomeBuildingMember"))
    end = MTH_INCOME_STATEMENT.index('<tr class="rh"', start + 1)
    no_land = (MTH_INCOME_STATEMENT[:start] + MTH_INCOME_STATEMENT[end:]).replace("1,162,352", "1,168,433")
    assert "LandMember" not in no_land
    assert rendered_reports.segment_totals(no_land, {SALES}, "2026-09-30", 3) == {}


def test_parts_are_added_up_without_subtotals_and_not_at_all_when_unsure():
    def total(*members):
        return rendered_reports._sum_of_parts([list(m) for m in members], 0)
    home, land, finance = [30, 50], [8, 7], [2, 3]
    assert total(home, land, finance) == 40
    assert total([38, 57], home, land, finance) == 40                       # subtotal before its parts
    assert total(home, land, [38, 57], finance) == 40                       # and after them
    assert total([38, 57], home, land, finance, [40, 60]) == 40             # nested
    assert total([39, 57], home, land, finance) == 40                       # rounded
    assert total([38, 57], home, finance, land) is None                     # its parts are apart
    assert total([38, 50], home, land, finance) is None                     # a part is missing in the other column
    assert total([38], [30], [8]) is None                                   # one column: may be chance
    assert total([30, 50], home, finance) is None                           # its only part, or an equal member
    assert total([0, 5], [0, 3]) is None                                    # nothing in the column
    assert total([30, 50], [8]) is None                                     # columns that do not line up


def test_only_members_at_the_same_level_are_summed():
    first, second = "Insurance and Other [Member]", "Railroad, Utilities and Energy [Member]"
    mixed = BRK_BALANCE_SHEET.replace(first, f"Operating Segments | {first}")
    assert rendered_reports.segment_totals(mixed, DEBT, "2026-09-30") == {}
    alike = mixed.replace(second, f"Operating Segments | {second}")                             # as Ford's
    assert rendered_reports.segment_totals(alike, DEBT, "2026-09-30") == {
        "us-gaap_DebtAndCapitalLeaseObligations": 130_783e6}
    assert rendered_reports.segment_totals(mixed.replace(second, f"Eliminations | {second}"), DEBT, "2026-09-30") == {}


def test_months_are_those_over_each_date_with_footnote_columns_between():
    page = MTH_INCOME_STATEMENT.replace('colspan="2">3 Months', 'colspan="3">3 Months').replace(
        '<th class="th">Sep. 30, 2025</th><th class="th">Sep. 30, 2026</th>',
        '<th class="th" colspan="2">Sep. 30, 2025</th><th class="th">Sep. 30, 2026</th>')
    assert rendered_reports.column_months(MTH_INCOME_STATEMENT) == rendered_reports.column_months(page) == [3, 3, 9, 9]
    assert rendered_reports.column_months(MTH_INCOME_STATEMENT.replace('colspan="2">3', 'colspan="3">3')) == []
    assert rendered_reports.column_months(BRK_BALANCE_SHEET) == []


def test_sales_are_stated_by_part_only_when_no_other_line_has_some():
    page, by_part_only = MTH_INCOME_STATEMENT, rendered_reports.states_sales_by_part_only
    cost = "defref_us-gaap_SellingAndMarketingExpense"
    assert by_part_only(page) and by_part_only(page.replace(cost, "defref_us-gaap_CostOfRevenue"))
    assert not by_part_only(page.replace(cost, "defref_us-gaap_RevenueFromContractWithCustomerIncludingAssessedTax"))
    assert not by_part_only(page.replace(cost, "defref_us-gaap_SalesRevenueNet"))
    finance = page.rindex(f"defref_{SALES}")
    assert not by_part_only(page[:finance] + page[finance:].replace(SALES, "us-gaap_OperatingLeaseLeaseIncome"))
    assert not by_part_only(BRK_BALANCE_SHEET)
    second = page.index('<tr class="rh"', page.index("us-gaap_RealEstateMember"))
    assert not by_part_only(page[:second] + "</table>")                     # homebuilding alone


def test_split_sales_with_their_total_count_beside_a_slightly_larger_line_of_other_income():
    def page(total: str, with_other_income: str) -> str:            # APA's 10-K for 2025
        line = '<tr><td class="pl"><a onclick="defref_{}">x</a></td><td class="nump">{}</td></tr>'
        parts = "".join(f'<tr class="rh"><td class="pl"><a onclick="defref_srt_ProductOrServiceAxis=apa_{member}">{member}</a></td></tr>'
                        + line.format("us-gaap_Revenues", amount)
                        for member, amount in (("OilAndGas", total), ("Produced", "7,229"), ("Purchased", "1,691")))
        return ('<table><tr><th class="tl">Statement of Operations - USD ($)</th><th class="th">Dec. 31, 2025</th></tr>'
                + line.format("apa_RevenuesAndOther", with_other_income) + parts + "</table>")
    assert rendered_reports.states_sales_by_part_only(page("8,920", "9,220"))
    assert not rendered_reports.states_sales_by_part_only(page("8,920", "12,000"))      # sales the parts leave out
    assert not rendered_reports.states_sales_by_part_only(page("8,000", "9,220"))       # no total among the parts


def test_co_registrant_members_are_not_summed():
    page = BRK_BALANCE_SHEET.replace("srt_ProductOrServiceAxis", "dei_LegalEntityAxis")
    assert rendered_reports.segment_totals(page, DEBT, "2026-09-30") == {}


def test_number():
    assert rendered_reports.number("$ 45,767") == 45767.0
    assert rendered_reports.number("(1,234)") == -1234.0
    assert rendered_reports.number("") is None
    assert rendered_reports.number("58,198 us-gaap_Cash / brka_FinancialSegmentsAxis = brka_InsuranceAndOtherMember") == 58198.0
    assert rendered_reports.number("BRK.A") is None
