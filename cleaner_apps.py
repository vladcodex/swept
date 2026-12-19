#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
r"""
cleaner_apps.py — очистка кэшей отдельных приложений и поддержка winapp2.ini.

Зачем отдельный модуль
----------------------
У каждой программы свой мусор: у мессенджера — кэш картинок, у редактора —
логи и Code Cache, у пакетного менеджера — скачанные пакеты. Держать это в
cleaner_core бессмысленно: список зависит от того, что установлено на
конкретной машине, и меняется вместе с ней. Поэтому приложения описываются
данными, а не кодом, и регистрируются в ядре как динамические категории
(см. cleaner_core.register_dynamic_category) — сканирование, белый список и
удаление для них работают тем же кодом, что и для встроенных категорий.

Формат winapp2.ini
------------------
Это де-факто стандарт описания правил очистки (используется CCleaner и
совместимыми программами):

    [Название приложения]
    DetectFile=%AppData%\Vendor\App
    FileKey1=%AppData%\Vendor\App\Cache|*.*|RECURSE
    FileKey2=%AppData%\Vendor\App\*.log
    ExcludeKey1=FILE|%AppData%\Vendor\App\Cache\keep.dat
    RegKey1=HKCU\Software\Vendor\App\MRU

Что поддерживается:
    * FileKey  — пути и маски (|RECURSE, |REMOVESELF, несколько масок через ";");
    * ExcludeKey — исключения (FILE, PATH, маска внутри каталога);
    * RegKey  — ключи и значения реестра (ограничения см. cleaner_registry.py);
    * DetectFile / Detect — только для определения «установлено ли»;
    * подстановки %AppData%, %LocalAppData%, %ProgramFiles% и т.п.;
    * шаблоны "*" и "?" в пути (%LocalAppData%\JetBrains\*\caches).

Чего НЕТ и почему:
    * ExecCmd / SpecialDetect / LangRef — запуск внешних команд и сторонние
      детекторы не нужны для очистки и потенциально опасны.

Безопасность
------------
Файл правил — недоверенный ввод. Поэтому каждое FileKey проходит те же
проверки, что и встроенные категории (clean_root_reason, is_protected,
is_sensitive_user_path): правило, ведущее в корень диска, в Windows,
в Program Files или в личную папку (Документы, Загрузки, Рабочий стол),
отбрасывается ещё до сканирования и считается в счётчике «пропущено».

Для RegKey действует отдельная, более жёсткая проверка в cleaner_registry.py:
только HKCU и HKLM (последний — лишь с правами администратора), запрет
системных ветвей и слишком коротких путей, резервная копия в JSONL перед
каждым удалением, а режим «только сканирование» вообще не пишет в реестр.
Раздел без единого FileKey, но с годным RegKey больше не отбрасывается —
чистить в нём есть что.
"""

from __future__ import annotations

import codecs
import datetime
import glob
import hashlib
import os
import re
import sys
import tempfile

import cleaner_core as core
import cleaner_registry as registry
import cleaner_safeio as safeio

# Имя файла правил: его ищут рядом с программой и в стандартных местах.
WINAPP2_NAME = "winapp2.ini"
# Встроенная база: отфильтрованная (только безопасные разделы) копия
# общественной Winapp2, которая лежит в assets/rules и попадает в сборку.
# Она работает «из коробки» и заменяется обновлением, не удаляясь.
BUNDLED_RULES_NAME = "winapp2_safe_all.ini"

# Пределы разбора: файл правил — внешние данные, и «случайно» скачанный
# файл на 200 МБ не должен превращаться в зависший интерфейс.
MAX_INI_BYTES = 8 * 1024 * 1024
# Актуальный Winapp2.ini содержит больше 4000 разделов (4068 на сентябрь
# 2026-го). Лимит должен быть выше, иначе хвост базы молча обрезается.
MAX_SECTIONS = 6000
MAX_RULES_PER_SECTION = 200
MAX_WILDCARD_MATCHES = 256

# %ПЕРЕМЕННАЯ% в путях winapp2.ini.
_VAR_RE = re.compile(r"%([^%]{1,64})%")
# [Название раздела]
_SECTION_RE = re.compile(r"^\[(?P<name>.+?)\]\s*$")
# Ключ=значение. Индекс после имени (FileKey1) отбрасывается: порядок не важен.
_KEY_RE = re.compile(r"^(?P<name>[A-Za-z][A-Za-z0-9_]*?)(?P<index>\d*)\s*=\s*(?P<value>.*)$")

# Флаги FileKey, которые нам важны.
_FLAG_RECURSE = "RECURSE"
_FLAG_REMOVE_SELF = "REMOVESELF"

# Маски, означающие «всё»: для glob "*.*" не годится (не совпадает с файлами
# без расширения), поэтому внутри преобразуем её в "*".
_PLAIN_MASKS = {"*", "*.*"}

# Ключи реестра, по которым проверяется «установлено ли приложение».
_REG_ROOTS = {
    "hkcu": "HKEY_CURRENT_USER",
    "hkey_current_user": "HKEY_CURRENT_USER",
    "hklm": "HKEY_LOCAL_MACHINE",
    "hkey_local_machine": "HKEY_LOCAL_MACHINE",
}


# =============================================================================
# 1. ПУТИ И ПЕРЕМЕННЫЕ
# =============================================================================

def env_map() -> dict:
    """
    Таблица подстановок для путей winapp2.ini (ключи в нижнем регистре).

    winapp2.ini пишут под CCleaner, поэтому там встречаются имена, которых
    нет в переменных среды Windows: %Documents%, %Downloads%, %Desktop%.
    Они раскрываются в подпапки профиля — но чистка таких папок всё равно
    запрещена проверкой is_sensitive_user_path (см. _job_allowed).
    """
    env = core.get_env_paths()
    profile = env.get("userprofile") or ""
    drive = os.path.splitdrive(env.get("windir") or "C:\\")[0] or "C:"

    mapping = {
        "userprofile": profile,
        "appdata": env["roaming"],
        "localappdata": env["local"],
        "temp": env["temp"],
        "tmp": env["temp"],
        "windir": env["windir"],
        "systemroot": env["windir"],
        "systemdrive": drive,
        "system": os.path.join(env["windir"], "System32"),
        "programdata": env["programdata"],
        "allusersprofile": env["programdata"],
        "programfiles": os.environ.get("ProgramFiles") or r"C:\Program Files",
        "programfiles(x86)": env["programfiles_x86"],
        "commonprogramfiles": os.environ.get("CommonProgramFiles") or "",
        "commonprogramfiles(x86)": os.environ.get("CommonProgramFiles(x86)") or "",
        "public": os.environ.get("PUBLIC") or os.path.join(drive + os.sep, "Users", "Public"),
        "documents": os.path.join(profile, "Documents"),
        "desktop": os.path.join(profile, "Desktop"),
        "downloads": os.path.join(profile, "Downloads"),
        "music": os.path.join(profile, "Music"),
        "pictures": os.path.join(profile, "Pictures"),
        "videos": os.path.join(profile, "Videos"),
    }
    return {key.lower(): value for key, value in mapping.items() if value}


def expand_vars(text: str, env: dict | None = None) -> str:
    """
    Раскрывает %ПЕРЕМЕННЫЕ% в пути.

    Возвращает "" если в строке есть неизвестная переменная: такой путь
    нельзя ни проверить, ни почистить, и «угадывать» его нельзя — ошибка
    здесь означала бы удаление не там.
    """
    if not isinstance(text, str):
        return ""
    raw = text.strip()
    if not raw:
        return ""
    table = env if env is not None else env_map()
    unknown = []

    def replace(match):
        name = match.group(1).strip().lower()
        value = table.get(name)
        if not value:
            unknown.append(name)
            return match.group(0)
        return value

    expanded = _VAR_RE.sub(replace, raw)
    if unknown:
        return ""
    return expanded.replace("/", os.sep)


def _has_wildcards(path: str) -> bool:
    """Есть ли в пути шаблон "*" или "?"."""
    return "*" in path or "?" in path


def expand_targets(path: str) -> list:
    """
    Разворачивает шаблоны в пути, которые реально существуют.

    Шаблоны нужны winapp2.ini: например
    %LocalAppData%\\JetBrains\\*\\caches — у каждой версии IDE своя папка.
    Несуществующие пути отбрасываются: незачем тащить их в задания.

    Опасные пути (сетевые шары, пространства имён устройств) отвергаются
    ЗДЕСЬ, до обращения к диску: os.path.exists("\\server\\share") — это
    SMB-обращение, и учётные данные пользователя ушли бы наружу ещё до
    того, как сработала бы проверка белого списка.
    """
    if not path:
        return []
    if core.path_danger_reason(path):
        return []
    if not _has_wildcards(path):
        return [path] if os.path.exists(path) else []
    try:
        matches = glob.glob(path)
    except (OSError, ValueError):
        return []
    found = [item for item in matches[:MAX_WILDCARD_MATCHES] if os.path.exists(item)]
    return found


# =============================================================================
# 2. РАЗБОР WINAPP2.INI
# =============================================================================

def _new_section(name: str, default: bool = True) -> dict:
    """Пустой раздел.

    По документации сообщества Winapp2/CCleaner звёздочка в конце имени —
    только визуальная метка «это правило из winapp2.ini»: «The asterisk has
    no programmatic effect». Она НЕ означает «опасно» и НЕ является
    признаком, по которому правило надо отбрасывать. Поэтому здесь она
    лишь убирается из отображаемого имени.

    Начальное значение ``default`` задаёт вызывающая сторона:
      * встроенные проверенные правила Swept — включены;
      * внешние правила CCleaner/Winapp2 — выключены, потому что CCleaner
        предполагает ``Default=False``, если ключ Default не указан.
    """
    raw = name.strip()
    starred = raw.endswith("*")
    clean = raw[:-1].strip() if starred else raw
    return {
        "name": clean or raw,
        "starred": starred,
        "default": bool(default),
        "default_explicit": False,
        "file_keys": [],
        "excludes": [],
        "detect_files": [],
        "detect_reg": [],
        "detect_os": [],
        "special_detect": [],
        "reg_keys": 0,
        "reg_rules": [],
        "warning": False,
    }


def parse_file_key(value: str) -> dict | None:
    """
    Разбирает FileKey: "путь|маска|флаги".

    Маска необязательна (тогда — всё содержимое каталога), флаги RECURSE и
    REMOVESELF распознаются в любом месте после пути. Несколько масок можно
    перечислить через ";" — так делают некоторые разделы winapp2.ini.
    """
    parts = [part.strip() for part in (value or "").split("|")]
    if not parts or not parts[0]:
        return None
    # Путь нормализуем сразу: убираем кавычки (winapp2.ini иногда берёт пути
    # в кавычки) и приводим разделители к обратным слэшам, чтобы маска в имени
    # и проверки безопасности работали одинаково при любом стиле записи.
    path = parts[0].replace("/", "\\").strip().strip('"')
    if not path:
        return None
    masks, recurse, remove_self = [], False, False
    for token in parts[1:]:
        if not token:
            continue
        upper = token.upper()
        if upper == _FLAG_RECURSE:
            recurse = True
        elif upper == _FLAG_REMOVE_SELF:
            remove_self = True
        else:
            for mask in token.split(";"):
                mask = mask.strip()
                if mask:
                    masks.append(mask)
    # Маску можно не указывать, а «спрятать» её в самом пути:
    # FileKey1=%AppData%\App\*.log — это файлы *.log в каталоге App, а не
    # каталог с именем "*.log". Разделяем только если шаблон в ИМЕНИ:
    # ...\Profiles\*\cache2 — это каталог cache2 у каждого профиля.
    if not masks:
        head, _sep, tail = path.rpartition("\\")
        if head and ("*" in tail or "?" in tail):
            masks = [tail]
            path = head
    return {"path": path, "masks": masks,
            "recurse": recurse, "remove_self": remove_self}


