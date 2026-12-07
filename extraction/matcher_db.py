"""Offline N3 V2 PostgreSQL matcher index + fast local cache.

Command (from project root): python -m extraction.matcher_db --build
Runtime: get_matcher() only loads the validated snapshot from local disk.

No database queries or full-library preprocessing occur on import or per resume.
Only trusted, locally generated pickle files should be loaded.
"""
from __future__ import annotations

import argparse
import os
import pickle
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from flashtext import KeywordProcessor
from dotenv import load_dotenv

# Import only pure normalization functions, not n3_v2.
from .normalization import normalize_text, compact_normalize
from .contextual_resolution import POLICIES, policy_for, CONTEXT_RULE_VERSION

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CACHE = PROJECT_ROOT / "data" / "matcher_cache" / "n3_v2_db_index.pkl"
# Change whenever index building / matching / normalization rules change.
MATCHER_RULE_VERSION = "n3v2-dbindex-3-context"

# Preserve the N3 V2 manually reviewed source-ID equivalence.
SKILL_EQUIVALENCES = {
    "KS125LS6N7WP4S6SFTCK":
        "http://data.europa.eu/esco/skill/ccd0a1d9-afda-43d9-b901-96344886e14d"
}
GENERIC_ALIAS_BLACKLIST = {
    "source", "sources", "writing", "write", "dataset", "datasets",
    "quality", "checks", "analysis", "analytics", "operations", "marketing",
    "skills", "experience", "work", "reports", "report", "systems",
    "system", "tools", "tool", "technology", "technologies", "data",
    "business", "development", "management", "support", "supported",
    "performed", "using", "used", "based", "related", "general", "other"
}
CONTEXT_DEPENDENT_ALIAS_BLACKLIST = {"bi", "ml", "ai"}
UNSAFE_SPECIFICITY_ALIASES = {
    ("microsoft business intelligence", "business intelligence")
}

SKILLS_SQL = """
SELECT id::text AS db_skill_id, library_key, name, normalized_name,
       source_label, concept_id::text AS db_concept_id
FROM public.skills
WHERE is_active IS TRUE
ORDER BY library_key
"""
ALIASES_SQL = """
SELECT a.skill_id::text AS db_skill_id, a.alias, a.normalized_alias,
       a.compact_alias, a.alias_type, a.alias_source, a.alias_status,
       a.alias_quality, a.is_approved, a.resolution_type,
       a.library_version_id::text AS library_version_id
FROM public.skill_aliases a
JOIN public.skills s ON s.id = a.skill_id
WHERE s.is_active IS TRUE
ORDER BY a.id
"""


@dataclass
class MatcherState:
    rule_version: str
    built_at: str
    skill_count: int
    alias_count: int
    # All IDs below are SOURCE library IDs (not PostgreSQL UUIDs).
    term_to_ids: dict[str, set[str]]
    compact_term_to_ids: dict[str, set[str]]
    canonical_term_to_ids: dict[str, set[str]]
    alias_quality_lookup: dict[tuple[str, str], str]
    skill_lookup: dict[str, dict]
    source_to_preferred: dict[str, str]
    ambiguous_lookup: dict[str, list[str]]
    keyword_processor: KeywordProcessor
    ambiguous_processor: KeywordProcessor
    contextual_term_to_ids: dict[str, set[str]]
    contextual_rule_version: str


class DSU:
    def __init__(self, keys):
        self.parent = {x: x for x in keys}

    def find(self, x):
        parent = self.parent
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _runtime_term(row: dict, raw_key: str, stored_key: str) -> str:
    """Derive index keys with the same function used during extraction.

    The raw label is authoritative; use the stored label only if raw data is
    absent. Never fall back to the old key if normalization produces an empty
    string (for example a punctuation-only label).
    """
    raw = row.get(raw_key)
    if raw is None or not str(raw).strip():
        raw = row.get(stored_key) or ""
    return normalize_text(str(raw)) or ""


