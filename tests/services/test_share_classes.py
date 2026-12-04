import pytest

from draupnir.models.errors import AnalysisError
from draupnir.services import share_classes
from draupnir.services.share_classes import ShareClass


def _row(name, *values, css="ro", defref=""):
    cells = "".join(f'<td class="{"nump" if v[:1].isdigit() else "text"}">{v}<span></span></td>' for v in values)
    return f'<tr class="{css}"><td class="pl"><a onclick="Show.showAR(this, \'defref_{defref}\')">{name}</a></td>{cells}</tr>'


def cover(title, *rows):
    return f'<table class="report"><tr><th class="tl"><div><strong>{title}</strong></div></th></tr>{"".join(rows)}</table>'


SHARES, SYMBOL = "dei_EntityCommonStockSharesOutstanding", "dei_TradingSymbol"


def test_cover_page_classes_with_their_symbols():   # Berkshire's 2026 10-Q, symbols after or before counts
    page = cover("Cover - shares",
                 _row("Trading Symbol", "BRKA", defref=SYMBOL),                    # entity level: no class
                 _row("Common Class A [Member]", "", css="rh"),
                 _row("Entity Common Stock, Shares Outstanding", "", "480,476", defref=SHARES),
                 _row("Trading Symbol", "BRK.A", defref=SYMBOL),
                 _row("Common Class B", "", css="rh"),
                 _row("Trading Symbol", "BRK.B", defref=SYMBOL),
                 _row("Entity Common Stock, Shares Outstanding", "", "1,403,805,594", defref=SHARES),
                 _row("M 1.125 Senior Notes Due 2027 [Member]", "", css="rh"),      # notes: no count, dropped
                 _row("Trading Symbol", "BRK27", defref=SYMBOL),
                 '<tr><td>Name:</td><td>dei_EntityCommonStockSharesOutstanding</td></tr>')  # footnote, not data
    assert share_classes.parse_cover_page(page) == (ShareClass("class a", 480476.0, "BRK.A"),
                                                    ShareClass("class b", 1403805594.0, "BRK.B"))


def test_cover_page_in_millions_and_with_unnamed_columns():
    millions = cover("COVER PAGE - shares <br>shares in Millions",
                     _row("Class A", "", css="rh"), _row("Entity Common Stock, Shares Outstanding", "", "5,888", defref=SHARES))
    assert share_classes.parse_cover_page(millions) == (ShareClass("class a", 5.888e9),)
    columns = cover("Document and Entity Information",                              # older layout: a column per class
                    _row("Entity Common Stock, Shares Outstanding", "", "674,605,171", "1,467,762,401", defref=SHARES))
    assert [c.shares for c in share_classes.parse_cover_page(columns)] == [674605171.0, 1467762401.0]


def test_class_weights_from_prices():
    classes = [ShareClass("class a", 480476.0, "BRK.A"), ShareClass("class b", 1.4e9, "BRK.B"),
               ShareClass("heico", 5.0, "XYZ")]
    prices = {"brk.b": 500.0, "BRK.A": 751_600.0, "XYZ": 600.0}                     # 1,503.2 -> 1,500; 1.2 -> equal
    assert share_classes.class_weights(classes, "brk.b", prices.__getitem__) == {"class a": 1500.0}

    def no_price(symbol):
        if symbol != "brk.b":
            raise AnalysisError("none")
        return 500.0
    assert share_classes.class_weights(classes, "brk.b", no_price) == {}           # unpriced class counts as 1
    assert share_classes.class_weights(classes, "meta", prices.__getitem__) == {}  # ticker's class not on the page
    a_view = share_classes.class_weights(classes, "brk.a", {"brk.a": 751_600.0, "BRK.B": 500.0, "XYZ": 600.0}.__getitem__)
    assert a_view["class b"] == pytest.approx(1 / 1500)
    assert share_classes.equivalent_shares(classes[:2], {"class a": 1500.0}) == 480476.0 * 1500 + 1.4e9
