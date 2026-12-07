"""V2.5 pilot: reviewed contextual policies, no model or SQL at runtime.

Rules are declarative evidence patterns, not calibrated probabilities. Unknown
aliases are audit-only. Patterns are evaluated on bounded normalized context;
raw capitalization is checked only after verifying the raw/normalized span.
"""
from __future__ import annotations
import re
from .normalization import normalize_text

CONTEXT_RULE_VERSION = "v2.5-context-1"
WINDOW_WORDS = 12
MAX_CONTEXT_TOKENS = 8
# Each entry: exact reviewed target label(s), raw case pattern, positive and
# negative context regexes. Only candidates actually present in DB can win.
# All patterns below apply to normalized text except the raw_case expression.
CODING = (r"\b(?:programming languages?|programming in|software (?:development|engineering|developer)|embedded (?:software|systems)|coding|source code|python|cplusplus|csharp|javascript|typescript|spring boot|jvm|compiler|microcontrollers?)\b",)
AI_CONTEXT = (r"\b(?:ai (?:applications?|agents?|models?|systems?|tools?|solutions?|engineering|development)|artificial intelligence|generative ai|machine learning|deep learning|neural networks?|llms? (?:applications?|models?|agents?|inference)|pytorch|tensorflow|langchain|model training|computer vision)\b",)
LLM_CONTEXT = (r"\b(?:llms? (?:applications?|agents?|models?|inference|evaluation|training|fine tuning|deployment|integration)|large language models?|language modeling|generative ai|rag|retrieval augmented generation|prompt engineering|transformers?|langchain|pytorch|text generation|tokens?|ai (?:applications?|agents?|models?))\b",)
ML_CONTEXT = (r"\b(?:ml (?:models?|algorithms?|pipelines?|training|inference|engineering)|machine learning|deep learning|data science|model (?:training|evaluation|deployment)|pytorch|tensorflow|scikit learn|predictive modeling|neural networks?)\b",)
ML_LANGUAGE = (r"\b(?:standard ml|ocaml|functional programming|ml programming languages?|ml compiler|sml)\b",)
MUSIC = (r"\b(?:music production|music programming|midi|synthesizers?|drum machines?|audio production|digital audio workstations?|ableton|logic pro|sound design|electronic music|beat making)\b",)
LEGAL = (r"\b(?:master of laws|law degree|llm degree|llm program(?:me)?|legal studies|law school|law graduate)\b",)
MEASUREMENT = (r"\b\d+(?:\s+\d+)?\s+ml\b", r"\b(?:milliliters?|millilitres?|dosage|medication|syringe)\b")
POLICIES = {
    "c": [dict(targets=("C (Programming Language)",), raw_case=r"C", positive=CODING,
               negative=(r"\b(?:vitamin c|class c|grade c|drive c|degrees? c|temperature)\b", r"\b\d+\s+c\b"))],
    "java": [dict(targets=("Java (Programming Language)", "Java (computer programming)"), raw_case=r"(?i:java)", positive=CODING,
                  negative=(r"\b(?:island of java|java island|(?:travel(?:led|ed|ing)?|trip|holiday|vacation|visit(?:ed|ing)?) (?:to |in )?java|java coffee|cup of java)\b",))],
    "ai": [dict(targets=("Artificial Intelligence",), raw_case=r"AI", positive=AI_CONTEXT, negative=(r"\b(?:artificial insemination|avian influenza|aortic insufficiency)\b",))],
    "ml": [dict(targets=("machine learning",), raw_case=r"ML", positive=ML_CONTEXT, negative=MEASUREMENT),
           dict(targets=("ML (computer programming)",), raw_case=r"ML", positive=ML_LANGUAGE, negative=MEASUREMENT)],
    "llm": [dict(targets=("Large Language Modeling",), raw_case=r"LLM", positive=LLM_CONTEXT, negative=LEGAL)],
    "llms": [dict(targets=("Large Language Modeling",), raw_case=r"LLM[sS]", positive=LLM_CONTEXT, negative=LEGAL)],
    "programming": [dict(targets=("Programming (Music)",), raw_case=r"(?i:programming)", positive=MUSIC, negative=CODING)],
}


def policy_for(term, name):
    return next((p for p in POLICIES.get(term, [])
                 if name.casefold() in {n.casefold() for n in p["targets"]}), None)


