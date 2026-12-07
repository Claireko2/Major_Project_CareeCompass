# N3 V2 - extracted from the original notebook
# Do not edit matching rules until parity is verified.


# ORIGINAL NOTEBOOK CELL 1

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

from pathlib import Path
from collections import defaultdict

import numpy as np
import pandas as pd

from flashtext import KeywordProcessor
from docx import Document
from docx.text.paragraph import Paragraph
from docx.table import Table
from docx.oxml.text.paragraph import CT_P
from docx.oxml.table import CT_Tbl
from pypdf import PdfReader
from IPython.display import display

warnings.filterwarnings("ignore")


# ------------------------------------------------------------
# 1.1 PATHS
# ------------------------------------------------------------


from pathlib import Path
import os

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[1]

RESUME_FOLDER = PROJECT_ROOT / "data" / "test_samples"

LIBRARY_PATH = Path(
    os.environ["N3_LIBRARY_CSV"]
).expanduser()

OUTPUT_FOLDER = PROJECT_ROOT / "data" / "outputs"

OUTPUT_FOLDER.mkdir(
    parents=True,
    exist_ok=True
)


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



# ORIGINAL NOTEBOOK CELL 2

# ============================================================
# 2. TEXT NORMALIZATION
# ============================================================

TECHNICAL_NORMALIZATION = [
    (r"\bci\s*/\s*cd\b", "ci cd"),
    (r"\bc\s*\+\s*\+", "cplusplus"),
    (r"\bc\s*#", "csharp"),
    (r"\.net\b", "dotnet"),
    (r"\bnode\.js\b", "nodejs"),
    (r"\bpower\s*query\b", "power query"),
]

COMPILED_TECHNICAL_NORMALIZATION = [
    (
        re.compile(pattern, flags=re.IGNORECASE),
        replacement
    )
    for pattern, replacement in TECHNICAL_NORMALIZATION
]

PUNCTUATION_PATTERN = re.compile(r"[^a-z0-9\s]")
WHITESPACE_PATTERN = re.compile(r"\s+")

def clean_text(text):

    if text is None:
        return ""

    if pd.isna(text):
        return ""

    text = str(text)

    text = text.replace("\xa0", " ")
    text = text.replace("\u200b", "")

    text = re.sub(r"\s+", " ", text)

    return text.strip()


def clean_segment_text(text):

    if text is None:
        return ""

    text = str(text)

    text = text.replace("\xa0", " ")
    text = text.replace("\u200b", "")

    text = text.replace("\r\n", "\n")
    text = text.replace("\r", "\n")

    lines = [
        re.sub(r"[ \t]+", " ", line).strip()
        for line in text.split("\n")
    ]

    return "\n".join(
        line for line in lines if line
    ).strip()



def normalize_text(text):
    """
    Normalize technical expressions consistently.
    """

    if text is None:
        return ""

    if pd.isna(text):
        return ""

    text = str(text).lower().strip()

    # Apply precompiled technical normalization rules
    for pattern, replacement in COMPILED_TECHNICAL_NORMALIZATION:
        text = pattern.sub(replacement, text)

    # Remove punctuation
    text = PUNCTUATION_PATTERN.sub(" ", text)

    # Normalize whitespace
    text = WHITESPACE_PATTERN.sub(" ", text).strip()

    return text



def compact_normalize(text):

    """
    Formatting-only normalization.

    Power Query -> powerquery
    PowerQuery  -> powerquery
    """

    return normalize_text(text).replace(" ", "")

# ============================================================
# CANDIDATE FILTERING
# ============================================================

STOPWORDS = {
    "a", "an", "the", "and", "or", "but",
    "with", "without", "of", "in", "on",
    "at", "by", "for", "from", "to",
    "into", "using", "against", "across",
    "as", "is", "are", "was", "were",
    "be", "been", "being"
}

