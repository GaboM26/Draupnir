"""SEC's rendering of a filing's XBRL: FilingSummary.xml (the list of reports) and the R pages
(R1.htm = cover page, then the statements). Pure: parses text it is given.

These pages keep what companyfacts drops: values broken out by class or segment. A rendered
statement is one table:

    <th class="tl">Consolidated Balance Sheets - USD ($) $ in Millions</th> <th class="th">Sep. 30, 2026</th> ...
    <tr class="rh"> Insurance and Other [Member]              a segment's section starts (defref Axis=Member)
    <tr> Notes payable and other borrowings  ...  45,767      a value: its concept is in the row's defref_
"""

import html
import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime

COVER_PAGE = "R1.htm"
FILING_SUMMARY = "FilingSummary.xml"
SCALES = {"thousands": 1e3, "millions": 1e6, "billions": 1e9}   # "$ in Millions", "(USD $) In Millions", "shares in Thousands"
IGNORED_AXES = ("dei_LegalEntityAxis",)     # co-registrants: their figures are not parts of the filer's

_ROW = re.compile(r"<tr([^>]*)>(.*?)</tr>", re.S)
_CELL = re.compile(r"<t[dh]([^>]*)>(.*?)</t[dh]>", re.S)
_TAG = re.compile(r"<[^>]+>")
_REF = re.compile(r"defref_([\w.:=-]+)")
_REPORT = re.compile(r"<Report\b.*?</Report>", re.S)
_DATE = re.compile(r"[A-Z][a-z]{2,4}\.? \d{1,2}, \d{4}")
_NUMBER = re.compile(r"(\()?\s*(\d[\d,]*(?:\.\d+)?)\)?(?:\s|$)")
MOST_PARTS = 12                             # more could not be told from subtotals: some would add up by chance
_MONTHS = re.compile(r"(\d+) Months Ended")
_SPAN = re.compile(r'colspan="(\d+)"')
_WITH_OTHER_INCOME = 1.1
_SALES_CONCEPT = re.compile(r"^(?!.*Cost)(?=.*(Revenue|LeaseIncome|_Sales))")
NOT_VALUES = ('class="th"', 'class="fn"')  # a row's footnote-marker cells, between its values


@dataclass(frozen=True)
class Statement:
    """How to find one of a filing's statements among its R pages."""
    heading: re.Pattern[str]    # in its title, lower case
    usual_file: str             # where most filings have it
    combined: re.Pattern[str] | None = None     # in the title of one that takes its place, looked for after it


BALANCE_SHEET = Statement(re.compile("balance sheet|financial (position|condition)"), "R2.htm")   # after the cover page
INCOME_STATEMENT = Statement(
    re.compile(r"income statement|statements? of (consolidated |net )?(\(loss\) )?(operations|income|earnings|loss)"), "R4.htm",
    re.compile(r"statements? of (consolidated )?comprehensive (income|loss|\(loss\))"))    # Constellation, Cooper-Standard


@dataclass(frozen=True)
class Row:
    concept: str                        # e.g. "us-gaap_DebtAndCapitalLeaseObligations"; "" when none
    label: str                          # the row's caption
    section: str                        # caption of the class/segment section it sits in; "" outside one
    section_ref: str                    # that section's "Axis=Member" reference; "" when not given
    cells: tuple[tuple[str, str], ...]  # (attributes, text) of the cells after the caption


def text_of(cell: str) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", cell)).split())


def title(page: str) -> str:
    """The table's title cell, lower case: "consolidated balance sheets - usd ($) $ in millions"."""
    start = page.find("<table")
    return text_of(page[start:page.find("</th>", start)]).lower()


def scale(page: str, unit: str) -> float:
    """Factor the page's `unit` ("$" or "shares") figures are stated in; 1 when not stated."""
    stated = re.search(re.escape(unit) + r"\)? in (" + "|".join(SCALES) + ")", title(page))
    return SCALES[stated.group(1)] if stated else 1.0


def rows(page: str) -> list[Row]:
    """The table's rows that have cells, in page order, each tagged with its class/segment section."""
    found, section, section_ref = [], "", ""
    for attributes, row in _ROW.findall(_report_table(page)):
        cells = [(a, text_of(c)) for a, c in _CELL.findall(row)]
        if not cells:
            continue
        ref = _REF.search(row)
        if 'class="rh"' in attributes:          # a section: Common Class A [Member], a segment
            section, section_ref = cells[0][1], (ref.group(1) if ref and "=" in ref.group(1) else "")
            continue
        found.append(Row(ref.group(1) if ref else "", cells[0][1], section, section_ref, tuple(cells[1:])))
    return found


