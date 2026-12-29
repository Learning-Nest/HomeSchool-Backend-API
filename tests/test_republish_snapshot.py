"""An activity that is unpublished, edited and published again must be checked against its NEW content."""

from __future__ import annotations

import json

from sqlalchemy import text

from tests.helpers import correct_answers, start

SLUG = "count-the-dogs"


def _add_step(definition: dict) -> dict:
    d = json.loads(json.dumps(definition))
    scored = next(s for s in d["steps"] if s["id"] == "s2")
    d["steps"].append({**json.loads(json.dumps(scored)), "id": "added"})
    return d


def _republish_with_new_step(admin, activity_id: str) -> None:
    base = f"/v1/admin/activities/{activity_id}"
    definition = admin.get(base).json()["definition"]
    for status in ("archived", "draft"):
        assert admin.post(f"{base}/status", json={"status": status}).status_code == 200
    r = admin.put(f"{base}/definition", json={"definition": _add_step(definition)})
    assert r.status_code == 200, r.text
    for status in ("in_review", "published"):
        r = admin.post(f"{base}/status", json={"status": status})
        assert r.status_code == 200, r.text


def _finish(parent, session: dict) -> None:
    answers = correct_answers(SLUG)
    answers["added"] = answers["s2"]
    r = parent.put(f"/v1/sessions/{session['id']}/autosave", json={"answers": answers})
    assert r.status_code == 200, r.text
    r = parent.post(f"/v1/sessions/{session['id']}/submit", json={"answers": answers, "duration_sec": 60})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "submitted"


def test_republishing_an_edited_activity_makes_a_new_version(parent, make_admin, activities):
    kid = parent.add_child("K", "L1")
    admin, a = make_admin(), activities[SLUG]
    assert start(parent.client, parent.headers, kid["id"], a["id"]).status_code == 201
    _republish_with_new_step(admin, a["id"])
    assert admin.get(f"/v1/admin/activities/{a['id']}").json()["version"] == 2
    _finish(parent, start(parent.client, parent.headers, kid["id"], a["id"]).json())


def test_republishing_unchanged_keeps_the_version(parent, make_admin, activities):
    admin, a = make_admin(), activities[SLUG]
    base = f"/v1/admin/activities/{a['id']}"
    for status in ("archived", "draft", "in_review", "published"):
        assert admin.post(f"{base}/status", json={"status": status}).status_code == 200
    assert admin.get(base).json()["version"] == 1


def test_a_copy_that_is_already_stale_is_repaired_when_a_child_opens_it(parent, activities, database):
    """Activities republished before the fix still have an old copy under their current version."""
    kid = parent.add_child("K", "L1")
    a = activities[SLUG]
    assert start(parent.client, parent.headers, kid["id"], a["id"]).status_code == 201
    with database["admin"].begin() as conn:
        current = conn.execute(
            text("select definition from content.activities where id = :id"), {"id": a["id"]}
        ).scalar_one()
        conn.execute(
            text("update content.activities set definition = cast(:d as jsonb) where id = :id"),
            {"d": json.dumps(_add_step(current)), "id": a["id"]},
        )
    s = start(parent.client, parent.headers, kid["id"], a["id"]).json()
    assert s["activity"]["version"] == 2
    _finish(parent, s)
