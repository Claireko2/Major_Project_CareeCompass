# Career Compass V2

**A skill-based career exploration, job matching, and candidate matching platform.**

Career Compass V2 is an academic major project designed to help job seekers understand how their existing skills align with job requirements, identify skill gaps, and make informed career development decisions. It also provides a prototype candidate-matching workflow for recruiters.

The application combines structured skill libraries, natural language processing (NLP), a modular skill extraction engine, and a relational database to provide explainable, reproducible matching results rather than relying exclusively on job titles or opaque similarity scores.

> **Project status:** Development prototype. Intended for demonstration, experimentation, and academic evaluation; not a production recruitment or automated hiring system.

## Features

| Feature | Description |
| --- | --- |
| Resume Management | Upload resumes, extract skills, and select previously saved resumes. |
| Job Search | Search job postings through the JSearch API, preview results, and import selected postings. |
| Saved Jobs | Manage imported job postings and inspect extracted job requirements. |
| Job Matching | Compare resume skills with job requirements using canonical skill identifiers and rank jobs by skill coverage. |
| Skill Gap Analysis | Display matched skills and requirements not identified in a resume. |
| Candidate Matching | Compare saved candidates against a selected job in a local demonstration workflow. |
| Occupational Skill Analysis | Explore skill demand across collected job postings and identify learning priorities. |
| Skill Extraction Testing Lab | Evaluate interchangeable skill extraction algorithms using versioned, annotated benchmark datasets. |

## System Architecture

```mermaid
flowchart TD
    U[Job Seeker / Recruiter] --> UI[Streamlit UI]
    UI --> A[FastAPI Backend]
    UI --> S[Application Services]
    J[JSearch API] --> A
    A --> S
    S --> E[N3 V2 Skill Extraction Engine]
    E --> L[Skill Library and Matcher Cache]
    S --> D[(PostgreSQL)]
    L -. Library data .-> D
    S --> M[Skill Matching and Gap Analysis]
    M --> D
    M --> UI
    B[Versioned Benchmark Datasets] --> T[Testing Lab]
    T --> E
```

The architecture separates presentation, extraction, persistence, and matching logic so that extraction algorithms can be evaluated and updated without redesigning the entire application. The diagram is a logical overview; individual Streamlit pages may access application services directly.

## Technology Stack

| Layer | Technologies |
| --- | --- |
| User interface | Streamlit |
| Backend and API | Python, FastAPI, Uvicorn, Pydantic |
| Database | PostgreSQL, SQL, Psycopg, SQLAlchemy |
| Skill extraction | FlashText, regular expressions, n-grams, alias and context rules |
| Skill taxonomy | ESCO, Lightcast, project-specific reviewed skills and aliases |
| Document processing | python-docx, pypdf |
| Data analysis and visualization | pandas, Altair |
| External job data | JSearch API via RapidAPI |
| Testing | unittest, versioned benchmark fixtures, extractor adapters |
| Version control | Git, GitHub |

## Skill Extraction Pipeline

The current N3 V2 engine uses a dictionary-based, section-aware approach with contextual safeguards.

```mermaid
flowchart TD
    A[Resume or job description] --> B[Text extraction and normalization]
    B --> C[Relevant section filtering]
    C --> D[Keyword and n-gram candidate generation]
    D --> E[Canonical skill and alias lookup]
    E --> F[Context and overlap resolution]
    F --> G[Skill deduplication]
    G --> H[Canonical skill IDs and evidence]
    H --> I[(PostgreSQL)]
```

Key design principles:

- Filter irrelevant document sections to reduce false positives.
- Normalize spelling and formatting variants while preserving meaningful technical terms such as `C++`, `C#`, `.NET`, and `CI/CD`.
- Map recognized skills and verified aliases to canonical skill identifiers.
- Resolve ambiguous aliases using contextual rules and prioritize more meaningful matches when candidates overlap.
- Deduplicate extracted skills and retain source-text evidence where available.
- Keep the skill library and extraction engine independently maintainable.

The skill library integrates ESCO and Lightcast taxonomy data with project-specific reviewed entries. Library versions, source mappings, aliases, and skill concepts support traceability and future refinement.

## Matching Methodology

The current matching baseline compares canonical skill IDs rather than raw strings. For a resume skill set `R` and a job requirement skill set `J`:

```text
Matched skills = R ∩ J
Missing skills = J − R
Skill coverage (%) = |R ∩ J| / |J| × 100
```

For example, if a job requires Python, SQL, Power BI, Docker, and AWS, and a resume contains Python, SQL, Power BI, and Excel:

| Metric | Result |
| --- | --- |
| Matched skills | Python, SQL, Power BI |
| Missing skills | Docker, AWS |
| Required skills | 5 |
| Matched requirements | 3 |
| Skill coverage | 60% |

Coverage is an interpretable measure of identified skill alignment, not a probability of hiring success or a comprehensive assessment of a person's qualifications. Jobs with no extracted requirements should be treated as not scorable for this metric.

## Data Management

PostgreSQL stores skill-library information and application records. The logical data model includes:

