"""Career Compass V2.6 — span-aware overlap diagnostics.

Run from the project root: python -m tests.test_jobposting_skills
Requires a rebuilt matcher cache, pandas and openpyxl.
This test does not modify PostgreSQL or rebuild the matcher.
"""
from pathlib import Path

import pandas as pd

from extraction.matcher_db import get_matcher, cache_info
from extraction.normalization import normalize_text, compact_normalize
from extraction.n3_v2 import (get_skill_info, extract_exact_candidates,
    consolidate_exact_matches, OVERLAP_RULE_VERSION)

EXPERIMENT_VERSION = "V2_6"
OUTPUT_FILE = Path(f"AI_Localization_Skill_Diagnostics_{EXPERIMENT_VERSION}.xlsx")

# ============================================================
# 1. ORIGINAL BENCHMARK (52 expressions; keep unchanged)
# ============================================================
TEST_TERMS = [
    "Artificial Intelligence", "AI", "Machine Learning", "ML",
    "Large Language Models", "LLM", "LLMs",
    "Transformer Models", "transformer-based models",
    "Model Training", "Model Fine-Tuning", "fine-tuning", "fine-tune",
    "Model Deployment", "Natural Language Processing", "NLP",
    "Neural Machine Translation", "NMT", "Amazon Web Services", "AWS",
    "Amazon SageMaker", "SageMaker", "Amazon Bedrock", "Bedrock",
    "LangChain", "API", "APIs", "API Development", "System Integration",
    "System Integrations", "CI/CD", "Cloud-Native Architecture",
    "Translation Management Systems", "TMS", "Phrase", "Passolo",
    "Automated Post-Editing", "APE", "Quality Estimation", "QE",
    "Reference-Free Quality Estimation", "Sentence Alignment", "Fuzzy Matching",
    "COMET", "BLEURT", "BLEU", "chrF++", "Translation Edit Rate", "TER",
    "Linguistic Quality Assurance", "Multilingual Data Engineering",
    "Multilingual Data Processing",
]

# ============================================================
# 2. EXPECTED RESULTS: V2.1–V2.3 CONTROLS AND V2.4A TARGETS
# ============================================================
EXPECTED_SKILLS = {
    "Artificial Intelligence": {"Artificial Intelligence"},
    "Machine Learning": {"machine learning"},
    "Natural Language Processing": {"natural language processing"},
    "Amazon Web Services": {"Amazon Web Services"},
    "System Integration": {"ICT system integration"},
    "CI/CD": {"CI/CD"},
    "Cloud-Native Architecture": {"Cloud-Native Architecture"},
    "AWS": {"Amazon Web Services"},
    "NLP": {"natural language processing"},
    "API": {"Application Programming Interface (API)"},
    "APIs": {"Application Programming Interface (API)"},
    "Amazon SageMaker": {"AWS SageMaker"},
    "SageMaker": {"AWS SageMaker"},
    "Transformer Models": {"Transformer (Machine Learning Model)"},
    "transformer-based models": {"Transformer (Machine Learning Model)"},
    "Large Language Model": {"Large Language Modeling"},
    "Large Language Models": {"Large Language Modeling"},
    "Application Programming Interface (API)": {"Application Programming Interface (API)"},
    "Transformer (Machine Learning Model)": {"Transformer (Machine Learning Model)"},
    "Transformers (Electrical)": {"Transformers (Electrical)"},
    "Hugging Face Transformers": {"Hugging Face Transformers"},
    "ML (computer programming)": {"ML (computer programming)"},
    "Semi-Supervised Learning": {"Semi-Supervised Learning"},
    "Supervised Learning": {"Supervised Learning"},
    # Previously working programming/data controls.
    "C++": {"C++ (Programming Language)"},
    "C#": {"C# (Programming Language)"},
    "ASP.NET": {"ASP.NET"},
    "Node.js": {"Node.js"},
    "JavaScript": {"JavaScript (Programming Language)"},
    "TypeScript": {"TypeScript"},
    "Python": {"Python (computer programming)"},
    "SQL": {"SQL (Programming Language)"},
    "Power BI": {"Power BI"},
    "Power Query": {"Powerquery"},
    "Microsoft Excel": {"Microsoft Excel"},
    "Pandas": {"Pandas (Python Package)"},
    "NumPy": {"NumPy"},
}