def _normalize_library_rows(skills: list[dict], aliases: list[dict]):
    """Normalize copies of query rows; PostgreSQL data remains untouched."""
    normalized_skills = []
    normalized_aliases = []
    skill_changes = alias_changes = compact_changes = 0

    for original in skills:
        row = dict(original)
        term = _runtime_term(row, "name", "normalized_name")
        skill_changes += term != (row.get("normalized_name") or "")
        row["normalized_name"] = term
        normalized_skills.append(row)

    for original in aliases:
        row = dict(original)
        term = _runtime_term(row, "alias", "normalized_alias")
        # Derive compact keys from the same normalized representation as the
        # exact index. Runtime uses compact_normalize on candidate phrases.
        compact = compact_normalize(term) if term else ""
        alias_changes += term != (row.get("normalized_alias") or "")
        compact_changes += compact != (row.get("compact_alias") or "")
        row["normalized_alias"] = term
        row["compact_alias"] = compact
        normalized_aliases.append(row)

    print(f"[N3] Canonical normalization differences: {skill_changes:,}")
    print(f"[N3] Alias normalization differences:      {alias_changes:,}")
    print(f"[N3] Compact normalization differences:    {compact_changes:,}")
    return normalized_skills, normalized_aliases


def _eligible_alias(row, skill) -> bool:
    """Conservative translation of N3 V2 alias safety into SQL records.

    Existing APPROVED/SOURCE_DERIVED fields alone do not mean N3 VERIFIED_ALIAS/SAFE.
    """
    if row["is_approved"] is not True:
        return False
    if row["alias_status"] != "APPROVED":
        return False
    if row["resolution_type"] == "AMBIGUOUS_ALIAS":
        return False
    term = row["normalized_alias"] or ""
    if not term or term in GENERIC_ALIAS_BLACKLIST:
        return False
    if term in CONTEXT_DEPENDENT_ALIAS_BLACKLIST or len(term.replace(" ", "")) <= 2:
        return False
    if (skill["normalized_name"], term) in UNSAFE_SPECIFICITY_ALIASES:
        return False
    if row["alias_type"] == "CANONICAL":
        return True
    if row["alias_type"] not in {"SOURCE_ALIAS", "EXPLICIT_ALIAS"}:
        return False

    # Allow explicitly reviewed SQL aliases.
    # Existing approval, generic-term and context checks
    # have already passed above.
    if (
        row.get("resolution_type") == "REVIEWED_SAFE"
        and row.get("alias_quality") == "SAFE"
    ):
        return True
    if row["alias_type"] == "EXPLICIT_ALIAS" and row["alias_quality"] == "UNSAFE":
        return False
    # Source-derived rows must pass the original N3 single-word quality rules.
    if term == skill["normalized_name"]:
        return True
    if len(term.split()) == 1:
        if len(term) <= 2 or term not in skill["normalized_name"]:
            return False
    if row["alias_type"] == "EXPLICIT_ALIAS" and row["alias_quality"] != "SAFE":
        return False
    return True


