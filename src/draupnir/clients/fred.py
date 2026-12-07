"""FRED (Federal Reserve Bank of St. Louis) client: Moody's seasoned Aaa corporate bond yield, which the
Graham growth formula divides by (services/graham.AaaYieldLookup).

FRED's API needs a free key (https://fred.stlouisfed.org/docs/api/api_key.html). API documentation:
https://fred.stlouisfed.org/docs/api/fred/ (this client uses fred/series/observations). The key travels in the
query string, so error messages here never include the URL or the underlying exception text.
"""

import functools
import math
import time
from datetime import date

import requests

from draupnir.models.errors import AnalysisError

OBSERVATIONS = "https://api.stlouisfed.org/fred/series/observations"
AAA_DAILY = "DAAA"              # Moody's Seasoned Aaa Corporate Bond Yield, daily, in percent
CACHE_SECONDS = 6 * 60 * 60     # the series updates once a day
TIMEOUT_SECONDS = 20


def aaa_yield(api_key: str) -> tuple[float, date]:
    """Latest Moody's Aaa yield as a fraction (5.31% -> 0.0531) and its date. Cached for six hours."""
    return _aaa_yield(api_key, int(time.time() // CACHE_SECONDS))


@functools.lru_cache(maxsize=4)
def _aaa_yield(api_key: str, _time_bucket: int) -> tuple[float, date]:
    params = {"series_id": AAA_DAILY, "api_key": api_key, "file_type": "json", "sort_order": "desc", "limit": 10}
    try:
        response = requests.get(OBSERVATIONS, params=params, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise AnalysisError(f"FRED is unreachable ({type(exc).__name__}); no Aaa bond yield.") from None
    if response.status_code != 200:
        raise AnalysisError(f"FRED refused the Aaa yield request (HTTP {response.status_code}); "
                            "check DRAUPNIR_FRED_API_KEY.")
    try:
        observations = response.json()["observations"]
    except (ValueError, KeyError, TypeError):
        raise AnalysisError("FRED's answer had no observations; no Aaa bond yield.") from None
    if not isinstance(observations, list):
        raise AnalysisError("FRED's answer had no observations; no Aaa bond yield.")
    for observation in observations:      # newest first; holidays are "."
        value = observation.get("value") if isinstance(observation, dict) else None
        if value in (None, "", "."):
            continue
        try:
            percent, day = float(value), date.fromisoformat(observation["date"])
        except (ValueError, TypeError, KeyError):
            percent = day = None
        if day is None or not math.isfinite(percent) or percent <= 0:   # the growth formula divides by it
            raise AnalysisError("FRED's answer had a malformed Aaa yield observation; no Aaa bond yield.")
        return round(percent / 100, 4), day
    raise AnalysisError("FRED has no recent Moody's Aaa yield.")
