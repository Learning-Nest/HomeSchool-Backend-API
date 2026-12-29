"""Skills start from zero and are rated only after a full week of activities."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.services import mastery as m
from tests.helpers import complete, correct_answers, week_passes

SKILL = "MAT.NUM.COUNT20"
DAY = date(2026, 3, 4)  # a Wednesday: weeks count from the first activity, not from Monday


@pytest.mark.parametrize(
    ("days_since_first", "cutoff_offset"),
    [(0, 0), (1, 0), (6, 0), (7, 7), (8, 7), (13, 7), (14, 14), (20, 14), (21, 21), (365, 364), (-1, 0), (-30, 0)],
)
def test_evaluation_cutoff(days_since_first, cutoff_offset):
    assert m.evaluation_cutoff(DAY, DAY + timedelta(days=days_since_first)) == DAY + timedelta(days=cutoff_offset)


@pytest.mark.parametrize(("offset", "evaluated_offset"), [(0, 7), (1, 7), (6, 7), (7, 14), (13, 14), (14, 21)])
def test_evaluation_day(offset, evaluated_offset):
    day = DAY + timedelta(days=offset)
    evaluated = m.evaluation_day(DAY, day)
    assert evaluated == DAY + timedelta(days=evaluated_offset)
    assert day < m.evaluation_cutoff(DAY, evaluated)  # counted on that day
    assert day >= m.evaluation_cutoff(DAY, evaluated - timedelta(days=1))  # and not the day before


@pytest.mark.parametrize(("n", "status"), [(1, "emerging"), (2, "developing"), (3, "developing"), (4, "secure")])
def test_perfect_results_climb_from_zero(n, status):
    state = m.final_state([m.Item(1.0, 1.0, i) for i in range(n)])
    assert state.score == pytest.approx(1 - 0.7**n) and state.status == status


def test_score_stays_between_zero_and_one_and_never_jumps():
    score = 0.0
    values = [1.0, 0.0, 0.8, 1.0, 0.4, 1.0, 1.0, 0.0, 0.6] * 3
    states = m.replay([m.Item(v, 1.5, i) for i, v in enumerate(values)])
    for st in states:
        assert 0.0 <= st.score <= 1.0 and abs(st.score - score) <= 0.45 + 1e-9
        score = st.score


@pytest.mark.parametrize("weight", [0.0, 0.5, 1.0, 1.5, 10.0])
def test_alpha_is_capped(weight):
    assert m.replay([m.Item(1.0, weight, 1)])[0].score == pytest.approx(min(1.0, 0.3 * weight))


# ------------------------------------------------------------------------------------------------ through the API
def _rows(parent, kid):
    return {r["skill_code"]: r for r in parent.get(f"/v1/children/{kid['id']}/mastery").json()}


def _do(parent, kid, activities, **kw):
    r = complete(parent.client, parent.headers, kid["id"], activities["count-the-dogs"], **kw)
    assert r.status_code == 200, r.text
    return r


def _count(database) -> int:
    with database["admin"].connect() as c:
        return c.execute(text("select count(*) from skill_mastery")).scalar()


@pytest.mark.parametrize("days", [0, 1, 5, 6])
def test_nothing_is_rated_inside_the_first_week(parent, activities, database, days):
    kid = parent.add_child("K", "L1")
    _do(parent, kid, activities)
    week_passes(database, days)
    assert _rows(parent, kid) == {} and _count(database) == 0


@pytest.mark.parametrize("days", [7, 8, 30])
def test_the_first_week_is_rated_once_it_ends(parent, activities, database, days):
    kid = parent.add_child("K", "L1")
    _do(parent, kid, activities)
    assert _rows(parent, kid) == {}
    week_passes(database, days)
    row = _rows(parent, kid)[SKILL]
    assert row["evidence_count"] == len(correct_answers("count-the-dogs")) and 0 < row["score"] < 1


def test_the_second_week_waits_for_its_own_end(parent, activities, database):
    kid = parent.add_child("K", "L1")
    per = len(correct_answers("count-the-dogs"))
    _do(parent, kid, activities)
    week_passes(database, 8)
    assert _rows(parent, kid)[SKILL]["evidence_count"] == per
    _do(parent, kid, activities)  # in week two
    assert _rows(parent, kid)[SKILL]["evidence_count"] == per
    week_passes(database, 6)  # day 14
    assert _rows(parent, kid)[SKILL]["evidence_count"] == 2 * per


@pytest.mark.parametrize("url", ["mastery", "progress/overview", "recommendations", "dashboard", "practice/suggestions"])
def test_every_screen_that_uses_skills_brings_them_up_to_date(parent, activities, database, url):
    kid = parent.add_child("K", "L1")
    _do(parent, kid, activities)
    week_passes(database)
    assert _count(database) == 0
    assert parent.get(f"/v1/children/{kid['id']}/{url}").status_code == 200
    assert _count(database) == 1
    assert parent.get(f"/v1/children/{kid['id']}/{url}").status_code == 200  # reading again changes nothing
    assert _count(database) == 1


def test_a_parents_rating_counts_at_once(parent, activities):
    kid = parent.add_child("K", "L1")
    _do(parent, kid, activities)
    r = parent.post(f"/v1/children/{kid['id']}/observations", json={"skill_code": SKILL, "rating": "independent"})
    assert r.status_code == 201
    assert r.json()["mastery"]["evidence_count"] == 1  # the activity results of this week are not in it yet


def test_one_childs_week_does_not_move_another(parent, activities, database):
    first, second = parent.add_child("A", "L1"), parent.add_child("B", "L1")
    _do(parent, first, activities)
    week_passes(database)
    _do(parent, second, activities)
    assert SKILL in _rows(parent, first) and _rows(parent, second) == {}


def test_young_skills_are_not_treated_as_weak(parent, database):
    kid = parent.add_child("K", "L1")
    url = f"/v1/children/{kid['id']}/observations"
    parent.post(url, json={"skill_code": SKILL, "rating": "independent"})
    suggestions = parent.get(f"/v1/children/{kid['id']}/practice/suggestions").json()
    assert all(s["reason"] != "weak_skill" for s in suggestions)
