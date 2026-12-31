# Draupnir

Fundamental stock analysis on SEC EDGAR data: financial statements, DCF and P/E valuations,
a Graham rating and key ratios with benchmarks. Served through a localhost web UI (a Next.js app over a JSON API) and a Discord bot.

## Starting the stack

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.11+ for you). Each company is fetched
from SEC (and prices from Yahoo) on first use and kept in memory. Only the results of the last Graham
finder search are stored on disk, in `~/.draupnir/`.

1. **Configure.** Copy the template and fill it in:

   ```sh
   cp .env.example .env
   ```

   - `DRAUPNIR_SEC_USER_AGENT` (required): your name and contact email, e.g.
     `"Draupnir you@example.com"`. SEC's fair-access policy requires it; the app refuses to start without it.
   - `DRAUPNIR_DISCORD_TOKEN`, `DRAUPNIR_DISCORD_USERS`: only for the Discord bot (see step 4).

2. **Install dependencies.**

   ```sh
   uv sync
   ```

3. **Run the web UI.** Start the JSON API, then the web UI in a second terminal (needs Node.js):

   ```sh
   uv run --env-file .env draupnir serve        # JSON API on http://127.0.0.1:5001/api
   cd frontend && npm install && npm run dev    # web UI on http://localhost:5000
   ```

   Open http://localhost:5000 and search for any ticker. The first page for a company takes a few seconds
   while SEC is fetched; restarting the API clears the in-memory cache.

4. **Run the Discord bot** (optional, in a second terminal).

   In the [Discord developer portal](https://discord.com/developers/applications), create a bot,
   enable the **Message Content** intent, invite it to your server, and put its token in
   `DRAUPNIR_DISCORD_TOKEN`. Put the Discord user IDs it should answer, comma-separated, in
   `DRAUPNIR_DISCORD_USERS`. Then:

   ```sh
   uv run --env-file .env draupnir discord
   ```

   Commands: `!summary`, `!dcf`, `!pe`, `!ratios`, `!explain`, `!graham`, `!help`.

5. **Or run both with one command.**

   ```sh
   uv run --env-file .env draupnir all          # JSON API on :5001 + Discord bot
   ```

   To run the API on another port, pass `--port N` and start the web UI with
   `DRAUPNIR_API_URL=http://127.0.0.1:N npm run dev`.

   Both share one in-memory cache, so a company loaded on the web is instant in Discord and vice
   versa. Ctrl+C stops both. Needs the Discord settings from step 4.

## Tests

```sh
uv run pytest
```

See CLAUDE.md for architecture and conventions.
