"""Discord bot: the valuation pages as chat commands.

    !dcf TICKER [PERIOD] [key=value ...]    e.g. !dcf aapl 2025Q4 growth=0.12
    !pe TICKER [PERIOD] [key=value ...]
    !ratios TICKER [graham]
    !explain TICKER RATIO [graham]          e.g. !explain ko peg
    !graham TICKER
    !summary TICKER                         a fund (ETF) gets its fund card: costs, holdings, sectors or bonds
    !compare TICKER [TICKER]                The Intelligent Investor's chapter 18 table, side by side
    !email TICKER [ADDRESS]                 all of the above for TICKER as one email (default: DRAUPNIR_EMAIL_TO)
    !help

Answers only the Discord user IDs it is given. Commands run the same services as the web UI, in
this process, on a worker thread (the first command for a company waits ~2-3 s for SEC). !ratios and
!explain show industry medians; when the industry is still loading, the reply is edited once they are in.
"""

import asyncio
import html
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date

import discord

from draupnir.api import FundProfileLookup, IndustryCompanies, ListingLookup
from draupnir.models.errors import AnalysisError, FundTickerError
from draupnir.models.fund import BOND_FUND, OTHER_FUND, STOCK_FUND, FundHoldings
from draupnir.models.ratios import LOADING, NUMBER, PERCENT, PERCENT_2, READY, USD, USD_MILLIONS, IndustryComparison
from draupnir.models import financial_summary as fs
from draupnir.models.graham import (Criterion, GrahamCategory, GrahamRating, GrowthValue, MarginOfSafety, Outcome,
                                   WarrantAdjustment)
from draupnir.models.valuation import PERCENT, CapmInputs, EpsConsensus, Projection, Step, ValuationResult, verdict
from draupnir.services import bonds, financial_summary, fund, graham, peers, ratios, storage
from draupnir.services.lookups import CapmLookup, ConsensusLookup, PriceLookup, QuoteLookup
from draupnir.services.returns import growth_needed, return_with_sale
from draupnir.services.valuation import MODELS, ValuationModel

log = logging.getLogger(__name__)

FIELD_LIMIT = 1024      # Discord: characters per embed field value
EMBED_LIMIT = 6000      # Discord: characters per embed, all text counted
OUTCOME_MARK = {Outcome.PASS: "✅", Outcome.FAIL: "❌", Outcome.UNKNOWN: "❔", Outcome.NOT_APPLICABLE: "➖"}
OUTCOME_COLOUR = {Outcome.PASS: discord.Colour.green(), Outcome.FAIL: discord.Colour.red(),
                  Outcome.UNKNOWN: discord.Colour.light_grey(),
                  Outcome.NOT_APPLICABLE: discord.Colour.light_grey()}
GRADE_STYLE = {  # grade -> (mark, colour)
    "Defensive": ("🛡️", discord.Colour.green()),
    "Enterprising": ("📈", discord.Colour.gold()),
    "Ungraded": ("❌", discord.Colour.red()),
    "Undetermined": ("❔", discord.Colour.light_grey()),
}
FOOTER = "Draupnir · SEC EDGAR + Yahoo Finance"
INDUSTRY_WAIT_SECONDS = 180      # how long a reply waits for its industry's medians before giving up
INDUSTRY_COMMANDS = ("!ratios", "!explain")


@dataclass(frozen=True)
class Sources:
    companies: storage.CompanyStore
    price: PriceLookup
    quote: QuoteLookup
    listing: ListingLookup
    industry: peers.IndustryMedians | None = None
    warrant_price: graham.WarrantLookup | None = None
    industry_companies: IndustryCompanies | None = None
    consensus: ConsensusLookup | None = None   # analysts' estimates: the models' default growth
    capm: CapmLookup | None = None             # beta and risk-free rate: the DCF's default discount rate
    send_email: Callable[[str, str, str, str | None], None] | None = None   # (subject, text, html, to or None = default); AnalysisError on failure
    aaa_yield: graham.AaaYieldLookup | None = None   # Moody's Aaa yield: the Graham growth formula's Y
    funds: storage.Store[FundHoldings | None] | None = None  # funds' (ETFs') N-PORT holdings
    fund_profile: FundProfileLookup | None = None     # Yahoo's profile of a fund


@dataclass(frozen=True)
class Quote:
    """Today's price, or why there is none."""

    price: float | None
    text: str
    day: date | None = None


def _company(sources: Sources, ticker: str) -> storage.CompanyData:
    data = sources.companies.get(ticker)
    if data.latest_period is None:
        raise AnalysisError(f"SEC has no 10-K or 10-Q figures for {ticker.upper()}.")
    return data


def _quote(sources: Sources, ticker: str) -> Quote:
    try:
        price, day = sources.quote(ticker)
    except AnalysisError as exc:
        return Quote(None, f"not available ({exc})")
    return Quote(price, f"**${price:,.2f}** · {day}", day)


def _ticker(args: list[str], usage: str) -> str:
    if not args:
        raise AnalysisError(f"Usage: `{usage}`")
    return args[0].lower()


def _valuation(model: ValuationModel, sources: Sources, args: list[str]) -> tuple[ValuationResult, dict]:
    """Run `model` on `TICKER [PERIOD] [key=value ...]`: (result, company row)."""
    ticker = _ticker(args, f"!{model.name} TICKER [PERIOD] [key=value ...]")
    rest = args[1:]
    period = rest.pop(0).upper() if rest and "=" not in rest[0] else ""
    given = {}
    for arg in rest:
        key, sep, value = arg.partition("=")
        if not sep:
            raise AnalysisError(f"Expected key=value, got {arg!r}.")
        given[key.lower()] = value
    params = model.parse_params(given)
    data = _company(sources, ticker)
    result = model.calculate(ticker, period or data.latest_period, data.financials, sources.price, params,
                             sources.consensus, sources.capm)
    return result, data.company


# ---- !buffett / !dcf / !pe ---------------------------------------------------------------------------------