| Data area | Purpose |
| --- | --- |
| Skills, aliases, concepts, source mappings | Manage canonical skills and terminology across source libraries. |
| Library versions and memberships | Track which skills belong to a particular library version. |
| Resumes, extracted skills, evidence | Store resume information and trace extracted skills to source text. |
| Job postings, descriptions, extracted skills | Manage imported job requirements and extraction results. |
| Extraction runs | Track extraction processing and support reproducibility. |
| Matching runs and details | Retain matched/missing skill information and matching results. |

This is a logical schema summary, not an exhaustive physical database specification.

## Testing and Evaluation

The Testing Lab provides a modular evaluation framework for comparing extraction algorithms against annotated resume and job-posting fixtures.

- Versioned benchmark datasets and reusable evaluation targets
- Interchangeable extractor adapters and a central registry
- True positives, false positives, and false negatives
- Precision, recall, and F1-score
- Processing time and regression comparisons

False positive rate (FPR) requires a defined set of negative opportunities; it should not be confused with the proportion of extracted skills that are incorrect (`1 − precision`). Benchmark annotations require human review before formal accuracy claims can be made.

Run the Python unit tests from the project root:

```powershell
python -m unittest discover -s tests
```

## Getting Started

### 1. Prerequisites

- Python (a version compatible with the project dependencies)
- PostgreSQL
- Git
- A RapidAPI key with JSearch access for live job searches
- The required skill library and generated matcher cache

### 2. Clone the repository

```powershell
git clone https://github.com/Claireko2/Major_Project_CareeCompass.git
cd Major_Project_CareeCompass
```

### 3. Create a virtual environment

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

The dependency installation command assumes the repository contains a maintained `requirements.txt` file.

### 4. Configure the environment

Create a local `.env` file using the project's configuration conventions. Example of known application settings:

```dotenv
CC_API_URL=http://127.0.0.1:8000
CC_API_KEY=your_local_api_key
CC_DEV_USER_ID=your_development_user_id
CC_LIBRARY_VERSION_ID=your_skill_library_version_id
N3_MATCHER_CACHE=path/to/generated_matcher_cache.pkl
```

Configure the PostgreSQL connection and JSearch/RapidAPI credentials using the environment variable names expected by the application's database and API configuration modules. Use your own local values; never commit real credentials.

### 5. Prepare the database and skill library

1. Create a local PostgreSQL database or restore a compatible project database backup.
2. Apply the project's schema initialization or migration scripts.
3. Import the required skill library and associated aliases, concepts, and version metadata.
4. Generate or restore the compatible N3 matcher cache.
5. Set the local database connection and library configuration to match the prepared environment.

A database schema and populated skill library are required for the complete application workflow. The exact initialization commands and redistribution procedure depend on the scripts and data included in this repository.

### 6. Start the backend

From the project root, in an activated virtual environment:

```powershell
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

FastAPI documentation: <http://127.0.0.1:8000/docs> (if enabled).

### 7. Start the frontend

Open a second terminal, activate the same virtual environment, and run:

```powershell
python -m streamlit run app.py
```

Open <http://localhost:8501> in your browser.

## Project Structure

The main application entry points and modules are organized approximately as follows:

```text
Career_Compass_V2/
├── app.py                   # Streamlit application entry point
├── api/                     # FastAPI backend
├── pages/                   # Streamlit feature pages
├── services/                # Application and matching logic
├── benchmarks/              # Evaluation framework and datasets
├── tests/                   # Unit and regression tests
├── .env                     # Local configuration (not committed)
├── .gitignore
├── requirements.txt         # Python dependencies (if provided)
└── README.md
```

The exact file and folder names may evolve as development continues.

## Development Roadmap

- [x] Resume upload and skill extraction
- [x] Job search, ingestion, and saved-job management
- [x] Canonical skill-ID matching and skill gap analysis
- [x] PostgreSQL-backed skill library and application records
- [x] Candidate matching prototype using synthetic data
- [x] Modular extraction testing framework
- [ ] Further section relevance, original-span, and phrase-completeness validation
- [ ] Expand and manually validate benchmark datasets
- [ ] Evaluate semantic and embedding-based skill matching against the deterministic baseline
- [ ] Improve authentication, authorization, and multi-user data isolation
- [ ] Improve automated integration tests, CI, and deployment readiness

## Privacy, Security, and Limitations

- Resumes can contain personal information. Use synthetic or appropriately authorized data for development and public demonstrations.
- Keep API keys, database credentials, private resumes, database backups, and local environment files out of version control.
- Only load trusted serialized matcher caches and respect the terms of the source skill libraries and external job API.
- A missing extracted skill does not establish that a candidate lacks that skill.
- Skill coverage alone does not account for proficiency, experience duration, education, transferable skills, or all hiring requirements.
- The candidate-matching feature is a decision-support prototype and should not be used to make automated employment decisions.

## Acknowledgments

- [ESCO](https://esco.ec.europa.eu/) — European Skills, Competences, Qualifications and Occupations
- [Lightcast](https://lightcast.io/) — skills taxonomy and labor market information
- [Streamlit](https://streamlit.io/), [FastAPI](https://fastapi.tiangolo.com/), and [PostgreSQL](https://www.postgresql.org/)
- [JSearch](https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch) — job search data integration

## Author

**Claire Ke** — Bachelor of Applied Computer Science, BCIT

Academic major project focused on applied NLP, skill extraction, database design, explainable matching, and career analytics.

## License

No project license is specified in this README. Third-party libraries, datasets, and external API data remain subject to their respective terms and licenses.
