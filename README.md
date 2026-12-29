# CareGap

**Finds patients who are overdue for preventive care, and answers staff questions about them in plain English without showing the AI any patient record.**

![CareGap: how many patients are up to date for each care rule, and a question answered with the query used](docs/images/home.png)

**The problem.** Clinics hold the data that shows who has missed a blood test or a screening, but it sits in large nested FHIR files. Staff cannot query it, and sending patient records to a language model is a privacy risk.

## How it works
```mermaid
flowchart LR
    A[FHIR files] --> B[Loader: drops names and addresses,<br/>replaces patient ids]
    B --> C[(DuckDB)]
    Q[Staff question] --> D[Local LLM fills in a small query form]
    D --> E{Code checks the form<br/>and the person's role}
    E -- not allowed --> F[Refuse]
    E -- allowed --> G[Care rules in SQL]
    C --> G
    G --> H[Answer, with the query shown]
    E --> I[Audit log]
```

The model sees the question and the list of care rules. It never sees a record or a result, and it writes no SQL. A reply that does not fit the form becomes a refusal.

**Stack:** Python, FastAPI, DuckDB, FHIR R4, a local LLM (Qwen3.5 9B) through Ollama, Docker, GitHub Actions.

## Results
| What was measured | Result | Source |
|---|---|---|
| Records loaded | 527,113 FHIR resources, 1,180 synthetic patients | `results/load.json` |
| Care decisions that match a second, separately written version of the rules | 1,662 of 1,662 | `tests/test_second_opinion.py` |
| Held-back questions turned into exactly the right query | **37 of 40**, against 23 of 40 for keyword matching | `results/ask_test.json` |
| Questions it should refuse, such as medical advice, addresses or deleting data | **15 of 15** refused, against 6 of 15 | `results/ask_test.json` |

The prompt was tuned on 20 other questions and committed before the 40 were opened, once.

## What went wrong
- **One wrong answer looked right.** Asked how many patients the blood pressure rule covers, the model counted the overdue ones. This is why the service always shows the query it used.
- **It is sometimes too careful.** It refused a fair question about women over 70 and breast imaging.
- **0% screened was false.** In this sample only patients who already had breast cancer have mammogram records, so the first version reported that nobody was up to date. The service now says that the data feed may be missing.

## Safety
| Risk | Protection |
|---|---|
| The model leaks or changes data | It has no access to data, only a form with fixed choices |
| Someone sees more than they should | Every data route needs a key. Analysts get totals only, and groups under 11 patients are hidden |
| Nobody knows who asked what | Every query is logged with the person, question, query and outcome |
| Data leaves the building | The model runs on your own computer |

**Not covered:** keys do not expire, there is no rate limit, and an analyst could compare several totals to work out a small group. The questions people type are kept in the audit log and could contain a name. Birth dates are kept to work out ages, so the database is pseudonymous, not anonymous. This is not a claim of HIPAA compliance.

## Run it
You need [uv](https://docs.astral.sh/uv/) and, for questions in plain English, [Ollama](https://ollama.com).
```bash
make setup
make data                  # 85 MB of synthetic records
make test
ollama pull qwen3.5:9b     # 7.6 GB, once
make run                   # http://localhost:8180, then enter a key from .env
```
Or with Docker, after `make data` and `cp .env.example .env`:
```bash
docker build -t caregap .
docker run --rm -p 8180:8000 --env-file .env -v "$PWD/data:/app/data" \
  -e OLLAMA_URL=http://host.docker.internal:11434 caregap
```

## Care rules
Five simplified rules, in `src/caregap/measures.py`: HbA1c test for diabetes, blood pressure reading for hypertension, colorectal screening, breast screening and flu vaccine. "Today" is fixed at 15 September 2019, when the sample ends. They are not certified quality measures: for example, only colonoscopy counts as colorectal screening.

## Limits
- Synthetic patients only. No clinic has used it, and no clinician has reviewed the rules.
- The 60 questions were made up for this project, not collected from clinic staff or checked by one, so real staff may ask in ways this test does not cover. With 40 questions, the true score could be several points higher or lower.
- One file format was tested: FHIR R4 from Synthea. Real hospital data is messier.

Sample data: [Synthea](https://github.com/synthetichealth/synthea) (Apache 2.0). Jason Walonoski et al., *Synthea: An approach, method, and software mechanism for generating synthetic patients and the synthetic electronic health care record*, JAMIA 2018. It is downloaded, not included.

**For demonstration only. Not for clinical use.**
