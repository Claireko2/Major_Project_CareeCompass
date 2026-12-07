"""Shared N3 V2 text normalization. No database or library loading here.

Keep this module synchronized with the offline index builder.
"""
import re
import pandas as pd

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
    (re.compile(pattern, flags=re.IGNORECASE), replacement)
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

    Examples:
        C++          -> cplusplus
        C#           -> csharp
        .NET         -> dotnet
        Node.js      -> nodejs
        Power Query  -> power query
        PowerQuery   -> powerquery
        A/B Testing  -> a b testing
    """

    if text is None:
        return ""

    if pd.isna(text):
        return ""

    text = str(text).lower().strip()

    for pattern, replacement in COMPILED_TECHNICAL_NORMALIZATION:
        text = pattern.sub(replacement, text)

    text = PUNCTUATION_PATTERN.sub(" ", text)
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


