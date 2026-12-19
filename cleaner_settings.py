#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
r"""
cleaner_settings.py — ХРАНЕНИЕ НАСТРОЕК ПРОГРАММЫ В РЕЕСТРЕ WINDOWS.

Идея (как в Reg Organizer)
--------------------------
Настройки живут в ветке реестра
    HKEY_CURRENT_USER\Software\Swept
в строковом параметре `Language` (значения "ru" / "en"). Читаем при старте,
пишем сразу при смене языка — без файлов и без перезапуска.

Почему реестр, а не файл
------------------------
    * HKCU не требует прав администратора — пишет обычный пользователь;
    * настройка привязана к пользователю, а не к папке с программой
      (exe можно перенести, язык останется);
    * не остаётся мусора рядом с exe в Program Files, куда писать нельзя.

Запасные варианты
-----------------
    * Если `winreg` недоступен (не Windows, юнит-тесты) — используется
      обычный JSON-файл рядом с программой.
    * Если параметра в реестре ещё нет, но есть старый settings.json
      (версии до 1.1), значение из него переносится в реестр один раз.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

try:
    import winreg
except ImportError:  # pragma: no cover - не Windows
    winreg = None

# Ветка и параметр, где хранится язык интерфейса.
REG_PATH = r"Software\Swept"
REG_VALUE_LANGUAGE = "Language"

# Язык по умолчанию, если в реестре ничего нет.
DEFAULT_LANGUAGE = "ru"

# Допустимые коды языков (совпадают с ключами cleaner_i18n.STRINGS).
SUPPORTED_LANGUAGES = ("ru", "en")

# Имя маркера портативной сборки — лежит рядом с exe. Наличие этого файла
# (или переменной окружения SWEPT_PORTABLE=1) переключает хранение настроек
# с реестра Windows на локальный settings.json рядом с программой, чтобы
# приложение можно было запускать с флешки без следов на машине.
PORTABLE_MARKER = "swept.portable"


def is_portable() -> bool:
    """True, если запущена портативная сборка.

    Определяется по маркеру рядом с exe (swept.portable) или переменной
    окружения SWEPT_PORTABLE=1. В обычном (не собранном) запуске это False,
    поэтому разработка/отладка не затрагиваются.
    """
    if os.environ.get("SWEPT_PORTABLE") == "1":
        return True
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        if os.path.isfile(os.path.join(exe_dir, PORTABLE_MARKER)):
            return True
    return False


def _json_path() -> str:
    """Путь к settings.json рядом с программой (запасной вариант хранения)."""
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "settings.json")


def _export_value(value):
    """Привести значение настройки к JSON-совместимому виду."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (bytes, bytearray)):
        return "hex:" + bytes(value).hex()
    return str(value)