# Validate these by stable library key as well as name. The matcher uses
# SOURCE library IDs, not PostgreSQL UUIDs.
CUSTOM_SKILLS = {
    "Model Fine-Tuning": "CC_ML_0001",
    "Model Deployment": "CC_ML_0002",
    "LangChain": "CC_AI_0001",
    "Amazon Bedrock": "CC_AI_0002",
    "API Development": "CC_SE_0001",
    "Neural Machine Translation": "CC_NLP_0001",
    ".NET": "CC_SE_0002",
}
V2_4A_SKILLS = set(CUSTOM_SKILLS) - {".NET"}
CUSTOM_ALIASES = {
    "Machine Learning Model Fine-Tuning": "Model Fine-Tuning",
    "ML Model Fine-Tuning": "Model Fine-Tuning",
    "Machine Learning Model Deployment": "Model Deployment",
    "ML Model Deployment": "Model Deployment",
    "Lang Chain": "LangChain",
    "AWS Bedrock": "Amazon Bedrock",
    "Application Programming Interface Development": "API Development",
}
EXPECTED_IDS = {term: {key} for term, key in CUSTOM_SKILLS.items()}
for alias, target in CUSTOM_ALIASES.items():
    EXPECTED_IDS[alias] = {CUSTOM_SKILLS[target]}
    EXPECTED_SKILLS[alias] = {target}
EXPECTED_SKILLS.update({name: {name} for name in CUSTOM_SKILLS})

EXPECTED_AMBIGUOUS = {"ML": {"machine learning", "ML (computer programming)"}}

# V2.4B prepares these aliases but does not implement context resolution.
# Do not expect them to be recognized by the unconditional extractor yet.
DEFERRED_CONTEXT_TERMS = ["C", "Java", "AI", "ML", "LLM", "LLMs"]
FORBIDDEN_TERM_SKILLS = {
    ".NET": {"Visual Basic", "Visual Basic .NET (Programming Language)"},
    "net income": {".NET"},
    "net profit": {".NET"},
}
EXPECTED_SKILLS.update({
    ".NET Framework": {".NET Framework"},
    ".NET Development": {".NET Development"},
})

REGRESSION_TERMS = [
    "C", "C++", "C#", ".NET", "ASP.NET", "Node.js", "Java", "JavaScript",
    "TypeScript", "Python", "SQL", "Power BI", "Power Query", "Microsoft Excel",
    "Pandas", "NumPy", "Crypto++", "Large Language Model",
    "Application Programming Interface (API)", "Transformer (Machine Learning Model)",
    "Transformers (Electrical)", "Hugging Face Transformers", "ML (computer programming)",
    "Semi-Supervised Learning", "Supervised Learning", "CI/CD", "Cloud-Native Architecture",
] + list(CUSTOM_ALIASES) + [
    # V2.4B additions. .NET, C and Java are already in the original suite.
    ".NET Framework", ".NET Development", "Visual Basic", "Visual Basic .NET",
    "net income", "net profit",
]

