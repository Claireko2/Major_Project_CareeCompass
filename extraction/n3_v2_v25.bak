"""N3 V2 DB-backed runtime (lazy, read-only).

Preserves the original document section parsing, N3 candidate generation,
exact/compact matching, and consolidation APIs. Uses a prebuilt matcher cache
from PostgreSQL rather than scanning and reclassifying the CSV at import time.

To build the cache: python -m extraction.matcher_db --build
"""
from __future__ import annotations


# ============================================================
# N3 V2 - PHASES 1 TO 3
# Stabilization + Candidate Generation + Exact/Alias Matching
# ============================================================

import os
import re
import ast
import json
import time
import warnings
import pandas as pd

from pathlib import Path
from collections import defaultdict


from docx import Document
from docx.text.paragraph import Paragraph
from docx.table import Table
from docx.oxml.text.paragraph import CT_P
from docx.oxml.table import CT_Tbl
from pypdf import PdfReader




# ------------------------------------------------------------
# 1.1 PATHS
# ------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RESUME_FOLDER = PROJECT_ROOT / "data" / "test_samples"
OUTPUT_FOLDER = PROJECT_ROOT / "data" / "outputs"
# No filesystem work, CSV reads, or SQL access during import.


# ------------------------------------------------------------
# 1.2 LIBRARY SETTINGS
# ------------------------------------------------------------

APPROVED_ONLY = True

APPROVED_STATUSES = {
    "approved",
    "active",
    "validated"
}


# ------------------------------------------------------------
# 1.3 CANDIDATE GENERATION SETTINGS
# ------------------------------------------------------------

MIN_NGRAM = 1
MAX_NGRAM = 5

SUPPORTED_EXTENSIONS = {
    ".docx",
    ".pdf",
    ".txt"
}


# ------------------------------------------------------------
# 1.4 MATCHING SETTINGS
# ------------------------------------------------------------

# Compact matching only handles formatting variations.
# It does not create synonyms.

ENABLE_COMPACT_MATCHING = True

# Terms in this list are too generic to be registered
# as automatic aliases.

GENERIC_ALIAS_BLACKLIST = {
    "source",
    "sources",
    "writing",
    "write",
    "dataset",
    "datasets",
    "quality",
    "checks",
    "analysis",
    "analytics",
    "operations",
    "marketing",
    "skills",
    "experience",
    "work",
    "reports",
    "report",
    "systems",
    "system",
    "tools",
    "tool",
    "technology",
    "technologies",
    "data",
    "business",
    "development",
    "management",
    "support",
    "supported",
    "performed",
    "using",
    "used",
    "based",
    "related",
    "general",
    "other"
}

# These aliases are too context-sensitive to use
# as automatic exact matches.

CONTEXT_DEPENDENT_ALIAS_BLACKLIST = {
    "bi",
    "ml",
    "ai"
}

# Generic single-word candidates that should not enter
# later semantic matching without stronger evidence.

GENERIC_SINGLE_WORD_CANDIDATES = {
    "write",
    "writing",
    "perform",
    "performed",
    "support",
    "supported",
    "prepare",
    "prepared",
    "build",
    "built",
    "recommend",
    "recommended",
    "use",
    "used",
    "using",
    "dataset",
    "datasets",
    "report",
    "reports",
    "team",
    "teams",
    "source",
    "sources"
}


# ------------------------------------------------------------
# 1.5 SECTION CONFIGURATION
# ------------------------------------------------------------

ALLOWED_SECTIONS = {
    "SKILLS",
    "SUMMARY",
    "EXPERIENCE",
    "PROJECTS",
    "EDUCATION",
    "CERTIFICATIONS",
    "OTHER"
}


# ------------------------------------------------------------
# 1.6 FILE SETTINGS
# ------------------------------------------------------------

RESUME_OUTPUT_SUFFIX = "_N3_V2_Phase1_to_3.xlsx"


from .normalization import (
    clean_text, clean_segment_text, normalize_text, compact_normalize,
    tokenize_technical_text, validate_candidate,
)
from .matcher_db import get_matcher, cache_info
from .contextual_resolution import iter_context_spans, evaluate_context, CONTEXT_RULE_VERSION



# ============================================================
# 6. SECTION-AWARE RESUME TEXT EXTRACTION
# ============================================================

SECTION_PATTERNS = {

    "SKILLS": [
        r"technical skills",
        r"core competencies",
        r"key competencies",
        r"skills",
        r"areas of expertise",
        r"technical proficiencies"
    ],

    "SUMMARY": [
        r"professional summary",
        r"career summary",
        r"executive summary",
        r"profile",
        r"professional profile",
        r"summary",
        r"objective",
        r"career objective"
    ],

    "EXPERIENCE": [
        r"professional experience",
        r"work experience",
        r"employment history",
        r"career history",
        r"experience"
    ],

    "PROJECTS": [
        r"professional projects",
        r"academic projects",
        r"selected projects",
        r"projects"
    ],

    "EDUCATION": [
        r"educational background",
        r"academic background",
        r"education",
        r"coursework"
    ],

    "CERTIFICATIONS": [
        r"professional certifications",
        r"certifications",
        r"licenses and certifications",
        r"licenses",
        r"training"
    ],

    "EXCLUDED": [
        r"references",
        r"personal information",
        r"personal details",
        r"interests",
        r"hobbies",
        r"declaration"
    ]
}


