import pytest

from draupnir.services import industry


@pytest.mark.parametrize(("sic", "sector"), [
    (3571, "Information Technology"),    # AAPL, electronic computers
    (7372, "Information Technology"),    # MSFT, prepackaged software
    (3674, "Information Technology"),    # NVDA, semiconductors
    (2834, "Health Care"),               # JNJ, pharmaceutical preparations
    (2080, "Consumer Staples"),          # KO, beverages
    (6021, "Financials"),                # JPM, national commercial banks
    (6331, "Financials"),                # PGR, property and casualty insurance
    (6324, "Health Care"),               # UNH, hospital and medical service plans
    (2911, "Energy"),                    # XOM, petroleum refining
    (4911, "Utilities"),                 # NEE, electric services
    (6798, "Real Estate"),               # O, REIT
    (3711, "Consumer Discretionary"),    # TSLA, F, motor vehicles
    (5961, "Consumer Discretionary"),    # AMZN, catalog and mail-order
    (5331, "Consumer Staples"),          # WMT, variety stores
    (4813, "Communication Services"),    # T, telephone communications
])
def test_sector(sic, sector):
    assert industry.sector(sic) == sector


def test_no_sector():
    assert industry.sector(None) is None
    assert industry.sector(9995) is None   # non-operating establishments


def test_payment_companies_are_financials():
    assert industry.sector(7389) == "Industrials"                  # business services
    assert industry.sector(7389, 1403161) == "Financials"          # Visa, filed under it
    assert industry.sector(7372, 1512673) == "Financials"          # Block, filed under software
    assert industry.sector(7389, 1) == "Industrials"


def test_classification_from_sec_submissions():
    found = industry.classification({"cik": "320193", "sic": "3571", "sicDescription": "ELECTRONIC COMPUTERS"})
    assert (found.sector, found.industry) == ("Information Technology", "ELECTRONIC COMPUTERS")
    assert industry.classification({"cik": "1", "sic": "", "sicDescription": ""}) == type(found)(None, None)
    assert industry.classification({"cik": "1403161", "sic": "7389"}).sector == "Financials"     # Visa, by CIK


@pytest.mark.parametrize(("sic", "limit", "name"), [
    (7372, 35, "Software (System & Application)"),      # MSFT, PLTR
    (6021, 14, "Bank (Money Center)"),                  # the specific row, before the banks' own
    (6022, 13, "Banks (Regional)"),
    (3711, 25, "Auto & Truck"),                         # the source's 120 is Tesla's
    (4700, 25, "Travel and Freight Services"),          # BKNG, EXPE; XPO
    (4400, 25, "Cruise and Shipping Lines"),            # RCL, CCL; KEX
    (2670, 20, "Household and Paper Products"),         # KMB; AVY
    (3826, 30, "Healthcare Products"),
    (9995, industry.DEFAULT_MAX_PE, None),
    (None, industry.DEFAULT_MAX_PE, None),
])
def test_pe_limit(sic, limit, name):
    assert industry.pe_limit(sic) == (limit, name)


def test_every_pe_limit_row_is_usable():
    rows = industry._pe_limits()
    reached = {next(i for i, (low, high, *_) in enumerate(rows) if low <= sic <= high)
               for sic in range(100, 9000) if any(low <= sic <= high for low, high, *_ in rows)}
    assert reached == set(range(len(rows)))             # no row hidden behind an earlier, wider one
    assert all(limit > 0 for *_, limit in rows)
    covered = {sic for low, high, _ in industry._RANGES for sic in (low, high)}
    assert not [sic for sic in covered if industry.pe_limit(sic)[1] is None and sic not in (800, 899, 900, 999)]
