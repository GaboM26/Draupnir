"""Models and statement tables -> JSON and CSV."""

import math
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import date
from enum import Enum

import numpy as np
import pandas as pd

from draupnir.models.financial import FINANCIAL_COLUMNS

EXPORT_COLUMNS = [c for c in FINANCIAL_COLUMNS if c != "cik_id"]


def statements_csv(statements: pd.DataFrame) -> str:
    return statements[EXPORT_COLUMNS].to_csv(index=False)


def statements_json(company: dict, ticker: str, fiscal_period: str, statements: pd.DataFrame) -> dict:
    """Request summary plus one list per column."""
    address = (
        f"{company['bas1']}, {company['cityba']}, {company['stprba']} {company['countryba']} {company['zipba']}"
    )
    frame = statements[EXPORT_COLUMNS].astype(object)
    frame = frame.where(frame.notna(), None)
    return {
        "request_summary": {
            "company": company["name"],
            "address": address,
            "ticker": ticker,
            "cik": str(company["cik_id"]),
            "ein": company.get("ein"),
            "fiscal_period": fiscal_period,
        },
        "financials": {column: frame[column].tolist() for column in EXPORT_COLUMNS},
    }


def to_json(value):
    """A model (dataclass) as JSON-ready data: its fields and its properties (gain, verdict, ...), so the frontend
    reads computed values instead of recomputing them. Dates are ISO text, enums their value, NaN and infinities
    null, integer mapping keys text (JSON keys are). Anything else raises TypeError: a new type gets a rule here,
    never a silent str()."""
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if is_dataclass(value) and not isinstance(value, type):
        data = {f.name: to_json(getattr(value, f.name)) for f in fields(value)}
        data.update({name: to_json(getattr(value, name)) for name in _properties(type(value))})
        return data
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, np.datetime64):
        return to_json(pd.Timestamp(value))
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (str, int)):
        return value
    if isinstance(value, Mapping):
        return {_key(key): to_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json(item) for item in value]
    if isinstance(value, pd.DataFrame):
        return [{column: to_json(item) for column, item in row.items()} for row in value.to_dict("records")]
    raise TypeError(f"No JSON form for {type(value).__name__}")


def _key(key) -> str:
    if isinstance(key, np.generic):
        key = key.item()
    if isinstance(key, bool) or not isinstance(key, (str, int)):
        raise TypeError(f"No JSON key form for {type(key).__name__}")
    return str(key)


def _properties(cls: type) -> list[str]:
    """Names of the properties a class defines or inherits, in definition order."""
    names = {}
    for klass in reversed(cls.__mro__):
        names.update({name: None for name, attr in vars(klass).items() if isinstance(attr, property)})
    return list(names)
