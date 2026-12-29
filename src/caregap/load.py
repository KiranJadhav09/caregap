"""Download synthetic FHIR records and load the needed facts, without names, into DuckDB."""

import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.request
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import duckdb
import pyarrow as pa

DATA = Path(os.environ.get("CAREGAP_DATA", "data"))
ZIP = DATA / "raw/synthea.zip"
DB = DATA / "caregap.duckdb"
SECRET = DATA / "pseudonym.key"
URL = (
    "https://synthetichealth.github.io/synthea-sample-data/downloads/"
    "synthea_sample_data_fhir_r4_sep2019.zip"
)
SHA256 = "a6fc595d9c0f4c646746af42f861b5a12d03c856af158dd837c764dfb81b66f8"

SCHEMA = {
    "patients": pa.schema(
        [("pid", pa.string()), ("birth", pa.string()), ("sex", pa.string()), ("dead", pa.bool_())]
    ),
    "conditions": pa.schema(
        [("pid", pa.string()), ("code", pa.string()), ("start", pa.string()), ("stop", pa.string())]
    ),
    "events": pa.schema(
        [("pid", pa.string()), ("kind", pa.string()), ("code", pa.string()), ("day", pa.string())]
    ),
}


def pseudonym(source_id: str, key: bytes) -> str:
    """The same patient always gets the same code, which cannot be reversed without the key."""
    return "P-" + hmac.new(key, source_id.encode(), hashlib.sha256).hexdigest()[:12]


def codes(concept: dict | None) -> list[str]:
    return [c["code"] for c in (concept or {}).get("coding", []) if "code" in c]


def day(value: str | None) -> str | None:
    return value[:10] if value else None


def parse_bundle(bundle: dict, key: bytes) -> dict[str, list[tuple]]:
    """Keep only ids, birth date, sex, codes and dates. Names and addresses are never stored."""
    rows = {"patients": [], "conditions": [], "events": []}
    resources = [entry["resource"] for entry in bundle.get("entry", [])]
    patients = [r for r in resources if r["resourceType"] == "Patient"]
    if len(patients) != 1:
        return rows  # hospital and practitioner files hold no patient
    person = patients[0]
    pid = pseudonym(person["id"], key)
    dead = "deceasedDateTime" in person or person.get("deceasedBoolean", False)
    rows["patients"].append((pid, person["birthDate"], person.get("gender", "unknown"), dead))
    for r in resources:
        kind = r["resourceType"]
        if kind == "Condition":
            checked = codes(r.get("verificationStatus"))
            if "refuted" in checked or "entered-in-error" in checked:
                continue
            for code in codes(r.get("code")):
                span = day(r.get("onsetDateTime")), day(r.get("abatementDateTime"))
                rows["conditions"].append((pid, code, *span))
        elif kind == "Observation" and r.get("status") in ("final", "amended", "corrected"):
            for code in codes(r.get("code")):
                rows["events"].append((pid, "observation", code, day(r.get("effectiveDateTime"))))
        elif kind == "Procedure" and r.get("status") == "completed":
            when = r.get("performedDateTime") or r.get("performedPeriod", {}).get("start")
            for code in codes(r.get("code")):
                rows["events"].append((pid, "procedure", code, day(when)))
        elif kind == "Immunization" and r.get("status") == "completed":
            for code in codes(r.get("vaccineCode")):
                rows["events"].append((pid, "immunization", code, day(r.get("occurrenceDateTime"))))
    return rows


def parse_files(job: tuple[str, list[str], bytes]) -> tuple[dict[str, list[tuple]], int]:
    path, names, key = job
    out, seen = {name: [] for name in SCHEMA}, 0
    with zipfile.ZipFile(path) as archive:
        for name in names:
            bundle = json.loads(archive.read(name))
            seen += len(bundle.get("entry", []))
            for table, rows in parse_bundle(bundle, key).items():
                out[table] += rows
    return out, seen


def save(con: duckdb.DuckDBPyConnection, rows: dict[str, list[tuple]]) -> None:
    for table, schema in SCHEMA.items():
        columns = list(zip(*rows[table], strict=True)) or [[] for _ in schema]
        batch = pa.table(
            [pa.array(c, f.type) for c, f in zip(columns, schema, strict=True)], schema
        )
        con.register("batch", batch)
        dates = [f.name for f in schema if f.name in ("birth", "start", "stop", "day")]
        cast = ", ".join(f'"{d}"::DATE AS "{d}"' for d in dates)
        con.execute(
            f"CREATE OR REPLACE TABLE {table} AS SELECT DISTINCT * REPLACE ({cast}) FROM batch"
        )
        con.unregister("batch")


def load_key() -> bytes:
    if not SECRET.exists():
        SECRET.parent.mkdir(parents=True, exist_ok=True)
        SECRET.write_text(secrets.token_hex(32))
        SECRET.chmod(0o600)
    return SECRET.read_text().encode()


def download() -> None:
    if not ZIP.exists():
        ZIP.parent.mkdir(parents=True, exist_ok=True)
        part = ZIP.with_suffix(".part")
        urllib.request.urlretrieve(URL, part)
        part.rename(ZIP)
    if hashlib.sha256(ZIP.read_bytes()).hexdigest() != SHA256:
        raise SystemExit(f"{ZIP} is not the expected file. Delete it and try again.")


def main() -> None:
    download()
    started, key = time.time(), load_key()
    with zipfile.ZipFile(ZIP) as archive:
        names = sorted(n for n in archive.namelist() if n.endswith(".json"))
    workers = min(4, os.cpu_count() or 1)
    jobs = [(str(ZIP), names[i :: workers * 4], key) for i in range(workers * 4)]
    rows, resources = {name: [] for name in SCHEMA}, 0
    with ProcessPoolExecutor(workers) as pool:
        for part, seen in pool.map(parse_files, jobs):
            resources += seen
            for table in rows:
                rows[table] += part[table]
    with duckdb.connect(str(DB)) as con:
        save(con, rows)
        patients = con.execute("SELECT count(*) FROM patients").fetchone()[0]
    result = {"files": len(names), "patients": patients, "fhir_resources": resources}
    Path("results").mkdir(exist_ok=True)
    Path("results/load.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result, f"{time.time() - started:.1f} seconds")


if __name__ == "__main__":
    main()
