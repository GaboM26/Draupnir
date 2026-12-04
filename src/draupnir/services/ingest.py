"""SEC companyfacts JSON -> normalized company and financial rows. Pure: no network, no database.

  parse_company   one company's submissions + companyfacts JSON -> company row and statement rows
  to_quarterly    single-quarter values from cumulative ones

companyfacts holds every value a company tagged in its 10-K/10-Q filings, consolidated figures only
(segment and co-registrant values are not in it). Each value carries the filing it came from (`accn`)
and that filing's fiscal year and period (`fy`, `fp`). For every filing we keep the values for the
period the filing covers, mirroring how a single filing's statements read, then derive
single-quarter values across filings. Choice: a value a filing does not report for its own period
(e.g. tagged only per co-registrant, which companyfacts leaves out) is taken from the earliest later
filing that reports the same period as a comparative; other comparatives are dropped.

Per-share figures and share counts are restated to today's share basis: each filing's values are
adjusted for every stock split after the filing date (a filing already reflects splits before it,
ASC 260). This happens before quarterly derivation, so Q4 = year - nine months stays consistent
across a split, and the figures match split-adjusted market prices.

Statements are built from services/tag_map.csv: only mapped tags are loaded, each on its mapped
statement, in map order. Text columns such as `qtrs` use string semantics ("0" = single quarter /
instant).
"""

import re
from collections.abc import Sequence
from datetime import date
from importlib import resources

import pandas as pd

from draupnir.models.financial import FINANCIAL_COLUMNS
from draupnir.services import industry

FORMS = ("10-K", "10-Q")
SHARES_TAG = "EntityCommonStockSharesOutstanding"   # dei cover-page fact
BALANCE_SHEET_SHARES_TAG = "CommonStockSharesOutstanding"   # us-gaap fallback, all classes together
SHARES_TAG_SEC = "Entity Common Stock Shares Outstanding"
SHARES_NAME = "Shares Outstanding"
NON_ADDITIVE_IS_TAGS = (  # Q4 values of these are never derived by subtracting Q3
    "Weighted Average Number Of Shares Outstanding Basic",
    "Weighted Average Number Of Diluted Shares Outstanding",
)
_CAMEL = re.compile(r"([a-z])([A-Z])")
_DAYS_PER_QUARTER = 91.3
_FP_ORDER = {"Q1": 1, "Q2": 2, "Q3": 3, "FY": 4}


def load_tag_map() -> pd.DataFrame:
    """Our SEC tag -> statement and display name map (services/tag_map.csv)."""
    with resources.files("draupnir.services").joinpath("tag_map.csv").open(encoding="utf-8") as f:
        return pd.read_csv(f, dtype=str, keep_default_na=False)


# --- companyfacts --------------------------------------------------------------------------


def parse_company(submissions: dict, facts: dict, tag_map: pd.DataFrame, ticker: str,
                  splits: Sequence[tuple[date, float]] = ()) -> tuple[dict, pd.DataFrame]:
    """(company row, statement rows) for one company.

    `submissions` and `facts` are SEC's JSON for the company (data.sec.gov submissions and
    companyfacts); `splits` its stock splits as (date, ratio), e.g. (2020-08-31, 4.0). The company
    row's form/period/fy/fp describe the latest 10-K or 10-Q that has statement values.
    """
    cik = int(submissions["cik"])
    entries = _current_period_entries(facts, tag_map)
    rows = _restate_for_splits(_financial_rows(entries, _shares(facts, entries), cik), splits)
    financials = _quarterly(rows.drop(columns="_filed", errors="ignore"))
    company = _company_row(submissions, ticker, entries)
    return company, financials