# ============================================================
# 3. SENTENCE TESTS: ORIGINAL V2.3 CASES + V2.4A CASES
# ============================================================
TEST_SENTENCES = [
    "AWS",
    "Experience with AWS services.",
    "Experience with AWS services such as SageMaker and Bedrock.",
    "Machine Learning",
    "Machine Learning models",
    "Hands-on experience training, fine-tuning, and deploying machine learning models.",
    "Transformer Models",
    "Transformer-based models",
    "Fine-tune transformer-based models using Hugging Face.",
    "Phrase",
    "Experience working with Translation Management Systems such as Phrase, Passolo, or similar platforms.",
    "COMET",
    "Benchmark translation performance using BLEU, chrF++, TER, COMET, and other NLP evaluation metrics.",
    "Experience developing APIs using Python.",
    "Experience with AWS and Amazon SageMaker.",
    "Hands-on experience with NLP applications.",
    "Experience working with large language models.",
    "Experience building cloud-native architecture and CI/CD pipelines.",
    "Experience developing electrical transformers.",
    "Experience with ML programming languages.",
    "Master of Laws (LLM).",
    "The patient received 5 ml of medication.",
    # V2.4A additions
    "Experience with model fine-tuning and model deployment.",
    "Develop AI applications using LangChain and Amazon Bedrock.",
    "Experience with API development using Python.",
    "Build neural machine translation systems.",
    "Experience with AWS Bedrock and machine learning model training.",
    "We walked across the exposed bedrock.",
    # V2.4B platform tests
    "Experience developing applications using .NET and C#.",
    "Experience maintaining legacy .NET Framework applications.",
    "Analyze net income and net profit.",
    "Experience developing applications using Visual Basic.",
    "Visit our website at example.net.",
    # Cross-occupation contextual safety checks (not context resolution yet)
    "Vitamin C supplements are available.",
    "The client travelled to Java for a holiday.",
    "Programming languages: C, C++, Java and Python.",
    "Build AI and LLM applications using Python.",
]

# Required subset, not exhaustive ground truth for each sentence.
EXPECTED_SENTENCE_SKILLS = {
    "AWS": {"Amazon Web Services"},
    "Experience with AWS services.": {"Amazon Web Services"},
    "Experience with AWS services such as SageMaker and Bedrock.": {"Amazon Web Services", "AWS SageMaker"},
    "Machine Learning": {"machine learning"},
    "Machine Learning models": {"machine learning"},
    "Transformer Models": {"Transformer (Machine Learning Model)"},
    "Transformer-based models": {"Transformer (Machine Learning Model)"},
    "Fine-tune transformer-based models using Hugging Face.": {"Transformer (Machine Learning Model)"},
    "Experience developing APIs using Python.": {"Application Programming Interface (API)"},
    "Experience with AWS and Amazon SageMaker.": {"Amazon Web Services", "AWS SageMaker"},
    "Hands-on experience with NLP applications.": {"natural language processing"},
    "Experience working with large language models.": {"Large Language Modeling"},
    "Experience building cloud-native architecture and CI/CD pipelines.": {"Cloud-Native Architecture", "CI/CD"},
    "Experience with model fine-tuning and model deployment.": {"Model Fine-Tuning", "Model Deployment"},
    "Develop AI applications using LangChain and Amazon Bedrock.": {"LangChain", "Amazon Bedrock"},
    "Experience with API development using Python.": {"API Development", "Python (computer programming)"},
    "Build neural machine translation systems.": {"Neural Machine Translation"},
    "Experience with AWS Bedrock and machine learning model training.": {"Amazon Bedrock", "Machine Learning Model Training"},
    "Experience developing applications using .NET and C#.": {".NET", "C# (Programming Language)"},
    "Experience maintaining legacy .NET Framework applications.": {".NET Framework"},
    # The other contextual candidates are intentionally deferred in V2.4B.
    "Programming languages: C, C++, Java and Python.": {"C++ (Programming Language)", "Python (computer programming)"},
    "Build AI and LLM applications using Python.": {"Python (computer programming)"},
}

FORBIDDEN_SENTENCE_SKILLS = {
    "Experience developing electrical transformers.": {"Transformer (Machine Learning Model)"},
    "Experience with ML programming languages.": {"machine learning"},
    "Master of Laws (LLM).": {"Large Language Modeling", "Large Language Model", "Large Language Models"},
    "The patient received 5 ml of medication.": {"machine learning", "ML (computer programming)"},
    "We walked across the exposed bedrock.": {"Amazon Bedrock"},
    "Experience developing applications using .NET and C#.": {"Visual Basic", "Visual Basic .NET (Programming Language)"},
    "Analyze net income and net profit.": {".NET"},
    "Experience developing applications using Visual Basic.": {".NET"},
    "Visit our website at example.net.": {".NET"},
    "Vitamin C supplements are available.": {"C (Programming Language)"},
    "The client travelled to Java for a holiday.": {"Java (Programming Language)", "Java (computer programming)"},
}

