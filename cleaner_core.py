#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
r"""
cleaner_core.py — МОДУЛЬ ЛОГИКИ безопасной очистки системы Windows 10/11.

Назначение
----------
Здесь собрана вся "бизнес-логика": поиск мусора, подсчёт объёма, безопасное
удаление и очистка Корзины. Модуль НЕ зависит от графической библиотеки,
поэтому его можно использовать:
    * как библиотеку — `import cleaner_core`;
    * как самостоятельный скрипт — `python cleaner_core.py --help`.

Логические разделы (модули) внутри файла
----------------------------------------
    1. БЕЗОПАСНОСТЬ      — права администратора, белый/чёрный списки путей.
    2. УТИЛИТЫ           — форматирование размеров, нормализация путей.
    3. ОКРУЖЕНИЕ         — определение путей %TEMP%, %LOCALAPPDATA% и т.д.
    8. БРАУЗЕРЫ          — проверка запущенных процессов, поиск профилей.
                           (вынесены вверх: нужны и очистке, и интерфейсу)
    4. ЦЕЛИ ОЧИСТКИ      — построение безопасных путей по категориям.
    5. СКАНИРОВАНИЕ      — подсчёт файлов и объёма БЕЗ удаления.
    6. ОЧИСТКА           — удаление с перехватом блокировок (try-except).
    7. КОРЗИНА           — очистка через ctypes (SHEmptyRecycleBinW).
    9. CLI               — запуск логики из командной строки.

Номера разделов соответствуют заголовкам в файле, а не порядку строк:
раздел 8 (браузеры) намеренно расположен перед разделом 4.

Гарантии безопасности
---------------------
    * Удаление разрешено ТОЛЬКО внутри "белого списка" (ALLOWED-наборы),
      который строится из фактических целей выбранной категории.
    * Критические области Windows ("чёрный список": System32, WinSxS,
      загрузчик, pagefile.sys и т.п.) не затрагиваются НИКОГДА.
    * Любая ошибка доступа/блокировки перехватывается и пропускается —
      программа не падает из-за занятого файла.
    * Есть режим "только сканирование" (dry_run) — ничего не удаляется.
"""

from __future__ import annotations

import argparse
import ctypes
import fnmatch
import math
import os
import platform
import re
import stat
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from functools import lru_cache
from typing import TypedDict

import cleaner_i18n as i18n
import cleaner_log as clean_log
import cleaner_registry as registry
import cleaner_safeio as safeio

# =============================================================================
# 1. БЕЗОПАСНОСТЬ
# =============================================================================

# Признак того, что мы действительно работаем в Windows.
IS_WINDOWS = (os.name == "nt")

# Флаг для subprocess: не показывать чёрное окно консоли (Windows).
CREATE_NO_WINDOW = 0x08000000

# --- Флаги Windows API для работы с Корзиной -------------------------------
SHERB_NOCONFIRMATION = 0x00000001   # не спрашивать подтверждение
SHERB_NOPROGRESSUI = 0x00000002     # не показывать прогресс
SHERB_NOSOUND = 0x00000004          # без звука

# --- ЧЁРНЫЙ СПИСОК: сюда не заходим НИКОГДА --------------------------------
# Пути НЕ хардкодятся под диск C: — они собираются из переменных среды,
# иначе на системе, установленной на другой диск, защита бы не сработала.
PROTECTED_WINDOWS_SUBDIRS = [
    "System32", "SysWOW64", "WinSxS", "Boot", "Fonts", "assembly",
    "Microsoft.NET", "servicing", "CSC", "System",
]

# Имена каталогов, которые запрещены на ЛЮБОМ диске.
PROTECTED_DIR_NAMES = {"$recycle.bin", "system volume information"}


@lru_cache(maxsize=1)
def _protected_paths() -> tuple:
    """
    Нормализованный список защищённых каталогов (строится из среды).

    Список зависит только от переменных окружения, которые за время работы
    программы не меняются, поэтому он кешируется: иначе он пересобирался бы
    на каждый удаляемый файл (около 28 мкс на ровном месте).
    """
    env = get_env_paths()
    windir = env.get("windir") or r"C:\Windows"
    program_files = os.environ.get("ProgramFiles") or r"C:\Program Files"
    program_files_x86 = os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"
    program_data = env.get("programdata") or r"C:\ProgramData"

    roots = [os.path.join(windir, sub) for sub in PROTECTED_WINDOWS_SUBDIRS]
    roots += [
        program_files,
        program_files_x86,
        os.path.join(program_data, "Microsoft", "Windows", "Start Menu"),
        os.path.join(program_data, "Microsoft", "Windows", "SystemData"),
    ]
    return tuple(_norm(root) for root in roots)


@lru_cache(maxsize=1)
def _protected_roots_exact() -> tuple:
    """
    Каталоги, в которых нельзя удалять ничего лежащего НЕПОСРЕДСТВЕННО в них.

    В _protected_paths перечислены только подпапки Windows и ProgramData,
    которые разрешено чистить. Сами корни там отсутствуют намеренно: правило
    «p.startswith(корень)» запретило бы заодно и очистку C:\\Windows\\Temp.
    Из-за этого файл вида C:\\Windows\\win.ini не считался защищённым —
    его прикрывал только белый список.

    Эта проверка закрывает дыру, не трогая вложенные каталоги: запрещены
    ровно те объекты, чей родитель — системный корень.
    """
    env = get_env_paths()
    windir = env.get("windir") or r"C:\Windows"
    drive_root = os.path.splitdrive(windir)[0] + os.sep
    roots = [
        windir,
        env.get("programdata") or r"C:\ProgramData",
        env.get("userprofile") or "",
        drive_root,
    ]
    return tuple(_norm(root) for root in roots if root)


@lru_cache(maxsize=1)
def _protected_exceptions() -> tuple:
    """Нормализованный список разрешённых подпапок внутри защищённых зон (кеш)."""
    env = get_env_paths()
    windir = env.get("windir") or r"C:\Windows"
    steam_root = os.path.join(env["programfiles_x86"], "Steam")

    paths = [
        os.path.join(windir, "System32", "LogFiles"),
        os.path.join(windir, "System32", "winevt", "Logs"),
    ]
    # Каталоги внутри Windows и ProgramData, которые категории чистят.
    # Перечислены явно, а не выведены из CATEGORIES намеренно: иначе
    # достаточно было бы добавить C:\Windows в категорию, и защита сама
    # выдала бы себе исключение. Список обязан отставать от конфигурации
    # только в сторону запрета — за этим следит тест
    # test_no_category_root_is_blocked.
    paths += [
        os.path.join(windir, "Temp"),
        os.path.join(windir, "Prefetch"),
        os.path.join(windir, "Logs"),
        os.path.join(windir, "Minidump"),
        os.path.join(windir, "SoftwareDistribution", "Download"),
        os.path.join(windir, "ServiceProfiles", "NetworkService", "AppData",
                     "Local", "Microsoft", "Windows", "DeliveryOptimization",
                     "Cache"),
    ]
    program_data = env.get("programdata") or r"C:\ProgramData"
    paths += [
        os.path.join(program_data, "Microsoft", "Windows", "WER"),
        os.path.join(program_data, "Epic", "EpicGamesLauncher", "Data",
                     "ManifestCache"),
        os.path.join(program_data, "Ubisoft Launcher", "cache"),
        os.path.join(program_data, "GOG.com", "Galaxy", "cache"),
    ]
    # Игровые лаунчеры: разрешаем чистить ТОЛЬКО конкретные кэш/логи/temp-папки
    # Steam, которые лежат внутри защищённой зоны "Program Files (x86)".
    # Белый список (get_jobs) ограничивает очистку этими же каталогами,
    # поэтому игры, сохранения и метаданные не затрагиваются.
    paths += [os.path.join(steam_root, sub) for sub in
              ("appcache", "cache", "logs", "tmp", os.path.join("steamapps", "downloading"))]
    return tuple(_norm(path) for path in paths)


@lru_cache(maxsize=1)
def _protected_paths_set() -> frozenset:
    """Те же пути, что _protected_paths, но множеством для поиска по родителям."""
    return frozenset(_protected_paths())


@lru_cache(maxsize=1)
def _protected_roots_exact_set() -> frozenset:
    """Те же корни, что _protected_roots_exact, но множеством."""
    return frozenset(_protected_roots_exact())


@lru_cache(maxsize=1)
def _protected_exceptions_set() -> frozenset:
    """Те же исключения, что _protected_exceptions, но множеством."""
    return frozenset(_protected_exceptions())


def _protection_zones(path: str) -> tuple:
    """
    За один подъём по родителям: (в_исключении, в_защищённом_каталоге).

    Замена перебору ``p == root or p.startswith(root + os.sep)`` по всем
    исключениям (~25) и всем защищённым каталогам (~16) на каждый файл:
    идём по родителям пути и ищем их в множествах (hash-lookup). Семантика
    та же, включая корень диска "c:\\": в прежней проверке
    ``"c:\\".startswith("c:\\" + os.sep)`` было ложью, поэтому такой корень
    совпадает только с самим собой.

    Родитель отрезается через rfind, а не os.path.dirname: dirname — это
    вызов ntpath.split (splitroot, fspath, замена слэшей) на каждый уровень,
    и в профиле он съедал больше, чем сам поиск по множеству.
    """
    exceptions = _protected_exceptions_set()
    protected = _protected_paths_set()
    in_exception = in_protected = False
    cur = path
    sep = os.sep
    while cur:
        if cur == path or not cur.endswith(sep):
            if cur in exceptions:
                in_exception = True
            if cur in protected:
                in_protected = True
            if in_exception and in_protected:
                break
        cut = cur.rfind(sep)
        if cut <= 0:
            break
        cur = cur[:cut]
    return in_exception, in_protected


def reset_protection_cache() -> None:
    """
    Сбрасывает кеш списков защиты.

    Нужен только тестам и сценариям, которые меняют переменные окружения
    на лету; в обычной работе вызывать не требуется.
    """
    _protected_paths.cache_clear()
    _protected_roots_exact.cache_clear()
    _protected_exceptions.cache_clear()
    _protected_paths_set.cache_clear()
    _protected_roots_exact_set.cache_clear()
    _protected_exceptions_set.cache_clear()
    _profile_norm.cache_clear()
    _norm_cache.clear()
    _danger_cache.clear()
    _canon_cache.clear()
    _real_dir_cache.clear()
    _sensitive_dir_cache.clear()


# --- Критические ФАЙЛЫ, которые нельзя удалять ни при каких условиях ------
PROTECTED_FILES = {
    "pagefile.sys", "hiberfil.sys", "swapfile.sys",
    "bootmgr", "bootnxt", "ntldr", "ntdetect.com", "boot.ini",
    "ntuser.dat", "bcd", "bcd.log",
}


# Пространства имён Win32: "\\?\" (extended-length), "\\.\" (device) и
# "\??\" (NT-форма). В таких путях Win32 не канонизирует ".." и не отбрасывает
# хвостовые точки, поэтому строковые проверки префиксов перестают совпадать
# с обычными путями, хотя файловая система открывает тот же самый объект:
# "\\?\C:\Windows\win.ini" — это C:\Windows\win.ini, мимо всех проверок вида
# "p.startswith(защищённый_корень)". Своих путей программа так не строит,
# поэтому такой ввод отвергается целиком.
_DEVICE_PREFIXES = ("\\\\?\\", "\\\\.\\", "\\??\\")

# UNC-пути ("\\server\share\...") — сетевые шары. Чистить их программа не
# умеет и не должна: обращение к такому пути вызывает SMB- handshake, то есть
# отдаёт наружу учётные данные пользователя. Поэтому путь отвергается ДО
# обращения к диску.
_UNC_PREFIXES = ("\\\\", "//")

# Зарезервированные имена устройств Windows. Путь вида "C:\Temp\NUL" или
# "C:\Temp\con.txt" открывает устройство, а не файл: удалять там нечего, а
# путь в белом списке выглядел бы как обычный.
_RESERVED_DEVICE_NAMES = {
    "con", "prn", "aux", "nul", "clock$",
    "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9",
    "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
}

# Те же имена одним регулярным выражением: разбор пути через split+lower
# по каждому компоненту на каждый файл был заметен в профиле очистки.
# Семантика прежняя: имя компонента до первой точки, без пробелов по краям,
# без учёта регистра.
_RESERVED_DEVICE_RE = re.compile(
    r"(?:^|\\)\s*(?:con|prn|aux|nul|clock\$|com[1-9]|lpt[1-9])\s*(?:\.|\\|$)",
    re.IGNORECASE)

# Кэш разворачивания коротких имён 8.3 (C:\PROGRA~1 -> C:\Program Files).
# Заполняется редко (только пути с «~»), поэтому ограничение щедрое.
_short_name_cache: dict = {}


def has_device_prefix(path) -> bool:
    """True, если путь задан через пространство имён устройств Win32."""
    if not isinstance(path, str):
        return False
    return path.startswith(_DEVICE_PREFIXES)


def is_unc_path(path) -> bool:
    """True, если путь указывает на сетевой шар (\\\\server\\share)."""
    if not isinstance(path, str) or len(path) < 2:
        return False
    # Быстрый выход для обычных путей (C:\...): replace() на каждый файл
    # в горячем цикле очистки был заметной долей времени.
    head = path[:2]
    if head != "\\\\" and head != "//":
        return False
    raw = path.replace("/", "\\")
    if raw.startswith(_DEVICE_PREFIXES):
        return False          # это устройство, а не шар — разбирается отдельно
    return True


# Ограничение кэшей путей и частичное вытеснение.
#
# Раньше при достижении 8192 элементов кэш очищался целиком (.clear()).
# На дереве больше 8192 файлов это давало «пилу»: после заполнения терялись
# ВСЕ горячие пути, и следующие тысячи вызовов снова промахивались
# (в профиле _norm вызывалась 60786 раз на 12050 файлов). Лимит увеличен,
# а вытеснение удаляет только первую половину по порядку вставки — свежие
# записи остаются. Объект остаётся обычным dict с методом .clear(), который
# вызывают reset_protection_cache() и тесты.
_CACHE_LIMIT = 65536
_DANGER_CACHE_MAX = _CACHE_LIMIT
_danger_cache: dict = {}


def _cache_store(cache: dict, key, value, limit: int) -> None:
    """Кладёт пару в dict-кэш с частичным вытеснением старых записей."""
    if len(cache) >= limit:
        drop = len(cache) // 2
        if drop:
            for old_key in list(cache)[:drop]:
                del cache[old_key]
        else:
            cache.clear()
    cache[key] = value


def path_danger_reason(path: str) -> str:
    """
    Почему путь нельзя принимать как цель очистки. "" — можно.

    Проверки строковые, без обращения к диску: их нужно выполнить ДО того,
    как путь будет передан в os.path.exists()/glob — иначе вредоносное
    правило успеет вызвать сетевой запрос (SMB) или обойти канонизацию.

        "empty"       — пустой путь;
        "nul"         — нулевой байт внутри пути (обрезает путь в Win32);
        "device"      — пространство имён устройств (\\?\\, \\.\\, \\??\\);
        "unc"         — сетевой шар (\\server\\share);
        "relative"    — относительный путь;
        "nocandrive"  — путь без буквы диска (в т.ч. корневой "\\foo");
        "ads"         — двоеточие после буквы диска (поток NTFS);
        "reserved"    — зарезервированное имя устройства (CON, NUL, COM1…).

    Результат кэшируется: разбор каталога приложений вызывает эту функцию
    по три раза на одно и то же правило (до канонизации, после неё и ещё
    раз внутри expand_targets), а настройки базы — 39 тысяч раз. Функция
    чистая (только строка на входе), поэтому кэш безопасен.
    """
    cacheable = isinstance(path, str)
    if cacheable:
        cached = _danger_cache.get(path)
        if cached is not None:
            return cached
    result = _path_danger_reason(path)
    if cacheable:
        _cache_store(_danger_cache, path, result, _DANGER_CACHE_MAX)
    return result


def _path_danger_reason(path: str) -> str:
    """Реализация без кэша — см. path_danger_reason."""
    if not isinstance(path, str):
        return "empty"
    stripped = path.strip()
    if not stripped:
        return "empty"
    if "\x00" in stripped:
        return "nul"
    raw = stripped.replace("/", "\\") if "/" in stripped else stripped
    if has_device_prefix(raw):
        return "device"
    if raw.startswith("\\\\"):
        return "unc"
    if IS_WINDOWS:
        # То же, что os.path.isabs + splitdrive, но без вызовов ntpath:
        # функция вызывается на каждый удаляемый файл (дважды, второй раз —
        # попадание в кэш), и разбор пути был заметен в профиле.
        if len(raw) >= 3 and raw[1] == ":" and raw[2] == "\\":
            if not raw[0].isalpha():
                return "nocandrive"
            tail = raw[2:]
        elif raw.startswith("\\"):
            return "nocandrive"
        else:
            return "relative"
    else:
        if not os.path.isabs(raw):
            return "relative"
        drive, tail = os.path.splitdrive(raw)
        if not drive.endswith(":"):
            return "nocandrive"
    if ":" in tail:
        return "ads"
    if _RESERVED_DEVICE_RE.search(raw):
        return "reserved"
    return ""


def _expand_short_names(path: str) -> str:
    """
    Разворачивает короткое имя 8.3 в длинное (C:\\PROGRA~1 -> C:\\Program Files).

    Win32 открывает один и тот же объект по обоим именам, а строковые
    проверки видят их как разные пути: правило из чужого ini с именем
    "C:\\PROGRA~1\\..." обходило чёрный список целиком. Имя 8.3 всегда
    содержит «~», поэтому файловой системы касаемся только для таких путей.

    Путь должен существовать — иначе GetLongPathNameW вернёт его же.
    """
    if not IS_WINDOWS or not path or "~" not in path:
        return path
    cached = _short_name_cache.get(path)
    if cached is not None:
        return cached
    result = path
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetLongPathNameW(
            path, buffer, len(buffer))
        if length and buffer.value:
            result = buffer.value
    except Exception:
        result = path
    if len(_short_name_cache) < 8192:
        _short_name_cache[path] = result
    return result


_CANON_CACHE_MAX = _CACHE_LIMIT
_canon_cache: dict = {}


def canonical_path(path: str) -> str:
    """
    Канонический вид пути — ровно такой, как его понимает Win32.

    Срезаются хвостовые точки и пробелы у каждого компонента (Windows
    игнорирует их: "C:\\Windows " и "C:\\Windows" — один и тот же каталог),
    короткое имя 8.3 разворачивается в длинное, ".." приводится к
    каноническому виду. Регистр исходного пути сохраняется: пути показываются
    пользователю в интерфейсе.

    Результат кэшируется, но только для заведомо «чистого» случая:
    абсолютный путь без "~". Тогда разворот 8.3 не нужен, обращений к диску
    нет и ответ зависит только от самой строки. Пути с "~" (короткие имена)
    каждый раз проверяются по файловой системе.
    """
    if not isinstance(path, str) or not path.strip():
        return ""
    cacheable = os.path.isabs(path) and "~" not in path
    if cacheable:
        cached = _canon_cache.get(path)
        if cached is not None:
            return cached
    raw = path.strip().replace("/", "\\")
    if has_device_prefix(raw) or is_unc_path(raw):
        # К сетевым шарам и устройствам не ходим — даже за именем.
        return raw
    try:
        raw = os.path.abspath(_expand_short_names(raw))
    except (OSError, ValueError):
        pass
    drive, tail = os.path.splitdrive(raw)
    parts = [part.rstrip(" .") for part in tail.split("\\")]
    tail = "\\".join([part for part in parts if part])
    result = drive + ("\\" + tail if tail else "\\")
    if cacheable:
        _cache_store(_canon_cache, path, result, _CANON_CACHE_MAX)
    return result


_NORM_CACHE_MAX = _CACHE_LIMIT
_norm_cache: dict = {}
_IS_WIN_SEP = (os.sep == "\\")


def _is_abs_fast(path) -> bool:
    """
    os.path.isabs для строки — без ntpath.splitroot на типичных путях.

    _norm() вызывается на каждый файл, и проверка «можно ли кэшировать»
    через os.path.isabs() сама по себе занимала заметную долю времени.
    Для путей вида "C:\\..." и "\\\\server\\..." ответ очевиден; для
    остальных (прямые слэши, корневые "\\foo", относительные) — прежний
    os.path.isabs, чтобы семантика не разошлась.
    """
    if not isinstance(path, str) or not path:
        return False
    if _IS_WIN_SEP:
        if len(path) >= 3 and path[1] == ":" and path[2] == "\\":
            return True
        if path[:2] == "\\\\":
            return True
    return os.path.isabs(path)


