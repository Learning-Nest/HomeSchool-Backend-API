"""Instant right/wrong for the child: the scrambled check in the wire definition, and scoring by the try that was
right (100 / 80 / 60 / 40 %, then the answer is shown and the step scores 0)."""

from __future__ import annotations

import base64
import copy
import hashlib
import json
from pathlib import Path

import pytest
from sqlalchemy import text

from app.services import content
from tests.helpers import DEFS, V1_DEFS, correct_answers, start, week_passes

VECTORS = json.loads((Path(__file__).parent / "vectors" / "check-vectors.json").read_text(encoding="utf-8"))["cases"]
SLUG = "count-the-dogs"


def decode(check: dict) -> dict:
    """What the app does (written again here on purpose, not reusing the server's code)."""
    data = base64.b64decode(check["data"])
    stream, i = b"", 0
    while len(stream) < len(data):
        stream += hashlib.sha256(f"{check['salt']}:{i}".encode()).digest()
        i += 1
    return json.loads(bytes(a ^ b for a, b in zip(data, stream, strict=False)).decode("utf-8"))


def step_of(case: dict) -> dict:
    return {"id": "s", "type": case["type"], "config": {}, "key": case["key"], "scoring": {}}


@pytest.mark.parametrize("case", VECTORS, ids=lambda c: c["name"])
def test_shared_vectors_decode_to_the_key(case):
    assert decode(case["check"]) == case["key"]
    assert content.check_blob(case["check"]["salt"], case["key"]) == case["check"]  # deterministic


@pytest.mark.parametrize("case", VECTORS, ids=lambda c: c["name"])
def test_shared_vectors_right_and_wrong(case):
    for answer in case["right"]:
        assert content.score_step(step_of(case), answer) == 1.0, answer
    for answer in case["wrong"]:
        assert content.score_step(step_of(case), answer) != 1.0, answer


@pytest.mark.parametrize("case", VECTORS, ids=lambda c: c["name"])
@pytest.mark.parametrize(("misses", "score"), [(0, 1.0), (1, 0.8), (2, 0.6), (3, 0.4), (4, 0.0), (5, 0.0), (9, 0.0)])
def test_score_drops_with_each_try(case, misses, score):
    tries = [case["wrong"][i % len(case["wrong"])] for i in range(misses)] + [case["right"][0]]
    assert content.score_tries(step_of(case), tries) == score


@pytest.mark.parametrize("case", VECTORS, ids=lambda c: c["name"])
@pytest.mark.parametrize("misses", [1, 2, 3, 4])
def test_never_right_scores_zero(case, misses):
    assert content.score_tries(step_of(case), [case["wrong"][0]] * misses) == 0.0


def test_only_the_first_right_try_counts():
    step = step_of(VECTORS[0])
    assert content.score_tries(step, ["a", "b", "a"]) == 0.8


def _options(n: int) -> list[dict]:
    return [{"id": i, "label": i.upper()} for i in "abcd"[:n]]


def _shaped(kind: str, n: int) -> tuple[dict, object, object]:
    """A step of this kind with n options, a right answer and a wrong one (v2 shape)."""
    ids = [o["id"] for o in _options(n)]
    right = [[i, i] for i in ids]
    wrong = [[a, b] for a, b in zip(ids, ids[1:] + ids[:1], strict=True)]
    config, key, good, bad = {
        "single_choice": ({"options": _options(n)}, {"correct": ["a"]}, "a", "b"),
        "multi_choice": ({"options": _options(n)}, {"correct": ["a"]}, ["a"], ["b"]),
        "sequence_order": ({"items": _options(n)}, {"correct_order": ids}, ids, ids[::-1]),
        "match_pairs": ({"left": _options(n), "right": _options(n)}, {"pairs": right}, right, wrong),
    }[kind]
    return {"id": "s", "type": kind, "config": config, "key": key, "scoring": {}}, good, bad