# ============================================================
# 4. HELPERS
# ============================================================
def join_values(values):
    return " | ".join(sorted({str(value) for value in values if value is not None}))


def comparable_names(names):
    return {name.strip().casefold() for name in names}


def get_skill_name_set(skill_ids):
    names = set()
    for skill_id in skill_ids:
        info = get_skill_info(skill_id) or {}
        names.add(info.get("skill_name") or str(skill_id))
    return names


def get_accepted_candidates(text, location):
    return [item for item in extract_exact_candidates(text, location=location, section="OTHER")
            if item.get("overlap_status") != "SUPPRESSED"]


# ============================================================
# 5. TERM DIAGNOSTIC
# ============================================================
def diagnose_term(term, state):
    normalized = normalize_text(term)
    compact = compact_normalize(term)
    canonical_ids = set(state.canonical_term_to_ids.get(normalized, set()))
    exact_ids = set(state.term_to_ids.get(normalized, set()))
    compact_ids = set(state.compact_term_to_ids.get(compact, set()))
    ambiguous_ids = set(state.ambiguous_lookup.get(normalized, []))
    indexed_ids = canonical_ids | exact_ids | compact_ids
    is_ambiguous = normalized in state.ambiguous_lookup

    accepted = get_accepted_candidates(term, "Diagnostic")
    extracted_ids = {item["skill_id"] for item in accepted}
    extracted_names = {item["skill_name"] for item in accepted}
    matched_terms = {item["matched_term"] for item in accepted}
    ambiguous_names = get_skill_name_set(ambiguous_ids)
    matching_ids = indexed_ids & extracted_ids
    extra_ids = extracted_ids - indexed_ids

    # A full-term index match is not necessarily semantically correct.
    if is_ambiguous:
        if matching_ids:
            status = "AMBIGUOUS_WITH_RESOLVED_MATCH"
        elif extracted_ids:
            status = "AMBIGUOUS_WITH_EXTRACTION"
        else:
            status = "AMBIGUOUS"
    elif matching_ids:
        status = "MATCH_WITH_EXTRA_SKILLS" if extra_ids else "FULL_TERM_MATCH"
    elif extracted_ids:
        status = "PARTIAL_MATCH_ONLY"
    elif indexed_ids:
        status = "INDEXED_BUT_NOT_EXTRACTED"
    else:
        status = "NOT_IN_LOOKUP"

    # Preserve the exact legacy classification for cross-version comparison.
    if extracted_names:
        legacy_status = "EXTRACTED"
    elif exact_ids or compact_ids:
        legacy_status = "INDEXED_BUT_NOT_EXTRACTED"
    elif ambiguous_ids:
        legacy_status = "AMBIGUOUS"
    elif canonical_ids:
        legacy_status = "CANONICAL_NOT_EXTRACTED"
    else:
        legacy_status = "NOT_IN_LOOKUP"

    expected = EXPECTED_SKILLS.get(term, set())
    expected_ids = EXPECTED_IDS.get(term, set())
    expected_ambiguous = EXPECTED_AMBIGUOUS.get(term, set())
    actual_names = comparable_names(extracted_names)
    expected_names = comparable_names(expected)
    missing = {name for name in expected if name.casefold() not in actual_names}
    missing_ids = expected_ids - extracted_ids
    unexpected_names = {name for name in extracted_names if name.casefold() not in expected_names} if expected else set()

    forbidden = FORBIDDEN_TERM_SKILLS.get(term, set())
    false_positives = {name for name in forbidden if name.casefold() in actual_names}
    if false_positives:
        validation = "FAIL_FORBIDDEN_SKILL"
    elif expected_ambiguous:
        validation = "PASS" if (is_ambiguous and not extracted_ids and
            comparable_names(ambiguous_names) == comparable_names(expected_ambiguous)) else "FAIL_AMBIGUITY"
    elif expected:
        if is_ambiguous:
            validation = "FAIL_UNEXPECTED_AMBIGUITY"
        elif missing or missing_ids:
            validation = "FAIL_MISSING_EXPECTED_SKILL"
        elif unexpected_names or (expected_ids and extracted_ids - expected_ids):
            validation = "PASS_WITH_EXTRA_SKILLS"
        else:
            validation = "PASS"
    elif forbidden:
        validation = "PASS"
    else:
        validation = "NOT_EVALUATED"

    return {
        "input_term": term, "normalized_term": normalized, "compact_term": compact,
        "canonical_match": join_values(get_skill_name_set(canonical_ids)),
        "exact_match": join_values(get_skill_name_set(exact_ids)),
        "compact_match": join_values(get_skill_name_set(compact_ids)),
        "ambiguous_match": join_values(ambiguous_names),
        "expected_skill": join_values(expected),
        "expected_ambiguous": join_values(expected_ambiguous),
        "actual_extraction": join_values(extracted_names),
        "matched_terms": join_values(matched_terms),
        "extra_index_skills": join_values(get_skill_name_set(extra_ids)),
        "status": status, "validation": validation, "legacy_status": legacy_status,
        "expected_library_ids": join_values(expected_ids),
        "actual_library_ids": join_values(extracted_ids),
        "missing_expected_skills": join_values(missing),
        "missing_expected_ids": join_values(missing_ids),
        "unexpected_skills": join_values(unexpected_names),
        "forbidden_skills": join_values(forbidden),
        "known_false_positives": join_values(false_positives),
    }