GENERIC_SINGLE_WORDS = {
    "build", "built", "strong", "experienced",
    "experience", "prepared", "performed",
    "supported", "partner", "partners",
    "turning", "tracking", "using",
    "recommend", "recommendations",
    "actionable", "findings", "improvements",
    "revenue", "conversion", "retention",
    "inventory", "regional", "present",
    "vancouver", "british", "columbia",
    "institute", "technology"
}

def validate_candidate(candidate, section=None):

    candidate = str(candidate).strip()

    if not candidate:
        return False, "EMPTY"

    normalized = normalize_text(candidate)

    if not normalized:
        return False, "EMPTY_NORMALIZED"

    tokens = normalized.split()

    # Reject candidates that are only one generic word.
    if len(tokens) == 1 and tokens[0] in GENERIC_SINGLE_WORDS:
        return False, "GENERIC_SINGLE_WORD"

    # Reject grammatical fragments at phrase boundaries.
    if tokens[0] in STOPWORDS:
        return False, "STARTS_WITH_STOPWORD"

    if tokens[-1] in STOPWORDS:
        return False, "ENDS_WITH_STOPWORD"

    # Reject excessively long phrases.
    if len(tokens) > 5:
        return False, "TOO_MANY_WORDS"

    # Reject candidates consisting entirely of numbers.
    if all(token.isdigit() for token in tokens):
        return False, "NUMERIC_ONLY"

    return True, "ACCEPTED"
def tokenize_technical_text(text):

    """
    Preserve important technical expressions as single tokens.
    """

    if not text:
        return []

    protected_text = str(text)

    replacements = [
        (r"\bCI\s*/\s*CD\b", "CICD"),
        (r"\bC\s*\+\s*\+", "CPLUSPLUS"),
        (r"\bC\s*#", "CSHARP"),
        (r"\.NET\b", "DOTNET"),
        (r"\bNode\.js\b", "NODEJS"),
    ]

    for pattern, replacement in replacements:

        protected_text = re.sub(
            pattern,
            replacement,
            protected_text,
            flags=re.IGNORECASE
        )

    tokens = re.findall(
        r"[A-Za-z0-9]+",
        protected_text
    )

    restoration = {
        "cicd": "CI/CD",
        "cplusplus": "C++",
        "csharp": "C#",
        "dotnet": ".NET",
        "nodejs": "Node.js"
    }

    return [
        restoration.get(token.lower(), token)
        for token in tokens
    ]


print("Text normalization functions loaded.")



# ORIGINAL NOTEBOOK CELL 3

# ============================================================
# 3. LOAD AND VALIDATE SKILL LIBRARY
# ============================================================

def split_aliases(value):

    """
    Parse aliases stored as:
        Python | Python programming | Python language

    Supports:
        JSON lists
        Python lists
        Pipe-separated values
        Comma-separated values
        Semicolon-separated values
    """

    if value is None or pd.isna(value):
        return []

    value = str(value).strip()

    if not value:
        return []

    if value.startswith("[") and value.endswith("]"):

        try:
            parsed = json.loads(value)

        except Exception:

            try:
                parsed = ast.literal_eval(value)

            except Exception:
                parsed = None

        if isinstance(parsed, list):

            return [
                str(item).strip()
                for item in parsed
                if str(item).strip()
            ]

    parts = re.split(
        r"[|,;\n\r]+",
        value
    )

    return [
        item.strip()
        for item in parts
        if item.strip()
    ]


print("\nLoading skill library...")

library = pd.read_csv(
    LIBRARY_PATH
)

REQUIRED_COLUMNS = {
    "skill_id",
    "skill_name"
}

missing_columns = (
    REQUIRED_COLUMNS - set(library.columns)
)

if missing_columns:

    raise ValueError(
        f"Missing library columns: {missing_columns}"
    )


# ------------------------------------------------------------
# 3.1 CLEAN REQUIRED FIELDS
# ------------------------------------------------------------

library = library.dropna(
    subset=["skill_id", "skill_name"]
).copy()

library["skill_id"] = (
    library["skill_id"]
    .astype(str)
    .str.strip()
)

library["skill_name"] = (
    library["skill_name"]
    .astype(str)
    .str.strip()
)

