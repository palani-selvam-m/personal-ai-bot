from assistant.domain.policies.access import worded
from assistant.domain.policies.goal import REST, find, is_marked, mark

GOAL = "Coordinate with the team.\n1) Who sent the invoice mail?\n2) What is delayed, and why?"


def without_marks(text):
    text = text.replace("[RESOLVED by Kim's agent] ", "").replace("[RESOLVED by Eli's agent] ", "")
    return text.replace(" [/RESOLVED]", "")


def test_only_what_is_answered_is_marked_and_every_word_stays():
    marked = mark(GOAL, ["who sent the invoice mail"], ["What is delayed"], "Kim's agent")
    assert "1) [RESOLVED by Kim's agent] Who sent the invoice mail [/RESOLVED]?" in marked
    assert without_marks(marked) == GOAL
    assert worded(GOAL, marked) == REST + marked and worded(GOAL, "") == GOAL


def test_the_next_one_adds_its_marks_to_those_before():
    once = mark(GOAL, ["Who sent the invoice mail"], ["why"], "Kim's agent")
    twice = mark(once, ["What is delayed", "the invoice mail"], ["why"], "Eli's agent")
    assert twice.count("[RESOLVED by") == 2 and without_marks(twice) == GOAL
    assert mark(once, ["Kim's agent"], ["why"], "Eli's agent") == once  # nothing inside a mark


def test_in_doubt_nothing_is_marked():
    assert mark(GOAL, ["who wrote the invoice"], ["why"], "Kim's agent") == ""  # not their words
    assert mark(GOAL, ["What is delayed, and why"], ["why"], "Kim's agent") == ""  # partly open
    assert mark(GOAL, ["why"], ["the Outlook connector"], "Kim's agent") == ""  # what is open?
    assert find("the date of A and the date of B", "the date") is None  # which of them?
    assert find(GOAL, " ?! ") is None and not is_marked(GOAL)


def test_a_name_cannot_break_the_marks():
    marked = mark(GOAL, ["why"], ["What is delayed"], "K]im\n[x's agent")
    assert is_marked(marked) and "[RESOLVED by K im x's agent] why [/RESOLVED]" in marked


def test_a_question_from_before_the_marks_is_still_understood():
    assert worded(GOAL, "- why").startswith("Answer only this:\n- why\n")
