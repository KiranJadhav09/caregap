import duckdb
import pytest

from caregap.load import SCHEMA, parse_bundle, save

KEY = b"test"


def coded(code, **rest):
    return {"code": {"coding": [{"code": code}]}, **rest}


def bundle(pid, birth, sex, *resources, **person):
    patient = {"resourceType": "Patient", "id": pid, "birthDate": birth, "gender": sex, **person}
    return {"entry": [{"resource": r} for r in (patient, *resources)]}


def condition(code, start, stop=None, verified="confirmed"):
    r = coded(code, resourceType="Condition", onsetDateTime=start)
    r["verificationStatus"] = {"coding": [{"code": verified}]}
    return r | ({"abatementDateTime": stop} if stop else {})


def observation(code, day, status="final"):
    return coded(code, resourceType="Observation", effectiveDateTime=day, status=status)


def procedure(code, day, status="completed"):
    return coded(code, resourceType="Procedure", performedPeriod={"start": day}, status=status)


@pytest.fixture
def make():
    def build(*bundles):
        rows = {name: [] for name in SCHEMA}
        for b in bundles:
            for table, found in parse_bundle(b, KEY).items():
                rows[table] += found
        con = duckdb.connect()
        save(con, rows)
        return con

    return build
