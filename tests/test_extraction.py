from pathlib import Path

from extraction.pipeline import extract_resume_skills

RESUME_PATH = Path(
    r"C:\Users\colle\Desktop\Project\JobSearchV2\Resumes\Data Analyst_Maya Chen.docx"
)

result = extract_resume_skills(
    RESUME_PATH,
    include_audit=False
)

print("\n========== N3 V2 TEST ==========")
print("Resume:", result["filename"])
print("Unique skills:", result["summary"]["unique_skills"])
print("Processing time:", result["summary"]["processing_ms"], "ms")

print("\nExtracted skills:")

for skill in result["skills"]:
    print(
        skill["skill_id"],
        "|",
        skill["skill_name"]
    )