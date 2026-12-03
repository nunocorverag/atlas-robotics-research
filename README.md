# Atlas: who pays and who waits in robotics businesses?

The interface defaults to English, with a Spanish toggle in the sidebar.

Atlas is a Streamlit and SQLite research platform for comparing robotics businesses through their buyers, repeat sales, substitutes, and margins. It supports Gustavo Alexander Nuño Corvera's research internship at Tec de Monterrey with Dr. Luis Alberto Muñoz, August to December 2026.

The research question is: **who pays for a robotics business, and who finances the wait before repeat customer revenue can sustain it?** Atlas connects company cases, sourced figures, public industry participants, and a four-question screening grid. Some research records, such as biographies, remain in Spanish.

**Live app:** https://atlas-robotics.streamlit.app (read-only for visitors; model features need an access code). **Paper release:** tag [`v1.0-paper`](https://github.com/nunocorverag/atlas-robotics-research/tree/v1.0-paper).

![Atlas home page](docs/screenshots/home_en.png)

![Company profile with the four answers and sourced figures](docs/screenshots/company_en.png)

![Screening grid after the full review](docs/screenshots/grid_en.png)

![Map of segments, companies and people](docs/screenshots/map_en.png)

Screenshots from the public app after the full review (tag `v1.3-reviewed`). Use the reproducible output below for release numbers.

## Installation

Use Python **3.12**. The release was tested with Python 3.12.3, Streamlit 1.64.0, Plotly 6.9.0, and pandas 2.3.3. Direct dependencies are pinned in `requirements.txt`.

From the repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Installation requires access to the packages or a prepopulated local package cache. No package installation, model download, or network connection is needed to restore the database or count the results: `scripts/reproduce.py` uses only the Python standard library. The tests, the command line and the web interface require the installed dependencies above.

## Quick start

```bash
# Restore the shipped public snapshot into data/atlas.db.
python scripts/reproduce.py --rebuild

# Launch the interface (English by default, Spanish toggle in the sidebar).
python -m streamlit run app.py
```

Open the local address printed by Streamlit, normally `http://localhost:8501`. Browse Overview, Company, People, Grid, Compare, Map, Radar, Methods, Simulator, and Profitability without a model. The simulator is a scenario model, not an estimate of an individual company's actual cash flow.

Restoration refuses to overwrite an existing database. To create a separate copy:

```bash
python scripts/reproduce.py --rebuild --database data/reproduction.db
```

The app uses `data/atlas.db`. All relative command paths in this README assume the repository root. The database, caches, and generated reports are excluded from version control. On first startup, the app automatically restores the bundled snapshot if `data/atlas.db` is missing. An existing database is preserved.

These CLI operations work offline after rebuilding:

```bash
# Display the supported commands.
python -m atlas --help

# Generate a self-contained HTML network, including bundled D3.
python -m atlas export-map

# Print a stored screening table and source references.
python -m atlas report quadrupeds

# Inspect the public cohort already included in the snapshot.
python -m atlas radar

# Export a local database to JSON, for local use.
python -m atlas export-json
```

`export-json` writes `data/atlas_export.json` and includes local jobs and history. It is a general local export, not a privacy filter. Preserve the shipped snapshot and do not publish a replacement export without reviewing it. The public restoration tool accepts only the release's public table allowlist.

## Reproduce the reported numbers

The release snapshot is **2026-11-30**. Its latest entity update is **2026-11-06 UTC**. `data/atlas_export.json` contains the public research records extracted through the project's snapshot exporter from a read-only source database, plus the public cohort and its entries. Its `_meta` block records the date and provenance. No private database is needed.

Run the following from a clean checkout. It restores into a temporary SQLite database, validates foreign keys and database integrity, prints the results, and removes the temporary database. It never calls a model or fetches a source:

```bash
python scripts/reproduce.py
```

Exact output on `main` (tag `v1.3-reviewed`, after the full manual review):

```text
Snapshot date: 2026-11-30
Latest entity update (UTC): 2026-11-06T01:54:33+00:00
Companies (all company records): 107
Companies with a research segment: 89
Segments: 15
Grid pass: 0
Grid partial: 29
Grid fail: 16
Grid insufficient: 44
Companies with gross margin (all stored facts): 2
Companies with gross margin (visible evidence): 1
```

