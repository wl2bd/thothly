import pytest

from app.pipeline.numerals import spoken_figures


@pytest.mark.parametrize(("text", "figures"), [
    ("fifteen people", {"15"}),
    ("twenty-five years", {"25"}),
    ("a hundred and fifty pages", {"150"}),
    ("one hundred fifty-two", {"152"}),
    ("a dozen eggs, two dozen", {"12", "24"}),
    ("fifteen hundred", {"1500"}),
    ("two thousand and eight", {"2", "2008"}),
    ("fifteen million", {"15", "15000000"}),
    ("1.5 million", {"15", "1500000"}),
    ("three hundred and fifty thousand", {"350", "350000"}),
    ("two million three hundred thousand", {"2", "300", "2300000"}),
    ("nineteen forty-five", {"19", "45", "1945"}),
    ("nineteen oh five", {"19", "1905"}),
    ("twenty twenty-four", {"20", "24", "2024"}),
    ("the nineteen sixties", {"19", "60", "1960"}),
    ("the seventeenth century", {"17"}),
    ("fifteen and twenty", {"15", "20"}),
    ("twenty, thirty people", {"20", "30"}),
    ("a book and an idea", set()),
])
def test_english_figures(text, figures):
    assert spoken_figures(text, "en") == figures


@pytest.mark.parametrize(("text", "figures"), [
    ("quinze personnes", {"15"}),
    ("vingt et un", {"21"}),
    ("soixante-dix-neuf", {"79"}),
    ("quatre-vingt-dix-neuf", {"99"}),
    ("quatre-vingts ans", {"80"}),
    ("deux cent cinquante", {"250"}),
    ("mille neuf cent quarante-cinq", {"1", "1945"}),
    ("quinze millions", {"15", "15000000"}),
])
def test_french_figures(text, figures):
    assert spoken_figures(text, "fr") == figures


def test_another_language_is_left_to_its_digits():
    assert spoken_figures("six million", "de") == set()


def test_a_text_in_an_unknown_language_is_read_in_both():
    assert {"15", "92"} <= spoken_figures("fifteen, quatre-vingt-douze", None)
