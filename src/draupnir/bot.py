"""Discord bot: the valuation pages as chat commands.

    !dcf TICKER [PERIOD] [key=value ...]    e.g. !dcf aapl 2025Q4 growth=0.12
    !pe TICKER [PERIOD] [key=value ...]
    !graham TICKER
    !summary TICKER
    !help

Answers only the Discord user IDs it is given. Commands run the same services as the web UI, in
this process, on a worker thread (the first command for a company waits ~2-3 s for SEC).
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass

import discord

from draupnir.api import ListingLookup, QuoteLookup
from draupnir.models.errors import AnalysisError
from draupnir.models.graham import Criterion, GrahamCategory, GrahamRating, Outcome
from draupnir.models.valuation import Step, ValuationResult, verdict
from draupnir.services import graham, storage
from draupnir.services.valuation import MODELS, PriceLookup, ValuationModel

log = logging.getLogger(__name__)

FIELD_LIMIT = 1024      # Discord: characters per embed field value
EMBED_LIMIT = 6000      # Discord: characters per embed, all text counted
OUTCOME_MARK = {Outcome.PASS: "✅", Outcome.FAIL: "❌", Outcome.UNKNOWN: "❔"}
GRADE_STYLE = {  # grade -> (mark, colour)
    "Defensive": ("🛡️", discord.Colour.green()),
    "Enterprising": ("📈", discord.Colour.gold()),
    "Ungraded": ("❌", discord.Colour.red()),
    "Undetermined": ("❔", discord.Colour.light_grey()),
}
FOOTER = "Draupnir · SEC EDGAR + Yahoo Finance"


@dataclass(frozen=True)
class Sources:
    companies: storage.CompanyStore
    price: PriceLookup
    quote: QuoteLookup
    listing: ListingLookup


@dataclass(frozen=True)
class Quote:
    """Today's price, or why there is none."""

    price: float | None
    text: str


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
    return Quote(price, f"**${price:,.2f}** · {day}")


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
    result = model.calculate(ticker, period or data.latest_period, data.financials, sources.price, params)
    return result, data.company


# ---- !dcf / !pe ---------------------------------------------------------------------------------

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
        _add_table(embed, "Calculation", result.steps)
        embed.set_footer(text=f"{FOOTER} · trailing figures; m = millions · "
                              "historical prices are split-adjusted (known flaw)")
        return _fit(embed)
    return build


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
    if step.unit:   # company-wide amount, shown in millions
        prefix = "$" if step.unit.startswith("USD") else ""
        return f"{prefix}{step.shown_value:,.0f}m"
    return f"{step.shown_value:,.2f}"


# ---- !graham ------------------------------------------------------------------------------------

def graham_embed(sources: Sources, args: list[str]) -> discord.Embed:
    ticker = _ticker(args, "!graham TICKER")
    rating, company, listing_note = _graham(sources, ticker)
    mark, colour = GRADE_STYLE.get(rating.grade, ("", discord.Colour.light_grey()))
    years = rating.years_loaded
    description = f"{mark} Graham grade: **{rating.grade}**"
    if years:
        description += f"\n-# Annual figures FY{years[0]}–FY{years[-1]} ({len(years)} years)"
    embed = _embed(company, ticker, f"Graham rating · FY{rating.fiscal_year}", description, colour)
    if rating.current_price is not None:
        embed.add_field(name="Price at fiscal year end", value=f"**${rating.current_price:,.2f}** · {rating.price_date}")
    embed.add_field(name="Price today", value=_quote(sources, ticker).text)
    for category, mark in ((rating.defensive, "🛡️"), (rating.enterprising, "📈")):
        _add_lines(embed, f"{mark} {category.name} · quality {OUTCOME_MARK[category.quality_outcome]}",
                   _criteria(category.quality))
        _add_lines(embed, f"{mark} {category.name} · price {OUTCOME_MARK[category.price_outcome]}",
                   _criteria(category.price) + [_intrinsic_value(category)])
    embed.set_footer(text=f"{FOOTER} · {listing_note}" if listing_note else
                     f"{FOOTER} · ✅ pass  ❌ fail  ❔ not enough data")
    return _fit(embed)


def _graham(sources: Sources, ticker: str) -> tuple[GrahamRating, dict, str | None]:
    data = _company(sources, ticker)
    listing, listing_note = None, None
    try:
        listing = sources.listing(ticker)
    except AnalysisError as exc:
        listing_note = str(exc)
    rating = graham.rate(ticker, data.company["name"], data.company["sic"], data.financials, sources.price, listing)
    return rating, data.company, listing_note