def _current_period_entries(facts: dict, tag_map: pd.DataFrame) -> pd.DataFrame:
    """Mapped 10-K/10-Q values dated on their filing's period end, one filing per fiscal period."""
    gaap = facts.get("facts", {}).get("us-gaap", {})
    records = []
    for line, mapped in enumerate(tag_map.itertuples(index=False)):
        fact = gaap.get(mapped.tag)
        if fact is None:
            continue
        for uom, values in fact.get("units", {}).items():
            for value in values:
                if value.get("form") in FORMS and value.get("fy") and value.get("fp") in _FP_ORDER:
                    records.append({
                        "accn": value["accn"], "form": value["form"], "filed": value["filed"],
                        "fy": str(value["fy"]), "fp": value["fp"],
                        "start": value.get("start"), "end": value["end"], "val": value["val"], "uom": uom,
                        "tag": mapped.tag, "label": fact.get("label") or mapped.name, "stmt": mapped.stmt,
                        "name": mapped.name, "line_item": mapped.line_item, "line": f"{line:03d}",
                    })
    entries = pd.DataFrame(records)
    if entries.empty:
        return entries
    entries["qtrs"] = [_quarters(start, end) for start, end in zip(entries["start"], entries["end"])]
    entries["value_filed"] = entries["filed"]   # when the value itself was filed (differs for comparatives)

    # A filing covers the period ending on the latest date it reports; older dates are comparatives.
    is_current = entries["end"] == entries.groupby("accn")["end"].transform("max")
    current, comparatives = entries[is_current], entries[~is_current]
    # One filing per fiscal period: an amended or re-filed report replaces the earlier one.
    latest_accn = current.sort_values("filed", kind="stable").groupby(["fy", "fp"])["accn"].last()
    current = current[current["accn"].isin(set(latest_accn))]

    # Values a filing lacks, from later filings' comparatives for the same period (earliest first).
    filings = current.drop_duplicates("accn")[["accn", "form", "filed", "fy", "fp", "end"]]
    fills = comparatives.drop(columns=["accn", "form", "filed", "fy", "fp"]).merge(filings, on="end")
    fills = fills[fills["value_filed"] > fills["filed"]].sort_values("value_filed", kind="stable")
    entries = pd.concat([current, fills], ignore_index=True)
    entries = entries[[_kept(stmt, fp, qtrs) for stmt, fp, qtrs in zip(entries["stmt"], entries["fp"], entries["qtrs"])]]
    return entries.drop_duplicates(["accn", "stmt", "tag", "qtrs"])


def _quarters(start: str | None, end: str) -> str | None:
    """Duration in quarters as text: "0" for an instant, "1".."4" for 3..12 months, else None."""
    if not isinstance(start, str):
        return "0"
    quarters = round((pd.Timestamp(end) - pd.Timestamp(start)).days / _DAYS_PER_QUARTER)
    return str(quarters) if 1 <= quarters <= 4 else None


def _kept(stmt: str, fp: str, qtrs: str | None) -> bool:
    """The durations a filing's statement keeps: balance sheet instants; income statement for the
    quarter and year to date; cash flow year to date (plus instants such as ending cash)."""
    if qtrs is None:
        return False
    if stmt == "BS":
        return qtrs == "0"
    year_to_date = "4" if fp == "FY" else fp[1]
    if stmt == "IS":
        return qtrs == year_to_date or (fp != "FY" and qtrs == "1")
    return qtrs in (year_to_date, "0")


def _shares(facts: dict, entries: pd.DataFrame) -> dict[str, float]:
    """Shares outstanding from each kept filing's cover page: accn -> shares.

    The cover page gives the count on a date shortly after the period end. Choice: when a filing
    lists several values on its latest cover date, they are summed. Choice: a filing whose cover
    count is not in companyfacts (companies with several share classes report one per class, and
    companyfacts keeps only undivided totals) falls back to the balance sheet's
    CommonStockSharesOutstanding on the period end date.
    """
    if entries.empty:
        return {}
    period_end = entries.drop_duplicates("accn").set_index("accn")["end"]
    units = facts.get("facts", {})
    cover = units.get("dei", {}).get(SHARES_TAG, {}).get("units", {}).get("shares", [])
    values = pd.DataFrame([v for v in cover if v.get("accn") in period_end.index])
    shares = {}
    if not values.empty:
        values = values[values["end"] == values.groupby("accn")["end"].transform("max")]
        shares = values.drop_duplicates(["accn", "val"]).groupby("accn")["val"].sum().astype(float).to_dict()
    balance = units.get("us-gaap", {}).get(BALANCE_SHEET_SHARES_TAG, {}).get("units", {}).get("shares", [])
    for value in balance:
        accn = value.get("accn")
        if accn in period_end.index and accn not in shares and value.get("end") == period_end[accn]:
            shares[accn] = float(value["val"])
    return shares


def _financial_rows(entries: pd.DataFrame, shares: dict[str, float], cik: int) -> pd.DataFrame:
    if entries.empty:
        return pd.DataFrame(columns=list(FINANCIAL_COLUMNS))
    folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/"
    rows = pd.DataFrame({
        "tag_sec": entries["tag"].str.replace(_CAMEL, r"\1 \2", regex=True),
        "label_sec": entries["label"],
        "report": None,
        "line": entries["line"],
        "stmt": entries["stmt"],
        "data_date": entries["end"].str.replace("-", "", regex=False),
        "fy": entries["fy"],
        "fq": entries["fp"],
        "qtrs": entries["qtrs"],
        "uom": entries["uom"],
        "tag_renamed": entries["name"],
        "value": entries["val"].astype(float),
        "line_item": entries["line_item"],
        "url": folder + entries["accn"].str.replace("-", "", regex=False),
        "cik_id": str(cik),
        "_accn": entries["accn"],
        "_filed": entries["value_filed"],
    })
    share_rows = []
    for accn, filing in rows.groupby("_accn", sort=False):
        if accn in shares:
            first = filing.iloc[0]
            share_rows.append({
                **first.to_dict(), "tag_sec": SHARES_TAG_SEC, "label_sec": "Entity Common Stock, Shares Outstanding",
                "line": "999", "stmt": "BS", "qtrs": "0", "uom": "shares", "tag_renamed": SHARES_NAME,
                "value": shares[accn], "line_item": "no",
            })
    return pd.concat([rows, pd.DataFrame(share_rows)], ignore_index=True)