def build_state(skills: list[dict], aliases: list[dict]) -> MatcherState:
    """Pure offline builder. Pass query rows; no database access here."""
    # All downstream eligibility, collision, and index logic sees the same
    # normalized keys; original names, IDs, and review flags are preserved.
    skills, aliases = _normalize_library_rows(skills, aliases)
    skills_by_uuid = {s["db_skill_id"]: s for s in skills}
    if not skills_by_uuid:
        raise ValueError("No active skills in PostgreSQL")
    skills_by_key = {s["library_key"]: s for s in skills}
    if len(skills_by_key) != len(skills_by_uuid):
        raise ValueError("Duplicate source skill IDs in SQL")

    # Existing concept UUIDs + N3 manual equivalences are unioned, not guessed.
    dsu = DSU(skills_by_uuid)
    first_for_concept: dict[str, str] = {}
    for s in skills:
        concept = s["db_concept_id"]
        if concept:
            if concept in first_for_concept:
                dsu.union(s["db_skill_id"], first_for_concept[concept])
            else:
                first_for_concept[concept] = s["db_skill_id"]
    for source, preferred in SKILL_EQUIVALENCES.items():
        if source in skills_by_key and preferred in skills_by_key:
            dsu.union(skills_by_key[source]["db_skill_id"],
                      skills_by_key[preferred]["db_skill_id"])

    members: dict[str, list[dict]] = defaultdict(list)
    for s in skills:
        members[dsu.find(s["db_skill_id"])].append(s)

    preferred_keys = set(SKILL_EQUIVALENCES.values())
    preferred_source_by_root = {
        root: min(group, key=lambda s: (
            0 if s["library_key"] in preferred_keys else 1,
            s["library_key"]
        ))["library_key"]
        for root, group in members.items()
    }
    root_for_uuid = {
        s["db_skill_id"]: dsu.find(s["db_skill_id"])
        for s in skills
    }
    source_to_preferred = {
        s["library_key"]: preferred_source_by_root[root_for_uuid[s["db_skill_id"]]]
        for s in skills
    }
    skill_lookup = {}
    for s in skills:
        preferred_id = source_to_preferred[s["library_key"]]
        # Always use the preferred record's name/UUID for the returned source ID.
        canonical = skills_by_key[preferred_id]
        skill_lookup[preferred_id] = {
            "skill_id": preferred_id,
            "skill_name": canonical["name"],
            "source": canonical["source_label"] or "",
            "db_skill_id": canonical["db_skill_id"],
        }

    canonical_roots: dict[str, set[str]] = defaultdict(set)
    for s in skills:
        term = s["normalized_name"] or ""
        if term:
            canonical_roots[term].add(root_for_uuid[s["db_skill_id"]])

    candidate_roots: dict[str, set[str]] = defaultdict(set)
    # All APPROVED associations are relevant for ambiguity even if a candidate
    # fails N3 safety/quality checks for automatic acceptance.
    approved_roots: dict[str, set[str]] = defaultdict(set)
    explicitly_ambiguous: set[str] = set()
    contextual_roots: dict[str, set[str]] = defaultdict(set)
    for row in aliases:
        skill = skills_by_uuid.get(row["db_skill_id"])
        if not skill:
            continue
        term = row["normalized_alias"] or ""
        if not term:
            continue
        if (row["alias_status"] == "AMBIGUOUS_ALIAS"
                or row["resolution_type"] == "AMBIGUOUS_ALIAS"):
            explicitly_ambiguous.add(term)
        if row["is_approved"] is True and row["alias_status"] == "APPROVED":
            approved_roots[term].add(root_for_uuid[row["db_skill_id"]])
        # Only approved, non-rejected associations can become contextual
        # candidates. Retain short and explicitly contextual aliases for audit.
        if (row["is_approved"] is True and row["alias_status"] == "APPROVED"
                and row.get("resolution_type") not in {"AMBIGUOUS_ALIAS", "EXCLUDED", "REJECTED"}
                and row.get("alias_quality") not in {"UNSAFE", "AMBIGUOUS"}
                and row.get("alias_type") in {"SOURCE_ALIAS", "EXPLICIT_ALIAS", "CANONICAL"}
                and term not in GENERIC_ALIAS_BLACKLIST
                and (skill["normalized_name"], term) not in UNSAFE_SPECIFICITY_ALIASES
                and (row.get("alias_quality") == "CONTEXTUAL"
                     or term in CONTEXT_DEPENDENT_ALIAS_BLACKLIST
                     or len(term.replace(" ", "")) <= 2
                     or term in POLICIES)):
            contextual_roots[term].add(root_for_uuid[row["db_skill_id"]])
        if _eligible_alias(row, skill):
            candidate_roots[term].add(root_for_uuid[row["db_skill_id"]])

    term_to_ids: dict[str, set[str]] = {}
    canonical_term_to_ids: dict[str, set[str]] = {}
    alias_quality_lookup: dict[tuple[str, str], str] = {}
    ambiguous_lookup: dict[str, list[str]] = {}

    # Safety first: collision across *any approved* alias/canonical records
    # must show the alias itself, not guess a source skill ID. This deliberately
    # tightens the notebook's canonical-priority shortcut for ambiguous terms.
    for term in set(canonical_roots) | set(approved_roots) | explicitly_ambiguous:
        observed = canonical_roots.get(term, set()) | approved_roots.get(term, set())
        if len(observed) > 1 or term in explicitly_ambiguous:
            ambiguous_lookup[term] = sorted(preferred_source_by_root[r] for r in observed)
            continue

        # A single canonical concept is the preferred mapping when conflict-free.
        canonical = canonical_roots.get(term, set())
        if len(canonical) == 1:
            source_id = preferred_source_by_root[next(iter(canonical))]
            canonical_term_to_ids[term] = {source_id}
            term_to_ids[term] = {source_id}
            alias_quality_lookup[(term, source_id)] = "SAFE"
            continue

        # An alias must also pass the original N3 candidate safety filters.
        candidates = candidate_roots.get(term, set())
        if len(candidates) == 1:
            source_id = preferred_source_by_root[next(iter(candidates))]
            term_to_ids[term] = {source_id}
            alias_quality_lookup[(term, source_id)] = "SAFE"

    # Pilot policies may demote a previously safe surface (e.g. programming)
    # to contextual. Never change unrelated canonical/alias associations.
    contextual_term_to_ids = {}
    for term in set(contextual_roots) | set(POLICIES):
        roots = contextual_roots.get(term, set())
        observed = canonical_roots.get(term, set()) | approved_roots.get(term, set())
        if term in POLICIES:
            # A canonical spelling can be routed to context only when its
            # preferred target matches a reviewed rule. Approved eligible
            # aliases were already collected in contextual_roots.
            for root in observed:
                sid = preferred_source_by_root[root]
                if (policy_for(term, skill_lookup[sid]["skill_name"]) is not None
                        and root in canonical_roots.get(term, set())):
                    roots = roots | {root}
        if not roots or term in explicitly_ambiguous:
            continue
        if term in POLICIES:
            # Don't silently decide when an observed candidate is not eligible.
            if roots != observed:
                continue
            if not any(policy_for(term, skill_lookup[preferred_source_by_root[r]]["skill_name"]) for r in roots):
                continue
            term_to_ids.pop(term, None)
            canonical_term_to_ids.pop(term, None)
        elif term in term_to_ids:
            # Keep pre-existing safe matches stable in this pilot.
            continue
        elif roots != observed:
            continue
        contextual_term_to_ids[term] = {preferred_source_by_root[r] for r in roots}

    # Use the runtime compact normalizer rather than a separate SQL or
    # replace-spaces implementation. A compact match must not bypass an
    # ambiguous exact key or a competing approved association.
    compact_roots: dict[str, set[str]] = defaultdict(set)
    for term, ids in term_to_ids.items():
        key = compact_normalize(term)
        if key:
            compact_roots[key].update(ids)

    compact_observed: dict[str, set[str]] = defaultdict(set)
    for term in set(canonical_roots) | set(approved_roots):
        key = compact_normalize(term)
        if key:
            roots = canonical_roots.get(term, set()) | approved_roots.get(term, set())
            compact_observed[key].update(preferred_source_by_root[r] for r in roots)

    blocked_compact = {
        compact_normalize(term) for term in set(ambiguous_lookup) | (set(contextual_term_to_ids) & set(POLICIES))
    }
    compact_term_to_ids = {
        key: ids for key, ids in compact_roots.items()
        if len(ids) == 1
        and key not in blocked_compact
        and compact_observed.get(key, set()) == ids
    }
    print(f"[N3] Compact keys blocked by collision checks: "
          f"{len(compact_roots) - len(compact_term_to_ids):,}")

    keyword_processor = KeywordProcessor(case_sensitive=False)
    for term in term_to_ids:
        keyword_processor.add_keyword(term, term)

    ambiguous_processor = KeywordProcessor(case_sensitive=False)
    for term in ambiguous_lookup:
        if term not in term_to_ids:
            ambiguous_processor.add_keyword(term, term)

    return MatcherState(
        rule_version=MATCHER_RULE_VERSION,
        built_at=datetime.now(timezone.utc).isoformat(),
        skill_count=len(skills), alias_count=len(aliases),
        term_to_ids=term_to_ids,
        compact_term_to_ids=compact_term_to_ids,
        canonical_term_to_ids=canonical_term_to_ids,
        alias_quality_lookup=alias_quality_lookup,
        skill_lookup=skill_lookup,
        source_to_preferred=source_to_preferred,
        ambiguous_lookup=ambiguous_lookup,
        keyword_processor=keyword_processor,
        ambiguous_processor=ambiguous_processor,
        contextual_term_to_ids=contextual_term_to_ids,
        contextual_rule_version=CONTEXT_RULE_VERSION,
    )


