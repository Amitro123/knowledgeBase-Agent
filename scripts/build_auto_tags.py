#!/usr/bin/env python3
"""
build_auto_tags.py — Derive concept tags and kind facets from resource text.

Concept tags
~~~~~~~~~~~~
Deterministically extracts terms and bigrams that appear in at least
`MIN_RESOURCES` resources (default 3) but fewer than `MAX_PERCENT`%
(default 15%) of the corpus.  Title and summary are weighted heavily;
notes are cleaned of repo-metadata boilerplate (star counts, license
lines, commit dates, README-says phrasing, URLs, etc.) before extraction.
Per-resource tags are ranked by TF-IDF and capped at `MAX_TAGS_PER_ITEM`.

Kind facets
~~~~~~~~~~~
Multi-valued per resource (repo, skill, mcp-server, cli, library, article, product,
paper, course, dataset), derived from URL host/path and text signals using
rules over signals, not per-item lists.  Non-repo URLs without a stronger
signal default to 'article'.

Usage:
    python scripts/build_auto_tags.py          # standalone (updates resources.json in-place)

Called automatically by sync_sheets.py after building resources.
"""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOURCES_FILE = REPO_ROOT / "data" / "resources.json"
TAG_ALIASES_FILE = REPO_ROOT / "data" / "tag_aliases.json"

MIN_RESOURCES = 3
MAX_PERCENT = 12
MAX_TAGS_PER_ITEM = 8


def _load_tag_aliases() -> dict:
    if TAG_ALIASES_FILE.exists():
        return json.loads(TAG_ALIASES_FILE.read_text(encoding="utf-8"))
    return {}


def _build_alias_to_canonical() -> dict[str, str]:
    """Build a reverse map: alias (lowercase) -> canonical slug."""
    data = _load_tag_aliases()
    mapping: dict[str, str] = {}
    for canonical, aliases in data.get("canonical", {}).items():
        mapping[canonical] = canonical
        for alias in aliases:
            mapping[alias.lower()] = canonical
    return mapping


def _get_topic_signals() -> dict[str, list[str]]:
    data = _load_tag_aliases()
    return data.get("topic_signals", {})

# ── Stop words ────────────────────────────────────────────────────────────────
# English common + Hebrew common + generic software/repo boilerplate.
# These are excluded from concept extraction entirely.