def _valuation_embed(model: ValuationModel) -> Callable[[Sources, list[str]], discord.Embed]:
    def build(sources: Sources, args: list[str]) -> discord.Embed:
        result, company = _valuation(model, sources, args)
        quote = _quote(sources, result.ticker)
        price = quote.price or result.current_price
        embed = _embed(company, result.ticker, f"{model.label} · {result.fiscal_period}",
                       _verdict_line(result.intrinsic_value, price), _colour(result.intrinsic_value, price))
        embed.add_field(name="Intrinsic value", value=f"**${result.intrinsic_value:,.2f}** / share")
        embed.add_field(name="Price today", value=quote.text)
        embed.add_field(name="Price at period end",
                        value=f"${result.current_price:,.2f} · {result.price_date}\n{_mark(result.intrinsic_value, result.current_price)} {result.verdict}")
        if result.warnings:   # before the calculation table, so size trims drop the table first
            embed.add_field(name="⚠️ Read this value with care", inline=False,
                            value=_clip("\n".join(f"• {w}" for w in result.warnings), FIELD_LIMIT))
        at_price = "today's price" if quote.price else "the period-end price"
        if result.projection:
            embed.add_field(name=f"What {at_price} assumes", inline=False, value=_price_assumes(price, result.projection))
        if result.scenarios:
            embed.add_field(name="At each exit P/E", inline=False, value="\n".join(
                f"{s.label}: value **${s.value:,.2f}** · return at {at_price} "
                f"{_return_text(return_with_sale(price, result.dividends, s.exit_price))}" for s in result.scenarios))
        _add_table(embed, "Calculation", result.steps)
        blanks = ", ".join(f"{key}: {meaning}" for key, meaning in model.blank.items())
        embed.set_footer(text=f"{FOOTER} · reported figures; {blanks}, unless given · m = millions "
                              "· per-share figures on today's share basis")
        return _fit(embed)
    return build


def _price_assumes(price: float, projection: Projection) -> str:
    growth = growth_needed(price, projection)
    needed = (f"has to grow **{growth:.2%}** a year" if growth is not None
              else "would have to grow at a rate outside -50% to 100% a year")
    past = projection.past_eps_growth
    return (f"{projection.what} {needed} for {projection.years} years, then {projection.after}, for ${price:,.2f} to be "
            f"fair at a {projection.discount:.2%} discount rate.\nThis model projects {projection.growth:.2%} a year on average"
            + (f"; past EPS growth was {past:.2%} a year (ten fiscal years)." if past is not None else "."))


def _return_text(rate: float | None) -> str:
    return "n/a" if rate is None else f"{rate:.2%} a year"


def _add_table(embed: discord.Embed, name: str, steps: tuple[Step, ...]) -> None:
    """Steps as an aligned two-column code block, split into fields that fit Discord's limit."""
    values = [_amount(step) for step in steps]
    label_width = min(max(len(step.label) for step in steps), 36)
    value_width = max(len(value) for value in values)
    rows = [f"{_clip(step.label, label_width):<{label_width}} {value:>{value_width}}" for step, value in zip(steps, values)]
    budget = FIELD_LIMIT - len("```\n\n```")
    chunk: list[str] = []
    for row in rows:
        if chunk and len("\n".join(chunk + [row])) > budget:
            embed.add_field(name=name, value="```\n" + "\n".join(chunk) + "\n```", inline=False)
            name, chunk = "​", []      # zero-width name: the table reads as one block
        chunk.append(row)
    embed.add_field(name=name, value="```\n" + "\n".join(chunk) + "\n```", inline=False)


def _amount(step: Step) -> str:
    if step.unit == PERCENT:
        return f"{step.shown_value:.2f}%"
    if step.in_millions:   # company-wide amount, shown in millions
        prefix = "$" if step.unit.startswith("USD") else ""
        return f"{prefix}{step.shown_value:,.0f}m"
    return f"{step.shown_value:,.2f}"


# ---- !graham ------------------------------------------------------------------------------------

def graham_embed(sources: Sources, args: list[str]) -> list[discord.Embed]:
    """Three cards: the grade and prices, then one card per investor category."""
    ticker = _ticker(args, "!graham TICKER")
    rating, company, listing_note = _graham(sources, ticker)
    mark, colour = GRADE_STYLE.get(rating.grade, ("", discord.Colour.light_grey()))
    years = rating.years_loaded
    description = f"{mark} Graham grade: **{rating.grade}**"
    if years:
        description += f"\n-# Annual figures FY{years[0]}–FY{years[-1]} ({len(years)} years)"
    overview = _embed(company, ticker, f"Graham rating · FY{rating.fiscal_year}", description, colour)
    price = (f"**${rating.current_price:,.2f}** · {rating.price_date}" if rating.current_price is not None
             else "not available")
    overview.add_field(name="Price today", value=price)
    if rating.warrants:
        overview.add_field(name="Warrants (Graham's adjustment)", value=_warrant_text(rating.warrants), inline=False)
    if listing_note:
        overview.add_field(name="Trading record", value=listing_note, inline=False)
    overview.add_field(name=GROWTH_FORMULA, value=_growth_value(rating.growth_value, detail=True), inline=False)
    if rating.margin_of_safety:
        overview.add_field(name=MARGIN_OF_SAFETY, value=_margin_text(rating.margin_of_safety, detail=True), inline=False)
    cards = [overview,
             _category_card(rating.defensive, "🛡️", "Conservative: large, sound, long record of earnings and dividends."),
             _category_card(rating.enterprising, "📈", "Active: looser quality tests, but a much lower price.")]
    cards[-1].set_footer(text=f"{FOOTER} · ✅ pass  ❌ fail  ❔ not enough data  ➖ not applicable")
    return _fit(cards)


def _category_card(category: GrahamCategory, mark: str, about: str) -> discord.Embed:
    quality, price = category.quality_outcome, category.price_outcome
    embed = discord.Embed(
        title=f"{mark} {category.name} investor",
        description=f"-# {about}\nQuality {OUTCOME_MARK[quality]} **{quality.value}** · "
                    f"Price {OUTCOME_MARK[price]} **{price.value}**",
        colour=OUTCOME_COLOUR[quality])
    _add_lines(embed, "Quality (decides the grade)", _criteria(category.quality))
    _add_lines(embed, "Price (cheap enough today?)", _criteria(category.price))
    embed.add_field(name=category.intrinsic_value_name, value=_intrinsic_value(category), inline=False)
    return embed


def _graham(sources: Sources, ticker: str) -> tuple[GrahamRating, dict, str | None]:
    data = _company(sources, ticker)
    listing, listing_note = None, None
    try:
        listing = sources.listing(ticker)
    except AnalysisError as exc:
        listing_note = str(exc)
    rating = graham.rate(ticker, data.company["name"], data.company["sic"], data.financials, sources.quote, listing,
                          sources.warrant_price, sources.aaa_yield)
    return rating, data.company, listing_note