def _cache_path() -> Path:
    # Explicit absolute cache path can be configured for deployment.
    return Path(os.environ.get("N3_MATCHER_CACHE", str(DEFAULT_CACHE))).expanduser()


def build_cache(database_url: str | None = None, cache_path: Path | None = None):
    """Only this offline function talks to PostgreSQL; never writes to SQL."""
    t0 = time.perf_counter()
    load_dotenv(PROJECT_ROOT / ".env")
    url = database_url or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Set DATABASE_URL in project .env before building the matcher")
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise RuntimeError("Install psycopg[binary] for the offline build") from exc

    with psycopg.connect(url, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database() AS database_name")
            print(f"[N3] Database: {cur.fetchone()['database_name']}")
            cur.execute(SKILLS_SQL)
            skills = cur.fetchall()
            cur.execute(ALIASES_SQL)
            aliases = cur.fetchall()
    t_read = time.perf_counter()
    state = build_state(skills, aliases)
    t_index = time.perf_counter()

    destination = cache_path or _cache_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Atomic write so a failed build never replaces a working cache.
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=destination.parent, prefix="matcher_", suffix=".tmp", delete=False
    ) as fh:
        temp_name = fh.name
        try:
            pickle.dump(state, fh, protocol=pickle.HIGHEST_PROTOCOL)
        except Exception:
            Path(temp_name).unlink(missing_ok=True)
            raise
    os.replace(temp_name, destination)
    print(f"[N3] PostgreSQL fetch: {t_read-t0:.2f}s")
    print(f"[N3] matcher build:   {t_index-t_read:.2f}s")
    print(f"[N3] cache saved:     {destination}")
    print(f"[N3] skills={state.skill_count:,} aliases={state.alias_count:,} ")
    print(f"[N3] safe_terms={len(state.term_to_ids):,} ambiguous={len(state.ambiguous_lookup):,}")
    print(f"[N3] contextual_terms={len(state.contextual_term_to_ids):,}")
    return state