_STOP = {
    # English function words
    "the", "a", "an", "is", "in", "of", "and", "or", "how", "what",
    "does", "do", "for", "to", "that", "this", "it", "be", "been",
    "with", "not", "from", "on", "are", "can", "but", "by", "at",
    "about", "into", "over", "also", "just", "than", "very", "its",
    "was", "were", "being", "has", "had", "have", "having",
    "their", "them", "they", "we", "our", "us", "you", "your", "who",
    "which", "when", "where", "there", "then", "other", "some", "such",
    "new", "use", "using", "used", "one", "two", "more", "most",
    "each", "any", "all", "both", "between", "through", "during",
    "before", "after", "up", "down", "out", "if", "so", "no", "only",
    "own", "same", "too", "will", "should", "would", "could",
    "may", "might", "shall", "must", "need", "get", "like", "make",
    "made", "way", "well", "back", "even", "still", "many", "much",
    "every", "first", "last", "long", "great", "little", "right",
    "think", "see", "time", "take", "come", "know", "say", "help",
    "tell", "try", "ask", "seem", "want", "show", "look", "give",
    "find", "here", "thing", "things", "good", "better", "best",
    "part", "place", "case", "point", "day", "work", "end", "turn",
    "set", "run", "let", "put", "keep", "big", "small", "going",
    "being", "another", "off", "while", "per", "yet", "without",
    "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "around", "against", "under", "above", "below", "along",
    # Generic software/repo boilerplate
    "code", "tool", "tools", "install", "open", "source", "github",
    "readme", "says", "based", "includes", "including", "project",
    "apps", "data", "model", "models", "file", "files", "version",
    "release", "releases", "latest", "build", "built", "run", "runs",
    "support", "supports", "supported", "available", "see", "note",
    "notes", "example", "examples", "default", "simple", "easy",
    "quick", "fast", "full", "main", "primary", "language",
    "typescript", "javascript", "python", "rust", "java", "golang",
    "ruby", "swift", "kotlin", "csharp", "cpp",
    "mit", "apache", "license", "licensed", "stars", "star",
    "fork", "forks", "forked", "archived", "commit", "commits",
    "push", "pushed", "close", "closed", "created", "updated",
    "merge", "merged", "branch", "branches", "tag", "tags",
    "jan", "feb", "mar", "apr", "may", "jun",
    "jul", "aug", "sep", "oct", "nov", "dec",
    "repo", "repos", "repository", "com", "org", "net", "http",
    "https", "www", "api", "url", "urls", "docs", "doc",
    "app", "web", "page", "pages", "site", "link", "links",
    "config", "configuration", "setup", "setting", "settings",
    "feature", "features", "option", "options", "enable", "enabled",
    "add", "added", "remove", "removed", "change", "changed",
    "update", "user", "users", "service", "services", "system",
    "systems", "type", "types", "list", "line", "text",
    "read", "write", "create", "delete", "start", "stop",
    "input", "output", "result", "results", "value", "values",
    "name", "key", "keys", "call", "calls", "process",
    "real", "related", "ships", "single",
    # Noise words that survive TF-IDF but carry no topical signal.
    # Single generic words that aren't a technology or concept.
    "rather", "instead", "author", "allows", "provides",
    "designed", "building", "running", "working", "doing", "testing",
    "powered", "approach", "method", "methods",
    "managed", "shared", "hosted", "local", "self",
    "platform", "resources", "projects", "material", "curated",
    "plugin", "plugins", "library", "libraries", "desktop",
    "post", "posts", "decisions", "tasks", "multi",
    "aware", "auto", "driven", "engine", "changes",
    "collection", "deploy", "labs", "inside", "complete",
    "generation", "generated", "handling", "implementation",
    "level", "pattern", "patterns", "purpose", "reference",
    "request", "requests", "response", "responses", "standard",
    "structure", "structured", "ready", "step",
    "linkedin",
    "session", "team", "developer", "guide", "engineering",
    "document", "server", "markdown",
    "analysis", "answers", "commands",
    "dashboard", "demo", "hooks",
    "review", "topic", "token", "stable", "rules",
    "sourced", "agnostic", "identity", "claims", "policy",
    "report", "reports", "schema", "codebase",
    "live", "toolkit", "description", "management",
    "check", "client", "cursor", "opencode",
    "pipelines", "prompt", "trust", "zero",
    "caveat", "course",
    # Hebrew common
    "הוא", "היא", "הם", "האם", "מה", "מי", "מתי", "כמה",
    "איפה", "איזה", "איזו", "איך", "כיצד",
    "עם", "של", "על", "או", "גם", "רק", "כל", "יש", "אין",
}

_HEB_TO_ENG: dict[str, str] = {
    "אונטולוגיה": "ontology",
    "אבטחה": "security",
    "סקיל": "skill",
    "סקילס": "skills",
    "זיכרון": "memory",
    "סוכן": "agent",
    "סוכנים": "agents",
    "הזרקה": "injection",
    "שרשרת": "chain",
    "אספקה": "supply",
    "זדוני": "malicious",
    "פגיעות": "vulnerability",
    "כלים": "tools",
    "בדיקות": "testing",
    "גרף": "graph",
    "ידע": "knowledge",
    "אוטומציה": "automation",
    "מודל": "model",
    "שפה": "language",
    "למידה": "learning",
}

_HEBREW_PREFIXES = "בלמוכשה"

# ── Text cleaning ─────────────────────────────────────────────────────────────

