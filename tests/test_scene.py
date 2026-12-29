"""config.scene: must agree with the step's options and key, reach the app without keys, and never change scoring."""

import copy
import json
from pathlib import Path

import pytest

from app.config import get_settings
from app.services import content, images
from tests.helpers import start
from tests.test_educators import new_draft
from tests.test_images import png, upload

DOC = json.loads((Path(__file__).parent / "vectors" / "scene-practice.stored.json").read_text(encoding="utf-8"))
ANSWERS = {
    "q1": 5,
    "q2": "a",
    "q3": ["a", "b"],
    "q4": ["a", "b"],
    "q5": [["l1", "r1"], ["l2", "r2"]],
    "q6": "cat",
    "q7": "cow",
    "q8": ["i1", "i2", "i3"],
    "q9": 5,
}


def check(mutate=None):
    d = copy.deepcopy(DOC)
    if mutate:
        mutate({s["id"]: s for s in d["steps"]}, d)
    return content.validate_activity(d)


def scene(steps, sid):
    return steps[sid]["config"]["scene"]


def rejected(mutate, expect):
    problems = check(mutate)
    assert any(expect in p for p in problems), problems


def test_the_example_is_valid():
    assert check() == []


# ------------------------------------------------------------------------------------------------ counting
@pytest.mark.parametrize("n", range(2, 13))
def test_every_allowed_count_matching_the_key_is_valid(n):
    def change(s, _):
        scene(s, "q1")["actors"][0]["count"] = n
        s["q1"]["key"]["answer"] = n

    assert check(change) == []


@pytest.mark.parametrize("shown,answer", [(5, 4), (5, 6), (2, 12), (12, 2), (5, 5.5)])
def test_count_must_equal_key(shown, answer):
    def change(s, _):
        scene(s, "q1")["actors"][0]["count"] = shown
        s["q1"]["key"]["answer"] = answer

    rejected(change, "key.answer is")


def test_counting_allows_no_tolerance():
    rejected(lambda s, _: s["q1"]["key"].update(tolerance=1), "tolerance 0")


def test_counting_needs_exactly_one_counted_picture():
    rejected(
        lambda s, _: scene(s, "q1")["actors"].append({"id": "z", "role": "counted", "label": "pear", "count": 2}),
        "exactly one 'counted'",
    )
    rejected(
        lambda s, _: scene(s, "q1").update(actors=[{"id": "z", "role": "decoration", "label": "tree"}]),
        "exactly one 'counted'",
    )


@pytest.mark.parametrize("sid", ["q1", "q2", "q3", "q4", "q5"])
def test_decorations_are_allowed_but_cannot_stand_for_an_answer(sid):
    deco = {"id": "deco", "role": "decoration", "label": "tree"}
    assert check(lambda s, _: scene(s, sid)["actors"].append(dict(deco))) == []
    rejected(lambda s, _: scene(s, sid)["actors"].append({**deco, "ref": "a"}), "cannot have a ref")


@pytest.mark.parametrize("sid", ["q1", "q2", "q3", "q4", "q5"])
def test_picture_ids_must_be_unique(sid):
    rejected(
        lambda s, _: scene(s, sid)["actors"].append({"id": "a1", "role": "decoration", "label": "x"}),
        "picture ids must be unique",
    )


@pytest.mark.parametrize("sid", ["q1", "q2", "q3", "q4", "q5"])
def test_scene_needs_a_scored_step(sid):
    rejected(lambda s, _: s[sid].update(scoring={"mode": "none"}), "auto-scored")


@pytest.mark.parametrize(
    "sid,role", [("q1", "choice"), ("q2", "draggable"), ("q3", "target"), ("q4", "choice"), ("q5", "choice")]
)
def test_wrong_role_for_template(sid, role):
    rejected(lambda s, _: scene(s, sid)["actors"].append({"id": "z", "role": role, "label": "z"}), "is not used by")


# ------------------------------------------------------------------------------------------------ choose / sort / match
@pytest.mark.parametrize("sid", ["q2", "q3", "q4", "q5"])
@pytest.mark.parametrize("breakage", ["missing", "unknown", "twice", "no_ref"])
def test_each_option_has_exactly_one_picture(sid, breakage):
    def change(s, _):
        actors = scene(s, sid)["actors"]
        if breakage == "missing":
            actors.pop(0)
        elif breakage == "unknown":
            actors[0]["ref"] = "zz"
        elif breakage == "twice":
            actors.append({**actors[0], "id": "z"})
        else:
            del actors[0]["ref"]

    rejected(change, "needs exactly one")