The paper's tag `v1.0-paper` prints the earlier totals (6 pass, 15 partial, 31 fail, 37 insufficient) because 52 of its 89 profiles were still pending review. In the full review, all 89 profiles were reviewed under the clarified rules (pass only if all four questions pass); no company passes all four, and the six earlier passes become partial. Before and after values for every company are in `data/followup/grid_review_2026-12-01.json`.

Counting rules are implemented in `atlas/reproduce.py`:

- Company records have `entities.kind = 'company'`. Of 107 records, 89 have a nonempty research segment; the other 18 are related companies without a segment. People, institutions classified as actors, and events are excluded.
- Segments are distinct nonempty segment values among company records. The snapshot contains 15, including construction. The older static segment list in the importer is not the denominator.
- Grid totals count company rows whose review is not rejected. Stored classes are `pass`, `partial`, `fail`, and `insufficient`. There are 90 stored grid rows, but one belongs to an actor; the company total is 89. Since tag `v1.3-reviewed` every profile is manually reviewed; the totals still describe research judgments, not independently validated outcomes.
- Gross-margin coverage counts distinct companies with a `gross_margin_pct` fact. The evidence-visible version additionally requires verification to be `verified` or `internal_source`, and review not to be `rejected`. Coverage is not an average margin, and a product price does not establish gross margin.

Older working counts of 81 companies in the first screen and 73 later cannot be reconciled to a dated archived dataset in this release. The code normalizes company names and aliases, and separates entity kinds and segmented companies, so scope and deduplication can affect counts. There is no retained change log proving which changes caused those two historical counts. They must not be substituted for the release results above. `data/cases.json` is a separate 37-case legacy input retained for tests and the original economic views; importing it alone does not reproduce the current research base.

This repository reproduces the numerical summary and stored screening evidence used to inspect the research. Historical narrative reports and private working documents are excluded. It does not claim to regenerate an identical paper narrative or recover earlier unpublished datasets.

## Research method

The screening grid asks four questions for each company:

1. **Time (`plazo`)**: how long until paying customers can sustain the business, and who funds the wait?
2. **Repeat sales (`venta repetida`)**: is there evidence of recurring purchases or renewals beyond a pilot, demonstration, or first sale?
3. **Substitute (`sustituto`)**: what existing tool, human process, or competing product can do the buyer's job?
4. **Margin (`margen`)**: what public evidence exists about gross margin and the economics of delivering the product or service?

A pass indicates that the stored assessment finds repeat customer revenue sustaining the business. Partial indicates a demonstrated niche or repeat sale with a substantial financing or sustainability caveat. Fail indicates that the waiting period has not closed, including failure, forced sale, or continuing dependence on outside funding. Insufficient means that the stored evidence cannot support a judgment. See `atlas/analysis.py` for the implemented classification rules.

Facts preserve source URL, quotation, publisher, date, value, unit, and source layer. Layers distinguish filings and registries, company statements, press, analysts, operators, and other perspectives. Public people and institutions appear to explain industry relationships, not as a private contact directory.

The verifier in `atlas/verify.py` can fetch a page and compare normalized quotations and numbers. It distinguishes verified, number-on-page, derived, quote-not-found, number-not-in-quote, fetch-failed, unverified, and legacy internal-source records. Human review is stored separately from verification. The app's shared visibility rule admits `verified` and `internal_source` records unless rejected.

Limits matter: quotation matching cannot prove a claim is true, independent, current, or relevant. Company marketing is not an audited result; matching a number does not establish units or context. Legacy `internal_source` records refer to earlier research inputs, not independently revalidated public pages. URLs may later change, fail, or become paywalled. The public release stores quotations and verification states rather than cached web pages. Reproducing the counts uses these frozen states; re-running `verify` or `recheck` requires network access and may change results. Stored grid assessments are interpretations and can have pending review status even when individual figures have been checked.

## Architecture and data model

```text
Streamlit app.py
  -> atlas/ui + interface.py + interface.css
  -> research, analysis, radar, evaluation, evidence retrieval
  -> atlas/store.py -> SQLite (data/atlas.db)
                         ^
                         | offline restore
                   data/atlas_export.json
  -> atlas/export.py -> portable JSON / self-contained HTML map
```

