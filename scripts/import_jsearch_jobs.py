
import os
import requests

from dotenv import load_dotenv
from services.jsearch import fetch_jsearch_jobs

# ============================================================
# 1. LOAD ENVIRONMENT VARIABLES
# ============================================================

load_dotenv()

API_URL = os.getenv(
    "CC_API_URL",
    "http://127.0.0.1:8000"
)

API_KEY = os.getenv("CC_API_KEY")

if not API_KEY:
    raise RuntimeError("CC_API_KEY is missing in .env")


# ============================================================
# 2. FETCH JOBS FROM JSEARCH
# ============================================================

jobs = fetch_jsearch_jobs(
    query="Data Scientist in Vancouver, BC",
    country="ca",
    num_pages=1,
    date_posted="all"
)

print(f"\nRetrieved {len(jobs)} jobs from JSearch\n")


# ============================================================
# 3. EXTRACT SKILLS AND SAVE JOBS
# ============================================================

for index, job in enumerate(jobs, start=1):

    print(f"\n[{index}/{len(jobs)}] {job['title']}")

    try:
        response = requests.post(
            f"{API_URL}/api/jobs/extract",
            headers={
                "X-API-Key": API_KEY
            },
            json={
                **job,
                "save": True
            },
            timeout=120
        )
        # Show the actual FastAPI validation error
        if response.status_code != 200:
            print("HTTP Status:", response.status_code)
            print("API Response:", response.text)
            continue

        result = response.json()

        print(
            "Extracted skills:",
            result.get("verified_skill_count", 0)
        )

        if result.get("saved"):
            print("Saved to PostgreSQL successfully.")

    except requests.RequestException as exc:

        print(f"Failed to process job: {exc}")

        continue

print("\nJSearch import completed.")