# ============================================================
# 6. SENTENCE DIAGNOSTIC
# ============================================================
def diagnose_sentence(sentence):
    accepted = get_accepted_candidates(sentence, "Sentence Test")
    extracted_ids = {item["skill_id"] for item in accepted}
    extracted_names = {item["skill_name"] for item in accepted}
    expected = EXPECTED_SENTENCE_SKILLS.get(sentence, set())
    forbidden = FORBIDDEN_SENTENCE_SKILLS.get(sentence, set())
    actual_names = comparable_names(extracted_names)
    missing = {name for name in expected if name.casefold() not in actual_names}
    false_positives = {name for name in forbidden if name.casefold() in actual_names}
    required_ids = {CUSTOM_SKILLS[name] for name in expected if name in CUSTOM_SKILLS}
    missing_ids = required_ids - extracted_ids
    if missing or false_positives or missing_ids:
        validation = "FAIL"
    elif expected or forbidden:
        validation = "PASS"
    else:
        validation = "NOT_EVALUATED"
    return {
        "sentence": sentence,
        "expected_skills": join_values(expected), "forbidden_skills": join_values(forbidden),
        "extracted_skills": join_values(extracted_names),
        "matched_terms": join_values(item["matched_term"] for item in accepted),
        "missing_expected_skills": join_values(missing),
        "known_false_positives": join_values(false_positives),
        "skill_count": len(extracted_ids), "validation": validation,
        "actual_library_ids": join_values(extracted_ids),
        "missing_expected_ids": join_values(missing_ids),
    }


