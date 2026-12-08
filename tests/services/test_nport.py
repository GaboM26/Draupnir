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
    <fundInfo><totAssets>1010.0</totAssets><netAssets>1000.0</netAssets></fundInfo>
    <invstOrSecs>
      <invstOrSec>
        <name>Apple Inc</name><lei>HWUPKR0MPOU8FGXBT394</lei><title>Apple Inc</title><cusip>037833100</cusip>
        <identifiers><isin value="US0378331005"/><ticker value="AAPL"/></identifiers>
        <balance>2.00000000</balance><units>NS</units><curCd>USD</curCd><valUSD>500.00</valUSD>
        <pctVal>50.000000</pctVal><payoffProfile>Long</payoffProfile><assetCat>EC</assetCat>
        <issuerCat>CORP</issuerCat><invCountry>US</invCountry>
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
    apple, future = fund.holdings
    assert (apple.ticker, apple.cusip, apple.isin, apple.balance, apple.units) == ("AAPL", "037833100", "US0378331005", 2.0, "NS")
    assert apple.weight == pytest.approx(0.5) and apple.is_common_stock and apple.country == "US"
    assert future.cusip is None and future.ticker is None and future.country is None   # "N/A" means none
    assert future.asset_category == "OTHER" and future.weight == pytest.approx(-0.0015)


def test_trust_without_series_takes_registrant_name():
    assert nport.parse(FILING.format(series="N/A", report="2026-09-30"), "a").fund_name == "Example ETF Trust"


def test_unreadable_filing_is_a_message():
    with pytest.raises(AnalysisError, match="not readable XML"):
        nport.parse("<oops", "a")
    with pytest.raises(AnalysisError, match="no report date"):
        nport.parse(FILING.format(series="x", report=""), "a")