def normalize_heading(text):

    text = clean_text(text).lower()

    text = re.sub(
        r"^[\s#•\-–—]+|[\s:：#]+$",
        "",
        text
    )

    return text.strip()


def identify_section_heading(text):

    heading = normalize_heading(text)

    if not heading:
        return None

    for section, patterns in SECTION_PATTERNS.items():

        for pattern in patterns:

            if re.fullmatch(
                pattern,
                heading,
                flags=re.IGNORECASE
            ):

                return section

    return None


def is_contact_or_header_text(text):

    text = clean_text(text)

    if not text:
        return True

    lower_text = text.lower()

    if re.search(
        r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
        text,
        flags=re.IGNORECASE
    ):
        return True

    if re.search(
        r"(https?://|www\.|linkedin\.com|github\.com)",
        lower_text
    ):
        return True

    if re.search(
        r"(?:\+?\d[\d\s().-]{7,}\d)",
        text
    ):
        return True

    if re.search(
        r"\b(email|phone|mobile|telephone|address|linkedin)\s*:",
        lower_text
    ):
        return True

    return False


# ------------------------------------------------------------
# 6.1 PRESERVE DOCX DOCUMENT ORDER
# ------------------------------------------------------------

def iter_docx_blocks(parent):

    if hasattr(parent, "element"):

        parent_element = parent.element.body

    else:

        parent_element = parent._tc

    for child in parent_element.iterchildren():

        if isinstance(child, CT_P):

            yield Paragraph(
                child,
                parent
            )

        elif isinstance(child, CT_Tbl):

            yield Table(
                child,
                parent
            )


# ------------------------------------------------------------
# 6.2 BUILD SECTION SEGMENTS
# ------------------------------------------------------------

def build_resume_segments(raw_items):

    segments = []

    current_section = "HEADER"
    heading_detected = False

    for item in raw_items:

        text = clean_segment_text(
            item["text"]
        )

        if not text:
            continue

        location = item["location"]

        detected_section = identify_section_heading(
            text
        )

        if detected_section:

            current_section = detected_section

            heading_detected = True

            continue

        if is_contact_or_header_text(text):
            continue

        if current_section == "HEADER":

            current_section = "OTHER"

        if current_section == "EXCLUDED":
            continue

        if current_section not in ALLOWED_SECTIONS:
            continue

        segments.append({

            "location": location,

            "section": current_section,

            "text": text,

            "eligible": True,

            "section_detection_method": (
                "HEADING_DETECTED"
                if heading_detected
                else "DEFAULT_OTHER"
            )

        })

    return segments


# ------------------------------------------------------------
# 6.3 READ RESUME FILE
# ------------------------------------------------------------

def read_resume_segments(file_path):

    raw_items = []

    extension = file_path.suffix.lower()

    # DOCX
    if extension == ".docx":

        document = Document(file_path)

        paragraph_counter = 0
        table_counter = 0

        for block in iter_docx_blocks(document):

            if isinstance(block, Paragraph):

                paragraph_counter += 1

                text = clean_segment_text(
                    block.text
                )

                if text:

                    raw_items.append({

                        "location":
                            f"Paragraph {paragraph_counter}",

                        "text": text

                    })

            elif isinstance(block, Table):

                table_counter += 1

                for row_index, row in enumerate(
                    block.rows,
                    start=1
                ):

                    for cell_index, cell in enumerate(
                        row.cells,
                        start=1
                    ):

                        text = clean_segment_text(
                            cell.text
                        )

                        if text:

                            raw_items.append({

                                "location": (
                                    f"Table {table_counter}, "
                                    f"Row {row_index}, "
                                    f"Cell {cell_index}"
                                ),

                                "text": text

                            })

    # PDF
    elif extension == ".pdf":

        reader = PdfReader(
            str(file_path)
        )

        for page_index, page in enumerate(
            reader.pages,
            start=1
        ):

            page_text = page.extract_text() or ""

            for line_index, line in enumerate(
                page_text.splitlines(),
                start=1
            ):

                text = clean_segment_text(line)

                if text:

                    raw_items.append({

                        "location": (
                            f"Page {page_index}, "
                            f"Line {line_index}"
                        ),

                        "text": text

                    })

    # TXT
    elif extension == ".txt":

        try:

            with open(
                file_path,
                "r",
                encoding="utf-8-sig"
            ) as file:

                content = file.read()

        except UnicodeDecodeError:

            with open(
                file_path,
                "r",
                encoding="latin-1"
            ) as file:

                content = file.read()

        for line_index, line in enumerate(
            content.splitlines(),
            start=1
        ):

            text = clean_segment_text(line)

            if text:

                raw_items.append({

                    "location": f"Line {line_index}",

                    "text": text

                })

    else:

        raise ValueError(
            f"Unsupported resume format: {extension}"
        )

    return build_resume_segments(raw_items)




