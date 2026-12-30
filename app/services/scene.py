"""Rules for ``config.scene`` that JSON Schema cannot express: a scene must agree with its step's options and key.

A scene only changes how a step is shown. The answer it produces has the step's own format, so scoring is unchanged.
It is sent to the app, so it never carries a key. Some answers are visible in it by design: how many counted pictures
there are (and so the result of a story sum), and the words of a word search.
"""

from __future__ import annotations

import unicodedata
from typing import Any

_DIRECTIONS = {"right": (0, 1), "down": (1, 0), "down_right": (1, 1)}
MAX_CHOICES = 8
MAX_PAIRS = 5
MAX_ORDER_ITEMS = 8
MAX_STORY_PICTURES = 24
MIN_STICKERS = 2
MAX_STICKERS = 8


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).strip().casefold()


def _duplicates(values: list[str]) -> bool:
    return len(values) != len(set(values))


def _refs(actors: list[dict[str, Any]], role: str, ids: list[str], what: str) -> list[str]:
    """Every id in ``ids`` is shown by exactly one actor of ``role``."""
    refs = [a.get("ref") for a in actors if a["role"] == role]
    if None in refs or sorted(refs) != sorted(ids):
        return [f"each {what} needs exactly one '{role}' picture whose ref is its id"]
    return []


def _only_roles(actors: list[dict[str, Any]], *roles: str) -> list[str]:
    out = []
    for a in actors:
        if a["role"] not in (*roles, "decoration"):
            out.append(f"picture {a['id']}: role '{a['role']}' is not used by this template")
        if a["role"] == "decoration" and "ref" in a:
            out.append(f"picture {a['id']}: a decoration cannot have a ref")
    return out


def _counting(step: dict[str, Any], actors: list[dict[str, Any]]) -> list[str]:
    out = _only_roles(actors, "counted")
    counted = [a for a in actors if a["role"] == "counted"]
    if len(counted) != 1:
        return out + ["count_and_tap needs exactly one 'counted' picture"]
    key = step.get("key", {})
    if counted[0]["count"] != key.get("answer"):
        out.append(f"the scene shows {counted[0]['count']} pictures but key.answer is {key.get('answer')}")
    if key.get("tolerance", 0) != 0:
        out.append("a counting scene needs key.tolerance 0")
    return out


def _choosing(step: dict[str, Any], actors: list[dict[str, Any]]) -> list[str]:
    ids = [o["id"] for o in step["config"].get("options", [])]
    out = _only_roles(actors, "choice") + _refs(actors, "choice", ids, "option")
    if len(ids) > MAX_CHOICES:
        out.append(f"a scene can show at most {MAX_CHOICES} choices")
    return out


def _sorting(step: dict[str, Any], scene: dict[str, Any]) -> list[str]:
    actors = scene["actors"]
    ids = [o["id"] for o in step["config"].get("options", [])]
    out = _only_roles(actors, "draggable") + _refs(actors, "draggable", ids, "option")
    bins = [b["id"] for b in scene["bins"]]
    if _duplicates(bins):
        out.append("bin ids must be unique")
    if scene["select_bin"] not in bins:
        out.append("select_bin must be one of the bin ids")
    if len(ids) > MAX_CHOICES:
        out.append(f"a scene can show at most {MAX_CHOICES} items to sort")
    return out


def _matching(step: dict[str, Any], actors: list[dict[str, Any]]) -> list[str]:
    left = [i["id"] for i in step["config"].get("left", [])]
    right = [i["id"] for i in step["config"].get("right", [])]
    out = _only_roles(actors, "draggable", "target")
    out += _refs(actors, "draggable", left, "left item") + _refs(actors, "target", right, "right item")
    if max(len(left), len(right)) > MAX_PAIRS:
        out.append(f"a matching scene can show at most {MAX_PAIRS} pairs")
    return out


def _ordering(step: dict[str, Any], actors: list[dict[str, Any]]) -> list[str]:
    ids = [i["id"] for i in step["config"].get("items", [])]
    out = _only_roles(actors, "draggable") + _refs(actors, "draggable", ids, "item")
    if len(ids) > MAX_ORDER_ITEMS:
        out.append(f"an ordering scene can show at most {MAX_ORDER_ITEMS} items")
    return out


def _learning(step: dict[str, Any], actors: list[dict[str, Any]]) -> list[str]:
    """tap_to_learn: stickers on a picture; tapping one tells the child about it. Nothing is answered or scored."""
    out = _only_roles(actors, "sticker")
    if step["type"] != "instruction":
        out.append("tap_to_learn is only for instruction steps")
    stickers = [a for a in actors if a["role"] == "sticker"]
    if not MIN_STICKERS <= len(stickers) <= MAX_STICKERS:
        out.append(f"tap_to_learn needs {MIN_STICKERS} to {MAX_STICKERS} 'sticker' pictures")
    for a in stickers:
        if not str(a.get("info", "")).strip():
            out.append(f"sticker {a['id']} needs 'info': what the child is told after tapping it")
        if "ref" in a:
            out.append(f"sticker {a['id']}: a sticker cannot have a ref")
        if ("x" in a) != ("y" in a):
            out.append(f"sticker {a['id']} needs both x and y, or neither")
    return out