_URL_RE = re.compile(r"https?://\S+", re.I)
_DATE_RE = re.compile(
    r"\b(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4})\b"
)
_NUMBERS_RE = re.compile(r"\b\d[\d,._]*\b")
_METADATA_RE = re.compile(
    r"\b\d[\d,]*\s*(?:stars?|forks?)\b"               # "894 stars", "12 forks"
    r"|\bapache\s+license\s+\d\.\d\b"                  # "Apache License 2.0"
    r"|\b(?:MIT|Apache|GPL|BSD|ISC|MPL|LGPL)[\s-]*\d*(?:\.\d+)?\b"
    r"|\bprimary\s+language\s+\w+\b"                   # "primary language Python"
    r"|\blast\s+(?:commit|push|update)\s+\w+\s+\d+\b"  # "last push Nov 2026"
    r"|\blast\s+(?:commit|push|update)\b"               # "last push"
    r"|\bnot\s+a\s+fork\s+or\s+archived\b"
    r"|\breadme\s+(?:says|recommends|mentions|documents|explains)\b"
    r"|\b(?:created|pushed|merged|closed|archived)\s+(?:in\s+)?\w+\s+\d{4}\b"
    r"|\b\d+\s*(?:stars?|forks?|issues?|contributors?|downloads?|watchers?)\b",
    re.I,
)


def _clean_notes(text: str) -> str:
    """Remove repo-metadata boilerplate from notes before concept extraction."""
    text = _URL_RE.sub(" ", text)
    text = _DATE_RE.sub(" ", text)
    text = _METADATA_RE.sub(" ", text)
    text = _NUMBERS_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


# ── Tokenization and term extraction ─────────────────────────────────────────

def _tokenize(text: str) -> list[str]:
    return [w for w in re.findall(r"\w+", text.lower()) if len(w) >= 3]


def _normalise_token(tok: str) -> str | None:
    """Map a token to its canonical English form; return None to drop it."""
    if tok in _STOP or tok.isdigit():
        return None
    if re.match(r"^\d", tok):
        return None
    if tok in _HEB_TO_ENG:
        return _HEB_TO_ENG[tok]
    if len(tok) >= 4 and tok[0] in _HEBREW_PREFIXES:
        stripped = tok[1:]
        if stripped in _HEB_TO_ENG:
            return _HEB_TO_ENG[stripped]
    return tok


def _extract_weighted_terms(r: dict) -> dict[str, float]:
    """Extract terms with weights: title x5, summary x3, cleaned-notes x1, topic x2."""
    segments: list[tuple[str, float]] = [
        (r.get("title", ""), 5.0),
        (r.get("summary", ""), 3.0),
        (_clean_notes(r.get("notes", "") or ""), 1.0),
    ]
    for p in r.get("placements", []):
        topic = p.get("topic") or ""
        if topic:
            segments.append((topic, 2.0))

    term_weights: dict[str, float] = {}
    for text, weight in segments:
        tokens = _tokenize(text)
        normed = [_normalise_token(t) for t in tokens]
        normed = [n for n in normed if n is not None]

        for t in normed:
            term_weights[t] = term_weights.get(t, 0) + weight

        for i in range(len(normed) - 1):
            bigram = f"{normed[i]} {normed[i + 1]}"
            # skip bigrams where both words are weak (<=1 weight each)
            w1 = term_weights.get(normed[i], 0)
            w2 = term_weights.get(normed[i + 1], 0)
            if w1 <= 1.0 and w2 <= 1.0:
                continue
            term_weights[bigram] = term_weights.get(bigram, 0) + weight

    return term_weights


# ── Corpus-level derivation ───────────────────────────────────────────────────