# ============================================================
# 7. CANDIDATE GENERATION
# ============================================================

MIN_NGRAM = 1
MAX_NGRAM = 5


# Words that should not start or end an N-gram.
GRAMMATICAL_STOPWORDS = {
    "the", "and", "or", "for", "with", "from",
    "into", "using", "used", "use", "to", "of",
    "in", "on", "by", "at", "as", "an", "a",
    "is", "are", "was", "were", "this", "that",
    "these", "those", "it", "their", "our",
    "your", "which", "who", "while", "during",
    "through", "across", "including", "such",
    "than", "then", "also", "both"
}


# Generic phrases that should not become independent
# semantic candidates without stronger evidence.
# These are not removed from the original resume text.

GENERIC_PHRASE_BLACKLIST = {
    "marketing and operations",
    "performed data quality",
    "operational reports using"
}


# ------------------------------------------------------------
# 7.1 SPLIT SENTENCES WITHOUT CROSSING LINE BOUNDARIES
# ------------------------------------------------------------

def split_sentences(text):

    text = clean_segment_text(text)

    if not text:
        return []

    lines = [
        line.strip()
        for line in text.split("\n")
        if line.strip()
    ]

    sentences = []

    for line in lines:

        # Avoid splitting common abbreviations.
        line = re.sub(
            r"\b(e\.g|i\.e|mr|mrs|dr|prof)\.",
            lambda m: m.group(0).replace(".", "<DOT>"),
            line,
            flags=re.IGNORECASE
        )

        parts = re.split(
            r"(?<=[.!?])\s+",
            line
        )

        for part in parts:

            part = part.replace("<DOT>", ".")

            part = part.strip()

            if part:
                sentences.append(part)

    return sentences


# ------------------------------------------------------------
# 7.2 SPLIT STRUCTURED SKILLS LISTS
# ------------------------------------------------------------

def split_skill_list(text):

    """
    Split skill lists using top-level delimiters.

    Commas inside parentheses are processed separately.
    The original parenthesized entry is preserved.
    """

    if not text:
        return []

    text = str(text)

    text = text.replace("\r\n", "\n")
    text = text.replace("\r", "\n")

    entries = []
    current = []
    depth = 0

    for char in text:

        if char == "(":
            depth += 1

        elif char == ")":
            depth = max(0, depth - 1)

        if char in ",;|\n•●▪◦" and depth == 0:

            entry = "".join(current).strip()

            if entry:
                entries.append(entry)

            current = []

        else:
            current.append(char)

    final_entry = "".join(current).strip()

    if final_entry:
        entries.append(final_entry)

    results = []

    for entry in entries:

        entry = re.sub(
            r"^(?:[-*▪◦]+|\d+[.)])\s*",
            "",
            entry
        ).strip()

        if not entry:
            continue

        results.append(entry)

        # Extract parenthetical sub-items.
        groups = re.findall(
            r"\(([^()]*)\)",
            entry
        )

        for group in groups:

            nested_items = re.split(
                r"[,;|]+",
                group
            )

            for nested in nested_items:

                nested = nested.strip()

                if nested:
                    results.append(nested)

    unique_results = []

    seen = set()

    for item in results:

        normalized = normalize_text(item)

        if not normalized or normalized in seen:
            continue

        seen.add(normalized)

        unique_results.append(item)

    return unique_results


# ------------------------------------------------------------
# 7.3 TOKEN-LEVEL CANDIDATE VALIDATION
# ------------------------------------------------------------

def validate_ngram_phrase(phrase):

    normalized = normalize_text(phrase)

    if not normalized:

        return False, "EMPTY"

    words = normalized.split()

    if not words:

        return False, "EMPTY"

    # Remove leading/trailing grammatical fragments.
    if words[0] in GRAMMATICAL_STOPWORDS:

        return False, "LEADING_STOPWORD"

    if words[-1] in GRAMMATICAL_STOPWORDS:

        return False, "TRAILING_STOPWORD"

    # Reject generic single-word candidates.
    if (
        len(words) == 1
        and words[0] in GENERIC_SINGLE_WORD_CANDIDATES
    ):

        return False, "GENERIC_SINGLE_WORD"

    # Reject explicitly identified generic combinations.
    if normalized in GENERIC_PHRASE_BLACKLIST:

        return False, "GENERIC_PHRASE"

    return True, "VALID"