SQLite is the working store. JSON is the portable release artifact. The main tables are:

| Tables | Purpose |
| --- | --- |
| `entities` | Companies, public people, actors, and events; aliases and company segments |
| `facts`, `voices` | Numeric evidence and attributed statements with source and review metadata |
| `grid` | Four questions, prose verdict, and verdict class keyed by entity |
| `methods`, `entity_methods` | Ways of financing the waiting period and company links |
| `relations` | Links between entities, optionally tied to a supporting fact |
| `products` | Product names, prices, and references to price facts |
| `gaps` | Unanswered research questions and evidence limitations |
| `cohorts`, `radar_entries` | Public startup lists and stored layer classifications |

Stable IDs preserve evidence citations such as `[f132]`. The schema also supports embeddings, jobs, summaries, evaluations, and a local request inbox. Those working tables start empty after public restoration; on the public instance, rows created by visitors are restored from durable storage when it is configured (see *Durable storage*). The Requests page (`Requests`) remains in the UI, but no real messages, media, reply drafts, or request-derived cohort lists ship with this release. Inbox tests use invented participants and synthetic messages.

## Optional model and online features

The core reproduction workflow above requires neither a paid model nor a model server. The following extensions are optional:

- Local Ollama with models configured in `atlas.toml` enables grounded questions, embeddings, summaries, grid classification, and idea evaluation. The configured chat model is `qwen3.5:9b`; the embedding model is `embeddinggemma:300m`. These models must already be available on the local service at port 11434. Model responses and runtime depend on hardware and model versions.
- Advanced web research and image OCR use optional external command-line backends configured in `atlas.toml`. They require a separately installed and authenticated backend, and web research requires internet access. They are not exercised by the offline reproduction commands.
- Page verification requires internet access. Word report export additionally requires an installed `pandoc`; PDF text ingestion can use optional `pypdf`. Neither is required for browsing, testing the core, or reproducing counts.

Examples for an already configured local model server:

```bash
python -m atlas embed
python -m atlas analyze quadrupeds --backend ollama
python -m atlas evaluate "inspección industrial recurrente" --backend ollama
```

Evidence IDs and numeric guards constrain generated writing, but cannot establish semantic correctness. Review outputs before treating them as research findings. Keep private future imports and generated outputs out of a public release.

## Versión en línea

Deploy on Streamlit Community Cloud by selecting `nunocorverag/atlas-robotics-research`, your deployment branch, `app.py`, and Python 3.12. Dependencies come from the pinned `requirements.txt`. The first app session restores `data/atlas.db` from the bundled public snapshot; the `data/` directory must be writable. Cloud storage is temporary, so local edits and generated reports may disappear on restart.

In the app's Advanced settings, configure owner-managed secrets with fake values replaced:

```toml
GEMINI_API_KEY = "fake-owner-api-key"
ATLAS_DAILY_CAP = 100

[access_codes.fake-munoz-7f3k]
name = "Dr. Muñoz"
max_calls = 50

[access_codes.fake-rhett-a91x]
name = "Rhett"
max_calls = 10
```

Never commit `.streamlit/secrets.toml`. Environment variables also work: `GEMINI_API_KEY`, `ATLAS_ACCESS_CODES` as JSON such as `{"fake-guest": {"name": "Guest", "max_calls": 10}}`, and `ATLAS_DAILY_CAP` (default 100 across all codes per UTC day). Add or revoke a code by editing secrets and rebooting the app. Share codes privately. Cloud users enter only an access code, with no option to supply an API key. Without a valid code, the database remains freely browsable and model features are disabled. Local backends require no code.

Each actual model request, including retries and background jobs, consumes the code's total allowance and the global daily allowance atomically. Counts live in `data/model_usage.db`. Streamlit Cloud may wipe local files on restart; see *Durable storage* below. Google's API quotas also apply. Set `GEMINI_MODEL` to override `gemini-flash-latest`. Web research requires local authenticated `claude`, `codex` or `agy`; cloud Gemini retrieval uses keyword ranking.

