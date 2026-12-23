# Working on HepVar

Installation is in the [README](README.md). Run everything below from the project folder, with the virtual environment active.

## Development servers

```bash
uvicorn backend.api.main:app --reload --port 8000
```

```bash
cd frontend && npm run dev
```

## Checks

The same checks run on GitHub for every pull request.

```bash
pip install -e "backend[dev]"
pytest backend/tests -q
ruff check --config backend/pyproject.toml backend shared
cd frontend && npm run typecheck && npm run build
```

The tests need neither internet nor keys.

## Settings

HepVar reads them from the environment or from `.env`. [`.env.example`](.env.example) lists them all.

## Saved responses for the examples

`HEPVAR_DEMO_MODE=1` answers from `evidence/fixtures/`. To refresh a variant, delete its folder and `.cache/`, start the server with `HEPVAR_PERSIST_FIXTURES=1` and analyse the variant once.

Do this only for variants that may be public: `evidence/fixtures/` is part of the repository.

## Comparing with ClinVar

After changing a rule in `backend/pipeline/acmg.py`, check what it does to variants whose classification is agreed on:

```bash
python -m backend.scripts.benchmark 60 2028
```

This scores 60 pathogenic and 60 benign variants drawn at random from ClinVar and takes about four minutes. The second number picks the draw: use a new one to judge a rule, because a rule tuned on one sample always looks good on it. The result is written to `evidence/benchmark/`.

## If something does not work

| What you see | What to do |
|---|---|
| "HepVar is not running" in the browser | Start the server on port 8000 and leave that terminal open |
| "Could not be fully reached: …" in a report | The database did not answer. Wait a few minutes and analyse the variant again |
| The PDF fails and the terminal mentions `pango` or `gobject` | Install Pango: `brew install pango` on macOS, `apt install libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0` on Debian or Ubuntu |
| AlphaGenome is missing | It needs its key and `pip install -e "backend[alphagenome]"` |

`curl http://localhost:8000/health` shows which keys the server found.
