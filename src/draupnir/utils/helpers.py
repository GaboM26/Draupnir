"""Generic helpers with no Draupnir domain knowledge. Add only when shared by 2+ modules."""

from datetime import date, datetime
from pathlib import Path


def parse_data_date(value: str) -> date:
    return datetime.strptime(value, "%Y%m%d").date()


def cents(amount: float) -> float:
    """Round to cents. Models round every intermediate amount, so each displayed step can be
    recomputed by hand from the steps before it."""
    return round(amount, 2)


def data_file(name: str) -> Path:
    """A file of the repository's data/ directory; in an installed copy, the one packed inside the package."""
    package = Path(__file__).parents[1]
    packed = package / "data"
    return (packed if packed.is_dir() else package.parents[1] / "data") / name