def iter_context_spans(normalized, lookup):
    """Find overlapping exact token spans; no compact or fuzzy expansion."""
    words = list(re.finditer(r"\S+", normalized))
    for i, word in enumerate(words):
        for j in range(i, min(len(words), i + MAX_CONTEXT_TOKENS)):
            start, end = word.start(), words[j].end()
            term = normalized[start:end]
            if term in lookup:
                yield term, start, end


def raw_occurrence(sentence, normalized, term, start, end):
    """Conservative raw alignment; fail closed on punctuation ambiguity."""
    # Pilot policies use single words; multiword matching supports whitespace
    # and punctuation only when the normalization equality checks succeed.
    pattern = r"(?<!\w)" + r"[^\w]+".join(re.escape(w) for w in term.split()) + r"(?!\w)"
    matches = []
    for m in re.finditer(pattern, sentence, flags=re.IGNORECASE):
        if normalize_text(m.group()) != term:
            continue
        left = normalize_text(sentence[:m.start()]) or ""
        right = normalize_text(sentence[m.end():]) or ""
        reconstructed = " ".join(x for x in (left, term, right) if x)
        if reconstructed == normalized and (len(left) + bool(left)) == start and start + len(term) == end:
            matches.append(m)
    return matches[0] if len(matches) == 1 else None


def evaluate_context(sentence, normalized, term, start, end, ids, state, safe_matches):
    """Return per-candidate decision; never pick by order or popularity."""
    ids = sorted(set(ids))
    raw = raw_occurrence(sentence, normalized, term, start, end) if term in POLICIES else None
    left = normalized[:start].split()[-WINDOW_WORDS:]
    right = normalized[end:].split()[:WINDOW_WORDS]
    window = " ".join(left + [term] + right)
    rows = []
    for sid in ids:
        name = state.skill_lookup[sid]["skill_name"]
        policy = policy_for(term, name)
        row = {"skill_id": sid, "skill_name": name, "matched_term": term,
               "match_start": start, "match_end": end, "raw_surface": raw.group() if raw else "",
               "context_window": window, "positive_evidence": "", "negative_evidence": "",
               "context_decision": "UNRESOLVED", "context_reason": "NO_REVIEWED_POLICY"}
        if policy is None:
            rows.append(row); continue
        if raw is None:
            row["context_reason"] = "RAW_SPAN_UNVERIFIED"
            rows.append(row); continue
        if not re.fullmatch(policy["raw_case"], raw.group()):
            row.update(context_decision="REJECTED", context_reason="RAW_CASE_MISMATCH")
            rows.append(row); continue
        positive = [m.group() for p in policy["positive"] for m in [re.search(p, window)] if m]
        negative = [m.group() for p in policy["negative"] for m in [re.search(p, window)] if m]
        # Explicit full name (alias), supported by a separate safe match of
        # the same DB concept immediately before the opening parenthesis.
        expanded = (sentence[:raw.start()].rstrip().endswith("(") and
                    sentence[raw.end():].lstrip().startswith(")") and
                    any(i.get("skill_id") == sid and i.get("alias_quality") == "SAFE"
                        and i.get("match_end") == start - 1
                        and i.get("match_start") is not None
                        and len(normalized[i["match_start"]:i["match_end"]].split()) >= 2
                        for i in safe_matches))
        row.update(positive_evidence=" | ".join(positive), negative_evidence=" | ".join(negative))
        if negative:
            row.update(context_decision="REJECTED", context_reason="NEGATIVE_CONTEXT")
        elif expanded or positive:
            row.update(context_decision="SUPPORTED", context_reason="EXPLICIT_EXPANSION" if expanded else "LOCAL_CONTEXT")
        else:
            row["context_reason"] = "INSUFFICIENT_CONTEXT"
        rows.append(row)
    winners = [r for r in rows if r["context_decision"] == "SUPPORTED"]
    # An unreviewed competing concept must not silently lose to a reviewed one.
    unknown = any(r["context_reason"] == "NO_REVIEWED_POLICY" for r in rows)
    if len(winners) == 1 and not unknown:
        winners[0]["context_decision"] = "ACCEPTED"
    else:
        for r in winners:
            r.update(context_decision="UNRESOLVED", context_reason="COMPETING_OR_UNREVIEWED_CONCEPTS")
    return rows