library = library[
    (library["skill_id"] != "")
    & (library["skill_name"] != "")
].copy()


# ------------------------------------------------------------
# 3.2 REMOVE DUPLICATE SKILL IDS
# ------------------------------------------------------------

duplicate_ids = library[
    library["skill_id"].duplicated(keep=False)
]

if not duplicate_ids.empty:

    raise ValueError(
        "Duplicate skill_id values found. "
        "Resolve library duplicates before extraction."
    )


# ------------------------------------------------------------
# 3.3 FILTER APPROVED RECORDS
# ------------------------------------------------------------

if APPROVED_ONLY:

    if "status" in library.columns:

        library["status"] = (
            library["status"]
            .fillna("")
            .astype(str)
            .str.lower()
            .str.strip()
        )

        library = library[
            library["status"].isin(APPROVED_STATUSES)
        ].copy()

    else:

        print(
            "WARNING: No status column found. "
            "APPROVED_ONLY cannot be enforced."
        )


if library.empty:

    raise ValueError(
        "No skill records remain after filtering."
    )


# ------------------------------------------------------------
# 3.4 NORMALIZE CANONICAL NAMES
# ------------------------------------------------------------

library["normalized_skill_name"] = (
    library["skill_name"]
    .apply(normalize_text)
)

library = library[
    library["normalized_skill_name"] != ""
].copy()


# ------------------------------------------------------------
# 3.5 PREPARE SKILL LOOKUP
# ------------------------------------------------------------

skill_lookup = {}

for _, row in library.iterrows():

    skill_id = str(row["skill_id"])

    skill_lookup[skill_id] = {

        "skill_id": skill_id,

        "skill_name": str(row["skill_name"]),

        "source": (
            str(row["source"])
            if "source" in library.columns
            and pd.notna(row["source"])
            else ""
        )

    }


print("Library loaded successfully.")
print("Total approved skills:", len(library))
print("Unique skill IDs:", len(skill_lookup))

import time

_debug_start = time.perf_counter()

print(
    "[DEBUG] Starting post-library processing...",
    flush=True
)


# ORIGINAL NOTEBOOK CELL 4

# ============================================================
# 4. BUILD ALIAS AUDIT TABLE  (fixed version)
# Requires: library, normalize_text, compact_normalize,
#           GENERIC_ALIAS_BLACKLIST, CONTEXT_DEPENDENT_ALIAS_BLACKLIST
# ============================================================

import re
import pandas as pd

# ------------------------------------------------------------
# 4.0 REVIEWED ALIASES + CROSS-TAXONOMY EQUIVALENCE
#     (defined FIRST so a fresh kernel does not hit NameError)
# ------------------------------------------------------------

REVIEWED_ALIASES = {
    "Microsoft Excel": ["Excel"],
    "Python (computer programming)": ["Python"],
    "Tableau (Business Intelligence Software)": ["Tableau"],
    "Pandas (Python Package)": ["pandas"],
    "Data Cleansing": ["data cleaning"],
}

PYTHON_ESCO_ID = (
    "http://data.europa.eu/esco/skill/"
    "ccd0a1d9-afda-43d9-b901-96344886e14d"
)
PYTHON_LIGHTCAST_ID = "KS125LS6N7WP4S6SFTCK"

# Map equivalent source skill IDs to one preferred ID.
# Add only manually verified equivalences.
SKILL_EQUIVALENCES = {
    PYTHON_LIGHTCAST_ID: PYTHON_ESCO_ID
}


def resolve_concept_id(skill_id):
    skill_id = str(skill_id)
    return SKILL_EQUIVALENCES.get(skill_id, skill_id)


alias_rows = []

# ------------------------------------------------------------
# 4.1 CANONICAL SKILL NAMES
# ------------------------------------------------------------

for _, row in library.iterrows():
    alias_rows.append({
        "skill_id": str(row["skill_id"]),
        "skill_name": str(row["skill_name"]),
        "alias": str(row["skill_name"]),
        "alias_source": "canonical_name",
        "alias_type": "CANONICAL",
    })

