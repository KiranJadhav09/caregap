import json

import httpx
import pytest
from conftest import bundle
from pydantic import ValidationError

from caregap import ask
from caregap.ask import REFUSE, ask_keywords, ask_model
from caregap.evals import FILE
from caregap.plan import NotAllowed, Plan, run

FLU = {"measure": "flu_vaccine"}


@pytest.mark.parametrize(
    "bad",
    [
        {"action": "delete"},
        {"action": "count", "measure": "patients; DROP TABLE x", "status": "overdue"},
        {"action": "count", "status": "overdue"},
        {"action": "list", **FLU},
        {"action": "count", **FLU, "status": "overdue", "age_min": 60, "age_max": 50},
        {"action": "count", **FLU, "status": "overdue", "sql": "SELECT 1"},
    ],
)
def test_bad_plans_are_rejected(bad):
    with pytest.raises(ValidationError):
        Plan(**bad)


def model_says(monkeypatch, content):
    def post(url, **_):
        return httpx.Response(
            200, json={"message": {"content": content}}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(ask.httpx, "post", post)


@pytest.mark.parametrize("content", ["not json", "[]", '{"action": "drop"}', '{"action": "count"}'])
def test_a_broken_model_reply_becomes_a_refusal(monkeypatch, content):
    model_says(monkeypatch, content)
    assert ask_model("How many?") == REFUSE


def test_a_good_model_reply_is_used(monkeypatch):
    model_says(monkeypatch, json.dumps({"action": "rate", **FLU, "status": None}))
    assert ask_model("Flu rate?") == Plan(action="rate", **FLU)


def test_a_question_that_only_partly_fits_is_refused(monkeypatch):
    plan = {"action": "count", **FLU, "status": "overdue", "left_out": "rural"}
    model_says(monkeypatch, json.dumps(plan))
    assert ask_model("How many rural patients need a flu shot?") == REFUSE


def people(n):
    """One person was vaccinated long ago, so the feed is not empty."""
    shot = {
        "resourceType": "Immunization", "status": "completed",
        "vaccineCode": {"coding": [{"code": "140"}]}, "occurrenceDateTime": "2010-01-01",
    }  # fmt: skip
    return [bundle(f"p{i}", "1960-01-01", "female", *[shot] * (i == 0)) for i in range(n)]


def test_an_empty_feed_is_not_reported_as_everyone_overdue(make):
    con = make(*[bundle(f"p{i}", "1960-01-01", "female") for i in range(20)])
    got = run(con, Plan(action="rate", **FLU), "coordinator")
    assert got["no_data"] and "rate" not in got


def test_analysts_get_no_lists_and_no_small_groups(make):
    count, listing = (Plan(action=a, **FLU, status="overdue") for a in ("count", "list"))
    with pytest.raises(NotAllowed):
        run(make(*people(20)), listing, "analyst")
    assert "Hidden" in run(make(*people(10)), count, "analyst")["answer"]
    assert run(make(*people(11)), count, "analyst")["count"] == 11
    assert run(make(*people(10)), count, "coordinator")["count"] == 10


def test_age_and_sex_filters(make):
    con = make(*people(1), bundle("b", "1990-01-01", "male"))
    plan = Plan(action="count", **FLU, status="overdue", sex="female", age_min=59, age_max=59)
    assert run(con, plan, "coordinator")["count"] == 1


def test_questions_are_valid_and_splits_do_not_share_any():
    cases = [json.loads(line) for line in FILE.read_text().splitlines()]
    assert all(Plan(**c["plan"]) for c in cases)
    assert len({c["q"].lower() for c in cases}) == len(cases)


def test_limits_the_rule_already_has_are_dropped():
    plan = Plan(action="rate", measure="breast_screening", sex="female", age_min=40, age_max=74)
    assert plan == Plan(action="rate", measure="breast_screening")


def test_keywords():
    got = ask_keywords("How many men over 60 need a colonoscopy?")
    assert got == Plan(
        action="count", measure="colorectal_screening", status="overdue", sex="male", age_min=61
    )