# ============================================================
# V2.6: strict containment and independent occurrence controls.
# Required/forbidden sets are targeted, not exhaustive ground truth.
# min_occurrences tests accepted evidence positions, not skill count.
# ============================================================
OVERLAP_TESTS = [
    ("Semi-Supervised Learning", {"Semi-Supervised Learning"}, {"Supervised Learning"}, {}),
    ("Semi-Supervised Learning and Supervised Learning", {"Semi-Supervised Learning", "Supervised Learning"}, set(), {}),
    ("Semi-Supervised Learning, Supervised Learning", {"Semi-Supervised Learning", "Supervised Learning"}, set(), {}),
    ("Supervised Learning. Supervised Learning.", {"Supervised Learning"}, set(), {"Supervised Learning": 2}),
    ("Supervised Learning and Supervised Learning", {"Supervised Learning"}, set(), {"Supervised Learning": 2}),
    ("Amazon Web Services", {"Amazon Web Services"}, {"web services"}, {}),
    ("Amazon Web Services and web services", {"Amazon Web Services", "web services"}, set(), {}),
    ("API Development", {"API Development"}, {"Application Programming Interface (API)"}, {}),
    ("API Development and APIs", {"API Development", "Application Programming Interface (API)"}, set(), {}),
    ("Application Programming Interface Development", {"API Development"}, {"Programming (Music)", "Application Programming Interface (API)"}, {}),
    (".NET Framework", {".NET Framework"}, {".NET"}, {}),
    (".NET Framework and .NET", {".NET Framework", ".NET"}, set(), {}),
    (".NET Framework, .NET", {".NET Framework", ".NET"}, set(), {}),
    ("AWS Bedrock", {"Amazon Bedrock"}, {"Amazon Web Services"}, {}),
    ("AWS Bedrock and AWS", {"Amazon Bedrock", "Amazon Web Services"}, set(), {}),
    ("Large Language Model", {"Large Language Modeling"}, {"Language Model"}, {}),
    ("Neural Machine Translation", {"Neural Machine Translation"}, {"machine translation"}, {}),
    # Cross-occupation independent-mention controls using known skills.
    ("Net Income and Microsoft Excel", {"Net Income", "Microsoft Excel"}, {".NET"}, {}),
    ("Power BI, SQL, Power Query", {"Power BI", "SQL (Programming Language)", "Powerquery"}, set(), {}),
    # Compact format variation: previously indexed via compact normalization.
    ("PowerBI and Power BI", {"Power BI"}, set(), {"Power BI": 2}),
]


def diagnose_overlaps():
    rows, audit = [], []
    for text, required, forbidden, min_occurrences in OVERLAP_TESTS:
        detections = extract_exact_candidates(text, location="Overlap Test", section="OTHER")
        accepted = [item for item in detections if item.get("overlap_status") != "SUPPRESSED"]
        suppressed = [item for item in detections if item.get("overlap_status") == "SUPPRESSED"]
        actual = {item["skill_name"] for item in accepted}
        names = comparable_names(actual)
        missing = {name for name in required if name.casefold() not in names}
        unwanted = {name for name in forbidden if name.casefold() in names}
        counts = {}
        for name in min_occurrences:
            spans = {(item.get("sentence_index"), item.get("match_start"), item.get("match_end"))
                     for item in accepted if item["skill_name"].casefold() == name.casefold()
                     and item.get("span_coordinate") == "NORMALIZED_SENTENCE"
                     and item.get("match_start") is not None}
            counts[name] = len(spans)
        bad_counts = {name for name, minimum in min_occurrences.items() if counts[name] < minimum}
        # Consolidation must preserve all accepted skills; no suppressed-only skill may leak in.
        consolidated = consolidate_exact_matches(detections)
        consolidation_ok = {str(i["skill_id"]) for i in consolidated} == {str(i["skill_id"]) for i in accepted}
        evidence_ok = all(any(item["skill_name"].casefold() == name.casefold()
                              and item["evidence_count"] >= minimum for item in consolidated)
                          for name, minimum in min_occurrences.items())
        rows.append({"text": text, "required_skills": join_values(required),
                     "forbidden_skills": join_values(forbidden), "actual_skills": join_values(actual),
                     "suppressed_skills": join_values(i["skill_name"] for i in suppressed),
                     "missing_skills": join_values(missing), "forbidden_detected": join_values(unwanted),
                     "occurrence_counts": join_values(f"{name}: {counts[name]}/{minimum}" for name, minimum in min_occurrences.items()),
                     "unaligned_candidates": sum(i.get("span_coordinate") == "UNALIGNED" for i in detections),
                     "consolidation_ok": consolidation_ok, "evidence_ok": evidence_ok,
                     "validation": "FAIL" if missing or unwanted or bad_counts or not consolidation_ok or not evidence_ok else "PASS"})
        for item in detections:
            audit.append({"test_text": text, **item})
    return pd.DataFrame(rows), pd.DataFrame(audit)


# ============================================================
# 7. RUN AND EXPORT
# ============================================================
def count_summary(df, column):
    return df[column].value_counts().rename_axis(column).reset_index(name="count")