def _warrant_text(warrants: WarrantAdjustment) -> str:
    count = f"{warrants.warrants:,.0f} warrants outstanding ({warrants.as_of})"
    if warrants.adjusted_price is None:
        return f"{count}; price not adjusted\n-# {warrants.source}"
    return (f"Price tests use **${warrants.adjusted_price:,.2f}** = ${warrants.quoted_price:,.2f} quoted + "
            f"${warrants.per_share:,.2f} of warrants per share\n-# {count}; value: {warrants.source}")


def _criteria(criteria: tuple[Criterion, ...]) -> list[str]:
    return [f"{OUTCOME_MARK[c.outcome]} **{c.rule}**\n-# {c.observed} · need {c.benchmark}" for c in criteria]


def _intrinsic_value(category: GrahamCategory) -> str:
    return _value_text(category.intrinsic_value_name, category.intrinsic_value, category.verdict, category.current_price)


GROWTH_FORMULA = "Growth formula (1974)"


def _growth_value(growth: GrowthValue, detail: bool = False) -> str:
    """Graham's growth formula value; with `detail`, its figures (or why there is none) and the growth rate."""
    text = _value_text(GROWTH_FORMULA, growth.value, growth.verdict, growth.current_price)
    if detail:
        text += f"\n-# {'= ' if growth.value is not None else ''}{growth.formula}"
        if growth.growth:
            text += f"\n-# growth {growth.growth}"
    return text


MARGIN_OF_SAFETY = "Margin of safety (ch. 20)"


def _margin_text(margin: MarginOfSafety, detail: bool = False) -> str:
    """Earning power on the price above the Aaa bond yield; with `detail`, its figures."""
    if margin.margin is None:
        return "🛟 Margin of safety: not measurable" + (f"\n-# {margin.reason}" if detail else "")
    text = (f"{'✅' if margin.margin > 0 else '❌'} 🛟 Margin of safety: **{margin.margin:+.2%}** a year, "
            f"**{margin.ten_year_margin:+.0%}** of the price over ten years")
    if detail:
        text += (f"\n-# {margin.earnings_yield:.2%} earnings yield ({margin.earning_power:.2f} {margin.basis_text}, "
                 f"/ ${margin.price:,.2f}) − {margin.bond_yield:.2%} Moody's Aaa ({margin.bond_date})"
                 "\n-# Graham: 9% vs 4% on bonds, about 50% over ten years, is \"a very real margin of safety\"")
    return text


def _value_text(name: str, value: float | None, verdict: str | None, price: float | None) -> str:
    if value is None:
        return f"💰 {name}: not computable"
    text = f"💰 {name}: **${value:,.2f}**"
    if verdict:
        text += f"\n{_mark(value, price)} {verdict}"
    return text


# ---- !ratios ------------------------------------------------------------------------------------

GROUP_MARK = {"Valuation": "🏷️", "Financials": "🏛️", "Profitability": "💵", "Financial health": "🏦"}


def ratios_embed(sources: Sources, args: list[str]) -> discord.Embed:
    ticker = _ticker(args, "!ratios TICKER [graham]")
    standard = args[1].lower() if len(args) > 1 else ratios.MODERN
    data = _company(sources, ticker)
    price, day = sources.quote(ticker)
    report = _with_industry(sources, ticker, ratios.compute(ticker, data.latest_period, data.financials, price, day, standard,
                                                            sources.warrant_price, _capm(sources, ticker, day),
                                                            data.company.get("sector")))
    title = "Graham evaluation" if report.standard == ratios.GRAHAM else "Key ratios"
    embed = _embed(data.company, ticker, f"{title} · {report.fiscal_period}",
                   f"Price today **${price:,.2f}** · {day}\n-# Balance sheet at {report.period_end}; "
                   "income and cash flow over the last 12 months (TTM).\n" + _industry_line(report.industry),
                   discord.Colour.blurple())
    if report.warrants:
        embed.add_field(name="Warrants (Graham's adjustment)", value=_warrant_text(report.warrants), inline=False)
    medians = report.industry is not None and report.industry.state == READY
    for group in report.groups:
        rows = [(r.name, _ratio_text(r), _median_text(r) if medians else "", _meets_mark(r), r.benchmark)
                for r in group.ratios]
        width = max(len(name) for name, *_ in rows)
        column = max(8, *(len(text) for _, text, *_ in rows))
        table = "\n".join(f"{name:<{width}} {text:>{column}} {median:>8} {mark} {benchmark}".rstrip()
                          for name, text, median, mark, benchmark in rows)
        header = f"{'':<{width}} {'value':>{column}} {'industry':>8}\n" if medians else ""
        embed.add_field(name=f"{GROUP_MARK.get(group.name, '')} {group.name}", value=f"```\n{header}{table}\n```", inline=False)
    _add_consensus(embed, sources, ticker, price)
    missing = [f"{r.name}: {r.missing}" for g in report.groups for r in g.ratios if r.value is None]
    if missing or report.notes:
        _add_lines(embed, "Notes", [f"-# {line}" for line in [*report.notes, *missing]])
    other = "!ratios TICKER for modern benchmarks" if report.standard == ratios.GRAHAM else "add graham for Graham's"
    embed.set_footer(text=f"{FOOTER} · ✓/✗ = meets the benchmark shown ({other}) · why: !explain TICKER RATIO · "
                          "EV = market cap + debt - cash · n/a = see notes")
    return _fit(embed)


def _meets_mark(ratio) -> str:
    return {True: "✓", False: "✗"}.get(ratio.meets, " ")


def _with_industry(sources: Sources, ticker: str, report: ratios.RatioReport) -> ratios.RatioReport:
    if sources.industry is None:
        return report
    return ratios.with_industry(report, sources.industry.lookup(ticker))


def _industry_line(comparison: IndustryComparison | None) -> str:
    if comparison is None:
        return ""
    if comparison.state == LOADING:
        return f"⏳ {comparison.message}… this message updates when the industry medians are in."
    if comparison.state == READY and comparison.peers:
        peers_list = _clip(", ".join(comparison.peers), 300)
        return f"🏭 Industry: **{comparison.industry}** · median of {peers_list}" + (f"\n-# {comparison.message}" if comparison.message else "")
    return f"-# No industry comparison: {comparison.message}"


def _median_text(ratio) -> str:
    return "—" if ratio.industry_median is None else _ratio_text(replace(ratio, value=ratio.industry_median))