def _criteria(criteria: tuple[Criterion, ...]) -> list[str]:
    return [f"{OUTCOME_MARK[c.outcome]} **{c.rule}**\n-# {c.found}" for c in criteria]


def _intrinsic_value(category: GrahamCategory) -> str:
    if category.intrinsic_value is None:
        return f"💰 {category.intrinsic_value_name}: not computable"
    text = f"💰 {category.intrinsic_value_name}: **${category.intrinsic_value:,.2f}**"
    if category.intrinsic_value_pct is not None:
        text += f" ({category.intrinsic_value_pct * 100:.0f}% of the price)"
    return text


# ---- !summary -----------------------------------------------------------------------------------

def summary_embed(sources: Sources, args: list[str]) -> discord.Embed:
    """One field per model; a model that cannot value the company shows why instead."""
    ticker = _ticker(args, "!summary TICKER")
    data = _company(sources, ticker)
    quote = _quote(sources, ticker)
    embed = _embed(data.company, ticker, f"Summary · latest filing {data.latest_period}",
                   f"Price today: {quote.text}", discord.Colour.blurple())
    for model in MODELS.values():
        try:
            result, _ = _valuation(model, sources, [ticker])
        except AnalysisError as exc:
            embed.add_field(name=model.label, value=f"❔ {exc}")
            continue
        price = quote.price or result.current_price
        embed.add_field(name=model.label, value=f"**${result.intrinsic_value:,.2f}** / share\n"
                                                f"{_verdict_line(result.intrinsic_value, price)}")
    try:
        rating, _, _ = _graham(sources, ticker)
    except AnalysisError as exc:
        embed.add_field(name="Graham rating", value=f"❔ {exc}")
    else:
        mark, _ = GRADE_STYLE.get(rating.grade, ("", None))
        values = "\n".join(_intrinsic_value(c) for c in (rating.defensive, rating.enterprising))
        embed.add_field(name=f"Graham rating · FY{rating.fiscal_year}", value=f"{mark} **{rating.grade}**\n{values}")
    embed.set_footer(text=f"{FOOTER} · default parameters · details: !dcf  !pe  !graham")
    return _fit(embed)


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
    return " ".join(f"`{key}={value:g}`" for key, value in model.default_params().items())


COMMANDS: dict[str, tuple[Callable[[Sources, list[str]], discord.Embed], str]] = {
    "!summary": (summary_embed, "`!summary TICKER`\nDCF, P/E and Graham grade at a glance."),
    "!dcf": (_valuation_embed(MODELS["dcf"]),
             f"`!dcf TICKER [PERIOD] [key=value ...]`\nDiscounted cash flow. Defaults: {_params_help(MODELS['dcf'])}"),
    "!pe": (_valuation_embed(MODELS["pe"]),
            f"`!pe TICKER [PERIOD] [key=value ...]`\nPrice / earnings. Defaults: {_params_help(MODELS['pe'])}"),
    "!graham": (graham_embed, "`!graham TICKER`\nBenjamin Graham's defensive and enterprising criteria, and the grade."),
    "!help": (help_embed, "This list."),
}


def respond(sources: Sources, text: str) -> discord.Embed | None:
    """The reply to a message, or None when it is not a command. Expected failures become a message."""
    words = text.split()
    if not words or words[0].lower() not in COMMANDS:
        return None
    build = COMMANDS[words[0].lower()][0]
    try:
        return build(sources, words[1:])
    except AnalysisError as exc:
        return discord.Embed(description=f"⚠️ {exc}", colour=discord.Colour.orange())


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
                embed = await asyncio.to_thread(respond, sources, message.content)
            except Exception:
                log.exception("command %r failed", message.content)
                embed = discord.Embed(description="Internal error; see the bot's log.", colour=discord.Colour.red())
        if embed is not None:
            await message.reply(embed=embed, mention_author=False)

    return client


# ---- embed helpers ------------------------------------------------------------------------------

def _embed(company: dict, ticker: str, subject: str, description: str, colour: discord.Colour) -> discord.Embed:
    """Title is the company; `subject` (what this reply is) sits above it as the author line."""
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


def _fit(embed: discord.Embed) -> discord.Embed:
    """Drop trailing fields until the embed is within Discord's total size, saying so in the footer."""
    dropped = 0
    while len(embed) > EMBED_LIMIT - 100 and embed.fields:
        embed.remove_field(len(embed.fields) - 1)
        dropped += 1
    if dropped:
        embed.set_footer(text=f"{dropped} section(s) left out: too long for Discord. See the web UI.")
    return embed