def _restate_for_splits(rows: pd.DataFrame, splits: Sequence[tuple[date, float]]) -> pd.DataFrame:
    """Per-share values divided, share counts multiplied, by the splits after the date each value was filed."""
    if rows.empty or not splits:
        return rows
    filed = pd.to_datetime(rows["_filed"]).dt.date
    factor = pd.Series(1.0, index=rows.index)
    for day, ratio in splits:
        factor[filed < day] *= ratio
    per_share = rows["uom"].str.endswith("/shares")
    shares = rows["uom"] == "shares"
    rows = rows.copy()
    rows.loc[per_share, "value"] = rows.loc[per_share, "value"] / factor[per_share]
    rows.loc[shares, "value"] = rows.loc[shares, "value"] * factor[shares]
    return rows


def _quarterly(rows: pd.DataFrame) -> pd.DataFrame:
    """Run `to_quarterly` filing by filing in fiscal order, each with the filings before it as history."""
    if rows.empty:
        return rows.reindex(columns=list(FINANCIAL_COLUMNS))
    order = rows["fy"].astype(int) * 10 + rows["fq"].map(_FP_ORDER)
    done = []
    history = pd.DataFrame(columns=list(FINANCIAL_COLUMNS))
    for _, filing in rows.assign(_order=order).sort_values("_order", kind="stable").groupby("_accn", sort=False):
        quarterly = to_quarterly(filing[list(FINANCIAL_COLUMNS)], history)
        done.append(quarterly)
        history = pd.concat([history, quarterly], ignore_index=True)
    return pd.concat(done, ignore_index=True) if done else pd.DataFrame(columns=list(FINANCIAL_COLUMNS))


def _company_row(submissions: dict, ticker: str, entries: pd.DataFrame) -> dict:
    addresses = submissions.get("addresses", {})
    business, mailing = addresses.get("business") or {}, addresses.get("mailing") or {}
    sic = int(submissions["sic"]) if submissions.get("sic") else None
    company = {
        "cik_id": int(submissions["cik"]), "ticker": ticker, "name": submissions.get("name"),
        "ein": submissions.get("ein"), "sic": sic, "fye": submissions.get("fiscalYearEnd"),
        "sic_description": submissions.get("sicDescription") or None, "sector": industry.sector(sic),
        "bas1": business.get("street1"), "bas2": business.get("street2"), "cityba": business.get("city"),
        "stprba": business.get("stateOrCountry"), "zipba": business.get("zipCode"),
        "countryba": business.get("country") or ("US" if business.get("stateOrCountry") else None),
        "baph": submissions.get("phone"),
        "mas1": mailing.get("street1"), "mas2": mailing.get("street2"), "cityma": mailing.get("city"),
        "stprma": mailing.get("stateOrCountry"), "zipma": mailing.get("zipCode"), "countryma": mailing.get("country"),
        "stprinc": submissions.get("stateOfIncorporation"),
    }
    if not entries.empty:
        latest = entries.assign(_order=entries["fy"].astype(int) * 10 + entries["fp"].map(_FP_ORDER))
        latest = latest.sort_values(["_order", "filed"], kind="stable").iloc[-1]
        company.update(form=latest["form"], adsh=latest["accn"], period=int(latest["end"].replace("-", "")),
                       fy=int(latest["fy"]), fp=latest["fp"], filed=latest["filed"])
    return company


# --- quarterly values ----------------------------------------------------------------------