def _norm(path: str) -> str:
    """Нормализует путь: абсолютный, нижний регистр, без хвостового слэша."""
    if not path:
        # Пустая строка и None не должны превращаться в текущий каталог:
        # os.path.abspath("") возвращает CWD, и «пустой путь» внезапно
        # становится рабочей папкой программы — а она в белый список не входит.
        return ""
    # Кэш только для АБСОЛЮТНЫХ строковых путей: для них abspath не зависит
    # от текущего каталога, то есть результат — чистая функция от входа.
    # Относительные пути (и не-строки) считаются как раньше, без кэша.
    cacheable = _is_abs_fast(path)
    if cacheable:
        cached = _norm_cache.get(path)
        if cached is not None:
            return cached
    try:
        p = os.path.abspath(path)
    except Exception:
        p = str(path)
    p = p.replace("/", os.sep).lower()
    # Хвостовые точки и пробелы у компонентов Windows игнорирует, поэтому
    # "c:\windows \system32" и "c:\windows\system32" — один и тот же путь.
    # Без срезания чёрный список переставал совпадать с таким путём.
    drive, tail = os.path.splitdrive(p)
    parts = [part.rstrip(" .") for part in tail.split(os.sep)]
    p = drive + os.sep.join(parts)
    # убираем хвостовой разделитель, но не превращаем "c:\" в "c:"
    while len(p) > 3 and p.endswith(os.sep):
        p = p[:-1]
    if cacheable:
        _cache_store(_norm_cache, path, p, _NORM_CACHE_MAX)
        # Нормализованный путь тоже нормализован: кладём его ключом-алиасом,
        # чтобы повторные _norm(p) из is_sensitive_user_path/_in_allowed
        # не пересчитывали abspath и не резали компоненты заново.
        if p != path:
            _cache_store(_norm_cache, p, p, _NORM_CACHE_MAX)
    return p


def is_protected(path: str) -> bool:
    """
    True, если путь находится в защищённой (чёрной) зоне.

    Учитывает исключения (подпапки, которые чистить можно) и запрещает всё,
    что лежит прямо в системном корне или в личной папке пользователя.
    """
    # Сетевой шар считаем защищённым: он и так не чистится, но проверка
    # должна быть единой для всех путей.
    if is_unc_path(path):
        return True
    p = _norm(_expand_short_names(path))

    # 1) Пространство имён устройств — не путь, а обход канонизации (см.
    #    has_device_prefix). Отказ, а не попытка его разобрать.
    if has_device_prefix(path) or has_device_prefix(p):
        return True

    # 2) Критические файлы по имени — ДО исключений. Раньше исключения
    #    проверялись первыми и возвращали False, из-за чего файл вида
    #    C:\Windows\Temp\pagefile.sys считался незащищённым: подпапка, которую
    #    разрешено чистить, отменяла запрет на сам файл. Запрет на имя должен
    #    быть безусловным.
    sep = os.sep
    cut = p.rfind(sep)
    name = p[cut + 1:] if cut >= 0 else p
    if name in PROTECTED_FILES:
        return True

    # 3) Исключения — подпапки внутри защищённых зон, которые чистить можно.
    #    Зоны считаются одним проходом по родителям (см. _protection_zones).
    in_exception, in_protected = _protection_zones(p)
    if in_exception:
        return False

    # 4) Служебные каталоги на любом диске ($Recycle.Bin, System Volume Information).
    #    Сначала быстрая строковая проверка: если подстроки нет вовсе, ни один
    #    компонент не может совпасть с именем из списка, split не нужен.
    if ("$recycle.bin" in p or "system volume information" in p):
        parts = p.split(sep)
        if any(part in PROTECTED_DIR_NAMES for part in parts):
            return True

    # 5) Запрещённые каталоги (Windows, Program Files, ProgramData...).
    if in_protected:
        return True

    # 6) Файлы, лежащие НЕПОСРЕДСТВЕННО в системном корне. Сами корни в
    #    _protected_paths не перечислены (иначе запрет накрыл бы и чистку
    #    C:\Windows\Temp), поэтому C:\Windows\win.ini прикрывался только
    #    белым списком. Теперь запрещён и здесь.
    #    Родитель — без os.path.dirname: для "c:\windows" это "c:\", для
    #    "c:\" — он сам.
    if cut < 0:
        parent = ""
    elif cut == 2 and p[1:3] == ":\\":
        parent = p[:3]
    else:
        parent = p[:cut]
    if parent in _protected_roots_exact_set():
        return True

    # 7) Личные папки (Документы, Рабочий стол, Загрузки, Изображения...).
    #    Путь уже нормализован, повторная нормализация внутри
    #    is_sensitive_user_path() здесь не нужна.
    if _is_sensitive_norm(p):
        return True

    return False


def is_admin() -> bool:
    """Проверяет, запущена ли программа с правами администратора."""
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def get_os_name() -> str:
    """Человекочитаемое имя ОС (для строки состояния GUI)."""
    try:
        return "{} {}".format(platform.system(), platform.release()).strip()
    except Exception:
        return "Windows"


# ---------------------------------------------------------------------------
# Один экземпляр приложения
# ---------------------------------------------------------------------------
# Зачем: два окна Swept — это два планировщика, две одновременные очистки
# одного и того же %TEMP% и две записи в журнал. Второй запуск должен не
# работать параллельно, а поднять уже открытое окно.
#
# Именованный мьютекс — штатный способ Windows для такой проверки: он
# освобождается сам при завершении процесса (в том числе аварийном), поэтому
# «залипших» блокировок не остаётся, в отличие от файла-замка.
#
# Пространство имён Local\ — на сеанс пользователя: запуск из-под другого
# пользователя или в другом сеансе не блокируется и не должен.
SINGLE_INSTANCE_NAME = r"Local\Swept.SingleInstance"
ERROR_ALREADY_EXISTS = 183

_single_instance_handle = None


def acquire_single_instance(name: str = SINGLE_INSTANCE_NAME) -> tuple:
    """
    Пытается стать единственным экземпляром приложения.

    Возвращает (первый_ли, дескриптор). Дескриптор нужно держать живым до
    конца работы процесса — иначе мьютекс освободится и второй запуск пройдёт.
    Если создать мьютекс не удалось, возвращается (True, None): лучше
    запустить второе окно, чем не запустить первое.
    """
    global _single_instance_handle
    if not IS_WINDOWS:
        return True, None
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                          ctypes.c_wchar_p]
        handle = kernel32.CreateMutexW(None, 0, name)
        if not handle:
            return True, None
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
            return False, None
        _single_instance_handle = handle
        return True, handle
    except Exception:
        return True, None


def release_single_instance() -> bool:
    """
    Отдаёт мьютекс единственного экземпляра.

    Нужен ровно в одном случае: приложение перезапускает само себя с правами
    администратора. Новая копия — тоже Swept, и если старый процесс ещё держит
    мьютекс, она решит «программа уже запущена» и завершится, а старый процесс
    сразу после этого закроется. Пользователь остался бы без окна вообще.
    Поэтому мьютекс отдаётся ДО запуска новой копии, а если UAC отклонён —
    забирается обратно (см. acquire_single_instance).

    True — мьютекс был и теперь свободен. Повторный вызов безопасен.
    """
    global _single_instance_handle
    if _single_instance_handle is None:
        return False
    try:
        ctypes.windll.kernel32.CloseHandle(
            ctypes.c_void_p(_single_instance_handle))
    except Exception:
        pass
    _single_instance_handle = None
    return True


def wait_for_other_instance(timeout: float = 3.0,
                            name: str = SINGLE_INSTANCE_NAME) -> bool:
    """
    Ждёт, пока мьютекс займёт ДРУГОЙ процесс.

    Нужен после ShellExecuteW с runas. Успешный код возврата означает только
    «запрос ушёл», а не «копия работает»: повышенная копия может не стартовать
    (политика, мгновенный выход, сбой распаковки). Раньше вызывающий код верил
    коду возврата и сразу закрывал своё окно — и если новая копия не появлялась,
    у пользователя не оставалось ни одного окна, только пустой рабочий стол.

    True — мьютекс занят кем-то другим, закрываться безопасно.
    False — за отведённое время никто его не взял.
    """
    if not IS_WINDOWS:
        return False
    deadline = time.monotonic() + max(0.0, timeout)
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                      ctypes.c_wchar_p]
    while True:
        try:
            handle = kernel32.CreateMutexW(None, 0, name)
            if handle:
                taken = kernel32.GetLastError() == ERROR_ALREADY_EXISTS
                kernel32.CloseHandle(ctypes.c_void_p(handle))
                if taken:
                    return True
        except Exception:
            return False
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


def focus_window(titles) -> bool:
    """
    Поднимает на передний план окно с одним из указанных заголовков.

    Заголовок зависит от языка интерфейса, поэтому принимается список
    вариантов: второй экземпляр не знает, на каком языке открыто первое окно.
    Возвращает True, если окно найдено.
    """
    if not IS_WINDOWS:
        return False
    try:
        user32 = ctypes.windll.user32
        for title in titles:
            if not title:
                continue
            hwnd = user32.FindWindowW(None, title)
            if hwnd:
                user32.ShowWindow(hwnd, 9)      # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
                return True
    except Exception:
        return False
    return False


def system_tool(name: str, *subdirs: str) -> str:
    """
    Полный путь к штатной утилите Windows (tasklist, powercfg, powershell...).

    Программа запускается с правами администратора, поэтому брать утилиты
    из PATH нельзя: подменённый файл в пути поиска выполнился бы с повышенными
    правами (PATH hijacking). Всегда возвращается путь внутри системного
    каталога — даже если файла там нет (тогда вызов упадёт с ошибкой, а не
    выполнит чужой файл из PATH).
    """
    windir = os.environ.get("SystemRoot") or r"C:\Windows"
    candidate = os.path.join(windir, "System32", *subdirs, name)
    # Никакого отката к короткому имени. Раньше при отсутствии файла
    # возвращалось "dism.exe"/"powercfg.exe", и Windows искала его в PATH —
    # то есть в каталогах, куда может положить файл обычный пользователь,
    # а запуск идёт с правами администратора. Пусть лучше вызов упадёт с
    # понятной ошибкой «файл не найден», чем выполнит чужой файл.
    return candidate


# =============================================================================
# 2. УТИЛИТЫ
# =============================================================================

def format_bytes(num) -> str:
    """Преобразует число байт в строку вида '12.34 МБ' / '1.20 ГБ'."""
    try:
        value = float(num or 0)
    except (TypeError, ValueError):
        value = 0.0
    # NaN и бесконечность в отчётах недопустимы: «nan ТБ» выглядит как сбой
    # программы, а не как размер. Считаем их нулём.
    if not math.isfinite(value):
        value = 0.0
    # Единицы зависят от языка интерфейса (Б/КБ/МБ или B/KB/MB).
    byte, kb, mb, gb, tb = i18n.units()
    for unit in (byte, kb, mb, gb, tb):
        if abs(value) < 1024.0 or unit == tb:
            if unit == byte:
                return "{:.0f} {}".format(value, unit)
            return "{:.2f} {}".format(value, unit)
        value /= 1024.0
    return "{:.2f} {}".format(value, tb)


def _safe_getsize(path: str) -> int:
    """Возвращает размер файла или 0, если файл недоступен."""
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


# --- Расписание: общая проверка значений -----------------------------------
# Час, минута и день недели хранятся в HKCU\Software\Swept, то есть записать
# их может любой процесс пользователя без прав администратора. Дальше они
# попадают в текст PowerShell-скрипта (Register-ScheduledTask), поэтому
# принимать их можно ТОЛЬКО как числа: строка вида '23" ; Start-Process ...'
# рвала строку скрипта и выполнялась в процессе с правами администратора.
DEFAULT_SCHEDULE_HOUR = 3
DEFAULT_SCHEDULE_MINUTE = 0
DEFAULT_SCHEDULE_WEEKDAY = 6      # суббота


def schedule_time(hour, minute) -> tuple:
    """Час и минута расписания как int в допустимых диапазонах.

    Всё, что не является числом 0..23 / 0..59 (включая мусор из реестра),
    заменяется значением по умолчанию. Возвращаются именно int: подставить
    их в скрипт или в datetime можно только как число.
    """
    try:
        hours = int(str(hour).strip())
    except (TypeError, ValueError):
        hours = DEFAULT_SCHEDULE_HOUR
    try:
        minutes = int(str(minute).strip())
    except (TypeError, ValueError):
        minutes = DEFAULT_SCHEDULE_MINUTE
    if not 0 <= hours <= 23:
        hours = DEFAULT_SCHEDULE_HOUR
    if not 0 <= minutes <= 59:
        minutes = DEFAULT_SCHEDULE_MINUTE
    return hours, minutes


def schedule_weekday(value) -> int:
    """День недели 0..6 (0 — понедельник). Некорректное значение → суббота."""
    try:
        day = int(str(value).strip())
    except (TypeError, ValueError):
        return DEFAULT_SCHEDULE_WEEKDAY
    return day if 0 <= day <= 6 else DEFAULT_SCHEDULE_WEEKDAY


# Атрибут Windows "точка повторной обработки" (симлинк, junction, mount point).
FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def is_reparse_point(path: str) -> bool:
    """
    True, если путь — символическая ссылка, junction или другая reparse-точка.

    Такие объекты нельзя ни обходить при сканировании, ни удалять: за ними
    может лежать что угодно (например, junction внутри %TEMP%, указывающий
    на папку с документами), и тогда «очистка временных файлов» удалила бы
    данные за пределами белого списка.
    """
    try:
        info = os.lstat(path)
    except OSError:
        return False
    # На Windows атрибуты файла приходят прямо в lstat: повторный
    # os.path.islink() — лишний системный вызов на каждый файл.
    attrs = getattr(info, "st_file_attributes", None)
    if attrs is not None:
        return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)
    # POSIX или подменённый в тестах lstat без st_file_attributes.
    try:
        return os.path.islink(path)
    except OSError:
        return False


def _real_norm(path: str) -> str:
    """Нормализованный путь с раскрытыми ссылками (junction/symlink)."""
    try:
        return _norm(os.path.realpath(path))
    except Exception:
        return _norm(path)


# Кэш раскрытых путей КАТАЛОГОВ. В очистке десятки тысяч файлов лежат в
# горстке каталогов; кэш по каталогу сокращает число вызовов
# os.path.realpath (каждый — обращение к диску) с O(файлов) до O(каталогов).
# Размер ограничен, чтобы не расти на бесконечных деревьях. Раскрытый путь
# каталога за время одной очистки не меняется — кэш консервативен и безопасен.
_real_dir_cache: dict = {}
_REAL_DIR_CACHE_MAX = _CACHE_LIMIT


def _real_dir(dirpath: str) -> str:
    """_real_norm для КАТАЛОГА с кэшем по нормализованному пути.

    Отдельные файлы внутри каталога делят один родительский путь, поэтому
    кэш по каталогу покрывает подавляющее большинство обращений при проверке
    каждого файла в _in_allowed.
    """
    # Родитель нормализованного пути (p из _in_allowed) уже нормализован:
    # прямой lookup избавляет от _norm на каждый файл.
    cached = _real_dir_cache.get(dirpath)
    if cached is not None:
        return cached
    key = _norm(dirpath)
    if key != dirpath:
        cached = _real_dir_cache.get(key)
        if cached is not None:
            return cached
    try:
        value = _norm(os.path.realpath(dirpath)) if dirpath else key
    except Exception:
        value = key
    _cache_store(_real_dir_cache, key, value, _REAL_DIR_CACHE_MAX)
    return value


def clean_root_reason(path: str) -> str:
    """
    Причина, по которой каталог нельзя использовать как корень очистки.

    Возвращает "" если корень допустим, иначе один из кодов:
        "unsafe"   — корень диска, профиль, Windows, слишком короткий путь;
        "reparse"  — каталог сам является ссылкой/junction (за ним может
                     быть что угодно, включая личные файлы);
        "personal" — ведёт в личную папку пользователя (Документы, Загрузки...).
    """
    if not is_sane_root(path):
        return "unsafe"
    if is_reparse_point(path):
        return "reparse"
    # _real_dir — тот же _real_norm, но с кэшем по каталогу: разбор базы
    # правил проверяет так каждое dir-задание (около тысячи), и каждый
    # os.path.realpath — обращение к диску. Кэш снимает повторы, а для
    # одного и того же каталога ответ за время работы не меняется.
    if is_sensitive_user_path(_real_dir(path)):
        return "personal"
    return ""


def is_sane_root(path: str) -> bool:
    """
    Проверяет, что корень очистки безопасен.

    Отсекает то, что удалять нельзя ни при каких настройках среды:
        * пустой или относительный путь (иначе он превратится в текущий каталог);
        * корень диска (C:\\);
        * слишком короткий путь (C:\\Temp — это уже почти «весь диск»);
        * сетевой шар (\\server\\share — обращение к нему отдаёт наружу
          учётные данные пользователя, а чистить шары программа не умеет);
        * сам профиль пользователя, AppData, Windows, ProgramData целиком.
    """
    if not path or not os.path.isabs(path):
        return False
    # "\\?\C:\Temp\Sub" — тот же каталог, но ни одно сравнение с ним не
    # сойдётся: ни чёрный список, ни белый. Такой корень не берём.
    if has_device_prefix(path) or is_unc_path(path):
        return False
    p = _norm(_expand_short_names(path))
    _drive, tail = os.path.splitdrive(p)
    parts = [part for part in tail.split(os.sep) if part]
    if len(parts) < 2:
        return False
    env = get_env_paths()
    forbidden = [env.get(key) or "" for key in
                 ("userprofile", "local", "roaming", "windir", "programdata")]
    # AppData целиком (родитель Local и Roaming) — тоже слишком широко.
    if env.get("userprofile"):
        forbidden.append(os.path.join(env["userprofile"], "AppData"))
    for base in forbidden:
        if base and os.path.isabs(base) and p == _norm(base):
            return False
    return True


# Личные папки пользователя: даже если путь формально «глубокий», чистить
# их содержимое автоочисткой нельзя — там документы, а не мусор.
SENSITIVE_USER_DIRS = {
    "documents", "desktop", "downloads", "pictures", "music", "videos",
    "onedrive", "favorites", "links", "saved games", "contacts", "searches",
    "3d objects", "рабочий стол", "документы", "загрузки", "изображения",
    "музыка", "видео",
}


@lru_cache(maxsize=1)
def _profile_norm() -> str:
    """
    Нормализованный профиль пользователя (кеш).

    is_sensitive_user_path вызывается на каждый удаляемый файл, а профиль
    за время работы не меняется: без кеша его нормализация (abspath +
    разбиение по компонентам) повторялась десятки тысяч раз впустую.
    """
    return _norm(get_env_paths().get("userprofile") or "")


# Кэш вердикта по НОРМАЛИЗОВАННОМУ каталогу: файлы одного каталога дают
# одинаковый ответ, а is_sensitive_user_path вызывается на каждый файл.
# Сбрасывается в reset_protection_cache() (как и остальные кэши путей) —
# иначе после подмены USERPROFILE в тестах остались бы старые вердикты.
_SENSITIVE_DIR_CACHE_MAX = _CACHE_LIMIT
_sensitive_dir_cache: dict = {}


def _sensitive_dir_raw(d: str) -> bool:
    """Вердикт is_sensitive_user_path для нормализованного каталога (без кэша)."""
    parts = d.split(os.sep)
    profile = _profile_norm()
    # <диск>:\Users\<кто-то>\... — если это не мой профиль, трогать нельзя.
    if len(parts) >= 3 and parts[1] == "users" and profile:
        mine = profile.split(os.sep)[-1]
        if parts[2] != mine:
            return True
    if profile and d.startswith(profile + os.sep):
        first = d[len(profile) + 1:].split(os.sep)[0]
        if first in SENSITIVE_USER_DIRS:
            return True
    return "onedrive" in parts


