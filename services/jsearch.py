
import os
import requests
from dotenv import load_dotenv

load_dotenv()

JSEARCH_URL = "https://jsearch.p.rapidapi.com/search-v2"


def fetch_jsearch_jobs(
    query="Data Engineer jobs in Vancouver",
    country="ca",
    num_pages=1,
    date_posted="week"
):
    api_key = os.getenv("JSEARCH_API_KEY")

    if not api_key:
        raise RuntimeError("JSEARCH_API_KEY is missing")

    headers = {
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": "jsearch.p.rapidapi.com"
    }

    params = {
        "query": query,
        "country": country,
        "num_pages": num_pages,
        "date_posted": date_posted,
        "language": "en"
    }

    response = requests.get(
        JSEARCH_URL,
        headers=headers,
        params=params,
        timeout=30
    )

    response.raise_for_status()

    payload = response.json()

    print("\n========== JSEARCH DEBUG ==========")
    print("Search query:", query)
    print("Country:", country)
    print("Date posted:", date_posted)
    print("HTTP status:", response.status_code)

    data = payload.get("data") or {}

    if isinstance(data, dict):
        jobs = data.get("jobs", [])
    elif isinstance(data, list):
        jobs = data
    else:
        jobs = []

    print("Raw jobs returned:", len(jobs))

    if jobs:
        print("First job title:", jobs[0].get("job_title"))
        print(
            "First description length:",
            len(jobs[0].get("job_description") or "")
        )

    print("===================================\n")

    results = []

    for job in jobs:
        description = job.get("job_description") or ""

        if not description.strip():
            continue

        results.append({
            "title": job.get("job_title") or "Untitled",
            "company": job.get("employer_name"),
            "location": job.get("job_location"),
            "description": description,
            "source": "jsearch",
            "external_job_id": job.get("job_id"),
            "source_url": job.get("job_apply_link"),
            "job_publisher": job.get("job_publisher")
        })

    return results
from services.jsearch import fetch_jsearch_jobs


if __name__ == "__main__":

    jobs = fetch_jsearch_jobs(
        query="Machine Learning Engineer jobs in Vancouver, BC",
        country="ca",
        num_pages=1
    )

    print("Jobs found:", len(jobs))

    for job in jobs:
        print(job["title"], "|", job["company"], job["job_publisher"])    