def parse_exclude_key(value: str) -> tuple | None:
    """
    Разбирает ExcludeKey в правило (вид, цель, маска).

    Виды: FILE (конкретный файл), PATH (каталог целиком),
    FILE с третьим полем — маска внутри каталога.
    """
    parts = [part.strip() for part in (value or "").split("|")]
    if len(parts) < 2:
        return None
    kind = parts[0].upper()
    target = parts[1]
    mask = parts[2] if len(parts) > 2 else ""
    if not target:
        return None
    if kind == "PATH":
        return ("path", target, "")
    if kind == "FILE":
        if mask:
            return ("mask", target, mask)
        return ("file", target, "")
    return None


def parse_ini(text: str) -> tuple:
    """
    Разбирает содержимое winapp2.ini.

    Возвращает (разделы, число_отвергнутых_RegKey). Раздел остаётся, если в
    нём есть хотя бы одно годное FileKey или RegKey: пустые разделы только
    занимали бы место в списке. Битые строки и непрошедшие проверку RegKey
    игнорируются и считаются отдельно — файл пишут люди.
    """
    sections = []
    current = None
    reg_skipped = 0
    for raw in (text or "").splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line or line[0] in ";#":
            continue
        header = _SECTION_RE.match(line)
        if header:
            if len(sections) >= MAX_SECTIONS:
                break
            # Внешняя база: без явного Default=True раздел НЕ включается
            # по умолчанию — так же, как ведёт себя CCleaner с winapp2.ini.
            current = _new_section(header.group("name"), default=False)
            sections.append(current)
            continue
        if current is None:
            continue
        match = _KEY_RE.match(line)
        if not match:
            continue
        key = match.group("name").lower()
        value = match.group("value").strip()
        if key == "filekey":
            rule = parse_file_key(value)
            if rule and len(current["file_keys"]) < MAX_RULES_PER_SECTION:
                current["file_keys"].append(rule)
        elif key == "excludekey":
            rule = parse_exclude_key(value)
            if rule and len(current["excludes"]) < MAX_RULES_PER_SECTION:
                current["excludes"].append(rule)
        elif key == "detectfile":
            if value:
                current["detect_files"].append(value)
        elif key == "detect":
            if value:
                current["detect_reg"].append(value)
        elif key == "detectos":
            if value:
                current["detect_os"].append(value)
        elif key == "specialdetect":
            if value:
                current["special_detect"].append(value)
        elif key == "regkey":
            current["reg_keys"] += 1
            rule = registry.parse_reg_key(value)
            if rule and len(current["reg_rules"]) < MAX_RULES_PER_SECTION:
                current["reg_rules"].append(rule)
            else:
                reg_skipped += 1
        elif key == "default":
            # Default=True/False — единственный программный признак
            # «включать по умолчанию». Неизвестное значение трактуем как
            # False, что совпадает с поведением CCleaner для внешней базы.
            current["default"] = value.strip().lower() in (
                "true", "1", "yes", "on")
            current["default_explicit"] = True
        elif key == "warning":
            current["warning"] = True
        # LangRef, SpecialDetect, ExecCmd и прочее для очистки файлов не нужны.
    # Разделы, где есть только RegKey, тоже нужны: чистить в них есть что.
    return [section for section in sections
            if section["file_keys"] or section["reg_rules"]], reg_skipped


def is_risky_section(section: dict) -> bool:
    """Секция внешней базы, которую политика безопасности отбрасывает сразу.

    Сверено с документацией сообщества Winapp2/CCleaner:

      * «The asterisk has no programmatic effect» — ``*`` в конце имени
        лишь визуально помечает правила, добавленные через winapp2.ini
        («Star means it's a winapp2 entry … so that ini provided entries are
        identifiable»). Это НЕ признак опасности, и такие разделы больше
        не отбрасываются. Их выключенное состояние по умолчанию задаётся
        ``Default=False`` и учитывается в ``app['default']``;
      * ``Warning=`` — «important information about the entry … may have
        unforeseen consequences», то есть автор сам предупреждает о
        возможных последствиях. Такие разделы отбрасываются всегда;
      * ``Default=False`` не означает «опасно»: раздел остаётся доступным,
        но не отмечается галочкой — пользователь выбирает его сам.

    Отдельно и безусловно отбрасываются разделы про УЧЁТНЫЕ ДАННЫЕ
    («Saved Usernames & Passwords», «Autofill Data», «Logins»). В базе
    сообщества они есть и честно делают то, что написано: стирают пароли
    и автозаполнение. Прогон в песочнице показал, что «Все безопасные
    правила» их подхватывали, а откатить такую очистку нечем — резервных
    копий файлов очиститель не делает. Чистильщик мусора не должен
    превращаться в средство потери паролей, поэтому такие разделы не
    попадают даже в список доступных. Дополнительно те же файлы защищены
    в ядре (``core.is_credential_file``) — на случай правила с безобидным
    именем, ведущего в ``Login Data``.

    Встроенные правила Swept через этот фильтр не проходят (они проверены
    вручную), фильтр действует только на внешний ini.
    """
    if not isinstance(section, dict):
        return True
    if section.get("warning"):
        return True
    name = (section.get("name") or "").lower()
    return any(marker in name for marker in _CREDENTIAL_SECTION_MARKERS)


# Коды версий Windows из winapp2.ini → внутренний номер, который мы
# вычисляем из sys.getwindowsversion(). 1001 — Windows 11 (та же majors,
# что у Windows 10, но build >= 22000).
_WINDOWS_CODES = {
    500: 500, 501: 501, 502: 502, 600: 600, 601: 601,
    602: 602, 603: 603, 1000: 1000, 1001: 1001,
}
_SPECIAL_PATHS = {
    "DET_CHROME": ("%LocalAppData%\\Google\\Chrome\\User Data",),
    "DET_CHROMIUM": ("%LocalAppData%\\Chromium\\User Data",),
    "DET_OPERA": ("%AppData%\\Opera Software",),
    "DET_FIREFOX": ("%AppData%\\Mozilla\\Firefox\\Profiles",),
    "DET_THUNDERBIRD": ("%AppData%\\Thunderbird\\Profiles",),
    "DET_SAFARI": ("%LocalAppData%\\Apple Computer\\Safari",),
    "DET_VIVALDI": ("%LocalAppData%\\Vivaldi\\User Data",),
}
_SPECIAL_REGS = {
    "DET_IE": r"SOFTWARE\Microsoft\Internet Explorer",
    "DET_WMP": r"SOFTWARE\Microsoft\MediaPlayer",
}


def _current_windows_code() -> int:
    """Номер текущей Windows в соглашении winapp2.ini. 0 — неизвестно."""
    try:
        info = sys.getwindowsversion()
        major, minor, build = int(info.major), int(info.minor), int(info.build)
    except Exception:  # pragma: no cover - не Windows
        return 0
    if major == 10:
        return 1001 if build >= 22000 else 1000
    if major == 6:
        return 600 + minor
    if major == 5:
        return 500 + minor
    return 0


def _os_matches(value: str) -> bool:
    """Выполняется ли условие DetectOS на этой машине.

    Неизвестный формат даёт False: пропустить правило безопаснее, чем
    применить его не к той версии Windows.
    """
    text = (value or "").split("|", 1)[0].strip().lower()
    if not text:
        return False
    current = _current_windows_code()
    if not current:
        return False
    candidates = set()
    for found in re.finditer(r"\d+", text):
        number = int(found.group())
        if number in _WINDOWS_CODES:
            candidates.add(number)
        elif 500 <= number <= 1100:
            candidates.add(number)
    dotted = re.search(r"\b([56])\.(\d)\b", text)
    if dotted:
        candidates.add(int(dotted.group(1)) * 100 + int(dotted.group(2)))
    if current in candidates:
        return True
    if ("windows 11" in text or "win11" in text) and current == 1001:
        return True
    if ("windows 10" in text or "win10" in text) and current == 1000:
        return True
    return False


def _special_detect(token: str, env: dict) -> bool:
    """Безопасная проверка SpecialDetect только по известным маркерам.

    Для неизвестного маркера возвращаем False — сторонние детекторы и
    ``ExecCmd`` осознанно не поддерживаются: это был бы чужой код в правилах.
    """
    key = (token or "").split("|", 1)[0].strip().upper()
    table = env or env_map()
    for template in _SPECIAL_PATHS.get(key, ()):
        path = expand_vars(template, table)
        if not path or core.path_danger_reason(path):
            continue
        path = core.canonical_path(path)
        if not path or core.path_danger_reason(path):
            continue
        try:
            if expand_targets(path):
                return True
        except OSError:
            continue
    reg_path = _SPECIAL_REGS.get(key)
    if reg_path:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path, 0,
                                winreg.KEY_READ):
                return True
        except Exception:  # noqa: BLE001 - нет ключа — приложение не найдено
            pass
    return False


# =============================================================================
# 3. ЗАДАНИЯ ОЧИСТКИ
# =============================================================================

def _glob_masks(masks: list) -> list:
    """Маски для core: "*.*" → "*", чтобы совпадали и файлы без расширения."""
    result = []
    for mask in masks or ["*"]:
        result.append("*" if mask in _PLAIN_MASKS else mask)
    return result


def _is_plain(masks: list) -> bool:
    """Все маски означают «всё» — правило можно свести к удалению каталога."""
    return bool(masks) and all(mask in _PLAIN_MASKS for mask in masks)


def _job_allowed(job: dict) -> bool:
    """
    Пропускает ли правило те же проверки, что и встроенные категории.

    Это главный фильтр для чужого файла правил: всё, что ведёт в корень
    диска, в Windows, Program Files, ProgramData или в личную папку, сюда
    не проходит. Счётчик отброшенных правил показывается в интерфейсе.

    Проверки строковые и выполняются ДО обращения к диску: иначе путь вида
    "\\server\\share" успел бы вызвать SMB-запрос (с утечкой учётных данных)
    раньше, чем его отвергнет белый список.
    """
    path = job.get("path") or ""
    if not path:
        return False
    if core.path_danger_reason(path):
        return False
    # Канонический вид (хвостовые точки/пробелы, короткие имена 8.3): Win32
    # открывает по такому пути тот же объект, а строковые проверки его не
    # видели. С "C:\Windows " или "C:\PROGRA~1" защита проходила насквозь.
    canonical = core.canonical_path(path)
    if not canonical or core.path_danger_reason(canonical):
        return False
    if not os.path.isabs(canonical) or core.has_device_prefix(canonical):
        return False
    if job.get("type") == "file":
        return not core.is_protected(canonical)
    if core.clean_root_reason(canonical):
        return False
    return not core.is_protected(canonical)


