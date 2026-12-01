import pytest

from app.service import parse_category


def test_parse_plain_json():
    assert parse_category('{"category": "furniture"}') == "furniture"


def test_parse_uppercase():
    assert parse_category('{"category": "FURNITURE"}') == "furniture"


def test_parse_code_fence():
    assert parse_category('```json\n{"category": "clothes"}\n```') == "clothes"


def test_parse_unknown():
    assert parse_category('{"category": "cars"}') == "other"


def test_parse_garbage():
    with pytest.raises(ValueError) as e:
        parse_category("Це схоже на меблі")
    assert str(e.value) == "Не вдалося розібрати відповідь моделі"