def is_sensitive_user_path(path: str) -> bool:
    """
    True, если путь лежит внутри ЛИЧНОЙ папки пользователя.

    Проверяются ДВА случая, а не один:

    * свой профиль — по первому компоненту после `%USERPROFILE%`
      (Documents, Desktop, Downloads...);
    * чужой профиль (`C:\\Users\\Кто-то\\...`) — целиком. Раньше проверка
      была привязана только к профилю запустившего, и правило из чужого
      winapp2.ini вида ``FileKey1=C:\\Users\\Другой\\Documents|*|RECURSE``
      проходило все фильтры: путь «глубокий», не системный, не в моём
      профиле. Программа работает от администратора, поэтому чужие
      документы действительно удалялись. Любой профиль, кроме своего, —
      личные данные: чистить там нечего.

    Вердикт кэшируется по родительскому каталогу: файлы одного каталога
    дают одинаковый ответ. Сам файл может изменить ответ только одним
    компонентом имени — "onedrive" (или личной папкой прямо в профиле,
    если родитель и есть профиль).
    """
    if is_unc_path(path):
        return False
    p = _norm(_expand_short_names(path))
    return _is_sensitive_norm(p)


def _is_sensitive_norm(p: str) -> bool:
    """Вердикт для УЖЕ нормализованного пути p (см. is_sensitive_user_path)."""
    if not p:
        return False
    sep = os.sep
    cut = p.rfind(sep)
    if cut < 0:
        d, name = "", p
    else:
        d, name = p[:cut], p[cut + 1:]
    cached = _sensitive_dir_cache.get(d)
    if cached is None:
        cached = _sensitive_dir_raw(d)
        _cache_store(_sensitive_dir_cache, d, cached, _SENSITIVE_DIR_CACHE_MAX)
    if cached:
        return True
    # Вердикт каталога ложный — проверить, не делает ли путь личным само имя.
    if not name:
        return False
    if name == "onedrive":
        return True
    profile = _profile_norm()
    if not profile:
        return False
    # Прямой потомок профиля: первый компонент после профиля — это имя.
    if d == profile and name in SENSITIVE_USER_DIRS:
        return True
    # <диск>:\Users\<имя>: имя — это компонент parts[2], его проверяем здесь.
    if name != profile.split(sep)[-1] and d.endswith(sep + "users"):
        parts_d = d.split(sep)
        if len(parts_d) == 2 and parts_d[1] == "users":
            return True
    return False


def is_system_managed_dir(path: str) -> bool:
    """
    True, если это служебный каталог, у которого можно чистить ТОЛЬКО содержимое.

    Речь о подпапках Windows и ProgramData из списка исключений
    (_protected_exceptions): C:\\Windows\\Temp, Prefetch, Logs, Minidump,
    SoftwareDistribution\\Download, WER, кэши лаунчеров. Внутри них удалять
    файлы можно и нужно, а вот саму папку — нельзя: Windows и установщики
    рассчитывают на то, что она существует.

    Зачем отдельная проверка: флаг REMOVESELF приходит из внешней базы
    правил (winapp2.ini), и правило вида
    ``FileKey1=%windir%\\Temp|*|RECURSE|REMOVESELF`` удаляло сам C:\\Windows\\Temp.
    Встроенные категории так не делают (для системного Temp корень не
    удаляется), но чужое правило об этом не знает.
    """
    if not isinstance(path, str) or not path:
        return False
    p = _norm(_expand_short_names(path))
    return any(p == exc for exc in _protected_exceptions())


# =============================================================================
# 3. ОКРУЖЕНИЕ
# =============================================================================

def get_env_paths() -> dict:
    """
    Возвращает словарь основных путей текущего пользователя.
    Значения берутся из переменных среды, поэтому функцию удобно
    тестировать, подменяя переменные (что и делается в тестах).
    """
    userprofile = os.environ.get("USERPROFILE", "")
    local = os.environ.get("LOCALAPPDATA") or os.path.join(userprofile, "AppData", "Local")
    roaming = os.environ.get("APPDATA") or os.path.join(userprofile, "AppData", "Roaming")
    windir = os.environ.get("SystemRoot") or r"C:\Windows"
    temp = os.environ.get("TEMP") or os.path.join(local, "Temp")
    programdata = os.environ.get("ProgramData") or r"C:\ProgramData"
    programfiles = os.environ.get("ProgramFiles") or r"C:\Program Files"
    program_files_x86 = (os.environ.get("ProgramFiles(x86)")
                         or r"C:\Program Files (x86)")
    return {
        "userprofile": userprofile,
        "local": local,
        "roaming": roaming,
        "windir": windir,
        "temp": temp,
        "programdata": programdata,
        "programfiles": programfiles,
        "programfiles_x86": program_files_x86,
    }


# =============================================================================
# 8. БРАУЗЕРЫ (описание + проверка процессов + поиск профилей)
# =============================================================================

# Описание поддерживаемых браузеров.
#   kind        — тип движка (chromium / firefox), определяет структуру профилей;
#   processes   — имена процессов (для проверки "закрыт ли браузер");
#   user_data   — функция, возвращающая каталог с профилями (для chromium).
BROWSERS = {
    "chrome": {
        "title": "Google Chrome",
        "processes": ["chrome.exe"],
        "kind": "chromium",
        "user_data": lambda env: os.path.join(env["local"], "Google", "Chrome", "User Data"),
    },
    "yandex": {
        "title": "Яндекс.Браузер",
        "title_en": "Yandex Browser",
        "processes": ["browser.exe"],
        "kind": "chromium",
        "user_data": lambda env: os.path.join(env["local"], "Yandex", "YandexBrowser", "User Data"),
    },
    "edge": {
        "title": "Microsoft Edge",
        "processes": ["msedge.exe"],
        "kind": "chromium",
        "user_data": lambda env: os.path.join(env["local"], "Microsoft", "Edge", "User Data"),
    },
    "firefox": {
        "title": "Mozilla Firefox",
        "processes": ["firefox.exe"],
        "kind": "firefox",
    },
}

# Где искать исполняемый файл браузера. Пути строятся от корней из
# get_env_paths(): так их можно проверить в песочнице, подменив переменные
# среды, и не читать реестр ради запуска приватного окна.
_BROWSER_EXE_PATHS = {
    "chrome": (
        ("local", "Google", "Chrome", "Application", "chrome.exe"),
        ("programfiles", "Google", "Chrome", "Application", "chrome.exe"),
        ("programfiles_x86", "Google", "Chrome", "Application", "chrome.exe"),
    ),
    "yandex": (
        ("local", "Yandex", "YandexBrowser", "Application", "browser.exe"),
        ("programfiles", "Yandex", "YandexBrowser", "Application",
         "browser.exe"),
        ("programfiles_x86", "Yandex", "YandexBrowser", "Application",
         "browser.exe"),
    ),
    "edge": (
        ("programfiles_x86", "Microsoft", "Edge", "Application",
         "msedge.exe"),
        ("programfiles", "Microsoft", "Edge", "Application", "msedge.exe"),
    ),
    "firefox": (
        ("programfiles", "Mozilla Firefox", "firefox.exe"),
        ("programfiles_x86", "Mozilla Firefox", "firefox.exe"),
    ),
}


def browser_executable(key: str, env: dict | None = None) -> str:
    """Путь к exe браузера ("" — не найден).

    Только стандартные каталоги установки: реестр для запуска не читается,
    а найденный путь всё равно проверяется на существование.
    """
    env = env or get_env_paths()
    for parts in _BROWSER_EXE_PATHS.get(key, ()):
        root = env.get(parts[0]) or ""
        if not root:
            continue
        path = os.path.join(root, *parts[1:])
        if os.path.isfile(path):
            return path
    return ""


def detected_browsers(env: dict | None = None) -> list:
    """Найденные браузеры: [{"key", "title", "title_en", "path"}]."""
    env = env or get_env_paths()
    found = []
    for key, info in BROWSERS.items():
        path = browser_executable(key, env)
        if path:
            found.append({
                "key": key,
                "title": info.get("title", key),
                "title_en": info.get("title_en", ""),
                "path": path,
            })
    return found


def private_window_args(key: str, path: str) -> list:
    """Аргументы запуска приватного окна. Без оболочки: только список argv.

    Chromium-браузеры (Chrome, Edge, Яндекс) понимают ``--incognito``,
    Firefox — ``-private-window``. Никаких путей из сети или файла правил
    здесь нет, поэтому подстановка команд невозможна.
    """
    if not path:
        raise ValueError("browser path is empty")
    if BROWSERS.get(key, {}).get("kind") == "firefox":
        return [path, "-private-window"]
    return [path, "--incognito"]


def launch_private_browser(key: str, env: dict | None = None) -> bool:
    """Открывает приватное окно браузера. False — браузер не найден/не старт.

    Процесс запускается напрямую, без shell и без пользовательских строк.
    Swept при этом не закрывает обычные окна и не трогает профиль: приватная
    сессия не сохраняет куки и историю, а настройки остаются как есть.
    """
    path = browser_executable(key, env)
    if not path:
        return False
    try:
        args = private_window_args(key, path)
        subprocess.Popen(args, close_fds=True,
                         creationflags=CREATE_NO_WINDOW)
    except (OSError, ValueError):
        return False
    return True

# =============================================================================
# 8.1. РАЗДЕЛЬНЫЕ НАСТРОЙКИ ОЧИСТКИ БРАУЗЕРА (как в Wise Disk Cleaner)
# =============================================================================
# Конкретные удаляемые пути теперь описаны в BROWSER_SUBOPTIONS (ниже) —
# там же их можно гибко включать/выключать по отдельности.
#
# Каждый браузер теперь очищается не «всё сразу», а по отдельным
# переключаемым пунктам: кэш, cookie, история, сохранённые данные форм,
# значки сайтов и — отдельно, под защитой — сохранённые пароли. Пользователь
# сам решает, что трогать, через галочки в интерфейсе; выбор хранится в
# настройках и применяется и к ручной, и к запланированной очистке.
#
# Каждый пункт (sub-option) описывает цели (targets) относительно профиля:
#   type  — "dir" (папка целиком, remove_root=True) или "file" (файл);
#   name  — путь внутри профиля;
#   root  — "profile" (chromium: внутри User Data/Profile),
#           "local"   (firefox: LOCALAPPDATA/.../Profiles),
#           "roam"    (firefox: APPDATA/.../Profiles).
#   caution — True для необратимых/важных данных (пароли): по умолчанию ВЫКЛ.
BROWSER_SUBOPTIONS = {
    "chromium": [
        {"key": "cache", "title": "Кэш интернета", "title_en": "Internet cache",
         "targets": [
             {"type": "dir", "name": "Cache", "root": "profile"},
             {"type": "dir", "name": "Code Cache", "root": "profile"},
             {"type": "dir", "name": "GPUCache", "root": "profile"},
             {"type": "dir", "name": "Media Cache", "root": "profile"},
         ]},
        {"key": "cookies", "title": "Файлы cookie", "title_en": "Cookies",
         "targets": [
             {"type": "file", "name": os.path.join("Network", "Cookies"), "root": "profile"},
             {"type": "file", "name": os.path.join("Network", "Cookies-journal"), "root": "profile"},
             {"type": "file", "name": "Cookies", "root": "profile"},
             {"type": "file", "name": "Cookies-journal", "root": "profile"},
         ]},
        {"key": "history", "title": "История посещений и загрузок",
         "title_en": "Browsing & download history",
         "targets": [
             {"type": "file", "name": "History", "root": "profile"},
             {"type": "file", "name": "History-journal", "root": "profile"},
             {"type": "file", "name": "Visited Links", "root": "profile"},
         ]},
        {"key": "formdata", "title": "Сохранённые данные форм",
         "title_en": "Saved form data",
         "targets": [
             {"type": "file", "name": "Web Data", "root": "profile"},
             {"type": "file", "name": "Web Data-journal", "root": "profile"},
         ]},
        {"key": "favicons", "title": "Значки сайтов (favicons)",
         "title_en": "Site icons (favicons)",
         "targets": [
             {"type": "file", "name": "Favicons", "root": "profile"},
             {"type": "file", "name": "Favicons-journal", "root": "profile"},
         ]},
        {"key": "passwords", "title": "Сохранённые пароли", "title_en": "Saved passwords",
         "caution": True,
         "targets": [
             {"type": "file", "name": "Login Data", "root": "profile"},
             {"type": "file", "name": "Login Data-journal", "root": "profile"},
         ]},
    ],
    "firefox": [
        {"key": "cache", "title": "Кэш", "title_en": "Cache",
         "targets": [
             {"type": "dir", "name": "cache2", "root": "local"},
             {"type": "dir", "name": "startupCache", "root": "local"},
             {"type": "dir", "name": "thumbnails", "root": "local"},
         ]},
        {"key": "cookies", "title": "Файлы cookie", "title_en": "Cookies",
         "targets": [
             {"type": "file", "name": "cookies.sqlite", "root": "roam"},
             {"type": "file", "name": "cookies.sqlite-wal", "root": "roam"},
             {"type": "file", "name": "cookies.sqlite-shm", "root": "roam"},
         ]},
        # places.sqlite — ОБЩАЯ база истории и закладок Firefox: отдельного
        # файла только для истории не существует. Удаление этой базы уносит и
        # закладки (Firefox восстановит лишь последнюю резервную копию, то
        # есть всё добавленное после неё пропадёт). Поэтому пункт назван
        # прямо и помечен caution — раньше он выглядел как обычная «история».
        {"key": "history", "title": "История Firefox (удалит и закладки)",
         "title_en": "Firefox history (bookmarks are deleted too)",
         "caution": True,
         "targets": [
             {"type": "file", "name": "places.sqlite", "root": "roam"},
             {"type": "file", "name": "places.sqlite-wal", "root": "roam"},
             {"type": "file", "name": "places.sqlite-shm", "root": "roam"},
         ]},
        {"key": "formdata", "title": "Сохранённые данные форм",
         "title_en": "Saved form data",
         "targets": [
             {"type": "file", "name": "formhistory.sqlite", "root": "roam"},
             {"type": "file", "name": "formhistory.sqlite-wal", "root": "roam"},
             {"type": "file", "name": "formhistory.sqlite-shm", "root": "roam"},
         ]},
        {"key": "sitesettings", "title": "Настройки сайтов",
         "title_en": "Site settings",
         "targets": [
             {"type": "file", "name": "permissions.sqlite", "root": "roam"},
             {"type": "file", "name": "permissions.sqlite-wal", "root": "roam"},
             {"type": "file", "name": "permissions.sqlite-shm", "root": "roam"},
             {"type": "file", "name": "content-prefs.sqlite", "root": "roam"},
             {"type": "file", "name": "content-prefs.sqlite-wal", "root": "roam"},
             {"type": "file", "name": "content-prefs.sqlite-shm", "root": "roam"},
         ]},
        {"key": "passwords", "title": "Сохранённые пароли", "title_en": "Saved passwords",
         "caution": True,
         "targets": [
             {"type": "file", "name": "logins.json", "root": "roam"},
             {"type": "file", "name": "logins-backup.json", "root": "roam"},
             {"type": "file", "name": "key4.db", "root": "roam"},
             {"type": "file", "name": "key3.db", "root": "roam"},
         ]},
    ],
}


def get_browser_suboptions(key: str) -> list:
    """Возвращает список под-опций очистки для браузера (по ключу категории)."""
    kind = BROWSERS.get(key, {}).get("kind")
    return BROWSER_SUBOPTIONS.get(kind, [])


def default_browser_suboptions(key: str) -> set:
    """
    Набор под-опций, включённых по умолчанию. Из соображений безопасности
    по умолчанию очищается ТОЛЬКО кэш — cookie, история, формы, пароли и
    прочие личные данные пользователь включает сам, с предупреждением.
    """
    return {"cache"}


def browser_cache_only_options() -> dict:
    """Режим «только кэш» для всех браузеров: {ключ: {"cache"}}."""
    return {key: set(default_browser_suboptions(key)) for key in BROWSERS}


def is_browser_suboption_caution(sub: dict) -> bool:
    """
    Под-опция требует предупреждения перед включением: либо помечена
    явно (caution), либо это не кэш (удаляет личные данные браузера).
    """
    return bool(sub.get("caution")) or sub.get("key") != "cache"


def _resolve_browser_selected(key: str, selected) -> set:
    """Нормализует выбор под-опций: None → умолчание, иначе заданный набор."""
    if selected is None:
        return default_browser_suboptions(key)
    return set(selected)


def list_running_processes() -> set:
    """
    Возвращает множество имён запущенных процессов (в нижнем регистре).
    Используется системная утилита `tasklist` (никаких сторонних библиотек).
    """
    names = set()
    if not IS_WINDOWS:
        return names
    try:
        result = subprocess.run(
            [system_tool("tasklist.exe"), "/FO", "CSV", "/NH"],
            capture_output=True, text=True, errors="ignore",
            creationflags=CREATE_NO_WINDOW,
        )
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            # Первое поле CSV-строки — имя образа процесса.
            if line.startswith('"'):
                parts = line.split('"')
                name = parts[1] if len(parts) > 1 else ""
            else:
                name = line.split(",")[0]
            name = name.strip().lower()
            if name:
                names.add(name)
    except Exception:
        # Если tasklist недоступен — считаем, что процессов нет.
        pass
    return names


def is_browser_running(key: str, running: set | None = None) -> bool:
    """
    Проверяет, запущен ли браузер с указанным ключом.
    `running` — заранее полученный список процессов (чтобы не вызывать
    tasklist много раз подряд).
    """
    info = BROWSERS.get(key)
    if not info:
        return False
    procs = {p.lower() for p in info.get("processes", [])}
    if not procs:
        return False
    if running is None:
        running = list_running_processes()
    return bool(procs & running)


def get_running_browsers(keys=None) -> list:
    """Возвращает список ключей браузеров, которые сейчас запущены."""
    running = list_running_processes()
    result = []
    for key in BROWSERS:
        if keys is not None and key not in keys:
            continue
        if is_browser_running(key, running):
            result.append(key)
    return result


def _taskkill_image(taskkill: str, image: str, force: bool,
                    only_me: bool = True) -> None:
    """Закрывает процессы одного образа. Ошибки не поднимаются.

    `only_me` добавляет фильтр по текущему пользователю. Без него taskkill
    с правами администратора завершает процессы ВСЕХ сеансов: на машине с
    двумя активными пользователями «закрыть браузер перед очисткой» выкинуло
    бы второго из его вкладок, которые он не сохранял. Фильтр может не
    сработать на нестандартной локали — вызывающая сторона повторяет вызов
    без него, если браузер всё ещё работает.
    """
    argv = [taskkill, "/IM", image, "/T"]
    if force:
        argv.append("/F")
    user = os.environ.get("USERNAME") or ""
    if only_me and user:
        argv += ["/FI", "USERNAME eq {}".format(user)]
    try:
        subprocess.run(argv, capture_output=True, text=True, errors="ignore",
                       creationflags=CREATE_NO_WINDOW)
    except Exception:
        pass


def close_browsers(keys=None) -> int:
    """
    Пытается корректно закрыть запущенные браузеры из списка `keys`.
    Сначала посылает мягкий сигнал закрытия (WM_CLOSE, taskkill без /F),
    а если процесс не завершился — принудительно (/F /T).
    Возвращает количество браузеров, которые удалось закрыть.
    """
    if not IS_WINDOWS:
        return 0
    running = get_running_browsers(keys)
    if not running:
        return 0
    closed = 0
    taskkill = system_tool("taskkill.exe")
    for key in running:
        info = BROWSERS.get(key)
        if not info:
            continue
        # 1) Мягкое закрытие — браузер может сохранить сессию/вкладки.
        for proc in info.get("processes", []):
            _taskkill_image(taskkill, proc, force=False)
        time.sleep(0.6)
        # 2) Если не закрылся — принудительно завершаем дерево процессов.
        if is_browser_running(key):
            for proc in info.get("processes", []):
                _taskkill_image(taskkill, proc, force=True)
            time.sleep(0.6)
            # Фильтр по пользователю мог не сработать (доменная учётная
            # запись, локаль): повторяем без него, иначе функция молча
            # перестала бы закрывать браузер вообще.
            if is_browser_running(key):
                for proc in info.get("processes", []):
                    _taskkill_image(taskkill, proc, force=True, only_me=False)
                time.sleep(0.6)
        if not is_browser_running(key):
            closed += 1
    return closed