def _exclude_rules(items: list, env: dict) -> list:
    """Готовит исключения в виде, который понимает cleaner_core._is_excluded."""
    rules = []
    for kind, target, mask in items or []:
        path = expand_vars(target, env)
        if not path:
            continue
        if kind == "file" and _has_wildcards(path):
            # "FILE|...\*.log" — это маска внутри каталога, а не один файл.
            rules.append(("mask", os.path.dirname(path), os.path.basename(path).lower()))
        elif kind == "mask":
            rules.append(("mask", path, (mask or "*").lower()))
        else:
            rules.append((kind, path, ""))
    return rules


def build_jobs(rules: list, excludes: list, env: dict | None = None) -> tuple:
    """
    Превращает правила раздела в задания ядра.

    Возвращает (задания, сколько_правил_отброшено). Задания дедуплицируются:
    разделы winapp2.ini часто перечисляют один и тот же каталог дважды.
    """
    table = env if env is not None else env_map()
    exclude_rules = _exclude_rules(excludes, table)
    jobs, seen, skipped = [], set(), 0
    for rule in rules or []:
        raw = expand_vars(rule.get("path", ""), table)
        if not raw:
            skipped += 1
            continue
        # Враждебный ввод: проверяем путь СТРОГО до обращения к диску.
        # Сетевой шар в правиле ("\\server\share") иначе успел бы вызвать
        # SMB-запрос — с утечкой учётных данных пользователя — ещё на этапе
        # разбора каталога, задолго до проверки белого списка.
        if core.path_danger_reason(raw):
            skipped += 1
            continue
        path = core.canonical_path(raw)
        if not path or core.path_danger_reason(path):
            skipped += 1
            continue
        masks = rule.get("masks") or []
        for target in expand_targets(path):
            if os.path.isdir(target):
                if rule.get("recurse") and (not masks or _is_plain(masks)):
                    job = {"type": "dir", "path": target}
                    if rule.get("remove_self"):
                        job["remove_root"] = True
                else:
                    job = {"type": "glob", "path": target,
                           "patterns": _glob_masks(masks),
                           "recursive": bool(rule.get("recurse"))}
                    # REMOVESELF (remove_root) действует и на glob-задания:
                    # после удаления подходящих файлов сама папка тоже
                    # убирается. Раньше флаг ставился только для dir-заданий,
                    # поэтому FileKey с маской + REMOVESELF тихо терял флаг.
                    if rule.get("remove_self"):
                        job["remove_root"] = True
            elif os.path.isfile(target):
                job = {"type": "file", "path": target}
            else:
                continue
            if not _job_allowed(job):
                skipped += 1
                continue
            job["exclude"] = exclude_rules
            # remove_root (REMOVESELF) меняет, что именно удаляется — сам
            # каталог или только его содержимое, поэтому он входит в сигнатуру:
            # иначе два одинаковых пути с разными флагами слились бы в один.
            signature = (job["type"], job["path"],
                         tuple(job.get("patterns") or ()),
                         bool(job.get("recursive")),
                         bool(job.get("remove_root")))
            if signature in seen:
                continue
            seen.add(signature)
            jobs.append(job)
    return jobs, skipped


# =============================================================================
# 4. ВСТРОЕННЫЕ ПРИЛОЖЕНИЯ
# =============================================================================
# Только кэш, логи и временные данные — то, что приложение создаёт заново.
# Ни одного пути к настройкам, профилям, сохранениям или документам.
# Формат: (путь, маски, RECURSE, REMOVESELF); пустые маски = «всё».
BUILTIN_APPS = [
    {"name": "Visual Studio Code", "icon": "🧩", "rules": [
        ("%AppData%\\Code\\Cache", [], True, True),
        ("%AppData%\\Code\\CachedData", [], True, True),
        ("%AppData%\\Code\\Code Cache", [], True, True),
        ("%AppData%\\Code\\GPUCache", [], True, True),
        ("%AppData%\\Code\\logs", ["*.log"], True, False),
    ]},
    {"name": "Telegram Desktop", "icon": "✈", "rules": [
        ("%AppData%\\Telegram Desktop\\tdata\\user_data\\cache", [], True, True),
        ("%AppData%\\Telegram Desktop\\tdata\\dumps", ["*.dmp"], True, False),
    ]},
    {"name": "WhatsApp", "icon": "💬", "rules": [
        ("%AppData%\\WhatsApp\\Cache", [], True, True),
        ("%AppData%\\WhatsApp\\Code Cache", [], True, True),
        ("%AppData%\\WhatsApp\\GPUCache", [], True, True),
        ("%AppData%\\WhatsApp\\logs", ["*.log"], True, False),
    ]},
    {"name": "Slack", "icon": "💬", "rules": [
        ("%AppData%\\Slack\\Cache", [], True, True),
        ("%AppData%\\Slack\\Code Cache", [], True, True),
        ("%AppData%\\Slack\\GPUCache", [], True, True),
        ("%AppData%\\Slack\\logs", ["*.log"], True, False),
    ]},
    {"name": "Microsoft Teams", "icon": "👥", "rules": [
        ("%AppData%\\Microsoft\\Teams\\Cache", [], True, True),
        ("%AppData%\\Microsoft\\Teams\\Code Cache", [], True, True),
        ("%AppData%\\Microsoft\\Teams\\GPUCache", [], True, True),
        ("%AppData%\\Microsoft\\Teams\\logs.txt", [], False, False),
    ]},
    {"name": "Zoom", "icon": "🎥", "rules": [
        ("%AppData%\\Zoom\\logs", ["*.log"], True, False),
        ("%AppData%\\Zoom\\data\\WebviewCache", [], True, True),
    ]},
    {"name": "OBS Studio", "icon": "🎬", "rules": [
        ("%AppData%\\obs-studio\\logs", ["*.log"], True, False),
        ("%AppData%\\obs-studio\\crashes", ["*.dmp"], True, False),
    ]},
    {"name": "VLC media player", "icon": "▶", "rules": [
        ("%AppData%\\vlc\\art", [], True, True),
        ("%AppData%\\vlc\\crashdump", [], True, True),
    ]},
    {"name": "qBittorrent", "icon": "⬇", "rules": [
        ("%AppData%\\qBittorrent\\logs", ["*.log"], True, False),
        ("%LocalAppData%\\qBittorrent\\logs", ["*.log"], True, False),
    ]},
    {"name": "Thunderbird", "icon": "✉", "rules": [
        ("%LocalAppData%\\Thunderbird\\Profiles\\*\\cache2", [], True, True),
        ("%AppData%\\Thunderbird\\Crash Reports", [], True, True),
    ]},
    {"name": "JetBrains IDE", "icon": "🛠", "rules": [
        ("%LocalAppData%\\JetBrains\\*\\caches", [], True, True),
        ("%LocalAppData%\\JetBrains\\*\\log", ["*.log"], True, False),
    ]},
    {"name": "npm", "icon": "📦", "rules": [
        ("%LocalAppData%\\npm-cache\\_logs", ["*.log"], True, False),
        ("%LocalAppData%\\npm-cache\\_cacache", [], True, True),
    ]},
    {"name": "pip", "icon": "🐍", "rules": [
        ("%LocalAppData%\\pip\\cache", [], True, True),
    ]},
    {"name": "Docker Desktop", "icon": "🐳", "rules": [
        ("%AppData%\\Docker\\log", ["*.log"], True, False),
        ("%LocalAppData%\\Docker\\log", ["*.log"], True, False),
    ]},
    {"name": "Signal", "icon": "🔒", "rules": [
        ("%AppData%\\Signal\\Cache", [], True, True),
        ("%AppData%\\Signal\\logs", ["*.log"], True, False),
    ]},
    {"name": "Postman", "icon": "📮", "rules": [
        ("%AppData%\\Postman\\logs", ["*.log"], True, False),
    ]},
]


def _builtin_sections() -> list:
    """Встроенные приложения в том же формате, что и разделы winapp2.ini."""
    sections = []
    for entry in BUILTIN_APPS:
        section = _new_section(entry["name"])
        section["icon"] = entry.get("icon", "🧩")
        section["source"] = "builtin"
        for path, masks, recurse, remove_self in entry["rules"]:
            section["file_keys"].append({
                "path": path, "masks": list(masks),
                "recurse": recurse, "remove_self": remove_self,
            })
        sections.append(section)
    return sections


# =============================================================================
# 5. ОПРЕДЕЛЕНИЕ «УСТАНОВЛЕНО ЛИ»
# =============================================================================

def _reg_exists(text: str) -> bool:
    """Проверяет, существует ли ветка реестра из Detect=. Только чтение."""
    try:
        import winreg
    except ImportError:  # pragma: no cover - не Windows
        return False
    raw = (text or "").strip()
    if not raw:
        return False
    raw = raw.split("|", 1)[0]
    root_name, _, tail = raw.partition("\\")
    root_id = _REG_ROOTS.get(root_name.strip().lower())
    if root_id is None:
        return False
    try:
        hive = getattr(winreg, root_id)
        with winreg.OpenKey(hive, tail, 0, winreg.KEY_READ):
            return True
    except OSError:
        return False


def detect(section: dict, jobs: list, env: dict | None = None) -> bool:
    """
    Определяет, установлено ли приложение.

    Достаточно любого признака: найден каталог из правил, существует файл
    из DetectFile или ветка из Detect. Ложное «не найдено» не опасно —
    приложение просто не попадёт в список по умолчанию.
    """
    if jobs:
        return True
    table = env if env is not None else env_map()
    for item in section.get("detect_files") or []:
        path = expand_vars(item, table)
        if not path:
            continue
        # Как и в build_jobs: опасные пути отсекаются до обращения к диску.
        if core.path_danger_reason(path):
            continue
        path = core.canonical_path(path)
        if not path or core.path_danger_reason(path):
            continue
        if expand_targets(path):
            return True
    for item in section.get("detect_os") or []:
        if _os_matches(item):
            return True
    for item in section.get("special_detect") or []:
        try:
            if _special_detect(item, table):
                return True
        except Exception:  # noqa: BLE001 - внешние данные — падать нельзя
            continue
    for item in section.get("detect_reg") or []:
        if _reg_exists(item):
            return True
    return False


# =============================================================================
# 6. КАТАЛОГ
# =============================================================================

def _slug(name: str, used: set) -> str:
    """Устойчивый ASCII-ключ категории (он попадает в настройки)."""
    base = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")
    if not base:
        # Это не хеш для защиты, а короткий устойчивый суффикс ключа для имени
        # раздела без латиницы: SHA-256 здесь так же уместен и не выглядит как
        # «слабая криптография» для анализаторов.
        base = "app_" + hashlib.sha256((name or "").encode("utf-8")).hexdigest()[:8]
    base = base[:48]
    candidate = base
    index = 2
    while candidate in used:
        candidate = "{}_{}".format(base, index)
        index += 1
    used.add(candidate)
    return "app:" + candidate