# ============================================================
# 7.4 BUILD CANDIDATE RECORD
# ============================================================

def make_candidate_record(
    candidate,
    sentence,
    sentence_index,
    token_start,
    token_end,
    ngram_size,
    candidate_type,
    section
):

    normalized = normalize_text(candidate)

    valid, reason = validate_ngram_phrase(candidate)

    words = normalized.split()

    # Candidate quality is a structural indicator.
    # It is NOT matching confidence.

    if not valid:
        quality = "REJECTED"

    elif len(words) == 1:
        quality = "LOW"

    elif len(words) == 2:
        quality = "MEDIUM"

    else:
        quality = "NORMAL"

    return {
        "candidate": candidate,
        "normalized_candidate": normalized,
        "sentence": sentence,
        "sentence_index": sentence_index,
        "token_start": token_start,
        "token_end": token_end,
        "ngram_size": ngram_size,
        "candidate_type": candidate_type,
        "section": section,
        "candidate_quality": quality,
        "candidate_valid": valid,
        "rejection_reason": "" if valid else reason
    }


# ============================================================
# 7.5 SINGLE AUTHORITATIVE N3+ GRAM GENERATOR
# ============================================================

def generate_ngram_candidates(
    text,
    section="OTHER",
    mode="auto"
):

    """
    Generate skill candidates without crossing sentence,
    line, or clause boundaries.

    SKILLS:
        Structured list entries and parenthetical sub-items.

    OTHER SECTIONS:
        Sentence-based 1-5 word n-grams.
    """

    candidates = []

    if not text:
        return candidates

    if mode == "auto":

        mode = (
            "list"
            if section == "SKILLS"
            else "sentence"
        )

    # --------------------------------------------------------
    # MODE A: SKILLS LIST
    # --------------------------------------------------------

    if mode == "list":

        skill_items = split_skill_list(text)

        for index, item in enumerate(skill_items):

            tokens = tokenize_technical_text(item)

            if not tokens:
                continue

            record = make_candidate_record(
                candidate=item,
                sentence=item,
                sentence_index=index,
                token_start=0,
                token_end=len(tokens),
                ngram_size=len(tokens),
                candidate_type="SKILL_LIST_ITEM",
                section=section
            )

            candidates.append(record)

        return candidates

    # --------------------------------------------------------
    # MODE B: SENTENCE N-GRAMS
    # --------------------------------------------------------

    sentences = split_sentences(text)

    for sentence_index, sentence in enumerate(sentences):

        # Prevent candidates from crossing clauses.
        clauses = re.split(r"[,;|]", sentence)

        for clause_index, clause in enumerate(clauses):

            clause = clause.strip()

            if not clause:
                continue

            tokens = tokenize_technical_text(clause)

            if not tokens:
                continue

            for n in range(
                MIN_NGRAM,
                min(MAX_NGRAM, len(tokens)) + 1
            ):

                for start in range(len(tokens) - n + 1):

                    phrase_tokens = tokens[start:start + n]

                    candidate = " ".join(phrase_tokens)

                    record = make_candidate_record(
                        candidate=candidate,
                        sentence=sentence,
                        sentence_index=sentence_index,
                        token_start=start,
                        token_end=start + n,
                        ngram_size=n,
                        candidate_type="SENTENCE_NGRAM",
                        section=section
                    )

                    record["clause_index"] = clause_index

                    candidates.append(record)

    return candidates





  


# ============================================================
# 8. N-GRAM CANDIDATE AUDIT
# ============================================================

def deduplicate_candidate_records(candidates):

    """
    Deduplicate the same candidate at the same position.

    Different sentences and different evidence locations
    remain separate.
    """

    output = []

    seen = set()

    for item in candidates:

        key = (

            item.get("section", ""),

            item.get("sentence_index"),
            item.get("clause_index"),

            item.get("token_start"),

            item.get("token_end"),

            item.get("normalized_candidate", ""),

            item.get("candidate_type", "")

        )

        if key in seen:
            continue

        seen.add(key)

        output.append(item)

    return output


def generate_ngram_audit(
    segments,
    document_name=""
):

    audit_rows = []

    for segment in segments:

        text = clean_segment_text(
            segment.get("text", "")
        )

        location = segment.get("location", "")

        section = segment.get("section", "OTHER")

        if not text:
            continue

        if not segment.get("eligible", True):
            continue

        if section not in ALLOWED_SECTIONS:
            continue

        candidates = generate_ngram_candidates(

            text,

            section=section,

            mode="auto"

        )

        candidates = deduplicate_candidate_records(
            candidates
        )

        for candidate in candidates:

            audit_rows.append({

                "document": document_name,

                "location": location,

                "section": section,

                "sentence_index":
                    candidate["sentence_index"],

                "sentence":
                    candidate["sentence"],

                "candidate_phrase":
                    candidate["candidate"],

                "normalized_candidate":
                    candidate["normalized_candidate"],

                "ngram_size":
                    candidate["ngram_size"],

                "candidate_type":
                    candidate["candidate_type"],

                "candidate_quality":
                    candidate["candidate_quality"],

                "candidate_valid":
                    candidate["candidate_valid"],

                "rejection_reason":
                    candidate["rejection_reason"],

                "token_start":
                    candidate["token_start"],

                "token_end":
                    candidate["token_end"]

            })

    return pd.DataFrame(audit_rows)




