from datetime import date

import pytest

from draupnir.models.errors import AnalysisError
from draupnir.services import nport

FILING = """<?xml version="1.0" encoding="UTF-8"?>
<edgarSubmission xmlns="http://www.sec.gov/edgar/nport" xmlns:com="http://www.sec.gov/edgar/common">
  <headerData><submissionType>NPORT-P</submissionType></headerData>
  <formData>
    <genInfo>
      <regName>Example ETF Trust</regName>
      <seriesName>{series}</seriesName>
      <repPdEnd>2026-09-30</repPdEnd>
      <repPdDate>{report}</repPdDate>
    </genInfo>
    <fundInfo><totAssets>1010.0</totAssets><netAssets>1000.0</netAssets>
      <curMetrics>
        <curMetric><curCd>USD</curCd><intrstRtRiskdv01 period3Mon="-0.01" period1Yr="-0.1" period5Yr="-0.2" period10Yr="-0.1" period30Yr="-0.04"/></curMetric>
        <curMetric><curCd>EUR</curCd><intrstRtRiskdv01 period3Mon="0" period1Yr="0" period5Yr="-0.05" period10Yr="0" period30Yr="0"/></curMetric>
      </curMetrics>
    </fundInfo>
    <invstOrSecs>
      <invstOrSec>
        <name>Apple Inc</name><lei>HWUPKR0MPOU8FGXBT394</lei><title>Apple Inc</title><cusip>037833100</cusip>
        <identifiers><isin value="US0378331005"/><ticker value="AAPL"/></identifiers>
        <balance>2.00000000</balance><units>NS</units><curCd>USD</curCd><valUSD>500.00</valUSD>
        <pctVal>50.000000</pctVal><payoffProfile>Long</payoffProfile><assetCat>EC</assetCat>
        <issuerCat>CORP</issuerCat><invCountry>US</invCountry>
      </invstOrSec>
      <invstOrSec>
        <name>United States Treasury</name><lei>N/A</lei><title>US Treasury N/B</title><cusip>91282CAA9</cusip>
        <balance>100</balance><units>PA</units><curCd>USD</curCd><valUSD>98.5</valUSD><pctVal>9.85</pctVal>
        <assetCat>DBT</assetCat><issuerCat>UST</issuerCat><invCountry>US</invCountry>
        <debtSec><maturityDt>2031-11-15</maturityDt><couponKind>Fixed</couponKind><annualizedRt>4.25000000</annualizedRt>
          <isDefault>N</isDefault></debtSec>
      </invstOrSec>
      <invstOrSec>
        <name>S&amp;P 500 E-mini Future</name><lei>N/A</lei><title>Dec 2026 future</title><cusip>N/A</cusip>
        <identifiers><other otherDesc="ticker" value="ESZ6"/></identifiers>
        <balance>3</balance><units>NC</units><valUSD>-1.5</valUSD><pctVal>-0.15</pctVal>
        <assetConditional assetCat="OTHER" desc="future"/><invCountry>N/A</invCountry>
      </invstOrSec>
    </invstOrSecs>
  </formData>
</edgarSubmission>"""


def test_parses_fund_and_positions():
    fund = nport.parse(FILING.format(series="Example 500 ETF", report="2026-09-30"), "0000-26-1", date(2026, 11, 25))
    assert (fund.fund_name, fund.report_date, fund.net_assets, fund.filed) == (
        "Example 500 ETF", date(2026, 9, 30), 1000.0, date(2026, 11, 25))
    apple, treasury, future = fund.holdings
    assert (apple.ticker, apple.cusip, apple.isin, apple.balance, apple.units) == ("AAPL", "037833100", "US0378331005", 2.0, "NS")
    assert apple.weight == pytest.approx(0.5) and apple.is_common_stock and apple.country == "US"
    assert future.cusip is None and future.ticker is None and future.country is None   # "N/A" means none
    assert future.asset_category == "OTHER" and future.weight == pytest.approx(-0.0015)
    assert apple.maturity is None and not apple.is_debt and apple.issuer_category == "CORP"
    assert (treasury.maturity, treasury.coupon, treasury.in_default, treasury.issuer_category) == (
        date(2031, 11, 15), pytest.approx(0.0425), False, "UST")
    assert treasury.is_debt and fund.dv01 == pytest.approx(-0.5)      # summed over maturities and currencies


def test_trust_without_series_takes_registrant_name():
    assert nport.parse(FILING.format(series="N/A", report="2026-09-30"), "a").fund_name == "Example ETF Trust"


def test_unreadable_filing_is_a_message():
    with pytest.raises(AnalysisError, match="not readable XML"):
        nport.parse("<oops", "a")
    with pytest.raises(AnalysisError, match="no report date"):
        nport.parse(FILING.format(series="x", report=""), "a")


def test_a_foreign_securitys_filed_ticker_is_not_trusted():
    def filed(value, isin, country):
        import xml.etree.ElementTree as ET
        ids = (f'<isin value="{isin}"/>' if isin else "") + f'<ticker value="{value}"/>'
        return nport._holding(ET.fromstring(f"<invstOrSec><identifiers>{ids}</identifiers><balance>1</balance><valUSD>1</valUSD>"
                                            f"<pctVal>1</pctVal><invCountry>{country}</invCountry></invstOrSec>")).ticker

    assert filed("ROP", "CH1499059983", "CH") is None           # Roche; ROP is Roper in the US
    assert filed("BTO", None, "CA") is None
    assert filed("SHEL", "US7802593050", "GB") == "SHEL"        # an ADR is a US security