def _app_dir() -> str:
    """Каталог программы: рядом с exe или рядом со скриптом."""
    import sys
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def bundled_rules_path() -> str:
    """Путь к встроенной базе правил ("" — её нет в этой сборке).

    В onefile/onedir PyInstaller данные лежат в sys._MEIPASS (в onedir это
    подпапка _internal), поэтому сначала смотрим туда, затем — рядом с
    исходниками. База только читается: обновление всегда пишется в
    пользовательский каталог и не пытается изменить Program Files.
    """
    import sys
    candidates = []
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        candidates.append(os.path.join(
            meipass, "assets", "rules", BUNDLED_RULES_NAME))
    candidates.append(os.path.join(
        _app_dir(), "assets", "rules", BUNDLED_RULES_NAME))
    for path in candidates:
        if os.path.isfile(path):
            return path
    return ""


# ---------------------------------------------------------------------------
# РАСКЛАДКА ПО РАЗДЕЛАМ: системные категории / приложения
# ---------------------------------------------------------------------------

# Служебные каталоги в корне системного диска: это всегда «система».
_SYSTEM_ROOT_DIRS = (
    "$recycle.bin", "windows.old", "$windows.~", "$winreagent",
    "$sysreset", "recovery", "perflogs", "config.msi",
)


def _system_prefixes(env: dict) -> tuple:
    """Префиксы путей, которые принадлежат самой Windows, а не приложению."""
    windir = (env.get("windir") or "").rstrip("\\").lower()
    drive = (env.get("systemdrive") or "").rstrip("\\").lower()
    programdata = (env.get("programdata") or "").rstrip("\\").lower()
    local = (env.get("localappdata") or "").rstrip("\\").lower()
    prefixes = []
    if windir:
        prefixes.append(windir + "\\")
    if programdata:
        prefixes.append(programdata + "\\microsoft\\")
    if local:
        prefixes.append(local + "\\microsoft\\windows\\")
    if drive:
        prefixes.extend(drive + "\\" + name for name in _SYSTEM_ROOT_DIRS)
    return tuple(prefixes)


# Слова, по которым видно, что правило удаляет личные данные: пароли,
# автозаполнение, закладки, историю. Такие разделы включаются только вручную —
# молча стереть сохранённые пароли при первом «Анализе» нельзя.
_PERSONAL_MARKERS = (
    "credential", "password", "autofill", "bookmark", "history",
    "saved connection", "saved form", "session", "cookie", "login",
    "wallet", "typed", "recent", "search engine preferences",
)

# Названия разделов внешней базы, которые стирают УЧЁТНЫЕ ДАННЫЕ. Такой
# раздел не показывается вовсе (см. is_risky_section): «Saved Usernames &
# Passwords» и «Autofill Data» из winapp2 действительно удаляют пароли и
# автозаполнение, а отменить это нечем.
_CREDENTIAL_SECTION_MARKERS = (
    "password", "passwords", "usernames", "logins", "autofill",
    "saved forms", "saved credentials",
)

# Пути внутри FileKey, которые не должны попадать даже в скачанную базу.
# Дополнительный рубеж к core.is_credential_file(): там проверяется точное
# имя файла, здесь — ещё и явно опасные каталоги/маски из winapp2.ini.
_CREDENTIAL_PATH_MARKERS = (
    "login data", "logins.json", "key3.db", "key4.db", "signons",
    "web data", "local state", "places.sqlite", "cookies.sqlite",
    "formhistory", "session store", "\\passwords", "\\credentials",
    "\\tokens", "\\wallet", "autofill",
)


def _unsafe_file_keys(section: dict) -> bool:
    """Есть ли в разделе FileKey, ведущий в учётные данные/сессии."""
    for rule in section.get("file_keys") or []:
        path = str(rule.get("path") or "").lower().replace("/", "\\")
        if core.is_credential_file(path):
            return True
        if any(marker in path for marker in _CREDENTIAL_PATH_MARKERS):
            return True
    return False


def _split_rule_blocks(text: str) -> tuple[list, list]:
    """Делит базу на преамбулу и блоки ``([Раздел], строки)``.

    Один разбор используется и фильтром скачанной базы, и проверкой пакета,
    и импортом: все три должны видеть одинаковые границы разделов, иначе
    «безопасных 100» в отчёте и 98 в файле — обычное дело.
    """
    preamble, blocks = [], []
    header, body = None, []
    for line in (text or "").splitlines():
        clean = line.strip().lstrip("\ufeff")
        if _SECTION_RE.match(clean):
            if header is not None:
                blocks.append((header, body))
            header, body = line, []
        elif header is None:
            preamble.append(line)
        else:
            body.append(line)
    if header is not None:
        blocks.append((header, body))
    return preamble, blocks


def _block_name(head: str) -> str:
    """Имя раздела из строки-заголовка ("" — если заголовок битый)."""
    match = _SECTION_RE.match((head or "").strip().lstrip("\ufeff"))
    return str(match.group("name")) if match else ""


def _raw_credential_file_key(head: str, body: list) -> bool:
    """Ищет учётные данные во ВСЕХ строках FileKey блока.

    ``parse_ini`` ограничивает раздел 200 правилами, поэтому проверка по
    разобранному разделу не увидела бы FileKey №201. Для очистки он всё
    равно не применяется, но файл правил могут использовать другие
    программы — такой блок не должен попасть в «безопасную» базу целиком.
    """
    for line in [head] + list(body):
        match = _KEY_RE.match(line.strip().lstrip("\ufeff"))
        if not match or match.group("name").lower() != "filekey":
            continue
        rule = parse_file_key(match.group("value").strip())
        if not rule:
            continue
        path = str(rule.get("path") or "").lower().replace("/", "\\")
        if core.is_credential_file(path):
            return True
        if any(marker in path for marker in _CREDENTIAL_PATH_MARKERS):
            return True
    return False


def _block_verdict(head: str, body: list) -> tuple[str, dict | None]:
    """Почему блок нельзя брать в базу. "" — блок безопасен.

    Коды причин нужны для отчёта «что именно отброшено»: пользователь
    видит не безликое число, а «пароли — 12, Warning= — 3».
    """
    chunk = "\n".join([head] + list(body))
    sections, _reg_skipped = parse_ini(chunk)
    if not sections:
        return "empty", None
    section = sections[0]
    if section.get("warning"):
        return "warning", section
    name = (section.get("name") or "").lower()
    if any(marker in name for marker in _CREDENTIAL_SECTION_MARKERS):
        return "credentials", section
    if _unsafe_file_keys(section) or _raw_credential_file_key(head, body):
        return "unsafe_path", section
    return "", section


def filter_safe_rules(text: str) -> tuple[str, dict]:
    """
    Оставляет в скачанной базе ТОЛЬКО безопасные разделы.

    Правило считается безопасным, если оно:
      * разбирается парсером (есть годный FileKey или RegKey);
      * не помечено ``Warning=`` и не содержит в имени пароли/автозаполнение;
      * не содержит FileKey в учётные данные или сессии браузеров.

    Возвращает (текст_базы, статистика). Если отбрасывать нечего, исходный
    текст возвращается КАК ЕСТЬ — чтобы обычная загрузка не меняла базу
    побайтово.
    Все остальные проверки (белый список путей, HKLM только с правами,
    защита паролей в ядре) остаются в силе и после этой фильтрации.
    """
    preamble, blocks = _split_rule_blocks(text)
    kept, dropped = [], []
    for head, body in blocks:
        reason, _section = _block_verdict(head, body)
        if reason:
            dropped.append(_block_name(head))
        else:
            kept.append("\n".join([head] + body))

    stats = {"kept": len(kept), "dropped": len(dropped),
             "dropped_names": dropped[:20]}
    if not dropped:
        return text or "", stats
    parts = list(preamble)
    parts.extend(chunk.rstrip() for chunk in kept)
    return "\n\n".join(parts).rstrip() + "\n", stats


# =============================================================================
# Импорт правил из пакета
# =============================================================================
# Пакет — это zip с одним или несколькими .ini, отдельный .ini либо папка.
# Всё это недоверенный ввод: распаковываем только текст правил, с жёсткими
# пределами по числу файлов и суммарному размеру (zip-bomb), без записи на
# диск до финальной проверки. Небезопасные разделы отбрасываются тем же
# фильтром, что и при скачивании базы.
PACKAGE_MAX_BYTES = 32 * 1024 * 1024
PACKAGE_MAX_INI_FILES = 32
PACKAGE_MAX_MEMBERS = 512
PACKAGE_SUFFIXES = (".ini", ".txt")


