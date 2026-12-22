# -*- coding: utf-8 -*-
"""Тесты разбора версий и проверки ссылки обновления.

`cleaner_update` не был покрыт тестами вовсе, хотя там чистая логика:
сравнение версий решает, показать ли пользователю «есть обновление»,
а `safe_url` — не уведёт ли плашка на чужой адрес. Обе функции не трогают
диск и сеть, поэтому проверяются напрямую.
"""

import pytest

import cleaner_update as update


class TestParseVersion:
    @pytest.mark.parametrize("text,expected", [
        ("v1.5.0", (1, 5, 0)),
        ("1.5", (1, 5)),
        ("1.10.0", (1, 10, 0)),
        ("Swept 1.5.0 — new stuff", (1, 5, 0)),
        ("Release 2024-01-05 v1.5.0", (1, 5, 0)),
        ("1.5.0-beta.2", (1, 5, 0)),
        ("1.5.0.1", (1, 5, 0, 1)),
        ("v1.5.6.1", (1, 5, 6, 1)),
    ])
    def test_understands_common_shapes(self, text, expected):
        assert update.parse_version(text) == expected

    @pytest.mark.parametrize("text", ["", "garbage", None, "v", "no version here"])
    def test_rejects_non_versions(self, text):
        assert update.parse_version(text) == ()


class TestIsNewer:
    def test_numeric_not_lexicographic(self):
        # Строковое сравнение сказало бы, что "1.9.0" новее "1.10.0".
        assert update.is_newer("1.10.0", "1.9.0") is True

    def test_same_version_is_not_newer(self):
        assert update.is_newer("1.5.0", "1.5.0") is False

    def test_older_is_not_newer(self):
        assert update.is_newer("1.4.9", "1.5.0") is False

    def test_missing_parts_are_zero(self):
        assert update.is_newer("1.5.1", "1.5") is True
        assert update.is_newer("1.5", "1.5.0") is False

    def test_fourth_part_is_compared(self):
        # Патч-релиз 1.5.6.1 должен считаться новее 1.5.6, иначе плашка
        # обновления не покажется пользователям трёхчастной сборки.
        assert update.is_newer("1.5.6.1", "1.5.6") is True
        assert update.is_newer("1.5.6", "1.5.6.1") is False
        assert update.is_newer("1.5.6.1", "1.5.6.1") is False
        assert update.is_newer("1.5.6.2", "1.5.6.1") is True
        assert update.is_newer("1.6.0", "1.5.6.1") is True

    def test_empty_latest_is_never_newer(self):
        assert update.is_newer("", "1.5.0") is False


class TestSafeUrl:
    def test_keeps_github_https_link(self):
        url = "https://github.com/vladcodex/swept/releases/tag/v1.6.0"
        assert update.safe_url(url) == url

    @pytest.mark.parametrize("url", [
        "http://github.com/vladcodex/swept",      # не https
        "https://evil.example/swept",             # чужой хост
        "https://github.com.evil.example/swept",  # подделка хоста
        "javascript:alert(1)",
        "",
        None,
    ])
    def test_falls_back_to_releases_page(self, url):
        assert update.safe_url(url) == update.RELEASES_URL
