"""The pattern reader watches for requirements the model did not report."""

from conftest import posting

from eligible_roles.llm import Answer, Asker
from eligible_roles.reader import read
from eligible_roles.store import Store


class Says:
    def __init__(self, **claims: object) -> None:
        self.claims = claims

    def ask(self, *_: object) -> Answer:
        return Answer(dict(self.claims), 0.0)


def ask(text: str, **claims: object):
    return read(posting(text=text), Asker(Store(":memory:"), Says(**claims), 1.0))


def test_a_visa_sentence_the_model_skipped_becomes_a_doubt() -> None:
    line = "Visa sponsorship is not available at this time."
    assert ask(f"Build things.\n{line}").doubts == {"work_auth": line}


def test_a_reported_requirement_is_not_doubted_again() -> None:
    line = "We do not sponsor visas."
    got = ask(line, work_auth={"quote": line, "policy": "no_sponsorship"})
    assert got.doubts == {}
    assert got.reading.work_auth


def test_grades_and_us_enrolment_are_watched_too() -> None:
    assert ask("GPA of 3.0 or above").doubts == {"gpa": "GPA of 3.0 or above"}
    line = "Must be attending a degree program in the U.S."
    assert ask(line).doubts == {"school": line}


def test_preferences_and_boilerplate_raise_nothing() -> None:
    text = (
        "GPA of 3.5 is preferred.\nWe welcome people of any citizenship.\nJoin 40 US universities."
    )
    assert ask(text).doubts == {}