class Settings:
    """
    Настройки приложения: реестр Windows, при недоступности — JSON-файл.

    Использование:
        settings = Settings()
        settings.get_language()          # "ru" по умолчанию
        settings.set_language("en")      # сразу пишется в реестр
    """

    def __init__(self, reg_path: str = REG_PATH):
        self.reg_path = reg_path
        self._cache = {}

    # ------------------------------------------------------------------ реестр
    def _read_registry(self, name: str):
        """Читает строковый параметр из реестра. None — нет ключа/значения."""
        if winreg is None:
            return None
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.reg_path,
                                0, winreg.KEY_READ) as key:
                value, kind = winreg.QueryValueEx(key, name)
        except OSError:
            # Нет ветки, нет параметра или нет доступа — считаем, что значения нет.
            return None
        if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
            return None
        return str(value)

    def _write_registry(self, name: str, value: str) -> bool:
        """Пишет строковый параметр в реестр. True — запись удалась."""
        if winreg is None:
            return False
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, self.reg_path,
                                    0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))
            return True
        except OSError:
            # Реестр недоступен (политика, урезанная система) — не падаем.
            return False

    # ------------------------------------------------------------------- файл
    def _read_file(self) -> dict:
        """Читает JSON-файл настроек (запасной вариант и миграция)."""
        try:
            with open(_json_path(), "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    def _write_file(self, name: str, value) -> bool:
        """
        Пишет значение в JSON-файл, сохраняя остальные ключи.

        Запись атомарная: сначала во временный файл рядом, затем os.replace
        поверх старого. Прямая запись "в лоб" сначала обрезает файл, поэтому
        обрыв питания или падение в этот момент оставили бы пустой settings.json
        — а читатель на битом JSON возвращает {}, то есть настройки пропали бы
        все сразу. os.replace в пределах одного каталога атомарен.

        Имя временного файла даёт mkstemp: O_EXCL плюс непредсказуемый суффикс.
        Раньше он назывался "<settings.json>.tmp" и открывался обычным
        open("w") — заранее созданная ссылка с этим именем увела бы запись в
        чужой файл, а в портативном режиме рядом с exe пишет процесс с правами
        администратора. mkstemp на существующее имя не откроется вовсе.
        """
        path = _json_path()
        data = self._read_file()
        data[name] = value
        directory = os.path.dirname(path) or "."
        handle = None
        tmp_path = ""
        try:
            fd, tmp_path = tempfile.mkstemp(
                dir=directory, prefix=".settings-", suffix=".tmp")
            handle = os.fdopen(fd, "w", encoding="utf-8")
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            handle = None
            os.replace(tmp_path, path)
            tmp_path = ""
            return True
        except Exception:
            if handle is not None:
                try:
                    handle.close()
                except OSError:
                    pass
            # Временный файл мог остаться — убираем, чтобы не копился мусор.
            if tmp_path:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            return False

    # --------------------------------------------------------------- публично
    def get(self, name: str, default: str = "") -> str:
        """Строковая настройка: сначала реестр, потом файл, потом default.

        В портативной сборке реестр не используется — только локальный файл.
        Ключ кеша приводится к нижнему регистру: "Language" и "language" —
        одна и та же настройка, а не две независимые записи.
        """
        cache_key = name.lower()
        if cache_key in self._cache:
            return self._cache[cache_key]
        if is_portable():
            # Портативная сборка: настройки живут в settings.json рядом с exe.
            file_data = self._read_file()
            value = file_data.get(name)
            if value is None:
                value = file_data.get(cache_key)
            if isinstance(value, str) and value:
                self._cache[cache_key] = value
                return value
            return default
        value = self._read_registry(name)
        if value is None:
            file_data = self._read_file()
            # В старом settings.json ключ записан строчными ("language"),
            # в реестре — "Language", поэтому ищем без учёта регистра.
            file_value = file_data.get(name)
            if file_value is None:
                file_value = file_data.get(cache_key)
            if isinstance(file_value, str) and file_value:
                # Переносим старую настройку из файла в реестр (однократно).
                if self._write_registry(name, file_value):
                    value = file_value
                else:
                    return file_value
            else:
                return default
        self._cache[cache_key] = value
        return value

    def set(self, name: str, value: str) -> bool:
        """Сохраняет настройку: в портативной сборке — файл, иначе реестр→файл.

        Кеш обновляется только после успешной записи. Раньше значение клалось
        в кеш до записи, и get() отдавал его даже когда ни реестр, ни файл
        запись не приняли: интерфейс показывал «сохранено», а после
        перезапуска настройка исчезала.
        """
        if is_portable():
            written = self._write_file(name, value)
        else:
            written = (self._write_registry(name, value)
                       or self._write_file(name, value))
        cache_key = name.lower()
        if written:
            self._cache[cache_key] = value
        else:
            # Неудачная запись не должна оставлять в кеше призрачное значение.
            self._cache.pop(cache_key, None)
        return written

    # --------------------------------------------------------------- бэкап
    def export_all(self) -> dict:
        """Все сохранённые настройки одним словарём (только чтение).

        Используется ручным бэкапом: важно забрать и реестр, и старый
        settings.json, даже если часть значений живёт ещё только в файле.
        Ничего не migrates и не перезаписывает — этот метод не меняет состояние.
        """
        data: dict = {}
        if winreg is not None and not is_portable():
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.reg_path,
                                    0, winreg.KEY_READ) as key:
                    count = int(winreg.QueryInfoKey(key)[1])
                    for index in range(count):
                        name, value, _kind = winreg.EnumValue(key, index)
                        data[str(name)] = _export_value(value)
            except OSError:
                pass
        for name, value in self._read_file().items():
            data.setdefault(str(name), _export_value(value))
        return dict(sorted(data.items(), key=lambda item: item[0].lower()))

    # ---------------------------------------------------------------- язык
    def get_language(self) -> str:
        """
        Текущий язык интерфейса.

        Если в реестре нет записи или там неизвестный код — русский
        (значение по умолчанию, как и требует задача).
        """
        code = self.get(REG_VALUE_LANGUAGE, DEFAULT_LANGUAGE).strip().lower()
        return code if code in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE

    def set_language(self, code: str) -> bool:
        """Сохраняет выбранный язык в реестр. True — запись удалась."""
        code = (code or "").strip().lower()
        if code not in SUPPORTED_LANGUAGES:
            return False
        return self.set(REG_VALUE_LANGUAGE, code)


# Один общий экземпляр на всё приложение.
_settings = Settings()


def get_settings() -> Settings:
    """Экземпляр настроек (единственный на процесс)."""
    return _settings


def export_all() -> dict:
    """Снимок всех настроек для ручного бэкапа."""
    return _settings.export_all()


def load_language() -> str:
    """Язык из реестра (или "ru", если записи нет)."""
    return _settings.get_language()


