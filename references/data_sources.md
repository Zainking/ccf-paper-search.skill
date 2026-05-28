# Data Sources

## CCF Catalog

Default catalog source: `https://ccf.atom.im/`

The helper expects an HTML page containing CCF-recommended venues. It normalizes rows into:

- `acronym`: venue short name such as `SIGMOD`, `TOIS`, or `NeurIPS`
- `name`: full venue name when available
- `rank`: `A`, `B`, or `C`
- `type`: `conference` or `journal`
- `field`: CCF subject area when detectable
- `dblp_url`: source-provided venue URL retained for catalog compatibility; do not use it for paper retrieval
- `source_url`: catalog page that supplied the row

If the default page changes structure, pass another source with `--source`, or create a CSV manually with the columns above.

## Open Web Search

Paper search should be web-first, not DBLP-first. Use these sources flexibly:

- Google Scholar: use for citation/discovery, then follow to public copies. Do not scrape it.
- arXiv: use the public API for preprints and PDF links.
- ResearchGate: use for discovery and author-uploaded copies where accessible. Do not scrape login-gated content.
- General search engines: combine topic, venue acronym, year, title fragments, and `filetype:pdf`.
- University/lab/author pages: prioritize direct PDFs on `.edu`, university domains, lab sites, personal academic pages, and institutional repositories.

Useful query patterns:

- `"<topic>" "<venue>" "<year>" filetype:pdf`
- `"<paper title>" filetype:pdf`
- `site:edu "<venue>" "<topic>" filetype:pdf`
- `site:arxiv.org "<topic>" "<venue>"`
- `site:researchgate.net/publication "<paper title>"`

## Verification

Treat web search results as candidates. Verify CCF venue membership by matching title, venue, and year against an accepted-paper list, proceedings page, publisher landing page, DOI page, or author-hosted publication list. Prefer direct PDFs only after recording a stable metadata source.