def get_chromium_profiles(user_data_dir: str) -> list:
    """Находит папки профилей Chromium-браузера (Default, Profile 1, ...)."""
    profiles = []
    if not user_data_dir or not os.path.isdir(user_data_dir):
        return profiles
    try:
        entries = sorted(os.listdir(user_data_dir))
    except OSError:
        return profiles
    for name in entries:
        full = os.path.join(user_data_dir, name)
        if not os.path.isdir(full):
            continue
        low = name.lower()
        # Признаки профиля: имя Default / Profile N, либо наличие Preferences.
        if low == "default" or low.startswith("profile ") \
                or os.path.isfile(os.path.join(full, "Preferences")):
            profiles.append(full)
    return profiles


def get_firefox_profiles(env: dict) -> list:
    """
    Возвращает список пар (папка_в_APPDATA, папка_в_LOCALAPPDATA) для профилей
    Firefox: история/куки лежат в APPDATA, а кэш — в LOCALAPPDATA.
    """
    roam_root = os.path.join(env["roaming"], "Mozilla", "Firefox", "Profiles")
    local_root = os.path.join(env["local"], "Mozilla", "Firefox", "Profiles")
    names = set()
    for root in (roam_root, local_root):
        if os.path.isdir(root):
            try:
                for name in os.listdir(root):
                    if os.path.isdir(os.path.join(root, name)):
                        names.add(name)
            except OSError:
                pass
    return [(os.path.join(roam_root, n), os.path.join(local_root, n))
            for n in sorted(names)]


# =============================================================================
# 4. ЦЕЛИ ОЧИСТКИ (категории)
# =============================================================================

# Метаданные категорий для GUI/CLI (порядок отображения).
CATEGORIES = [
    {"key": "temp_user",    "title": "Временные файлы пользователя (%TEMP%)",
     "title_en": "User temporary files (%TEMP%)",                          "group": "quick",   "icon": "🗂"},
    {"key": "temp_system",  "title": "Системный Temp (C:\\Windows\\Temp)",
     "title_en": "System Temp (C:\\Windows\\Temp)",                        "group": "quick",   "icon": "🗂"},
    {"key": "update_cache", "title": "Кэш обновлений Windows",
     "title_en": "Windows update cache",                                   "group": "quick",   "icon": "🔄"},
    {"key": "logs_dumps",   "title": "Логи (.log) и дампы памяти (.dmp)",
     "title_en": "Logs (.log) and memory dumps (.dmp)",                    "group": "quick",   "icon": "📄"},
    {"key": "recycle",      "title": "Корзина Windows",
     "title_en": "Windows Recycle Bin",                                    "group": "quick",   "icon": "🗑"},

    # Дополнительные места: в интерфейсе это ОДНА свёрнутая строка (см.
    # COLLAPSED_GROUPS), чтобы список категорий не разрастался. Всё здесь —
    # кэш, эскизы и логи, которые система и приложения создают заново.
    # Стоит сразу после быстрой очистки: это тот же класс мусора.
    {"key": "thumb_cache",   "title": "Эскизы, иконки, кэш шрифтов",
     "title_en": "Thumbnails, icons, font cache",                          "group": "extra",   "icon": "🖼"},
    {"key": "prefetch",      "title": "Prefetch (кэш запуска программ)",
     "title_en": "Prefetch (app launch cache)",                            "group": "extra",   "icon": "⚡"},
    {"key": "delivery_opt",  "title": "Кэш оптимизации доставки",
     "title_en": "Delivery Optimization cache",                            "group": "extra",   "icon": "📦"},
    {"key": "shader_cache",  "title": "Кэш шейдеров видеокарты",
     "title_en": "GPU shader cache",                                       "group": "extra",   "icon": "🎛"},

    # Кэши конкретных приложений — отдельная группа, чтобы во вкладке
    # «Очистка» они попадали в раздел «Приложения», а не в системный мусор.
    {"key": "office_cache",  "title": "Кэш Microsoft Office",
     "title_en": "Microsoft Office cache",                          "group": "apps_cache", "icon": "📊"},
    {"key": "discord_cache", "title": "Discord",                    "group": "apps_cache", "icon": "💬"},
    {"key": "spotify_cache", "title": "Spotify",                    "group": "apps_cache", "icon": "🎵"},

    {"key": "chrome",       "title": "Google Chrome",                      "group": "privacy", "icon": "🌐"},
    {"key": "yandex",       "title": "Яндекс.Браузер", "title_en": "Yandex Browser",
                                                                           "group": "privacy", "icon": "🌐"},
    {"key": "edge",         "title": "Microsoft Edge",                     "group": "privacy", "icon": "🌐"},
    {"key": "firefox",      "title": "Mozilla Firefox",                    "group": "privacy", "icon": "🦊"},

    # Игровые лаунчеры: только кэши, логи и временные данные.
    {"key": "game_steam",    "title": "Steam",                                 "group": "games",   "icon": "🎮"},
    {"key": "game_epic",     "title": "Epic Games Launcher",                   "group": "games",   "icon": "🎮"},
    {"key": "game_ubisoft",  "title": "Ubisoft Connect",                        "group": "games",   "icon": "🎮"},
    {"key": "game_ea",       "title": "EA App",                               "group": "games",   "icon": "🎮"},
    {"key": "game_battlenet","title": "Battle.net",                           "group": "games",   "icon": "🎮"},
    {"key": "game_gog",      "title": "GOG Galaxy",                            "group": "games",   "icon": "🎮"},
]

# Заголовки групп категорий.
GROUP_TITLES = {
    "quick": "Быстрая очистка",
    "extra": "Дополнительные места",
    "apps_cache": "Кэш приложений",
    "privacy": "Кэш браузеров",
    "games": "Игровые лаунчеры",
}

# То же на английском (используется при переключении языка интерфейса).
GROUP_TITLES_EN = {
    "quick": "Quick cleanup",
    "extra": "More places",
    "apps_cache": "App caches",
    "privacy": "Browser cache",
    "games": "Game launchers",
}

# Группы, которые в интерфейсе свёрнуты в одну строку и раскрываются по клику:
# новых пунктов становится больше, а список категорий — нет.
COLLAPSED_GROUPS = {"extra"}

# Верхнеуровневые разделы вкладки «Очистка»: системный мусор отдельно, данные
# приложений отдельно. Внутри раздела группы идут в порядке перечисления.
CATEGORY_SECTIONS = (
    ("system", ("quick", "extra")),
    ("apps", ("apps_cache", "privacy", "games")),
)

SECTION_TITLES = {
    "system": "Система",
    "apps": "Приложения",
}

# Разделы, в которые попадают категории из winapp2.ini: системные разделы —
# в «Систему», приложения — в «Приложения». Ключ раздела совпадает с областью
# (scope), которую определяет cleaner_apps.section_scope().
LIBRARY_SCOPES = ("system", "apps")

SECTION_TITLES_EN = {
    "system": "System",
    "apps": "Applications",
}


def group_title(key: str) -> str:
    """Название группы категорий с учётом текущего языка."""
    return i18n.pick(GROUP_TITLES.get(key, key), GROUP_TITLES_EN.get(key, ""))


def section_title(key: str) -> str:
    """Название раздела вкладки «Очистка» с учётом текущего языка."""
    return i18n.pick(SECTION_TITLES.get(key, key), SECTION_TITLES_EN.get(key, ""))


def section_of_category(key: str) -> str:
    """К какому разделу («system»/«apps») относится категория."""
    cat = get_category(key)
    group = (cat or {}).get("group", "")
    for section_key, groups in CATEGORY_SECTIONS:
        if group in groups:
            return section_key
    return CATEGORY_SECTIONS[0][0]


def section_categories(section_key: str) -> list:
    """Категории раздела в порядке отображения (для счётчиков в GUI)."""
    groups = dict(CATEGORY_SECTIONS).get(section_key, ())
    return [cat for cat in CATEGORIES if cat["group"] in groups]


def category_title(key: str) -> str:
    """Название категории с учётом текущего языка."""
    cat = get_category(key)
    return i18n.fld(cat, "title") if cat else key

# Категории-браузеры (для них делаем проверку "закрыт ли браузер").
BROWSER_KEYS = {"chrome", "yandex", "edge", "firefox"}

# Категории, которые включаются только с предупреждением: удаление безопасно,
# но последствия видны сразу (игры дольше грузятся, шейдеры компилируются
# заново). Про такие честнее сказать до нажатия, чем объяснять после.
WARN_ON_ENABLE = {"shader_cache"}


# ---------------------------------------------------------------------------
# ДИНАМИЧЕСКИЕ КАТЕГОРИИ (приложения)
# ---------------------------------------------------------------------------
# Категории приложений (вкладка «Приложения») нельзя записать в CATEGORIES:
# их набор зависит от того, что установлено на машине и что лежит в
# winapp2.ini. Поэтому они регистрируются во время работы, а ядро спрашивает
# их через те же get_category()/get_jobs(). Благодаря этому сканирование,
# белый список и удаление работают для них ровно тем же кодом, что и для
# встроенных категорий — со всеми проверками безопасности.
_DYNAMIC_CATEGORIES: dict = {}
_DYNAMIC_JOBS: dict = {}
_DYNAMIC_REG_RULES: dict = {}


def register_dynamic_category(key: str, category: dict, jobs_factory,
                              reg_rules: list | None = None) -> None:
    """
    Регистрирует категорию, известную только во время работы.

    key          — уникальный ключ (для приложений "app:<слаг>");
    category     — метаданные в формате CATEGORIES (title, icon, group…);
    jobs_factory — функция без аргументов, возвращающая список заданий.
    """
    if not key or not isinstance(key, str) or not callable(jobs_factory):
        return
    meta = dict(category or {})
    meta["key"] = key
    _DYNAMIC_CATEGORIES[key] = meta
    _DYNAMIC_JOBS[key] = jobs_factory
    _DYNAMIC_REG_RULES[key] = list(reg_rules or [])


def clear_dynamic_categories(prefix: str = "") -> int:
    """Убирает зарегистрированные категории (все или с указанным префиксом)."""
    keys = [k for k in _DYNAMIC_JOBS if k.startswith(prefix)]
    for key in keys:
        _DYNAMIC_JOBS.pop(key, None)
        _DYNAMIC_CATEGORIES.pop(key, None)
        _DYNAMIC_REG_RULES.pop(key, None)
    return len(keys)


def dynamic_category_keys() -> list:
    """Ключи зарегистрированных динамических категорий (в порядке регистрации)."""
    return list(_DYNAMIC_CATEGORIES)


def get_reg_rules(key: str) -> list:
    """Правила RegKey категории (пусто для встроенных категорий)."""
    return list(_DYNAMIC_REG_RULES.get(key) or [])


def get_category(key: str) -> dict | None:
    """Возвращает метаданные категории по ключу (встроенной или динамической)."""
    for cat in CATEGORIES:
        if cat["key"] == key:
            return cat
    return _DYNAMIC_CATEGORIES.get(key)


def get_jobs(key: str, selected=None) -> list:
    """
    Строит список заданий удаления для категории.

    Для браузеров `selected` — набор включённых под-опций (ключи из
    BROWSER_SUBOPTIONS, например {"cache","cookies"}). Если None — берётся
    умолчание (default_browser_suboptions). Для остальных категорий
    параметр игнорируется.

    Каждое задание — словарь с полем "type":
        * "dir"     — удалить содержимое каталога (сам каталог остаётся);
        * "glob"    — удалить файлы по маске внутри каталога (рекурсивно);
        * "file"    — удалить конкретный файл;
        * "recycle" — очистить Корзину через Windows API.

    У заданий приложений (динамические категории) могут быть ещё два поля:
        * "recursive" — для "glob": обходить ли подкаталоги (по умолчанию да);
        * "exclude"   — список исключений (см. _is_excluded).
    """
    factory = _DYNAMIC_JOBS.get(key)
    if factory is not None:
        return list(factory())

    env = get_env_paths()
    jobs = []

    # ---------- БЫСТРАЯ ОЧИСТКА ----------
    if key == "temp_user":
        jobs.append({"type": "dir", "path": env["temp"], "label": "%TEMP%"})

    elif key == "temp_system":
        jobs.append({"type": "dir",
                     "path": os.path.join(env["windir"], "Temp"),
                     "label": "Windows\\Temp"})

    elif key == "update_cache":
        jobs.append({"type": "dir",
                     "path": os.path.join(env["windir"], "SoftwareDistribution", "Download"),
                     "label": "SoftwareDistribution\\Download"})

    elif key == "logs_dumps":
        # Системные папки, где лежат логи и дампы памяти.
        roots = [
            os.path.join(env["windir"], "Logs"),
            os.path.join(env["windir"], "System32", "LogFiles"),
            os.path.join(env["windir"], "Temp"),
            os.path.join(env["windir"], "Minidump"),
            os.path.join(env["local"], "CrashDumps"),
            os.path.join(env["local"], "Microsoft", "Windows", "WER"),
            os.path.join(env["programdata"], "Microsoft", "Windows", "WER"),
        ]
        for root in roots:
            jobs.append({"type": "glob", "path": root,
                         "patterns": ["*.log", "*.dmp", "*.mdmp"],
                         "label": root})

    elif key == "recycle":
        jobs.append({"type": "recycle"})

    # ---------- КЭШ БРАУЗЕРОВ ----------
    # Только выбранные под-опции (selected) — иначе умолчание (всё, кроме
    # сохранённых паролей). Это и есть «настройки как в Wise Disk Cleaner».
    elif key in ("chrome", "yandex", "edge"):
        selected = _resolve_browser_selected(key, selected)
        subs = get_browser_suboptions(key)
        active = {s["key"] for s in subs if s["key"] in selected}
        user_data = BROWSERS[key]["user_data"](env)
        for profile in get_chromium_profiles(user_data):
            for sub in subs:
                if sub["key"] not in active:
                    continue
                for t in sub["targets"]:
                    if t["type"] == "dir":
                        jobs.append({"type": "dir",
                                     "path": os.path.join(profile, t["name"]),
                                     "remove_root": True,
                                     "label": os.path.basename(profile) + "\\" + t["name"]})
                    else:
                        jobs.append({"type": "file",
                                     "path": os.path.join(profile, t["name"]),
                                     "label": os.path.basename(profile) + "\\" + t["name"]})

    elif key == "firefox":
        selected = _resolve_browser_selected(key, selected)
        subs = get_browser_suboptions(key)
        active = {s["key"] for s in subs if s["key"] in selected}
        for roam_prof, local_prof in get_firefox_profiles(env):
            for sub in subs:
                if sub["key"] not in active:
                    continue
                for t in sub["targets"]:
                    if t["root"] == "local":
                        base = local_prof
                    else:  # "roam" — файлы истории/куки/паролей в APPDATA
                        base = roam_prof
                    if t["type"] == "dir":
                        jobs.append({"type": "dir",
                                     "path": os.path.join(base, t["name"]),
                                     "remove_root": True,
                                     "label": os.path.basename(base) + "\\" + t["name"]})
                    else:
                        jobs.append({"type": "file",
                                     "path": os.path.join(base, t["name"]),
                                     "label": os.path.basename(base) + "\\" + t["name"]})

    # ---------- ИГРОВЫЕ ЛАУНЧЕРЫ -------------------------------------------
    # Удаляются ТОЛЬКО кэш/логи/temp и папки незавершённых загрузок.
    # Установленные игры, сохранения и метаданные (steamapps\common, *.acf,
    # depotcache) не затрагиваются. Корневые папки сохраняются (без remove_root)
    # — очищается только их содержимое.
    elif key == "game_steam":
        # Путь строится из переменной среды, а не хардкодится под диск C:
        # (см. _protected_exceptions — белый список должен совпадать с ним).
        steam_root = os.path.join(env["programfiles_x86"], "Steam")
        for sub in ("appcache", "cache", "logs", "tmp",
                    os.path.join("steamapps", "downloading")):
            jobs.append({"type": "dir",
                         "path": os.path.join(steam_root, sub),
                         "label": "Steam\\" + sub})

    elif key == "game_epic":
        epic = os.path.join(env["local"], "EpicGamesLauncher", "Saved")
        jobs.append({"type": "dir",
                     "path": os.path.join(epic, "webcache"),
                     "label": "Epic\\webcache"})
        jobs.append({"type": "dir",
                     "path": os.path.join(epic, "Logs"),
                     "label": "Epic\\Logs"})
        jobs.append({"type": "dir",
                     "path": os.path.join(env["programdata"], "Epic",
                                          "EpicGamesLauncher", "Data", "ManifestCache"),
                     "label": "Epic\\ManifestCache"})

    elif key == "game_ubisoft":
        jobs.append({"type": "dir",
                     "path": os.path.join(env["programdata"], "Ubisoft Launcher", "cache"),
                     "label": "Ubisoft\\cache"})
        jobs.append({"type": "dir",
                     "path": os.path.join(env["local"], "Ubisoft Game Launcher", "cache"),
                     "label": "Ubisoft\\cache (профиль)"})

    elif key == "game_ea":
        jobs.append({"type": "dir",
                     "path": os.path.join(env["local"], "EADesktop", "Logs"),
                     "label": "EA\\Logs"})

    elif key == "game_battlenet":
        jobs.append({"type": "dir",
                     "path": os.path.join(env["local"], "Battle.net", "Cache"),
                     "label": "Battle.net\\Cache"})

    elif key == "game_gog":
        jobs.append({"type": "dir",
                     "path": os.path.join(env["programdata"], "GOG.com", "Galaxy", "cache"),
                     "label": "GOG\\cache"})

    # ---------- ДОПОЛНИТЕЛЬНЫЕ МЕСТА ---------------------------------------
    # Общее правило то же: чистим только кэш/логи. Ничего пользовательского
    # (сохранения, документы, пароли) здесь нет — всё это система и
    # приложения создают заново при следующем запуске.
    elif key == "thumb_cache":
        # Эскизы и иконки Проводника. Пока Проводник открыт, часть файлов
        # занята — недоступные просто пропускаются, остальное он пересоздаст.
        jobs.append({"type": "glob",
                     "path": os.path.join(env["local"], "Microsoft", "Windows", "Explorer"),
                     "patterns": ["thumbcache_*.db", "iconcache_*.db"],
                     "label": "Explorer\\thumbcache"})
        # Кэш шрифтов — только сами файлы кэша (*.dat), а не вся папка:
        # если рядом окажется что-то ещё, оно должно остаться.
        jobs.append({"type": "glob",
                     "path": os.path.join(env["local"], "FontCache"),
                     "patterns": ["fontcache*.dat"],
                     "label": "FontCache"})

    elif key == "prefetch":
        # Windows пересоздаёт Prefetch сама; первый запуск программ после
        # очистки будет чуть медленнее, дальше — как обычно.
        jobs.append({"type": "dir",
                     "path": os.path.join(env["windir"], "Prefetch"),
                     "label": "Windows\\Prefetch"})

    elif key == "delivery_opt":
        # Кэш «Оптимизации доставки» (те же файлы, что чистит «Очистка диска»).
        jobs.append({"type": "dir",
                     "path": os.path.join(env["windir"], "ServiceProfiles",
                                          "NetworkService", "AppData", "Local",
                                          "Microsoft", "Windows",
                                          "DeliveryOptimization", "Cache"),
                     "label": "DeliveryOptimization\\Cache"})

    elif key == "shader_cache":
        # Кэш скомпилированных шейдеров GPU: драйвер соберёт его заново.
        for sub in (("D3DSCache",),
                    ("NVIDIA", "DXCache"),
                    ("NVIDIA", "GLCache"),
                    ("AMD", "DxCache"),
                    ("AMD", "DxcCache"),
                    ("Intel", "ShaderCache")):
            jobs.append({"type": "dir",
                         "path": os.path.join(env["local"], *sub),
                         "label": "\\".join(sub)})

    elif key == "office_cache":
        # Кэш «открытых недавно» файлов Office. Сами документы не трогаем —
        # они лежат в личных папках, а сюда попадают только их копии.
        for ver in ("16.0", "15.0"):
            jobs.append({"type": "dir",
                         "path": os.path.join(env["local"], "Microsoft",
                                              "Office", ver, "OfficeFileCache"),
                         "label": "Office {}\\OfficeFileCache".format(ver)})

    elif key == "discord_cache":
        for app in ("discord", "discordcanary", "discordptb"):
            root = os.path.join(env["roaming"], app)
            for sub in ("Cache", "Code Cache", "GPUCache"):
                jobs.append({"type": "dir",
                             "path": os.path.join(root, sub),
                             "label": app + "\\" + sub})

    elif key == "spotify_cache":
        # Storage — скачанные для офлайна треки, Data — служебный кэш.
        root = os.path.join(env["local"], "Spotify")
        for sub in ("Storage", "Data"):
            jobs.append({"type": "dir",
                         "path": os.path.join(root, sub),
                         "label": "Spotify\\" + sub})

    return jobs