# ------------------------------------------------------------
# 4.2 ALIASES ALREADY PRESENT IN THE LIBRARY (embedding_text)
# ------------------------------------------------------------

for _, row in library.iterrows():

    skill_id = str(row["skill_id"])
    skill_name = str(row["skill_name"])
    source = str(row["source"]) if pd.notna(row.get("source")) else ""
    embedding_text = (
        str(row["embedding_text"])
        if pd.notna(row.get("embedding_text"))
        else ""
    )

    extracted_aliases = []

    # ESCO: explicit "Aliases:" section
    if "esco" in source.lower():

        match = re.search(
            r"\bAliases\s*:\s*(.+)$",
            embedding_text,
            flags=re.IGNORECASE | re.DOTALL,
        )

        if match:
            extracted_aliases = [
                term.strip()
                for term in match.group(1).split(",")
                if term.strip()
            ]

    # Lightcast: "<skill_name>, alias1, alias2, ..."
    elif (
        "lightcast" in source.lower()
        and embedding_text.startswith(skill_name + ",")
    ):

        extracted_aliases = [
            term.strip()
            for term in embedding_text[len(skill_name) + 1:].split(",")
            if term.strip()
        ]

    for alias in extracted_aliases:

        if normalize_text(alias) == normalize_text(skill_name):
            continue

        alias_rows.append({
            "skill_id": skill_id,
            "skill_name": skill_name,
            "alias": alias,
            "alias_source": "embedding_text",
            "alias_type": "EXPLICIT_ALIAS",
        })

# ------------------------------------------------------------
# 4.2A REVIEWED MANUAL ALIASES (single loop)
# ------------------------------------------------------------

for canonical_name, aliases in REVIEWED_ALIASES.items():

    matches = library[library["skill_name"] == canonical_name]

    if len(matches) != 1:
        raise ValueError(
            f"Expected one canonical skill for "
            f"{canonical_name}, found {len(matches)}"
        )

    row = matches.iloc[0]

    for alias in aliases:
        alias_rows.append({
            "skill_id": str(row["skill_id"]),
            "skill_name": canonical_name,
            "alias": alias,
            "alias_source": "reviewed_manual",
            "alias_type": "EXPLICIT_ALIAS",
        })
# ============================================================
# MANUALLY REJECTED ALIAS MAPPINGS
# ============================================================

REJECTED_ALIAS_MAPPINGS = {
    (
        "KS1240C6RMQBM9THBZVP",
        "tracking"
    )
}
# ------------------------------------------------------------
# 4.2B BUILD THE DATAFRAME  (this line was missing before)
# ------------------------------------------------------------

alias_audit = pd.DataFrame(alias_rows)

# ------------------------------------------------------------
# 4.3 NORMALIZE ALIASES
# ------------------------------------------------------------

alias_audit["normalized_alias"] = alias_audit["alias"].apply(normalize_text)
alias_audit["compact_alias"] = alias_audit["alias"].apply(compact_normalize)

alias_audit = alias_audit[alias_audit["normalized_alias"] != ""].copy()

# ============================================================
# REMOVE REJECTED ALIAS MAPPINGS
# ============================================================

alias_audit = alias_audit[
    ~alias_audit.apply(
        lambda row: (
            str(row["skill_id"]),
            row["normalized_alias"]
        ) in REJECTED_ALIAS_MAPPINGS,
        axis=1
    )
].copy()

print("Rejected alias mappings removed.")

print(
    "[DEBUG] Post-library processing completed in",
    round(time.perf_counter() - _debug_start, 2),
    "seconds",
    flush=True
)
# ------------------------------------------------------------
# 4.4 REMOVE DUPLICATE ALIAS RECORDS
# ------------------------------------------------------------

alias_audit = alias_audit.drop_duplicates(
    subset=["skill_id", "normalized_alias", "alias_source"]
).copy()


# ------------------------------------------------------------
# 4.5 COUNT DISTINCT CONCEPTS PER ALIAS
# ------------------------------------------------------------