def save_language(code: str) -> bool:
    """Записывает язык в реестр немедленно."""
    return _settings.set_language(code)


def registry_key_path() -> str:
    """Полный путь ветки реестра — для журнала и сообщений интерфейса."""
    return "HKEY_CURRENT_USER\\" + REG_PATH


# ===========================================================================
# НАСТРОЙКИ ОЧИСТКИ БРАУЗЕРОВ (раздельные под-опции: кэш/cookie/история/…)
# ===========================================================================
# Хранятся как строка "cache,cookies,history" в параметре
# "BrowserOptions_<ключ_браузера>" (chrome/yandex/edge/firefox). Если записи
# нет — используется умолчание ядра (только кэш).
_BROWSER_OPTS_PREFIX = "BrowserOptions_"
# Маркер «пользователь снял ВСЕ галочки». Отличает явный пустой выбор от
# отсутствия настройки (когда применяется умолчание — только кэш).
_BROWSER_OPTS_NONE = "-"


def _parse_browser_options(text: str):
    """Разбирает строку через запятую в множество ключей. None — пусто."""
    if not text:
        return None
    parts = [p.strip() for p in text.split(",") if p.strip()]
    return set(parts) if parts else None


def get_browser_options(key: str) -> set:
    """
    Возвращает множество включённых под-опций для браузера.

    Если в хранилище ничего нет — умолчание ядра (default_browser_suboptions,
    т.е. только кэш). Если пользователь явно снял все галочки — пустое
    множество (а не умолчание). Невалидные ключи отбрасываются.
    """
    import cleaner_core  # локально — чтобы не было циклического импорта
    raw = _settings.get(_BROWSER_OPTS_PREFIX + key, "")
    if raw == _BROWSER_OPTS_NONE:
        # Пользователь явно снял все галочки — так и запоминаем.
        return set()
    parsed = _parse_browser_options(raw)
    if parsed is None:
        return cleaner_core.default_browser_suboptions(key)
    valid = {s["key"] for s in cleaner_core.get_browser_suboptions(key)}
    result = {k for k in parsed if k in valid}
    # Всё отфильтровалось (битые/устаревшие данные) — умолчание; иначе уважаем
    # выбор, включая пустой.
    if parsed and not result:
        return cleaner_core.default_browser_suboptions(key)
    return result


def set_browser_options(key: str, options) -> bool:
    """Сохраняет множество включённых под-опций браузера. True — записано.

    None и пустая последовательность дают одинаковый результат («все галочки
    сняты»): раньше set(None) падал с TypeError.
    """
    opts = {str(item) for item in (options or ())}
    value = ",".join(sorted(opts)) if opts else _BROWSER_OPTS_NONE
    return _settings.set(_BROWSER_OPTS_PREFIX + key, value)


# ===========================================================================
# НАСТРОЙКИ ВКЛАДКИ «ПРИЛОЖЕНИЯ» (выбор приложений и путь к winapp2.ini)
# ===========================================================================
# Выбор хранится строкой "app:telegram,app:slack" в параметре "Apps.Selected".
# Отдельный маркер "-" означает «пользователь снял все галочки»: без него
# пустое значение неотличимо от «настройки ещё нет» (и тогда применяется
# умолчание — все найденные приложения).
_APPS_SELECTED = "Apps.Selected"
_APPS_NONE = "-"
# Путь к файлу правил, выбранный вручную в интерфейсе.
_APPS_INI_PATH = "Apps.IniPath"


def get_apps_selection():
    """
    Множество включённых приложений. None — выбора ещё нет (умолчание).

    Ключи не проверяются на существование: каталог приложений меняется
    вместе с файлом правил, и лишний ключ в настройках безвреден — его
    просто не будет среди галочек.
    """
    raw = _settings.get(_APPS_SELECTED, "")
    if not raw:
        return None
    if raw == _APPS_NONE:
        return set()
    return {item.strip() for item in raw.split(",") if item.strip()}


def set_apps_selection(keys) -> bool:
    """Сохраняет выбор приложений. Пустой выбор запоминается как «ничего»."""
    items = sorted({str(key) for key in (keys or ()) if key})
    value = ",".join(items) if items else _APPS_NONE
    return _settings.set(_APPS_SELECTED, value)


def get_apps_ini_path() -> str:
    """Путь к winapp2.ini, выбранный пользователем ("" — не выбран)."""
    return _settings.get(_APPS_INI_PATH, "").strip()


def set_apps_ini_path(path: str) -> bool:
    """Запоминает путь к файлу правил ("" — вернуться к автопоиску)."""
    return _settings.set(_APPS_INI_PATH, (path or "").strip())


# Адрес, откуда кнопка «Обновить библиотеку» скачивает winapp2.ini.
# Пустое значение означает штатный источник сообщества (cleaner_apps.RULES_URL).
_APPS_RULES_URL = "Apps.RulesUrl"

