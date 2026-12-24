"""Sector of a company from its SEC SIC code, named after the 11 GICS sectors.

SEC classifies every filer by a four-digit SIC code (AAPL: 3571, "Electronic Computers"). GICS, the
sector scheme investors usually quote, is licensed and not in SEC data, so this is our own mapping of
SIC ranges to GICS sector names. Choice: approximate by design; where SIC lumps together what GICS
splits, the larger group wins (SIC 7370-7379 computer services is Information Technology, though GICS
puts Alphabet and Meta in Communication Services).

Ranges are checked in order; the first that contains the code wins, so specific ranges come before
the broad ones they sit in.

A few companies are named one by one (_COMPANIES): payment networks and processors file under business services or
software, and GICS has counted them as Financials since March 2023.

`pe_limit` gives the highest P/E a valuation may assume for a sale in the company's industry, from industry_pe.csv, which
is meant to be edited (owner, 2026-12-24). Its rows are SIC ranges, first match wins, as above. `market_pe` is the
industry's market value / the net income of its profitable companies (Aswath Damodaran, NYU Stern, US companies, January
2026); `max_pe`, the one used, is that figure rounded and held to 10-35: a sale years away should rest neither on today's
dearest industries (semiconductors: 49) nor on a depressed one (cable: 5). Choice: DEFAULT_MAX_PE where the source has no
figure, and for car makers, whose 120 is mostly Tesla's own. Where a code's best-known companies are in another business
than its group, their business sets the limit: 4700 (Booking, Expedia) and 4400 (cruise lines) take Hotel/Gaming's, 2670
(Kimberly-Clark) Household Products', 3826 (laboratory instruments) Healthcare Products'. The first three are named for
all they hold, since freight companies (XPO), cargo ships and label makers share those codes.
"""

import csv
from functools import cache
from importlib import resources

from draupnir.models.portfolio import Classification

ENERGY = "Energy"
MATERIALS = "Materials"
INDUSTRIALS = "Industrials"
DISCRETIONARY = "Consumer Discretionary"
STAPLES = "Consumer Staples"
HEALTH_CARE = "Health Care"
FINANCIALS = "Financials"
TECHNOLOGY = "Information Technology"
COMMUNICATION = "Communication Services"
UTILITIES = "Utilities"
REAL_ESTATE = "Real Estate"

