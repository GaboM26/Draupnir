"""Generic helpers with no Draupnir domain knowledge. Add only when shared by 2+ modules."""

from datetime import date, datetime


def parse_data_date(value: str) -> date:
    return datetime.strptime(value, "%Y%m%d").date()


def cents(amount: float) -> float:
    """Round to cents. Models round every intermediate amount, so each displayed step can be
    recomputed by hand from the steps before it."""
    return round(amount, 2)