class RulesImportError(Exception):
    """Ошибка импорта пакета: код для перевода + подробность для журнала."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def _read_ini_file(path: str) -> str:
    """Читает один .ini с пределом размера и корректной кодировкой."""
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        raise RulesImportError("read", str(exc)) from exc
    if size > MAX_INI_BYTES:
        raise RulesImportError("too_big", path)
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_INI_BYTES + 1)
    except OSError as exc:
        raise RulesImportError("read", str(exc)) from exc
    if len(raw) > MAX_INI_BYTES:
        raise RulesImportError("too_big", path)
    return decode_rules(raw)


def _safe_zip_name(name: str) -> bool:
    """Имя внутри архива без обхода каталогов и абсолютных путей."""
    clean = (name or "").replace("\\", "/")
    if not clean or clean.startswith("/") or clean.startswith("../"):
        return False
    return ".." not in clean.split("/")


def _zip_package_texts(path: str) -> list:
    """Тексты .ini из zip. Архив не распаковывается на диск."""
    import zipfile

    if not zipfile.is_zipfile(path):
        raise RulesImportError("zip", path)
    texts, total = [], 0
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) > PACKAGE_MAX_MEMBERS:
                raise RulesImportError("too_big", path)
            for info in members:
                if info.is_dir() or not _safe_zip_name(info.filename):
                    continue
                if not info.filename.lower().endswith(PACKAGE_SUFFIXES):
                    continue
                # Зашифрованные записи пропускаем: пароль спрашивать негде.
                if info.flag_bits & 0x1:
                    continue
                if info.file_size > MAX_INI_BYTES:
                    continue
                total += info.file_size
                if total > PACKAGE_MAX_BYTES:
                    raise RulesImportError("too_big", path)
                if len(texts) >= PACKAGE_MAX_INI_FILES:
                    break
                with archive.open(info) as handle:
                    raw = handle.read(MAX_INI_BYTES + 1)
                if len(raw) > MAX_INI_BYTES:
                    continue
                texts.append((info.filename, decode_rules(raw)))
    except zipfile.BadZipFile as exc:
        raise RulesImportError("zip", str(exc)) from exc
    return texts


def _dir_package_texts(path: str) -> list:
    """Тексты .ini из папки: не глубже двух уровней, без служебных каталогов."""
    texts = []
    root_path = os.path.abspath(path)
    for root, dirs, files in os.walk(root_path):
        depth = os.path.relpath(root, root_path).count(os.sep)
        if depth >= 2:
            dirs[:] = []
        dirs[:] = [d for d in dirs
                   if not d.startswith(".") and d.lower() != "__macosx"]
        for name in sorted(files):
            if not name.lower().endswith(PACKAGE_SUFFIXES):
                continue
            if len(texts) >= PACKAGE_MAX_INI_FILES:
                return texts
            full = os.path.join(root, name)
            try:
                texts.append((full, _read_ini_file(full)))
            except RulesImportError:
                continue
    return texts


def _package_texts(source: str) -> list:
    """Все тексты правил из источника: zip, .ini/.txt или папка."""
    src = os.path.abspath(str(source or ""))
    if os.path.isdir(src):
        texts = _dir_package_texts(src)
    elif os.path.isfile(src):
        lower = src.lower()
        if lower.endswith(".zip"):
            texts = _zip_package_texts(src)
        elif lower.endswith(PACKAGE_SUFFIXES):
            texts = [(src, _read_ini_file(src))]
        else:
            raise RulesImportError("unsupported", src)
    else:
        raise RulesImportError("missing", src)
    if not texts:
        raise RulesImportError("empty", src)
    return texts


def inspect_rules(text: str) -> dict:
    """Отчёт по одной базе: сколько разделов безопасны и почему остальные нет.

    Ничего не пишет и не меняет — это «поиск безопасных правил» до импорта.
    """
    _preamble, blocks = _split_rule_blocks(text)
    reasons = {"empty": 0, "warning": 0, "credentials": 0, "unsafe_path": 0}
    safe_names, dropped = [], []
    for head, body in blocks:
        name = _block_name(head)
        reason, _section = _block_verdict(head, body)
        if reason:
            reasons[reason] += 1
            dropped.append((name, reason))
        else:
            safe_names.append(name)
    return {"sections": len(blocks), "safe": len(safe_names),
            "dropped": len(dropped), "reasons": reasons,
            "safe_names": safe_names, "dropped_names": dropped}


def search_safe_rules(source: str) -> dict:
    """Ищет безопасные разделы в пакете, ничего не записывая.

    Возвращает сводку по всем .ini пакета: разделы, безопасные, отброшенные
    с причинами. GUI показывает её перед импортом — пользователь видит,
    что именно попадёт в базу, а что отброшено и почему.
    """
    texts = _package_texts(source)
    total = {"sections": 0, "safe": 0, "dropped": 0}
    reasons = {"empty": 0, "warning": 0, "credentials": 0, "unsafe_path": 0}
    safe_names, dropped_names, sources = [], [], []
    for origin, text in texts:
        info = inspect_rules(text)
        if not info["sections"]:
            continue
        sources.append({"source": origin, "sections": info["sections"],
                        "safe": info["safe"], "dropped": info["dropped"]})
        for key in total:
            total[key] += int(info[key])
        for key in reasons:
            reasons[key] += int(info["reasons"].get(key) or 0)
        safe_names.extend(info["safe_names"])
        dropped_names.extend(info["dropped_names"])
    if not sources:
        raise RulesImportError("bad_file", str(source))
    return {"files": len(sources), "sources": sources,
            "sections": total["sections"], "safe": total["safe"],
            "dropped": total["dropped"], "reasons": reasons,
            "safe_names": safe_names[:50],
            "dropped_names": dropped_names[:50]}


def _norm_root(path: str) -> str:
    """Нормализованный абсолютный путь для сравнения каталогов."""
    return os.path.normcase(os.path.abspath(path))


def _rules_write_roots() -> tuple:
    """Каталоги, куда Swept вправе записывать базы правил.

    Пути берутся из пользовательских настроек (Apps.IniPath / Apps.RulesDir
    в HKCU или settings.json), а писать по ним может процесс с правами
    администратора. Поэтому цель записи обязана лежать в одном из мест,
    которые и так контролирует пользователь или сама программа:

    * профильные папки Swept (LOCALAPPDATA / APPDATA) — и точный путь
      самой библиотеки правил (в портативной сборке это winapp2.ini рядом
      с exe, но не произвольные файлы в подкаталогах);
    * профиль текущего пользователя (туда непривилегированный процесс этого
      же пользователя и так может писать);
    * TEMP/TMP (проверка обновлений пишет временный файл).

    Системные каталоги (Windows, Program Files, ProgramData, чужие профили,
    корень диска) в список не входят: подмена настройки не должна давать
    привилегированной записи в них.
    """
    roots = []
    for var in ("LOCALAPPDATA", "APPDATA"):
        root = os.environ.get(var)
        if root:
            roots.append(os.path.join(root, "Swept"))
    profile = os.environ.get("USERPROFILE")
    if profile:
        roots.append(profile)
    for var in ("TEMP", "TMP"):
        root = os.environ.get(var)
        if root:
            roots.append(root)
    try:
        roots.append(tempfile.gettempdir())
    except Exception:  # noqa: BLE001 - временный каталог недоступен
        pass
    result = []
    for root in roots:
        if not root or not isinstance(root, str) or not os.path.isabs(root):
            continue
        normalised = _norm_root(root)
        if normalised not in result:
            result.append(normalised)
    return tuple(result)


def _rules_target_allowed(path: str) -> bool:
    """Можно ли привилегированному процессу писать правила по этому пути."""
    if not isinstance(path, str) or not path or "\x00" in path:
        return False
    if path.startswith("\\\\?\\") or path.startswith("\\\\.\\"):
        return False
    try:
        abspath = os.path.abspath(path)
    except (OSError, ValueError):
        return False
    if core.path_danger_reason(abspath):
        return False
    if safeio.is_reparse(abspath):
        return False
    parent = os.path.dirname(abspath) or "."
    if safeio.is_reparse(parent):
        return False
    target = os.path.normcase(abspath)
    # Сама библиотека правил разрешена всегда (в портативной сборке она
    # лежит рядом с exe, в каталоге, куда пишет и сам пользователь).
    try:
        if target == os.path.normcase(os.path.abspath(library_path())):
            return True
    except Exception:  # noqa: BLE001 - настройки недоступны
        pass
    for root in _rules_write_roots():
        if target == root or target.startswith(root + os.sep):
            return True
    return False


def import_target() -> str:
    """Куда добавлять импортированные правила.

    Порядок: явно выбранный пользователем файл → уже существующая
    библиотека → рабочая база. Файл рядом с exe не перезаписываем: в
    установленной программе это каталог Program Files.

    Путь из Apps.IniPath (HKCU) принимается, только если он проходит
    _rules_target_allowed(): подменённая настройка не должна заставлять
    привилегированный процесс перезаписывать чужой файл.
    """
    import cleaner_settings

    configured = cleaner_settings.get_apps_ini_path() or ""
    if (configured and os.path.isfile(configured)
            and _rules_target_allowed(configured)):
        return configured
    library = library_path()
    if os.path.isfile(library):
        return library
    active = active_rules_path()
    if active and _rules_target_allowed(active):
        # Чужой файл в Program Files (например, база CCleaner) не трогаем:
        # установленная программа может быть доступна только для чтения,
        # а изменение чужих файлов — не наше дело.
        return active
    return library


_IMPORT_HEADER = (
    "; Swept — imported rule library\n"
    "; Safe sections only: Warning=, credentials and browser secrets "
    "were removed.\n"
    "; Source: {source}\n"
)


def _comment_safe(text: str) -> str:
    """Однострочный текст для комментария: без переводов строк и мусора.

    Имя файла приходит снаружи. Перевод строки в нём превратил бы
    комментарий в новую секцию правил — этого допускать нельзя.
    """
    clean = re.sub(r"[\x00-\x1f\x7f]+", " ", str(text or ""))
    return clean.strip()[:120] or "package"


def import_rules(source: str, dest: str | None = None,
                 merge: bool = True) -> dict:
    """Добавляет безопасные правила из пакета в действующую базу.

    * ``source`` — zip, .ini/.txt или папка;
    * ``dest`` — целевой файл (по умолчанию ``import_target()``);
    * ``merge`` — добавлять к существующим (True) или заменить (False).

    Дубликаты по имени раздела не добавляются: повторный импорт того же
    пакета ничего не меняет. Небезопасные разделы отбрасываются до записи,
    файл пишется через ``.part`` и переименовывается атомарно.
    """
    texts = _package_texts(source)
    target = dest or import_target()
    # Запись идёт из привилегированного процесса, а цель может прийти из
    # пользовательской настройки или аргумента: только разрешённые каталоги.
    if not _rules_target_allowed(target):
        raise RulesImportError(
            "write", "target path is outside allowed locations: " + str(target))
    existing_text = ""
    # При merge=False база заменяется целиком: старые разделы не читаем,
    # иначе они останутся в файле и «замена» ничего не заменит.
    if merge and os.path.isfile(target):
        existing_text = read_ini(target)

    preamble, blocks = _split_rule_blocks(existing_text)
    existing_names = {_block_name(head).casefold()
                      for head, _body in blocks if _block_name(head)}

    added, added_names, dropped_names = [], [], []
    skipped_existing = 0
    for _origin, text in texts:
        _pre, blocks_in = _split_rule_blocks(text)
        for head, body in blocks_in:
            name = _block_name(head)
            reason, _section = _block_verdict(head, body)
            if reason:
                dropped_names.append((name, reason))
                continue
            key = name.casefold()
            if key in existing_names:
                skipped_existing += 1
                continue
            existing_names.add(key)
            added.append("\n".join([head] + body).rstrip())
            added_names.append(name)

    result = {"path": target, "added": len(added),
              "added_names": added_names[:50],
              "skipped_existing": skipped_existing,
              "dropped": len(dropped_names),
              "dropped_names": dropped_names[:50],
              "changed": bool(added)}
    if not added:
        return result

    parts = []
    if existing_text.strip():
        parts.append(existing_text.rstrip())
    else:
        parts.append(_IMPORT_HEADER.format(
            source=_comment_safe(os.path.basename(str(source)))))
    parts.extend(added)
    content = "\n\n".join(parts).rstrip() + "\n"

    try:
        os.makedirs(os.path.dirname(os.path.abspath(target)) or ".", exist_ok=True)
    except OSError as exc:
        raise RulesImportError("write", str(exc)) from exc
    try:
        with safeio.atomic_writer(target, encoding="utf-8", newline="\n") as handle:
            handle.write(content)
    except OSError as exc:
        raise RulesImportError("write", str(exc)) from exc

    _record_rules_metadata(target)
    reset_cache()
    # Если своего файла ещё не было, запоминаем созданный: иначе следующий
    # запуск мог бы взять другую базу из стандартных мест. Встроенную базу
    # при этом отключаем — иначе импорт остался бы в файле, который не читается.
    try:
        import cleaner_settings
        cleaner_settings.set_use_bundled(False)
        current = cleaner_settings.get_apps_ini_path() or ""
        if not current or not os.path.isfile(current):
            cleaner_settings.set_apps_ini_path(target)
    except Exception:  # noqa: BLE001 - настройки не должны ломать импорт
        pass
    return result


def is_personal(section: dict) -> bool:
    """Удаляет ли раздел личные данные (пароли, закладки, историю)."""
    name = (section.get("name") or "").lower()
    return any(marker in name for marker in _PERSONAL_MARKERS)


# Признаки «можно смело отметить галочкой с первого запуска». Это НЕ ослабление
# фильтров: раздел уже прошёл path_danger_reason/registry.allowed/build_jobs.
# Браузерные разделы не отмечаются даже с словом Caches — там встречаются
# Local State/Autofill/Wallet. Реестр отмечается только для MRU/телеметрии
# и только с обязательным .reg-бэкапом (политика пользователя).
_SAFE_DEFAULT_NAMES = (
    "cache", "temporary files", "temp", "logs", "error reporting",
    "crash dump",
)
_SAFE_DEFAULT_PATHS = (
    "\\temp", "cache", "\\logs", "log\\", "\\crashdump", "\\dumps",
    "telemetry", "crash", "\\ac\\", "\\localcache", "localstate\\",
    "\\inet",
)
# Пути, куда галочка по умолчанию не ставится никогда.
#
# Кроме системных каталогов здесь перечислены ХРАНИЛИЩА УЧЁТНЫХ ДАННЫХ
# браузеров и менеджеров паролей. Причина: имя раздела приходит из чужого
# файла правил, и раздел с названием «Cache» мог указывать на
# ``...\User Data\Default\Login Data`` — тогда галочка стояла бы с первого
# запуска, и обычное нажатие «Очистить» удаляло бы сохранённые пароли и
# cookie, не показав пользователю путь. Проверка только сужает набор
# автоматически отмеченных разделов и ничего не разрешает.
_UNSAFE_DEFAULT_PATHS = (
    "\\system32\\", "\\winsxs\\", "\\serviceprofiles\\",
    "\\users\\public", "\\recent", "\\desktop", "\\documents",
    "\\downloads", "\\vault", "psreadline", "\\settings\\", "\\session",
    # учётные данные и сессии браузеров / менеджеров паролей
    "login data", "logins.json", "key3.db", "key4.db", "signons",
    "cookies", "web data", "places.sqlite", "bookmarks", "favorites",
    "session store", "sessions\\", "\\wallet", "autofill", "\\passwords",
    "\\credentials", "\\tokens", "local state", "secure preferences",
    "\\preferences", "\\login.db", "\\cookies.sqlite", "\\formhistory",
)
_UNSAFE_DEFAULT_NAMES = _PERSONAL_MARKERS + (
    "backup", "unsaved", "browser", "edge", "firefox", "chrome",
    "chromium", "opera", "safari", "brave", "vivaldi", "thunderbird",
    "sync", "permission", "privacy", "security", "keylogger", "download",
    "history", "settings", "recent", "taskbar", "session",
)
# Реестровые значения, которые можно чистить по умолчанию: списки недавно
# открытых файлов, MRU, счётчики телеметрии и кэш. Пароли/настройки сюда
# не попадают — их имена отсекаются _PERSONAL_MARKERS и этим списком.
_SAFE_DEFAULT_REG = (
    "mru", "recent", "telemetry", "blbeacon", "cache",
    "last open", "lastopen", "usage", "viewed", "visited",
)


def is_safe_default(section: dict, jobs: list, reg_rules: list,
                    env: dict | None = None) -> bool:
    """Можно ли включить внешний раздел галочкой по умолчанию.

    Отбор консервативный, но не предельно жёсткий: файловые правила — это
    кэш/логи/temp в данных приложений; реестровые — только MRU/телеметрия
    (все прошли registry.allowed и получают .reg-бэкап). Браузеры, личные
    данные, System32/WinSxS и настройки приложений не отмечаются.
    """
    if not isinstance(section, dict) or section.get("warning"):
        return False
    if is_personal(section) or (not jobs and not reg_rules):
        return False
    name = (section.get("name") or "").lower()
    if any(marker in name for marker in _UNSAFE_DEFAULT_NAMES):
        return False
    table = env if env is not None else env_map()

    # Реестровая часть: ВСЕ правила раздела должны быть «мусорными»,
    # а не смешанными с настройками/учётными данными.
    for rule in reg_rules:
        target = "{} {}".format(rule.get("path") or "",
                                rule.get("value") or "").lower()
        if not any(marker in target for marker in _SAFE_DEFAULT_REG):
            return False

    if not jobs:
        return bool(reg_rules)

    roots = tuple(
        (table.get(key) or "").rstrip("\\").lower()
        for key in ("localappdata", "appdata", "programdata", "temp")
        if table.get(key)
    )
    paths = []
    for job in jobs:
        path = expand_vars(job.get("path", ""), table).lower()
        if any(marker in path for marker in _UNSAFE_DEFAULT_PATHS):
            return False
        if not any(path.startswith(root) for root in roots):
            return False
        paths.append(path)

    # Имя явно говорит «кэш/лог/temp» — достаточно его. Иначе хотя бы одно
    # задание должно лежать в кэше/логе/telemetry, а остальные — в данных
    # приложения и без запрещённых сегментов (проверено выше).
    if any(marker in name for marker in _SAFE_DEFAULT_NAMES):
        return True
    return any(any(marker in path for marker in _SAFE_DEFAULT_PATHS)
               for path in paths)


def section_scope(section: dict, env: dict | None = None) -> str:
    """
    Куда отнести раздел библиотеки: «system» или «apps».

    Системным считаем раздел, у которого все пути лежат в местах Windows,
    либо раздел самой Windows по имени («Windows Update», «Windows Logs»).
    Это только раскладка по разделам интерфейса — правила и проверки
    безопасности для обеих групп одинаковые.
    """
    name = (section.get("name") or "").strip().lower()
    if name.startswith("windows "):
        return "system"

    table = env if env is not None else env_map()
    prefixes = _system_prefixes(table)
    if not prefixes:
        return "apps"

    paths = []
    for rule in section.get("file_keys") or []:
        path = expand_vars(rule.get("path", ""), table)
        if path:
            paths.append(path)
    for item in section.get("detect_files") or []:
        path = expand_vars(item, table)
        if path:
            paths.append(path)
    if not paths:
        return "apps"

    for path in paths:
        if not path.replace("/", "\\").lower().startswith(prefixes):
            return "apps"
    return "system"


def default_ini_paths(include_bundled: bool = True) -> list:
    """
    Где искать winapp2.ini, если пользователь не указал файл явно.

    Порядок — от «рядом с программой» (портативная сборка) к общим местам:
    так файл, положенный рядом с exe, всегда главнее случайного в системе.
    Встроенная база идёт после пользовательских копий: обновление всегда
    побеждает её, а не наоборот.
    """
    paths = [os.path.join(_app_dir(), WINAPP2_NAME)]
    for var in ("LOCALAPPDATA", "APPDATA", "ProgramData"):
        root = os.environ.get(var)
        if root:
            paths.append(os.path.join(root, "Swept", WINAPP2_NAME))
    if include_bundled:
        bundled = bundled_rules_path()
        if bundled:
            paths.append(bundled)
    for var in ("ProgramFiles", "ProgramFiles(x86)"):
        root = os.environ.get(var)
        if root:
            paths.append(os.path.join(root, "CCleaner", WINAPP2_NAME))
    return paths


# Откуда берётся база правил, если её нет на машине. Файл ведёт сообщество
# (github.com/MoscaDotTo/Winapp2) и распространяется по CC BY-SA 4.0:
# атрибуция и share-alike. В сборку он не входит, чтобы не переносить эти
# условия на MIT-проект; файл как есть скачивает сам пользователь по кнопке.
RULES_URL = ("https://raw.githubusercontent.com/MoscaDotTo/Winapp2/"
             "master/Winapp2.ini")
RULES_HOST = "raw.githubusercontent.com"
# Узлы, откуда разрешено обновлять базу: штатный «raw» и github.com для
# собственного файла правил пользователя. Оба — только https и без userinfo.
RULES_URL_HOSTS = (RULES_HOST, "github.com")
# Потолок на скачивание: файл весит около 2 МБ, но он чужой и может
# оказаться чем угодно — больше лимита не читаем вовсе.
RULES_MAX_BYTES = 12 * 1024 * 1024


class RulesDownloadError(Exception):
    """Ошибка загрузки базы: машинный код для локализации + подробность в журнал."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


