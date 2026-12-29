from datetime import date

import pytest
from conftest import KEY, bundle, condition, observation, procedure

from caregap.load import parse_bundle, pseudonym
from caregap.measures import evaluate, months_before

DIABETES, A1C, COLON = "44054006", "4548-4", "73761001"


def done(con, measure):
    return [r["done"] for r in evaluate(con, measure)]


@pytest.mark.parametrize(
    "day, expected",
    [("2018-09-15", True), ("2018-09-14", False), ("2019-09-15", True), ("2019-09-16", False)],
)
def test_time_window_edges(make, day, expected):
    con = make(bundle("a", "1960-01-01", "male", condition(DIABETES, "2010-01-01"),
                      observation(A1C, day)))  # fmt: skip
    assert done(con, "diabetes_a1c") == [expected]


@pytest.mark.parametrize(
    "birth, applies",
    [("1974-09-15", True), ("1974-09-16", False), ("1943-09-16", True), ("1943-09-15", False)],
)
def test_age_edges(make, birth, applies):
    con = make(bundle("a", birth, "male"))
    assert len(evaluate(con, "colorectal_screening")) == applies


def test_who_is_left_out(make):
    old = "1960-01-01"
    con = make(
        bundle("dead", old, "male", deceasedDateTime="2019-01-01"),
        bundle("cancer", old, "male", condition("363406005", "2015-01-01")),
        bundle("ok", old, "male"),
    )
    assert [r["pid"] for r in evaluate(con, "colorectal_screening")] == [pseudonym("ok", KEY)]


def test_conditions_must_be_active_and_true(make):
    con = make(
        bundle("ended", "1960-01-01", "male", condition(DIABETES, "2010-01-01", "2015-01-01")),
        bundle("later", "1960-01-01", "male", condition(DIABETES, "2019-12-01")),
        bundle("error", "1960-01-01", "male",
               condition(DIABETES, "2010-01-01", verified="entered-in-error")),
    )  # fmt: skip
    assert evaluate(con, "diabetes_a1c") == []


def test_unfinished_work_does_not_count(make):
    con = make(bundle("a", "1960-01-01", "male", procedure(COLON, "2018-01-01", "not-done")))
    assert done(con, "colorectal_screening") == [False]


def test_breast_rule_is_for_women(make):
    con = make(bundle("a", "1960-01-01", "male"), bundle("b", "1960-01-01", "female"))
    assert len(evaluate(con, "breast_screening")) == 1


def test_leap_day():
    assert months_before(date(2024, 2, 29), 12) == date(2023, 2, 28)


def test_names_never_leave_the_file():
    private = {"name": [{"family": "Secret"}], "telecom": [{"value": "555"}],
               "address": [{"line": ["1 Road"]}]}  # fmt: skip
    text = str(parse_bundle(bundle("real-id", "1960-01-01", "male", **private), KEY))
    assert not any(word in text for word in ("Secret", "555", "Road", "real-id"))