def test_select_bin_and_bin_ids():
    rejected(lambda s, _: scene(s, "q4").update(select_bin="maybe"), "select_bin")
    rejected(lambda s, _: scene(s, "q4")["bins"][1].update(id="yes"), "bin ids must be unique")


@pytest.mark.parametrize("n,ok", [(4, True), (5, True), (6, False), (8, False)])
def test_matching_pair_limit(n, ok):
    def change(s, _):
        cfg = s["q5"]["config"]
        cfg["left"] = [{"id": f"l{i}", "label": f"l{i}"} for i in range(n)]
        cfg["right"] = [{"id": f"r{i}", "label": f"r{i}"} for i in range(n)]
        s["q5"]["key"]["pairs"] = [[f"l{i}", f"r{i}"] for i in range(n)]
        cfg["scene"]["actors"] = [
            {"id": f"{side}{i}", "role": role, "label": "x", "ref": f"{side}{i}"}
            for side, role in (("l", "draggable"), ("r", "target"))
            for i in range(n)
        ]

    assert (check(change) == []) is ok


# ------------------------------------------------------------------------------------------------ word search
@pytest.mark.parametrize("field,value", [("row", 1), ("col", 1), ("direction", "down"), ("word", "CATS")])
def test_grid_must_spell_the_word(field, value):
    rejected(lambda s, _: scene(s, "q6")["words"][0].update({field: value}), "does not spell")


@pytest.mark.parametrize(
    "direction,cells",
    [
        ("right", [(0, 0), (0, 1), (0, 2)]),
        ("down", [(0, 0), (1, 0), (2, 0)]),
        ("down_right", [(0, 0), (1, 1), (2, 2)]),
        ("right", [(3, 1), (3, 2), (3, 3)]),
    ],
)
def test_each_direction_and_the_grid_edge(direction, cells):
    def change(s, _):
        grid = [["X"] * 4 for _ in range(4)]
        for (r, c), letter in zip(cells, "CAT", strict=True):
            grid[r][c] = letter
        sc = scene(s, "q6")
        sc["grid"]["cells"] = grid
        sc["words"] = [{"step_id": "q6", "word": "cat", "row": cells[0][0], "col": cells[0][1], "direction": direction}]

    assert check(change) == []


def test_a_shorter_word_the_step_does_not_accept_is_refused():
    rejected(lambda s, _: scene(s, "q6")["words"][0].update(word="CA"), "not an accepted answer")


def test_word_may_not_run_off_the_grid():
    rejected(lambda s, _: scene(s, "q6")["words"][0].update(col=2), "does not spell")


def test_hindi_word_uses_one_cell_per_written_character():
    def change(s, _):
        sc = scene(s, "q6")
        sc["grid"]["cells"] = [["गा", "य", "क", "ख"]] + [["क"] * 4 for _ in range(3)]
        sc["words"] = [{"step_id": "q6", "word": "गाय", "row": 0, "col": 0, "direction": "right"}]
        s["q6"]["key"]["accepted"] = ["गाय"]

    assert check(change) == []


def test_ragged_grid():
    rejected(lambda s, _: scene(s, "q6")["grid"]["cells"][3].append("X"), "same number of cells")


def test_word_search_step_rules():
    rejected(lambda s, _: scene(s, "q6")["words"][1].update(step_id="q6"), "only once in a word search")
    rejected(lambda s, _: scene(s, "q6")["words"].pop(0), "include its own step")
    rejected(lambda s, _: scene(s, "q6")["words"][1].update(step_id="nope"), "enabled short_text")
    rejected(lambda s, _: scene(s, "q6")["words"][1].update(step_id="q1"), "enabled short_text")
    rejected(lambda s, _: s["q7"].update(enabled=False), "enabled short_text")
    rejected(lambda s, _: s["q7"]["key"].update(accepted=["ox"]), "not an accepted answer")