KINDS = ["single_choice", "multi_choice", "sequence_order", "match_pairs"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(("misses", "score"), [(0, 1.0), (1, 0.0), (2, 0.0), (3, 0.0)])
def test_two_options_only_the_first_try_counts(kind, misses, score):
    step, good, bad = _shaped(kind, 2)
    assert content.score_tries(step, [bad] * misses + [good]) == score


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("n", [3, 4])
def test_more_than_two_options_still_give_80_on_the_second_try(kind, n):
    step, good, bad = _shaped(kind, n)
    assert content.score_tries(step, [bad, good]) == 0.8


def test_two_options_in_an_old_v1_step():
    step = {"id": "s", "type": "single_choice", "options": _options(2), "correct": ["a"]}
    assert content.score_tries(step, ["a"]) == 1.0
    assert content.score_tries(step, ["b", "a"]) == 0.0
    assert content.score_tries({**step, "options": _options(3)}, ["b", "a"]) == 0.8


@pytest.mark.parametrize("kind", ["numeric_input", "short_text"])
def test_typed_answers_are_not_two_option_questions(kind):
    case = next(c for c in VECTORS if c["type"] == kind)
    assert content.score_tries(step_of(case), [case["wrong"][0], case["right"][0]]) == 0.8


def test_tries_on_a_step_that_is_not_scored_are_ignored():
    step = step_of(VECTORS[0])
    assert content.score_tries({**step, "scoring": {"mode": "none"}}, ["b"]) is None
    assert content.score_tries({**step, "enabled": False}, ["b"]) is None
    assert content.score_tries(step, []) is None


@pytest.mark.parametrize("defs", [DEFS, V1_DEFS], ids=["v2", "v1"])
def test_every_seeded_scored_step_gets_a_check_that_matches_the_server(defs):
    checked = 0
    for slug, definition in defs.items():
        stored = {s["id"]: s for s in content.normalize(definition)["steps"]}
        wire = content.public_definition(definition)
        for step in wire["steps"]:
            assert ("check" in step) == content.is_scored(stored[step["id"]]), (slug, step["id"])
            if "check" not in step:
                continue
            checked += 1
            key = decode(step["check"])
            full = stored[step["id"]]["key"]
            assert key == {k: full[k] for k in key}, (slug, step["id"])
    assert checked > 10


def test_the_wire_never_carries_a_readable_key():
    for definition in DEFS.values():
        wire = content.public_definition(definition)
        for step in wire["steps"]:
            assert not set(step) & set(content._SECRET_FIELDS)


def test_public_definition_does_not_change_its_input():
    definition = copy.deepcopy(DEFS[SLUG])
    content.public_definition(definition)
    assert definition == DEFS[SLUG]


# ------------------------------------------------------------------------------------------------ through the API
def _scored_ids() -> list[str]:
    return list(correct_answers(SLUG))


def _wrong(step_id: str):
    return correct_answers(SLUG, wrong={step_id})[step_id]


def _open(parent, activities):
    kid = parent.add_child("K", "L1")
    s = start(parent.client, parent.headers, kid["id"], activities[SLUG]["id"]).json()
    return kid, s


def _submit(parent, session, **body):
    return parent.post(f"/v1/sessions/{session['id']}/submit", json={"duration_sec": 60, **body})


def test_the_session_definition_carries_the_check(parent, activities):
    _, s = _open(parent, activities)
    steps = {st["id"]: st for st in s["activity_definition"]["steps"]}
    right = correct_answers(SLUG)
    for sid in _scored_ids():
        assert decode(steps[sid]["check"])["correct"] == [right[sid]]


@pytest.mark.parametrize(("misses", "score"), [(0, 1.0), (1, 0.8), (2, 0.6), (3, 0.4), (4, 0.0)])
def test_submit_scores_by_the_try(parent, activities, database, misses, score):
    kid, s = _open(parent, activities)
    right = correct_answers(SLUG)
    tries = {sid: [_wrong(sid)] * misses + ([right[sid]] if misses < 4 else []) for sid in right}
    r = _submit(parent, s, answers={sid: t[-1] for sid, t in tries.items()}, tries=tries)
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["score"] == score
    for sid, t in tries.items():
        assert result["steps"][sid]["score"] == score and result["steps"][sid]["tries"] == len(t)
    with database["admin"].connect() as c:
        assert {row[0] for row in c.execute(text("select value from skill_evidence"))} == {score}


def test_tries_win_over_the_final_answer(parent, activities):
    """The final answer is the right one after two misses: the step must not score full marks."""
    _, s = _open(parent, activities)
    right = correct_answers(SLUG)
    sid = _scored_ids()[0]
    r = _submit(parent, s, answers=right, tries={sid: [_wrong(sid), _wrong(sid), right[sid]]})
    steps = r.json()["result"]["steps"]
    assert steps[sid]["score"] == 0.6
    assert all(v["score"] == 1.0 and "tries" not in v for k, v in steps.items() if k != sid)


def test_an_old_app_without_tries_is_scored_as_before(parent, activities):
    _, s = _open(parent, activities)
    r = _submit(parent, s, answers=correct_answers(SLUG))
    assert r.json()["result"]["score"] == 1.0
    assert all("tries" not in v for v in r.json()["result"]["steps"].values())


def test_an_empty_list_of_tries_falls_back_to_the_answer(parent, activities):
    _, s = _open(parent, activities)
    sid = _scored_ids()[0]
    r = _submit(parent, s, answers=correct_answers(SLUG), tries={sid: []})
    assert r.json()["result"]["steps"][sid]["score"] == 1.0


@pytest.mark.parametrize(
    "tries",
    [{"nope": ["o1"]}, {"s2": ["o1"] * 21}, {"s2": "o1"}, {"s2": ["x" * 70000]}, ["s2"]],
    ids=["unknown-step", "too-many", "not-a-list", "too-large", "not-a-map"],
)
def test_bad_tries_are_rejected(parent, activities, tries):
    _, s = _open(parent, activities)
    assert _submit(parent, s, answers=correct_answers(SLUG), tries=tries).status_code == 422


def test_a_retried_submit_keeps_the_first_score(parent, activities):
    _, s = _open(parent, activities)
    right = correct_answers(SLUG)
    sid = _scored_ids()[0]
    first = _submit(parent, s, answers=right, tries={sid: [_wrong(sid), right[sid]]})
    again = _submit(parent, s, answers=right, tries={sid: [right[sid]]})
    assert first.json()["result"] == again.json()["result"]
    assert again.json()["result"]["steps"][sid]["score"] == 0.8


def test_retries_lower_the_skill_rating(parent, activities, database):
    right = correct_answers(SLUG)
    scores = []
    for misses in (0, 1, 2, 3, 4):
        kid, s = _open(parent, activities)
        tries = {sid: [_wrong(sid)] * misses + ([right[sid]] if misses < 4 else []) for sid in right}
        _submit(parent, s, answers={sid: t[-1] for sid, t in tries.items()}, tries=tries)
        week_passes(database)
        rows = parent.get(f"/v1/children/{kid['id']}/mastery").json()
        scores.append(rows[0]["score"])
    assert scores == sorted(scores, reverse=True) and len(set(scores)) == 5 and scores[-1] == 0.0
