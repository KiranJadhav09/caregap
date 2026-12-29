"""Check every decision against a second version of the rules.

It is written from the rule descriptions in plain Python, reads the raw FHIR files directly and
shares no rule code or code lists with the SQL version.
"""

import json
import zipfile
from datetime import date

import duckdb
import pytest

from caregap.load import DB, ZIP, load_key, pseudonym
from caregap.measures import MEASURES, evaluate

pytestmark = pytest.mark.skipif(not (ZIP.exists() and DB.exists()), reason="run `make data` first")
TODAY = date(2019, 9, 15)


def to_day(text):
    return date.fromisoformat(text[:10])


def has(resource, field, *wanted):
    return any(c.get("code") in wanted for c in resource.get(field, {}).get("coding", []))


def decide(resources):
    """{measure: done} for the rules that apply to one patient."""
    person = next(r for r in resources if r["resourceType"] == "Patient")
    if "deceasedDateTime" in person:
        return person["id"], {}
    born = to_day(person["birthDate"])
    age = TODAY.year - born.year
    if (TODAY.month, TODAY.day) < (born.month, born.day):
        age -= 1

    def ill(*wanted, ever=False):
        for r in resources:
            if r["resourceType"] == "Condition" and has(r, "code", *wanted):
                over = "abatementDateTime" in r and to_day(r["abatementDateTime"]) <= TODAY
                if to_day(r["onsetDateTime"]) <= TODAY and (ever or not over):
                    return True
        return False

    def did(kind, field, when, since, *wanted):
        return any(
            since <= to_day(when(r)) <= TODAY
            for r in resources
            if r["resourceType"] == kind and has(r, field, *wanted)
        )

    last_year = date(2018, 9, 15)
    out = {}
    if age < 18:
        return person["id"], out
    if ill("44054006"):
        out["diabetes_a1c"] = did(
            "Observation", "code", lambda r: r["effectiveDateTime"], last_year, "4548-4"
        )
    if ill("59621000", "38341003"):
        out["hypertension_bp"] = did(
            "Observation", "code", lambda r: r["effectiveDateTime"], last_year, "55284-4", "85354-9"
        )
    bowel = ("93761005", "363406005", "109838007", "94260004")
    if 45 <= age <= 75 and not ill(*bowel, ever=True):
        out["colorectal_screening"] = did(
            "Procedure", "code", lambda r: r["performedPeriod"]["start"], date(2009, 9, 15),
            "73761001",
        )  # fmt: skip
    if person["gender"] == "female" and 40 <= age <= 74 and not ill("254837009", ever=True):
        out["breast_screening"] = did(
            "Procedure", "code", lambda r: r["performedPeriod"]["start"], date(2017, 9, 15),
            "71651007", "24623002",
        )  # fmt: skip
    out["flu_vaccine"] = did(
        "Immunization", "vaccineCode", lambda r: r["occurrenceDateTime"], last_year, "140"
    )
    return person["id"], out


def test_both_versions_agree_on_every_patient():
    key, second = load_key(), {}
    with zipfile.ZipFile(ZIP) as archive:
        for name in archive.namelist():
            if not name.endswith(".json"):
                continue
            resources = [e["resource"] for e in json.loads(archive.read(name))["entry"]]
            if any(r["resourceType"] == "Patient" for r in resources):
                source, decisions = decide(resources)
                for measure, result in decisions.items():
                    second[pseudonym(source, key), measure] = result
    with duckdb.connect(str(DB)) as con:
        first = {(r["pid"], m): r["done"] for m in MEASURES for r in evaluate(con, m)}
    assert len(first) > 1000
    assert first == second
    print(f"{len(first)} decisions agree")
