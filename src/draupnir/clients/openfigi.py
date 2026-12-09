"""OpenFIGI client: US tickers for the CUSIPs and ISINs in a fund's N-PORT schedule, which names
securities but rarely gives a ticker.

API documentation: https://www.openfigi.com/api/documentation (this client uses v3/mapping). A free key
(https://www.openfigi.com/api) allows 100 identifiers a request instead of 10; it travels in a header and
never appears in error messages.
"""

import requests

MAPPING = "https://api.openfigi.com/v3/mapping"
TIMEOUT_SECONDS = 20
ID_TYPES = {"cusip": "ID_CUSIP", "isin": "ID_ISIN"}


def tickers(identifiers: list[tuple[str, str]], api_key: str | None = None) -> list[str | None]:
    """The US composite ticker for each (kind, value) identifier, kind "cusip" or "isin", in the same order;
    None where OpenFIGI has none. Bloomberg's share-class slash becomes a dot ("BRK/B" -> "BRK.B").
    Raises requests.RequestException when OpenFIGI is unreachable or refuses the request."""
    headers = {"X-OPENFIGI-APIKEY": api_key} if api_key else {}
    batch = 100 if api_key else 10
    found: list[str | None] = []
    for start in range(0, len(identifiers), batch):
        jobs = [{"idType": ID_TYPES[kind], "idValue": value, "exchCode": "US"}
                for kind, value in identifiers[start:start + batch]]
        response = requests.post(MAPPING, json=jobs, headers=headers, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        for result in response.json():
            ticker = next((match.get("ticker") for match in result.get("data", []) if match.get("ticker")), None)
            found.append(ticker.replace("/", ".") if ticker else None)
    return found
