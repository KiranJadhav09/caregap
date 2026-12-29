"""The only query the AI may ask for: a small form that code checks and runs.

The AI never sees a patient record, writes no SQL and gets no result back.
"""

from typing import Literal

import duckdb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from caregap.measures import MEASURES, evaluate

SMALL = 11  # totals below this could point to a person, so analysts do not see them


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["count", "rate", "list", "refuse"]
    measure: Literal[tuple(MEASURES)] | None = None
    status: Literal["overdue", "up_to_date", "eligible"] | None = None
    sex: Literal["female", "male"] | None = None
    age_min: int | None = Field(None, ge=0, le=120)
    age_max: int | None = Field(None, ge=0, le=120)

    @model_validator(mode="after")
    def complete(self):
        if self.action == "refuse":
            self.measure = self.status = self.sex = self.age_min = self.age_max = None
            return self
        if self.measure is None:
            raise ValueError("a measure is needed")
        if self.action == "rate":
            self.status = "eligible"  # a rate is always done / eligible
        elif self.status is None:
            raise ValueError("a status is needed")
        if None not in (self.age_min, self.age_max) and self.age_min > self.age_max:
            raise ValueError("the ages are the wrong way round")
        # A limit the rule already has changes nothing, so drop it.
        rule = MEASURES[self.measure]
        if self.age_min is not None and self.age_min <= rule.age_min:
            self.age_min = None
        if self.age_max is not None and self.age_max >= rule.age_max:
            self.age_max = None
        if self.sex == rule.sex:
            self.sex = None
        return self


class NotAllowed(Exception):
    pass


def run(con: duckdb.DuckDBPyConnection, plan: Plan, role: str) -> dict:
    if plan.action == "refuse":
        return {"answer": "I can only count or list patients for the five care rules."}
    if plan.action == "list" and role != "coordinator":
        raise NotAllowed("Only care coordinators may list patients.")
    label, everyone = MEASURES[plan.measure].label, evaluate(con, plan.measure)
    if everyone and not any(r["last_done"] for r in everyone):
        # Nobody has ever had it: far more likely a missing data feed than 100% overdue.
        text = "no records of this check for any eligible patient. The data feed may be missing."
        return {"answer": f"{label}: {text}", "no_data": True}
    rows = [
        r
        for r in everyone
        if (plan.sex is None or r["sex"] == plan.sex)
        and (plan.age_min is None or r["age"] >= plan.age_min)
        and (plan.age_max is None or r["age"] <= plan.age_max)
    ]
    done = sum(r["done"] for r in rows)
    parts = {"up_to_date": done, "overdue": len(rows) - done, "eligible": len(rows)}
    if role != "coordinator" and any(0 < n < SMALL for n in parts.values()):
        return {"answer": f"Hidden: a group here has fewer than {SMALL} patients."}
    if plan.action == "rate":
        if not rows:
            return {"answer": f"{label}: no patients match."}
        share = round(100 * done / len(rows), 1)
        return {"answer": f"{label}: {done} of {len(rows)} up to date ({share}%).", "rate": share}
    if plan.action == "count":
        n = parts[plan.status]
        return {"answer": f"{label}: {n} {plan.status.replace('_', ' ')}.", "count": n}
    keep = {"overdue": (False,), "up_to_date": (True,), "eligible": (True, False)}[plan.status]
    chosen = [r for r in rows if r["done"] in keep]
    return {
        "answer": f"{label}: {len(chosen)} {plan.status.replace('_', ' ')}.",
        "count": len(chosen),
        "patients": [{**r, "last_done": r["last_done"] and str(r["last_done"])} for r in chosen],
    }
