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
    full = ".".join(str(part) for part in version.VERSION_TUPLE)
    # VERSION — либо полная четырёхчастная строка, либо трёхчастная без
    # хвостового нуля (старый стиль "1.5.6" при tuple (1, 5, 6, 0)).
    assert full == version.VERSION or full == version.VERSION + ".0"


def test_interface_shows_the_same_version():
    assert i18n.t("app.version") == version.VERSION_TEXT


def test_update_fallback_uses_the_same_version():
    # current_version() отдаёт столько же чисел, сколько VERSION_TUPLE,
    # поэтому запасное значение — та же четырёхчастная версия.
    assert update.FALLBACK_VERSION == tuple(version.VERSION_TUPLE)


def test_current_version_parses_interface_string():
    # Кэш сбрасываем: тест может идти после смены языка в другом тесте.
    update.current_version.cache_clear()
    assert update.current_version() == tuple(version.VERSION_TUPLE)
    assert len(update.current_version()) == len(version.VERSION_TUPLE)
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
