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
_MONTHS = re.compile(r"(\d+) Months Ended")
_SPAN = re.compile(r'colspan="(\d+)"')
_SALES_CONCEPT = re.compile(r"^(?!.*Cost)(?=.*(Revenue|LeaseIncome|_Sales))")
NOT_VALUES = ('class="th"', 'class="fn"')  # a row's footnote-marker cells, between its values


@dataclass(frozen=True)
class Statement:
    """How to find one of a filing's statements among its R pages."""
    heading: re.Pattern[str]    # in its title, lower case
    usual_file: str             # where most filings have it


BALANCE_SHEET = Statement(re.compile("balance sheet|financial (position|condition)"), "R2.htm")   # after the cover page
INCOME_STATEMENT = Statement(
    re.compile(r"income statement|statements? of (consolidated |net )?(\(loss\) )?(operations|income|earnings|loss)"), "R4.htm")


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
    """Months each value column covers, in order, from the headings above the dates ("3 Months Ended" over two
    columns); [] when no heading gives one, as on a balance sheet."""
    for attributes, row in _ROW.findall(_report_table(page)):
        if not row.lstrip().startswith("<th"):
            break
        months: list[int | None] = []
        for a, c in _CELL.findall(row):
            if 'class="th"' in a:
                found, span = _MONTHS.search(text_of(c)), _SPAN.search(a)
                months += [int(found.group(1)) if found else None] * (int(span.group(1)) if span else 1)
        if any(months):
            return months
    return []


def is_statement(page: str, statement: Statement) -> bool:
    return _names(statement, title(page))


def statement_file(filing_summary: str, statement: Statement) -> str | None:
    """The R page holding the statement, from FilingSummary.xml; None when it lists none as HTML
    (filings before about 2011 were rendered as XML)."""
    for report in _REPORT.findall(filing_summary):
        name = re.search(r"<ShortName>(.*?)</ShortName>", report, re.S)
        page = re.search(r"<HtmlFileName>(.*?)</HtmlFileName>", report)
        category = re.search(r"<MenuCategory>(.*?)</MenuCategory>", report)     # none in the oldest filings
        if category and category.group(1) != "Statements":
            continue                            # a note or schedule about the statement
        if page and name and _names(statement, html.unescape(name.group(1)).lower()):
            return page.group(1).strip()
    return None


def _names(statement: Statement, heading: str) -> bool:
    return "parenthetical" not in heading and bool(statement.heading.search(heading))


def segment_totals(page: str, concepts: Collection[str], period_end: str, months: int | None = None) -> dict[str, float]:
    """concept -> its USD value at `period_end` (YYYY-MM-DD) on a rendered statement, over the `months` to it when given,
    for the `concepts` the page states. A concept stated undivided takes that value; one stated only per member of a
    single axis (Berkshire's debt per ProductOrServiceAxis segment) takes the members' sum, without the members that
    are themselves subtotals of others (Meritage's homebuilding = home closings + land).
    Choice: members of several axes, or of the co-registrant axis, are not summed: they need not add
    up to the filer's total."""
    durations = column_months(page)
    end = _iso_date(period_end)
    column = next((i for i, day in enumerate(column_dates(page))
                   if day == end and (months is None or durations[i:i + 1] == [months])), None)
    if column is None:
        return {}
    factor = scale(page, "$")
    undivided: dict[str, float] = {}
    parts: dict[str, dict[str, list[float | None]]] = {}     # concept -> section -> its value in every column
    axes: dict[str, set[str]] = {}
    for row in rows(page):
        if row.concept not in concepts:
            continue
        numbers = [number(text) for text in values(row)]
        if column >= len(numbers) or numbers[column] is None:
            continue
        if not row.section:
            undivided.setdefault(row.concept, numbers[column] * factor)
        else:
            parts.setdefault(row.concept, {}).setdefault(row.section, numbers)
            axes.setdefault(row.concept, set()).add(row.section_ref.split("=")[0])
    totals = dict(undivided)
    for concept, by_section in parts.items():
        concept_axes = axes[concept]
        if concept not in totals and len(concept_axes) == 1 and not concept_axes & set(IGNORED_AXES):
            totals[concept] = sum(member[column] for member in _without_subtotals(list(by_section.values()))) * factor
    return totals


def _without_subtotals(members: list[list[float | None]]) -> list[list[float | None]]:
    """The members, each a row of values, less those equal to the sum of two or more rows right after or right before
    them. Choice: that must hold in every column, to within the rounding of the figures shown, and over at least two
    columns: in one alone, small figures can add up by chance."""
    def is_subtotal(i: int) -> bool:
        runs = [members[i + 1:stop] for stop in range(i + 3, len(members) + 1)]
        runs += [members[start:i] for start in range(i - 1)]
        return any(len(members[i]) > 1 and any(members[i])
                   and all(abs((total or 0) - sum(value or 0 for value in column)) <= 1
                           for total, column in zip(members[i], zip(*run)))
                   for run in runs)
    for i in range(len(members)):
        if is_subtotal(i):
            return _without_subtotals(members[:i] + members[i + 1:])
    return members


def states_undivided_sales(page: str) -> bool:
    """The page has a revenue line for the whole company, under whichever tag: any split one is only a part of it."""
    return any(not row.section and _SALES_CONCEPT.search(row.concept) and any(number(text) for text in values(row))
               for row in rows(page))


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
