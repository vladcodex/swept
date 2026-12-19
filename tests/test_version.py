# -*- coding: utf-8 -*-
"""Тесты версии и её единственного источника.

Раньше номер версии жил в пяти местах (i18n ×2, build.py, setup.iss,
fallback в cleaner_backup), и подъём версии требовал помнить о каждом.
Теперь источник один — cleaner_version.py, — а эти тесты следят, чтобы
копии не разошлись молча.
"""

import os
import re

import cleaner_i18n as i18n
import cleaner_update as update
import cleaner_version as version


def test_version_text_matches_tuple():
    assert version.VERSION_TEXT == "v" + version.VERSION
    assert ".".join(str(part) for part in version.VERSION_TUPLE[:3]) == version.VERSION


def test_interface_shows_the_same_version():
    assert i18n.t("app.version") == version.VERSION_TEXT


def test_update_fallback_uses_the_same_version():
    # current_version() всегда отдаёт три числа (как parse_version), поэтому
    # запасное значение — первые три части четырёхчастной версии exe.
    assert update.FALLBACK_VERSION == version.VERSION_TUPLE[:3]


def test_current_version_parses_interface_string():
    # Кэш сбрасываем: тест может идти после смены языка в другом тесте.
    update.current_version.cache_clear()
    assert update.current_version() == version.VERSION_TUPLE[:3]
    assert len(update.current_version()) == 3
    update.current_version.cache_clear()


def test_installer_version_matches():
    """Inno Setup нельзя прочитать из Python — проверяем текстом."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "installer", "setup.iss")
    with open(path, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    found = re.search(r'#define\s+MyAppVersion\s+"([^"]+)"', text)
    assert found, "MyAppVersion не найден в setup.iss"
    assert found.group(1) == version.VERSION


def test_build_check_accepts_current_tree():
    import build
    assert build.check_installer_version() == ""