alias_audit["concept_id"] = (
    alias_audit["skill_id"].astype(str).apply(resolve_concept_id)
)

alias_concept_counts = (
    alias_audit.groupby("normalized_alias")["concept_id"].nunique()
)

alias_audit["ambiguity_count"] = (
    alias_audit["normalized_alias"].map(alias_concept_counts)
)

# ------------------------------------------------------------
# 4.6 CLASSIFY ALIAS STATUS
# ------------------------------------------------------------

def classify_alias(row):

    alias = row["normalized_alias"]
    alias_type = row["alias_type"]
    word_count = len(alias.split())

    # Ambiguous aliases must not be automatically accepted.
    if row["ambiguity_count"] > 1:
        return "AMBIGUOUS"

    # Canonical names are retained unless they collide.
    if alias_type == "CANONICAL":
        return "VERIFIED_CANONICAL"

    # Generic aliases are unsafe.
    if alias in GENERIC_ALIAS_BLACKLIST:
        return "REJECT_GENERIC"

    # Context-dependent abbreviations require later validation.
    if alias in CONTEXT_DEPENDENT_ALIAS_BLACKLIST:
        return "CONTEXT_REQUIRED"

    # Very short aliases.
    if len(alias.replace(" ", "")) <= 2:
        return "CONTEXT_REQUIRED"

    return "VERIFIED_ALIAS"


alias_audit["alias_status"] = alias_audit.apply(classify_alias, axis=1)

# ------------------------------------------------------------
# 4.6A ALIAS QUALITY (SAFE / CONTEXTUAL / AMBIGUOUS / UNSAFE)
# ------------------------------------------------------------

def classify_alias_quality(row):

    alias = str(row["normalized_alias"]).strip()
    canonical = normalize_text(row["skill_name"])

    if not alias:
        return "UNSAFE"

    if row["alias_type"] == "CANONICAL":
        return "SAFE"

    if row["ambiguity_count"] > 1:
        return "CONTEXTUAL"

    if alias == canonical:
        return "SAFE"

    # Short single-word aliases need additional evidence.
    if len(alias.split()) == 1 and len(alias) <= 5:
        return "CONTEXTUAL"

    # Single-word aliases that differ substantially from the
    # canonical name need verification.
    if len(alias.split()) == 1 and alias not in canonical:
        return "CONTEXTUAL"

    return "SAFE"


alias_audit["alias_quality"] = alias_audit.apply(
    classify_alias_quality, axis=1
)

# ------------------------------------------------------------
# 4.6B DIAGNOSTIC: are the problem terms in the audit table?
# ------------------------------------------------------------

target_aliases = {"scikit learn", "pytorch", "docker"}

diagnosis = alias_audit[
    alias_audit["normalized_alias"].isin(target_aliases)
].copy()

display(
    diagnosis[
        [
            "skill_id",
            "skill_name",
            "alias",
            "normalized_alias",
            "alias_source",
            "alias_type",
            "concept_id",
            "ambiguity_count",
            "alias_status",
            "alias_quality",
        ]
    ].sort_values(["normalized_alias", "skill_name"])
)

missing = target_aliases - set(diagnosis["normalized_alias"])
if missing:
    print("WARNING: not present in alias_audit:", missing)

# ------------------------------------------------------------
# 4.7 AUTOMATIC MATCHING ALIASES
# ------------------------------------------------------------

AUTO_ALIAS_STATUSES = {"VERIFIED_CANONICAL", "VERIFIED_ALIAS"}

automatic_aliases = alias_audit[
    alias_audit["alias_status"].isin(AUTO_ALIAS_STATUSES)
].copy()

# ------------------------------------------------------------
# 4.8 TERM -> SKILL ID LOOKUP
# ------------------------------------------------------------

term_to_ids = defaultdict(set)

for _, row in automatic_aliases.iterrows():
    term_to_ids[row["normalized_alias"]].add(str(row["skill_id"]))

# ------------------------------------------------------------
# 4.9 FINAL SAFETY CHECK
# ------------------------------------------------------------

