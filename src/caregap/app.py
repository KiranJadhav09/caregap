"""The service. Every request needs a key, and every request is written to the audit log."""

import hmac
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import duckdb
import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from caregap.ask import ask_model
from caregap.load import DB
from caregap.measures import AS_OF, MEASURES
from caregap.plan import NotAllowed, Plan, run

ROLES = ("coordinator", "analyst")


def read_keys(text: str) -> list[tuple[str, str, str]]:
    keys = [tuple(part.strip().split(":")) for part in text.split(",") if part.strip()]
    for key in keys:
        if len(key) != 3 or key[1] not in ROLES or not key[2]:
            raise ValueError("CAREGAP_KEYS needs name:role:key, with role coordinator or analyst")
    return keys


@asynccontextmanager
async def start(app: FastAPI):
    app.state.keys = read_keys(os.environ.get("CAREGAP_KEYS", ""))
    with duckdb.connect(os.environ.get("CAREGAP_DB", str(DB))) as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS audit (asked_at TIMESTAMPTZ DEFAULT now(), person TEXT,"
            " role TEXT, question TEXT, plan TEXT, outcome TEXT)"
        )
        app.state.con = con
        yield


app = FastAPI(title="CareGap", lifespan=start)


@app.middleware("http")
async def headers(request: Request, call_next):
    reply = await call_next(request)
    reply.headers["Cache-Control"] = "no-store"
    reply.headers["X-Content-Type-Options"] = "nosniff"
    reply.headers["X-Frame-Options"] = "DENY"
    return reply


def person(request: Request, x_api_key: Annotated[str, Header()] = "") -> tuple[str, str]:
    for name, role, key in request.app.state.keys:
        if hmac.compare_digest(key.encode(), x_api_key.encode()):
            return name, role
    raise HTTPException(401, "A valid X-API-Key is needed.")


Person = Annotated[tuple[str, str], Depends(person)]


def answer(request: Request, who: tuple[str, str], plan: Plan, question: str) -> dict:
    con = request.app.state.con.cursor()  # one cursor per request, as requests run in threads
    try:
        result, outcome = run(con, plan, who[1]), "answered"
    except NotAllowed as error:
        result, outcome = {"answer": str(error)}, "blocked"
    if plan.action == "refuse":
        outcome = "refused"
    con.execute(
        "INSERT INTO audit (person, role, question, plan, outcome) VALUES (?, ?, ?, ?, ?)",
        [*who, question, plan.model_dump_json(exclude_none=True), outcome],
    )
    if outcome == "blocked":
        raise HTTPException(403, result["answer"])
    return {**result, "plan": plan.model_dump(exclude_none=True), "as_of": str(AS_OF)}


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=300)


@app.get("/", include_in_schema=False)
def page():
    return FileResponse(Path(__file__).parent / "page.html")


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/summary")
def summary(request: Request, who: Person):
    """How many patients are up to date, for each rule."""
    return [
        {
            "measure": name,
            "label": m.label,
            **answer(request, who, Plan(action="rate", measure=name), "(summary)"),
        }
        for name, m in MEASURES.items()
    ]


@app.post("/query")
def query(request: Request, who: Person, plan: Plan):
    """Run a query directly, without AI."""
    return answer(request, who, plan, "(direct)")


@app.post("/ask")
def ask(request: Request, who: Person, body: Question):
    """Ask in plain English. The model writes the query, and code checks and runs it."""
    return answer(request, who, ask_model(body.question), body.question)


@app.get("/audit")
def audit(request: Request, who: Person):
    """The last 100 requests, for coordinators."""
    if who[1] != "coordinator":
        raise HTTPException(403, "Only care coordinators may read the audit log.")
    found = request.app.state.con.cursor().execute(
        "SELECT asked_at::TEXT AS asked_at, person, role, question, plan, outcome"
        " FROM audit ORDER BY asked_at DESC LIMIT 100"
    )
    names = [c[0] for c in found.description]
    return [dict(zip(names, row, strict=True)) for row in found.fetchall()]


@app.exception_handler(httpx.HTTPError)
def model_down(request: Request, error: httpx.HTTPError):
    return JSONResponse({"detail": "The language model is not reachable."}, 503)