class AllowedPaths(TypedDict):
    """
    Белый список категории — то, что разрешено удалять.

    Тип описан явно, чтобы опечатка вроде allowed["real_dir"] становилась
    ошибкой в редакторе, а не KeyError на трёх тысячах файлов.
    """

    dirs: set
    files: set
    real_dirs: dict


def build_allowed(key: str, selected=None) -> AllowedPaths:
    """
    Строит БЕЛЫЙ СПИСОК для категории — то, что реально разрешено удалять.
    Возвращает {"dirs": set(), "files": set()} с нормализованными путями.
    Всё, что не попало сюда, удалить нельзя (защита от ошибок логики).

    Ненадёжные корни (пустой путь, корень диска, профиль пользователя)
    в белый список не попадают — см. is_sane_root().
    """
    dirs, files = set(), set()
    for job in get_jobs(key, selected):
        jtype = job.get("type")
        path = job.get("path") or ""
        if jtype in ("dir", "glob"):
            if not clean_root_reason(path):
                dirs.add(_norm(path))
        elif jtype == "file":
            if path and os.path.isabs(path) and not is_reparse_point(path):
                files.add(_norm(path))
    # Реальные пути разрешённых каталогов считаем один раз: раскрытие
    # junction'ов на каждый файл стоило около 85 мкс на файл.
    real_dirs = {d: _real_norm(d) for d in dirs}
    return {"dirs": dirs, "files": files, "real_dirs": real_dirs}


def _in_allowed(path: str, allowed: AllowedPaths,
                check_reparse: bool = True) -> bool:
    """
    Проверяет, входит ли путь в белый список (точный файл или внутри каталога).

    Дополнительно отсекает обход через ссылки: если файл является reparse-точкой
    или реальный путь (после раскрытия junction/symlink) выходит за пределы
    разрешённого каталога, удаление запрещается.

    check_reparse=False — вызывающий (safe_delete_file) уже проверил
    reparse-точку сам и проверит её ещё раз прямо перед удалением (TOCTOU).
    """
    p = _norm(path)
    if check_reparse and is_reparse_point(path):
        return False
    if p in allowed.get("files", set()):
        # Отдельно разрешённый файл тоже не должен оказаться в личной папке:
        # проверка ниже касается только каталогов, и без этой строки файл,
        # попавший в белый список по имени, обходил бы её.
        real_path = os.path.join(_real_dir(os.path.dirname(path)),
                                 os.path.basename(path).lower())
        return not is_sensitive_user_path(real_path)
    dirs = allowed.get("dirs") or set()
    # Разрешённый каталог ищем подъёмом по родителям: O(глубину пути)
    # проверок множества вместо перебора ВСЕХ dirs категории на каждый файл
    # (у категорий из winapp2.ini заданий бывают десятки).
    d = None
    if p in dirs:
        d = p
    else:
        sep = os.sep
        cur = p
        while True:
            cut = cur.rfind(sep)
            if cut <= 0:
                break
            cur = cur[:cut]
            if cur in dirs:
                d = cur
                break
    if d is None:
        return False
    # Ссылка внутри каталога могла увести за его пределы — сверяем
    # реальные пути, а не только строковое совпадение. Реальный путь
    # файла считаем через кэш по каталогу: родитель + имя файла.
    # Родитель и имя — через rfind, без os.path.dirname/basename/join:
    # на каждый файл это заметная экономия вызовов ntpath.
    sep = os.sep
    cut = p.rfind(sep)
    if cut < 0:
        parent, name = "", p
    elif cut == 2 and p[1:3] == ":\\":
        parent, name = p[:3], p[3:]
    else:
        parent, name = p[:cut], p[cut + 1:]
    real_dirs = allowed.get("real_dirs") or {}
    real_dir = real_dirs.get(d) or _real_dir(d)
    real_parent = _real_dir(parent)
    real_path = (real_parent + name) if real_parent.endswith(sep) else (real_parent + sep + name)
    if not (real_path == real_dir or real_path.startswith(real_dir + sep)):
        return False
    # Последняя линия защиты: в личных папках не удаляем ничего.
    # real_path уже нормализован (_real_dir + имя из _norm(p)).
    return not _is_sensitive_norm(real_path)


# =============================================================================
# 5. СКАНИРОВАНИЕ (только чтение — ничего не удаляет)
# =============================================================================

class _ExcludeRules:
    """
    Исключения категории, приведённые к виду, готовому для сверки.

    Правила приходят из winapp2.ini (ExcludeKey) и имеют вид
    (вид, цель, маска):
        * ("file", путь, "")   — ровно этот файл;
        * ("path", путь, "")   — файл внутри этого каталога (и подкаталогов);
        * ("mask", каталог, маска) — файлы по маске в этом каталоге.

    Раньше каждое правило нормализовало свою цель НА КАЖДЫЙ ФАЙЛ: на дереве
    из 7000 файлов с тремя исключениями это 21 000 лишних нормализаций
    (abspath + разбиение по компонентам) — обход замедлялся в 3,7 раза.
    Теперь цели нормализуются один раз на задание, а сверка сводится
    к проверке множества и префиксов.
    """

    __slots__ = ("files", "paths", "masks")

    def __init__(self, rules):
        files, paths, masks = set(), [], []
        for rule in rules or ():
            try:
                kind, target, mask = rule
            except (TypeError, ValueError):
                continue
            t = _norm(target or "")
            if not t:
                continue
            if kind == "file":
                files.add(t)
            elif kind == "path":
                paths.append(t)
            elif kind == "mask" and mask:
                masks.append((t, str(mask).lower()))
        self.files = files
        self.paths = tuple(paths)
        self.masks = tuple(masks)

    def match(self, path: str, folder: str = "", name: str = "") -> bool:
        """True, если путь попадает под исключение."""
        if not (self.files or self.paths or self.masks):
            return False
        p = _norm(path)
        if self.files and p in self.files:
            return True
        sep = os.sep
        for target in self.paths:
            if p == target or p.startswith(target + sep):
                return True
        if self.masks:
            if not name:
                cut = p.rfind(sep)
                if cut >= 0:
                    folder, name = p[:cut], p[cut + 1:]
                else:
                    folder, name = "", p
            for target, mask in self.masks:
                if folder == target and fnmatch.fnmatch(name, mask):
                    return True
        return False


def _prepare_excludes(rules):
    """Готовит правила исключений один раз (или возвращает готовые)."""
    if not rules:
        return None
    if isinstance(rules, _ExcludeRules):
        return rules
    return _ExcludeRules(rules)


def _is_excluded(path: str, rules) -> bool:
    """
    True, если файл попадает под одно из исключений категории.

    Исключения применяются НА ЭТАПЕ СБОРА: файл, который исключён, никогда не
    попадает в список на удаление, поэтому и очистка его не тронет.

    Принимает как сырой список правил, так и уже подготовленный _ExcludeRules:
    обход дерева готовит его один раз и передаёт сюда готовым.
    """
    if not rules:
        return False
    return _prepare_excludes(rules).match(path)


def _collect_dir(root: str, result: dict, excludes=None, seen=None) -> None:
    """Рекурсивно собирает файлы и подкаталоги внутри `root`.

    Обход идёт на os.scandir, а не на os.walk: у каждой записи размер и
    атрибут reparse-точки берутся из одного stat (он кэшируется в записи),
    тогда как раньше на каждый файл приходилось три системных вызова —
    lstat для проверки ссылки, stat для размера и ещё один для islink.
    На больших деревьях (кэш обновлений, C:\\Windows) это в разы меньше
    обращений к диску.

    `excludes` — исключения категории (см. _is_excluded): такие файлы в
    список на удаление не попадают.
    """
    # Правила готовятся один раз на весь обход, а не на каждый файл.
    excludes = _prepare_excludes(excludes)
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError as err:
            # Ошибка доступа к каталогу — запоминаем и идём дальше.
            result["errors"].append(
                (getattr(err, "filename", None) or current, str(err)))
            continue
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                info = None
            # Точки повторной обработки (симлинки, junction) не обходим
            # и не трогаем: за ними может быть что угодно.
            if info is not None and (
                    getattr(info, "st_file_attributes", 0)
                    & FILE_ATTRIBUTE_REPARSE_POINT):
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                result["dirs"].append(entry.path)
                stack.append(entry.path)
                continue
            if excludes is not None and excludes.match(entry.path):
                continue
            # Учётные данные не попадают даже в список найденного — см.
            # _CREDENTIAL_FILES и комментарий у is_credential_file().
            if is_credential_file(entry.path):
                continue
            # Один и тот же файл может попасть под несколько заданий
            # (например, «dir» по папке и «glob *» по той же папке, либо
            # две маски, пересекающиеся по файлам). Без дедупа он считался
            # бы дважды — и в размере, и в счётчике, и при очистке удалялся
            # повторно. seen склеивает дубли в рамках одной категории.
            if seen is not None:
                if entry.path in seen:
                    continue
                seen.add(entry.path)
            size = info.st_size if info is not None else 0
            result["files"].append((entry.path, size))
            result["total_size"] += size
            result["total_count"] += 1


def _compile_masks(patterns) -> list:
    """Маски вида ``*.log`` → скомпилированные регулярные выражения.

    `fnmatch.fnmatch` на каждый файл заново нормализовал регистр и искал
    шаблон в кэше: на каталоге вроде C:\\Windows\\Logs это десятки тысяч
    вызовов, каждый со своей строковой работой. Здесь шаблон разбирается
    один раз на задание, а имя файла сверяется готовым выражением.
    Регистр приводится заранее — ровно как делал прежний вызов
    ``fnmatch.fnmatch(name.lower(), pattern.lower())``.
    """
    compiled = []
    for pattern in patterns or ():
        try:
            compiled.append(re.compile(fnmatch.translate(str(pattern).lower())))
        except (re.error, TypeError):
            # Кривая маска из чужого ini не должна ронять сканирование:
            # просто не участвует в отборе.
            continue
    return compiled


def _collect_glob(root: str, patterns: list, result: dict,
                  recursive: bool = True, excludes=None, seen=None) -> None:
    """Собирает файлы, подходящие под маски (например *.log, *.dmp).

    `recursive` = False ограничивает обход самим каталогом: так задаются
    правила winapp2.ini без флага RECURSE.

    Порядок проверок выбран под скорость: сначала ``is_dir`` (атрибуты уже
    лежат в записи scandir, системного вызова нет), потом имя по готовой
    маске, и только для файлов, которые реально подходят, берётся ``stat``
    ради размера и проверки reparse-точки. Раньше ``stat`` вызывался для
    КАЖДОГО файла, включая те, что заведомо не подходят под маску.
    """
    matchers = _compile_masks(patterns)
    if not matchers:
        # Ни одной годной маски — подходящих файлов быть не может.
        return
    excludes = _prepare_excludes(excludes)
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            # Здесь ошибки обхода не нужны: категория «логи и дампы»
            # заведомо проходит по системным папкам с закрытым доступом.
            continue
        for entry in entries:
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                # Каталог: ссылку не обходим и не запоминаем. Атрибуты
                # берём из записи scandir — отдельного вызова нет.
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    info = None
                if info is not None and (
                        getattr(info, "st_file_attributes", 0)
                        & FILE_ATTRIBUTE_REPARSE_POINT):
                    continue
                if recursive:
                    stack.append(entry.path)
                    # Как и в _collect_dir: запоминаем каталог, чтобы после
                    # удаления подходящих файлов убрать опустевшую вложенную
                    # папку. clean_scan_result сам проверит, что она пуста,
                    # и не тронет корень без флага REMOVESELF.
                    result["dirs"].append(entry.path)
                continue
            name = entry.name.lower()
            if not any(match.match(name) for match in matchers):
                continue
            # Файл подходит под маску — только теперь нужны размер и
            # проверка атрибутов (файл-симлинк тоже не трогаем).
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                info = None
            if info is not None and (
                    getattr(info, "st_file_attributes", 0)
                    & FILE_ATTRIBUTE_REPARSE_POINT):
                continue
            if excludes is not None and excludes.match(entry.path):
                continue
            # Учётные данные не попадают даже в список найденного: иначе
            # счётчики обещали бы удаление, которого не будет.
            if is_credential_file(entry.path):
                continue
            # Дедуп как в _collect_dir: одна маска «*.log» плюс «*.txt» не
            # пересекаются, но «*» и «*.tmp» — да. seen общий на категорию.
            if seen is not None:
                if entry.path in seen:
                    continue
                seen.add(entry.path)
            size = info.st_size if info is not None else 0
            result["files"].append((entry.path, size))
            result["total_size"] += size
            result["total_count"] += 1


def scan_category(key: str, on_log=None, stop_event=None, selected=None) -> dict:
    """
    Сканирует одну категорию БЕЗ удаления.

    Возвращает словарь:
        {
          "key": str,
          "files": [(путь, размер), ...],
          "dirs": [пустой_каталог, ...],   # кандидаты на удаление после файлов
          "total_size": int,
          "total_count": int,
          "recycle": None | {"size": int, "count": int},
          "errors": [(путь, текст_ошибки), ...],
          "selected": set | None,          # выбранные под-опции (для браузеров)
        }
    """
    result = {
        "key": key,
        "files": [],
        "dirs": [],
        "total_size": 0,
        "total_count": 0,
        "recycle": None,
        "errors": [],
        "selected": selected,
        "reg_items": 0,
    }

    # Общий на категорию набор уже учтённых путей: склеивает дубли, которые
    # могут дать пересекающиеся задания (dir + glob, несколько масок).
    seen = set()

    for job in get_jobs(key, selected):
        if stop_event is not None and stop_event.is_set():
            break
        jtype = job.get("type")

        # Опасный корень (пустой путь, корень диска, профиль целиком,
        # junction/ссылка, личная папка) — не сканируем и не показываем.
        if jtype in ("dir", "glob"):
            reason = clean_root_reason(job.get("path") or "")
            if reason:
                if on_log:
                    on_log(i18n.t("core.root_" + reason, job.get("path") or "—"))
                continue
        if jtype == "file" and not os.path.isabs(job.get("path") or ""):
            continue

        if jtype == "recycle":
            # Читаем статистику Корзины (только чтение — безопасно).
            size, count = query_recycle_bin()
            result["recycle"] = {"size": size, "count": count}
            result["total_size"] += size
            result["total_count"] += count
            if on_log:
                on_log(i18n.t("core.recycle_stat", count, format_bytes(size)))

        elif jtype == "dir":
            path = job["path"]
            if os.path.isdir(path):
                _collect_dir(path, result, job.get("exclude"), seen)
                # Для кэш-папок браузеров разрешаем удалить и сам каталог,
                # если он опустеет (remove_root=True). Для системных Temp —
                # корень НЕ удаляем (Windows рассчитывает на его существование).
                if job.get("remove_root"):
                    result["dirs"].append(path)
            else:
                if on_log:
                    on_log(i18n.t("core.no_folder", path))

        elif jtype == "glob":
            path = job["path"]
            if os.path.isdir(path):
                _collect_glob(path, job["patterns"], result,
                              recursive=job.get("recursive", True),
                              excludes=job.get("exclude"), seen=seen)
                # REMOVESELF: после удаления подходящих файлов убрать и
                # саму папку (clean_scan_result удаляет только пустые каталоги,
                # поэтому это безопасно — непустая папка останется нетронутой).
                if job.get("remove_root"):
                    result["dirs"].append(path)

        elif jtype == "file":
            path = job["path"]
            if path in seen:
                continue
            if os.path.isfile(path):
                if is_credential_file(path):
                    continue
                seen.add(path)
                size = _safe_getsize(path)
                result["files"].append((path, size))
                result["total_size"] += size
                result["total_count"] += 1

    # RegKey из winapp2.ini: только подсчёт существующих целей. Ни одной
    # записи в реестр на этапе анализа.
    reg_rules = get_reg_rules(key)
    if reg_rules:
        items = registry.scan(reg_rules, elevated=is_admin())
        result["reg_items"] = len(items)
        if on_log and items:
            on_log(i18n.t("core.reg_found", len(items)))

    return result


def scan_categories(keys, on_log=None, on_status=None, stop_event=None,
                    selected_map=None) -> dict:
    """
    Сканирует список категорий. Возвращает {key: результат_сканирования}.

    `selected_map` — необязательный {ключ_категории: набор_подопций}
    для браузеров (значение None → умолчание).
    """
    results = {}
    total = len(keys)
    for index, key in enumerate(keys, start=1):
        if stop_event is not None and stop_event.is_set():
            break
        cat = get_category(key)
        title = i18n.fld(cat, "title") if cat else key
        if on_status:
            on_status(i18n.t("core.scanning", title, index, total))
        if on_log:
            on_log("─── {} ───".format(title))
        sel = selected_map.get(key) if selected_map else None
        results[key] = scan_category(key, on_log=on_log, stop_event=stop_event,
                                     selected=sel)
    return results


# =============================================================================
# 6. ОЧИСТКА (удаление с перехватом ошибок)
# =============================================================================

# --- Журналы событий Windows ------------------------------------------------
# Файлы .evtx в System32\winevt\Logs держит открытыми служба журналов
# событий. Для неё они — активные файлы, поэтому os.remove всегда даёт
# ERROR_SHARING_VIOLATION (32), и в журнале появлялось «занято/нет доступа»
# на каждой строке: категория «Windows Event Logs» не освобождала ничего.
#
# Штатный способ — EvtClearLog из wevtapi.dll: журнал усекается, служба
# продолжает работать, файл остаётся на месте. Именно это делает оснастка
# «Просмотр событий» кнопкой «Очистить журнал». Удалять .evtx вручную нельзя
# ещё и потому, что служба тут же создаст файл заново.

def event_logs_dir() -> str:
    """Каталог файлов журналов событий (C:\\Windows\\System32\\winevt\\Logs)."""
    windir = get_env_paths().get("windir") or r"C:\Windows"
    return os.path.join(windir, "System32", "winevt", "Logs")


def is_event_log_file(path: str) -> bool:
    """True, если путь — файл журнала событий (.evtx в winevt\\Logs)."""
    if not isinstance(path, str) or not path:
        return False
    # Проверяем только хвост имени, а не lower() всей строки: функция
    # вызывается на каждый файл, а .evtx — редкий случай.
    if len(path) < 5 or path[-5:].lower() != ".evtx":
        return False
    return _norm(os.path.dirname(_norm(path))) == _norm(event_logs_dir())


# Файлы, в которых лежат УЧЁТНЫЕ ДАННЫЕ: пароли браузера, ключ их расшифровки,
# автозаполнение (адреса, телефоны, номера карт). Такие файлы не удаляются
# никогда — ни встроенными правилами, ни чужим winapp2.ini.
#
# Почему это защита уровня движка, а не фильтр базы правил: имя раздела
# приходит из чужого файла. Раздел с безобидным названием «Cache» может
# указывать на ``User Data\Default\Login Data``, а в базе сообщества есть
# готовые разделы «Saved Usernames & Passwords». Проверка в момент удаления
# срабатывает в любом случае — и при обычной очистке, и при вызове
# safe_delete_file напрямую, и на результате скана, пришедшем из кэша.
#
# ``Local State`` (Chromium) хранит обёрнутый DPAPI ключ, которым
# расшифровываются сохранённые пароли и куки: без него пароли остаются
# в файле, но прочитать их уже нельзя — с точки зрения пользователя это
# та же потеря.
_CREDENTIAL_FILES = frozenset({
    "login data", "login data-journal",
    "web data", "web data-journal",
    "logins.json", "key3.db", "key4.db", "signons.sqlite",
    "local state",
})


def is_credential_file(path: str) -> bool:
    """True, если файл хранит учётные данные (пароли, ключи, автозаполнение)."""
    if not isinstance(path, str) or not path:
        return False
    # Быстрый разбор имени без os.path.basename (ntpath.split): функция
    # вызывается на каждый файл при сканировании и очистке.
    cut = path.rfind("\\")
    slash = path.rfind("/")
    if slash > cut:
        cut = slash
    name = path[cut + 1:].strip().lower() if cut >= 0 else path.strip().lower()
    return name in _CREDENTIAL_FILES