@lru_cache(maxsize=1)
def get_matcher() -> MatcherState:
    """Read the offline snapshot once per Python process; no SQL at runtime."""
    destination = _cache_path()
    if not destination.is_file():
        raise FileNotFoundError(
            f"N3 matcher cache missing: {destination}. "
            "Run: python -m extraction.matcher_db --build"
        )
    started = time.perf_counter()
    # SECURITY: pickle should only come from a trusted local --build step.
    with destination.open("rb") as fh:
        state = pickle.load(fh)
    if not isinstance(state, MatcherState) or state.rule_version != MATCHER_RULE_VERSION or getattr(state, "contextual_rule_version", None) != CONTEXT_RULE_VERSION:
        raise RuntimeError("Matcher cache incompatible; run: python -m extraction.matcher_db --build")
    print(f"[N3] Loaded PostgreSQL matcher cache in {time.perf_counter()-started:.2f}s")
    return state


def cache_info():
    """Introspect snapshot status without loading the full matching library."""
    p = _cache_path()
    return {"path": str(p), "exists": p.is_file(),
            "bytes": p.stat().st_size if p.is_file() else 0,
            "rule_version": MATCHER_RULE_VERSION}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", action="store_true",
                        help="Read prepared PostgreSQL skills and aliases and save an index")
    parser.add_argument("--test", action="store_true",
                        help="Read index and display some checks")
    args = parser.parse_args()
    if args.build:
        state = build_cache()
    else:
        state = get_matcher()
    if args.test or args.build:
        for term in ("python", "power bi", "power query", "sql",
                     "business analysis", "tiling", "source", "bi",
                     "CI/CD", "Cloud-Native Architecture",
                     "Application Programming Interface (API)",
                     "Transformer (Machine Learning Model)",
                     "ML (computer programming)", "Machine Learning", "ML",
                     "C++", "C#", ".NET", "Crypto++", "chrF++", "C", "Java", "AI", "LLM", "LLMs", "Programming"):
            normalized = normalize_text(term)
            compact = compact_normalize(term)
            print(f"{term:<42} normalized={normalized!r} "
                  f"resolved={state.term_to_ids.get(normalized)} "
                  f"compact={state.compact_term_to_ids.get(compact)} "
                  f"ambiguous={state.ambiguous_lookup.get(normalized)} "
                  f"contextual={state.contextual_term_to_ids.get(normalized)}")


if __name__ == "__main__":
    # When invoked with -m, build in the canonical import module rather than
    # __main__, otherwise pickle cannot restore MatcherState in Streamlit.
    from extraction.matcher_db import main as stable_main
    stable_main()