# ============================================================
# 10. EXACT / ALIAS / COMPACT MATCHING
# ============================================================

# V2.6: all offsets refer to the normalized sentence, never raw document text.
OVERLAP_RULE_VERSION = "v2.6-span-1"
# Conservative guard: a phrase spanning coordinated items may describe
# several explicit skills, rather than one indivisible competency.
COORDINATION_WORDS = {"and", "or", "plus", "versus", "vs"}


def get_skill_info(skill_id):
    """Source library skill ID -> verified display name and DB UUID."""
    if skill_id is None:
        return {"skill_id": None, "skill_name": "", "source": "", "db_skill_id": None}
    state = get_matcher()
    return state.skill_lookup.get(str(skill_id), {
        "skill_id": str(skill_id), "skill_name": "", "source": "", "db_skill_id": None
    })


def resolve_concept_id(skill_id):
    """Retained for compatibility with callers of the original N3 V2."""
    return get_matcher().source_to_preferred.get(str(skill_id), str(skill_id))


# ------------------------------------------------------------
# 10.1 MATCH OVERLAP RESOLUTION
# ------------------------------------------------------------

def _compact_span_context(sentence, normalized_sentence):
    """Map existing N-gram token indices to normalized-sentence offsets.

    Do not change the candidate generator. Only accept an alignment when
    re-tokenizing its clauses accounts for the entire normalized sentence.
    An empty map means that we cannot prove the positions safely.
    """
    parts = split_sentences(sentence)
    if len(parts) != 1 or normalize_text(parts[0]) != normalized_sentence:
        return {}, []

    # Must match the clause split used in generate_ngram_candidates.
    clauses = re.split(r"[,;|]", parts[0])
    cursor = 0
    maps = {}
    ranges = []
    for clause_index, clause in enumerate(clauses):
        clause = clause.strip()
        normalized_clause = normalize_text(clause)
        if not normalized_clause:
            continue
        # Consume whitespace only. Never search for the first occurrence of
        # a phrase: repeated terms need their own distinct positions.
        while cursor < len(normalized_sentence) and normalized_sentence[cursor].isspace():
            cursor += 1
        if not normalized_sentence.startswith(normalized_clause, cursor):
            return {}, []
        end = cursor + len(normalized_clause)
        if end < len(normalized_sentence) and not normalized_sentence[end].isspace():
            return {}, []
        ranges.append((cursor, end))

        tokens = tokenize_technical_text(clause)
        pieces = [normalize_text(token) for token in tokens]
        if pieces and all(pieces) and " ".join(pieces) == normalized_clause:
            spans = []
            offset = cursor
            for piece in pieces:
                spans.append((offset, offset + len(piece)))
                offset += len(piece) + 1
            maps[clause_index] = spans
        cursor = end

    if normalized_sentence[cursor:].strip():
        return {}, []
    return maps, ranges


def _compact_candidate_span(candidate, maps, normalized_sentence):
    """Return proven half-open [start,end) offsets or (None,None)."""
    if candidate.get("sentence_index") != 0:
        return None, None
    spans = maps.get(candidate.get("clause_index"))
    start = candidate.get("token_start")
    end = candidate.get("token_end")
    if (not spans or not isinstance(start, int) or not isinstance(end, int)
            or not 0 <= start < end <= len(spans)):
        return None, None
    left, right = spans[start][0], spans[end - 1][1]
    # Exact normalized surface equality is required, not merely a compact
    # key collision. The indexed compact key is checked during extraction.
    if normalize_text(candidate["candidate"]) != normalized_sentence[left:right]:
        return None, None
    return left, right


def _span(item):
    start, end = item.get("match_start"), item.get("match_end")
    text = item.get("normalized_sentence")
    if (item.get("span_coordinate") == "NORMALIZED_SENTENCE"
            and isinstance(text, str) and isinstance(start, int)
            and isinstance(end, int) and 0 <= start < end <= len(text)):
        return start, end
    return None


def _match_rank(item):
    return {"Canonical": 3, "Verified Alias": 2, "Compact Alias": 1}.get(
        item.get("match_type"), 0)


def _can_contain(item):
    """A suppression winner must be safe, aligned and within one clause."""
    if (_span(item) is None or item.get("alias_quality") != "SAFE"
            or not _match_rank(item) or not item.get("within_single_clause")):
        return False
    start, end = _span(item)
    words = item["normalized_sentence"][start:end].split()
    return not COORDINATION_WORDS.intersection(words)