def _story(step: dict[str, Any], scene: dict[str, Any]) -> list[str]:
    actors, story = scene["actors"], scene["story"]
    out = _only_roles(actors, "counted")
    counts = [a["count"] for a in actors if a["role"] == "counted"]
    operation = story["operation"]
    if operation == "add":
        if not 2 <= len(counts) <= 3:
            return out + ["an add story needs 2 or 3 'counted' pictures, one per group"]
        result = shown = sum(counts)
    else:
        if len(counts) != 1:
            return out + [f"a {operation} story needs exactly one 'counted' picture"]
        if operation == "take_away":
            if story["take"] > counts[0]:
                return out + [f"cannot take {story['take']} away from {counts[0]}"]
            result, shown = counts[0] - story["take"], counts[0]
        else:
            result = shown = counts[0] * story["groups"]
    if shown > MAX_STORY_PICTURES:
        out.append(f"a story can show at most {MAX_STORY_PICTURES} pictures")
    key = step.get("key", {})
    if result != key.get("answer"):
        out.append(f"the story comes to {result} but key.answer is {key.get('answer')}")
    if key.get("tolerance", 0) != 0:
        out.append("a story scene needs key.tolerance 0")
    return out


def _spells(cells: list[list[str]], entry: dict[str, Any]) -> bool:
    """True when whole cells, read from (row, col) in the given direction, spell the word."""
    dr, dc = _DIRECTIONS[entry["direction"]]
    r, c, word, built = entry["row"], entry["col"], _fold(entry["word"]), ""
    while r < len(cells) and c < len(cells[r]):
        built += _fold(cells[r][c])
        if built == word:
            return True
        if not word.startswith(built):
            return False
        r, c = r + dr, c + dc
    return False


def _word_search(step: dict[str, Any], scene: dict[str, Any], steps: dict[str, dict[str, Any]]) -> list[str]:
    cells, words = scene["grid"]["cells"], scene["words"]
    out: list[str] = []
    if len({len(row) for row in cells}) != 1:
        out.append("every grid row must have the same number of cells")
    ids = [w["step_id"] for w in words]
    if _duplicates(ids):
        out.append("a step can appear only once in a word search")
    if step["id"] not in ids:
        out.append("the word search must include its own step")
    if _duplicates([_fold(w["word"]) for w in words]):
        out.append("a word can be hidden only once")
    for w in words:
        if not _spells(cells, w):
            out.append(f"the grid does not spell '{w['word']}' at row {w['row']}, column {w['col']}")
        other = steps.get(w["step_id"])
        if other is None or other["type"] != "short_text" or not other.get("enabled", True):
            out.append(f"{w['step_id']} must be an enabled short_text step")
            continue
        if _fold(w["word"]) not in [_fold(a) for a in other.get("key", {}).get("accepted", [])]:
            out.append(f"'{w['word']}' is not an accepted answer of {w['step_id']}")
    return out


def scene_problems(definition: dict[str, Any]) -> list[str]:
    """Problems in the scenes of a v2 document that already passed JSON Schema."""
    steps = {s["id"]: s for s in definition["steps"]}
    problems: list[str] = []
    covered: dict[str, str] = {}
    for step in definition["steps"]:
        scene = step.get("config", {}).get("scene")
        if not scene:
            continue
        sid, template = step["id"], scene["template"]
        actors = scene.get("actors", [])
        found: list[str] = []
        if _duplicates([a["id"] for a in actors]):
            found.append("picture ids must be unique")
        if template == "tap_to_learn":
            pass  # nothing is answered, so there is no key and no scoring
        elif step.get("scoring", {}).get("mode") == "none" or (template == "word_search" and not step.get("key")):
            found.append("a scene needs an auto-scored step")
        if template != "tap_to_learn" and any(k in a for a in actors for k in ("info", "x", "y")):
            found.append("'info', 'x' and 'y' are only used by tap_to_learn")
        if template == "tap_to_learn":
            found += _learning(step, actors)
        elif template == "count_and_tap":
            found += _counting(step, actors)
        elif template in ("tap_to_choose", "pick_all"):
            found += _choosing(step, actors)
        elif template == "sort_into_groups":
            found += _sorting(step, scene)
        elif template == "drag_to_target":
            found += _matching(step, actors)
        elif template == "put_in_order":
            found += _ordering(step, actors)
        elif template == "story_math":
            found += _story(step, scene)
        elif template == "word_search":
            found += _word_search(step, scene, steps)
            for w in scene["words"]:
                other = w["step_id"]
                if other in covered:
                    found.append(f"{other} is already in the word search of {covered[other]}")
                covered.setdefault(other, sid)
                if other != sid and "scene" in steps.get(other, {}).get("config", {}):
                    found.append(f"{other} is in this word search, so it cannot have its own scene")
        problems += [f"{sid}: {p}" for p in found]
    return problems