# Адрес проверяется в cleaner_apps.rules_url(): только https, без userinfo и
# нестандартных портов, узел — из whitelist (raw.githubusercontent.com/github.com).
# Это не даёт настройке стать путём к произвольному серверу.


def get_rules_url() -> str:
    """Настроенный адрес базы правил ("" — источник сообщества по умолчанию)."""
    return _settings.get(_APPS_RULES_URL, "").strip()


def set_rules_url(url: str) -> bool:
    """Запоминает адрес базы правил ("" — вернуться к источнику по умолчанию)."""
    return _settings.set(_APPS_RULES_URL, (url or "").strip())


# Необязательный пин SHA-256 для скачиваемой базы правил. Пустое значение —
# проверка не выполняется (база сообщества обновляется, фиксированный хеш
# быстро устарел бы). Если задан 64-символьный hex, download_rules() обязан
# получить файл ровно с таким хешем — это защищает свой адрес от подмены.
_APPS_RULES_SHA256 = "Apps.RulesSha256"


def get_rules_sha256() -> str:
    """Закреплённый SHA-256 базы правил ("" — не задан или некорректен)."""
    raw = _settings.get(_APPS_RULES_SHA256, "").strip().lower()
    if len(raw) == 64 and all(ch in "0123456789abcdef" for ch in raw):
        return raw
    return ""


def set_rules_sha256(value: str) -> bool:
    """Задаёт ожидаемый SHA-256 ("" — снять проверку)."""
    raw = (value or "").strip().lower()
    if raw and not (len(raw) == 64
                    and all(ch in "0123456789abcdef" for ch in raw)):
        return False
    return _settings.set(_APPS_RULES_SHA256, raw)


# Папка, куда кнопка «Скачать библиотеку» кладёт winapp2.ini. Пустое значение
# означает стандартное место %LOCALAPPDATA%\Swept (в портативной сборке —
# рядом с exe). Путь сохраняется вместе с адресом источника, чтобы скачанная
# база оставалась рабочей и после перезапуска программы.
_APPS_RULES_DIR = "Apps.RulesDir"


def get_rules_dir() -> str:
    """Папка для скачанной базы ("" — использовать стандартную)."""
    return _settings.get(_APPS_RULES_DIR, "").strip()


def set_rules_dir(path: str) -> bool:
    """Запоминает папку загрузки ("" — вернуться к стандартной)."""
    return _settings.set(_APPS_RULES_DIR, (path or "").strip())


# Метаданные загруженной базы: версия из строки "; Version:" и дата последней
# успешной загрузки. Хранятся отдельно от самого ini, чтобы показывать их
# в настройках, не открывая многостраничный файл.
_APPS_RULES_VERSION = "Apps.RulesVersion"
_APPS_RULES_UPDATED = "Apps.RulesUpdated"
_APPS_AUTO_UPDATE = "Apps.AutoUpdateRules"

# Работать на встроенной базе правил. "" — авто (файл пользователя главнее,
# встроенная база — запасной вариант), "1" — принудительно встроенная,
# "0" — встроенную не использовать вовсе.
_APPS_USE_BUNDLED = "Apps.UseBundled"


def get_use_bundled():
    """True/False — принудительный выбор базы, None — автоматический."""
    raw = _settings.get(_APPS_USE_BUNDLED, "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return None


def set_use_bundled(value) -> bool:
    """Запоминает выбор базы правил (None — вернуть автоматический)."""
    if value is None:
        return _settings.set(_APPS_USE_BUNDLED, "")
    return _settings.set(_APPS_USE_BUNDLED, "1" if value else "0")


def get_rules_version() -> str:
    """Версия базы правил, загруженной последний раз ("" — неизвестна)."""
    return _settings.get(_APPS_RULES_VERSION, "").strip()


def set_rules_version(version: str) -> bool:
    return _settings.set(_APPS_RULES_VERSION, (version or "").strip())


def get_rules_updated() -> str:
    """ISO-дата последней успешной загрузки базы ("" — не загружалась)."""
    return _settings.get(_APPS_RULES_UPDATED, "").strip()


def set_rules_updated(value: str) -> bool:
    return _settings.set(_APPS_RULES_UPDATED, (value or "").strip())


def get_auto_update() -> bool:
    """Проверять обновления базы при запуске (по умолчанию выключено)."""
    return str(_settings.get(_APPS_AUTO_UPDATE, "0")).strip().lower() in (
        "1", "true", "yes", "on")


def set_auto_update(value: bool) -> bool:
    return _settings.set(_APPS_AUTO_UPDATE, "1" if value else "0")


if __name__ == "__main__":  # небольшая самопроверка из командной строки
    print("Ветка реестра :", registry_key_path())
    print("Язык сейчас   :", load_language())
    print("Файл настроек :", _json_path())
