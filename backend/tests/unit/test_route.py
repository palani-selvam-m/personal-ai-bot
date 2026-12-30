"""The way a question takes along the team chart: one step at a time."""

import pytest

from assistant.domain.policies.team_chart import Chart, Place

LEVELS = [("ceo", "ceo", ""), ("spm", "spm", "ceo"), ("pm", "pm", "spm"), ("tl", "tl", "pm"),
          ("ann", "employee", "tl"), ("ben", "employee", "pm"), ("pm2", "pm", "spm"),
          ("tl2", "tl", "pm2")]  # fmt: skip


def chart(left=(), **moved):
    return Chart(
        {
            name: Place(name, name.title(), role, moved.get(name, leader), active=name not in left)
            for name, role, leader in LEVELS
        }
    )


def ids(places):
    return places if places is None else [p.user_id for p in places]


def test_the_way_down_goes_through_everyone_in_between():
    c = chart()
    assert ids(c.between("ceo", "ann")) == ["spm", "pm", "tl"]
    assert [c.first_step(p, "ann").user_id for p in ("ceo", "spm", "pm", "tl")] == [
        "spm", "pm", "tl", "ann",
    ]  # fmt: skip
    assert ids(c.between("pm", "ben")) == []  # nobody is in between
    assert c.leader("ann").user_id == "tl" and c.leader("ceo") is None


@pytest.mark.parametrize(
    ("one", "other", "next_"),
    [("pm", "tl", True), ("tl", "pm", True), ("pm", "ben", True), ("pm", "ann", False),
     ("ann", "pm", False), ("tl", "tl2", False), ("pm", "tl2", False), ("tl", "tl", False),
     ("tl", "nobody", False)],
)  # fmt: skip
def test_only_neighbours_are_next_to_each_other(one, other, next_):
    assert chart().is_next(one, other) is next_


def test_nobody_is_reached_upwards_or_in_another_branch():
    c = chart()
    for person, target in [("ann", "tl"), ("pm", "tl2"), ("pm", "pm2"), ("tl", "tl")]:
        assert c.between(person, target) is None and c.first_step(person, target) is None


def test_someone_who_left_is_skipped():
    c = chart(left=["tl"])
    assert c.is_next("pm", "ann") and c.leader("ann").user_id == "pm"
    assert c.first_step("spm", "ann").user_id == "pm"
    assert not c.is_next("pm", "tl")
    assert chart(left=["ann"]).first_step("pm", "ann") is None
    assert chart(left=["pm", "tl"]).is_next("spm", "ann")


def test_a_change_of_the_chart_changes_the_way():
    assert ids(chart(ann="tl2").between("spm", "ann")) == ["pm2", "tl2"]
    assert chart(ann="tl2").first_step("pm", "ann") is None


@pytest.mark.parametrize(
    ("person", "target", "may"),
    [("pm", "ann", True), ("spm", "ann", True), ("ceo", "ann", True), ("spm", "tl", True),
     ("tl", "ann", False), ("pm", "ben", False), ("pm", "tl2", False), ("ann", "pm", False),
     ("pm", "ceo", False)],
)  # fmt: skip
def test_who_may_skip_those_in_between(person, target, may):
    """Not needed where nobody is in between, so there it is not offered either."""
    assert chart().may_ask_directly(person, target) is may


def test_a_circle_in_the_data_ends():
    c = Chart({"a": Place("a", "A", "pm", "b"), "b": Place("b", "B", "tl", "a", active=False)})
    assert c.leader("a") is None and not c.is_next("a", "b")