def resolve_exact_match_overlaps(results):
    """Conservative, occurrence-level suppression; retain all audit records.

    Same ID + same span: keep the strongest method. Different IDs: only
    suppress strict containment by a retained safe, single-clause match.
    Equal-span competing IDs, partial overlaps and unaligned candidates
    are deliberately retained for review. No document-wide name deletion.
    """
    output = [dict(item) for item in results]
    groups = defaultdict(list)
    for i, item in enumerate(output):
        item["overlap_status"] = "KEEP"
        item["overlap_reason"] = ""
        item["suppressed_by_skill_id"] = None
        item["suppressed_by_term"] = None
        if _span(item) is None:
            continue
        key = (item.get("location"), item.get("section"),
               item.get("sentence_index"), item.get("normalized_sentence"))
        groups[key].append(i)

    def suppress(i, winner, reason):
        output[i].update(overlap_status="SUPPRESSED", overlap_reason=reason,
                         suppressed_by_skill_id=output[winner]["skill_id"],
                         suppressed_by_term=output[winner]["matched_term"])

    for indices in groups.values():
        # First deduplicate the same occurrence across matching methods.
        by_occurrence = defaultdict(list)
        for i in indices:
            by_occurrence[(output[i]["skill_id"], _span(output[i]))].append(i)
        retained = []
        for same in by_occurrence.values():
            winner = max(same, key=lambda i: (
                output[i].get("alias_quality") == "SAFE", _match_rank(output[i]), -i))
            retained.append(winner)
            for i in same:
                if i != winner:
                    suppress(i, winner, "DUPLICATE_SAME_SKILL_SPAN")

        # Longest first. Only surviving matches may suppress other matches.
        retained.sort(key=lambda i: (-(_span(output[i])[1] - _span(output[i])[0]),
                                      -_match_rank(output[i]), i))
        winners = []
        # Never let an equal-span conflict act as a suppression winner.
        span_ids = defaultdict(set)
        for i in retained:
            span_ids[_span(output[i])].add(output[i]["skill_id"])
        for i in retained:
            start, end = _span(output[i])
            container = next((j for j in winners
                if _span(output[j])[0] <= start and end <= _span(output[j])[1]
                and _span(output[j]) != (start, end)), None)
            if container is not None and len(span_ids[(start, end)]) == 1:
                suppress(i, container, "CONTAINED_IN_VERIFIED_LONGER_MATCH")
            elif _can_contain(output[i]) and len(span_ids[(start, end)]) == 1:
                winners.append(i)
    return output


# ------------------------------------------------------------
# 10.2 EXACT MATCHING
# ------------------------------------------------------------