# Ключи правил, по которым отличим ini от HTML-страницы или чужого файла.
_RULE_LINE_RE = re.compile(
    r"^(?:FileKey|RegKey|ExcludeKey|DetectFile|Detect)\d*\s*=", re.I)


def looks_like_rules(text: str) -> bool:
    """
    Похоже ли содержимое на базу правил winapp2/CCleaner.

    Настоящий Winapp2.ini начинается с длинного комментария о лицензии и
    вообще не содержит секции [Winapp2] — прежняя проверка на этот маркер в
    первых 4 КБ отбраковывала корректный файл. Поэтому смотрим на структуру:
    несколько заголовков [Раздел] и хотя бы одна строка правила.
    """
    if not text or len(text) < 200:
        return False
    head = text[:2048].lower()
    if "<html" in head or "<!doctype" in head or "404: not found" in head:
        return False
    sections = 0
    rules = 0
    for line in text.splitlines():
        if _SECTION_RE.match(line):
            sections += 1
        elif _RULE_LINE_RE.match(line):
            rules += 1
        if sections >= 10 and rules:
            return True
    return sections >= 3 and bool(rules)


_VERSION_RE = re.compile(r"^\s*;\s*Version\s*:\s*(.+?)\s*$", re.I | re.M)


def parse_rules_version(text: str) -> str:
    """Версия из строки ``; Version:`` шапки winapp2.ini ("" — нет строки)."""
    match = _VERSION_RE.search((text or "")[:16384])
    return match.group(1).strip() if match else ""