### Durable storage (optional)

A finished analysis, question or idea evaluation shows two buttons to the session that launched it: **Save to shared archive** and **Discard**. Saved results are kept across restarts in a free [Turso](https://turso.tech) database and are visible to everyone; discarded ones are deleted; results nobody decides on disappear when the platform restarts. Set `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` in the environment or in the Streamlit secrets. `atlas/remote.py` copies only saved results, with their documents, plus the quota counters, to Turso through its HTTP API (standard library only), and at startup it restores them into the local SQLite files. The session that launched a job is recognized by a random token that never leaves the machine. The research base is never copied: it always comes from the public snapshot, so the reproduced results do not depend on Turso. No visitor identity is stored: access codes are kept only as SHA-256 digests, and a saved evaluation records the idea, date, model and result. Without the two settings, Atlas works as before with local files only.

The [Gemini free tier may use prompts and responses to improve Google products](https://ai.google.dev/gemini-api/docs/pricing). Send only public research data and public questions. Do not import private requests or messages into the public deployment.

## Follow-up: gross margins from primary filings (2026-12-01)

`data/followup/gross_margins_primary_2026-12-01.json` holds gross margin records for 14 companies in the release snapshot, taken from their own prospectuses, annual reports and SEC, HKEX, DART, Japanese and Danish filings. Each record keeps the document URL and a verbatim excerpt. To re-check them:

```bash
python scripts/verify_followup_margins.py
```

The script opens each URL and reports whether the excerpt or its numbers appear on the page. Downloaded filings are cached in `~/.cache/atlas_followup`, outside the repository.

## Tests

The standard-library runner discovers `test_*` functions in `tests/test_*.py`. Tests isolate databases in temporary directories and mock model or page-fetching calls.

```bash
python scripts/run_tests.py
python scripts/smoke_test.py
```

Release validation: **99 tests passed, offline** (the paper release tag `v1.0-paper` passes 61). Coverage includes import idempotency, evidence checks, numeric and citation guards, report generation, request parsing with synthetic data, cohort review preservation, evaluation fallbacks, snapshot round trips, empty private tables, broken-reference rejection, overwrite protection, startup restoration, mocked Gemini requests, schema fallbacks, access codes, per-code quotas and the daily cap.

With the UI dependencies installed and the working database rebuilt, an additional Streamlit interaction check is available:

```bash
python scripts/check_ui.py
```

## Repository layout

```text
app.py                    Bilingual Streamlit application
atlas/                    Storage, evidence, analysis, models, exports, and UI
atlas.toml                Model settings and public report attribution
scripts/reproduce.py      Offline database restoration and numerical results
scripts/                  Test runners and maintenance utilities
tests/                    Offline tests and synthetic inbox fixture
data/atlas_export.json    Dated public snapshot
data/*.json               Legacy cases and economic scenario inputs
research_inbox/            Public research batches and cohort source records
mockup/                   Cash-flow chart and economics modules still used by app.py
docs/screenshots/         UI screenshots (English, after the full review)
vendor/                   Bundled D3 for offline maps
PUBLIC_RELEASE_NOTES.md   Removal and redaction inventory
LICENSE                   MIT license for project code
```

`mockup/` is retained because the active simulator imports its chart and economics functions. Generated HTML maps, databases, caches, reports, virtual environments, and private working notes are not release inputs.

## Citation and license

Suggested citation:

> Nuño Corvera, Gustavo Alexander. (2026). *Atlas: Who pays and who waits in robotics businesses?* Research internship, Tec de Monterrey, August to December 2026. Advisor: Dr. Luis Alberto Muñoz. Public data snapshot: November 30, 2026.

License: **MIT**. See [LICENSE](LICENSE). Quoted research material remains attributable to its linked sources. Bundled D3 retains its separate ISC license in `vendor/LICENSE`.

## Technical Report

The extended technical report (architecture, data model, evidence pipeline, screening method, interface, tests and reproduction) is in [`docs/technical_report/technical_report.pdf`](docs/technical_report/technical_report.pdf), with its LaTeX source in the same folder.

Stored codes are defined in `atlas/codes.py`; imports normalize historical research inputs to them, and researcher prose is preserved verbatim.