unsafe_terms = {
    term for term, ids in term_to_ids.items() if len(ids) > 1
}

if unsafe_terms:
    for term in unsafe_terms:
        term_to_ids.pop(term, None)
    print("WARNING: Removed remaining ambiguous terms:", len(unsafe_terms))

print("\nAlias audit completed.")
print("Total alias records:", len(alias_audit))
print("Automatic matching terms:", len(term_to_ids))
print("Ambiguous aliases:", (alias_audit["alias_status"] == "AMBIGUOUS").sum())
print("Generic aliases rejected:", (alias_audit["alias_status"] == "REJECT_GENERIC").sum())
print("Context-required aliases:", (alias_audit["alias_status"] == "CONTEXT_REQUIRED").sum())

for t in ["docker", "pytorch", "scikit learn"]:
    print(t, "->", term_to_ids.get(t, "NOT REGISTERED"))




# ORIGINAL NOTEBOOK CELL 5

# ============================================================
# ALIAS QUALITY LOOKUP
# ============================================================

alias_quality_lookup = {}

for (term, concept_id), group in alias_audit.groupby(
    ["normalized_alias", "concept_id"]
):

    qualities = set(group["alias_quality"])

    # Conservative priority
    if "UNSAFE" in qualities:
        quality = "UNSAFE"
    elif "AMBIGUOUS" in qualities:
        quality = "AMBIGUOUS"
    elif "CONTEXTUAL" in qualities:
        quality = "CONTEXTUAL"
    else:
        quality = "SAFE"

    alias_quality_lookup[
        (str(term), str(concept_id))
    ] = quality



# ORIGINAL NOTEBOOK CELL 6

# ============================================================
# 5. BUILD EXACT / VERIFIED ALIAS MATCHER
# ============================================================

print("\nBuilding FlashText matcher...")

keyword_processor = KeywordProcessor(
    case_sensitive=False
)

for term in term_to_ids:

    keyword_processor.add_keyword(
        term,
        term
    )


# ------------------------------------------------------------
# 5.1 COMPACT ALIAS LOOKUP
# ------------------------------------------------------------

compact_term_to_ids = defaultdict(set)

for term, skill_ids in term_to_ids.items():

    compact_term = compact_normalize(term)

    if compact_term:

        compact_term_to_ids[compact_term].update(
            skill_ids
        )


# Remove any remaining ambiguous compact terms.
compact_ambiguous_terms = {
    term
    for term, skill_ids in compact_term_to_ids.items()
    if len(skill_ids) > 1
}

for term in compact_ambiguous_terms:

    compact_term_to_ids.pop(
        term,
        None
    )


# ------------------------------------------------------------
# 5.2 BUILD LOOKUP DIAGNOSTICS
# ------------------------------------------------------------

ambiguous_alias_audit = alias_audit[
    alias_audit["alias_status"] == "AMBIGUOUS"
].copy()

rejected_alias_audit = alias_audit[
    alias_audit["alias_status"].isin({
        "REJECT_GENERIC",
        "CONTEXT_REQUIRED"
    })
].copy()


print("FlashText matcher ready.")

print(
    "Automatic terms:",
    len(term_to_ids)
)

print(
    "Compact terms:",
    len(compact_term_to_ids)
)

print(
    "Ambiguous compact terms excluded:",
    len(compact_ambiguous_terms)
)


# ------------------------------------------------------------
# 5.3 IMPORTANT ALIAS DIAGNOSTICS
# ------------------------------------------------------------

for test_term in [
    "python",
    "sql",
    "power query",
    "powerquery",
    "business intelligence",
    "source",
    "bi"
]:

    normalized = normalize_text(test_term)

    print("\nTerm:", test_term)

    print(
        "Normalized:",
        normalized
    )

    print(
        "Automatic IDs:",
        term_to_ids.get(normalized, set())
    )

    print(
        "Status:",
        (
            "REGISTERED"
            if normalized in term_to_ids
            else "NOT REGISTERED"
        )
    )



# ORIGINAL NOTEBOOK CELL 7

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


print("Section-aware extraction functions loaded.")



