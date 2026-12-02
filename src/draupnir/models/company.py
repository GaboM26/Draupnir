"""Company: one row per filer, from SEC's submissions API plus its latest 10-K/10-Q in companyfacts."""

# Keys of a company row. `cik_id` is SEC's Central Index Key.
COMPANY_COLUMNS = (
    "cik_id", "ticker", "name", "ein", "sic", "fye",
    "sic_description",                                                  # SEC's industry title for `sic`
    "sector",                                                           # GICS-style sector (services/industry.py)
    "bas1", "bas2", "cityba", "stprba", "zipba", "countryba", "baph",   # business address, phone
    "mas1", "mas2", "cityma", "stprma", "zipma", "countryma",           # mailing address
    "stprinc",                                                          # state of incorporation
    "form", "adsh", "period", "fy", "fp", "filed",                      # latest 10-K/10-Q loaded
)
