# Draupnir

Fundamental stock analysis on SEC EDGAR data: statements, valuations (Buffettology, DCF, P/E), Graham rating, ratios,
ETFs and portfolio risk. A localhost web UI (`frontend/`, Next.js) over a Flask JSON API, and a Discord bot.

## Where things are written down

- **The owner's Obsidian vault is the main record**: current state, open items, decisions and why, how each analysis
  works, data quirks, runbook. Its path is in `CLAUDE.local.md`. Start with `Draupnir Agent Guide.md`, which says what
  to read per task and what to update. The code wins when they disagree.
- **A calculation's exact method** is its module's docstring (`services/valuation/*.py`, `services/graham.py`, ...).
- **This file** holds only what every session needs. Status, history and decisions go in the vault, not here.

## Rules

- Never deferred: parameterized SQL (if SQL returns), no hardcoded secrets, no bare `except:` that swallows errors.
- Never hardcode anyone's email. Settings come from `.env`, read only by `config.py`; the owner writes `.env`.
- Every change goes through a reviewed pull request; never push to `main`. Ask the owner before merging user-facing
  frontend changes.
- **After every change, bring the vault up to date** before calling the work done: the notes its agent guide lists for
  that kind of change, checked against the code, and the current state again after a merge.
- User-facing changes get an entry in `frontend/lib/releases.ts`.
- Do not change the behavior of a known bug unless asked. Each is marked `# KNOWN-BUG(<id>)` at its site:

| id | where | bug |
|----|-------|-----|
| TAG-OR | services/valuation/dcf.py | statement filter applies only to the first tag in OR'd tag lists |
| CAPEX-TAGS | services/valuation/dcf.py | capex list includes non-cash / net concepts |

## Commands

```sh
uv sync                                       # install (Python >=3.11 managed by uv)
uv run --env-file .env draupnir all           # JSON API on :5001 + Discord bot (`serve` / `discord` for one of them)
uv run pytest
cd frontend && npm install && npm run dev     # web UI on http://localhost:5000, needs the API
cd frontend && npm test && npm run lint && npx tsc --noEmit && npm run build   # stop `npm run dev` before the build
```

## Architecture

- `cli` -> `api` / `bot` -> `services` -> `models`. `cli.py` is the entry point and wires `clients` into `services`.
- `clients/` does all network I/O. `services/` gets data and callables as arguments; `services/ingest.py` and
  `services/valuation/` stay pure (never import `clients`, `storage` or `api`). `models/` imports nothing from the project.
- Helpers shared by features live in small modules of their own (`figures`, `eps`, `growth`, `returns`, `lookups`).
- Companies are fetched on demand and kept in memory. The only thing stored on disk is the last Graham finder search
  (`config.GRAHAM_FINDER_FILE`).
- `data/` holds the tables the code reads: `tag_map.csv` (which SEC tags are loaded; others are "not reported") and
  `industry_pe.csv` (highest sale P/E per industry; the first matching row wins).
- New valuation model: subclass `ValuationModel`, register it in `MODELS` (`services/valuation/__init__.py`), then add
  it to `Valuation.tsx` and the bot's `COMMANDS`. New analysis page: an entry in `frontend/lib/tools.ts` and its component.

## Conventions

- Money is a float, never text. Step tables show company-wide amounts in millions of USD (`Step.unit`), per-share
  figures in plain USD.
- Expected "no answer" failures raise `AnalysisError`, whose message the user sees.
- `tests/` mirrors `src/draupnir/`; valuation functions get worked-example tests.