# ---- !explain -----------------------------------------------------------------------------------

RATIO_ALIASES = {"earnedonbookvalue": "ROE", "ros": "Net / sales", "netmargin": "Net / sales",
                 "pb": "P/B", "ps": "P/S", "pricetosales": "P/S", "ptb": "P/tangible book", "de": "Debt / equity", "pe3": "P/E (3-year avg EPS)",
                 "grahamnumber": "P/E x P/B"}


def _key(name: str) -> str:
    """'EV/EBITDA' -> 'evebitda': ratio names as typed in chat."""
    return "".join(ch for ch in name.lower() if ch.isalnum())


def explain_embed(sources: Sources, args: list[str]) -> discord.Embed:
    """One ratio in full: value, benchmark, verdict, what the literature says, and how it is computed."""
    usage = "!explain TICKER RATIO [graham]"
    if len(args) < 2:
        raise AnalysisError(f"Usage: `{usage}`, e.g. `!explain ko peg`")
    ticker = args[0].lower()
    standard = ratios.GRAHAM if args[-1].lower() == ratios.GRAHAM and len(args) > 2 else ratios.MODERN
    wanted = _key(" ".join(args[1:-1] if standard == ratios.GRAHAM else args[1:]))
    data = _company(sources, ticker)
    price, day = sources.quote(ticker)
    report = _with_industry(sources, ticker, ratios.compute(ticker, data.latest_period, data.financials, price, day, standard,
                                                            sources.warrant_price, _capm(sources, ticker, day),
                                                            data.company.get("sector")))
    found = {_key(r.name): r for g in report.groups for r in g.ratios}
    ratio = found.get(wanted) or found.get(_key(RATIO_ALIASES.get(wanted, "")))
    if ratio is None:
        hint = " (add `graham` for Graham's own lines)" if standard == ratios.MODERN else ""
        names = ", ".join(r.name for g in report.groups for r in g.ratios)
        raise AnalysisError(f"No ratio {' '.join(args[1:])!r}{hint}. Ratios: {names}.")
    view = "Graham evaluation" if standard == ratios.GRAHAM else "Modern benchmarks"
    embed = _embed(data.company, ticker, f"{ratio.name} · {view} · {report.fiscal_period}",
                   f"Price today **${price:,.2f}** · {day}", discord.Colour.blurple())
    if report.warrants:
        embed.add_field(name="Warrants (Graham's adjustment)", value=_warrant_text(report.warrants), inline=False)
    value = _ratio_text(ratio) + (f"\n-# {ratio.missing}" if ratio.value is None and ratio.missing else "")
    embed.add_field(name="Value", value=value)
    if ratio.benchmark:
        verdict_text = {True: "✓ meets", False: "✗ misses"}.get(ratio.meets, "no value to judge")
        embed.add_field(name="Benchmark", value=f"{ratio.benchmark}\n{verdict_text}")
    if report.industry is not None:
        industry = report.industry
        if ratio.industry_median is not None:
            text = (f"{industry.industry} median: **{_median_text(ratio)}** across {ratio.industry_count} peers\n"
                    f"-# {_clip(', '.join(industry.peers), 300)}")
        elif ratio.kind in (USD, USD_MILLIONS):
            text = "No industry median: dollar amounts do not compare across companies"
        elif industry.state == READY:
            text = f"{industry.industry}: too few peers with this ratio for a median"
        else:
            text = _industry_line(industry)
        embed.add_field(name="Industry", value=text, inline=False)
    if ratio.literature:
        embed.add_field(name="What the literature says", value=_clip(ratio.literature, FIELD_LIMIT), inline=False)
    embed.add_field(name="How it is computed", value=_clip(ratio.formula, FIELD_LIMIT), inline=False)
    embed.set_footer(text=f"{FOOTER} · all ratios: !ratios {ticker.upper()}{' graham' if standard == ratios.GRAHAM else ''}")
    return _fit(embed)


def _ratio_text(ratio) -> str:
    if ratio.value is None:
        return "n/a"
    if ratio.kind == PERCENT:
        return f"{ratio.value * 100:,.1f}%"
    if ratio.kind == PERCENT_2:
        return f"{ratio.value * 100:,.2f}%"
    if ratio.kind == USD:
        return f"${ratio.value:,.2f}"
    if ratio.kind == USD_MILLIONS:
        millions = round(ratio.value / 1e6)
        return f"{'-' if millions < 0 else ''}${abs(millions):,} m"
    if ratio.kind == NUMBER:
        return f"{ratio.value:,.2f}"
    return f"{ratio.value:,.1f}x"


# ---- !summary -----------------------------------------------------------------------------------

SUMMARY_RATIOS = ("EV/EBITDA", "P/E", "P/S", "PEG", "FCF yield", "ROE", "Net debt / EBITDA")   # a financial company adds its Financials group

SUMMARY_MODELS = ("dcf", "pe")     # Buffettology not yet (owner, 2026-12-21)


def summary_embed(sources: Sources, args: list[str]) -> discord.Embed:
    """One field per model; a model that cannot value the company shows why instead. A fund gets its fund card."""
    ticker = _ticker(args, "!summary TICKER")
    try:
        data = _company(sources, ticker)
    except FundTickerError:
        return fund_embed(sources, ticker)
    quote = _quote(sources, ticker)
    embed = _embed(data.company, ticker, f"Summary · latest filing {data.latest_period}",
                   f"Price today: {quote.text}", discord.Colour.blurple())
    for model in (MODELS[name] for name in SUMMARY_MODELS):
        try:
            result, _ = _valuation(model, sources, [ticker])
        except AnalysisError as exc:
            embed.add_field(name=model.label, value=f"❔ {exc}")
            continue
        price = quote.price or result.current_price
        caution = (f"\n⚠️ {len(result.warnings)} warning{'s' if len(result.warnings) > 1 else ''}: "
                   f"`!{model.name} {ticker}`" if result.warnings else "")
        embed.add_field(name=model.label, value=f"**${result.intrinsic_value:,.2f}** / share\n"
                                                f"{_verdict_line(result.intrinsic_value, price)}{caution}")
    if quote.price is not None:
        try:
            report = _with_industry(sources, ticker, ratios.compute(ticker, data.latest_period, data.financials,
                                                                     quote.price, quote.day,
                                                                     sector=data.company.get("sector")))
        except AnalysisError as exc:
            embed.add_field(name="Key ratios", value=f"❔ {exc}")
        else:
            by_name = {r.name: r for g in report.groups for r in g.ratios}
            financials = [r.name for g in report.groups if g.name == "Financials" for r in g.ratios]
            lines = [f"{_meets_mark(r)} {name} **{_ratio_text(r)}**"
                     + (f" · industry {_median_text(r)}" if r.industry_median is not None else "")
                     + (f" · {r.benchmark}" if r.benchmark else "")
                     for name in dict.fromkeys([*SUMMARY_RATIOS, *financials]) if (r := by_name.get(name))]
            embed.add_field(name="Key ratios", value="\n".join(lines), inline=False)
    _add_consensus(embed, sources, ticker, quote.price)
    try:
        rating, _, _ = _graham(sources, ticker)
    except AnalysisError as exc:
        embed.add_field(name="Graham rating", value=f"❔ {exc}")
    else:
        mark, _ = GRADE_STYLE.get(rating.grade, ("", None))
        values = "\n".join([*(_intrinsic_value(c) for c in (rating.defensive, rating.enterprising)),
                            _growth_value(rating.growth_value),
                            *([_margin_text(rating.margin_of_safety)] if rating.margin_of_safety else [])])
        embed.add_field(name=f"Graham rating · FY{rating.fiscal_year}", value=f"{mark} **{rating.grade}**\n{values}")
    embed.set_footer(text=f"{FOOTER} · default parameters, modern benchmarks · details: !dcf  !pe  !ratios  !graham")
    return _fit(embed)


