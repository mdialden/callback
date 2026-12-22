"""Pay is shown in one readable style, and never with words that belong to the sentence around it."""
import pytest

from callback import pay
from callback.score import effective_policy, parse_pay, score_all

CASES = [
    ("is $140K-$170K", "US", "$140,000 to $170,000 a year"),
    ("of $88,000-$95,000", "US", "$88,000 to $95,000 a year"),
    ("USD 169000.0-229000.0 yearly", "US", "$169,000 to $229,000 a year"),
    ("USD 120000-140000 annual", "US", "$120,000 to $140,000 a year"),
    ("USD 120000-140000 annual", "CA", "US$120,000 to US$140,000 a year"),
    ("CAD 25-30 hourly", "CA", "$25 to $30 an hour"),
    ("$22.00-$24.50 per hour", "US", "$22 to $24.50 an hour"),
    ("up to $60,000", "US", "up to $60,000 a year"),
    ("USD None-95000 yearly", "US", "up to $95,000 a year"),
    ("$45,000+", "US", "from $45,000 a year"),
    ("$140-$170K", "US", "$140,000 to $170,000 a year"),
    ("45.000 € - 55.000 € per year", "DE", "€45,000 to €55,000 a year"),
    ("£11.44 an hour", "GB", "£11.44 an hour"),
    ("$88,000 per year, 401k and bonus", "US", "$88,000 a year"),
    ("$1,600 bi-weekly", "US", "$1,600 every two weeks"),
    ("52000-61000 (estimated)", "US", "$52,000 to $61,000 a year (estimated)"),
    ("Competitive", "GB", "Competitive"),
    ("nan-nan", "US", ""), ("USD None-None", "US", ""), (None, None, ""),
]


@pytest.mark.parametrize("text,country,want", CASES)
def test_one_style(text, country, want):
    assert pay.show(text, country) == want
    assert pay.show(want, country) == want, "writing it again changes nothing"


def test_scores_read_the_tidy_pay_the_same():
    for text, country, want in CASES:
        if want.startswith(("$", "£", "€")) and "K" not in str(text) and "two weeks" not in want and "€" not in want:
            assert parse_pay(want)[0] == parse_pay(text.replace("401k", ""))[0], text


def test_pay_from_the_posting_text_has_no_stray_words():
    pol = effective_policy({}, {"families": [{"name": "m", "titles": ["Marketing Manager"]}]}, {}, [])
    jobs = [{"title": "Marketing Manager", "company": "A", "country": "US", "url": "https://example.com/1",
             "description": "The salary range for this role is $140K-$170K. Apply."},
            {"title": "Marketing Manager", "company": "B", "country": "US", "url": "https://example.com/2",
             "description": "Pay range of $88,000-$95,000."},
            {"title": "Marketing Manager", "company": "C", "country": "US", "url": "https://example.com/3", "pay": "USD 169000.0-229000.0 yearly"}]
    kept, dropped = score_all(jobs, pol)
    got = {r["company"]: r for r in kept + dropped}
    assert got["A"]["pay"] == "$140,000 to $170,000 a year" and got["B"]["pay"] == "$88,000 to $95,000 a year"
    assert got["C"]["pay"] == "$169,000 to $229,000 a year" and got["C"]["pay_text"] == "USD 169000.0-229000.0 yearly"


def test_pay_from_amounts():
    assert pay.of({"pay_min": 52000, "pay_max": "60000", "currency": "USD", "pay_unit": "yearly", "country": "US"}) == "$52,000 to $60,000 a year"
    assert pay.of({"pay_min": "", "pay_max": None}) == ""
