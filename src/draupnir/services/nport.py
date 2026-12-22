"""SEC Form N-PORT: a fund's schedule of investments, filed every quarter. Pure: parses the XML.

A filing (primary_doc.xml) names the fund (genInfo), its net assets (fundInfo) and every position
(invstOrSec): issuer, CUSIP/ISIN (a ticker only when the filer gives one), shares or principal held,
value in USD and percent of net assets; for debt its maturity, coupon and default status (debtSec), and
for the fund its interest-rate risk (curMetrics: DV01 by maturity, per currency). Funds file monthly, but only each fiscal quarter's last month
is made public, about 60 days after it ends.
"""

import logging
import xml.etree.ElementTree as ET   # Python's bundled expat refuses entity-expansion attacks
from datetime import date

from draupnir.models.errors import AnalysisError
from draupnir.models.fund import FundHoldings, Holding

log = logging.getLogger(__name__)

NO_VALUE = {"", "N/A", "NONE", "000000000"}


def parse(xml: str, accession: str, filed: date | None = None) -> FundHoldings:
    """The schedule of investments in an N-PORT filing's primary document."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise AnalysisError(f"N-PORT filing {accession} is not readable XML: {exc}") from None
    _strip_namespaces(root)
    info, fund = root.find("formData/genInfo"), root.find("formData/fundInfo")
    if info is None or fund is None:
        raise AnalysisError(f"N-PORT filing {accession} has no fund information.")
    try:
        report_date = date.fromisoformat(_text(info, "repPdDate") or "")
        net_assets = float(_text(fund, "netAssets") or "")
    except ValueError:
        raise AnalysisError(f"N-PORT filing {accession} has no report date or net assets.") from None
    series = _text(info, "seriesName")
    name = series if series and series.upper() not in NO_VALUE else _text(info, "regName") or ""
    holdings = tuple(_holding(element) for element in root.iterfind("formData/invstOrSecs/invstOrSec"))
    return FundHoldings(name, report_date, net_assets, holdings, accession, filed, _dv01(fund))


def _dv01(fund: ET.Element) -> float | None:
    """The fund's DV01 summed over maturities and currencies; None when it reports none."""
    points = [element.attrib for element in fund.iterfind("curMetrics/curMetric/intrstRtRiskdv01")]
    if not points:
        return None
    return sum(_number(value) for attributes in points for value in attributes.values())


def _holding(element: ET.Element) -> Holding:
    ids = element.find("identifiers")
    category = element.find("assetConditional")   # "other" categories carry the code as an attribute
    return Holding(
        name=_text(element, "name") or "",
        title=_text(element, "title") or "",
        cusip=_identifier(_text(element, "cusip")),
        isin=_identifier(ids.find("isin").get("value") if ids is not None and ids.find("isin") is not None else None),
        ticker=_us_ticker(element, ids),
        balance=_number(_text(element, "balance")),
        units=_text(element, "units") or "",
        value_usd=_number(_text(element, "valUSD")),
        weight=_number(_text(element, "pctVal")) / 100,
        asset_category=_text(element, "assetCat") or (category.get("assetCat", "") if category is not None else ""),
        country=_identifier(_text(element, "invCountry")),
        issuer_category=_identifier(_text(element, "issuerCat"))
                        or (issuer.get("issuerCat") if (issuer := element.find("issuerConditional")) is not None else None),
        **_debt(element.find("debtSec")),
    )


def _us_ticker(element: ET.Element, ids: ET.Element | None) -> str | None:
    """The filed ticker of a US security. A foreign one's is often its home exchange's, which can be another company's
    in the US (Roche is filed as ROP, Roper's ticker): left out, for services/fund.with_tickers to look up."""
    filed = ids.find("ticker") if ids is not None else None
    if filed is None:
        return None
    isin = ids.find("isin")
    code = _identifier(isin.get("value")) if isin is not None else None
    country = code[:2] if code else _identifier(_text(element, "invCountry"))
    return _identifier(filed.get("value")) if country in (None, "US") else None


def _debt(debt: ET.Element | None) -> dict:
    if debt is None:
        return {}
    try:
        maturity = date.fromisoformat(_text(debt, "maturityDt") or "")
    except ValueError:
        maturity = None
    rate = _text(debt, "annualizedRt")
    return {"maturity": maturity, "coupon": _number(rate) / 100 if rate else None,
            "in_default": (_text(debt, "isDefault") or "").upper() == "Y"}


def _strip_namespaces(root: ET.Element) -> None:
    for element in root.iter():
        if "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]


def _text(element: ET.Element, path: str) -> str | None:
    found = element.find(path)
    return found.text.strip() if found is not None and found.text else None


def _identifier(value: str | None) -> str | None:
    return None if value is None or value.strip().upper() in NO_VALUE else value.strip()


def _number(value: str | None) -> float:
    try:
        return float(value) if value else 0.0
    except ValueError:
        log.warning("N-PORT number %r is not a number; counted as 0", value)
        return 0.0
