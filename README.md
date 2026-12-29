# Regional Basketball Designations Finder

[![CI](https://github.com/giuliodido/basketball-designations-finder/actions/workflows/ci.yml/badge.svg)](https://github.com/giuliodido/basketball-designations-finder/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Referee and table official assignments are published game by game on the Italian Basketball Federation results page (`fip.it/risultati`).
Collecting them for a list of people meant manual searching and copying. This desktop tool does it for a date range and exports CSV, JSON and ready-to-paste text.
Independent project, not affiliated with or endorsed by FIP. The interface is in Italian.

## Visual Walkthrough

All screenshots use synthetic data.

### 1. Main window

![Main window](docs/screenshots/01-gui-main.png)

### 2. Search results with a text filter

![Search results with a text filter](docs/screenshots/02-gui-filtered-results.png)

### 3. Export values, with a hostile formula cell neutralised

![Export values, with a hostile formula cell neutralised](docs/screenshots/03-export-preview.png)

## Architecture & Data Flow

```mermaid
flowchart LR
    GUI["Tkinter GUI"] -->|"worker thread"| S["Search"]
    S --> C["HTTP client: rate limit, retry, cache"]
    C --> WEB["fip.it"]
    S -.->|"fallback"| SEL["Selenium"]
    SEL --> WEB
    C --> P["HTML parser"]
    P --> F["Name and competition filters"]
    F -->|"queue"| GUI
    F --> E["CSV, JSON, text export"]
```

`gui` calls `scraper`, `filters` and `exporter`; none of them import `gui`. The HTTP session is injected, which is how demo mode and the tests replace the network.

- Referee search by surname and date range, with fallback query strategies.
- Table official search, which the site does not offer directly: competitions, phases, groups and match days are scanned and matched locally.
- Filters by competition, territory and person, plus a free-text filter over the results.
- Discovery of the competition catalogue from the portal menus.
- Import and export of people lists, with validation.
- Export to CSV and JSON, and short text blocks for social media graphics.

A search that cannot verify a source reports the person as "verification incomplete" instead of "no assignment".

## Security & Engineering Design

| Attack Vector / Requirement | Control Implemented | Code Reference |
|---|---|---|
| Load on the source site | One limiter with a configurable interval (default 0.5 s), identifying User-Agent | `src/designations/scraper/http.py` |
| Transient failures | Retries with backoff on 429 and 5xx, honouring `Retry-After` | `src/designations/scraper/http.py` |
| Untrusted scraped text | Control characters removed, length bounded | `src/designations/models.py` |
| CSV formula injection and path traversal | Cells neutralised, export names reduced to one safe component | `src/designations/exporter/files.py` |
| Malformed imported lists | Full validation before anything is written | `src/designations/storage/store.py` |
| False "no assignment" | Unverifiable sources are reported as incomplete | `src/designations/scraper/validation.py` |
| Responsive GUI, thread safety | Worker thread talks to Tk only through a queue | `src/designations/gui/app.py` |

Review of the original code: [CODE_AND_SECURITY_AUDIT.md](CODE_AND_SECURITY_AUDIT.md).

Local SAST and exploit tests: [PENTEST_REPORT.md](PENTEST_REPORT.md).

## Quickstart (Local Demo in 60 seconds)

Requires Python 3.11 or later with Tk.

```bash
git clone https://github.com/giuliodido/basketball-designations-finder.git
cd basketball-designations-finder
pip install -r requirements-dev.txt
pytest -q
python main.py --demo
```

Demo mode uses the fictional pages in `sample_data/` and makes no network requests. Press "CERCA ARBITRI" or "CERCA UFFICIALI DI CAMPO". Headless: `python main.py --demo --no-gui --export results.json`.

Live use: `python main.py`. Google Chrome is needed only for the browser fallback. Check the site's terms of use and `robots.txt` first.

## Known Limitations & Roadmap

1. The parser depends on the current page markup and can break when it changes.
2. Only HTML is parsed; PDF documents are not supported.
3. Automated tests do not exercise the live site. A scheduled smoke check is the next step.