def event_log_channel(path: str) -> str:
    """
    Имя канала событий по имени файла.

    Windows кодирует «/» в имени канала как «%4»: файл
    ``Microsoft-Windows-Diagnostics-Performance%4Operational.evtx``
    соответствует каналу ``Microsoft-Windows-Diagnostics-Performance/Operational``.
    """
    name = os.path.basename(str(path or ""))
    if name.lower().endswith(".evtx"):
        name = name[:-5]
    return name.replace("%4", "/")


def _wevtapi_clear(channel: str) -> tuple:
    """
    EvtClearLog через wevtapi.dll. Возвращает (успех, код ошибки Win32).

    Вынесено отдельной функцией, чтобы тесты подменяли сам вызов, а не
    проверяли логику на настоящих журналах машины.
    """
    if not IS_WINDOWS:
        return False, 0
    try:
        wevtapi = ctypes.WinDLL("wevtapi", use_last_error=True)
        func = wevtapi.EvtClearLog
        func.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p,
                         ctypes.c_wchar_p, ctypes.c_uint]
        func.restype = ctypes.c_bool
        ok = bool(func(None, channel, None, 0))
    except (OSError, AttributeError, ValueError):
        return False, 0
    if ok:
        return True, 0
    return False, ctypes.get_last_error()


# ERROR_ACCESS_DENIED и ERROR_EVT_CHANNEL_NOT_FOUND из winerror.h.
_ERROR_ACCESS_DENIED = 5
_ERROR_EVT_CHANNEL_NOT_FOUND = 15007


def clear_event_log(path: str) -> tuple:
    """
    Очищает журнал событий. Возвращает (статус, освобождено_байт).

        "cleared" — журнал усечён (файл остался, служба работает);
        "orphan"  — канала уже нет, файл удалён целиком;
        "denied"  — нужны права администратора;
        "security"— журнал безопасности: нужно право SeSecurityPrivilege;
        "skip"    — журнал занят/недоступен, ничего не изменилось.
    """
    before = _safe_getsize(path)
    channel = event_log_channel(path)
    ok, err = _wevtapi_clear(channel)
    if ok:
        return "cleared", max(0, before - _safe_getsize(path))
    if err == _ERROR_ACCESS_DENIED:
        # Журнал Security защищён отдельно: администратору нужно ещё право
        # «Управление аудитом и журналом безопасности», иначе будет тот же
        # отказ. Без отдельного сообщения админ видит «нужны права», хотя
        # права у него есть.
        if channel.strip().lower() == "security":
            return "security", 0
        return "denied", 0
    if err == _ERROR_EVT_CHANNEL_NOT_FOUND:
        # Журнал остался от удалённого канала: служба его не держит, и файл
        # можно просто убрать — иначе он лежал бы вечно.
        try:
            os.chmod(path, stat.S_IWRITE)
            os.remove(path)
            return "orphan", before
        except OSError:
            return "skip", 0
    return "skip", 0


# --- Удаление по дескриптору (Windows) -------------------------------------
# Раньше файл удалялся по имени: _in_allowed -> is_reparse_point -> os.remove.
# Между проверкой и os.remove каталог можно было подменить на junction, и
# удаление ушло бы по другому пути. Теперь файл открывается с
# FILE_FLAG_OPEN_REPARSE_POINT (ссылка в последнем компоненте не разыменуется),
# проверяются атрибуты и реальный путь по дескриптору, а удаление помечается
# на том же дескрипторе (SetFileInformationByHandle / FileDispositionInfo).
_FILE_WRITE_ATTRIBUTES = 0x00000100
_DELETE_ACCESS = 0x00010000
_FILE_SHARE_ALL = 0x00000007
_OPEN_EXISTING = 3
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_FILE_ATTRIBUTE_READONLY = 0x00000001
_FILE_ATTRIBUTE_DIRECTORY = 0x00000010
_FILE_ATTRIBUTE_NORMAL = 0x00000080
_FileDispositionInfo = 4
_FileBasicInfo = 0
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class _BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", wintypes.DWORD),
        ("ftCreationTime", wintypes.FILETIME),
        ("ftLastAccessTime", wintypes.FILETIME),
        ("ftLastWriteTime", wintypes.FILETIME),
        ("dwVolumeSerialNumber", wintypes.DWORD),
        ("nFileSizeHigh", wintypes.DWORD),
        ("nFileSizeLow", wintypes.DWORD),
        ("nNumberOfLinks", wintypes.DWORD),
        ("nFileIndexHigh", wintypes.DWORD),
        ("nFileIndexLow", wintypes.DWORD),
    ]


class _FILE_DISPOSITION_INFO(ctypes.Structure):
    _fields_ = [("DeleteFile", wintypes.BOOL)]


class _FILE_BASIC_INFO(ctypes.Structure):
    _fields_ = [
        ("CreationTime", ctypes.c_longlong),
        ("LastAccessTime", ctypes.c_longlong),
        ("LastWriteTime", ctypes.c_longlong),
        ("ChangeTime", ctypes.c_longlong),
        ("FileAttributes", wintypes.DWORD),
    ]


class _DeleteBlocked(Exception):
    """Путь оказался ссылкой или подменился между проверкой и открытием."""


_kernel32_delete = None


def _get_kernel32_delete():
    """Ленивая загрузка kernel32 с явными сигнатурами для 64-битных хендлов."""
    global _kernel32_delete
    if _kernel32_delete is None:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
            ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        k32.GetFileInformationByHandle.argtypes = [wintypes.HANDLE,
                                                   ctypes.c_void_p]
        k32.GetFileInformationByHandle.restype = wintypes.BOOL
        k32.SetFileInformationByHandle.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.SetFileInformationByHandle.restype = wintypes.BOOL
        _kernel32_delete = k32
    return _kernel32_delete


def _win32_error(err: int) -> OSError:
    """OSError с заполненным winerror (как у исключений os.remove)."""
    try:
        exc = ctypes.WinError(err)
    except Exception:
        exc = OSError(err, "Win32 error {}".format(err))
    if getattr(exc, "winerror", None) is None:
        try:
            exc.winerror = err
        except Exception:
            pass
    return exc


def _delete_by_handle(path: str) -> None:
    """Удаляет файл через открытый дескриптор, не проходя по ссылке.

    Бросает OSError с winerror (как os.remove), IsADirectoryError для
    каталога и _DeleteBlocked, если объект — reparse-точка или его реальный
    путь не совпал с ожидаемым (подмена каталога на junction).
    """
    k32 = _get_kernel32_delete()
    handle = k32.CreateFileW(
        path, _DELETE_ACCESS | _FILE_WRITE_ATTRIBUTES, _FILE_SHARE_ALL, None,
        _OPEN_EXISTING,
        _FILE_FLAG_OPEN_REPARSE_POINT | _FILE_FLAG_BACKUP_SEMANTICS, None)
    if handle == _INVALID_HANDLE_VALUE or not handle:
        raise _win32_error(ctypes.get_last_error())
    closed = False
    try:
        info = _BY_HANDLE_FILE_INFORMATION()
        if not k32.GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise _win32_error(ctypes.get_last_error())
        attrs = info.dwFileAttributes
        if attrs & safeio.FILE_ATTRIBUTE_REPARSE_POINT:
            raise _DeleteBlocked("reparse point")
        if attrs & _FILE_ATTRIBUTE_DIRECTORY:
            # Прежняя проверка isfile() давала для каталога "missing".
            raise IsADirectoryError(path)
        final = safeio._final_path_by_handle(handle)
        expected = safeio._long_path(os.path.abspath(path))
        if (final is None
                or os.path.normcase(final) != os.path.normcase(expected)):
            raise _DeleteBlocked("path changed")
        disposition = _FILE_DISPOSITION_INFO(True)
        if not k32.SetFileInformationByHandle(
                handle, _FileDispositionInfo, ctypes.byref(disposition),
                ctypes.sizeof(disposition)):
            err = ctypes.get_last_error()
            # «Только чтение» снимается на том же дескрипторе (FileBasicInfo),
            # а не chmod по имени — подменить путь между проверкой и chmod
            # больше нельзя.
            if err == 5 and attrs & _FILE_ATTRIBUTE_READONLY:
                basic = _FILE_BASIC_INFO(
                    0, 0, 0, 0,
                    (attrs & ~_FILE_ATTRIBUTE_READONLY) or _FILE_ATTRIBUTE_NORMAL)
                if not k32.SetFileInformationByHandle(
                        handle, _FileBasicInfo, ctypes.byref(basic),
                        ctypes.sizeof(basic)):
                    raise _win32_error(ctypes.get_last_error())
                if not k32.SetFileInformationByHandle(
                        handle, _FileDispositionInfo, ctypes.byref(disposition),
                        ctypes.sizeof(disposition)):
                    raise _win32_error(ctypes.get_last_error())
            else:
                raise _win32_error(err)
        # FileDispositionInfo удаляет объект при закрытии дескриптора.
        ok = k32.CloseHandle(handle)
        closed = True
        if not ok:
            raise _win32_error(ctypes.get_last_error())
    finally:
        if not closed:
            k32.CloseHandle(handle)


def _delete_one(path: str) -> None:
    """Одна попытка удаления: по дескриптору в Windows, os.remove иначе."""
    if IS_WINDOWS:
        _delete_by_handle(path)
    else:
        os.remove(path)


def safe_delete_file(path: str, allowed: AllowedPaths, dry_run: bool = False) -> str:
    """
    Безопасно удаляет ОДИН файл.

    Возвращает строковый статус:
        "ok"        — файл удалён;
        "simulated" — режим сканирования, файл НЕ удалён;
        "missing"   — файла уже нет;
        "blocked"   — путь защищён или не входит в белый список;
        "error"     — другая ошибка (перехвачено, программа продолжает);
        "denied"    — отказано в доступе (winerror 5), нужны права/владелец.
    """
    # 0) Мусор на входе — сразу отказ, до любых преобразований пути.
    #    Пустая строка превратилась бы в текущий каталог (abspath("") == cwd),
    #    а NUL внутри пути обрезал бы его уже в Win32 API: и то и другое
    #    увело бы удаление туда, чего в белом списке нет. Путь через
    #    пространство имён устройств ("\\?\...") отвергается по той же
    #    причине — он обходит канонизацию, на которой держатся проверки.
    if (not isinstance(path, str) or not path or "\x00" in path
            or has_device_prefix(path)):
        return "blocked"
    # Структурные проверки — до любого обращения к диску и НЕ только при
    # приёме правила: готовый результат скана может прийти из кэша/журнала.
    # Путь вида "file.txt::$DATA" удалял бы ОСНОВНОЙ поток файла: whitelist
    # видит его как обычный файл внутри разрешённого каталога, а Win32 —
    # как тот же самый объект. Раньше здесь проверялся только device prefix.
    if path_danger_reason(path):
        return "blocked"
    try:
        abspath = os.path.abspath(path)
    except (OSError, ValueError):
        return "blocked"
    if has_device_prefix(abspath) or path_danger_reason(abspath):
        return "blocked"

    # 1) Чёрный список — не трогаем.
    if is_protected(abspath):
        return "blocked"
    # Файлы журналов событий не удаляются вовсе: их держит служба журналов.
    # Правильный путь — clear_event_log(), и clean_scan_result вызывает его
    # ДО этой функции. Проверка здесь — на случай прямого вызова.
    if is_event_log_file(abspath):
        return "blocked"
    # Учётные данные не удаляются ни при каких правилах (см. _CREDENTIAL_FILES).
    if is_credential_file(abspath):
        return "blocked"
    # 2) Белый список — удаляем только разрешённое.
    #    reparse-точку _in_allowed здесь не проверяет (check_reparse=False):
    #    она проверяется строкой ниже — один lstat на файл вместо двух.
    if not _in_allowed(abspath, allowed, check_reparse=False):
        return "blocked"
    # Ссылка могла появиться между проверкой белого списка и удалением
    # (TOCTOU). os.chmod и os.remove идут ПО ссылке, поэтому проверяем ещё
    # раз прямо перед изменением файла.
    if is_reparse_point(abspath):
        return "blocked"
    # 3) Режим сканирования — ничего не удаляем.
    if dry_run:
        return "simulated" if os.path.isfile(abspath) else "missing"

    # Раньше здесь для КАЖДОГО файла вызывались os.path.isfile() и
    # os.chmod(S_IWRITE) — два лишних системных вызова на успешном пути.
    # Теперь файл открывается по дескриптору и удаляется через
    # SetFileInformationByHandle: атрибут «только чтение» снимается только
    # по факту отказа winerror 5 и на том же дескрипторе. Поведение статусов
    # сохранено: отсутствующий файл и каталог вместо файла дают "missing",
    # отказ прав — "denied", подмена на ссылку — "blocked".
    max_attempts = 3
    delay = 0.15
    attempt = 0
    while True:
        try:
            _delete_one(abspath)
            return "ok"
        except _DeleteBlocked:
            return "blocked"
        except (OSError, PermissionError) as exc:
            winerror = getattr(exc, "winerror", None)
            # Файл исчез в гонке «скан → удаление» (winerror 2/3): это
            # «missing», а не ошибка доступа.
            if winerror in (2, 3) or isinstance(exc, IsADirectoryError):
                return "missing"
            # Повторяем только ВРЕМЕННУЮ блокировку (winerror 32 /
            # ERROR_SHARING_VIOLATION): браузеры, антивирусы и индексатор
            # держат temp-файл доли секунды. Реальная нехватка прав
            # (winerror 5) повторов не заслуживает.
            if winerror == 32 and attempt < max_attempts:
                attempt += 1
                time.sleep(delay)
                delay *= 2
                continue
            # ERROR_ACCESS_DENIED — стабильный отказ прав, а не временная
            # блокировка. Помечаем отдельно, чтобы итог подсказывал, что
            # нужно запустить программу от имени администратора (или что
            # владельцем файла является другая учётная запись).
            if winerror == 5 or (winerror is None
                                 and isinstance(exc, PermissionError)):
                return "denied"
            # Файл занят другой программой или защищён системой — пропускаем.
            return "error"


# Политика сворачивания повторных отказов живёт в cleaner_log.CleanupLog
# (DEFAULT_MAX_DETAIL): одна и та же для отказа файла и отказа журнала событий.


def clean_scan_result(result: dict, dry_run: bool = False, on_log=None,
                      on_progress=None, stop_event=None,
                      allowed: AllowedPaths | None = None) -> dict:
    """
    Удаляет то, что было найдено при сканировании (result из scan_category).

    Возвращает статистику:
        {"removed": int, "skipped": int, "errors": int, "denied": int,
         "freed": int,
         "recycle_done": None | "ok" | "fail" | "simulated"}
    """
    # Прерванное или неудавшееся сканирование даёт None вместо словаря.
    # Такой вызов должен вернуть пустую статистику, а не уронить очистку
    # на середине: файлов для удаления всё равно нет.
    if not isinstance(result, dict):
        return {"removed": 0, "skipped": 0, "errors": 0, "denied": 0,
                "file_errors": 0, "freed": 0, "recycle_done": None,
                "recycle_count": 0}
    key = result.get("key")
    if allowed is None:
        allowed = build_allowed(key, result.get("selected"))

    stats = {"removed": 0, "skipped": 0, "errors": 0, "denied": 0,
             "file_errors": 0, "freed": 0, "recycle_done": None,
             "recycle_count": 0}
    # Все строки этой категории проходят через один экземпляр: он знает
    # уровень события, формат и политику сворачивания одинаковых отказов.
    log = clean_log.CleanupLog(on_log)

    files = result.get("files", [])
    total = len(files)
    last_emit = 0.0
    for index, entry in enumerate(files, start=1):
        if stop_event is not None and stop_event.is_set():
            break
        # Запись результата скана должна быть парой (путь, размер). Если она
        # битая, это пропуск, а не повод упасть на середине очистки: часть
        # файлов к этому моменту уже удалена, и падение оставило бы
        # статистику недосчитанной.
        try:
            path, size = entry
        except (TypeError, ValueError):
            stats["skipped"] += 1
            continue
        # Отрицательный размер вычел бы байты из общего итога, а строка
        # вместо числа уронила бы сложение. Считаем такое нулём.
        try:
            size = max(0, int(size))
        except (TypeError, ValueError):
            size = 0
        if on_progress:
            # Не чаще 20 раз в секунду. Раньше сигнал уходил на каждый файл,
            # и на категории в десятки тысяч файлов очередь сообщений росла
            # быстрее, чем интерфейс успевал её разбирать.
            now = time.monotonic()
            if index == total or now - last_emit >= 0.05:
                last_emit = now
                on_progress(index, total)

        # Журналы событий не удаляются, а очищаются через wevtapi: файл
        # держит служба журналов, и os.remove для него всегда даёт
        # ERROR_SHARING_VIOLATION. Раньше это давало строку «занято/нет
        # доступа» на каждый .evtx и ноль освобождённого места.
        if is_credential_file(path):
            # Второй рубеж после фильтра в _collect_glob: результат скана мог
            # прийти из кэша или быть собран другим кодом.
            stats["skipped"] += 1
            log.emit("credential", path=path)
            continue

        if is_event_log_file(path):
            if dry_run:
                stats["removed"] += 1
                stats["freed"] += size
                log.emit("simulated", path=path)
                continue
            ev_status, ev_freed = clear_event_log(path)
            if ev_status in ("cleared", "orphan"):
                stats["removed"] += 1
                stats["freed"] += ev_freed
                log.emit("evtx_cleared", path=path)
            elif ev_status == "denied":
                # Это не ошибка файла, а нехватка прав: считаем отдельно,
                # чтобы GUI подсказал про запуск от администратора.
                stats["skipped"] += 1
                stats["denied"] += 1
                log.emit("evtx_denied", path=path)
            elif ev_status == "security":
                # Права администратора есть, но журналу Security нужно
                # отдельное право — подсказка про UAC здесь не поможет.
                stats["skipped"] += 1
                log.emit("evtx_security", path=path)
            else:
                stats["skipped"] += 1
                log.emit("evtx_skip", path=path)
            continue

        status = safe_delete_file(path, allowed, dry_run=dry_run)
        if status == "ok":
            stats["removed"] += 1
            stats["freed"] += size
            log.emit("removed", path=path)
        elif status == "simulated":
            stats["removed"] += 1
            stats["freed"] += size
            log.emit("simulated", path=path)
        elif status == "blocked":
            stats["skipped"] += 1
            log.emit("protected", path=path)
        elif status == "missing":
            stats["skipped"] += 1
        elif status == "denied":
            # Отказ прав — отдельная причина. Остаётся в «errors» для
            # обратной совместимости, но в «file_errors» НЕ попадает:
            # иначе итог показывал бы одни и те же 134 отказа дважды
            # (в «Ошибках доступа» и в строке «Отказано в доступе»).
            stats["errors"] += 1
            stats["denied"] += 1
            log.emit("denied", path=path)
        else:  # "error"
            # Занятый файл, сбой ФС и т.п. — это обычная ошибка удаления,
            # не проблема прав администратора.
            stats["errors"] += 1
            stats["file_errors"] += 1
            log.emit("busy", path=path)

    # Сводка по свёрнутым повторам (раньше — ручная проверка
    # _MAX_DENIED_LINES и отдельный вызов core.denied_more).
    log.finish()

    # Удаляем опустевшие каталоги (сначала самые глубокие).
    for directory in sorted(result.get("dirs", []), key=len, reverse=True):
        if stop_event is not None and stop_event.is_set():
            break
        try:
            # Та же структурная проверка, что и для файлов: поддельная запись
            # result["dirs"] с ADS/устройством/UNC не должна дойти до ФС.
            if path_danger_reason(directory):
                continue
            # Чёрный список действует и здесь. Для файлов он проверяется в
            # safe_delete_file, а каталоги шли мимо него: правило с корнем
            # внутри защищённой зоны (например %windir%\WinSxS\Temp) удаляло
            # оттуда опустевшие папки, хотя ни один файл там не трогался.
            if is_protected(directory):
                continue
            # Ссылки и junction не трогаем: os.rmdir по ним может вести себя
            # непредсказуемо, а пользы от удаления ссылки нет.
            if is_reparse_point(directory):
                continue
            # Каталог обязан входить в белый список этой категории.
            if not _in_allowed(directory, allowed):
                continue
            # Служебный каталог (Windows\Temp, Prefetch, WER, кэши лаунчеров)
            # чистим только изнутри: сама папка должна остаться. Без этой
            # проверки REMOVESELF из чужого ini удалял C:\Windows\Temp.
            if is_system_managed_dir(directory):
                continue
            if os.path.isdir(directory) and not os.listdir(directory):
                if not dry_run:
                    os.rmdir(directory)
        except OSError:
            pass

    # Очистка Корзины (Windows API). Стоп останавливает её так же, как и
    # удаление файлов: иначе нажатие «Стоп» посреди очистки всё равно
    # опустошало бы Корзину — действие, которое нельзя отменить.
    if stop_event is not None and stop_event.is_set():
        return stats
    if result.get("recycle"):
        info = result.get("recycle") or {}
        try:
            r_count = max(0, int(info.get("count") or 0))
            r_size = max(0, int(info.get("size") or 0))
        except (TypeError, ValueError):
            r_count = r_size = 0
        stats["recycle_count"] = r_count
        if dry_run:
            stats["recycle_done"] = "simulated"
            stats["freed"] += r_size
            stats["removed"] += r_count
            log.emit("recycle_simulated")
        else:
            ok = empty_recycle_bin()
            stats["recycle_done"] = "ok" if ok else "fail"
            if ok:
                stats["freed"] += r_size
                stats["removed"] += r_count
                log.emit("recycle_ok")
            else:
                log.emit("recycle_fail")

    return stats