def fund_embed(sources: Sources, ticker: str) -> discord.Embed:
    """A fund's card: costs and profile (Yahoo), beta, positions, asset mix and largest holdings (N-PORT), and
    sectors for a stock fund or yield, duration and maturities for a bond fund. Any other fund is flagged as not
    supported, with its price, profile and beta."""
    if sources.funds is None:
        raise AnalysisError("No fund data on this bot.")
    holdings = sources.funds.get(ticker)
    profile, profile_note = None, None
    if sources.fund_profile is not None:
        try:
            profile = sources.fund_profile(ticker)
        except AnalysisError as exc:
            profile_note = str(exc)
    kind = fund.kind(holdings, profile.category if profile else None)
    quote = _quote(sources, ticker)
    about = " · ".join(part for part in (profile.category, profile.family) if part) if profile else ""
    name = (profile.name if profile and profile.name else None) or (holdings.fund_name if holdings else ticker.upper())
    embed = discord.Embed(title=f"{name} ({ticker.upper()})",
                          description=(f"-# {about}\n" if about else "") + f"Price today: {quote.text}",
                          colour=discord.Colour.blurple() if kind != OTHER_FUND else discord.Colour.light_grey())
    embed.set_author(name=f"Fund summary · holdings as of {holdings.report_date}" if kind != OTHER_FUND
                     else "Fund summary · not supported")
    if kind == OTHER_FUND:
        why = ("holds a commodity or crypto asset directly" if holdings is None
               else f"is in the {profile.category} category" if profile and profile.category
               else "is neither mostly stocks nor mostly bonds")
        embed.add_field(name="⚠️ Not supported", inline=False,
                        value=f"Draupnir analyzes stock and bond funds; this one {why}. Basic information only.")
    if profile is not None:
        premium = (f" ({abs(quote.price / profile.nav - 1):.2%} {'above' if quote.price >= profile.nav else 'below'})"
                   if profile.nav and quote.price is not None else "")
        lines = [f"Expense ratio **{_percent(profile.expense_ratio)}**",
                 *([f"Turnover {_percent(profile.turnover, 0)}"] if kind != OTHER_FUND else []),
                 f"Assets {_billions(profile.total_assets)}",
                 f"Distribution yield {_percent(profile.distribution_yield)}",
                 f"NAV {f'${profile.nav:,.2f}' if profile.nav else 'n/a'}{premium}",
                 *([" · ".join(f"{name} {f'**{value:.1f}x**' if value else 'n/a'}" for name, value in profile.multiples)]
                   if kind == STOCK_FUND else [])]
        embed.add_field(name="Fund", value="\n".join(lines))
    elif profile_note:
        embed.add_field(name="Fund", value=f"❔ {profile_note}")
    if quote.day is not None:
        capm = _capm(sources, ticker, quote.day)
        embed.add_field(name="Beta", value=f"❔ {capm}" if isinstance(capm, str) else
                        f"**{capm.beta.raw:.2f}** (adjusted {capm.beta.adjusted:.2f})\n-# {capm.beta.months} months vs {capm.beta.market}")
    if kind == OTHER_FUND:
        embed.set_footer(text=FOOTER)
        return _fit(embed)
    summary = fund.summarize(holdings)
    mix = "\n".join(f"{name} {weight:.1%}" for name, weight in summary.shown_asset_mix[:4])
    embed.add_field(name="Holdings", value=f"{summary.count:,} positions\nTen largest **{summary.top_ten_weight:.1%}**\n"
                                           f"Net assets {_billions(holdings.net_assets)}\n{mix}")
    if kind == BOND_FUND:
        bond = bonds.summarize(holdings)
        expected = bonds.expected_return(bond, profile.expense_ratio if profile else None)
        duration = (f"{bond.duration:.1f} years ({'fund' if bond.duration_source == 'fund' else 'computed'})"
                    if bond.duration is not None else "n/a")
        maturity = f"{bond.average_maturity:.1f} years" if bond.average_maturity is not None else "n/a"
        embed.add_field(name="Bonds", value="\n".join([
            f"Yield to maturity **{_percent(bond.yield_to_maturity)}** · {bond.priced_weight:.0%} priced",
            f"Expected return (Bogle) **{_percent(expected)}**",
            f"Duration **{duration}**",
            f"Average maturity {maturity} · coupon {_percent(bond.average_coupon)}",
            *([f"⚠️ In default {bond.in_default:.2%}"] if bond.in_default else [])]))
        embed.add_field(name="Maturities", value="\n".join(f"{name} {weight:.1%}" for name, weight in bond.maturities) or "n/a")
        if profile is not None and profile.credit_quality:
            embed.add_field(name="Credit quality", value="\n".join(f"{name} {weight:.1%}" for name, weight in profile.credit_quality))
    elif profile is not None and profile.sectors:
        embed.add_field(name="Sectors", value="\n".join(f"{name} {weight:.1%}" for name, weight in profile.sectors[:6]))
    _add_lines(embed, "Largest holdings", [f"`{h.weight:6.2%}` {h.name}" + (f" ({h.ticker})" if h.ticker else "")
                                           + ("" if h.is_common_stock or (kind == BOND_FUND and h.is_debt)
                                              else f" · {h.asset_type}")
                                           + (f" · {h.coupon:.2%} {h.maturity.year}" if h.coupon is not None and h.maturity else "")
                                           for h in summary.largest[:10]])
    embed.set_footer(text=f"{FOOTER} · N-PORT {holdings.accession}")
    return _fit(embed)


