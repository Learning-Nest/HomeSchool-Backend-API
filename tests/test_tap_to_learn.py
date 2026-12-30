"""tap_to_learn: stickers on a picture of an instruction step; tapping one tells the child about it. Not scored."""

import copy
import json
from pathlib import Path

import pytest

from app.services import content

DOC = json.loads((Path(__file__).parent / "vectors" / "scene-practice.stored.json").read_text(encoding="utf-8"))
ASSET = "00000000-0000-0000-0000-000000000099"


def sticker(i, **extra):
    return {"id": f"s{i}", "role": "sticker", "label": f"Place {i}", "info": f"Place {i} helps us.", **extra}


def doc(mutate=None):
    d = copy.deepcopy(DOC)
    step = {
        "id": "n1",
        "type": "instruction",
        "enabled": True,
        "prompt": "Our neighbourhood has many helpers.",
        "config": {"scene": {"scene_version": 1, "template": "tap_to_learn", "actors": [sticker(1, x=0.2, y=0.3), sticker(2), sticker(3)]}},
    }
    d["steps"].insert(0, step)
    if mutate:
        mutate(step["config"]["scene"], step)
    return d


def problems(mutate=None):
    return content.validate_activity(doc(mutate))


def rejected(mutate, expect):
    found = problems(mutate)
    assert any(expect in p for p in found), found


def test_a_valid_scene_has_no_problems():
    assert problems() == []


def test_the_scene_reaches_the_app_on_the_step_without_keys():
    wire = content.public_definition(content.normalize(doc()))
    step = wire["steps"][0]
    assert step["type"] == "instruction"
    assert step["text"] == "Our neighbourhood has many helpers."
    assert step["scene"]["template"] == "tap_to_learn"
    assert step["scene"]["actors"][0]["info"] == "Place 1 helps us."
    assert "key" not in step and "check" not in step


@pytest.mark.parametrize("n", [2, 5, 8])
def test_two_to_eight_stickers_are_valid(n):
    assert problems(lambda s, _: s.__setitem__("actors", [sticker(i) for i in range(n)])) == []


def test_one_sticker_is_not_enough():
    rejected(lambda s, _: s.__setitem__("actors", [sticker(1)]), "needs 2 to 8")


def test_nine_stickers_are_too_many():
    found = problems(lambda s, _: s.__setitem__("actors", [sticker(i) for i in range(9)]))
    assert found, found


def test_a_sticker_needs_info():
    def change(s, _):
        del s["actors"][1]["info"]

    assert problems(change)


def test_x_and_y_come_together():
    rejected(lambda s, _: s["actors"][1].__setitem__("x", 0.5), "both x and y")


@pytest.mark.parametrize("field,value", [("x", -0.1), ("x", 1.1), ("y", 2)])
def test_position_must_be_inside_the_picture(field, value):
    def change(s, _):
        s["actors"][0][field] = value

    assert problems(change)


def test_a_sticker_has_no_ref():
    rejected(lambda s, _: s["actors"][0].__setitem__("ref", "a"), "cannot have a ref")


def test_only_instruction_steps_may_have_it():
    def change(_, step):
        step["type"] = "reflection"

    assert problems(change)


def test_other_templates_cannot_use_stickers_or_info():
    d = copy.deepcopy(DOC)
    actor = next(a for s in d["steps"] if "scene" in s["config"] for a in s["config"]["scene"]["actors"])
    actor["info"] = "not here"
    assert any("only used by tap_to_learn" in p for p in content.validate_activity(d))
