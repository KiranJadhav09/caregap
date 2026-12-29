"""Care rules, written as data and run as SQL.

They are simplified from public US guidance to show the method. They are not certified quality
measures and must not guide care.
"""

from dataclasses import dataclass
from datetime import date

import duckdb

AS_OF = date(2019, 9, 15)  # the sample records end here, so "today" is fixed


@dataclass(frozen=True)
class Measure:
    label: str
    due: str  # what the patient needs
    kind: str
    codes: tuple[str, ...]
    months: int  # how long one check counts
    age_min: int = 18
    age_max: int = 120
    sex: str | None = None
    needs: tuple[str, ...] = ()  # has one of these active conditions
    excludes: tuple[str, ...] = ()  # never had one of these conditions


COLON_CANCER = ("93761005", "363406005", "109838007", "94260004")
MEASURES = {
    "diabetes_a1c": Measure(
        "Diabetes: HbA1c blood test", "HbA1c test in the last 12 months",
        "observation", ("4548-4",), 12, needs=("44054006",),
    ),
    "hypertension_bp": Measure(
        "High blood pressure: reading", "blood pressure reading in the last 12 months",
        "observation", ("55284-4", "85354-9"), 12, needs=("59621000", "38341003"),
    ),
    "colorectal_screening": Measure(
        "Colorectal cancer screening", "colonoscopy in the last 10 years",
        "procedure", ("73761001",), 120, age_min=45, age_max=75, excludes=COLON_CANCER,
    ),
    "breast_screening": Measure(
        "Breast cancer screening", "mammogram in the last 2 years",
        "procedure", ("71651007", "24623002"), 24, age_min=40, age_max=74, sex="female",
        excludes=("254837009",),
    ),
    "flu_vaccine": Measure(
        "Flu vaccine", "flu vaccine in the last 12 months",
        "immunization", ("140",), 12,
    ),
}  # fmt: skip

QUERY = """
WITH people AS (
    SELECT pid, sex, date_diff('year', birth, $as_of)
        - (strftime(birth, '%m%d') > strftime($as_of, '%m%d'))::INT AS age
    FROM patients WHERE NOT dead
), latest AS (
    SELECT pid, max(day) AS last_done FROM events
    WHERE kind = $kind AND list_contains($codes, code) AND day <= $as_of GROUP BY pid
)
SELECT p.pid, p.age, p.sex, l.last_done,
    coalesce(l.last_done >= $since, false) AS done
FROM people p LEFT JOIN latest l USING (pid)
WHERE p.age BETWEEN $age_min AND $age_max
    AND ($sex IS NULL OR p.sex = $sex)
    AND (len($needs) = 0 OR EXISTS (SELECT 1 FROM conditions c WHERE c.pid = p.pid
        AND list_contains($needs, c.code) AND c.start <= $as_of
        AND (c.stop IS NULL OR c.stop > $as_of)))
    AND NOT EXISTS (SELECT 1 FROM conditions c WHERE c.pid = p.pid
        AND list_contains($excludes, c.code) AND c.start <= $as_of)
ORDER BY l.last_done NULLS FIRST, p.pid
"""


def months_before(day: date, months: int) -> date:
    """Whole years only, which every rule here uses."""
    years, rest = divmod(months, 12)
    if rest:
        raise ValueError("rules must use whole years")
    if (day.month, day.day) == (2, 29):
        day = day.replace(day=28)
    return day.replace(year=day.year - years)


def evaluate(con: duckdb.DuckDBPyConnection, name: str, as_of: date = AS_OF) -> list[dict]:
    """One row for each living patient the rule applies to."""
    m = MEASURES[name]
    values = {
        "as_of": as_of, "since": months_before(as_of, m.months), "kind": m.kind,
        "codes": list(m.codes), "age_min": m.age_min, "age_max": m.age_max, "sex": m.sex,
        "needs": list(m.needs), "excludes": list(m.excludes),
    }  # fmt: skip
    found = con.execute(QUERY, values)
    names = [c[0] for c in found.description]
    return [dict(zip(names, row, strict=True)) for row in found.fetchall()]