def extract_exact_candidates(
    text,
    location="",
    section="OTHER",
    *, contextual_audit=None
):

    state = get_matcher()
    keyword_processor = state.keyword_processor
    term_to_ids = state.term_to_ids
    canonical_term_to_ids = state.canonical_term_to_ids
    compact_term_to_ids = state.compact_term_to_ids
    alias_quality_lookup = state.alias_quality_lookup

    results = []
    audit_start = len(contextual_audit) if contextual_audit is not None else 0

    sentences = split_sentences(text)

    for sentence_index, sentence in enumerate(sentences):

        normalized_sentence = normalize_text(
            sentence
        )

        if not normalized_sentence:
            continue

        sentence_result_start = len(results)
        span_maps, clause_ranges = _compact_span_context(sentence, normalized_sentence)

        def within_clause(start, end):
            return (start is not None and end is not None and
                    any(left <= start < end <= right for left, right in clause_ranges))

        # ----------------------------------------------------
        # A. FLASH TEXT EXACT / VERIFIED ALIAS
        # ----------------------------------------------------

        extracted = keyword_processor.extract_keywords(
            normalized_sentence,
            span_info=True
        )

        for matched_term, start, end in extracted:

            skill_ids = term_to_ids.get(
                matched_term,
                set()
            )

            for skill_id in skill_ids:

                info = get_skill_info(skill_id)

                results.append({

                    "skill_id": skill_id,

                    "skill_name": info["skill_name"],

                    "source": info["source"],

                    "matched_term": matched_term,

                    "match_type": (
                        "Canonical"
                        if matched_term in canonical_term_to_ids
                        and skill_id in canonical_term_to_ids[matched_term]
                        else "Verified Alias"
                    ),

                    "similarity": None,

                    "location": location,

                    "section": section,

                    "sentence": sentence,

                    "sentence_index": sentence_index,

                    "match_start": start,

                    "match_end": end,
                    "normalized_sentence": normalized_sentence,
                    "span_coordinate": "NORMALIZED_SENTENCE",
                    "within_single_clause": within_clause(start, end),

                    "alias_quality": alias_quality_lookup.get(
                        (
                            normalize_text(matched_term),
                            resolve_concept_id(skill_id)
                        ),
                        "UNCLASSIFIED"
                    ),

                    "overlap_status": "KEEP",

                    "overlap_reason": ""

                })


        # ----------------------------------------------------
        # B. COMPACT FORMAT MATCHING
        # ----------------------------------------------------

        if ENABLE_COMPACT_MATCHING:

            compact_candidates = generate_ngram_candidates(

                sentence,

                section=section,

                mode="sentence"

            )

            for candidate in compact_candidates:

                if not candidate["candidate_valid"]:
                    continue

                phrase = candidate["candidate"]

                compact_phrase = compact_normalize(
                    phrase
                )

                skill_ids = compact_term_to_ids.get(
                    compact_phrase,
                    set()
                )

                if not skill_ids:
                    continue
                start, end = _compact_candidate_span(candidate, span_maps, normalized_sentence)
                for skill_id in skill_ids:

                    info = get_skill_info(skill_id)

                    results.append({

                        "skill_id": skill_id,

                        "skill_name": info["skill_name"],

                        "source": info["source"],

                        "matched_term": phrase,

                        "match_type": "Compact Alias",

                        "similarity": None,

                        "location": location,

                        "section": section,

                        "sentence": sentence,

                        "sentence_index": sentence_index,

                        "match_start": start,

                        "match_end": end,
                        "normalized_sentence": normalized_sentence,
                        "span_coordinate": "NORMALIZED_SENTENCE" if start is not None else "UNALIGNED",
                        "within_single_clause": within_clause(start, end),
                        "clause_index": candidate.get("clause_index"),
                        "token_start": candidate.get("token_start"),
                        "token_end": candidate.get("token_end"),
                        
                        "alias_quality": alias_quality_lookup.get(
                        (
                                normalize_text(phrase),
                                resolve_concept_id(skill_id)
                            ),
                            "SAFE"  # compact index only contains safe mappings
                        ),

                        "overlap_status": "KEEP",

                        "overlap_reason": ""

                    })


        # Contextual candidates are evaluated against the original sentence
        # and the safe matches from that sentence only. No recursive evidence.
        safe_matches = results[sentence_result_start:]
        for term, start, end in iter_context_spans(normalized_sentence, state.contextual_term_to_ids):
            decisions = evaluate_context(sentence, normalized_sentence, term, start, end,
                                         state.contextual_term_to_ids[term], state, safe_matches)
            for decision in decisions:
                record = {**decision, "location": location, "section": section,
                          "sentence": sentence, "sentence_index": sentence_index,
                          "normalized_sentence": normalized_sentence,
                          "span_coordinate": "NORMALIZED_SENTENCE",
                          "within_single_clause": within_clause(start, end)}
                if contextual_audit is not None:
                    contextual_audit.append(record.copy())
                if decision["context_decision"] != "ACCEPTED":
                    continue
                info = get_skill_info(decision["skill_id"])
                results.append({**record, "source": info["source"],
                                "match_type": "Contextual Alias", "similarity": None,
                                "alias_quality": "CONTEXTUAL", "overlap_status": "KEEP",
                                "overlap_reason": ""})

    # --------------------------------------------------------
    # C. REMOVE DUPLICATE DETECTIONS
    # --------------------------------------------------------

    unique_results = []

    seen = set()

    for result in results:

        key = (

            result["skill_id"],

            result["location"],

            result["section"],

            result["sentence_index"],
            result["match_start"],
            result["match_end"],
            result.get("clause_index") if result["match_start"] is None else None,
            result.get("token_start") if result["match_start"] is None else None,
            result.get("token_end") if result["match_start"] is None else None,

            normalize_text(result["matched_term"]),

            result["match_type"]

        )

        if key in seen:
            continue

        seen.add(key)

        unique_results.append(result)


    # --------------------------------------------------------
    # D. RESOLVE SPECIFIC OVERLAPS
    # --------------------------------------------------------

    unique_results = resolve_exact_match_overlaps(
        unique_results
    )

    if contextual_audit is not None:
        # Link contextual decisions to the final occurrence-level outcome.
        # Rejected and unresolved candidates never enter exact_results.
        final_by_key = {(r["sentence_index"], r["match_start"], r["match_end"], r["skill_id"], r["matched_term"]): r
                        for r in unique_results if r.get("match_type") == "Contextual Alias"}
        for row in contextual_audit[audit_start:]:
            key = (row["sentence_index"], row["match_start"], row["match_end"], row["skill_id"], row["matched_term"])
            final = final_by_key.get(key)
            row["final_disposition"] = final.get("overlap_status", "KEEP") if final else row["context_decision"]
            row["overlap_reason"] = final.get("overlap_reason", "") if final else ""

    return unique_results






