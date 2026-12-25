import pytest

from eligible_roles.places import countries


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("Bengaluru, India", {"IN"}),
        ("Indianapolis, IN", {"US"}),  # a real bug in an earlier tool: this matched "India"
        ("Indiana", {"US"}),
        ("San Francisco, CA", {"US"}),
        ("Toronto, ON, CA", {"CA"}),
        ("London, UK", {"GB"}),
        ("London, Ontario", {"CA"}),
        ("New York, NY or London", {"US", "GB"}),
        ("Remote - US", {"US"}),
        ("Hong Kong", {"HK"}),
        ("Cambridge, MA", {"US"}),
        ("Hyderabad", {"IN"}),
        ("Remote", set()),
        ("Georgia, United States", {"US"}),
        ("IN-Lilly-Bengaluru", {"IN"}),
        ("Wien, Österreich", {"AT"}),
        ("Wrocław", {"PL"}),
        ("Dubai", {"AE"}),
        ("Aarhus", {"DK"}),
        ("contact us today", set()),  # the pronoun is not the country
        ("enrolled at a US university", {"US"}),
        ("", set()),
    ],
)
def test_countries(text: str, want: set[str]) -> None:
    assert countries(text) == want