def test_the_same_word_cannot_be_hidden_twice():
    def change(s, _):
        scene(s, "q6")["words"][1].update(word="cat", direction="right")
        s["q7"]["key"]["accepted"] = ["cat"]

    rejected(change, "only once")


def test_covered_step_cannot_have_its_own_scene():
    def change(s, _):
        s["q7"]["config"] = {"scene": copy.deepcopy(scene(s, "q6"))}

    rejected(change, "cannot have its own scene")


# ------------------------------------------------------------------------------------------------ wire and scoring
def test_wire_shape_carries_the_scene_and_no_keys():
    wire = content.public_definition(DOC)
    for stored, sent in zip(DOC["steps"], wire["steps"], strict=True):
        assert sent.get("scene") == stored["config"].get("scene")
        assert not {"key", "correct", "answer", "accepted", "pairs", "correct_order", "skills"} & set(sent)
    for s in wire["steps"]:
        text = json.dumps(s.get("scene", {}))
        assert not any(f'"{k}"' in text for k in ("key", "correct", "pairs", "answer", "accepted"))


@pytest.mark.parametrize("sid", list(ANSWERS))
def test_scene_does_not_change_scoring(sid):
    with_scene = next(s for s in DOC["steps"] if s["id"] == sid)
    plain = copy.deepcopy(with_scene)
    plain["config"].pop("scene", None)
    for answer in (ANSWERS[sid], "zzz", 0, [], None):
        assert content.score_step(with_scene, answer) == content.score_step(plain, answer)
    assert content.score_step(with_scene, ANSWERS[sid]) == 1.0


@pytest.mark.parametrize("sid", list(ANSWERS))
def test_activities_without_scenes_are_unaffected(sid):
    d = copy.deepcopy(DOC)
    for s in d["steps"]:
        s["config"].pop("scene", None)
    assert content.validate_activity(d) == []
    sent = next(s for s in content.public_definition(d)["steps"] if s["id"] == sid)
    assert "scene" not in sent


# ------------------------------------------------------------------------------------------------ picture limits
def test_image_limits_depend_on_having_a_scene():
    s = get_settings()
    assert images.image_limits(DOC) == (s.asset_max_per_scene_activity, s.asset_max_bytes_per_scene_activity)
    plain = {"steps": [{"id": "a", "config": {}}, {"id": "b"}]}
    for definition in (plain, {}, None):
        assert images.image_limits(definition) == (s.asset_max_per_activity, s.asset_max_bytes_per_activity)


def test_scene_pictures_are_in_the_manifest_list():
    d = copy.deepcopy(DOC)
    bg = "00000000-0000-0000-0000-0000000000aa"
    d["steps"][0]["config"]["scene"]["background"] = {"image": {"asset": bg, "alt": "a farm"}}
    assert sorted(images.asset_ids_in(d)) == ["00000000-0000-0000-0000-000000000001", bg]


def _draft_doc(a):
    d = copy.deepcopy(DOC)
    d["slug"] = a["slug"]
    del d["steps"][0]["config"]["scene"]["actors"][0]["image"]
    return d


def test_upload_limit_is_higher_once_a_scene_is_saved(make_admin, monkeypatch):
    edu = make_admin("educator")
    a = new_draft(edu)
    s = get_settings()
    monkeypatch.setattr(s, "asset_max_per_activity", 1)
    monkeypatch.setattr(s, "asset_max_per_scene_activity", 3)
    assert upload(edu, a["id"], png(color=(250, 0, 0))).status_code == 201
    assert upload(edu, a["id"], png(color=(0, 250, 0))).status_code == 413
    r = edu.put(f"/v1/admin/activities/{a['id']}/definition", json={"definition": _draft_doc(a)})
    assert r.status_code == 200, r.text
    assert upload(edu, a["id"], png(color=(0, 250, 0))).status_code == 201
    assert upload(edu, a["id"], png(color=(0, 0, 250))).status_code == 201
    assert upload(edu, a["id"], png(color=(250, 250, 0))).status_code == 413


def test_saving_a_scene_that_disagrees_with_its_key_is_refused(make_admin):
    edu = make_admin("educator")
    a = new_draft(edu)
    d = _draft_doc(a)
    d["steps"][0]["config"]["scene"]["actors"][0]["count"] = 7
    r = edu.put(f"/v1/admin/activities/{a['id']}/definition", json={"definition": d})
    assert r.status_code == 422 and any("key.answer" in p for p in r.json()["error"]["problems"]), r.text