def extract_ambiguous_candidates(text, location="", section="OTHER"):
    """Return unresolved aliases separately; NEVER fabricate a skill ID.

    These are presentation/audit records, not rows for resume_skills or job_skills,
    whose skill_id columns are NOT NULL.
    """
    state = get_matcher()
    context_audit = []
    # Evaluate once for the same text to avoid reporting resolved ML as ambiguous.
    extract_exact_candidates(text, location=location, section=section, contextual_audit=context_audit)
    resolved = {(r["sentence_index"], r["match_start"], r["match_end"], r["matched_term"])
                for r in context_audit if r["context_decision"] == "ACCEPTED"}
    rejected = defaultdict(list)
    for r in context_audit:
        rejected[(r["sentence_index"], r["match_start"], r["match_end"], r["matched_term"])].append(r["context_decision"])
    results = []
    seen = set()
    for sentence_index, sentence in enumerate(split_sentences(text)):
        normalized_sentence = normalize_text(sentence)
        for term, start, end in state.ambiguous_processor.extract_keywords(
            normalized_sentence, span_info=True
        ):
            k = (sentence_index, start, end, term)
            if k in seen or k in resolved or (rejected[k] and all(x == "REJECTED" for x in rejected[k])):
                continue
            seen.add(k)
            results.append({
                "skill_id": None,
                "skill_name": term,             # show alias, not guessed concept
                "matched_term": term,
                "location": location,
                "section": section,
                "sentence": sentence,
                "sentence_index": sentence_index,
                "match_start": start,
                "match_end": end,
                "normalized_sentence": normalized_sentence,
                "span_coordinate": "NORMALIZED_SENTENCE",
                "match_type": "Ambiguous Alias",
                "resolution_status": "AMBIGUOUS",
                "candidate_skill_ids": state.ambiguous_lookup.get(term, []),
                "overlap_status": "KEEP",
            })
    return results



# ============================================================
# 11. CONSOLIDATE EXACT MATCHES
# ============================================================

def consolidate_exact_matches(exact_results):

    consolidated = {}

    for result in exact_results:

        # Suppressed detections remain in the audit but
        # do not contribute to accepted final skills.
        if result.get("overlap_status") == "SUPPRESSED":
            continue

        skill_id = str(result["skill_id"])

        if skill_id not in consolidated:

            consolidated[skill_id] = {

                "skill_id": skill_id,

                "skill_name": result["skill_name"],

                "source": result.get("source", ""),

                "methods": set(),

                "matched_terms": set(),

                "alias_qualities": set(), 

                "evidence": [],

                "evidence_count": 0

            }

        item = consolidated[skill_id]

        item["methods"].add(
            result["match_type"]
        )

        item["matched_terms"].add(
            result["matched_term"]
        )

        quality = result.get(
            "alias_quality",
            "UNCLASSIFIED"
        )
        
        item["alias_qualities"].add(quality)

        evidence = {

            "location": result.get("location", ""),

            "section": result.get("section", ""),

            "sentence": result.get("sentence", ""),
            "sentence_index": result.get("sentence_index"),
            "match_start": result.get("match_start"),
            "match_end": result.get("match_end"),
            "span_coordinate": result.get("span_coordinate"),
            "clause_index": result.get("clause_index"),
            "token_start": result.get("token_start"),
            "token_end": result.get("token_end"),

            "matched_term": result.get("matched_term", ""),

            "match_type": result.get("match_type", ""),
            
            "alias_quality": quality,
            "context_decision": result.get("context_decision"),
            "context_reason": result.get("context_reason"),
            "positive_evidence": result.get("positive_evidence"),
            "negative_evidence": result.get("negative_evidence"),

            "overlap_status": result.get("overlap_status", ""),

            "overlap_reason": result.get("overlap_reason", "")

        }

        if evidence not in item["evidence"]:

            item["evidence"].append(evidence)


    final_results = []

    for skill_id, item in consolidated.items():

        item["methods"] = " | ".join(
            sorted(item["methods"])
        )

        item["matched_terms"] = " | ".join(
            sorted(item["matched_terms"])
        )

        item["evidence_count"] = len(
            item["evidence"]
        )

        # NEW: Alias quality
        qualities = item["alias_qualities"]

        if "SAFE" in qualities:
            quality_status = "SAFE"

        elif "UNSAFE" in qualities:
            quality_status = "UNSAFE"

        elif "AMBIGUOUS" in qualities:
            quality_status = "AMBIGUOUS"

        elif "CONTEXTUAL" in qualities:
            quality_status = "CONTEXTUAL"

        else:
            quality_status = "UNCLASSIFIED"

        item["quality_status"] = quality_status

        item["review_required"] = (
            quality_status != "SAFE"
        )

        item["alias_qualities"] = " | ".join(
            sorted(qualities)
        )

        final_results.append(item)

    return final_results
