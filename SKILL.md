---
name: ccf-paper-search
description: Search for papers from CCF-recommended international conferences and journals through open web sources rather than DBLP. Use when Codex needs to find papers by CCF rank A/B/C, CCF subject area, venue acronym/name, publication year, topic query, DOI/title metadata, arXiv, Google Scholar, ResearchGate, general search engines, university/lab PDF pages, or to build CSV/JSON bibliographies with source links and PDF candidates.
---

# CCF Paper Search

Use this skill to search CCF-recommended venue papers through open web sources. Do not use DBLP as the paper retrieval source. Use the CCF catalog only to constrain venue/rank/field, then search across Google Scholar, arXiv, ResearchGate, general search engines, and university/lab PDF pages.

## Quick Start

Run the helper from this skill directory or by absolute path:

```bash
python3 scripts/ccf_paper_search.py venues --rank A --type conference
python3 scripts/ccf_paper_search.py search "graph neural network" --rank A --year-from 2023 --format csv
python3 scripts/ccf_paper_search.py arxiv "graph neural network" --limit 10 --format json
```

If no `--catalog` CSV is supplied, the helper checks for an optional local cache at `references/ccf_catalog.csv` (not tracked by default) and otherwise fetches the online CCF catalog source. Use `update-catalog` to save a reusable local cache:

```bash
python3 scripts/ccf_paper_search.py update-catalog --output references/ccf_catalog.csv
```

## Workflow

1. For CCF-ranked discovery, update or load a catalog first.
2. Use `venues` to verify the target rank, area, venue type, or acronym before searching.
3. Use `search` to generate source-specific web queries. Open or run those queries with the available browser/web search tools; prioritize direct PDF and author/university/lab pages when available.
4. Use `arxiv` for arXiv-native metadata and PDF links. Treat arXiv as preprint evidence; verify venue acceptance separately through the paper page, proceedings page, author page, or publisher page.
5. For Google Scholar and ResearchGate, avoid scraping protected pages. Use them as discovery surfaces, then follow through to public PDF, DOI, arXiv, institutional repository, or publisher pages.
6. Export `csv` for spreadsheets and `json` for downstream scripts. Include the search source and the CCF catalog rows used when CCF rank/area attribution matters.

## CLI Capabilities

- `update-catalog`: fetch a CCF catalog page and write normalized CSV with `acronym`, `name`, `rank`, `type`, `field`, source-provided venue URL, and `source_url`.
- `venues`: list venues filtered by `--rank`, `--type`, `--field`, or `--venue`.
- `search`: generate Google Scholar, arXiv, ResearchGate, general search, and university/lab PDF search URLs for selected CCF venues.
- `arxiv`: query arXiv's public API and return metadata plus abstract/PDF links.
- `self-test`: run offline parser checks.

## Data Source Notes

Read `references/data_sources.md` when changing data sources, debugging catalog parsing, or explaining coverage limitations.

Treat CCF catalog data as versioned and source-dependent. Report the source URL and retrieval date when producing formal bibliographies. Do not use DBLP for paper retrieval in this skill; if a catalog row contains a DBLP link, treat it only as catalog metadata for identifying the venue.

When presenting results, separate "found candidate" from "verified CCF venue paper." A result is verified only after the title, venue, and year are confirmed from a reliable source such as the proceedings page, publisher page, DOI landing page, author CV/page, or an accepted-paper list.
