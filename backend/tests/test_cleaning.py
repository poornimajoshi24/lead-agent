import pytest

from app.cleaning import normalize_email, normalize_name, normalize_phone, parse_yes_no


@pytest.mark.parametrize("raw", [
    "+91 98765 43210", "+91-98765-43210", "919876543210", "09876543210",
    "9876543210", "(+91) 98765 43210", "0091 9876543210", " 98765 43210 ",
])
def test_phone_formats_all_become_one(raw):
    assert normalize_phone(raw) == "+919876543210"


@pytest.mark.parametrize("raw", [None, "", "12345", "+1 650 555 0123", "5876543210", "abc"])
def test_invalid_phone_is_none(raw):
    assert normalize_phone(raw) is None


def test_email_lowercased_and_trimmed():
    assert normalize_email("  Rahul.Sharma@GMAIL.com ") == "rahul.sharma@gmail.com"


@pytest.mark.parametrize("raw", [None, "", "not-an-email", "a@b", "a b@c.com"])
def test_invalid_email_is_none(raw):
    assert normalize_email(raw) is None


def test_name_cleaned():
    assert normalize_name("  rahul    SHARMA ") == "Rahul Sharma"


@pytest.mark.parametrize("raw,expected", [("Yes", True), ("haan", True), ("NO", False), ("maybe", None), (None, None)])
def test_yes_no(raw, expected):
    assert parse_yes_no(raw) is expected