def _percent(value: float | None, digits: int = 2) -> str:
    return "n/a" if value is None else f"{value:.{digits}%}"


def _billions(value: float | None) -> str:
    return "n/a" if value is None else f"${value / 1e9:,.1f}B"


# ---- !compare ----------------------------------------------------------------------------------

COMPARE_LABEL_WIDTH = 26
COMPARE_VALUE_WIDTH = 11
SHORT_LABELS = {  # labels too long for a phone-width table
    "eps_this_year": "EPS est., current year",
    "eps_next_year": "EPS est., next year",
    "shares_converted": "Shares if pref. converted",
    "warrants": "Market value of warrants",
    "common_and_warrants": "Common + warrants",
    "capitalization": "Total capitalization",
    "adjusted_price": "Price adj. for warrants",
    "book_per_share": "Book value per share",
    "eps_0": "EPS, latest year",
    "eps_5": "EPS, 5 years earlier",
    "eps_10": "EPS, 10 years earlier",
    "current_ratio": "Current assets/liab.",
    "interest_earned": "Interest earned (pretax)",
}


def compare_embed(sources: Sources, args: list[str]) -> discord.Embed:
    """The web UI's financial summary table: TICKER beside its related company (closest in size in its
    Yahoo industry), or beside the second TICKER when one is given."""
    if not 1 <= len(args) <= 2:
        raise AnalysisError("Usage: `!compare TICKER [TICKER]`")
    result = financial_summary.compare(args[:1], args[1:], lambda t: _financial_summary(sources, t),
                                       sources.industry_companies)
    if not result.summaries:
        raise AnalysisError("; ".join(result.errors))
    columns = result.summaries
    lines = [f"**{s.ticker.upper()}** {s.company_name} · FY{s.fiscal_year}"
             + (f" · {result.related_to[s.ticker]}" if s.ticker in result.related_to else "") for s in columns]
    embed = discord.Embed(title=" vs ".join(s.ticker.upper() for s in columns) + " · financial summary",
                          colour=discord.Colour.blurple(),
                          description="\n".join(lines) + f"\n-# Price on {columns[0].price_date}; "
                                      "money and share counts in millions\n" + _compare_table(columns))
    notes = [f"{s.ticker.upper()}: {note}" for s in columns for note in s.notes] + list(result.errors)
    if notes:
        _add_lines(embed, "Notes", notes)
    embed.set_footer(text=f"{FOOTER} · The Intelligent Investor, ch. 18 · — = not reported · details: web UI")
    return _fit(embed)


def _financial_summary(sources: Sources, ticker: str) -> fs.FinancialSummary:
    data = _company(sources, ticker)
    price, day = sources.quote(ticker)
    try:
        listing = sources.listing(ticker)
    except AnalysisError:
        listing = None          # "dividends since" falls back to SEC's fiscal years
    return financial_summary.summarize(ticker, data.company["name"], data.financials, price, day, listing,
                                       sources.warrant_price, _consensus(sources, ticker))


def _capm(sources: Sources, ticker: str, day: date) -> CapmInputs | str:
    """Beta and the risk-free rate for `ticker` as of `day`, or why there are none."""
    if sources.capm is None:
        return "no market prices on this bot"
    try:
        return sources.capm(ticker, day)
    except AnalysisError as exc:
        return str(exc)


def _consensus(sources: Sources, ticker: str) -> EpsConsensus | str:
    """Analysts' EPS estimates for `ticker`, or why there are none."""
    if sources.consensus is None:
        return "no analyst estimates on this bot"
    try:
        return sources.consensus(ticker)
    except AnalysisError as exc:
        return str(exc)


def _add_consensus(embed: discord.Embed, sources: Sources, ticker: str, price: float | None) -> None:
    """An "Analysts' consensus" field: EPS estimates, expected growth (unheld) and forward P/E."""
    estimate = _consensus(sources, ticker)
    if isinstance(estimate, str):
        embed.add_field(name="Analysts' consensus", value=f"❔ {estimate}", inline=False)
        return
    f = {figure.key: figure for figure in financial_summary.consensus_figures(estimate, price)}
    growth = f["expected_growth"]
    embed.add_field(name=f"🔭 Analysts' consensus · {estimate.analysts} analysts", inline=False, value=(
        f"EPS est. **{_figure_text(f['eps_this_year'])}** this FY · **{_figure_text(f['eps_next_year'])}** next FY\n"
        f"Expected EPS growth **{_figure_text(growth)}** ({growth.note}) · "
        f"forward P/E **{_figure_text(f['forward_pe'])}**\n"
        "-# Yahoo Finance; analysts count EPS before one-off items"))


def _compare_table(columns: tuple[fs.FinancialSummary, ...]) -> str:
    """A monospace table in Graham's layout: one row per figure, one column per company."""
    width = COMPARE_VALUE_WIDTH
    out = [" " * COMPARE_LABEL_WIDTH + "".join(f"  {s.ticker.upper():>{width}}" for s in columns)]
    section = fs.FIGURES
    for first, cells in financial_summary.rows(list(columns)):
        if first.section != section:
            section = first.section
            out.append(f"{section}:")
        label = ("  " if section else "") + SHORT_LABELS.get(first.key, first.label)
        out.append(f"{_clip(label, COMPARE_LABEL_WIDTH):<{COMPARE_LABEL_WIDTH}}"
                   + "".join(f"  {_clip(_figure_text(f), width):>{width}}" for f in cells))
    return "```\n" + "\n".join(out) + "\n```"