def to_quarterly(final: pd.DataFrame, history: pd.DataFrame) -> pd.DataFrame:
    """Add single-quarter rows (qtrs "0") derived from cumulative figures.

    `history` holds earlier loads' financial rows (fiscal years >= this year - 2). Cash flow
    Q2/Q3 values are reported year-to-date and income statement Q4 only as the full year, so
    the prior quarter's cumulative value is subtracted. Fiscal-year filings are split into a
    "Q4" copy and an "FY" copy.
    """
    history = history[~history["qtrs"].isin(["0", "4"])]
    staged = []
    for _, rows in final.groupby("cik_id", sort=False):
        staged.extend(_stage_company(rows))
    if not staged:
        return pd.DataFrame(columns=list(FINANCIAL_COLUMNS))
    staged_df = pd.concat(staged, ignore_index=True)

    history_by_cik = {cik: rows for cik, rows in history.groupby("cik_id", sort=False)}
    adjusted = []
    for cik, rows in staged_df.groupby("cik_id", sort=False):
        derived = _derive_single_quarters(rows, history_by_cik.get(cik))
        if derived is not None:
            adjusted.append(derived)

    out = pd.concat([staged_df, *adjusted], ignore_index=True)
    out = out.drop_duplicates(["stmt", "cik_id", "tag_sec", "tag_renamed", "fy", "fq", "qtrs", "value"])
    for column in ("tag_sec", "label_sec", "tag_renamed"):
        out[column] = out[column].str.lstrip(" ")
    cf_q1 = out[(out["stmt"] == "CF") & (out["fq"] == "Q1") & (out["qtrs"] == "1")].assign(qtrs="0")
    out = pd.concat([out, cf_q1], ignore_index=True)
    return out.sort_values(["cik_id", "stmt", "fq", "line"], kind="stable").reset_index(drop=True)


def _stage_company(rows: pd.DataFrame) -> list[pd.DataFrame]:
    rows = rows[rows["tag_sec"].notna()].copy()
    if rows.empty:
        return []
    fq = rows["fq"].iloc[0]
    quarter = rows["qtrs"].max()
    if fq not in ("Q1", "Q2", "Q3", "FY"):
        return []
    if fq != "FY" and fq.replace("Q", "", 1) != quarter and quarter != "0":
        return []
    is_rows = rows.loc[rows["stmt"] == "IS", "qtrs"]
    cf_rows = rows.loc[rows["stmt"] == "CF", "qtrs"]
    is_quarter = is_rows.max() if len(is_rows) else None
    cf_quarter = cf_rows.max() if len(cf_rows) else None
    if quarter > "4":
        return []
    if is_quarter is not None and cf_quarter is not None and is_quarter != cf_quarter and cf_quarter != "0":
        return []
    if quarter == "4" and fq != "FY":
        return []
    fiscal_year = None
    if (quarter == "4" and fq == "FY") or (quarter == "0" and fq == "FY" and is_quarter is None):
        fiscal_year = rows[rows["qtrs"].isin(["0", "4"])].assign(fq="FY", qtrs="4")
        rows["fq"] = "Q4"
    rows.loc[(rows["stmt"] == "IS") & (rows["qtrs"] == "1"), "qtrs"] = "0"
    rows = rows.sort_values(["stmt", "line"], kind="stable")
    return [rows] if fiscal_year is None else [rows, fiscal_year]


def _derive_single_quarters(rows: pd.DataFrame, history: pd.DataFrame | None) -> pd.DataFrame | None:
    fq = rows["fq"].iloc[0]
    prior = {"Q2": "Q1", "Q3": "Q2", "Q4": "Q3"}.get(fq)
    if prior is None or history is None:
        return None
    history = history[(history["fy"] == rows["fy"].iloc[0]) & (history["fq"] == prior)]
    if history.empty:
        return None

    def prior_value(record, stmt, qtrs_ok):
        candidates = history[
            (history["tag_sec"] == record["tag_sec"])
            & (history["tag_renamed"] == record["tag_renamed"])
            & (history["stmt"] == stmt)
            & history["qtrs"].map(qtrs_ok)
        ]
        return candidates["value"].iloc[0] if len(candidates) == 1 else None

    records = rows.to_dict("records")
    for record in records:
        if record["fq"] != fq or record["qtrs"] == "0":
            continue
        if record["stmt"] == "CF":
            previous = prior_value(record, "CF", lambda q: q != "0")
        elif record["stmt"] == "IS" and fq == "Q4":
            if record["tag_sec"] in NON_ADDITIVE_IS_TAGS:
                continue
            same_line = [
                r["qtrs"] for r in records
                if r["fq"] == "Q4" and r["stmt"] == "IS" and r["tag_sec"] == record["tag_sec"]
                and r["tag_renamed"] == record["tag_renamed"]
            ]
            if min(same_line) == "0":
                continue  # a Q4-only value was already reported
            previous = prior_value(record, "IS", lambda q: q == "3")
        else:
            continue
        if previous is None:
            continue
        record["value"] = record["value"] - previous
        record["qtrs"] = "0"
    return pd.DataFrame(records, columns=rows.columns)
