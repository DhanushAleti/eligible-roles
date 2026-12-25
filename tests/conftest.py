from datetime import date

import pytest

from eligible_roles.models import Posting, Profile


@pytest.fixture
def me() -> Profile:
    """An invented third-year engineering student in India."""
    return Profile(
        country="IN",
        authorized_in=["IN"],
        citizen_of=["IN"],
        level="bachelor",
        field="Chemical Engineering",
        field_aliases=["engineering", "stem"],
        graduates="2028-05",
        available_from=date(2027, 5, 20),
        available_until=date(2027, 7, 31),
        languages=["English", "Hindi"],
    )


def posting(**kw: object) -> Posting:
    base = {
        "uid": "t:b:1",
        "source": "t",
        "board": "b",
        "company": "Acme",
        "title": "Data Intern",
        "url": "https://example.com/1",
        "locations": ["Bengaluru, India"],
        "text": "Join us.",
    }
    return Posting.model_validate(base | kw)