def _figure_text(figure: fs.Figure) -> str:
    """A figure as the web table shows it, with money and share counts in millions."""
    value, kind = figure.value, figure.kind
    if value is None:
        return "—"
    if kind == fs.PRICE:
        return f"{'-' if value < 0 else ''}${abs(value):,.2f}"
    if kind == fs.USD:
        return f"{'-' if value < 0 else ''}${abs(value) / 1e6:,.0f}m"
    if kind == fs.COUNT:
        return f"{value / 1e6:,.1f}m"
    if kind == fs.YEAR:
        return f"{value:.0f}"
    if kind == fs.MULTIPLE:
        return f"{value:,.2f}x" if abs(value) < 10 else f"{value:,.1f}x"
    if kind == fs.PERCENT:
        return f"{value * 100:,.1f}%"
    if kind == fs.GROWTH:
        return f"{value * 100:+.0f}%"
    return f"{value:g}"


# ---- !email ------------------------------------------------------------------------------------

EMAIL_COMMANDS = ("!summary", "!buffett", "!dcf", "!pe", "!graham", "!ratios", "!compare")
EMAIL_ADDRESS = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\".]+")   # one plain address, no display name


def email_embed(sources: Sources, args: list[str]) -> discord.Embed:
    """Every report card for TICKER, sent as one email (HTML with a plain-text part) to ADDRESS or the default."""
    ticker = _ticker(args, "!email TICKER [ADDRESS]")
    if len(args) > 2:
        raise AnalysisError("Usage: `!email TICKER [ADDRESS]` (one address)")
    to = args[1] if len(args) == 2 else None
    if to is not None and not EMAIL_ADDRESS.fullmatch(to):
        raise AnalysisError(f"`{to}` is not an email address.")
    if sources.send_email is None:
        raise AnalysisError("Email is not set up on this bot.")
    company = _company(sources, ticker).company     # unknown ticker: fail before anything else
    if sources.industry is not None:                # an email cannot be edited later: wait for the medians
        sources.industry.wait(ticker, INDUSTRY_WAIT_SECONDS)
    sections = [(command, respond(sources, f"{command} {ticker}") or []) for command in EMAIL_COMMANDS]
    subject = f"Draupnir report: {company['name']} ({ticker.upper()})"
    sources.send_email(subject, _email_text(subject, sections), _email_html(subject, sections), to)
    where = f" to {to}" if to else ""
    return discord.Embed(description=f"📧 Report for {ticker.upper()} sent by email{where}.", colour=discord.Colour.green())


def _email_text(subject: str, sections: list[tuple[str, list[discord.Embed]]]) -> str:
    parts = [subject, "=" * len(subject)]
    for _, cards in sections:
        for card in cards:
            parts.append(_markdown_text("\n".join(_card_lines(card))))
    return "\n\n".join(parts) + f"\n\n-- \n{FOOTER}\n"


def _card_lines(card: discord.Embed) -> list[str]:
    lines = [part for part in (card.author.name, card.title, card.description) if part]
    if lines:
        lines.append("-" * 40)
    for f in card.fields:
        lines += [f"{f.name}:" if f.name.strip("\u200b") else "", f.value]
    if card.footer.text:
        lines.append(f"({card.footer.text})")
    return lines


def _markdown_text(text: str) -> str:
    """Discord markdown dropped for the plain-text part: ``` fence lines, **, `, and "-# " prefixes."""
    text = re.sub(r"^```[a-z]*$\n?", "", text, flags=re.M)
    text = re.sub(r"^-# ", "", text, flags=re.M)
    return text.replace("**", "").replace("`", "")


def _email_html(subject: str, sections: list[tuple[str, list[discord.Embed]]]) -> str:
    cards = "".join(_card_html(card) for _, cs in sections for card in cs)
    return (f'<!DOCTYPE html><html><body style="font-family:Arial,sans-serif;max-width:760px;margin:auto">'
            f"<h1 style=\"font-size:20px\">{html.escape(subject)}</h1>{cards}"
            f'<p style="color:#888;font-size:12px">{html.escape(FOOTER)}</p></body></html>')


def _card_html(card: discord.Embed) -> str:
    colour = f"#{card.colour.value:06x}" if card.colour else "#ccc"
    out = [f'<div style="border-left:4px solid {colour};padding:8px 12px;margin:16px 0;background:#f8f8f8">']
    if card.author.name:
        out.append(f'<div style="color:#666;font-size:13px">{html.escape(card.author.name)}</div>')
    if card.title:
        out.append(f'<h2 style="font-size:17px;margin:4px 0">{html.escape(card.title)}</h2>')
    if card.description:
        out.append(f"<div>{_markdown_html(card.description)}</div>")
    for f in card.fields:
        name = f.name.strip("\u200b")
        out.append(f'<div style="margin-top:8px">{f"<b>{html.escape(name)}</b><br>" if name else ""}'
                   f"{_markdown_html(f.value)}</div>")
    if card.footer.text:
        out.append(f'<div style="color:#888;font-size:12px;margin-top:8px">{html.escape(card.footer.text)}</div>')
    return "".join(out) + "</div>"


def _markdown_html(text: str) -> str:
    """The Discord markdown the cards use: ``` blocks, **bold**, `code`, "-# " small lines."""
    out = []
    for i, part in enumerate(text.split("```")):
        if i % 2:   # inside a code block; drop a language tag on the first line
            out.append(f'<pre style="font-size:12px">{html.escape(re.sub(r"^[a-z]*\n", "", part))}</pre>')
            continue
        part = html.escape(part)
        part = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", part)
        part = re.sub(r"`(.+?)`", r"<code>\1</code>", part)
        part = re.sub(r"^-# (.*)$", r'<small style="color:#666">\1</small>', part, flags=re.M)
        out.append(part.strip("\n").replace("\n", "<br>"))
    return "".join(out)


# ---- !help --------------------------------------------------------------------------------------

def help_embed(sources: Sources, args: list[str]) -> discord.Embed:
    embed = discord.Embed(title="Draupnir", colour=discord.Colour.blurple(),
                          description="Fundamental analysis from SEC filings.\n"
                                      "-# PERIOD is a fiscal quarter like 2025Q3 (blank = latest filing). "
                                      "Rates are fractions: 0.09 = 9%.")
    for name, (_, text) in COMMANDS.items():
        embed.add_field(name=name, value=text, inline=False)
    return embed


def _params_help(model: ValuationModel) -> str:
    return " ".join(f"`{key}={model.blank.get(key, 'history') if value is None else f'{value:g}'}`"
                    for key, value in model.default_params().items())


