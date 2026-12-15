from draupnir.models.errors import AnalysisError
from draupnir.models.search import FUND, STOCK, SearchHit
from draupnir.services import search

COMPANIES = [{"ticker": "brk-b", "name": "BERKSHIRE HATHAWAY INC"}, {"ticker": "bac", "name": "BANK OF AMERICA CORP"},
             {"ticker": "bac-pl", "name": "BANK OF AMERICA CORP"}, {"ticker": "spy", "name": "SPDR S&P 500 ETF TRUST"}]


def _find(text, *hits):
    return search.find(text, COMPANIES, lambda ticker: ticker == "voo", lambda _: hits)


def test_keeps_what_sec_lists_in_yahoos_order():
    hits = _find("bank", SearchHit("bac", "Bank of America", STOCK), SearchHit("bac-pl", "Bank of America", STOCK),
                 SearchHit("0700.hk", "Tencent", STOCK), SearchHit("voo", "Vanguard S&P 500", FUND))
    assert [h.ticker for h in hits] == ["bac", "voo"]              # no foreign listing, no preferred shares
    assert hits[1].kind == FUND


def test_the_exact_ticker_comes_first():
    other = SearchHit("bac", "Bank of America", STOCK)
    assert [h.ticker for h in _find("BRK.B", other)] == ["brk-b", "bac"]      # Yahoo missed it: taken from SEC's list
    spy = SearchHit("spy", "State Street SPDR S&P 500", FUND)
    assert _find("spy", other, spy) == [spy, other]                # found by Yahoo: its name and kind are kept


def test_without_yahoo_secs_list_is_searched():
    def down(_):
        raise AnalysisError("unreachable")
    found = search.find("ba", COMPANIES, lambda _: False, down)
    assert [h.ticker for h in found] == ["bac"]
    assert [h.ticker for h in search.find("hathaway", COMPANIES, lambda _: False, down)] == ["brk-b"]


def test_blank_text_finds_nothing():
    assert _find("  ", SearchHit("bac", "Bank of America", STOCK)) == []


def test_at_most_max_hits():
    companies = [{"ticker": f"a{i}", "name": "A"} for i in range(20)]
    hits = tuple(SearchHit(f"a{i}", "A", STOCK) for i in range(20))
    assert len(search.find("a", companies, lambda _: False, lambda _: hits)) == search.MAX_HITS