def clean_categories(results: dict, dry_run: bool = False, on_log=None,
                     on_status=None, on_progress=None, stop_event=None) -> dict:
    """
    Очищает несколько категорий по заранее полученным результатам сканирования.

    Возвращает суммарную статистику + разбивку по категориям.
    """
    # Счётчики файлов и реестра НЕ смешиваются:
    #   removed/skipped/file_errors/denied — только файлы и Корзина;
    #   reg_*                              — только записи реестра;
    #   total_* / errors                   — сводные значения для CLI/отчётов.
    # Раньше reg_removed/reg_skipped добавлялись ещё и в общие счётчики,
    # поэтому одна и та же запись реестра появлялась в двух строках диалога.
    summary = {"removed": 0, "skipped": 0, "errors": 0, "denied": 0,
               "file_errors": 0, "freed": 0, "recycle_count": 0,
               "reg_removed": 0, "reg_skipped": 0, "reg_errors": 0,
               "total_removed": 0, "total_skipped": 0, "total_errors": 0,
               "per_category": {}}
    total = len(results)
    # Заголовки категорий и общая сводка по реестру идут через тот же
    # форматтер, что и строки отдельных файлов.
    meta_log = clean_log.CleanupLog(on_log)
    # Один журнал резервных копий на всю операцию создаётся только перед
    # ПЕРВЫМ реальным удалением из реестра: анализ и очистка без reg-правил
    # не должны перезаписывать прошлую страховку.
    backup = None
    for index, (key, result) in enumerate(results.items(), start=1):
        if stop_event is not None and stop_event.is_set():
            break
        cat = get_category(key)
        title = i18n.fld(cat, "title") if cat else key
        if on_status:
            on_status(i18n.t("core.cleaning", title, index, total))
        meta_log.emit("section", title=title)

        stats = clean_scan_result(
            result, dry_run=dry_run, on_log=on_log,
            on_progress=on_progress, stop_event=stop_event,
        )
        summary["per_category"][key] = stats

        # Если остановку нажали во время удаления файлов, реестр этой
        # категории уже НЕ трогаем: «Стоп» должен останавливать всю очистку,
        # а не только обход файлов.
        stopped = stop_event is not None and stop_event.is_set()

        # Локальные счётчики реестра текущей категории: они не должны
        # попадать в файловые поля, но нужны для общего «errors».
        reg_removed = reg_skipped = reg_errors = 0
        # Реестр трогаем только по РЕАЛЬНОМУ результату сканирования.
        # None/битый результат означает, что анализ не проводился или был
        # прерван; удалять по нему записи — значит чистить без проверки.
        usable = isinstance(result, dict)
        reg_rules = get_reg_rules(key)
        if reg_rules and not stopped and usable:
            if not dry_run and backup is None:
                backup = registry.Backup()
            reg_stats = registry.apply(
                reg_rules, dry_run=dry_run, elevated=is_admin(),
                on_log=on_log, backup=backup, stop_event=stop_event)
            # Реестр — отдельный вид объектов. Раньше его удаления и
            # пропуски прибавлялись к файлам, из-за чего «Пропущено: 958»
            # на самом деле означало 957 проверок реестра + 1 файл.
            # Теперь в stats остаётся только файловая статистика, а
            # реестровая лежит в reg_* полях и выводится отдельной строкой.
            stats["reg_removed"] = reg_stats["removed"]
            stats["reg_skipped"] = reg_stats["skipped"]
            stats["reg_errors"] = reg_stats["errors"]
            reg_removed += reg_stats["removed"]
            reg_skipped += reg_stats["skipped"]
            reg_errors += reg_stats["errors"]
            summary["reg_removed"] += reg_stats["removed"]
            summary["reg_skipped"] += reg_stats["skipped"]
            summary["reg_errors"] += reg_stats["errors"]

        file_errors = int(stats.get("file_errors") or 0)
        summary["removed"] += stats["removed"]
        summary["skipped"] += stats["skipped"]
        # «errors» сохраняет старое значение: все failures, включая отказы
        # прав и ошибки реестра. GUI больше не показывает это число как
        # «ошибки доступа» — для диалога есть file_errors/denied/reg_errors.
        summary["errors"] += stats["errors"] + reg_errors
        summary["file_errors"] += file_errors
        summary["denied"] += int(stats.get("denied") or 0)
        summary["freed"] += stats["freed"]
        summary["recycle_count"] += int(stats.get("recycle_count") or 0)

        if stopped:
            # Файловая статистика уже учтена; остальные категории и реестр
            # пропускаем, чтобы «Стоп» не оставлял хвост работающих правил.
            break

    summary["total_removed"] = summary["removed"] + summary["reg_removed"]
    summary["total_skipped"] = summary["skipped"] + summary["reg_skipped"]
    summary["total_errors"] = (summary["file_errors"] + summary["denied"]
                               + summary["reg_errors"])

    if summary["reg_removed"] or summary["reg_skipped"] or summary["reg_errors"]:
        meta_log.emit("reg_summary", removed=summary["reg_removed"],
                      skipped=summary["reg_skipped"],
                      errors=summary["reg_errors"],
                      backup=backup.path if backup else "—")

    return summary


def cleanup_result_text(summary: dict, dry_run: bool = False,
                        elevated: bool | None = None) -> str:
    """Формирует текст итога очистки для GUI, CLI и тестов.

    Вынесено из GUI специально: именно здесь раньше смешивались файловые
    счётчики, счётчики реестра и отказы прав. Одна функция — один формат,
    который можно проверить в песочнице без запуска окна.

    `elevated` определяет подсказку при отказах доступа. По умолчанию берётся
    из `is_admin()`: собранный exe имеет requireAdministrator, и совет
    «запустите от имени администратора» в этом случае просто неверный —
    права уже есть, а отказ вызван владельцем объекта или отдельным правом
    (например, журнал Security).
    """
    summary = summary or {}
    title = i18n.t("log.sim_done") if dry_run else i18n.t("log.clean_done")
    # Объекты Корзины — не файлы: без вычитания строка «Удалено файлов»
    # считала бы их файлами и завышала результат.
    recycle_count = max(0, int(summary.get("recycle_count") or 0))
    files_removed = max(0, int(summary.get("removed") or 0) - recycle_count)
    files_skipped = int(summary.get("skipped") or 0)
    file_errors = int(summary.get("file_errors", summary.get("errors")) or 0)
    text = i18n.t("log.clean_result", title, files_removed, files_skipped,
                  file_errors, format_bytes(summary.get("freed") or 0))
    if recycle_count:
        text += "\n" + i18n.t(
            "log.recycle_result_sim" if dry_run else "log.recycle_result",
            recycle_count)

    reg_removed = int(summary.get("reg_removed") or 0)
    reg_skipped = int(summary.get("reg_skipped") or 0)
    reg_errors = int(summary.get("reg_errors") or 0)
    if reg_removed or reg_skipped or reg_errors:
        text += "\n" + i18n.t("log.reg_result", reg_removed, reg_skipped,
                              reg_errors)

    denied = int(summary.get("denied") or 0)
    if denied and not dry_run:
        if elevated is None:
            elevated = is_admin()
        key = "log.clean_denied_admin" if elevated else "log.clean_denied"
        text += "\n" + i18n.t(key, denied)
    return text


# =============================================================================
# 7. КОРЗИНА (Windows API через ctypes)
# =============================================================================

class SHQUERYRBINFO(ctypes.Structure):
    """Структура для SHQueryRecycleBinW (размер и число объектов в Корзине)."""
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("i64Size", ctypes.c_longlong),
        ("i64NumItems", ctypes.c_longlong),
    ]


def query_recycle_bin() -> tuple:
    """
    Возвращает (размер_в_байтах, число_объектов) Корзины.
    Только чтение — ничего не удаляет.
    """
    if not IS_WINDOWS:
        return 0, 0
    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(SHQUERYRBINFO)
    try:
        result = ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
        if result == 0:
            return int(info.i64Size), int(info.i64NumItems)
    except Exception:
        pass
    return 0, 0


def empty_recycle_bin() -> bool:
    """
    Очищает Корзину Windows через SHEmptyRecycleBinW.
    Возвращает True при успехе. Ошибки перехватываются.
    """
    if not IS_WINDOWS:
        return False
    flags = SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
    try:
        # Первый параметр None => Корзина текущего пользователя на всех дисках.
        result = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags)
        return result == 0
    except Exception:
        return False


# =============================================================================
# 8. ХРАНИЛИЩЕ КОМПОНЕНТОВ (WinSxS) — официальные команды DISM
# =============================================================================
#
# WinSxS НЕЛЬЗЯ чистить удалением файлов: там жёсткие ссылки на системные
# компоненты, и ручное удаление ломает обновления Windows. Штатный способ —
# служебная утилита DISM:
#
#     dism /Online /Cleanup-Image /AnalyzeComponentStore   — только проверка
#     dism /Online /Cleanup-Image /StartComponentCleanup   — очистка
#
# Обе команды требуют прав администратора. Проверка занимает около минуты,
# очистка — от 5 до 20 минут. Ключ /ResetBase намеренно НЕ используется:
# без него последнее установленное обновление остаётся откатываемым.

_DISM_TIMEOUT_ANALYZE = 900      # 15 минут — с большим запасом
_DISM_TIMEOUT_CLEAN = 5400       # 90 минут: на медленных дисках бывает долго

# Прогресс-бар DISM: "[=============  17.7%  =============]"
_PROGRESS_RE = re.compile(r"(\d{1,3}(?:[.,]\d+)?)\s*%")

# Размер с единицей измерения: "13.91 GB", "114.53 MB", "8,23 ГБ".
_SIZE_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(TB|GB|MB|KB|B|ТБ|ГБ|МБ|КБ|Б)(?![A-Za-zА-Яа-я])",
    re.IGNORECASE)

_SIZE_UNITS = {
    "B": 1, "Б": 1,
    "KB": 1024, "КБ": 1024,
    "MB": 1024 ** 2, "МБ": 1024 ** 2,
    "GB": 1024 ** 3, "ГБ": 1024 ** 3,
    "TB": 1024 ** 4, "ТБ": 1024 ** 4,
}

# Ключевые слова строк отчёта. DISM переводит подписи вместе с системой,
# поэтому ищем по смыслу, а не по позиции строки: работает и для русского,
# и для английского вывода.
_DISM_LABELS = (
    ("recommended",  ("cleanup recommended", "recommended cleanup",
                      "рекомендуется очистка")),
    ("packages",     ("reclaimable packages", "освобождаемых пакетов")),
    ("last_cleanup", ("date of last cleanup", "дата последней очистки")),
    ("actual",       ("actual size of component store",
                      "фактический размер хранилища",
                      # DISM на русском может напечатать подпись и в таком
                      # порядке слов: «Размер хранилища ... (фактический)».
                      "размер хранилища компонентов (фактический)",
                      "размер хранилища (фактический)")),
    ("explorer",     ("explorer reported size", "по данным проводника")),
    ("backups",      ("backups and disabled features", "резервные копии")),
    ("cache",        ("cache and temporary data", "кэш и временные")),
)


def _console_encoding() -> str:
    """
    Кодовая страница консоли.

    DISM — консольная программа и при перенаправлении вывода пишет в
    OEM-кодировке (866 для русской Windows), а не в UTF-8. Без этого
    русские подписи превращаются в мусор и парсер их не находит.
    """
    try:
        code_page = ctypes.windll.kernel32.GetOEMCP()
        if code_page:
            return "cp{}".format(int(code_page))
    except Exception:
        pass
    return "utf-8"


def _iter_process_lines(stream, encoding: str):
    """
    Читает вывод процесса построчно.

    Разделяем и по \\r, и по \\n: DISM перерисовывает прогресс-бар через
    возврат каретки, поэтому при чтении «по строкам» он пришёл бы одной
    огромной строкой до первого перевода строки.
    """
    buffer = b""
    while True:
        try:
            chunk = stream.read1(4096)
        except AttributeError:          # поток без read1 (обычный файл)
            chunk = stream.read(4096)
        if not chunk:
            break
        buffer += chunk
        parts = re.split(rb"[\r\n]+", buffer)
        buffer = parts.pop()
        for raw in parts:
            if raw.strip():
                yield raw.decode(encoding, "replace").rstrip()
    if buffer.strip():
        yield buffer.decode(encoding, "replace").rstrip()


def _dism_value(line: str) -> str:
    """Значение после разделителя ' : ' (DISM использует пробелы вокруг ':').

    Разделять по последнему двоеточию нельзя: в дате последней очистки
    ('2026-10-20 21:39:33') двоеточия есть и внутри значения.
    """
    if " : " in line:
        return line.split(" : ", 1)[1].strip()
    if ":" in line:
        return line.rsplit(":", 1)[1].strip()
    return ""


def _parse_size(text: str):
    """'13.91 GB' -> байты. Возвращает None, если размера в строке нет."""
    match = _SIZE_RE.search(text or "")
    if not match:
        return None
    # Знак минус в шаблон не входит, поэтому без этой проверки "-5 GB"
    # разбиралось бы как положительные 5 ГБ. Отрицательного размера не
    # бывает: это либо мусор в строке, либо диапазон вида "5-10 GB".
    if (text or "")[:match.start()].rstrip().endswith(("-", "\u2212")):
        return None
    try:
        number = float(match.group(1).replace(",", "."))
    except ValueError:
        return None
    multiplier = _SIZE_UNITS.get(match.group(2).upper())
    return int(number * multiplier) if multiplier else None


def _yes_no(text: str):
    """'Да'/'Yes' -> True, 'Нет'/'No' -> False, иначе None."""
    value = (text or "").strip().lower()
    if value.startswith(("yes", "да", "true")):
        return True
    if value.startswith(("no", "нет", "false")):
        return False
    return None


def _first_int(text: str):
    match = re.search(r"\d+", text or "")
    return int(match.group()) if match else None


def _progress_from_line(line: str):
    """Доля выполнения (0..1) из строки прогресс-бара DISM, иначе None."""
    # Не строка — нечего разбирать. Раньше вызов с числом или None падал
    # на .strip(): строки сюда приходят из stdout дочернего процесса, но
    # функцию дергают и вручную из отладочных скриптов.
    if not isinstance(line, str):
        return None
    stripped = line.strip()
    if not stripped.startswith("["):
        return None
    match = _PROGRESS_RE.search(stripped)
    if not match:
        return None
    try:
        percent = float(match.group(1).replace(",", "."))
    except ValueError:
        return None
    return max(0.0, min(1.0, percent / 100.0))


def parse_component_store_report(text: str) -> dict:
    """
    Разбирает текстовый отчёт DISM /AnalyzeComponentStore.

    Возвращает словарь:
        recommended — True/False/None («надо ли чистить»);
        actual      — фактический размер хранилища, байты;
        explorer    — размер «по данным проводника», байты;
        backups     — резервные копии и отключённые компоненты, байты;
        cache       — кэш и временные данные, байты;
        reclaimable — сколько примерно освободится (backups + cache);
        packages    — число освобождаемых пакетов;
        last_cleanup— дата последней очистки строкой;
        parsed      — удалось ли вытащить хоть что-то осмысленное.
    """
    report = {
        "recommended": None, "actual": None, "explorer": None,
        "backups": None, "cache": None, "reclaimable": None,
        "packages": None, "last_cleanup": None, "parsed": False,
    }
    for line in (text or "").splitlines():
        low = line.strip().lower()
        if not low or ":" not in low:
            continue
        value = _dism_value(line)
        for key, markers in _DISM_LABELS:
            if not any(marker in low for marker in markers):
                continue
            if key == "recommended":
                report["recommended"] = _yes_no(value)
            elif key == "last_cleanup":
                report["last_cleanup"] = value or None
            elif key == "packages":
                report["packages"] = _first_int(value)
            else:
                size = _parse_size(value)
                if size is not None:
                    report[key] = size
            break

    if report["backups"] is not None or report["cache"] is not None:
        report["reclaimable"] = (report["backups"] or 0) + (report["cache"] or 0)
    report["parsed"] = (report["recommended"] is not None
                        or report["actual"] is not None)
    return report


def _kill_quietly(process) -> None:
    """Завершает процесс, не поднимая исключений (для сторожевого таймера)."""
    try:
        process.kill()
    except Exception:
        pass


def _run_dism(args, on_line=None, on_progress=None, stop_event=None,
              timeout=_DISM_TIMEOUT_ANALYZE, allow_kill=True) -> tuple:
    """
    Запускает DISM и построчно отдаёт вывод в колбэки.

    Возвращает (код возврата, весь текст вывода, была ли остановка).
    """
    command = [system_tool("dism.exe")] + list(args)
    encoding = _console_encoding()
    collected = []
    # monotonic, а не time.time(): перевод системных часов (синхронизация NTP,
    # переход на летнее время) сдвинул бы разницу в любую сторону — таймаут
    # либо сработал бы сразу, либо не сработал бы вообще.
    started = time.monotonic()

    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            bufsize=-1,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception as exc:
        return -1, "{}: {}".format(i18n.t("winsxs.fail_start"), exc), False

    stopped = False
    # Сторожевой таймер. Проверка «сколько прошло» внутри цикла срабатывает
    # только когда пришла очередная строка: DISM, зависший на блокировке и
    # молчащий в консоль, не был бы остановлен никогда — окно висело бы до
    # перезагрузки. Таймер убивает процесс независимо от вывода.
    watchdog = None
    if timeout and timeout > 0:
        watchdog = threading.Timer(timeout, _kill_quietly, args=(process,))
        watchdog.daemon = True
        watchdog.start()
    try:
        for line in _iter_process_lines(process.stdout, encoding):
            collected.append(line)
            if on_line:
                try:
                    on_line(line)
                except Exception:
                    pass
            if on_progress:
                percent = _progress_from_line(line)
                if percent is not None:
                    try:
                        on_progress(percent)
                    except Exception:
                        pass
            if stop_event is not None and stop_event.is_set():
                stopped = True
                if allow_kill:
                    try:
                        process.kill()
                    except Exception:
                        pass
                    break
            if time.monotonic() - started > timeout:
                try:
                    process.kill()
                except Exception:
                    pass
                collected.append(i18n.t("winsxs.fail_timeout"))
                break
    finally:
        if watchdog is not None:
            watchdog.cancel()
        try:
            process.stdout.close()
        except Exception:
            pass

    try:
        code = process.wait(timeout=60)
    except Exception:
        code = -1
    return code, "\n".join(collected), stopped