COMMANDS: dict[str, tuple[Callable[[Sources, list[str]], discord.Embed | list[discord.Embed]], str]] = {
    "!summary": (summary_embed, "`!summary TICKER`\nDCF, P/E, key ratios (EV/EBITDA first), Graham grade and Graham values at a glance. "
                                "For a fund (ETF): costs, holdings, sectors or bond yield and duration, largest positions; "
                                "commodity, crypto and other funds: price, costs and beta only."),
    "!compare": (compare_embed, "`!compare TICKER [TICKER]`\nThe Intelligent Investor's chapter 18 financial summary, "
                                "side by side: TICKER beside the company closest to it in size in its industry, "
                                "or beside the second TICKER."),
    "!buffett": (_valuation_embed(MODELS["buffett"]),
                 f"`!buffett TICKER [PERIOD] [key=value ...]`\nBuffettology: growth from return on equity x share kept, "
                 f"dividends plus a sale at the past P/E range; the price that earns the required return, and the "
                 f"return at today's price. Defaults: {_params_help(MODELS['buffett'])}"),
    "!dcf": (_valuation_embed(MODELS["dcf"]),
             f"`!dcf TICKER [PERIOD] [key=value ...]`\nDiscounted cash flow. Defaults: {_params_help(MODELS['dcf'])}"),
    "!pe": (_valuation_embed(MODELS["pe"]),
            f"`!pe TICKER [PERIOD] [key=value ...]`\nPrice / earnings. Defaults: {_params_help(MODELS['pe'])}"),
    "!ratios": (ratios_embed, "`!ratios TICKER [graham]`\nP/E, EV/EBITDA, P/B, book value (NAV) per share, yields, margins, "
                              "returns and debt ratios, at today's price, beside the industry median; ✓/✗ against "
                              "modern benchmarks, or Graham's with `graham`."),
    "!explain": (explain_embed, "`!explain TICKER RATIO [graham]`\nOne ratio in full: benchmark, what the literature "
                                "says, how it is computed. e.g. `!explain ko peg`, `!explain aapl ev/ebitda graham`"),
    "!graham": (graham_embed, "`!graham TICKER`\nBenjamin Graham's defensive and enterprising criteria, and the grade."),
    "!email": (email_embed, "`!email TICKER [ADDRESS]`\nThe full report (summary, Buffettology, DCF, P/E, Graham, ratios, chapter 18 "
                            "comparison) for TICKER, sent as one email to ADDRESS, or to the bot's default address."),
    "!help": (help_embed, "This list."),
}


def respond(sources: Sources, text: str) -> list[discord.Embed] | None:
    """The reply to a message (one or more cards), or None when it is not a command. Expected
    failures become a message."""
    words = text.split()
    if not words or words[0].lower() not in COMMANDS:
        return None
    build = COMMANDS[words[0].lower()][0]
    try:
        reply = build(sources, words[1:])
    except AnalysisError as exc:
        return [discord.Embed(description=f"⚠️ {exc}", colour=discord.Colour.orange())]
    return reply if isinstance(reply, list) else [reply]


async def _update_when_industry_loads(sources: Sources, text: str, reply: discord.Message,
                                      sent: list[discord.Embed]) -> None:
    """For !ratios and !explain: once the industry's medians are in, edit the reply to show them."""
    words = text.split()
    if sources.industry is None or len(words) < 2 or words[0].lower() not in INDUSTRY_COMMANDS:
        return
    try:
        await asyncio.to_thread(sources.industry.wait, words[1], INDUSTRY_WAIT_SECONDS)
        embeds = await asyncio.to_thread(respond, sources, text)
    except Exception:
        log.exception("industry update for %r failed", text)
        return
    if embeds and [e.to_dict() for e in embeds] != [e.to_dict() for e in sent]:
        await reply.edit(embeds=embeds)


def create_client(sources: Sources, users: frozenset[int]) -> discord.Client:
    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents)

    @client.event
    async def on_message(message: discord.Message) -> None:
        if message.author.id not in users or not message.content.startswith("!"):
            return
        async with message.channel.typing():
            try:
                embeds = await asyncio.to_thread(respond, sources, message.content)
            except Exception:
                log.exception("command %r failed", message.content)
                embeds = [discord.Embed(description="Internal error; see the bot's log.", colour=discord.Colour.red())]
        if embeds is None:
            return
        reply = await message.reply(embeds=embeds, mention_author=False)
        await _update_when_industry_loads(sources, message.content, reply, embeds)

    return client


# ---- embed helpers ------------------------------------------------------------------------------

def _embed(company: dict, ticker: str, subject: str, description: str, colour: discord.Colour) -> discord.Embed:
    """Title is the company; `subject` (what this reply is) sits above it as the author line; the
    company's sector and SEC industry lead the description."""
    industry_line = " · ".join(part for part in (company.get("sector"), (company.get("sic_description") or "").title()) if part)
    if industry_line:
        description = f"-# {industry_line}\n{description}"
    embed = discord.Embed(title=f"{company['name']} ({ticker.upper()})", description=description, colour=colour)
    embed.set_author(name=subject)
    return embed


def _verdict_line(value: float, price: float) -> str:
    return f"{_mark(value, price)} {verdict(value, price)}"


def _mark(value: float, price: float) -> str:
    return "🟢" if value >= price else "🔴"


def _colour(value: float, price: float) -> discord.Colour:
    return discord.Colour.green() if value >= price else discord.Colour.red()


def _clip(text: str, width: int) -> str:
    return text if len(text) <= width else text[:width - 1] + "…"


def _add_lines(embed: discord.Embed, name: str, lines: list[str]) -> None:
    """Add `lines` as fields named `name`, split so no field passes Discord's limit."""
    chunk = ""
    for line in lines:
        line = _clip(line, FIELD_LIMIT - 1)
        if chunk and len(chunk) + 1 + len(line) > FIELD_LIMIT:
            embed.add_field(name=name, value=chunk, inline=False)
            name, chunk = "​", ""
        chunk = f"{chunk}\n{line}" if chunk else line
    embed.add_field(name=name, value=chunk or "—", inline=False)


def _fit(embeds):
    """Drop trailing fields until the cards fit Discord's size limit for one message (all cards
    together), saying so in the last card's footer. Takes and returns one card or a list."""
    cards = embeds if isinstance(embeds, list) else [embeds]
    dropped = 0
    while sum(len(card) for card in cards) > EMBED_LIMIT - 100 and any(card.fields for card in cards):
        card = next(card for card in reversed(cards) if card.fields)
        card.remove_field(len(card.fields) - 1)
        dropped += 1
    if dropped:
        cards[-1].set_footer(text=f"{dropped} section(s) left out: too long for Discord. See the web UI.")
    return embeds
