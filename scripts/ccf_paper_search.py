#!/usr/bin/env python3
"""Plan and run open-web searches for CCF-ranked venue papers.

This script intentionally uses only Python's standard library.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import io
import json
import re
import socket
import sys
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from dataclasses import dataclass, asdict
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable


DEFAULT_CATALOG_SOURCE = "https://ccf.atom.im/"
ARXIV_API = "http://export.arxiv.org/api/query"
USER_AGENT = "ccf-paper-search/1.0"


@dataclass
class Venue:
    acronym: str
    name: str = ""
    rank: str = ""
    type: str = ""
    field: str = ""
    dblp_url: str = ""
    source_url: str = ""


@dataclass
class Paper:
    title: str
    authors: str = ""
    year: str = ""
    venue: str = ""
    type: str = ""
    doi: str = ""
    url: str = ""
    ccf_rank: str = ""
    ccf_field: str = ""
    ccf_venue: str = ""
    source: str = ""
    pdf_url: str = ""


@dataclass
class WebQuery:
    source: str
    query: str
    url: str
    ccf_venue: str = ""
    ccf_rank: str = ""
    ccf_field: str = ""
    note: str = ""


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            return resp.read().decode(charset, errors="replace")
    except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
        raise SystemExit(f"network error while fetching {url}: {exc}") from exc


def fetch_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return resp.read()
    except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
        raise SystemExit(f"network error while fetching {url}: {exc}") from exc


class CatalogParser(HTMLParser):
    def __init__(self, source_url: str):
        super().__init__(convert_charrefs=True)
        self.source_url = source_url
        self.rows: list[tuple[list[tuple[str, str]], str, str, str]] = []
        self._row: list[tuple[str, str]] | None = None
        self._cell: list[str] | None = None
        self._cell_links: list[str] = []
        self._capture_heading: str | None = None
        self._heading_text: list[str] = []
        self.current_field = ""
        self.current_rank = ""
        self.current_type = ""
        self._current_href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {k: v or "" for k, v in attrs}
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = []
            self._cell_links = []
        elif tag in {"h1", "h2", "h3", "h4"}:
            self._capture_heading = tag
            self._heading_text = []
        elif tag == "a":
            self._current_href = attrs_dict.get("href", "")
            if self._cell is not None and self._current_href:
                self._cell_links.append(self._current_href)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._row is not None and self._cell is not None:
            text = clean(" ".join(self._cell))
            links = " ".join(self._cell_links)
            self._row.append((text, links))
            self._cell = None
            self._cell_links = []
        elif tag == "tr" and self._row is not None:
            if any(cell[0] or cell[1] for cell in self._row):
                self.rows.append((self._row, self.current_field, self.current_rank, self.current_type))
            self._row = None
        elif tag == self._capture_heading:
            self._apply_heading(clean(" ".join(self._heading_text)))
            self._capture_heading = None
            self._heading_text = []
        elif tag == "a":
            self._current_href = ""

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)
        if self._capture_heading:
            self._heading_text.append(data)

    def _apply_heading(self, text: str) -> None:
        if not text:
            return
        m_rank = re.search(r"(?<![A-Za-z])([ABC])\s*类|\b(?:Rank|Category)\s*([ABC])\b", text, re.I)
        if m_rank:
            self.current_rank = (m_rank.group(1) or m_rank.group(2)).upper()
        if "期刊" in text or re.search(r"\bJournals?\b", text, re.I):
            self.current_type = "journal"
        elif "会议" in text or re.search(r"\bConferences?\b", text, re.I):
            self.current_type = "conference"
        if not re.search(r"(?<![A-Za-z])[ABC]\s*类|\b(?:Rank|Category)\s*[ABC]\b|会议|Conferences?|期刊|Journals?", text, re.I):
            self.current_field = text


def clean(value: str) -> str:
    return html.unescape(value).replace("\xa0", " ").strip()


def normalize_rank(value: str) -> str:
    match = re.search(r"\b([ABC])\b|([ABC])\s*类", value, re.I)
    return (match.group(1) or match.group(2)).upper() if match else ""


def normalize_type(value: str) -> str:
    low = value.lower()
    if "journal" in low or "期刊" in value:
        return "journal"
    if "conference" in low or "会议" in value:
        return "conference"
    return ""


def parse_catalog(html_text: str, source_url: str) -> list[Venue]:
    parser = CatalogParser(source_url)
    parser.feed(html_text)
    venues: list[Venue] = []
    seen: set[tuple[str, str]] = set()
    for row, row_field, row_rank, row_type in parser.rows:
        texts = [cell[0] for cell in row]
        links = [cell[1] for cell in row if cell[1]]
        joined = " | ".join(texts)
        if re.search(r"简称|全称|出版社|网址|领域|类别|序号|Acronym|Name", joined, re.I):
            continue
        dblp_url = next((link for link in links if "dblp" in link), "")
        if dblp_url and dblp_url.startswith("//"):
            dblp_url = "https:" + dblp_url
        elif dblp_url and dblp_url.startswith("/"):
            dblp_url = urllib.parse.urljoin(source_url, dblp_url)

        rank = next((normalize_rank(text) for text in texts if normalize_rank(text)), "")
        rank = rank or row_rank
        venue_type = next((normalize_type(text) for text in texts if normalize_type(text)), "")
        venue_type = venue_type or row_type
        acronym = guess_acronym(texts, dblp_url)
        if not acronym or not (rank or dblp_url):
            continue
        name = guess_name(texts, acronym)
        field = guess_field(texts, row_field)
        key = (acronym.lower(), dblp_url.lower())
        if key in seen:
            continue
        seen.add(key)
        venues.append(
            Venue(
                acronym=acronym,
                name=name,
                rank=rank,
                type=venue_type,
                field=field,
                dblp_url=dblp_url,
                source_url=source_url,
            )
        )
    return venues


def guess_acronym(texts: list[str], dblp_url: str) -> str:
    for text in texts:
        candidate = clean(text)
        if 1 < len(candidate) <= 24 and re.fullmatch(r"[A-Za-z][A-Za-z0-9.+&/-]*", candidate):
            return candidate
    if dblp_url:
        parts = [p for p in urllib.parse.urlparse(dblp_url).path.split("/") if p]
        if parts:
            return parts[-1].replace("index.html", "").upper()
    return ""


def guess_name(texts: list[str], acronym: str) -> str:
    for text in texts:
        if text and text != acronym and len(text) > len(acronym) and not normalize_rank(text):
            if not re.fullmatch(r"\d+", text) and not normalize_type(text) and not looks_like_field(text):
                return text
    return ""


def guess_field(texts: list[str], fallback: str) -> str:
    for text in texts:
        if looks_like_field(text):
            if len(text) <= 40:
                return text
    return fallback


def looks_like_field(text: str) -> bool:
    return any(
        token in text
        for token in [
            "计算机",
            "网络",
            "软件",
            "人工智能",
            "数据库",
            "交叉",
            "人机交互",
            "普适计算",
            "图形学",
            "多媒体",
        ]
    )


def read_catalog(path: Path) -> list[Venue]:
    if not path.is_file():
        raise SystemExit(f"error: catalog CSV not found: {path}")
    valid_keys = set(asdict(Venue("")).keys())
    try:
        with path.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames or not ({"acronym", "name"} & set(reader.fieldnames)):
                raise SystemExit(f"error: catalog CSV missing required 'acronym'/'name' columns: {path}")
            venues: list[Venue] = []
            for row in reader:
                filtered = {k: (v or "") for k, v in row.items() if k in valid_keys}
                if "acronym" not in filtered:
                    filtered["acronym"] = ""
                venues.append(Venue(**filtered))
            return venues
    except OSError as exc:
        raise SystemExit(f"error: cannot read catalog CSV {path}: {exc}") from exc


def write_catalog(venues: list[Venue], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(asdict(Venue("")).keys()))
        writer.writeheader()
        for venue in venues:
            writer.writerow(asdict(venue))


def default_catalog_path() -> Path:
    return Path(__file__).resolve().parents[1] / "references" / "ccf_catalog.csv"


def load_or_fetch_catalog(args: argparse.Namespace) -> list[Venue]:
    if getattr(args, "catalog", None):
        return read_catalog(Path(args.catalog))
    path = default_catalog_path()
    if path.exists():
        return read_catalog(path)
    source = getattr(args, "source", DEFAULT_CATALOG_SOURCE)
    return parse_catalog(fetch_text(source), source)


def filter_venues(venues: Iterable[Venue], args: argparse.Namespace) -> list[Venue]:
    selected = list(venues)
    if getattr(args, "rank", None):
        ranks = {r.upper() for r in args.rank}
        selected = [v for v in selected if v.rank.upper() in ranks]
    if getattr(args, "type", None):
        selected = [v for v in selected if v.type.lower() == args.type.lower()]
    if getattr(args, "field", None):
        needle = args.field.lower()
        selected = [v for v in selected if needle in v.field.lower()]
    if getattr(args, "venue", None):
        selected = [v for v in selected if any(matches_venue_filter(v, n) for n in args.venue)]
    return selected


def matches_venue_filter(venue: Venue, needle: str) -> bool:
    needle = needle.strip().lower()
    if not needle:
        return False
    if venue.acronym.lower() == needle:
        return True
    if len(needle) <= 8 and re.fullmatch(r"[a-z0-9.+&/-]+", needle):
        return False
    pattern = rf"\b{re.escape(needle)}\b"
    return bool(re.search(pattern, venue.acronym.lower()) or re.search(pattern, venue.name.lower()))


def build_web_queries(
    topic: str,
    venues: list[Venue],
    year_from: int | None,
    year_to: int | None,
    engines: list[str],
    limit: int,
) -> list[WebQuery]:
    selected_venues = venues or [Venue(acronym="")]
    queries: list[WebQuery] = []
    for venue in selected_venues[:limit]:
        base_terms = [topic]
        if venue.acronym:
            base_terms.append(venue.acronym)
        if venue.name:
            base_terms.append(venue.name)
        if year_from and year_to and year_from == year_to:
            base_terms.append(str(year_from))
        elif year_from or year_to:
            base_terms.append(" ".join(str(y) for y in [year_from, year_to] if y))
        base = quote_terms(base_terms)
        pdf_query = f"{base} filetype:pdf"
        for engine in engines:
            queries.append(make_web_query(engine, base, pdf_query, venue))
    return queries


def quote_terms(terms: Iterable[str]) -> str:
    cleaned = [clean(term) for term in terms if clean(term)]
    return " ".join(f'"{term}"' if " " in term else term for term in cleaned)


def make_web_query(engine: str, base_query: str, pdf_query: str, venue: Venue) -> WebQuery:
    engine = engine.lower()
    query = base_query
    note = "Discovery query; verify title, venue, and year from a reliable source."
    if engine in {"google", "web"}:
        query = pdf_query
        url = "https://www.google.com/search?" + urllib.parse.urlencode({"q": query})
        source = "google-web"
        note = "Prioritize direct PDFs, DOI pages, author pages, and proceedings pages."
    elif engine in {"google-scholar", "scholar"}:
        url = "https://scholar.google.com/scholar?" + urllib.parse.urlencode({"q": query})
        source = "google-scholar"
        note = "Use for discovery only; do not scrape protected pages."
    elif engine == "arxiv":
        url = "https://arxiv.org/search/?" + urllib.parse.urlencode(
            {"query": query, "searchtype": "all", "source": "header"}
        )
        source = "arxiv"
        note = "Preprint source; verify CCF venue acceptance separately."
    elif engine in {"researchgate", "research-gate"}:
        query = f"site:researchgate.net/publication {base_query}"
        url = "https://www.google.com/search?" + urllib.parse.urlencode({"q": query})
        source = "researchgate"
        note = "Use only accessible author-uploaded pages; do not bypass login gates."
    elif engine in {"university-pdf", "university", "edu-pdf"}:
        query = f'(site:edu OR site:ac.uk OR site:edu.cn) {pdf_query}'
        url = "https://www.google.com/search?" + urllib.parse.urlencode({"q": query})
        source = "university-pdf"
        note = "Look for author, lab, course, and institutional repository PDFs."
    else:
        url = "https://www.google.com/search?" + urllib.parse.urlencode({"q": pdf_query})
        source = engine
    return WebQuery(
        source=source,
        query=query,
        url=url,
        ccf_venue=venue.acronym,
        ccf_rank=venue.rank,
        ccf_field=venue.field,
        note=note,
    )


def parse_arxiv_xml(xml_bytes: bytes, year_from: int | None = None, year_to: int | None = None) -> list[Paper]:
    root = ET.fromstring(xml_bytes)
    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    papers: list[Paper] = []
    for entry in root.findall("atom:entry", ns):
        published = entry.findtext("atom:published", default="", namespaces=ns)
        year = published[:4]
        if year_from and year.isdigit() and int(year) < year_from:
            continue
        if year_to and year.isdigit() and int(year) > year_to:
            continue
        authors = [
            clean(author.findtext("atom:name", default="", namespaces=ns))
            for author in entry.findall("atom:author", ns)
        ]
        pdf_url = ""
        for link in entry.findall("atom:link", ns):
            if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
                pdf_url = link.attrib.get("href", "")
        papers.append(
            Paper(
                title=clean(entry.findtext("atom:title", default="", namespaces=ns)),
                authors="; ".join(a for a in authors if a),
                year=year,
                venue="arXiv",
                type="preprint",
                url=entry.findtext("atom:id", default="", namespaces=ns),
                source="arxiv",
                pdf_url=pdf_url,
            )
        )
    return papers


def search_arxiv(query: str, limit: int, year_from: int | None, year_to: int | None) -> list[Paper]:
    params = {
        "search_query": f"all:{query}",
        "start": "0",
        "max_results": str(limit),
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    return parse_arxiv_xml(fetch_bytes(ARXIV_API + "?" + urllib.parse.urlencode(params)), year_from, year_to)


def emit(rows: Iterable[object], fmt: str) -> None:
    dicts = [asdict(row) for row in rows]
    if fmt == "json":
        json.dump(dicts, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return
    if not dicts:
        return
    writer = csv.DictWriter(sys.stdout, fieldnames=list(dicts[0].keys()))
    writer.writeheader()
    writer.writerows(dicts)


def command_update_catalog(args: argparse.Namespace) -> None:
    venues = parse_catalog(fetch_text(args.source), args.source)
    write_catalog(venues, Path(args.output))
    print(json.dumps({"output": args.output, "venues": len(venues), "source": args.source}, ensure_ascii=False))


def command_venues(args: argparse.Namespace) -> None:
    emit(filter_venues(load_or_fetch_catalog(args), args), args.format)


def command_search(args: argparse.Namespace) -> None:
    venues = filter_venues(load_or_fetch_catalog(args), args) if args.use_catalog else []
    engines = args.engine or ["google", "google-scholar", "arxiv", "researchgate", "university-pdf"]
    queries = build_web_queries(args.query, venues, args.year_from, args.year_to, engines, args.limit)
    emit(queries, args.format)


def command_arxiv(args: argparse.Namespace) -> None:
    emit(search_arxiv(args.query, args.limit, args.year_from, args.year_to), args.format)


def command_self_test(_: argparse.Namespace | None = None) -> None:
    # 1. HTML catalog parser & rank/type/field inheritance
    sample_html = """
    <h2>人机交互与普适计算</h2>
    <h3>A 类会议</h3>
    <table>
      <tr><th>序号</th><th>简称</th><th>全称</th><th>网址</th></tr>
      <tr><td>1</td><td>CHI</td><td>ACM Conference on Human Factors in Computing Systems</td><td><a href="http://dblp.uni-trier.de/db/conf/chi/">dblp</a></td></tr>
    </table>
    <h3>C 类会议</h3>
    <table>
      <tr><td>1</td><td>INTERSPEECH</td><td>Conference of the International Speech Communication Association</td><td><a href="//dblp.uni-trier.de/db/conf/interspeech/">dblp</a></td></tr>
    </table>
    """
    parsed = parse_catalog(sample_html, DEFAULT_CATALOG_SOURCE)
    assert len(parsed) == 2 and parsed[0].acronym == "CHI" and parsed[0].rank == "A" and parsed[0].type == "conference"
    assert parsed[1].acronym == "INTERSPEECH" and parsed[1].rank == "C" and parsed[1].dblp_url.startswith("https://")

    # 2. Venue filter exact acronym vs short-substring non-collision
    chi_only = filter_venues(parsed, argparse.Namespace(rank=["A"], type="conference", field="人机交互", venue=["CHI"]))
    assert [v.acronym for v in chi_only] == ["CHI"]
    assert not matches_venue_filter(Venue(acronym="TOCHI", name="ACM Transactions on Computer-Human Interaction"), "CHI")

    # 3. Web query builder
    queries = build_web_queries(
        "graph neural network",
        [Venue(acronym="SIGMOD", rank="A", field="database")],
        2024,
        2024,
        ["google", "google-scholar", "arxiv", "researchgate", "university-pdf"],
        5,
    )
    assert len(queries) == 5
    assert any(q.source == "university-pdf" and "filetype%3Apdf" in q.url for q in queries)

    # 4. Offline arXiv Atom XML parser & year bounds
    sample_atom = b"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2405.00001v1</id>
        <published>2024-05-01T00:00:00Z</published>
        <title> Gaze-Lock Under Badges </title>
        <author><name>Alice Smith</name></author>
        <link href="http://arxiv.org/pdf/2405.00001v1" title="pdf" type="application/pdf"/>
      </entry>
      <entry>
        <id>http://arxiv.org/abs/2201.00001v1</id>
        <published>2022-01-01T00:00:00Z</published>
        <title>Old Preprint</title>
      </entry>
    </feed>"""
    papers = parse_arxiv_xml(sample_atom, year_from=2023, year_to=2025)
    assert len(papers) == 1 and papers[0].year == "2024" and papers[0].pdf_url.endswith("2405.00001v1")

    sample_csv = io.StringIO()
    writer = csv.DictWriter(sample_csv, fieldnames=list(asdict(Venue("")).keys()))
    writer.writeheader()
    writer.writerow(asdict(Venue(acronym="SIGMOD", rank="A", type="conference")))
    assert "SIGMOD" in sample_csv.getvalue()
    print("self-test ok: HTML catalog parser, venue acronym filter, web query builder, and arXiv XML parser verified")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", help="Catalog CSV with ccf-paper-search columns.")
    parser.add_argument("--source", default=DEFAULT_CATALOG_SOURCE, help="CCF catalog HTML source.")
    sub = parser.add_subparsers(dest="command", required=True)

    update = sub.add_parser("update-catalog", help="Fetch and save normalized CCF catalog CSV.")
    update.add_argument("--source", default=DEFAULT_CATALOG_SOURCE)
    update.add_argument("--output", default=f"ccf_catalog_{dt.date.today().isoformat()}.csv")
    update.set_defaults(func=command_update_catalog)

    venues = sub.add_parser("venues", help="List CCF venues.")
    add_filters(venues)
    venues.add_argument("--format", choices=["csv", "json"], default="csv")
    venues.set_defaults(func=command_venues)

    search = sub.add_parser("search", help="Generate open-web paper search URLs.")
    search.add_argument("query")
    add_filters(search)
    add_year_filters(search)
    search.add_argument("--limit", type=int, default=25, help="Maximum number of venues to expand.")
    search.add_argument(
        "--engine",
        action="append",
        choices=[
            "google",
            "web",
            "google-scholar",
            "scholar",
            "arxiv",
            "researchgate",
            "research-gate",
            "university-pdf",
            "university",
            "edu-pdf",
        ],
        help="Search source to generate; repeatable. Defaults to all major sources.",
    )
    search.add_argument("--format", choices=["csv", "json"], default="csv")
    search.add_argument("--no-catalog", dest="use_catalog", action="store_false")
    search.set_defaults(func=command_search, use_catalog=True)

    arxiv = sub.add_parser("arxiv", help="Query arXiv public API.")
    arxiv.add_argument("query")
    add_year_filters(arxiv)
    arxiv.add_argument("--limit", type=int, default=25)
    arxiv.add_argument("--format", choices=["csv", "json"], default="csv")
    arxiv.set_defaults(func=command_arxiv)

    self_test = sub.add_parser("self-test", help="Run offline parser checks.")
    self_test.set_defaults(func=command_self_test)
    return parser


def add_filters(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--rank", action="append", choices=["A", "B", "C", "a", "b", "c"])
    parser.add_argument("--type", choices=["conference", "journal"])
    parser.add_argument("--field", help="Substring match against CCF subject area.")
    parser.add_argument("--venue", action="append", help="Venue acronym/name substring; repeatable.")


def add_year_filters(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--year-from", type=int)
    parser.add_argument("--year-to", type=int)


def main(argv: list[str] | None = None) -> int:
    raw_args = sys.argv[1:] if argv is None else argv
    if "--self-test" in raw_args:
        command_self_test()
        return 0
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