# ORIGINAL NOTEBOOK CELL 8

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


print("N3+ Gram candidate generator loaded.")


  




# ORIGINAL NOTEBOOK CELL 9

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


print("Candidate audit function loaded.")



# ORIGINAL NOTEBOOK CELL 10

# ============================================================
# 9. CANONICAL-NAME PRIORITY AND ALIAS SAFETY
# ============================================================


# ------------------------------------------------------------
# 9.1 CANONICAL NAME LOOKUP BY CONCEPT
# ------------------------------------------------------------

canonical_rows = alias_audit[
    alias_audit["alias_type"] == "CANONICAL"
].copy()

canonical_term_to_ids = defaultdict(set)

for _, row in canonical_rows.iterrows():

    canonical_term_to_ids[
        row["normalized_alias"]
    ].add(str(row["concept_id"]))



# ------------------------------------------------------------
# 9.2 SPECIFICITY PROTECTION
# ------------------------------------------------------------

# These aliases are too broad to map automatically
# to a more specific canonical skill.

UNSAFE_SPECIFICITY_ALIASES = {
    (
        "microsoft business intelligence",
        "business intelligence"
    )
}


def is_unsafe_specificity_alias(row):

    canonical = normalize_text(
        row["skill_name"]
    )

    alias = row["normalized_alias"]

    return (
        canonical,
        alias
    ) in UNSAFE_SPECIFICITY_ALIASES


alias_audit["specificity_conflict"] = (
    alias_audit.apply(
        is_unsafe_specificity_alias,
        axis=1
    )
)


alias_audit.loc[
    alias_audit["specificity_conflict"],
    "alias_status"
] = "CONTEXT_REQUIRED"



# ------------------------------------------------------------
# 9.3 BUILD FINAL SAFE CONCEPT LOOKUP
# ------------------------------------------------------------

term_to_ids = defaultdict(set)

# A. Register canonical names first
for term, concept_ids in canonical_term_to_ids.items():

    if len(concept_ids) == 1:
        term_to_ids[term].update(concept_ids)


# B. Register verified aliases by concept
explicit_rows = alias_audit[
    alias_audit["alias_type"] == "EXPLICIT_ALIAS"
].copy()

for term, group in explicit_rows.groupby("normalized_alias"):

    concept_ids = set(
        group["concept_id"].astype(str)
    )

    # Reject aliases representing different concepts
    if len(concept_ids) != 1:
        continue

    concept_id = next(iter(concept_ids))

    # Canonical names retain priority
    if term in canonical_term_to_ids:
        continue

    # At least one alias record must be verified
    allowed = group[
    (group["alias_status"] == "VERIFIED_ALIAS")
    & (group["alias_quality"] == "SAFE")
]

    if allowed.empty:
        continue

    # Preserve existing specificity protection
    if group["specificity_conflict"].any():
        continue

    term_to_ids[term].add(concept_id)


# ------------------------------------------------------------
# 9.4 VERIFY FINAL LOOKUP
# ------------------------------------------------------------

unsafe_terms = {
    term
    for term, ids in term_to_ids.items()
    if len(ids) > 1
}

if unsafe_terms:

    raise ValueError(
        "Unsafe terms remain in automatic lookup: "
        + str(list(unsafe_terms)[:20])
    )


print("Safe matching dictionary rebuilt.")

print(
    "Canonical terms:",
    len(canonical_term_to_ids)
)

print(
    "Final automatic terms:",
    len(term_to_ids)
)

print(
    "SQL maps to:",
    term_to_ids.get("sql", set())
)

print(
    "Business Intelligence maps to:",
    term_to_ids.get("business intelligence", set())
)

print(
    "Source maps to:",
    term_to_ids.get("source", set())
)

#
# ------------------------------------------------------------
# 9.5 REBUILD MATCHERS USING FINAL SAFE ALIASES
# ------------------------------------------------------------

# A. Rebuild FlashText
keyword_processor = KeywordProcessor(
    case_sensitive=False
)