def number(text: str) -> float | None:
    """'$ 45,767' -> 45767.0; '(1,234)' -> -1234.0; None when not a number. Text after the figure
    (some pages carry a hidden "us-gaap_X / Axis = Member" note in the cell) is ignored."""
    found = _NUMBER.match(text.replace("$", "").strip())
    if not found:
        return None
    value = float(found.group(2).replace(",", ""))
    return -value if found.group(1) else value


def values(row: Row) -> list[str]:
    """The texts of a row's value cells, one per column."""
    return [text for attributes, text in row.cells if not any(css in attributes for css in NOT_VALUES)]


def column_dates(page: str) -> list[date | None]:
    """Dates heading the value columns, in order (None for a heading that is not a date): the
    last header row that has any (a duration such as "3 Months Ended" may head the dates)."""
    dates: list[date | None] = []
    for attributes, row in _ROW.findall(_report_table(page)):
        cells = _CELL.findall(row)
        if not cells or not row.lstrip().startswith("<th"):
            break
        found = [_date(text_of(c)) for a, c in cells if 'class="th"' in a]
        if any(found):
            dates = found
    return dates


def column_months(page: str) -> list[int | None]:
    """Months each of `column_dates`' columns covers, from the headings above the dates ("3 Months Ended" over two
    columns); [] when no heading gives one, as on a balance sheet, or they do not line up with the dates."""
    months: list[int | None] = []       # per column of the table, footnote markers' columns included
    starts: list[int] = []              # where each date's column starts among them
    for attributes, row in _ROW.findall(_report_table(page)):
        if not row.lstrip().startswith("<th"):
            break
        headings = [(text_of(c), int(span.group(1)) if (span := _SPAN.search(a)) else 1)
                    for a, c in _CELL.findall(row) if 'class="th"' in a]
        if any(_date(text) for text, _ in headings):
            starts = [sum(span for _, span in headings[:k]) for k in range(len(headings) + 1)]
        elif any(_MONTHS.search(text) for text, _ in headings):
            months = [int(found.group(1)) if (found := _MONTHS.search(text)) else None
                      for text, span in headings for _ in range(span)]
    return [months[start] for start in starts[:-1]] if months and starts and starts[-1] == len(months) else []


def is_statement(page: str, statement: Statement) -> bool:
    return _names(statement, title(page))


def statement_file(filing_summary: str, statement: Statement) -> str | None:
    """The R page holding the statement, from FilingSummary.xml; None when it lists none as HTML
    (filings before about 2011 were rendered as XML)."""
    combined = None
    for report in _REPORT.findall(filing_summary):
        name = re.search(r"<ShortName>(.*?)</ShortName>", report, re.S)
        page = re.search(r"<HtmlFileName>(.*?)</HtmlFileName>", report)
        category = re.search(r"<MenuCategory>(.*?)</MenuCategory>", report)     # none in the oldest filings
        if category and category.group(1) != "Statements":
            continue                            # a note or schedule about the statement
        if not page or not name:
            continue
        heading = html.unescape(name.group(1)).lower()
        if _names(statement, heading):
            return page.group(1).strip()
        if combined is None and statement.combined and "parenthetical" not in heading and statement.combined.search(heading):
            combined = page.group(1).strip()
    return combined


def _names(statement: Statement, heading: str) -> bool:
    return "parenthetical" not in heading and bool(statement.heading.search(heading))


def segment_totals(page: str, concepts: Collection[str], period_end: str, months: int | None = None) -> dict[str, float]:
    """concept -> its USD value at `period_end` (YYYY-MM-DD) on a rendered statement, over the `months` to it when given,
    for the `concepts` the page states. A concept stated undivided takes that value; one stated only per member of a
    single axis (Berkshire's debt per ProductOrServiceAxis segment) takes the members' sum, without the members that
    are themselves subtotals of others (Meritage's homebuilding = home closings + land).
    Choice: members of several axes, or of the co-registrant axis, are not summed: they need not add
    up to the filer's total. Nor are members of which one may be a subtotal, but not surely."""
    durations = column_months(page)
    end = _iso_date(period_end)
    column = next((i for i, day in enumerate(column_dates(page))
                   if day == end and (months is None or durations[i:i + 1] == [months])), None)
    if column is None:
        return {}
    factor = scale(page, "$")
    undivided: dict[str, float] = {}
    parts: dict[str, dict[str, list[float]]] = {}       # concept -> section -> its value in every column, 0 when blank
    axes: dict[str, set[str]] = {}
    for row in rows(page):
        if row.concept not in concepts:
            continue
        numbers = [number(text) for text in values(row)]
        if row.section:
            parts.setdefault(row.concept, {}).setdefault(row.section, [value or 0 for value in numbers])
            axes.setdefault(row.concept, set()).add(row.section_ref.split("=")[0])
        elif column < len(numbers) and numbers[column] is not None:
            undivided.setdefault(row.concept, numbers[column] * factor)
    totals = dict(undivided)
    for concept, by_section in parts.items():
        concept_axes = axes[concept]
        if concept not in totals and len(concept_axes) == 1 and not concept_axes & set(IGNORED_AXES) and _side_by_side(by_section):
            total = _sum_of_parts(list(by_section.values()), column)
            if total is not None:
                totals[concept] = total * factor
    return totals