def derive_auto_tags(resources: list[dict],
                     min_resources: int = MIN_RESOURCES,
                     max_percent: int = MAX_PERCENT,
                     max_per_item: int = MAX_TAGS_PER_ITEM,
                     ) -> dict[int, list[str]]:
    """Return {resource_id: [tag, ...]} with at most max_per_item tags each.

    Tags are corpus-valid terms ranked per-resource by TF-IDF.
    """
    n = len(resources) or 1
    max_count = max(1, n * max_percent // 100)

    # Collect per-resource term weights and document frequency
    resource_terms: dict[int, dict[str, float]] = {}
    df: dict[str, int] = {}

    for r in resources:
        rid = r.get("id", 0)
        tw = _extract_weighted_terms(r)
        resource_terms[rid] = tw
        for t in tw:
            df[t] = df.get(t, 0) + 1

    idf: dict[str, float] = {
        t: math.log(n / c) for t, c in df.items()
    }

    curated_tags_by_id: dict[int, set[str]] = {}
    for r in resources:
        curated_tags_by_id[r.get("id", 0)] = {
            tag.lower() for tag in r.get("tags", [])
        }

    # Filter to corpus-valid terms
    valid_terms = {
        t for t, count in df.items()
        if min_resources <= count <= max_count
        and (len(t) > 3 or " " in t)
    }

    # Normalize: merge plural/singular duplicates into the shorter form
    _MERGE_MAP: dict[str, str] = {}
    sorted_terms = sorted(valid_terms)
    for term in sorted_terms:
        if term.endswith("s") and term[:-1] in valid_terms:
            _MERGE_MAP[term] = term[:-1]
        elif term.endswith("es") and term[:-2] in valid_terms:
            _MERGE_MAP[term] = term[:-2]

    def _normalize_tag(tag: str) -> str:
        return _MERGE_MAP.get(tag, tag)

    # For each resource, rank valid terms by TF-IDF and take top-k
    result: dict[int, list[str]] = {}
    for r in resources:
        rid = r.get("id", 0)
        tw = resource_terms[rid]
        curated = curated_tags_by_id.get(rid, set())

        scored: list[tuple[float, str]] = []
        for term in tw:
            if term not in valid_terms:
                continue
            if term in curated:
                continue
            tf_idf = tw[term] * idf.get(term, 1.0)
            scored.append((tf_idf, term))

        scored.sort(key=lambda x: (-x[0], x[1]))
        seen_normalized: set[str] = set()
        tags: list[str] = []
        for _, term in scored:
            normed = _normalize_tag(term)
            if normed not in seen_normalized:
                seen_normalized.add(normed)
                tags.append(normed)
            if len(tags) >= max_per_item:
                break
        result[rid] = tags

    return result


def _inject_topic_signal_tags(resources: list[dict],
                              rid_tags: dict[int, list[str]]) -> None:
    """Add canonical topic tags from title/summary using topic_signals map."""
    signals = _get_topic_signals()
    alias_map = _build_alias_to_canonical()

    for r in resources:
        rid = r.get("id", 0)
        title_summary = f"{r.get('title', '')} {r.get('summary', '')}".lower()
        existing = set(rid_tags.get(rid, []))
        curated = {t.strip().lower() for t in r.get("tags", [])}

        for canonical, signal_words in signals.items():
            if canonical in existing or canonical in curated:
                continue
            canon_in_curated = any(
                alias_map.get(t, t) == canonical for t in curated
            )
            if canon_in_curated:
                continue
            for phrase in signal_words:
                if phrase in title_summary:
                    existing.add(canonical)
                    rid_tags.setdefault(rid, []).append(canonical)
                    break


def apply_auto_tags(resources: list[dict],
                    min_resources: int = MIN_RESOURCES,
                    max_percent: int = MAX_PERCENT,
                    max_per_item: int = MAX_TAGS_PER_ITEM,
                    ) -> list[dict]:
    """Add `auto_tags` field to each resource.  Returns the mutated list."""
    rid_tags = derive_auto_tags(resources, min_resources, max_percent, max_per_item)
    _inject_topic_signal_tags(resources, rid_tags)

    for r in resources:
        rid = r.get("id", 0)
        r["auto_tags"] = sorted(rid_tags.get(rid, []))

    return resources


# ── Kind derivation ───────────────────────────────────────────────────────────
# Rules over signals, not per-item lists.  A resource can have several kinds.

_REPO_HOSTS = {"github.com", "gitlab.com", "bitbucket.org"}
_ARTICLE_HOSTS = {
    "linkedin.com", "medium.com", "substack.com", "dev.to",
    "hashnode.com", "towards", "towardsdatascience.com",
}


def _url_host(url: str) -> str:
    try:
        return urlsplit(url).netloc.lower().removeprefix("www.")
    except Exception:
        return ""


def _url_path_segs(url: str) -> list[str]:
    try:
        return [s for s in urlsplit(url).path.split("/") if s]
    except Exception:
        return []


def derive_kinds(resource: dict, default_article: bool = True) -> list[str]:
    """Return a sorted list of kind labels for one resource.

    `default_article=False` skips the "nothing detected → article" fallback;
    used when the sheet already states the kind (e.g. `product`).
    """
    url = resource.get("url", "")
    host = _url_host(url)
    segs = _url_path_segs(url)
    title_summary = (
        f"{resource.get('title', '')} {resource.get('summary', '')}"
    ).lower()
    full_text = (
        f"{title_summary} {resource.get('notes', '') or ''}"
    ).lower()
    tags_text = " ".join(resource.get("tags", [])).lower()

    kinds: set[str] = set()
    is_repo = False

    # repo: github.com (or similar) with owner/repo path, but not a link to
    # a single file in it (/blob/...: an RFD, a spec, a README section).
    if host in _REPO_HOSTS and len(segs) >= 2 and not (len(segs) > 2 and segs[2] == "blob"):
        kinds.add("repo")
        is_repo = True

    # skill: must be specifically about agent skills as a concept, not
    # just mentioning the word in passing.  Require SKILL.md, the subject
    # being a skill, or curated skill-related tags.
    if (
        re.search(r"\bskill\.md\b", full_text)
        or re.search(r"\bagent\s+skills?\b", title_summary)
        or re.search(r"\bcoding[\s-]agent\s+skill\b", full_text)
        or any(t in tags_text for t in ("skill quality", "skill security", "skill libraries", "skill optimization"))
    ):
        kinds.add("skill")

    # mcp-server: the resource itself is/provides an MCP server, not just
    # mentions MCP.  Require "MCP server" or "MCP tool" in title/summary
    # (the item's own nature), or curated mcp-server tags.
    if (
        re.search(r"\bmcp\s+server\b", title_summary)
        or re.search(r"\bmcp\s+tool\b", title_summary)
        or "mcp servers" in tags_text
        or "mcp apps" in tags_text
    ):
        kinds.add("mcp-server")

    # cli: the resource is a CLI tool (not just mentions CLI in notes)
    if re.search(r"\bcli\b", title_summary) or re.search(r"\bcommand[\s-]line\b", title_summary):
        kinds.add("cli")

    # library/sdk/framework: resource is one (title/summary signal)
    if re.search(r"\b(?:library|sdk|package)\b", title_summary):
        kinds.add("library")

    # framework: separate from library for clarity, but maps to same kind
    if re.search(r"\bframework\b", title_summary) and not is_repo:
        kinds.add("library")

    # paper: arxiv or explicit research paper
    if host == "arxiv.org" or re.search(r"\bresearch\s+paper\b", title_summary):
        kinds.add("paper")

    # course/tutorial: resource is a learning resource
    if re.search(r"\b(?:course|workshop|lesson|lecture)\b", title_summary):
        kinds.add("course")

    # dataset: an explicit dataset or benchmark data release, not just
    # a tool that uses datasets internally
    if re.search(r"\b(?:dataset|benchmark)\b", title_summary):
        kinds.add("dataset")

    # article: for non-repo hosts (LinkedIn, Medium, blogs), or when
    # title/summary says "post" or "article"
    if host in _ARTICLE_HOSTS or re.search(r"\bblog\b", url.lower()):
        kinds.add("article")
    if re.search(r"\b(?:post|article|blog\s*post)\b", title_summary):
        kinds.add("article")

    # Default: non-repo URLs with no other kind get 'article'
    if default_article and not kinds and not is_repo:
        kinds.add("article")

    return sorted(kinds)


# Every label derive_kinds() can emit; the sheet's Tags column may state them
# too.  Defined in build_graph (shipped with the server, which checks suggestions).
from build_graph import KIND_LABELS  # noqa: E402


def canonical_tag(tag: str) -> str:
    """Map a tag or alias to its canonical slug (unknown tags pass through)."""
    t = tag.strip().lower()
    return _build_alias_to_canonical().get(t, t)


def apply_kinds(resources: list[dict]) -> list[dict]:
    """Set `kinds`: URL/text-derived kinds plus any kinds already stated
    (from the sheet's Tags column).  Returns the mutated list."""
    for r in resources:
        stated = [k for k in r.get("kinds", []) if k in KIND_LABELS]
        derived = derive_kinds(r, default_article=not stated)
        r["kinds"] = sorted(set(derived) | set(stated))
    return resources


QUALITY_REPORT_FILE = REPO_ROOT / "data" / "quality_report.json"


MAX_TABS_PER_LINK = 2


def validate_resources(resources: list[dict], tab_definitions: dict | None = None,
                       sheet_warnings: list[str] | None = None) -> list[dict]:
    """Deterministic checks every row must pass, one problem per line.

    No model and no network: the rules the capture skill states, checked
    against what the sync produced.  Each problem is
    {"id", "url", "check", "message"}; problems the sync saw while parsing a
    row (unknown relation type or status, a Relation to a link not in the
    sheet) come in as sheet_warnings and are listed with check "sheet"."""
    if tab_definitions is None:
        from build_graph import load_tab_definitions
        tab_definitions = load_tab_definitions()
    problems: list[dict] = []

    def add(r, check, message):
        problems.append({"id": r.get("id"), "url": r.get("url", ""),
                         "check": check, "message": message})

    for r in resources:
        tabs = []
        for pl in r.get("placements", []):
            tab = pl.get("branch", "")
            if tab not in tabs:
                tabs.append(tab)
            if not tab_definitions:
                continue
            d = tab_definitions.get(tab)
            category = (pl.get("topic") or "").strip()
            if d is None:
                add(r, "tab", f"tab '{tab}' is not in data/tabs.json")
            elif category.lower() not in d["categories"]:
                add(r, "category", f"Category '{category}' is not in the list of "
                    f"tab '{d['name']}'")
        if len(tabs) > MAX_TABS_PER_LINK:
            add(r, "tabs", f"on {len(tabs)} tabs ({', '.join(tabs)}); "
                f"at most {MAX_TABS_PER_LINK}")
        if not (r.get("summary") or "").strip():
            add(r, "summary", "Function/Summary is empty")
        if not r.get("use_when"):
            add(r, "use_when", "Use when is empty")
        if not r.get("kinds"):
            add(r, "kind", "no kind (repo, skill, article...) in Tags or from the URL")
        from build_graph import text_risks
        fields = [("title", r.get("title", "")), ("summary", r.get("summary", "")),
                  ("notes", r.get("notes", ""))]
        fields += [("use_when", u) for u in r.get("use_when", [])]
        for field, text in fields:
            for risk in text_risks(field, text, r.get("url", "")):
                add(r, "injection", f"{field}: {risk}")
    for w in sheet_warnings or []:
        problems.append({"id": None, "url": "", "check": "sheet", "message": w})
    return problems


def build_quality_report(resources: list[dict],
                         sheet_warnings: list[str] | None = None) -> dict:
    """Analyse data quality and return a report dict for curator review.

    The report is written to data/quality_report.json by main() and by
    sync_sheets.py so curators can fix problems in the Google Sheet.
    The server never writes this file at runtime.
    """
    no_summary = [r["id"] for r in resources if not r.get("summary")]
    short_summary = [
        r["id"] for r in resources
        if r.get("summary") and len(r["summary"]) < 50
    ]

    tag_counts: dict[str, int] = {}
    for r in resources:
        for t in r.get("tags", []):
            tag_counts[t.lower()] = tag_counts.get(t.lower(), 0) + 1
    single_use_tags = sorted(t for t, c in tag_counts.items() if c == 1)

    structural = []
    for t, c in sorted(tag_counts.items(), key=lambda x: -x[1]):
        if c > len(resources) * 0.2:
            structural.append({"tag": t, "count": c})

    security_ids = {
        r["id"] for r in resources
        if any(p.get("branch") == "security" for p in r.get("placements", []))
    }
    missing_security_tag = sorted(
        rid for rid in security_ids
        if rid not in {
            r["id"] for r in resources
            if "security" in [t.lower() for t in r.get("tags", [])]
        }
    )

    # Items with no topical tag (only structural tags like branch slugs)
    structural_tag_set = {t["tag"] for t in structural}
    branch_slugs = {
        p.get("branch", "").lower()
        for r in resources for p in r.get("placements", [])
    }
    non_topical_names = structural_tag_set | branch_slugs
    no_topical_tag = sorted(
        r["id"] for r in resources
        if not any(
            t.strip().lower() not in non_topical_names
            for t in r.get("tags", [])
        ) and not r.get("auto_tags")
    )

    from build_graph import load_tab_definitions
    defs = load_tab_definitions()
    off_list = []
    if defs:
        for r in resources:
            for pl in r.get("placements", []):
                d = defs.get(pl.get("branch", ""))
                topic = (pl.get("topic") or "").strip().lower()
                if d is None or topic not in d["categories"]:
                    off_list.append({"id": r["id"], "tab": pl.get("branch", ""),
                                     "category": pl.get("topic") or ""})

    return {
        "total_resources": len(resources),
        # Must be empty: what validate_kb.py fails the sync run on
        "validation": validate_resources(resources, defs, sheet_warnings),
        # Rows whose tab or Category is not in data/tabs.json (the closed list)
        "off_list_placements": off_list,
        "no_summary": no_summary,
        "short_summary_under_50_chars": short_summary,
        "single_use_tags": single_use_tags,
        "high_frequency_structural_tags": structural,
        "security_branch_missing_security_tag": missing_security_tag,
        "no_topical_tag": no_topical_tag,
    }


def write_quality_report(resources: list[dict],
                         path: Path = QUALITY_REPORT_FILE,
                         sheet_warnings: list[str] | None = None) -> dict:
    report = build_quality_report(resources, sheet_warnings)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report


def main() -> None:
    if not RESOURCES_FILE.exists():
        print(f"ERROR: {RESOURCES_FILE} not found", file=sys.stderr)
        sys.exit(1)
    resources = json.loads(RESOURCES_FILE.read_text(encoding="utf-8"))
    apply_auto_tags(resources)
    apply_kinds(resources)
    with open(RESOURCES_FILE, "w", encoding="utf-8") as f:
        json.dump(resources, f, ensure_ascii=False, indent=2)
    tagged = sum(1 for r in resources if r.get("auto_tags"))
    total_tags = sum(len(r.get("auto_tags", [])) for r in resources)
    multi_kind = sum(1 for r in resources if len(r.get("kinds", [])) >= 2)
    print(f"Applied auto_tags: {tagged}/{len(resources)} resources, {total_tags} concept tags")
    print(f"Applied kinds: {multi_kind} resources have 2+ kinds")

    report = write_quality_report(resources)
    print(f"\nQuality report written to {QUALITY_REPORT_FILE}")
    print(f"  No summary: {len(report['no_summary'])} resources")
    print(f"  Short summary (<50 chars): {len(report['short_summary_under_50_chars'])} resources")
    print(f"  Single-use tags: {len(report['single_use_tags'])}")
    print(f"  High-frequency structural tags: {len(report['high_frequency_structural_tags'])}")
    print(f"  Security branch missing 'security' tag: {report['security_branch_missing_security_tag']}")


if __name__ == "__main__":
    main()