for term in term_to_ids:

    keyword_processor.add_keyword(
        term,
        term
    )


# B. Rebuild compact alias lookup
compact_term_to_ids = defaultdict(set)

for term, skill_ids in term_to_ids.items():

    compact_term = compact_normalize(term)

    if compact_term:

        compact_term_to_ids[compact_term].update(
            skill_ids
        )


# C. Remove ambiguous compact terms
compact_ambiguous_terms = {
    term
    for term, skill_ids in compact_term_to_ids.items()
    if len(skill_ids) > 1
}

for term in compact_ambiguous_terms:

    compact_term_to_ids.pop(term, None)


print("Final FlashText and compact matchers rebuilt.")
print("Final automatic terms:", len(term_to_ids))
print("Final compact terms:", len(compact_term_to_ids))




# ORIGINAL NOTEBOOK CELL 11

# ============================================================
# 10. EXACT / ALIAS / COMPACT MATCHING
# ============================================================

OVERLAP_SUPPRESS_TERMS = {
    "bi",
    "visualization"
}


def get_skill_info(skill_id):
    
    skill_id = resolve_concept_id(skill_id)

    return skill_lookup.get(
        str(skill_id),
        {
            "skill_id": str(skill_id),
            "skill_name": "",
            "source": ""
        }
    )


# ------------------------------------------------------------
# 10.1 MATCH OVERLAP RESOLUTION
# ------------------------------------------------------------

def resolve_exact_match_overlaps(results):

    """
    Keep all detections, but identify shorter overlapping
    subphrases that should not independently count.

    Example:
        Power BI
        BI

    BI is marked as an overlapping subphrase.
    """

    output = []

    grouped = defaultdict(list)

    for result in results:

        key = (
            result.get("location", ""),
            result.get("section", ""),
            result.get("sentence", "")
        )

        grouped[key].append(result)


    for group_key, group_results in grouped.items():

        # Only standard FlashText matches have reliable
        # character spans in this implementation.

        span_results = [
            item for item in group_results
            if (
                item.get("match_start") is not None
                and item.get("match_end") is not None
            )
        ]

        # Prefer longer phrases first.
        span_results.sort(
            key=lambda x: (
                x["match_end"] - x["match_start"]
            ),
            reverse=True
        )

        for item in group_results:

            item = dict(item)

            item["overlap_status"] = "KEEP"

            item["overlap_reason"] = ""

            if (
                item.get("match_start") is None
                or item.get("match_end") is None
            ):

                output.append(item)

                continue

            matched_term = item.get(
                "matched_term",
                ""
            )

            normalized_term = normalize_text(
                matched_term
            )

            # Only suppress configured generic subphrases.
            if normalized_term not in OVERLAP_SUPPRESS_TERMS:

                output.append(item)

                continue

            for other in span_results:

                if other is item:
                    continue

                other_start = other["match_start"]
                other_end = other["match_end"]

                this_start = item["match_start"]
                this_end = item["match_end"]

                contained = (
                    other_start <= this_start
                    and other_end >= this_end
                    and (
                        other_start < this_start
                        or other_end > this_end
                    )
                )

                if contained:

                    item["overlap_status"] = "SUPPRESSED"

                    item["overlap_reason"] = (
                        "Contained within a more specific phrase"
                    )

                    break

            output.append(item)

    return output


# ------------------------------------------------------------
# 10.2 EXACT MATCHING
# ------------------------------------------------------------

def extract_exact_candidates(
    text,
    location="",
    section="OTHER"
):

    results = []

    sentences = split_sentences(text)

    for sentence_index, sentence in enumerate(sentences):

        normalized_sentence = normalize_text(
            sentence
        )

        if not normalized_sentence:
            continue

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

                        "match_start": None,

                        "match_end": None,
                        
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

            result["sentence"],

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

    return unique_results


print("Exact and alias matching functions loaded.")



# ORIGINAL NOTEBOOK CELL 12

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

            "matched_term": result.get("matched_term", ""),

            "match_type": result.get("match_type", ""),
            
            "alias_quality": quality,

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