def _side_by_side(sections: Collection[str]) -> bool:
    """The sections differ in one member only: "Operating Segments | Automotive" and "Operating Segments | Ford Credit",
    but not "Operating Segments" and one of its parts."""
    captions = [section.split(" | ") for section in sections]
    return len({len(caption) for caption in captions}) == 1 and sum(len(set(part)) > 1 for part in zip(*captions)) <= 1


def _sum_of_parts(members: list[list[float]], column: int) -> float | None:
    """The members' total in `column`, each member a row of values, without those that are subtotals. None when there is
    nothing to add, or when one left equals another or the sum of others there: it may be a subtotal whose parts are not
    where `_without_subtotals` finds them, and a doubled total is worse than none. A subtotal
    one of whose parts the page does not show at all cannot be told, and would be counted with the others."""
    if len({len(member) for member in members}) != 1 or column >= len(members[0]):
        return None
    amounts = [member[column] for member in _without_subtotals([m for m in members if any(m)]) if member[column]]
    if not amounts or len(amounts) > MOST_PARTS:
        return None
    for i, amount in enumerate(amounts):
        sums = [0.0]
        for other in amounts[:i] + amounts[i + 1:]:
            sums += [total + other for total in sums]
        if any(_same(amount, total) for total in sums[1:]):
            return None
    return sum(amounts)


def _without_subtotals(members: list[list[float]]) -> list[list[float]]:
    """The members less those equal to the sum of two or more rows right after or right before them, in every column
    and over at least two: in one alone, figures can add up by chance."""
    def is_subtotal(i: int) -> bool:
        runs = [members[i + 1:stop] for stop in range(i + 3, len(members) + 1)]
        runs += [members[start:i] for start in range(i - 1)]
        return len(members[i]) > 1 and any(
            all(_same(total, sum(parts)) for total, parts in zip(members[i], zip(*run))) for run in runs)
    for i in range(len(members)):
        if is_subtotal(i):
            return _without_subtotals(members[:i] + members[i + 1:])
    return members


def _same(total: float, parts: float) -> bool:
    return abs(total - parts) <= 1      # the figures shown are rounded


def undivided(page: str, concepts: Collection[str]) -> set[str]:
    """Those of `concepts` that a rendered statement gives an amount for the whole company."""
    return {row.concept for row in rows(page)
            if row.concept in concepts and not row.section and any(number(text) is not None for text in values(row))}


def states_sales_by_part_only(page: str) -> bool:
    """The page's sales are one tag split by member. With a second split tag, a single part, or a revenue line for the
    whole company, the split one is not all of its sales; unless that line is the company's own total of sales and other
    income, up to a tenth larger (APA's "Total revenues and other", with gains on sales of assets)."""
    lines = [(row, amounts) for row in rows(page) if _SALES_CONCEPT.search(row.concept)
             and any(amounts := [number(text) or 0 for text in values(row)])]
    split = [(row, amounts) for row, amounts in lines if row.section]
    if len({row.concept for row, _ in split}) != 1 or len({row.section for row, _ in split}) < 2:
        return False
    whole = [amounts for row, amounts in lines if not row.section]
    if not whole:
        return True
    largest = max(split, key=lambda line: line[1][0])[1]        # a total among the members (APA's "Oil and gas")
    others = [amounts for _, amounts in split if amounts is not largest]
    return (all(_same(total, sum(parts)) for total, parts in zip(largest, zip(*others)))
            and all(line[0] <= largest[0] * _WITH_OTHER_INCOME for line in whole))


def _report_table(page: str) -> str:
    """The report itself, without the definitions SEC appends after it."""
    start = page.find("<table")
    end = page.find("</table>", start)
    return page[start:end] if start >= 0 and end >= 0 else page


def _iso_date(text: str) -> date:
    return datetime.strptime(text, "%Y-%m-%d").date()


def _date(text: str) -> date | None:
    """'Dec. 31, 2022 USD ($)' -> 2022-12-31."""
    found = _DATE.search(text)
    try:
        return datetime.strptime(found.group(0).replace(".", "").replace("Sept ", "Sep "), "%b %d, %Y").date() if found else None
    except ValueError:
        return None