_RANGES = (
    # Specific codes inside broader groups
    (1531, 1531, DISCRETIONARY),    # operative builders (homebuilders)
    (2451, 2452, DISCRETIONARY),    # mobile and prefabricated homes
    (2830, 2836, HEALTH_CARE),      # drugs, biologicals
    (2840, 2844, STAPLES),          # soap, detergents, cosmetics
    (3011, 3011, DISCRETIONARY),    # tires
    (3570, 3579, TECHNOLOGY),       # computers and office equipment
    (3600, 3629, INDUSTRIALS),      # electrical industrial apparatus
    (3630, 3639, DISCRETIONARY),    # household appliances
    (3651, 3652, DISCRETIONARY),    # household audio and video
    (3710, 3716, DISCRETIONARY),    # motor vehicles and parts
    (3751, 3751, DISCRETIONARY),    # motorcycles, bicycles
    (3812, 3812, INDUSTRIALS),      # defense electronics, navigation
    (3840, 3851, HEALTH_CARE),      # medical instruments and supplies
    (3873, 3873, DISCRETIONARY),    # watches
    (4950, 4959, INDUSTRIALS),      # sanitary services, waste management
    (5045, 5045, TECHNOLOGY),       # computer wholesale
    (5122, 5122, HEALTH_CARE),      # drug wholesale
    (5140, 5149, STAPLES),          # grocery wholesale
    (5171, 5172, ENERGY),           # petroleum wholesale
    (5310, 5331, STAPLES),          # department and variety stores (Walmart, Costco, Target)
    (5400, 5499, STAPLES),          # food stores
    (5912, 5912, STAPLES),          # drug stores
    (6324, 6324, HEALTH_CARE),      # health insurers and managed care (UnitedHealth, Cigna)
    (6500, 6599, REAL_ESTATE),      # real estate
    (6798, 6798, REAL_ESTATE),      # real estate investment trusts
    (7310, 7319, COMMUNICATION),    # advertising
    (7370, 7379, TECHNOLOGY),       # computer programming, software, data processing
    (8731, 8731, HEALTH_CARE),      # commercial physical and biological research
    # Major groups
    (100, 799, STAPLES),            # agriculture
    (800, 899, MATERIALS),          # forestry
    (900, 999, STAPLES),            # fishing
    (1000, 1099, MATERIALS),        # metal mining
    (1200, 1399, ENERGY),           # coal, oil and gas extraction
    (1400, 1499, MATERIALS),        # nonmetallic minerals
    (1500, 1799, INDUSTRIALS),      # construction
    (2000, 2199, STAPLES),          # food, tobacco
    (2200, 2399, DISCRETIONARY),    # textiles, apparel
    (2400, 2499, MATERIALS),        # lumber and wood
    (2500, 2599, DISCRETIONARY),    # furniture
    (2600, 2699, MATERIALS),        # paper
    (2700, 2799, COMMUNICATION),    # printing and publishing
    (2800, 2899, MATERIALS),        # chemicals
    (2900, 2999, ENERGY),           # petroleum refining
    (3000, 3099, MATERIALS),        # rubber and plastics
    (3100, 3199, DISCRETIONARY),    # leather
    (3200, 3399, MATERIALS),        # stone, glass, primary metals
    (3400, 3599, INDUSTRIALS),      # fabricated metal, industrial machinery
    (3600, 3699, TECHNOLOGY),       # electronic equipment, semiconductors, communications equipment
    (3700, 3799, INDUSTRIALS),      # aircraft, ships, railroad equipment
    (3800, 3899, TECHNOLOGY),       # measuring and photographic instruments
    (3900, 3999, DISCRETIONARY),    # toys, jewelry, sporting goods
    (4000, 4799, INDUSTRIALS),      # transportation
    (4800, 4899, COMMUNICATION),    # telecommunications, broadcasting
    (4900, 4999, UTILITIES),        # electric, gas, water
    (5000, 5199, INDUSTRIALS),      # wholesale
    (5200, 5999, DISCRETIONARY),    # retail
    (6000, 6799, FINANCIALS),       # banks, credit, brokers, insurance, holding companies
    (7000, 7299, DISCRETIONARY),    # hotels, personal services
    (7300, 7399, INDUSTRIALS),      # business services
    (7500, 7599, DISCRETIONARY),    # automotive services
    (7800, 7899, COMMUNICATION),    # motion pictures
    (7900, 7999, DISCRETIONARY),    # amusement and recreation
    (8000, 8099, HEALTH_CARE),      # health services
    (8200, 8299, DISCRETIONARY),    # education
    (8700, 8799, INDUSTRIALS),      # engineering, accounting, research, management
)


_COMPANIES = {  # SEC's CIK -> sector, where the SIC code says otherwise
    1403161: FINANCIALS,    # Visa
    1141391: FINANCIALS,    # Mastercard
    1633917: FINANCIALS,    # PayPal
    798354: FINANCIALS,     # Fiserv
    1136893: FINANCIALS,    # Fidelity National Information Services
    1123360: FINANCIALS,    # Global Payments
    1175454: FINANCIALS,    # Corpay
    779152: FINANCIALS,     # Jack Henry
    1512673: FINANCIALS,    # Block
}


def sector(sic: int | None, cik: int | None = None) -> str | None:
    """GICS-style sector name for a company: its own entry when it has one, else its SIC code's; None when there is
    no code or it maps to none (e.g. 9995, non-operating establishments)."""
    if cik in _COMPANIES:
        return _COMPANIES[cik]
    if sic is None:
        return None
    return next((name for low, high, name in _RANGES if low <= sic <= high), None)


DEFAULT_MAX_PE = 25     # a company with no industry in the table


@cache
def _pe_limits() -> tuple[tuple[int, int, str, float], ...]:
    with resources.files("draupnir.services").joinpath("industry_pe.csv").open(encoding="utf-8-sig", newline="") as f:   # -sig: Excel adds a mark
        return tuple((int(row["sic_low"]), int(row["sic_high"]), row["industry"], float(row["max_pe"]))
                     for row in csv.DictReader(f))


def pe_limit(sic: int | None) -> tuple[float, str | None]:
    """The highest P/E to assume for a sale in the industry of this SIC code, and the industry's name; DEFAULT_MAX_PE and
    None when there is no code or no row for it."""
    if sic is not None:
        for low, high, name, limit in _pe_limits():
            if low <= sic <= high:
                return limit, name
    return DEFAULT_MAX_PE, None


def classification(submissions: dict) -> Classification:
    """A company's sector and SEC industry title, from its SEC submissions record."""
    sic = int(submissions["sic"]) if submissions.get("sic") else None
    return Classification(sector(sic, int(submissions["cik"])), submissions.get("sicDescription") or None)