def main():
    assert len(TEST_TERMS) == len(set(TEST_TERMS)) == 52
    assert len(CUSTOM_SKILLS) == 7 and len(CUSTOM_ALIASES) == 7
    assert len(REGRESSION_TERMS) == len(set(REGRESSION_TERMS))
    assert len(TEST_SENTENCES) == len(set(TEST_SENTENCES))
    state = get_matcher()
    print("=" * 100)
    print("MATCHER INFORMATION")
    metadata = {
        "Experiment": EXPERIMENT_VERSION,
        "Overlap rule version": OVERLAP_RULE_VERSION,
        "Matcher rule version": state.rule_version,
        "Cache built at": state.built_at,
        "Cache path": cache_info()["path"],
        "Skills": state.skill_count,
        "Aliases": state.alias_count,
        "Canonical terms": len(state.canonical_term_to_ids),
        "Registered terms": len(state.term_to_ids),
        "Compact terms": len(state.compact_term_to_ids),
        "Ambiguous terms": len(state.ambiguous_lookup),
    }
    for key, value in metadata.items():
        print(f"{key}: {value}")

    diagnostic_df = pd.DataFrame([diagnose_term(term, state) for term in TEST_TERMS])
    regression_df = pd.DataFrame([diagnose_term(term, state) for term in REGRESSION_TERMS])
    sentence_test_df = pd.DataFrame([diagnose_sentence(sentence) for sentence in TEST_SENTENCES])

    overlap_df, overlap_audit_df = diagnose_overlaps()

    # Explicit V2.4A acceptance report: all six skills and all seven aliases.
    extension_df = pd.concat([
        diagnostic_df[diagnostic_df.input_term.isin(V2_4A_SKILLS)],
        regression_df[regression_df.input_term.isin(CUSTOM_ALIASES)],
    ], ignore_index=True)
    extension_df.insert(1, "test_type", extension_df.input_term.map(
        lambda term: "NEW_CANONICAL" if term in CUSTOM_SKILLS else "NEW_ALIAS"))
    assert len(extension_df) == 13

    # V2.4B acceptance: new platform ID plus continued conservative handling
    # of six contextual expressions. This checks runtime safety only; it
    # cannot verify that a deferred alias exists in PostgreSQL.
    platform_df = regression_df[regression_df.input_term.isin([
        ".NET", ".NET Framework", ".NET Development", "net income", "net profit"
    ])].copy()
    deferred_df = pd.concat([diagnostic_df, regression_df], ignore_index=True)
    deferred_df = deferred_df[deferred_df.input_term.isin(DEFERRED_CONTEXT_TERMS)].copy()
    assert len(deferred_df) == len(DEFERRED_CONTEXT_TERMS)
    deferred_df["validation"] = [
        ("PASS_DEFERRED" if not row.actual_library_ids and not row.exact_match
         and not row.compact_match and (row.input_term != "ML" or row.validation == "PASS")
         else "FAIL_CONTEXTUAL_SAFETY")
        for row in deferred_df.itertuples(index=False)
    ]
    platform_df.insert(1, "test_type", "PLATFORM_OR_NEGATIVE_CONTROL")
    deferred_df.insert(1, "test_type", "DEFERRED_CONTEXT_SAFETY")
    v24b_df = pd.concat([platform_df, deferred_df], ignore_index=True)
    assert len(v24b_df) == 11

    summary_df = count_summary(diagnostic_df, "status")
    summary_df["percentage"] = (summary_df["count"] / len(diagnostic_df) * 100).round(2)
    legacy_summary_df = count_summary(diagnostic_df, "legacy_status")
    validation_summary_df = count_summary(diagnostic_df, "validation")
    unresolved_df = diagnostic_df[~diagnostic_df.status.isin(["FULL_TERM_MATCH", "MATCH_WITH_EXTRA_SKILLS"])].copy()

    # Include failures from all three test suites, not only the original terms.
    failed_frames = []
    for suite, frame in [("Term", diagnostic_df), ("Regression", regression_df), ("Sentence", sentence_test_df), ("Deferred Context", deferred_df), ("Overlap", overlap_df)]:
        failures = frame[frame.validation.str.startswith("FAIL")].copy()
        failures.insert(0, "test_suite", suite)
        failed_frames.append(failures)
    failed_validation_df = pd.concat(failed_frames, ignore_index=True, sort=False)

    for title, frame, cols in [
        ("TERM-LEVEL DIAGNOSTIC", diagnostic_df, ["input_term", "actual_extraction", "status", "validation"]),
        ("REGRESSION TEST RESULTS", regression_df, ["input_term", "normalized_term", "actual_extraction", "status", "validation"]),
        ("SENTENCE-LEVEL RESULTS", sentence_test_df, ["sentence", "extracted_skills", "validation"]),
        ("V2.4A EXTENSION ACCEPTANCE", extension_df, ["input_term", "expected_library_ids", "actual_extraction", "validation"]),
        ("V2.4B FUNDAMENTAL SKILL AND SAFETY CHECKS", v24b_df, ["input_term", "actual_extraction", "status", "validation"]),
        ("V2.6 OVERLAP ACCEPTANCE", overlap_df, ["text", "actual_skills", "suppressed_skills", "unaligned_candidates", "validation"]),
        ("DIAGNOSTIC SUMMARY", summary_df, None),
        ("LEGACY SUMMARY - BASELINE COMPARISON", legacy_summary_df, None),
        ("EXPECTED SKILL VALIDATION", validation_summary_df, None),
    ]:
        print("\n" + "=" * 100)
        print(title)
        print((frame[cols] if cols else frame).to_string(index=False))

    with pd.ExcelWriter(OUTPUT_FILE, engine="openpyxl") as writer:
        for sheet, frame in [
            ("Term Diagnostics", diagnostic_df),
            ("Regression Tests", regression_df),
            ("Sentence Diagnostics", sentence_test_df),
            ("Summary", summary_df),
            ("Legacy Summary", legacy_summary_df),
            ("Validation Summary", validation_summary_df),
            ("Unresolved Terms", unresolved_df),
            ("Failed Validation", failed_validation_df),
            ("V2_4A Extension", extension_df),
            ("V2_4B Checks", v24b_df),
            ("V2_6 Overlap Checks", overlap_df),
            ("V2_6 Candidate Audit", overlap_audit_df),
            ("Matcher Information", pd.DataFrame(list(metadata.items()), columns=["metric", "value"])),
        ]:
            frame.to_excel(writer, sheet_name=sheet, index=False)
            ws = writer.sheets[sheet]
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for column in ws.columns:
                width = max(len(str(cell.value or "")) for cell in column)
                ws.column_dimensions[column[0].column_letter].width = min(75, max(14, width + 2))

    print("\n" + "=" * 100)
    print("TESTING COMPLETED")
    print("Original diagnostic terms:", len(diagnostic_df))
    print("Regression terms:", len(regression_df))
    print("Sentence tests:", len(sentence_test_df))
    print("V2.4A extension passed (including extra skills):", int(extension_df.validation.str.startswith("PASS").sum()), "/ 13")
    print("V2.4A clean passes:", int(extension_df.validation.eq("PASS").sum()), "/ 13")
    print("V2.4B platform/control checks passed:", int(platform_df.validation.str.startswith("PASS").sum()), "/", len(platform_df))
    print("Contextual terms safely deferred:", int(deferred_df.validation.eq("PASS_DEFERRED").sum()), "/", len(deferred_df))
    print("V2.6 overlap checks passed:", int(overlap_df.validation.eq("PASS").sum()), "/", len(overlap_df))
    print("Failed expected-result validations across suites:", len(failed_validation_df))
    print("Results exported to:", OUTPUT_FILE.resolve())
    print("Note: NOT_EVALUATED is not a pass. PASS_WITH_EXTRA_SKILLS requires review.")
    print("PASS_DEFERRED means no unconditional extraction, not successful skill recovery.")
    print("Deferred alias database presence must be verified separately in PostgreSQL.")
    print("These are core-extractor diagnostics, not full job-pipeline recall or precision.")


if __name__ == "__main__":
    main()
