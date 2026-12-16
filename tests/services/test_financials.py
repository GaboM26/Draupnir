import pytest

from draupnir.models.errors import AnalysisError
from draupnir.services import financials


def test_peers_leave_the_company_out():
    assert financials.peer_set("JPM").tickers == ("c", "bac", "wfc", "axp", "v")
    assert financials.peer_set("wfc").tickers == ("jpm", "c", "bac", "axp", "v")
    assert financials.peer_set("jpm").outside_median == ("v",)


def test_only_financial_companies_are_compared():
    financials.require_financial("jpm", "Financials")
    with pytest.raises(AnalysisError, match="KO is not in the Financials sector"):
        financials.require_financial("ko", "Consumer Staples")
