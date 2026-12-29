# Code and Security Audit (original v5.0 code base)

Scope: the desktop application as it existed before the refactoring. The 94 original unit tests were executed against the original code and all passed; that run is the behavioural baseline.

## 1. Architecture

| Finding | Location (original) | Impact |
|---|---|---|
| `core.py` (about 2,100 lines) mixed data models, HTML parsing, name matching, HTTP access and search orchestration | `core.py` | A change in the site markup and a change in a business rule touched the same file |
| `ui.py` (about 1,800 lines) held every window, plus CSV export and result filtering | `ui.py` | Export and filtering could not be tested without a Tk display |
| Flat module layout, no package | repository root | No dependency direction between layers |

## 2. Network behaviour and resilience

| Finding | Location | Impact |
|---|---|---|
| Browser fallback used `time.sleep(0.5)` and a manual polling loop with `time.sleep(0.22)` | `browser_fip.py` | Slower than needed on fast pages, unreliable on slow ones |
| Delays were scattered fixed sleeps; many requests in the UDC scan had none | `core.py`, `catalog.py` | No real upper bound on request rate |
| Retry with backoff existed (urllib3, 2 attempts), without an explicit `Retry-After` setting and with short backoff | `core.py` `FIPScraper` | Adequate for transient errors, not tunable |
| User-Agent impersonated a desktop Chrome browser | `core.py` | The site operator could not identify the client |
| Browser closed only on the normal exit path of the UDC search | `core.py` `_search_udc` | An exception during analysis could leave a headless Chrome process running |
| No cache across runs | - | Repeated searches downloaded the same pages again |

`https://fip.it/robots.txt` was read during the audit: it disallows nothing for generic agents and declares no crawl delay.

## 3. Input and output safety

| Finding | Location | Impact |
|---|---|---|
| CSV export wrote scraped text unescaped | `ui.py` `export_csv` | Spreadsheet formula injection (CWE-1236) |
| Default export file name was built from free-text date fields | `ui.py` `export_csv` | Invalid or path-like names could reach the save dialog |
| Extracted records were not validated | `core.py` `parse_games_from_html` | Empty or malformed records could propagate to exports |
| No JSON export of results | - | Graphic templates had to parse CSV |

The import of shared people lists was already validated carefully (size limit, field checks, no partial writes). It has been kept.

## 4. Testing

A unit test suite existed, but its fixtures used real names, clubs and venues, so it could not be published. It was replaced by a suite built only on fictional data. There was no offline mode: the application could not be tried without the live site.

## 5. Privacy and repository hygiene

Removed before publication:

- a default list of real referees and officials, with home towns, in `storage.py`;
- a personal e-mail address in the GUI, in exported list files and in build metadata;
- test fixtures and live-test scripts referring to real people and matches;
- build output (`build/`), compiled Python caches, debug notes, validation reports and other working documents;
- the whole git history.

## 6. Out of scope

- The original code parses HTML only. It contains no PDF download or PDF parsing, and none was added.
- Windows/macOS packaging scripts were removed because they depended on the old layout.
- The live site was not queried end to end during this refactoring.