def test_published_scene_activity_reaches_the_app_and_scores(make_admin, parent):
    admin = make_admin()
    d = copy.deepcopy(DOC)
    del d["steps"][0]["config"]["scene"]["actors"][0]["image"]
    body = {"version": "scene.test", "activities": [d], "dry_run": False, "auto_publish": True}
    r = admin.post("/v1/admin/content/bundle", json=body)
    assert r.status_code == 200 and r.json()["ok"], r.text
    aid = admin.get("/v1/admin/activities", params={"q": "scene examples"}).json()[0]["id"]
    kid = parent.add_child("K", "L1")
    s = start(parent.client, parent.headers, kid["id"], aid).json()
    assert '"scene"' in json.dumps(s) and '"accepted"' not in json.dumps(s)
    done = parent.post(f"/v1/sessions/{s['id']}/submit", json={"answers": ANSWERS, "duration_sec": 90})
    assert done.status_code == 200, done.text


# ------------------------------------------------------------------------------------------------ put in order
@pytest.mark.parametrize("breakage", ["missing", "duplicate", "unknown"])
def test_every_item_to_order_has_exactly_one_picture(breakage):
    def change(s, _):
        actors = scene(s, "q8")["actors"]
        if breakage == "missing":
            actors.pop()
        elif breakage == "duplicate":
            actors[1]["ref"] = actors[0]["ref"]
        else:
            actors[0]["ref"] = "i9"

    rejected(change, "exactly one 'draggable'")


@pytest.mark.parametrize("n,ok", [(8, True), (9, False)])
def test_ordering_item_limit(n, ok):
    def change(s, _):
        s["q8"]["config"]["items"] = [{"id": f"i{k}", "label": str(k)} for k in range(n)]
        s["q8"]["key"]["correct_order"] = [f"i{k}" for k in range(n)]
        scene(s, "q8")["actors"] = [{"id": f"a{k}", "role": "draggable", "label": str(k), "ref": f"i{k}"} for k in range(n)]

    assert (check(change) == []) is ok


# ------------------------------------------------------------------------------------------------ story sums
def story(operation, counts, answer, **extra):
    def change(s, _):
        sc = scene(s, "q9")
        sc["story"] = {"operation": operation, **extra}
        sc["actors"] = [{"id": f"a{k}", "role": "counted", "label": "apple", "count": c} for k, c in enumerate(counts)]
        s["q9"]["key"]["answer"] = answer

    return change


@pytest.mark.parametrize(
    "change",
    [
        story("add", [1, 1], 2),
        story("add", [3, 2, 4], 9),
        story("add", [12, 12], 24),
        story("take_away", [5], 3, take=2),
        story("take_away", [5], 0, take=5),
        story("equal_groups", [4], 12, groups=3),
        story("equal_groups", [4], 24, groups=6),
    ],
)
def test_valid_stories(change):
    assert check(change) == []


@pytest.mark.parametrize(
    "change,expect",
    [
        (story("add", [3, 2], 6), "comes to 5"),
        (story("add", [5], 5), "2 or 3"),
        (story("add", [1, 1, 1, 1], 4), "2 or 3"),
        (story("add", [12, 12, 1], 25), "at most 24"),
        (story("take_away", [3], 0, take=4), "cannot take"),
        (story("take_away", [5, 2], 3, take=2), "exactly one 'counted'"),
        (story("take_away", [5], 2, take=2), "comes to 3"),
        (story("equal_groups", [5], 25, groups=5), "at most 24"),
        (story("equal_groups", [4], 7, groups=3), "comes to 12"),
    ],
)
def test_stories_that_disagree_are_refused(change, expect):
    rejected(change, expect)


def test_a_story_allows_no_tolerance():
    rejected(lambda s, _: s["q9"]["key"].update(tolerance=1), "tolerance 0")


def test_order_and_story_steps_offer_instant_checks():
    sent = {s["id"]: s for s in content.public_definition(DOC)["steps"]}
    assert "check" in sent["q8"] and "check" in sent["q9"]