def _peek_rules_version(path: str) -> str:
    """Версия из шапки файла без чтения всей базы (первые 16 КБ)."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(16384)
    except OSError:
        return ""
    return parse_rules_version(decode_rules(raw))


def _version_key(text: str) -> int:
    """Числовой ключ версии вида 260915 ("" и мусор — 0)."""
    digits = re.sub(r"\D", "", str(text or ""))
    return int(digits) if digits else 0


def _prefer_fresh(candidate: str, bundled: str) -> str:
    """Выбирает более свежую базу: старая копия не должна прятать встроенную.

    Пользовательский файл без строки версии считается своим и остаётся:
    так ручные наборы правил не перекрываются встроенной базой.
    """
    if not candidate or not bundled or candidate == bundled:
        return candidate
    user_key = _version_key(_peek_rules_version(candidate))
    bundled_key = _version_key(_peek_rules_version(bundled))
    if user_key and bundled_key and bundled_key >= user_key:
        return bundled
    return candidate


def active_rules_path() -> str:
    """Путь к реально используемой базе ("" — базы нет).

    Приоритет: явно выбранный файл → скачанная/обновлённая копия в профиле
    → встроенная база. Настройка Apps.UseBundled позволяет принудительно
    вернуться к встроенной или, наоборот, запретить её.

    Если автоматически найденная копия старше встроенной, побеждает
    встроенная: после обновления программы старая база не должна оставаться
    действующей только потому, что когда-то была скачана.
    """
    import cleaner_settings
    try:
        forced = cleaner_settings.get_use_bundled()
    except Exception:  # noqa: BLE001 - настройки не должны ломать чтение
        forced = None
    bundled = bundled_rules_path()
    if forced is True and bundled:
        return bundled
    configured = cleaner_settings.get_apps_ini_path() or ""
    if configured and os.path.isfile(configured):
        if forced is None:
            return _prefer_fresh(configured, bundled)
        return configured
    for candidate in default_ini_paths(include_bundled=forced is not False):
        if candidate and os.path.isfile(candidate):
            if forced is None:
                return _prefer_fresh(candidate, bundled)
            return candidate
    return ""


def use_bundled_rules() -> bool:
    """Переключает работу на встроенную базу (обновления перестают мешать).

    Файл встроенной базы не копируется и не изменяется: он только читается.
    Пользовательская копия остаётся на диске — её можно вернуть, обновив
    правила или выбрав файл вручную.
    """
    import cleaner_settings
    if not bundled_rules_path():
        raise RulesImportError("bundled_missing")
    cleaner_settings.set_use_bundled(True)
    cleaner_settings.set_apps_ini_path("")
    reset_cache()
    return True


def rules_version() -> str:
    """Версия текущей базы, прочитанная из её шапки."""
    path = active_rules_path()
    return parse_rules_version(read_ini(path)) if path else ""


def _record_rules_metadata(path: str) -> None:
    """Запоминаем версию и дату только после РЕАЛЬНОЙ замены файла."""
    version = parse_rules_version(read_ini(path))
    try:
        import cleaner_settings
        cleaner_settings.set_rules_version(version)
        cleaner_settings.set_rules_updated(
            datetime.datetime.now().isoformat(timespec="seconds"))
    except Exception:  # noqa: BLE001 - настройки не должны ломать загрузку
        pass


def check_rules_update(folder: str | None = None) -> dict:
    """Фоновая проверка: скачивает базу во ВРЕМЕННЫЙ файл, ничего не заменяя.

    Возвращает {"current", "available", "update", "bytes"}.     Временный файл удаляется в любом случае; метаданные настроек НЕ
    трогаются — это только предпросмотр, пользователь решает, обновлять ли.
    """
    import tempfile
    # Временный файл — в системном temp (или в явно указанном каталоге),
    # никогда не в рабочей папке базы: проверка не должна оставлять следов
    # рядом с действующими правилами.
    descriptor, temp_path = tempfile.mkstemp(
        prefix="winapp2-check-", suffix=".ini", dir=folder)
    os.close(descriptor)
    try:
        info = download_rules(dest=temp_path, record=False)
        available = parse_rules_version(read_ini(temp_path))
        current = rules_version()
        return {"current": current, "available": available,
                "update": bool(available) and available != current,
                "bytes": int(info.get("bytes") or 0),
                "dropped": int(info.get("dropped") or 0)}
    finally:
        try:
            os.remove(temp_path)
        except OSError:
            pass


def library_path() -> str:
    """
    Куда класть скачанную библиотеку.

    Портативная сборка держит её рядом с собой, обычная — в папке
    %LOCALAPPDATA%/Swept, то есть в том же месте, где её ищет
    default_ini_paths(). Так скачанный файл сразу становится рабочим.
    """
    try:
        import cleaner_settings
        portable = cleaner_settings.is_portable()
    except Exception:  # pragma: no cover - настройки недоступны
        portable = False
    if portable:
        return os.path.join(_app_dir(), WINAPP2_NAME)
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(root, "Swept", WINAPP2_NAME)


def rules_url() -> str:
    """
    Адрес, откуда обновляется база правил.

    По умолчанию — база сообщества (RULES_URL). Пользователь может задать
    свой https-адрес в настройках: например, ссылку на собственный
    winapp2.ini в личном GitHub-репозитории. Адрес проходит ту же проверку,
    что и штатный: https, без userinfo, без нестандартного порта и только
    с узла из whitelist. Недопустимый адрес молча заменяется штатным —
    настройка не должна стать путём к произвольному серверу.
    """
    import cleaner_settings
    import urllib.parse

    custom = cleaner_settings.get_rules_url()
    if not custom:
        return RULES_URL
    try:
        parts = urllib.parse.urlparse(custom)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return RULES_URL
    if parts.scheme != "https" or host not in RULES_URL_HOSTS:
        return RULES_URL
    if parts.username is not None or parts.password is not None:
        return RULES_URL
    if port not in (None, 443):
        return RULES_URL
    return custom


def download_rules(dest: str | None = None, on_progress=None,
                   record: bool = True, safe_only: bool = True) -> dict:
    """
    Скачивает winapp2.ini и кладёт по месту.

    По умолчанию в файл попадают ТОЛЬКО безопасные разделы: ``Warning=``,
    пароли/автозаполнение и FileKey в учётные данные отсекаются фильтром
    ``filter_safe_rules`` ещё до записи. Это же касается ручной и автообновы —
    небезопасные правила не должны прийти на компьютер даже в виде файла.

    Возвращает {"path": str, "bytes": int, "dropped": int}. При любой проблеме
    бросает RulesDownloadError с кодом: GUI показывает перевод, а подробность
    (текст исключения сети) уходит в журнал.

    Файл пишется во временный «.part» и переименовывается только после
    проверки структуры: недокачанный файл или HTML-страница не должны
    стать действующими правилами очистки.
    """
    import urllib.parse
    import urllib.request

    target = dest or library_path()
    source = rules_url()
    parsed = urllib.parse.urlparse(source)
    if parsed.scheme != "https" or parsed.hostname not in RULES_URL_HOSTS:
        raise RulesDownloadError("url")
    # Куда пишем: library_path() или путь из пользовательской настройки
    # Apps.RulesDir. Проверяем до выхода в сеть и до создания файлов.
    if not _rules_target_allowed(target):
        raise RulesDownloadError(
            "write", "target path is outside allowed locations: " + str(target))
    try:
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    except OSError as exc:
        raise RulesDownloadError("write", str(exc)) from exc
    # Имя временного файла даёт mkstemp: O_EXCL и непредсказуемый суффикс.
    # Раньше это был фиксированный "<база>.part", и заранее подложенная ссылка
    # с таким именем увела бы загрузку (а пишет её процесс с правами админа)
    # в чужой файл.
    try:
        fd, temp = tempfile.mkstemp(
            dir=os.path.dirname(os.path.abspath(target)) or ".",
            prefix=".rules-", suffix=".part")
        os.close(fd)
    except OSError as exc:
        raise RulesDownloadError("write", str(exc)) from exc
    request = urllib.request.Request(  # noqa: S310 - схема и узел проверены выше
        source, headers={"User-Agent": "Swept", "Accept": "text/plain"})
    written = 0
    digest = hashlib.sha256()
    try:
        try:
            # Схема и узел проверены выше (только https и RULES_URL_HOSTS),
            # поэтому file:// и чужие схемы сюда не доходят.
            # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
            with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310  # nosec B310
                # Начальный адрес проверен выше, но редирект мог увести
                # на http:// или на другой узел. Тогда базу правил, которая
                # управляет удалением файлов, нельзя считать доверенной —
                # точно так же, как в загрузчике обновлений проверяется
                # response.geturl().
                final_url = getattr(response, "geturl", lambda: source)() or source
                final = urllib.parse.urlparse(final_url)
                if (final.scheme != "https"
                        or final.hostname not in RULES_URL_HOSTS):
                    raise RulesDownloadError("url")
                total = int(response.headers.get("Content-Length") or 0)
                with open(temp, "wb") as handle:
                    while True:
                        chunk = response.read(65536)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > RULES_MAX_BYTES:
                            raise RulesDownloadError("size")
                        digest.update(chunk)
                        handle.write(chunk)
                        if on_progress:
                            on_progress(written, total)
        except RulesDownloadError:
            raise
        except Exception as exc:
            raise RulesDownloadError("network", str(exc)) from exc
        if written == 0:
            raise RulesDownloadError("empty")
        # Необязательный пин SHA-256 (Apps.RulesSha256): если пользователь
        # закрепил хеш своего файла правил, скачанное обязано совпасть
        # байт в байт до фильтрации и замены рабочей базы.
        pin = ""
        try:
            import cleaner_settings
            pin = cleaner_settings.get_rules_sha256()
        except Exception:  # noqa: BLE001 - настройки не должны ломать загрузку
            pin = ""
        if pin and digest.hexdigest() != pin:
            raise RulesDownloadError(
                "hash", "sha256 {} != pinned {}".format(digest.hexdigest(), pin))
        # Проверяем структуру, а не мифическую секцию [Winapp2]: её в
        # настоящем файле нет, зато есть тысячи [Раздел] и строк FileKey.
        try:
            with open(temp, "rb") as handle:
                text = decode_rules(handle.read(RULES_MAX_BYTES))
        except OSError as exc:
            raise RulesDownloadError("write", str(exc)) from exc
        if not looks_like_rules(text):
            raise RulesDownloadError("bad_file")
        safety = {"dropped": 0}
        if safe_only:
            text, safety = filter_safe_rules(text)
            # Отфильтрованная база всё ещё должна быть базой, а не пустышкой.
            if not looks_like_rules(text):
                raise RulesDownloadError("bad_file")
            with open(temp, "wb") as handle:
                handle.write(text.encode("utf-8"))
            written = len(text.encode("utf-8"))
        try:
            os.replace(temp, target)
        except OSError as exc:
            raise RulesDownloadError("write", str(exc)) from exc
    except Exception:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise
    if record:
        _record_rules_metadata(target)
        # Обновлённая копия должна стать действующей сразу: иначе при
        # включённой встроенной базе (или старом пути в настройках) новый
        # файл лежал бы на диске, но не использовался.
        try:
            import cleaner_settings
            cleaner_settings.set_apps_ini_path(target)
            cleaner_settings.set_use_bundled(False)
        except Exception:  # noqa: BLE001 - настройки не должны ломать загрузку
            pass
        reset_cache()
    return {"path": target, "bytes": written,
            "dropped": int(safety.get("dropped") or 0)}


def decode_rules(raw: bytes) -> str:
    """Декодирует базу правил: UTF-8 (с BOM и без), UTF-16 LE/BE.

    CCleaner и часть коллекций winapp2.ini распространяются в UTF-16 LE —
    если читать такой файл как UTF-8, в тексте останутся NUL-байты между
    символами, заголовки секций не совпадут и база покажется пустой. BOM
    решает однозначно; без BOM смотрим, в чётных или нечётных позициях
    первого фрагмента лежат нули (у ASCII-символов в UTF-16 второй байт
    нулевой). Порог в 4 нуля не даёт принять за UTF-16 обычный UTF-8 с
    редкими битыми байтами.
    """
    if not raw:
        return ""
    if raw.startswith(codecs.BOM_UTF8):
        return raw[len(codecs.BOM_UTF8):].decode("utf-8", "replace")
    if raw.startswith(codecs.BOM_UTF16_LE):
        return raw[len(codecs.BOM_UTF16_LE):].decode("utf-16-le", "replace")
    if raw.startswith(codecs.BOM_UTF16_BE):
        return raw[len(codecs.BOM_UTF16_BE):].decode("utf-16-be", "replace")
    head = raw[:512]
    even = sum(1 for index in range(0, len(head), 2) if head[index] == 0)
    odd = sum(1 for index in range(1, len(head), 2) if head[index] == 0)
    if odd >= 4 and odd > even:
        return raw.decode("utf-16-le", "replace")
    if even >= 4 and even > odd:
        return raw.decode("utf-16-be", "replace")
    return raw.decode("utf-8", "replace")


def read_ini(path: str) -> str:
    """Читает файл правил. Ошибки чтения — пустая строка, а не исключение."""
    try:
        # Лимит совпадает с RULES_MAX_BYTES из download_rules: файл, прошедший
        # загрузку, не должен молча отбрасываться здесь из-за меньшего потолка.
        if os.path.getsize(path) > RULES_MAX_BYTES:
            return ""
        with open(path, "rb") as handle:
            return decode_rules(handle.read(RULES_MAX_BYTES))
    except (OSError, ValueError):
        return ""


def _file_stamp(path: str) -> tuple:
    """Отпечаток файла для кеша каталога: (время изменения, размер)."""
    try:
        info = os.stat(path)
        return (info.st_mtime_ns, info.st_size)
    except OSError:
        return (0, 0)


# Кеш каталога: разбор полного winapp2.ini занимает около секунды, а панель
# строится заново при каждой смене языка. Ключ — путь и отпечаток файла,
# поэтому изменённый файл подхватывается сам.
_CACHE = {"key": None, "value": None}


def reset_cache() -> None:
    """Сбрасывает кеш каталога (нужно тестам и кнопке «Обновить список»)."""
    _CACHE["key"], _CACHE["value"] = None, None


def load_catalog(ini_path: str | None = None, refresh: bool = False) -> dict:
    """
    Собирает каталог приложений: встроенные правила + разделы winapp2.ini.

    ini_path=None  — путь берётся из настроек, иначе ищется в стандартных местах;
    ini_path=""    — файл правил не использовать вовсе (нужно тестам);
    refresh=True   — перечитать файл, не заглядывая в кеш.

    Результат кешируется по пути и времени изменения файла: полный winapp2.ini
    (несколько тысяч разделов) разбирается около секунды, а панель строится
    заново при каждой смене языка.

    Возвращает словарь:
        {"apps": [...], "ini_path": str, "sections": int,
         "skipped": int, "reg_skipped": int}
    """
    source = ""
    if ini_path is None:
        # Нет явного пути: действующая база — тот же выбор, что показывает
        # панель правил (явный файл, скачанная копия или встроенная база).
        source = active_rules_path()
    elif ini_path:
        # Явный непустой путь: используем его напрямую, без поиска.
        if os.path.isfile(ini_path):
            source = ini_path
    # ini_path == "" — явный контракт «правил нет вовсе» (нужен тестам):
    # source остаётся пустым, parse_ini не вызывается и каталог пуст по библиотеке.

    # Ключ кэша — путь к базе и её mtime/size. Звёздочка больше не влияет
    # на фильтрацию, поэтому отдельный флаг в подписи не нужен.
    signature = (source,) + _file_stamp(source)
    if not refresh and _CACHE["key"] == signature and _CACHE["value"] is not None:
        return _CACHE["value"]

    sections, reg_skipped, rules_version = [], 0, ""
    if source:
        # Текст читается один раз: из него же берётся версия базы, чтобы
        # подпись источника не открывала 1,6 МБ файла повторно.
        raw_text = read_ini(source)
        sections, reg_skipped = parse_ini(raw_text)
        rules_version = parse_rules_version(raw_text)
    # Строгий фильтр внешней базы: отбрасываем только разделы с Warning=
    # (автор базы предупреждает о неожидаемых последствиях). Метка '*'
    # визуальная и правила НЕ отбрасывает; по умолчанию галочки ставятся
    # только на явно безопасные правила (is_safe_default), остальные
    # пользователь включает сам.
    strict_dropped = 0
    if sections:
        kept = []
        for section in sections:
            if is_risky_section(section):
                strict_dropped += 1
                continue
            kept.append(section)
        sections = kept

    env = env_map()
    used_keys = set()
    apps, skipped = [], 0

    for section in _builtin_sections() + sections:
        jobs, dropped = build_jobs(section["file_keys"], section["excludes"], env)
        skipped += dropped
        # Правила реестра фильтруем ДО попадания в категорию: оставляем
        # только те, что защита считает безопасно удаляемыми (профиль
        # пользователя и HKLM вне системных веток). Опасные — ведущие в
        # защищённые ветки, корень настроек Swept, слишком короткие пути —
        # убираем сразу, чтобы не числились «доступными» и не применялись.
        # elevated=True здесь лишь снимает проверку прав администратора
        # (она повторяется в apply), чтобы HKLM не выбрасывался как «опасный»
        # только из-за отсутствия прав в этом сеансе. Сами права при очистке
        # всё равно проверяются заново.
        raw_reg_rules = list(section.get("reg_rules") or [])
        reg_rules = [r for r in raw_reg_rules
                     if registry.allowed(r, elevated=True)[0]]
        builtin = (section.get("source") or "") == "builtin"
        safe_default = builtin or is_safe_default(section, jobs, reg_rules, env)
        apps.append({
            "key": _slug(section["name"], used_keys),
            "name": section["name"],
            "icon": section.get("icon") or "🧩",
            "source": section.get("source") or source or "winapp2",
            "jobs": jobs,
            # В подписи строки показываем ВСЕ применимые правила, включая
            # реестровые. Раньше разделы только с RegKey честно имели 0
            # FileKey и отображались как «0 правил», хотя чистить было что
            # (в базе сообщества таких 347).
            "rules": len(section["file_keys"]) + len(reg_rules),
            "reg_keys": section.get("reg_keys", 0),
            "reg_rules": reg_rules,
            # Опасные записи реестра уже отфильтрованы выше (registry.allowed),
            # поэтому в reg_rules остаются только безопасно удаляемые ключи. Такие
            # категории больше не считаем «опасными»: включаем их по умолчанию
            # наравне с файловыми (пользователь просил «реестр оставь, опасные
            # пункты убери» + включить по умолчанию). Личные папки по-прежнему
            # выключены: за чистку данных пользователя решение не принимаем.
            "dangerous": False,
            # Галочки «по умолчанию» ставим только на явно безопасные
            # кэш/лог/temp-правила; всё остальное остаётся видимым, но
            # пользователь выбирает его сам. Явное `Default=False` из ini
            # имеет приоритет и галочку снимает.
            "safe_default": safe_default,
            # «Всё безопасное» — более широкий набор: любые доступные правила,
            # прошедшие фильтры путей/реестра, кроме личных данных. Это не
            # то же самое, что консервативный набор галочек при первом запуске.
            "safe_all": (bool(jobs) or bool(reg_rules))
                        and not is_personal(section),
            "default": ((bool(jobs) or bool(reg_rules))
                        and safe_default
                        and not (section.get("default_explicit")
                                 and not section.get("default", True))),
            "personal": is_personal(section),
            # detected считается ПРИБЛИЗИТЕЛЬНО (есть правила — значит,
            # вероятно, что-то чистить), а ТОЧНЫЙ detect по ФС/реестру
            # выполняется асинхронно в compute_detected (в воркере), чтобы
            # не вешать интерфейс: синхронный перебор тысяч разделов с
            # реестровыми запросами блокирует главный поток на секунды.
            "detected": bool(jobs) or bool(reg_rules),
            # Временные поля для асинхронного detect (удаляются в compute_detected).
            "_df": section.get("detect_files") or [],
            "_dr": section.get("detect_reg") or [],
            "_dos": section.get("detect_os") or [],
            "_sd": section.get("special_detect") or [],
            # «Доступно» — есть чем чистить: правила прошли проверки и дали
            # задания. Бывает, что приложение найдено (DetectFile), но все его
            # пути ведут в защищённые места — тогда чистить нечего.
            "available": bool(jobs) or bool(reg_rules),
            "scope": section_scope(section, env),
        })

    # Найденные приложения — выше: список открывается тем, что актуально.
    apps.sort(key=lambda app: (not app["detected"], app["name"].lower()))
    catalog = {"apps": apps, "ini_path": source, "sections": len(sections),
               "skipped": skipped, "reg_skipped": reg_skipped,
               "strict_skipped": strict_dropped,
               "rules_version": rules_version,
               "bundled": bool(source) and source == bundled_rules_path(),
               "safe_default": sum(1 for app in apps
                                   if app.get("available") and app.get("default")),
               "safe_all": sum(1 for app in apps
                               if app.get("available") and app.get("safe_all"))}
    _CACHE["key"], _CACHE["value"] = signature, catalog
    return catalog


def get_cached_catalog() -> dict | None:
    """Уже загруженный каталог — без синхронного парсинга/детекта.

    Нужна диалогу настроек, чтобы показать статистику правил, не запуская
    повторный разбор winapp2.ini в главном потоке (это вешало интерфейс).
    """
    return _CACHE.get("value")


def compute_detected(apps: list, env: dict | None = None) -> None:
    """Точно определяет, установлено ли приложение (проверки ФС/реестра).

    Вызывается АСИНХРОННО, в фоновом воркере: раньше detect сидел внутри
    load_catalog и при синхронном вызове перебирал тысячи разделов с
    реестровыми запросами прямо в главном потоке, замораживая интерфейс.

    Мутирует app["detected"] на месте и удаляет временные поля _df/_dr,
    которые load_catalog оставил для этой отложенной проверки. Если есть
    задания (jobs) — приложение сразу считается найденным (как и в detect).
    """
    table = env if env is not None else env_map()
    for app in apps or []:
        dfs = app.pop("_df", None)
        drs = app.pop("_dr", None)
        dos = app.pop("_dos", None)
        special = app.pop("_sd", None)
        if dfs is None and drs is None and dos is None and special is None:
            continue  # уже посчитано ранее (например, кеш без временных полей)
        if app.get("jobs"):
            app["detected"] = True
            continue
        section = {"detect_files": dfs or [], "detect_reg": drs or [],
                   "detect_os": dos or [], "special_detect": special or []}
        try:
            app["detected"] = detect(section, [], table)
        except Exception:
            app["detected"] = False  # внешние данные — падать нельзя

    # load_catalog сортировал список по ПРИБЛИЗИТЕЛЬНОМУ detected (наличие
    # правил). Точная проверка меняет флаг, но порядок оставался прежним:
    # найденные приложения оставались внизу, и при постраничной отрисовке
    # первая страница показывала одни «не найдено». Восстанавливаем порядок
    # здесь, ещё в фоне, до передачи каталога в интерфейс.
    try:
        apps.sort(key=lambda item: (not item.get("detected"),
                                    str(item.get("name") or "").lower()))
    except (AttributeError, TypeError):
        pass  # вызывающий передал неизменяемую последовательность


def register(apps: list) -> int:
    """
    Регистрирует приложения в ядре как динамические категории.

    Возвращает число зарегистрированных. Повторный вызов перерегистрирует
    всё заново (старые ключи "app:" удаляются), поэтому обновление списка
    не оставляет «призрачных» категорий от прошлого файла правил.
    """
    core.clear_dynamic_categories("app:")
    count = 0
    for app in apps or []:
        jobs = list(app.get("jobs") or [])
        reg_rules = list(app.get("reg_rules") or [])
        if not jobs and not reg_rules:
            continue
        category = {"title": app["name"], "group": "apps",
                    "icon": app.get("icon") or "🧩"}
        core.register_dynamic_category(
            app["key"], category, lambda j=jobs: j, reg_rules=reg_rules)
        count += 1
    return count


def jobs_for(key: str) -> list:
    """Задания конкретного приложения (для тестов и отладки)."""
    return list(core.get_jobs(key))
