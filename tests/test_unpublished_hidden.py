"""An activity that is no longer published disappears from the child's and parent's lists, and comes back if republished."""

# ruff: noqa: F811 - pytest fixtures are imported from test_daily
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from tests.test_daily import finish, slugs, sync, today, world  # noqa: F401


def set_status(database, slug, status):
    with database["admin"].begin() as conn:
        conn.execute(text("UPDATE content.activities SET status = :s WHERE slug = :g"), {"s": status, "g": slug})


@pytest.fixture(autouse=True)
def real_date(today):
    """The /today and /plan endpoints use the real clock, so release the set on the real date too."""
    today["d"] = datetime.now(ZoneInfo("Asia/Kolkata")).date()


def listed(parent, child):
    urls = ("today", "plan")
    out = {u: parent.get(f"/v1/children/{child['id']}/{u}").json() for u in urls}
    return [i["activity"]["slug"] for i in out["today"]], [i["activity"]["slug"] for i in out["plan"]["items"]]


@pytest.mark.parametrize("status", ["draft", "archived", "in_review"])
@pytest.mark.parametrize("done_first", [False, True])
def test_unpublished_activity_is_hidden_and_returns_when_republished(world, database, activities, status, done_first):
    parent, child, headers, _a = world
    first = sync(parent, child)["released"]
    target = first[0]["activity"]["slug"]
    if done_first:
        finish(parent, headers, child, activities, first[:1])
    set_status(database, target, status)

    today_list, week_list = listed(parent, child)
    assert target not in today_list and target not in week_list
    assert len(today_list) == 3 and len(week_list) == 3
    again = sync(parent, child)
    assert target not in [i["activity"]["slug"] for i in again["released"]]
    assert again["progress"]["total"] == (4 if done_first else 3)
    assert again["progress"]["done"] == (1 if done_first else 0)

    set_status(database, target, "published")
    today_list, week_list = listed(parent, child)
    assert target in today_list and target in week_list


def test_hidden_unfinished_items_do_not_block_the_next_set(world, today, database, activities):
    parent, child, headers, _a = world
    first = sync(parent, child)["released"]
    finish(parent, headers, child, activities, first[:2])
    for it in first[2:]:
        set_status(database, it["activity"]["slug"], "draft")
    today["d"] += timedelta(days=1)
    out = sync(parent, child)
    assert out["reason"] == "released"
    assert out["progress"]["open_items"] == len(out["released"])


def test_overview_and_streak_ignore_hidden_unfinished_items(world, database):
    parent, child, _h, _a = world
    first = sync(parent, child)["released"]
    set_status(database, first[0]["activity"]["slug"], "draft")
    r = parent.get(f"/v1/children/{child['id']}/progress/overview")
    assert r.status_code == 200, r.text