def analyze_component_store(on_line=None, on_progress=None,
                            stop_event=None) -> dict:
    """
    Официальная проверка хранилища компонентов (ничего не удаляет):
        DISM /Online /Cleanup-Image /AnalyzeComponentStore

    Возвращает словарь с полями ok, reason и результатами разбора отчёта.
    reason: no_admin | not_windows | failed | unparsed | stopped.
    """
    result = {
        "ok": False, "reason": "", "code": -1, "output": "",
        "recommended": None, "actual": None, "explorer": None,
        "backups": None, "cache": None, "reclaimable": None,
        "packages": None, "last_cleanup": None, "parsed": False,
    }
    if not IS_WINDOWS:
        result["reason"] = "not_windows"
        return result
    if not is_admin():
        result["reason"] = "no_admin"
        return result

    base = ["/Online", "/Cleanup-Image", "/AnalyzeComponentStore"]
    # Сначала запускаем без /English: на русской системе журнал остаётся
    # русским, а разбор всё равно работает (подписи ищутся по смыслу).
    # Если отчёт не распознан (экзотическая локаль) — повторяем с /English,
    # который заставляет DISM печатать подписи по-английски.
    code, output, stopped = _run_dism(
        base, on_line=on_line, on_progress=on_progress,
        stop_event=stop_event, timeout=_DISM_TIMEOUT_ANALYZE)
    report = parse_component_store_report(output)

    if not report["parsed"] and code == 0 and not stopped:
        code, output, stopped = _run_dism(
            base + ["/English"], on_line=on_line, on_progress=on_progress,
            stop_event=stop_event, timeout=_DISM_TIMEOUT_ANALYZE)
        report = parse_component_store_report(output)

    result.update(report)
    result["code"] = code
    result["output"] = output
    if report["parsed"]:
        result["ok"] = True
    elif stopped:
        result["reason"] = "stopped"
    elif code != 0:
        result["reason"] = "failed"
    else:
        result["reason"] = "unparsed"
    return result


def cleanup_component_store(on_line=None, on_progress=None,
                            stop_event=None) -> dict:
    """
    Официальная очистка хранилища компонентов:
        DISM /Online /Cleanup-Image /StartComponentCleanup

    Без /ResetBase: удаляются устаревшие компоненты, но последнее
    установленное обновление остаётся откатываемым.

    Операцию нельзя прерывать на середине, поэтому stop_event проверяется
    только ДО запуска — остановка посреди работы оставила бы хранилище
    в неопределённом состоянии.
    """
    result = {"ok": False, "reason": "", "code": -1, "output": ""}
    if not IS_WINDOWS:
        result["reason"] = "not_windows"
        return result
    if not is_admin():
        result["reason"] = "no_admin"
        return result
    if stop_event is not None and stop_event.is_set():
        result["reason"] = "stopped"
        return result

    code, output, _ = _run_dism(
        ["/Online", "/Cleanup-Image", "/StartComponentCleanup"],
        on_line=on_line, on_progress=on_progress, stop_event=None,
        timeout=_DISM_TIMEOUT_CLEAN, allow_kill=False)
    result["code"] = code
    result["output"] = output
    result["ok"] = (code == 0)
    if code != 0:
        result["reason"] = "failed"
    return result


# =============================================================================
# 9. CLI — запуск логики из командной строки
# =============================================================================

def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cleaner_core.py",
        description="Безопасная очистка Windows 10/11 (логика без интерфейса).",
        epilog="Коды выхода: 0 — успех, 1 — ошибка выполнения, 2 — неверные "
               "аргументы, 3 — выполнено с ошибками доступа, 4 — отменено.",
    )
    parser.add_argument("--scan", action="store_true",
                        help="только сканировать (режим по умолчанию, ничего не удаляет)")
    parser.add_argument("--clean", action="store_true",
                        help="выполнить РЕАЛЬНУЮ очистку")
    parser.add_argument("--only", metavar="KEYS",
                        help="список категорий через запятую (по умолчанию — все)")
    parser.add_argument("--list", action="store_true",
                        help="показать список категорий и выйти")
    parser.add_argument("--yes", action="store_true",
                        help="не спрашивать подтверждение при реальной очистке")
    parser.add_argument("--json", action="store_true",
                        help="напечатать результат в JSON (без прогресса; "
                             "с --clean требует --yes)")
    parser.add_argument("--report", metavar="PATH",
                        help="сохранить отчёт: .json, .html или .txt по расширению")
    parser.add_argument("--quiet", action="store_true",
                        help="только итог, без строк по каждому файлу")
    parser.add_argument("--version", action="store_true",
                        help="показать версию и выйти")
    return parser


def _print_categories() -> None:
    print("Доступные категории:")
    for cat in CATEGORIES:
        print("  {:<12} [{}]  {}".format(
            cat["key"], group_title(cat["group"]), i18n.fld(cat, "title")))


# ---------------------------------------------------------------------------
# Отчёты: один сбор данных — три формата вывода
# ---------------------------------------------------------------------------
# Коды выхода — контракт для скриптов и CI, поэтому они зафиксированы
# константами, а не «что получилось». Отдельно различаются «ошибки доступа»
# (3) и «отменено пользователем» (4): для автоматики это разные события.
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_PARTIAL = 3
EXIT_CANCELLED = 4

# Сколько путей попадает в отчёт на категорию. Полный список из сотен тысяч
# строк бесполезен в файле и раздувает его до мегабайт; при обрезке в отчёте
# стоит флаг truncated, чтобы это было видно, а не выглядело как «всё».
REPORT_MAX_PATHS = 500


def app_version() -> str:
    """Версия приложения строкой. Неизвестна — «0.0.0», а не исключение."""
    try:
        import cleaner_update
        return ".".join(str(part) for part in cleaner_update.FALLBACK_VERSION)
    except Exception:
        return "0.0.0"


def build_report(results: dict, mode: str, dry_run: bool,
                 summary: dict | None = None) -> dict:
    """
    Собирает отчёт из результатов сканирования.

    mode — "scan" или "clean"; summary — итог очистки (если она была).
    Структура намеренно плоская: её читают и человек, и скрипт.
    """
    import datetime

    categories = []
    total_size = 0
    total_count = 0
    for key, res in (results or {}).items():
        cat = get_category(key) or {}
        files = res.get("files") or []
        paths = [{"path": path, "size": size}
                 for path, size in files[:REPORT_MAX_PATHS]]
        item = {
            "key": key,
            "title": i18n.fld(cat, "title") or key,
            "group": group_title(cat.get("group", "")) if cat else "",
            "count": int(res.get("total_count") or 0),
            "size": int(res.get("total_size") or 0),
            "size_text": format_bytes(res.get("total_size") or 0),
            "errors": len(res.get("errors") or []),
            "truncated": len(files) > REPORT_MAX_PATHS,
            "paths": paths,
        }
        if res.get("recycle"):
            item["recycle"] = res["recycle"]
        categories.append(item)
        total_size += item["size"]
        total_count += item["count"]

    report = {
        "tool": "Swept",
        "version": app_version(),
        "generated": datetime.datetime.now().isoformat(timespec="seconds"),
        "mode": mode,
        "dry_run": bool(dry_run),
        "os": get_os_name(),
        "admin": bool(is_admin()),
        "totals": {
            "count": total_count,
            "size": total_size,
            "size_text": format_bytes(total_size),
        },
        "categories": categories,
    }
    if summary is not None:
        # Старые ключи остаются сводными (как до исправления диалога),
        # новые — явно разделяют файлы, реестр и отказы прав.
        report["clean"] = {
            "removed": int(summary.get("total_removed",
                                       summary.get("removed")) or 0),
            "skipped": int(summary.get("total_skipped",
                                       summary.get("skipped")) or 0),
            "errors": int(summary.get("total_errors",
                                      summary.get("errors")) or 0),
            "freed": int(summary.get("freed") or 0),
            "freed_text": format_bytes(summary.get("freed") or 0),
            # Объекты Корзины входят в summary["removed"], но файлами не
            # являются: в отчёте они идут отдельным полем, иначе сумма
            # «удалено файлов» завышена ровно на их количество.
            "files_removed": max(0, int(summary.get("removed") or 0)
                                 - int(summary.get("recycle_count") or 0)),
            "files_skipped": int(summary.get("skipped") or 0),
            "file_errors": int(summary.get("file_errors") or 0),
            "denied": int(summary.get("denied") or 0),
            "recycle_count": int(summary.get("recycle_count") or 0),
            "reg_removed": int(summary.get("reg_removed") or 0),
            "reg_skipped": int(summary.get("reg_skipped") or 0),
            "reg_errors": int(summary.get("reg_errors") or 0),
        }
    return report


def report_to_json(report: dict) -> str:
    """Отчёт в JSON. ensure_ascii=False — кириллица в путях остаётся читаемой."""
    import json
    return json.dumps(report, ensure_ascii=False, indent=2)


def _html_escape(text) -> str:
    """Минимальное экранирование для HTML-отчёта (без внешних зависимостей)."""
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def report_to_html(report: dict) -> str:
    """
    Самодостаточный HTML-отчёт: ни CSS-файлов, ни картинок, ни скриптов.

    Такой файл можно отправить в переписку или приложить к баг-репорту —
    он откроется где угодно и ничего не подгружает из сети.
    """
    esc = _html_escape
    rows = []
    for item in report.get("categories", []):
        rows.append(
            "<tr><td>{title}</td><td class='n'>{count}</td>"
            "<td class='n'>{size}</td><td class='n'>{errors}</td></tr>".format(
                title=esc(item.get("title", "")),
                count=item.get("count", 0),
                size=esc(item.get("size_text", "")),
                errors=item.get("errors", 0)))
    totals = report.get("totals", {})
    clean = report.get("clean")
    clean_html = ""
    if clean:
        # Объекты Корзины — не файлы: отдельная строка, чтобы строка
        # «Файлы: удалено» не завышала счёт на их количество.
        recycle_count = int(clean.get("recycle_count") or 0)
        clean_html = (
            "<p class='clean'>Файлы: удалено <b>{files_removed}</b> · "
            "пропущено {files_skipped} · ошибок удаления {file_errors} · "
            "отказано в доступе {denied}<br>{recycle}"
            "Реестр: удалено {reg_removed} · пропущено {reg_skipped} · "
            "ошибок {reg_errors}<br>"
            "Освобождено: <b>{freed}</b></p>".format(
                files_removed=clean.get("files_removed", 0),
                files_skipped=clean.get("files_skipped", 0),
                file_errors=clean.get("file_errors", 0),
                denied=clean.get("denied", 0),
                recycle=("Объектов Корзины: <b>{}</b><br>".format(recycle_count)
                         if recycle_count else ""),
                reg_removed=clean.get("reg_removed", 0),
                reg_skipped=clean.get("reg_skipped", 0),
                reg_errors=clean.get("reg_errors", 0),
                freed=esc(clean.get("freed_text", ""))))
    return """<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<title>Swept — отчёт {generated}</title>
<style>
 body{{font-family:"Segoe UI",system-ui,sans-serif;margin:32px;color:#1b1f24;background:#fff}}
 h1{{font-size:20px;margin:0 0 4px}}
 .meta{{color:#5b6570;font-size:13px;margin-bottom:18px}}
 table{{border-collapse:collapse;width:100%;font-size:14px}}
 th,td{{border-bottom:1px solid #e3e7ec;padding:7px 10px;text-align:left}}
 th{{background:#f5f7fa;font-weight:600}}
 td.n{{text-align:right;white-space:nowrap}}
 .clean{{background:#f0f7f0;border-left:3px solid #3f9d4a;padding:10px 12px;font-size:14px}}
 .foot{{color:#8a949e;font-size:12px;margin-top:18px}}
</style></head><body>
<h1>Swept — отчёт об очистке</h1>
<div class="meta">{mode} · {generated} · {os} · права администратора: {admin}</div>
{clean}
<p>Найдено объектов: <b>{count}</b> · объём: <b>{size}</b></p>
<table><thead><tr><th>Категория</th><th>Файлов</th><th>Объём</th><th>Ошибок</th></tr></thead>
<tbody>{rows}</tbody></table>
<div class="foot">Отчёт создан локально программой Swept {version}. Данные никуда не отправлялись.</div>
</body></html>
""".format(
        generated=esc(report.get("generated", "")),
        mode="ОЧИСТКА" if report.get("mode") == "clean" else "СКАНИРОВАНИЕ",
        os=esc(report.get("os", "")),
        admin="есть" if report.get("admin") else "нет",
        clean=clean_html,
        count=totals.get("count", 0),
        size=esc(totals.get("size_text", "")),
        rows="\n".join(rows),
        version=esc(report.get("version", "")),
    )


def report_to_text(report: dict) -> str:
    """Текстовый отчёт: таблица с выравниванием, годится для письма или лога."""
    lines = [
        "Swept {} — {}".format(report.get("version", ""),
                               "ОЧИСТКА" if report.get("mode") == "clean"
                               else "СКАНИРОВАНИЕ"),
        "Создан: {} | ОС: {} | права администратора: {}".format(
            report.get("generated", ""), report.get("os", ""),
            "есть" if report.get("admin") else "нет"),
        "",
        "{:<44} {:>9} {:>11} {:>7}".format("Категория", "Файлов", "Объём", "Ошибок"),
        "-" * 74,
    ]
    for item in report.get("categories", []):
        title = str(item.get("title", ""))[:44]
        lines.append("{:<44} {:>9} {:>11} {:>7}".format(
            title, item.get("count", 0), item.get("size_text", ""),
            item.get("errors", 0)))
    totals = report.get("totals", {})
    lines.append("-" * 74)
    lines.append("{:<44} {:>9} {:>11}".format(
        "ИТОГО", totals.get("count", 0), totals.get("size_text", "")))
    clean = report.get("clean")
    if clean:
        lines.append("")
        lines.append("Файлы: удалено {} | пропущено {} | ошибок удаления {} | "
                     "отказано в доступе {}".format(
                         clean.get("files_removed", 0),
                         clean.get("files_skipped", 0),
                         clean.get("file_errors", 0),
                         clean.get("denied", 0)))
        lines.append("Реестр: удалено {} | пропущено {} | ошибок {}".format(
            clean.get("reg_removed", 0), clean.get("reg_skipped", 0),
            clean.get("reg_errors", 0)))
        if clean.get("recycle_count"):
            lines.append("Объектов Корзины: {}".format(
                clean.get("recycle_count")))
        lines.append("Освобождено: {}".format(clean.get("freed_text", "")))
    return "\n".join(lines)


def write_report(path: str, report: dict) -> tuple:
    """
    Пишет отчёт в файл. Формат — по расширению (.json / .html / иначе текст).

    Возвращает (ok, message). Каталог должен существовать: создавать его
    «на всякий случай» рядом с чужой папкой — не наше дело.
    """
    suffix = os.path.splitext(path)[1].lower()
    if suffix == ".json":
        text = report_to_json(report)
    elif suffix in (".html", ".htm"):
        text = report_to_html(report)
    else:
        text = report_to_text(report)
    try:
        # Через atomic_writer, как и остальные выгрузки: оборванная запись не
        # должна оставить пустой файл вместо прежнего отчёта, а подложенная
        # ссылка с именем цели не должна увести запись в чужой файл.
        with safeio.atomic_writer(path, encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return True, path
    except (OSError, ValueError) as exc:
        # ValueError — путь с NUL внутри: open() отвергает его ещё до Win32,
        # и без перехвата наружу улетал бы traceback вместо сообщения.
        return False, str(exc)


def main(argv=None) -> int:
    """Точка входа CLI. Возвращает код выхода (см. EXIT_* выше)."""
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    if args.version:
        print("Swept " + app_version())
        return EXIT_OK

    if args.list:
        _print_categories()
        return EXIT_OK

    # Машинный вывод и интерактивный вопрос несовместимы: JSON в stdout
    # должен остаться разбираемым, поэтому подтверждение требует --yes.
    if args.json and args.clean and not args.yes:
        print("[ОШИБКА] --json с --clean требует --yes: подтверждение "
              "вопросом сломало бы JSON.", file=sys.stderr)
        return EXIT_USAGE

    if args.report:
        report_dir = os.path.dirname(os.path.abspath(args.report))
        if not os.path.isdir(report_dir):
            print("[ОШИБКА] Каталог для отчёта не найден: " + report_dir,
                  file=sys.stderr)
            return EXIT_USAGE

    quiet = bool(args.quiet or args.json)

    if not IS_WINDOWS and not quiet:
        print("[ВНИМАНИЕ] Модуль рассчитан на Windows — часть функций недоступна.")

    # Выбор категорий.
    if args.only:
        keys = [k.strip() for k in args.only.split(",") if k.strip()]
        unknown = [k for k in keys if get_category(k) is None]
        if unknown:
            print("[ОШИБКА] Неизвестные категории: " + ", ".join(unknown),
                  file=sys.stderr)
            return EXIT_USAGE
    else:
        keys = [cat["key"] for cat in CATEGORIES]

    dry_run = not args.clean

    def log(text):
        if not quiet:
            print(text)

    def status(text):
        if not quiet:
            print("\n>> " + text)

    if not quiet:
        print("=" * 70)
        print("Swept — {}".format("СКАНИРОВАНИЕ (ничего не удаляется)" if dry_run
                                        else "ОЧИСТКА (реальное удаление)"))
        print("Права администратора: {}".format(
            "ЕСТЬ" if is_admin() else "НЕТ (часть файлов будет пропущена)"))
        print("ОС: {} | Категорий выбрано: {}".format(get_os_name(), len(keys)))
        print("=" * 70)

    # Проверка запущенных браузеров перед очисткой.
    if not dry_run:
        running = get_running_browsers(keys)
        if running:
            print("[ВНИМАНИЕ] Запущены браузеры: " +
                  ", ".join(BROWSERS[k]["title"] for k in running),
                  file=sys.stderr if quiet else sys.stdout)
            if not quiet:
                print("           Файлы кэша/истории/куки могут быть заняты и пропущены.")

    if not dry_run and not args.yes:
        # Подтверждение читается из stdin, а его может не быть вовсе: служба,
        # планировщик, `</dev/null`, оборванный пайп. Раньше input() в этом
        # случае выбрасывал EOFError, и вместо «Отменено» пользователь получал
        # трейсбек с кодом 1. Отмена — это код 4, как и обещано в справке.
        try:
            answer = input("Продолжить реальную очистку? [y/N]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nОтменено пользователем.")
            return EXIT_CANCELLED
        if answer not in ("y", "yes", "д", "да"):
            print("Отменено пользователем.")
            return EXIT_CANCELLED

    try:
        results = scan_categories(keys, on_log=log, on_status=status)
    except Exception as exc:
        print("[ОШИБКА] Сканирование прервано: {!r}".format(exc), file=sys.stderr)
        return EXIT_ERROR

    total_size = sum(r["total_size"] for r in results.values())
    total_count = sum(r["total_count"] for r in results.values())
    log("\nНайдено файлов: {} | Объём: {}".format(total_count,
                                                  format_bytes(total_size)))

    summary = None
    exit_code = EXIT_OK
    if dry_run:
        log("\nРежим сканирования завершён. Для удаления добавьте --clean.")
    else:
        try:
            summary = clean_categories(results, dry_run=False, on_log=log,
                                       on_status=status)
        except Exception as exc:
            print("[ОШИБКА] Очистка прервана: {!r}".format(exc), file=sys.stderr)
            return EXIT_ERROR
        if not quiet:
            print("\n" + "=" * 70)
            print("Файлы: удалено {} | пропущено {} | ошибок удаления {}".format(
                summary["removed"], summary["skipped"],
                summary["file_errors"]))
            if summary.get("reg_removed") or summary.get("reg_skipped") \
                    or summary.get("reg_errors"):
                print("Реестр: удалено {} | пропущено {} | ошибок {}".format(
                    summary["reg_removed"], summary["reg_skipped"],
                    summary["reg_errors"]))
            print("Освобождено: {}".format(format_bytes(summary["freed"])))
            if summary.get("denied"):
                print("Отказано в доступе: {} — запустите от имени "
                      "администратора или проверьте владельца файлов.".format(
                          summary["denied"]))
            print("=" * 70)
        # Пропуск занятого файла — штатная ситуация, а не сбой: код 3 только
        # при настоящих ошибках удаления, отказах прав или ошибках реестра.
        if summary.get("total_errors"):
            exit_code = EXIT_PARTIAL

    report = build_report(results, "clean" if not dry_run else "scan",
                          dry_run, summary)
    if args.report:
        ok, message = write_report(args.report, report)
        if ok:
            log("Отчёт сохранён: " + message)
        else:
            print("[ОШИБКА] Отчёт не сохранён: " + message, file=sys.stderr)
            return EXIT_ERROR

    if args.json:
        print(report_to_json(report))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
