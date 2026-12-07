import os
from pathlib import Path

import pandas as pd

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


# ============================================================
# 1. CONFIGURATION
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

load_dotenv(PROJECT_ROOT / ".env")

DATABASE_URL = os.environ.get("DATABASE_URL")

TARGET_DATABASE = "career_compass_repair_test"

REVIEW_FOLDER = PROJECT_ROOT / "data" / "reviews"

SEMANTIC_CSV = (
    REVIEW_FOLDER
    / "N3_Shared_Alias_Details_semantic_review.csv"
)

CONCEPT_CSV = (
    REVIEW_FOLDER
    / "PostgreSQL_Concept_Group_Repair.csv"
)

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is missing.")


# ============================================================
# 2. CONNECT TO TEST DATABASE
# ============================================================

url = make_url(DATABASE_URL).set(
    drivername="postgresql+psycopg",
    database=TARGET_DATABASE
)

engine = create_engine(url)

print(
    "Connection URL:",
    url.render_as_string(hide_password=True)
)


# ============================================================
# 3. LOAD CSV FILES
# ============================================================

def load_csv(path, required_columns):

    if not path.is_file():
        raise FileNotFoundError(path)

    df = pd.read_csv(
        path,
        dtype=str,
        keep_default_na=False,
        encoding="utf-8-sig"
    )

    df.columns = [
        col.strip().lower().replace(" ", "_")
        for col in df.columns
    ]

    missing = required_columns - set(df.columns)

    if missing:
        raise ValueError(
            f"{path.name}: Missing columns {missing}"
        )

    if df.empty:
        raise ValueError(f"Empty CSV: {path.name}")

    if not df.columns.is_unique:
        raise ValueError(f"Duplicate columns: {path.name}")

    df["csv_row"] = df.index + 2

    print(f"\nLoaded: {path.name}")
    print("Records:", len(df))

    return df


semantic_df = load_csv(
    SEMANTIC_CSV,
    {
        "skill_id",
        "skill_name",
        "normalized_alias",
        "group",
        "action"
    }
)

concept_df = load_csv(
    CONCEPT_CSV,
    {
        "db_skill_id",
        "library_key",
        "skill_name",
        "original_concept_id",
        "proposed_group",
        "decision"
    }
)


# ============================================================
# 4. VALIDATE DECISIONS
# ============================================================

semantic_df["action"] = (
    semantic_df["action"].str.strip().str.upper()
)

semantic_df["group"] = (
    semantic_df["group"].str.strip()
)

concept_df["decision"] = (
    concept_df["decision"].str.strip().str.upper()
)

concept_df["proposed_group"] = (
    concept_df["proposed_group"].str.strip()
)

if not semantic_df["action"].isin(
    ["KEEP", "REMOVE"]
).all():
    raise ValueError("Invalid alias review actions.")

if not concept_df["decision"].isin(
    ["KEEP", "SPLIT", "REGROUP", "REVIEW"]
).all():
    raise ValueError("Invalid concept repair decisions.")

if concept_df["db_skill_id"].duplicated().any():
    raise ValueError("Duplicate PostgreSQL skill IDs.")


# ============================================================
# 5. CREATE AND IMPORT STAGING TABLES
# ============================================================

with engine.begin() as conn:

    database = conn.execute(
        text("SELECT current_database()")
    ).scalar_one()

    print("\nConnected database:", database)

    if database != TARGET_DATABASE:
        raise RuntimeError("Wrong database connection.")

    # Verify that the original skill tables exist.
    required_tables = [
        "skills",
        "skill_aliases",
        "skill_concepts",
        "skill_concept_reviews",
        "skill_source_mappings",
        "skill_library_memberships",
        "skill_library_versions",
        "resume_skills",
        "resume_skill_evidence",
        "job_skills",
        "skill_match_details"
    ]

    for table in required_tables:

        exists = conn.execute(
            text("""
                SELECT to_regclass(:table_name)
                IS NOT NULL
            """),
            {"table_name": f"public.{table}"}
        ).scalar_one()

        if not exists:
            raise RuntimeError(
                f"Missing original table: public.{table}"
            )

        print(f"Verified: public.{table}")

    # Create staging schema.
    conn.execute(text("""
        CREATE SCHEMA IF NOT EXISTS staging
    """))

    print("\nStaging schema created.")

    # Import both review tables.
    for table_name, df in [
        ("semantic_review", semantic_df),
        ("concept_group_repair", concept_df)
    ]:

        df.to_sql(
            name=table_name,
            con=conn,
            schema="staging",
            if_exists="replace",
            index=False,
            chunksize=500,
            method="multi"
        )

        count = conn.execute(
            text(f"""
                SELECT COUNT(*)
                FROM staging.{table_name}
            """)
        ).scalar_one()

        if count != len(df):
            raise RuntimeError(
                f"{table_name}: Row count mismatch."
            )

        print(f"Imported staging.{table_name}: {count}")


# ============================================================
# 6. VERIFY COMMITTED TABLES
# ============================================================

with engine.connect() as conn:

    result = conn.execute(text("""
        SELECT
            table_schema,
            table_name
        FROM information_schema.tables
        WHERE table_schema = 'staging'
        ORDER BY table_name
    """))

    print("\nVerified staging tables:")

    for row in result:
        print(row)


print("\nAlias review summary:")
print(semantic_df["action"].value_counts())

print("\nConcept repair summary:")
print(concept_df["decision"].value_counts())

print("\nImport completed successfully.")
print("No public tables were modified.")

engine.dispose()