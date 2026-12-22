#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
r"""
cleaner_optimize.py — МОДУЛЬ БЕЗОПАСНОЙ ОПТИМИЗАЦИИ Windows 10/11.

Назначение
----------
Набор консервативных, безопасных настроек для «чистой» (голой) системы
Windows 10 и Windows 11. Цель — слегка ускорить систему и убрать рекламный
/ телеметрический «шум», НЕ ломая стабильность.

Правила безопасности модуля
---------------------------
    * Никаких удалений системных файлов, драйверов или служб.
    * Только настройки реестра (winreg) и штатные утилиты (powercfg).
    * Каждый пункт запускается в try/except — одна неудача не прерывает
      остальные.
    * Пункты, требующие прав администратора, помечены admin=True; без прав
      они пропускаются с пояснением, а не «падают».
    * Поддерживается ВСЕ версии Windows 10 и 11 (определяется по build-номеру
      из реестра: >= 22000 — Windows 11, иначе — Windows 10).
    * Перед любыми изменениями Swept создаёт точку восстановления системы
      (powershell Checkpoint-Computer), чтобы можно было откатиться штатными
      средствами Windows — «Панель управления -> Восстановление».

Модуль не зависит от GUI и может запускаться как скрипт:
    python cleaner_optimize.py --list
    python cleaner_optimize.py --apply telemetry  (требуются права админа)
"""

from __future__ import annotations

import os
import re
import subprocess
import sys

try:
    import winreg
except ImportError:  # pragma: no cover - не Windows
    winreg = None

import cleaner_i18n as i18n
import cleaner_settings as settings
from cleaner_core import is_admin, system_tool

# Флаг: не показывать чёрное окно консоли (Windows).
CREATE_NO_WINDOW = 0x08000000

# ---------------------------------------------------------------------------
# Работа с реестром
# ---------------------------------------------------------------------------

def admin_required_message() -> str:
    """Сообщение «нужны права администратора» на текущем языке."""
    return i18n.t("opt.admin_required")


def is_admin_required(msg: str) -> bool:
    """
    Проверяет, что сообщение означает «не хватает прав администратора».

    Сравниваем с обоими вариантами (ru/en), чтобы логика не зависела
    от того, на каком языке интерфейса был получен ответ. Сообщение может
    быть составным: _write_many склеивает несколько ошибок через «; »,
    поэтому проверяем каждую часть отдельно.
    """
    if not msg:
        return False
    variants = (i18n.STRINGS["ru"]["opt.admin_required"],
                i18n.STRINGS["en"]["opt.admin_required"])
    for part in str(msg).split(";"):
        if part.strip() in variants:
            return True
    return False


def key_protected_message() -> str:
    """Сообщение «ключ реестра защищён системой» на текущем языке."""
    return i18n.t("opt.key_protected")


def is_key_protected(msg: str) -> bool:
    """
    True, если сообщение означает «ключ реестра защищён системой».

    Это не то же самое, что «нет прав администратора»: на новых сборках
    Windows часть ключей (например, Explorer\\Advanced) принадлежит SYSTEM
    и не даёт записи даже повышенному процессу. Пользователь ничего
    не может с этим сделать, поэтому пункт помечается как недоступный,
    а не как ошибка.
    """
    if not msg:
        return False
    variants = (i18n.STRINGS["ru"]["opt.key_protected"],
                i18n.STRINGS["en"]["opt.key_protected"])
    for part in str(msg).split(";"):
        if part.strip() in variants:
            return True
    return False


def _permission_message() -> str:
    """
    Пояснение при отказе в доступе к ключу реестра.

    Если прав администратора нет — так и говорим (пользователь может
    перезапустить с повышением). Если права есть, значит ключ защищён
    системой, и повышение прав не поможет.
    """
    if is_admin():
        return key_protected_message()
    return admin_required_message()


# Признаки отказа в доступе в выводе штатных утилит (powercfg и т.п.).
# Нужны, чтобы такой отказ считался «пропущено из-за прав», а не ошибкой.
_ACCESS_DENIED_MARKERS = (
    "access is denied",
    "отказано в доступе",
    "requires elevation",
    "требует повышения",
    "elevated permissions",
    "недостаточно прав",
    "administrator privileges",
    "права администратора",
)


def _denied_in_text(text: str) -> bool:
    """True, если в выводе утилиты есть признак отказа в доступе."""
    lowered = (text or "").lower()
    return any(marker in lowered for marker in _ACCESS_DENIED_MARKERS)


# ---------------------------------------------------------------------------
# Журнал снимков: что было до правки
# ---------------------------------------------------------------------------
# Идея простая: перед каждой записью в реестр (и перед вызовом powercfg)
# сохраняем ПРЕЖНЕЕ состояние. Тогда «отменить» — это не догадка о том, какие
# ключи трогал Swept, а точное возвращение значений, которые стояли до него.
#
# Почему не «откат к умолчаниям Windows»: умолчания зависят от сборки,
# редакции и политик, а прежнее значение известно точно. Второе важнее
# аккуратности формулировок — пользователь ждёт свои настройки, а не «как
# было у всех».
#
# Снимок хранится в настройках приложения (реестр HKCU или settings.json
# в портативной сборке) одной JSON-строкой: отдельный файл пришлось бы
# чистить, переносить и объяснять пользователю.
JOURNAL_SETTING = "TweakJournal"
# Прежние два пункта с ИИ объединены в один. Старые снимки всё ещё нужно
# уметь откатывать, поэтому при чтении журнала они переносятся под новый ключ.
_AI_JOURNAL_ALIASES = ("win11_ai_off", "win11_paint_ai")
# Потолок на количество записей: строка в реестре не должна расти бесконечно,
# если человек жмёт «Применить» годами. При переполнении журнал обрезается
# по самым старым пунктам.
JOURNAL_MAX_KEYS = 64

# Значения HKLM, которые программа имеет право вернуть при откате.
#
# Журнал лежит в настройках ПОЛЬЗОВАТЕЛЯ (HKCU или settings.json портативной
# сборки) — то есть в месте, куда может писать любой процесс этого
# пользователя. Раньше откат брал ветку, путь и имя значения прямо из JSON и
# писал их от имени администратора: подделанная запись вида
# {"hive":"HKLM","path":"...\\CurrentVersion\\Run","name":"Evil"} заставляла
# программу с повышенными правами прописать автозапуск — то есть обойти UAC.
# Теперь HKLM-откат ограничен ровно теми значениями, которые пишут сами твики.
# HKCU не ограничивается: запись в свою ветку не даёт прав, которых у
# пользователя нет.
_UNDO_HKLM_TARGETS = frozenset({
    (r"software\policies\microsoft\windows\datacollection", "allowtelemetry"),
    (r"software\policies\microsoft\windows\datacollection", "maxtelemetryallowed"),
    (r"software\microsoft\windows\currentversion\policies\datacollection",
     "allowtelemetry"),
    (r"software\microsoft\windows\windows error reporting", "disabled"),
    # Windows 11 25H2 / 26H2 (build >= 26200)
    # WindowsAI: Recall, Click to Do, агент Параметров
    (r"software\policies\microsoft\windows\windowsai", "disableaidataanalysis"),
    (r"software\policies\microsoft\windows\windowsai", "allowrecallenablement"),
    (r"software\policies\microsoft\windows\windowsai", "disableclicktodo"),
    (r"software\policies\microsoft\windows\windowsai", "disablesettingsagent"),
    # Paint: Cocreator, Generative Fill, Image Creator
    (r"software\microsoft\windows\currentversion\policies\paint",
     "disablecocreator"),
    (r"software\microsoft\windows\currentversion\policies\paint",
     "disablegenerativefill"),
    (r"software\microsoft\windows\currentversion\policies\paint",
     "disableimagecreator"),
    # CloudContent: реклама и рекомендации Microsoft
    (r"software\policies\microsoft\windows\cloudcontent",
     "disablewindowsconsumerfeatures"),
    (r"software\policies\microsoft\windows\cloudcontent",
     "disableconsumeraccountstatecontent"),
    (r"software\policies\microsoft\windows\cloudcontent", "disablesoftlanding"),
    (r"software\policies\microsoft\windows\cloudcontent",
     "disablecloudoptimizedcontent"),
    # Windows Search: поиск без веба, облака, геолокации и подсказок
    (r"software\policies\microsoft\windows\windows search", "disablewebsearch"),
    (r"software\policies\microsoft\windows\windows search",
     "connectedsearchuseweb"),
    (r"software\policies\microsoft\windows\windows search", "allowcloudsearch"),
    (r"software\policies\microsoft\windows\windows search",
     "allowsearchtouselocation"),
    (r"software\policies\microsoft\windows\windows search",
     "enabledynamiccontentinwsb"),
    # Start / виджеты
    (r"software\policies\microsoft\windows\explorer", "hiderecommendedsection"),
    (r"software\policies\microsoft\dsh", "allownewsandinterests"),
    # Delivery Optimization: без P2P-раздачи
    (r"software\policies\microsoft\windows\deliveryoptimization",
     "downloadmode"),
})

# Значения HKCU, которые программа имеет право вернуть при откате.
#
# Список собран из всех вызовов _reg_write(HKEY_CURRENT_USER, ...) в этом
# модуле. HKCU тоже нужно ограничивать: при повышении прав через ввод
# учётных данных другой (административной) учётной записи Swept пишет в её
# ветку HKCU, а подделанная запись вида {"hive":"HKCU","path":"...\Run"}
# прописала бы автозапуск в профиль администратора.
_UNDO_HKCU_TARGETS = frozenset({
    (r"software\microsoft\windows\currentversion\advertisinginfo",
     "enabled"),
    (r"software\microsoft\windows\currentversion\contentdeliverymanager",
     "softlandingenabled"),
    (r"software\microsoft\windows\currentversion\contentdeliverymanager",
     "systempanesuggestionsenabled"),
    (r"software\microsoft\windows\currentversion\contentdeliverymanager",
     "subscribedcontent-338389enabled"),
    (r"software\microsoft\windows\currentversion\contentdeliverymanager",
     "subscribedcontent-310093enabled"),
    (r"software\microsoft\windows\currentversion\contentdeliverymanager",
     "rotatinglockscreenenabled"),
    (r"software\microsoft\windows\currentversion\backgroundaccessapplications",
     "globaluserdisabled"),
    (r"software\microsoft\windows\currentversion\search",
     "backgroundappglobaltoggle"),
    (r"system\gameconfigstore", "gamedvr_enabled"),
    (r"software\microsoft\windows\currentversion\gamedvr",
     "appcaptureenabled"),
    (r"software\microsoft\windows\currentversion\explorer\serialize",
     "startupdelayinmsec"),
    (r"software\microsoft\windows\currentversion\explorer\visualeffects",
     "visualfxsetting"),
    (r"software\microsoft\windows\currentversion\explorer\advanced",
     "taskbarda"),
    (r"software\policies\microsoft\dsh", "allownewsandinterests"),
    (r"software\policies\microsoft\windows\windowscopilot",
     "turnoffwindowscopilot"),
    (r"software\policies\microsoft\windows\explorer",
     "disablesearchboxsuggestions"),
    (r"software\microsoft\windows\currentversion\searchsettings",
     "isdynamicsearchboxenabled"),
})

# Ветки, которые откат вправе трогать. HKCR/HKU/HKCC отвергаются: твики
# туда не пишут, а подделанный журнал получил бы запись в классы COM или
# чужие кусты от имени администратора.
_UNDO_ALLOWED_HIVES = frozenset({"HKCU", "HKLM"})
# Типы значений, допустимые в журнале: стандартные скалярные/списковые типы.
# Служебные (REG_LINK, REG_RESOURCE_LIST и т. п.) откату не нужны.
_UNDO_ALLOWED_TYPES = frozenset({1, 2, 3, 4, 7, 11})
# Пределы на поля записи и число записей: подделанный журнал не должен
# превращаться в гигантский объём работы или строку реестра на мегабайты.
_UNDO_MAX_PATH = 512
_UNDO_MAX_NAME = 255
_UNDO_MAX_STR = 4096
_UNDO_MAX_LIST = 64
_UNDO_MAX_ENTRIES = 256
# Какие записи штатных утилит допустимы под каким пунктом оптимизации.
_UTIL_KIND_KEYS = {
    "power": "power",
    "hibernate": "hibernate",
    "reserved_storage": "win11_reserved_storage",
}

# Активный сбор: {"key": ..., "entries": [...]} или None, когда не собираем.
_journal: dict | None = None
_journal_key: str | None = None

_HIVE_NAMES = {}
_HIVE_BY_NAME = {}


def _init_hives() -> None:
    """Заполняет таблицу соответствия «ветка реестра <-> её имя в JSON»."""
    if winreg is None or _HIVE_NAMES:
        return
    _HIVE_NAMES.update({
        winreg.HKEY_CURRENT_USER: "HKCU",
        winreg.HKEY_LOCAL_MACHINE: "HKLM",
        winreg.HKEY_CLASSES_ROOT: "HKCR",
        winreg.HKEY_USERS: "HKU",
    })
    _HIVE_BY_NAME.update({name: hive for hive, name in _HIVE_NAMES.items()})


def _hive_name(hive) -> str:
    """Имя ветки для хранения в JSON (HKCU / HKLM / …)."""
    _init_hives()
    return _HIVE_NAMES.get(hive, "")


def _hive_from_name(name: str):
    """Ветка реестра по имени из JSON. None — имя неизвестно."""
    _init_hives()
    return _HIVE_BY_NAME.get(name)


def _encode_value(value):
    """Готовит значение реестра к записи в JSON (bytes -> base64-строка)."""
    if isinstance(value, (bytes, bytearray)):
        import base64
        return {"__bytes__": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return value


def _decode_value(value):
    """Обратное преобразование к виду, который принимает winreg."""
    if isinstance(value, dict) and "__bytes__" in value:
        import base64
        return base64.b64decode(value["__bytes__"])
    if isinstance(value, list):
        return list(value)
    return value


def _read_value(hive, path: str, name: str):
    """
    Читает текущее значение. Возвращает (exists, value, vtype).

    exists=False — значения нет (это тоже состояние: откат должен его удалить).
    exists=None — прочитать не удалось; откатывать такое значение нельзя,
    и об этом честно сообщается, а не подставляется «наверное, ноль».
    """
    if winreg is None:
        return None, None, None
    try:
        with winreg.OpenKey(hive, path, 0, winreg.KEY_READ) as key:
            value, vtype = winreg.QueryValueEx(key, name)
        return True, value, vtype
    except FileNotFoundError:
        return False, None, None
    except OSError:
        return None, None, None


def _journal_add(entry: dict) -> None:
    """Добавляет запись в активный снимок (если сбор вообще идёт)."""
    if _journal is None or not _journal_key:
        return
    _journal.setdefault(_journal_key, []).append(entry)


def _journal_load() -> dict:
    """Читает журнал снимков из настроек. Битые данные — пустой журнал."""
    import json
    try:
        raw = settings.get_settings().get(JOURNAL_SETTING, "")
    except Exception:
        return {}
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    # Миграция журнала: снимки двух старых ИИ-пунктов переносятся в один.
    meta = data.get("__meta__")
    meta = meta if isinstance(meta, dict) else {}
    merged, changed = [], False
    for old in _AI_JOURNAL_ALIASES:
        if old not in data:
            continue
        changed = True
        entries = data.pop(old)
        if isinstance(entries, list) and entries:
            merged.extend(entries)
            stamp = meta.pop(old, "")
            if stamp:
                meta.setdefault("win11_ai_components", stamp)
    if merged:
        existing = data.get("win11_ai_components")
        existing = existing if isinstance(existing, list) else []
        seen = {json.dumps(e, sort_keys=True, ensure_ascii=False)
                for e in existing}
        for entry in merged:
            marker = json.dumps(entry, sort_keys=True, ensure_ascii=False)
            if marker not in seen:
                existing.append(entry)
                seen.add(marker)
        data["win11_ai_components"] = existing
    if changed:
        if meta:
            data["__meta__"] = meta
        else:
            data.pop("__meta__", None)
        _journal_save(data)
    return data


def _journal_save(data: dict) -> bool:
    """Пишет журнал в настройки. True — запись удалась."""
    import json
    # Обрезаем самые старые пункты, если журнал разросся: ключи в JSON
    # хранятся в порядке добавления, поэтому «старые» — это первые. Служебный
    # __meta__ (даты снимков) из усечения исключаем — он не должен теряться.
    ordered = [k for k in data if k != "__meta__"]
    if len(ordered) > JOURNAL_MAX_KEYS:
        for stale in ordered[:len(ordered) - JOURNAL_MAX_KEYS]:
            data.pop(stale, None)
    try:
        return settings.get_settings().set(
            JOURNAL_SETTING, json.dumps(data, ensure_ascii=False))
    except Exception:
        return False


def _journal_begin(key: str) -> None:
    """
    Начинает сбор снимка для пункта `key`.

    Если для пункта снимок уже есть — сбор не начинается. Это принципиально:
    повторное «Применить» не должно затирать исходное состояние значением,
    которое поставил сам Swept, иначе откат вернёт пользователя в середину
    процесса, а не туда, где он был до программы.
    """
    global _journal, _journal_key
    if winreg is None:
        _journal, _journal_key = None, None
        return
    existing = _journal_load()
    if key in existing:
        _journal, _journal_key = None, None
        return
    _journal, _journal_key = existing, key


def _journal_end() -> None:
    """Завершает сбор и сохраняет его, если появились новые записи."""
    global _journal, _journal_key
    if _journal is not None and _journal_key and _journal.get(_journal_key):
        import datetime
        _journal.setdefault("__meta__", {})
        if isinstance(_journal.get("__meta__"), dict):
            _journal["__meta__"][_journal_key] = datetime.datetime.now().isoformat(
                timespec="seconds")
        _journal_save(_journal)
    _journal, _journal_key = None, None


def journal_snapshot() -> dict:
    """
    Снимки в удобном для интерфейса виде: {key: {"count": N, "at": "..."}}.

    Служебный ключ __meta__ (даты) в результат не попадает.
    """
    data = _journal_load()
    meta = data.get("__meta__") if isinstance(data.get("__meta__"), dict) else {}
    result = {}
    for key, entries in data.items():
        # Ключи не из списка оптимизаций — мусор или подделка: такой снимок
        # не показываем и не предлагаем откатывать.
        if (key == "__meta__" or get_optimization(key) is None
                or not isinstance(entries, list) or not entries):
            continue
        result[key] = {"count": len(entries), "at": meta.get(key, "")}
    return result


def journal_has(key: str) -> bool:
    """True, если для пункта есть снимок (его можно отменить)."""
    return bool(journal_snapshot().get(key))


def journal_count(key: str) -> int:
    """Сколько значений сохранено для пункта."""
    return int(journal_snapshot().get(key, {}).get("count") or 0)


def journal_clear(key: str | None = None) -> bool:
    """Забывает снимок одного пункта (key=None — весь журнал)."""
    data = _journal_load()
    if key is None:
        return _journal_save({})
    data.pop(key, None)
    meta = data.get("__meta__")
    if isinstance(meta, dict):
        meta.pop(key, None)
        if not meta:
            data.pop("__meta__", None)
    return _journal_save(data)


def _undo_value_ok(vtype: int, value) -> bool:
    """Проверяет, что тип значения допустим и значение ему соответствует."""
    if vtype in (1, 2):  # REG_SZ / REG_EXPAND_SZ
        return (isinstance(value, str) and len(value) <= _UNDO_MAX_STR
                and "\x00" not in value)
    if vtype == 3:  # REG_BINARY
        return isinstance(value, (bytes, bytearray)) and len(value) <= _UNDO_MAX_STR
    if vtype == 4:  # REG_DWORD
        return (isinstance(value, int) and not isinstance(value, bool)
                and 0 <= value <= 0xFFFFFFFF)
    if vtype == 11:  # REG_QWORD
        return (isinstance(value, int) and not isinstance(value, bool)
                and 0 <= value <= 0xFFFFFFFFFFFFFFFF)
    if vtype == 7:  # REG_MULTI_SZ
        return (isinstance(value, list) and len(value) <= _UNDO_MAX_LIST
                and all(isinstance(item, str) and len(item) <= _UNDO_MAX_STR
                        and "\x00" not in item for item in value))
    return False


def _undo_reg_entry(entry: dict) -> tuple[bool, str]:
    """Возвращает одно значение реестра к прежнему состоянию."""
    if not isinstance(entry, dict):
        return False, "bad entry"
    raw_hive = str(entry.get("hive") or "").strip().upper()
    # Откат пишет только в HKCU и в белый список HKLM. HKCR/HKU/HKCC и любые
    # другие имена отвергаются до разбора пути и до обращения к реестру.
    if raw_hive not in _UNDO_ALLOWED_HIVES:
        return False, "hive is not allowed for undo"
    hive = _hive_from_name(raw_hive)
    path = entry.get("path")
    name = entry.get("name")
    if (hive is None or not isinstance(path, str) or not isinstance(name, str)):
        return False, "bad entry"
    path = path.strip("\\")
    if (not path or not name or len(path) > _UNDO_MAX_PATH
            or len(name) > _UNDO_MAX_NAME
            or "\\" in name or "/" in path or "/" in name
            or any(ord(ch) < 32 for ch in path + name)):
        return False, "bad entry"
    # Подделанный журнал не должен превращаться в запись в HKLM/HKCU от
    # админа: цель обязана совпадать с одним из значений, которые пишут
    # сами твики (см. _UNDO_HKLM_TARGETS / _UNDO_HKCU_TARGETS).
    target = (path.lower(), name.lower())
    allowed = (_UNDO_HKLM_TARGETS if raw_hive == "HKLM"
               else _UNDO_HKCU_TARGETS)
    if target not in allowed:
        return False, "hk target is not a tweak value"
    exists = entry.get("exists")
    if exists is None:
        return False, i18n.t("undo.no_admin")
    if not isinstance(exists, bool):
        return False, "bad entry"
    try:
        if exists:
            raw_type = entry.get("type")
            if isinstance(raw_type, bool) or not isinstance(raw_type, int):
                return False, "bad value type"
            vtype = raw_type
            if vtype not in _UNDO_ALLOWED_TYPES:
                return False, "bad value type"
            try:
                value = _decode_value(entry.get("value"))
            except Exception:  # noqa: BLE001 - битый base64 из журнала
                return False, "bad value"
            if not _undo_value_ok(vtype, value):
                return False, "bad value"
            with winreg.CreateKeyEx(hive, path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, name, 0, vtype, value)
        else:
            try:
                with winreg.OpenKey(hive, path, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, name)
            except FileNotFoundError:
                # Значения уже нет — цель отката достигнута.
                return True, ""
        return True, ""
    except PermissionError:
        return False, _permission_message()
    except OSError as exc:
        return False, str(exc)


def _undo_util_entry(entry: dict) -> tuple[bool, str]:
    """Откат изменений, сделанных штатной утилитой (powercfg)."""
    kind = entry.get("kind")
    powercfg = system_tool("powercfg.exe")
    if kind == "power":
        prev = str(entry.get("prev") or "")
        # GUID проверяем шаблоном: аргумент уходит в командную строку,
        # и «просто строка из JSON» там недопустима.
        if not re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
                        r"[0-9a-f]{4}-[0-9a-f]{12}$", prev):
            return False, "bad scheme guid"
        code, out = _run([powercfg, "/setactive", prev])
        return _util_result(code, out)
    if kind == "hibernate":
        if not entry.get("prev"):
            # Гибернация была выключена до нас — возвращать нечего.
            return True, ""
        code, out = _run([powercfg, "/h", "on"])
        return _util_result(code, out)
    if kind == "reserved_storage":
        # Зарезервированное хранилище было выключено до нас — возвращать
        # нечего. В командную строку подставляется только фиксированное
        # значение /State:Enabled, никаких строк из JSON.
        if not entry.get("prev"):
            return True, ""
        dism = system_tool("dism.exe")
        code, out = _run([dism, "/English", "/Online",
                          "/Set-ReservedStorageState", "/State:Enabled"],
                         timeout=600)
        return _util_result(code, out)
    return False, "unknown entry"


def undo_optimization(key: str, on_log=None) -> tuple[int, int, str]:
    """
    Откатывает один пункт оптимизации.

    Возвращает (возвращено, не удалось, последняя_ошибка). Успешно
    возвращённые записи из журнала удаляются: повторный откат не должен
    пытаться вернуть то, что уже вернули.
    """
    if get_optimization(key) is None:
        return 0, 0, "unknown optimization"
    data = _journal_load()
    entries = data.get(key)
    if not isinstance(entries, list) or not entries:
        return 0, 0, i18n.t("undo.nothing")
    if len(entries) > _UNDO_MAX_ENTRIES:
        return 0, 0, "journal entry limit exceeded"
    if on_log:
        on_log(i18n.t("log.undo_start", i18n.fld(get_optimization(key) or {},
                                                 "title"), len(entries)))
    restored, failed, last_error, left = 0, 0, "", []
    # Обратный порядок: если один и тот же ключ писали дважды, последняя
    # запись описывает состояние непосредственно перед нами.
    for entry in reversed(entries):
        if not isinstance(entry, dict):
            failed += 1
            last_error = "bad entry"
            left.append(entry)
            continue
        if entry.get("kind") == "reg":
            ok, msg = _undo_reg_entry(entry)
        elif _UTIL_KIND_KEYS.get(entry.get("kind")) == key:
            ok, msg = _undo_util_entry(entry)
        else:
            # Запись штатной утилиты лежит не под своим пунктом — это
            # подделка: DISM/powercfg из чужого снимка не запускаем.
            ok, msg = False, "bad entry"
        if ok:
            restored += 1
        else:
            failed += 1
            last_error = msg or last_error
            left.append(entry)
    if restored:
        if left:
            data[key] = list(reversed(left))
        else:
            data.pop(key, None)
            meta = data.get("__meta__")
            if isinstance(meta, dict):
                meta.pop(key, None)
        _journal_save(data)
    if on_log:
        if restored:
            on_log(i18n.t("log.undo_ok", restored))
        if failed:
            on_log(i18n.t("log.undo_error", last_error or "—"))
    return restored, failed, last_error


def undo_all(on_log=None) -> dict:
    """
    Откатывает все пункты, для которых есть снимок.

    Возвращает {"restored": N, "failed": M, "keys": [...], "error": "..."}.
    """
    result = {"restored": 0, "failed": 0, "keys": [], "error": ""}
    for key in list(journal_snapshot()):
        restored, failed, error = undo_optimization(key, on_log=on_log)
        result["restored"] += restored
        result["failed"] += failed
        if error:
            result["error"] = error
        if restored:
            result["keys"].append(key)
    return result


def _reg_write(hive, path, name, value, vtype=winreg.REG_DWORD):
    """Пишет значение в реестр. Возвращает (ok, message)."""
    # Снимок делается ДО записи: после неё прежнее значение уже потеряно.
    if _journal is not None and _journal_key:
        exists, old_value, old_type = _read_value(hive, path, name)
        _journal_add({
            "kind": "reg", "hive": _hive_name(hive), "path": path, "name": name,
            "exists": exists,
            "value": _encode_value(old_value) if exists else None,
            "type": old_type,
        })
    try:
        with winreg.CreateKeyEx(hive, path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, vtype, value)
        return True, ""
    except PermissionError:
        return False, _permission_message()
    except Exception as exc:
        return False, str(exc)


def _write_many(steps):
    """
    Выполняет список шагов (каждый — callable -> (ok, msg)).

    Возвращает (ok, message). Одинаковые сообщения схлопываются: иначе при
    трёх одинаковых отказах пользователь видит трижды одну и ту же причину.
    """
    errors = []
    for step in steps:
        ok, msg = step()
        if not ok and msg and msg not in errors:
            errors.append(msg)
    return (not errors), "; ".join(errors)


def _run(cmd, timeout=30):
    """Запускает команду. Возвращает (returncode, stdout)."""
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, errors="ignore",
            creationflags=CREATE_NO_WINDOW, timeout=timeout,
        )
        return result.returncode, (result.stdout or "") + (result.stderr or "")
    except Exception as exc:
        return -1, str(exc)


def _util_result(code, out) -> tuple:
    """
    Приводит результат штатной утилиты к (ok, message).

    Отказ в доступе распознаётся по тексту вывода и превращается в
    «нужны права администратора» — тогда пункт помечается пропущенным,
    а не сломанным.
    """
    if code == 0:
        return True, ""
    text = (out or "").strip()
    if _denied_in_text(text):
        return False, admin_required_message()
    return False, text[:200]


# ---------------------------------------------------------------------------
# Определение версии Windows
# ---------------------------------------------------------------------------

def get_windows_info() -> dict:
    """
    Возвращает сведения об ОС:
    {'major','minor','build','display','edition','version','ubr'}.

    version — DisplayVersion из реестра ("25H2", "26H2", "26H1", ...),
    ubr — номер сборки обновления (UBR), если он есть.
    """
    info = {"major": 10, "minor": 0, "build": 0,
            "display": "Windows 10", "edition": "",
            "version": "", "ubr": 0}
    if winreg is None:
        info["display"] = "Не Windows"
        return info
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as key:
            cv, _ = winreg.QueryValueEx(key, "CurrentVersion")
            b, _ = winreg.QueryValueEx(key, "CurrentBuildNumber")
            info["major"], info["minor"] = (cv.split(".") + ["0", "0"])[:2]
            info["build"] = int(b or 0)
            try:
                info["edition"], _ = winreg.QueryValueEx(key, "EditionID")
            except OSError:
                pass
            try:
                version, _ = winreg.QueryValueEx(key, "DisplayVersion")
                info["version"] = str(version or "")
            except OSError:
                pass
            try:
                ubr, _ = winreg.QueryValueEx(key, "UBR")
                info["ubr"] = int(ubr or 0)
            except (OSError, ValueError, TypeError):
                pass
        # build >= 22000 => Windows 11; иначе — Windows 10.
        info["display"] = "Windows 11" if info["build"] >= 22000 else "Windows 10"
    except Exception:
        import platform
        info["display"] = "{} {}".format(platform.system(), platform.release())
    return info


# ---------------------------------------------------------------------------
# Применяемые оптимизации
# ---------------------------------------------------------------------------

# Пути реестра (константы для читаемости).
_HKLM_POL_DATA = r"SOFTWARE\Policies\Microsoft\Windows\DataCollection"
_HKCU_CURRENT = r"Software\Microsoft\Windows\CurrentVersion"

# Windows 11 25H2 / 26H2 (build >= 26200): официальные политики.
_HKLM_WINDOWS_AI = r"SOFTWARE\Policies\Microsoft\Windows\WindowsAI"
_HKLM_PAINT_POL = r"Software\Microsoft\Windows\CurrentVersion\Policies\Paint"
_HKLM_CLOUD_CONTENT = r"SOFTWARE\Policies\Microsoft\Windows\CloudContent"
_HKLM_WINDOWS_SEARCH = r"SOFTWARE\Policies\Microsoft\Windows\Windows Search"
_HKLM_EXPLORER_POL = r"SOFTWARE\Policies\Microsoft\Windows\Explorer"
_HKLM_DSH = r"SOFTWARE\Policies\Microsoft\Dsh"
_HKLM_DELIVERY_OPT = r"SOFTWARE\Policies\Microsoft\Windows\DeliveryOptimization"


def _opt_telemetry():
    """(admin) Отключить телеметрию и диагностических данные."""
    return _write_many([
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_POL_DATA, "AllowTelemetry", 0),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE,
                           r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\DataCollection",
                           "AllowTelemetry", 0),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_POL_DATA,
                           "MaxTelemetryAllowed", 0),
    ])


def _opt_advertising():
    """(user) Отключить рекламный ID, советы и предложения."""
    cdm = _HKCU_CURRENT + r"\ContentDeliveryManager"
    return _write_many([
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           _HKCU_CURRENT + r"\AdvertisingInfo", "Enabled", 0),
        lambda: _reg_write(winreg.HKEY_CURRENT_USER, cdm, "SoftLandingEnabled", 0),
        lambda: _reg_write(winreg.HKEY_CURRENT_USER, cdm,
                           "SystemPaneSuggestionsEnabled", 0),
        lambda: _reg_write(winreg.HKEY_CURRENT_USER, cdm,
                           "SubscribedContent-338389Enabled", 0),
        lambda: _reg_write(winreg.HKEY_CURRENT_USER, cdm,
                           "SubscribedContent-310093Enabled", 0),
        lambda: _reg_write(winreg.HKEY_CURRENT_USER, cdm,
                           "RotatingLockScreenEnabled", 0),
    ])


def _opt_power():
    """(admin) Включить схему «Высокая производительность» электропитания."""
    high_perf = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
    powercfg = system_tool("powercfg.exe")
    code, _out = _run([powercfg, "/list"])
    if code != 0:
        return False, i18n.t("opt.power_list_fail")
    # Запоминаем ТЕКУЩУЮ схему: «отменить» должна вернуть её, а не
    # «сбалансированную» — у пользователя могла быть своя схема.
    code_cur, out_cur = _run([powercfg, "/getactivescheme"])
    if code_cur == 0:
        match_cur = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F-]{27})", out_cur)
        if match_cur:
            _journal_add({"kind": "power", "prev": match_cur.group(1).lower()})
    if high_perf.lower() in _out.lower():
        code2, out2 = _run([powercfg, "/setactive", high_perf])
    else:
        code2, out2 = _run([powercfg, "/duplicatescheme", high_perf])
        if code2 == 0:
            m = re.search(r"([0-9a-f]{8}-[0-9a-f-]{27})", out2.lower())
            _run([powercfg, "/setactive", m.group(1) if m else high_perf])
    return _util_result(code2, out2)


def _opt_hibernate():
    """(admin) Отключить гибернацию, освободив место (обратимо: powercfg /h on)."""
    # Была ли гибернация включена, решает hiberfil.sys: именно этот файл
    # исчезает при /h off. Без этой отметки откат включал бы гибернацию
    # даже тем, у кого она изначально была выключена.
    hiber = os.path.join(os.environ.get("SystemDrive", "C:") + os.sep,
                         "hiberfil.sys")
    _journal_add({"kind": "hibernate", "prev": os.path.exists(hiber)})
    code, out = _run([system_tool("powercfg.exe"), "/h", "off"])
    return _util_result(code, out)


def _opt_background():
    """(user) Запретить работу фоновых приложений."""
    return _write_many([
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           _HKCU_CURRENT + r"\BackgroundAccessApplications",
                           "GlobalUserDisabled", 1),
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           _HKCU_CURRENT + r"\Search",
                           "BackgroundAppGlobalToggle", 0),
    ])


def _opt_gamedvr():
    """(user) Отключить запись/оверлей Game DVR."""
    return _write_many([
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           r"System\GameConfigStore", "GameDVR_Enabled", 0),
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           _HKCU_CURRENT + r"\GameDVR", "AppCaptureEnabled", 0),
    ])


def _opt_startup_delay():
    """(user) Убрать задержку при запуске программ из автозагрузки."""
    return _write_many([
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           _HKCU_CURRENT + r"\Explorer\Serialize",
                           "StartupDelayInMSec", 0),
    ])


def _opt_visualfx():
    """(user) Визуальные эффекты -> «лучшее быстродействие» (обратимо)."""
    return _write_many([
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           _HKCU_CURRENT + r"\Explorer\VisualEffects",
                           "VisualFXSetting", 2),
    ])


# Заголовки групп оптимизаций.
OPT_GROUP_TITLES = {
    "basics": "Базовые настройки",
    "debloat": "Полный деблоат (голая Windows)",
    "win11_2526": "Windows 11 25H2 / 26H2",
}

# То же на английском.
OPT_GROUP_TITLES_EN = {
    "basics": "Basic settings",
    "debloat": "Full debloat (bare Windows)",
    "win11_2526": "Windows 11 25H2 / 26H2",
}


def opt_group_title(key: str) -> str:
    """Название группы оптимизаций с учётом текущего языка."""
    return i18n.pick(OPT_GROUP_TITLES.get(key, key), OPT_GROUP_TITLES_EN.get(key, ""))

# Список встроенных приложений (UWP), которые безопасно удалить у текущего
# пользователя. Если приложение не установлено — шаг просто пропускается.
# Системные и нужные приложения (Проводник, Параметры, Store и т.п.)
# не затрагиваются. Вернуть приложения можно из Microsoft Store.
BLOAT_APPS = [
    ("Microsoft.BingWeather", "Погода"),
    ("Microsoft.BingNews", "Новости"),
    ("Microsoft.BingSports", "Спорт"),
    ("Microsoft.BingFinance", "Финансы"),
    ("Microsoft.GetHelp", "Получить справку"),
    ("Microsoft.MicrosoftSolitaireCollection", "Коллекция пасьянсов"),
    ("Microsoft.MicrosoftOfficeHub", "Центр Office"),
    ("Microsoft.People", "Люди"),
    ("Microsoft.SkypeApp", "Skype"),
    ("Microsoft.WindowsFeedbackHub", "Центр отзывов"),
    ("Microsoft.WindowsMaps", "Карты"),
    ("Microsoft.ZuneMusic", "Groove Музыка"),
    ("Microsoft.ZuneVideo", "Фильмы и ТВ"),
    ("king.com.CandyCrushSaga", "Candy Crush"),
]


def _opt_debloat_apps():
    """(user) Удалить безобидные встроенные приложения у текущего пользователя."""
    # Имена пакетов подставляются в текст PowerShell-скрипта, поэтому
    # пропускаем только те, что соответствуют строгому шаблону: буквы,
    # цифры, точка, дефис, подчёркивание. Никаких кавычек и пробелов.
    names = [name for name, _label in BLOAT_APPS
             if re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$", name)]
    if not names:
        return False, "no valid app names"
    quoted = ", ".join("'{}'".format(n) for n in names)
    script = (
        "$apps = @({quoted}); "
        "foreach ($a in $apps) {{ "
        "Get-AppxPackage -Name $a -ErrorAction SilentlyContinue | "
        "Remove-AppxPackage -ErrorAction SilentlyContinue "
        "}}"
    ).format(quoted=quoted)
    code, out = _run([system_tool("powershell.exe", "WindowsPowerShell", "v1.0"),
                      "-NoProfile", "-NonInteractive", "-Command", script],
                     timeout=300)
    return (code == 0), (out.strip()[:300] or "")


def _opt_widgets_copilot():
    """(user) Отключить виджеты и Copilot в панели задач (Win11)."""
    return _write_many([
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           _HKCU_CURRENT + r"\Explorer\Advanced", "TaskbarDa", 0),
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           r"Software\Policies\Microsoft\Dsh",
                           "AllowNewsAndInterests", 0),
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           r"Software\Policies\Microsoft\Windows\WindowsCopilot",
                           "TurnOffWindowsCopilot", 1),
    ])


def _opt_search_suggest():
    """(user) Отключить веб-советы и Bing-подсказки в поиске/Пуске."""
    return _write_many([
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           r"Software\Policies\Microsoft\Windows\Explorer",
                           "DisableSearchBoxSuggestions", 1),
        lambda: _reg_write(winreg.HKEY_CURRENT_USER,
                           _HKCU_CURRENT + r"\SearchSettings",
                           "IsDynamicSearchBoxEnabled", 0),
    ])


def _opt_wer():
    """(admin) Отключить отчёты об ошибках Windows (обратимо)."""
    return _write_many([
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE,
                           r"SOFTWARE\Microsoft\Windows\Windows Error Reporting",
                           "Disabled", 1),
    ])


def _opt_win11_ai_components():
    """(admin) Windows 11 25H2+: отключить ИИ-компоненты Windows и Paint."""
    if not is_admin():
        return False, admin_required_message()
    return _write_many([
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_WINDOWS_AI,
                           "DisableAIDataAnalysis", 1),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_WINDOWS_AI,
                           "AllowRecallEnablement", 0),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_WINDOWS_AI,
                           "DisableClickToDo", 1),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_WINDOWS_AI,
                           "DisableSettingsAgent", 1),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_PAINT_POL,
                           "DisableCocreator", 1),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_PAINT_POL,
                           "DisableGenerativeFill", 1),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_PAINT_POL,
                           "DisableImageCreator", 1),
    ])


def _opt_win11_consumer_ads():
    """(admin) Windows 11 25H2+: отключить рекламу и рекомендации CloudContent."""
    if not is_admin():
        return False, admin_required_message()
    return _write_many([
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_CLOUD_CONTENT,
                           "DisableWindowsConsumerFeatures", 1),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_CLOUD_CONTENT,
                           "DisableConsumerAccountStateContent", 1),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_CLOUD_CONTENT,
                           "DisableSoftLanding", 1),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_CLOUD_CONTENT,
                           "DisableCloudOptimizedContent", 1),
    ])


def _opt_win11_search_clean():
    """(admin) Windows 11 25H2+: поиск без веба, облака, геолокации и подсказок."""
    if not is_admin():
        return False, admin_required_message()
    return _write_many([
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_WINDOWS_SEARCH,
                           "DisableWebSearch", 1),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_WINDOWS_SEARCH,
                           "ConnectedSearchUseWeb", 0),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_WINDOWS_SEARCH,
                           "AllowCloudSearch", 0),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_WINDOWS_SEARCH,
                           "AllowSearchToUseLocation", 0),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_WINDOWS_SEARCH,
                           "EnableDynamicContentInWSB", 0),
    ])


def _opt_win11_start_widgets():
    """(admin) Windows 11 25H2+: Пуск без рекомендаций, виджеты выключены."""
    if not is_admin():
        return False, admin_required_message()
    return _write_many([
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_EXPLORER_POL,
                           "HideRecommendedSection", 1),
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_DSH,
                           "AllowNewsAndInterests", 0),
    ])


def _opt_win11_delivery_opt():
    """(admin) Windows 11 25H2+: оптимизация доставки без P2P-раздачи."""
    if not is_admin():
        return False, admin_required_message()
    return _write_many([
        lambda: _reg_write(winreg.HKEY_LOCAL_MACHINE, _HKLM_DELIVERY_OPT,
                           "DownloadMode", 0),
    ])


def _opt_win11_reserved_storage():
    """(admin) Windows 11 25H2+: отключить зарезервированное хранилище (DISM)."""
    if not is_admin():
        return False, admin_required_message()
    dism = system_tool("dism.exe")
    code, out = _run([dism, "/English", "/Online",
                      "/Get-ReservedStorageState"], timeout=120)
    match = re.search(r"Reserved storage state\s*:\s*(Enabled|Disabled)",
                      out or "", re.IGNORECASE)
    if code != 0 or not match:
        if _denied_in_text(out):
            return False, admin_required_message()
        text = (out or "").strip()[:200]
        return False, text or i18n.t("opt.reserved_storage_unknown")
    state = match.group(1).lower()
    if state == "disabled":
        # Уже выключено — DISM не вызываем, но снимок сохраняем, чтобы
        # откат ничего не менял (prev=False).
        _journal_add({"kind": "reserved_storage", "prev": False})
        return True, ""
    # Снимок ДО изменения: откат вернёт /State:Enabled.
    _journal_add({"kind": "reserved_storage", "prev": True})
    code, out = _run([dism, "/English", "/Online",
                      "/Set-ReservedStorageState", "/State:Disabled"],
                     timeout=600)
    return _util_result(code, out)

# Список оптимизаций для интерфейса:
#   key, title/title_en, desc/desc_en, group, admin, apply (безопасная настройка).
# Обратимость двойная: перед применением создаётся точка восстановления
# системы, а каждая запись в реестр и каждый вызов powercfg попадают в журнал
# снимков (см. блок «Журнал снимков» выше) — поэтому пункт можно отменить
# поштучно, не откатывая всю систему.
OPTIMIZATIONS = [
    {
        "key": "telemetry",
        "group": "basics",
        "title": "Отключить телеметрию и диагностику",
        "title_en": "Disable telemetry and diagnostics",
        "desc": "Запрещает отправку диагностических данных в Microsoft. "
                "(реестр: DataCollection\\AllowTelemetry=0)",
        "desc_en": "Blocks sending diagnostic data to Microsoft. "
                   "(registry: DataCollection\\AllowTelemetry=0)",
        "admin": True,
        "apply": _opt_telemetry,
    },
    {
        "key": "advertising",
        "group": "basics",
        "title": "Отключить рекламу, советы и предложения",
        "title_en": "Disable ads, tips and suggestions",
        "desc": "Убирает рекламный ID, советы и рекламные плитки в меню "
                "Пуск/уведомлениях.",
        "desc_en": "Removes the advertising ID, tips and promotional tiles "
                   "from Start and notifications.",
        "admin": False,
        "apply": _opt_advertising,
    },
    {
        "key": "power",
        "group": "basics",
        "title": "Схема электропитания — «Высокая производительность»",
        "title_en": "Power plan — High performance",
        "desc": "Переводит электропитание в режим высокой производительности "
                "(снижает «тормоза» на десктопе).",
        "desc_en": "Switches the power plan to high performance "
                   "(reduces desktop lag).",
        "admin": True,
        "apply": _opt_power,
    },
    {
        "key": "hibernate",
        "group": "basics",
        "title": "Отключить гибернацию (освободить место)",
        "title_en": "Disable hibernation (free disk space)",
        "desc": "Освобождает место, убирая файл гибернации. Обратимо: "
                "powercfg /h on. Осторожно: отключает быстрый запуск.",
        "desc_en": "Frees space by removing the hibernation file. Reversible: "
                   "powercfg /h on. Note: turns off Fast Startup.",
        "admin": True,
        "apply": _opt_hibernate,
    },
    {
        "key": "background",
        "group": "basics",
        "title": "Отключить фоновые приложения",
        "title_en": "Disable background apps",
        "desc": "Запрещает приложениям работать в фоне (меньше нагрузки).",
        "desc_en": "Stops apps from running in the background (lower load).",
        "admin": False,
        "apply": _opt_background,
    },
    {
        "key": "gamedvr",
        "group": "basics",
        "title": "Отключить Game DVR / Game Bar",
        "title_en": "Disable Game DVR / Game Bar",
        "desc": "Отключает фоновую запись и оверлей игр (меньше нагрузки, "
                "короче задержки).",
        "desc_en": "Turns off background recording and the game overlay "
                   "(lower load, shorter delays).",
        "admin": False,
        "apply": _opt_gamedvr,
    },
    {
        "key": "startup_delay",
        "group": "basics",
        "title": "Убрать задержку автозагрузки",
        "title_en": "Remove the startup delay",
        "desc": "Программы из автозагрузки начинают запускаться сразу.",
        "desc_en": "Startup programs begin launching immediately.",
        "admin": False,
        "apply": _opt_startup_delay,
    },
    {
        "key": "visualfx",
        "group": "basics",
        "title": "Визуальные эффекты — «лучшее быстродействие»",
        "title_en": "Visual effects — best performance",
        "desc": "Отключает анимации/тени интерфейса. Обратимо через "
                "«Настройки -> Специальные возможности -> Визуальные эффекты».",
        "desc_en": "Disables interface animations and shadows. Revert via "
                   "Settings -> Accessibility -> Visual effects.",
        "admin": False,
        "apply": _opt_visualfx,
    },
    {
        "key": "debloat_apps",
        "group": "debloat",
        "title": "Удалить встроенные рекламные/игровые приложения",
        "title_en": "Remove built-in promo and game apps",
        "desc": "Удаляет у текущего пользователя безобидные предустановленные "
                "приложения (Погода, Новости, Карты, Skype, пасьянсы, Candy Crush "
                "и др.). Вернуть можно из Microsoft Store.",
        "desc_en": "Removes harmless preinstalled apps for the current user "
                   "(Weather, News, Maps, Skype, Solitaire, Candy Crush and "
                   "others). Can be reinstalled from the Microsoft Store.",
        "admin": False,
        "apply": _opt_debloat_apps,
        # Встроенные приложения удаляются безвозвратно: вернуть их можно
        # только из Microsoft Store, поэтому обратного действия нет.
    },
    {
        "key": "widgets_copilot",
        "group": "debloat",
        "title": "Отключить виджеты и Copilot в панели задач",
        "title_en": "Disable widgets and Copilot on the taskbar",
        "desc": "Убирает кнопки Виджетов и Copilot (Win11), отключает ленту новостей.",
        "desc_en": "Hides the Widgets and Copilot buttons (Win11) and turns off "
                   "the news feed.",
        "admin": False,
        "apply": _opt_widgets_copilot,
    },
    {
        "key": "search_suggest",
        "group": "debloat",
        "title": "Отключить веб-советы в поиске",
        "title_en": "Disable web suggestions in search",
        "desc": "Убирает Bing-подсказки и «поисковые новости» в меню Пуск/поиске.",
        "desc_en": "Removes Bing suggestions and search highlights from Start "
                   "and search.",
        "admin": False,
        "apply": _opt_search_suggest,
    },
    {
        "key": "wer",
        "group": "debloat",
        "title": "Отключить отчёты об ошибках Windows",
        "title_en": "Disable Windows Error Reporting",
        "desc": "Отключает отправку/появление отчётов об ошибках. Обратимо.",
        "desc_en": "Stops sending and showing error reports. Reversible.",
        "admin": True,
        "apply": _opt_wer,
    },
    # ------------------------------------------------------------------
    # Windows 11 25H2 (build 26200) / 26H2 (build 26300) — только
    # официальные групповые политики / Policy CSP / DISM.
    # ------------------------------------------------------------------
    {
        "key": "win11_ai_components",
        "group": "win11_2526",
        "title": "ИИ-компоненты: Recall, Click to Do, агент и Paint",
        "title_en": "AI components: Recall, Click to Do, Settings agent and Paint",
        "desc": "Отключает ИИ Windows (Recall: DisableAIDataAnalysis=1, "
                "AllowRecallEnablement=0; Click to Do: DisableClickToDo=1; "
                "агент в Параметрах: DisableSettingsAgent=1) и ИИ в Paint "
                "(DisableCocreator=1, DisableGenerativeFill=1, "
                "DisableImageCreator=1) официальными политиками WindowsAI "
                "и Paint. Windows 11 25H2/26H2 (build 26200+), нужны права "
                "администратора; для полного эффекта перезагрузите Windows "
                "и перезапустите Paint.",
        "desc_en": "Turns off Windows AI (Recall: DisableAIDataAnalysis=1, "
                   "AllowRecallEnablement=0; Click to Do: DisableClickToDo=1; "
                   "Settings agent: DisableSettingsAgent=1) and Paint AI "
                   "(DisableCocreator=1, DisableGenerativeFill=1, "
                   "DisableImageCreator=1) via official WindowsAI and Paint "
                   "policies. Windows 11 25H2/26H2 (build 26200+), "
                   "administrator rights required; reboot Windows and restart "
                   "Paint for full effect.",
        "admin": True,
        "min_build": 26200,
        "apply": _opt_win11_ai_components,
    },
    {
        "key": "win11_consumer_ads",
        "group": "win11_2526",
        "title": "Реклама и рекомендации Microsoft (Cloud Content)",
        "title_en": "Microsoft ads and recommendations (Cloud Content)",
        "desc": "Отключает потребительские рекомендации, советы и облачный "
                "контент (DisableWindowsConsumerFeatures=1, "
                "DisableConsumerAccountStateContent=1, DisableSoftLanding=1, "
                "DisableCloudOptimizedContent=1) официальными политиками "
                "CloudContent. Часть политик Microsoft относит к "
                "Enterprise/Education, но в Pro они также применяются через "
                "реестр. Windows 11 25H2/26H2 (build 26200+), нужны права "
                "администратора.",
        "desc_en": "Turns off consumer experiences, tips and cloud content "
                   "(DisableWindowsConsumerFeatures=1, "
                   "DisableConsumerAccountStateContent=1, DisableSoftLanding=1, "
                   "DisableCloudOptimizedContent=1) via official CloudContent "
                   "policies. Microsoft documents some of them for "
                   "Enterprise/Education, but they also apply in Pro via the "
                   "registry. Windows 11 25H2/26H2 (build 26200+), "
                   "administrator rights required.",
        "admin": True,
        "min_build": 26200,
        "apply": _opt_win11_consumer_ads,
    },
    {
        "key": "win11_search_clean",
        "group": "win11_2526",
        "title": "Поиск без веба, облака, геолокации и подсказок",
        "title_en": "Search without web, cloud, location and suggestions",
        "desc": "Отключает веб-поиск и облачные подсказки в поиске Windows "
                "(DisableWebSearch=1, ConnectedSearchUseWeb=0, "
                "AllowCloudSearch=0, AllowSearchToUseLocation=0, "
                "EnableDynamicContentInWSB=0) официальными политиками "
                "Windows Search. Windows 11 25H2/26H2 (build 26200+), нужны "
                "права администратора.",
        "desc_en": "Turns off web search and cloud suggestions in Windows "
                   "Search (DisableWebSearch=1, ConnectedSearchUseWeb=0, "
                   "AllowCloudSearch=0, AllowSearchToUseLocation=0, "
                   "EnableDynamicContentInWSB=0) via official Windows Search "
                   "policies. Windows 11 25H2/26H2 (build 26200+), "
                   "administrator rights required.",
        "admin": True,
        "min_build": 26200,
        "apply": _opt_win11_search_clean,
    },
    {
        "key": "win11_start_widgets",
        "group": "win11_2526",
        "title": "Пуск без рекомендаций и виджеты выключены",
        "title_en": "Start without recommendations and widgets off",
        "desc": "Скрывает блок «Рекомендуемые» (в 26H2 — «Недавние») в Пуске "
                "(HideRecommendedSection=1) и отключает виджеты/ленту новостей "
                "(AllowNewsAndInterests=0) официальными политиками Start и "
                "NewsAndInterests. Windows 11 25H2/26H2 (build 26200+), нужны "
                "права администратора; перезапустите Проводник.",
        "desc_en": "Hides the Recommended section (renamed Recent in 26H2) in "
                   "Start (HideRecommendedSection=1) and turns off widgets and "
                   "the news feed (AllowNewsAndInterests=0) via official Start "
                   "and NewsAndInterests policies. Windows 11 25H2/26H2 "
                   "(build 26200+), administrator rights required; restart "
                   "Explorer.",
        "admin": True,
        "min_build": 26200,
        "apply": _opt_win11_start_widgets,
    },
    {
        "key": "win11_delivery_opt",
        "group": "win11_2526",
        "title": "Оптимизация доставки без P2P-раздачи",
        "title_en": "Delivery Optimization without P2P sharing",
        "desc": "Отключает P2P-раздачу обновлений, оставляя только HTTP "
                "(DownloadMode=0) официальной политикой "
                "DeliveryOptimization/DODownloadMode. Windows 11 25H2/26H2 "
                "(build 26200+), нужны права администратора.",
        "desc_en": "Disables P2P update sharing and uses HTTP only "
                   "(DownloadMode=0) via the official "
                   "DeliveryOptimization/DODownloadMode policy. Windows 11 "
                   "25H2/26H2 (build 26200+), administrator rights required.",
        "admin": True,
        "min_build": 26200,
        "apply": _opt_win11_delivery_opt,
    },
    {
        "key": "win11_reserved_storage",
        "group": "win11_2526",
        "title": "Отключить зарезервированное хранилище (DISM, ~7 ГБ)",
        "title_en": "Disable reserved storage (DISM, ~7 GB)",
        "desc": "Освобождает зарезервированное хранилище (~7 ГБ) штатной "
                "командой DISM Set-ReservedStorageState /State:Disabled (не "
                "реестр). Windows 11 25H2/26H2 (build 26200+), нужны права "
                "администратора; откат включает состояние обратно. Может "
                "потребоваться перезагрузка.",
        "desc_en": "Frees reserved storage (~7 GB) with the official DISM "
                   "Set-ReservedStorageState /State:Disabled command (not the "
                   "registry). Windows 11 25H2/26H2 (build 26200+), "
                   "administrator rights required; undo re-enables it. A "
                   "reboot may be needed.",
        "admin": True,
        "min_build": 26200,
        "apply": _opt_win11_reserved_storage,
    },
]

# Безопасные по умолчанию (включаются при запуске «Отметить безопасные»).
SAFE_DEFAULT_KEYS = ["telemetry", "advertising", "search_suggest",
                     "background", "gamedvr", "startup_delay",
                     "visualfx", "widgets_copilot"]


def get_optimization(key: str):
    """Возвращает пункт оптимизации по ключу (или None)."""
    for item in OPTIMIZATIONS:
        if item["key"] == key:
            return item
    return None


def create_system_restore_point(desc: str = "Swept optimization") -> tuple:
    """
    Создаёт точку восстановления системы через PowerShell Checkpoint-Computer.

    Возвращает (ok, message). Требует прав администратора — без них Windows
    откажет, и мы об этом честно сообщаем (не «падаем»).
    """
    if winreg is None:
        return False, i18n.t("opt.not_windows")
    ps = system_tool("powershell.exe", "WindowsPowerShell", "v1.0")
    # The description is interpolated into a double-quoted PowerShell string,
    # so neutralise double quotes, backticks (escape char) and $ (variable
    # expansion) to keep the command intact and injection-free. Braces are NOT
    # special inside a PowerShell double-quoted string, and str.format()/%-style
    # would itself choke on stray "{" or "}", so we concatenate instead.
    safe_desc = re.sub(r'["`$]', "'", str(desc))
    script = ('Checkpoint-Computer -Description "' + safe_desc +
              '" -RestorePointType "MODIFY_SETTINGS"')
    code, out = _run([ps, "-NoProfile", "-NonInteractive", "-Command", script],
                     timeout=120)
    if code == 0:
        return True, ""
    text = (out or "").strip()
    if _denied_in_text(text):
        return False, admin_required_message()
    return False, (text[:200] or i18n.t("opt.restore_fail"))


def _ensure_restore_point(on_log=None) -> None:
    """Создаёт точку восстановления перед изменениями и логирует итог."""
    if on_log:
        on_log(i18n.t("opt.restore_creating"))
    ok, rmsg = create_system_restore_point()
    if on_log:
        if ok:
            on_log(i18n.t("opt.restore_ok"))
        else:
            on_log(i18n.t("opt.restore_skip", rmsg) if rmsg
                   else i18n.t("opt.restore_skip_no_admin"))


def apply_optimizations(keys, on_log=None, on_status=None,
                        stop_event=None, on_progress=None,
                        on_item_start=None, on_item_done=None,
                        create_restore_point: bool = True) -> dict:
    """
    Применяет выбранные оптимизации.

    keys — список ключей из OPTIMIZATIONS.
    Возвращает статистику:
        {'done': [...], 'skipped': [...], 'unsupported': [...],
         'failed': [...], 'details': [(key, kind, reason), ...]}

    Колбэки для интерфейса:
        on_progress(done, total)         — общий прогресс;
        on_item_start(key, index, total) — начинаем пункт (можно показать «3 из 8»);
        on_item_done(key, kind, reason)  — итог пункта: done/skipped/unsupported/failed.

    Разделение важно для интерфейса: «нет прав администратора» лечится
    перезапуском с повышением, «Windows защищает значение» — нет, а ошибка
    требует разбирательства. Раньше всё это сваливалось в «ошибки» или
    выдавалось за нехватку прав.
    """
    info = get_windows_info()
    if on_log:
        on_log("")
        on_log(i18n.t("opt.os", info["display"], info["build"],
                      info["edition"] or "—"))
        on_log(i18n.t("opt.items_count", len(keys)))

    items = [get_optimization(key) for key in keys]
    # Безопасность: перед изменениями создаём точку восстановления системы
    # (нужны права администратора; без них — просто предупреждаем, не падаем).
    if create_restore_point:
        _ensure_restore_point(on_log)
    return _run_items([item for item in items if item],
                      on_log=on_log, on_status=on_status,
                      stop_event=stop_event, on_progress=on_progress,
                      on_item_start=on_item_start, on_item_done=on_item_done,
                      os_info=info)


def _run_items(items, on_log=None, on_status=None, stop_event=None,
               on_progress=None, on_item_start=None, on_item_done=None,
               os_info=None) -> dict:
    """
    Общий движок применения настроек.

    Каждый пункт запускается через свой "apply", а итог классифицируется как
    done/skipped/unsupported/failed; тексты итога — из i18n. Перед вызовом
    этого движка apply_optimizations уже создаёт точку восстановления системы.

    Разделение итогов важно для интерфейса: «нет прав администратора» лечится
    перезапуском с повышением, «Windows защищает значение» — нет, а ошибка
    требует разбирательства. Раньше всё это сваливалось в «ошибки» или
    выдавалось за нехватку прав.
    """
    stats = {"done": [], "skipped": [], "unsupported": [], "failed": [], "details": []}
    if winreg is None:
        if on_log:
            on_log(i18n.t("opt.not_windows"))
        return stats
    if os_info is None:
        os_info = get_windows_info()
    build = int(os_info.get("build") or 0)

    total = len(items)
    for index, item in enumerate(items, start=1):
        key = item["key"]
        if stop_event is not None and stop_event.is_set():
            if on_log:
                on_log(i18n.t("log.opt_stopped"))
            break
        if on_progress:
            on_progress(index, total)
        if on_item_start:
            on_item_start(key, index, total)
        if on_status:
            on_status(i18n.t("opt.applying_step",
                             index, total, i18n.fld(item, "title")))
        if on_log:
            on_log("")
            on_log(i18n.t("log.opt_item",
                          i18n.fld(item, "title"),
                          i18n.t("opt.admin_suffix") if item["admin"] else ""))
        # Гейт по сборке Windows: пункт не запускается (и не пишет в журнал),
        # если текущая сборка ниже min_build или выше max_build. build=0
        # (не Windows / версия не определилась) тоже считается неподходящим.
        min_build = item.get("min_build")
        max_build = item.get("max_build")
        too_old = min_build is not None and build < int(min_build)
        too_new = max_build is not None and build > int(max_build)
        if too_old or too_new:
            if too_old:
                reason = i18n.t("opt.need_build", min_build)
            else:
                reason = i18n.t("opt.need_build_max", max_build)
            kind = "unsupported"
            stats["unsupported"].append(key)
            if on_log:
                on_log(i18n.t("log.opt_unsupported"))
                on_log("  " + reason)
            stats["details"].append((key, kind, reason))
            if on_item_done:
                on_item_done(key, kind, reason)
            continue
        action = item["apply"]
        # Снимок прежних значений собирается вокруг самого действия: всё, что
        # пункт успел записать, попадёт в журнал — включая частичный результат
        # упавшего пункта, иначе такие правки нельзя было бы вернуть.
        _journal_begin(key)
        try:
            ok, msg = action()
        except Exception as exc:
            ok, msg = False, repr(exc)
        finally:
            _journal_end()
        if ok:
            kind = "done"
            stats["done"].append(key)
            if on_log:
                on_log(i18n.t("log.opt_ok"))
        elif is_admin_required(msg):
            kind = "skipped"
            stats["skipped"].append(key)
            if on_log:
                on_log(i18n.t("log.opt_skipped"))
        elif is_key_protected(msg):
            kind = "unsupported"
            stats["unsupported"].append(key)
            if on_log:
                on_log(i18n.t("log.opt_unsupported"))
        else:
            kind = "failed"
            stats["failed"].append(key)
            if on_log:
                on_log(i18n.t("log.opt_failed",
                              (msg or i18n.t("log.opt_unknown"))[:300]))
        stats["details"].append((key, kind, msg))
        if on_item_done:
            on_item_done(key, kind, msg)

    if on_progress:
        on_progress(total, total)
    if on_status:
        on_status(i18n.t("status.done"))
    return stats


def result_summary(stats: dict) -> str:
    """
    Итоговая строка для журнала и диалога: счётчики + названия проблемных
    пунктов с причиной. Одни цифры («Пропущено: 1») ничего не объясняют.
    """
    text = i18n.t("log.opt_result",
                  len(stats.get("done", [])),
                  len(stats.get("skipped", [])),
                  len(stats.get("unsupported", [])),
                  len(stats.get("failed", [])))
    lines = []
    for key, kind, reason in stats.get("details", []):
        if kind == "done":
            continue
        item = get_optimization(key)
        title = i18n.fld(item, "title") if item else key
        lines.append(i18n.t("log.opt_detail", title,
                            (reason or i18n.t("log.opt_unknown"))[:200]))
    if lines:
        text += "\n" + "\n".join(lines)
    return text


# ---------------------------------------------------------------------------
# Командная строка
# ---------------------------------------------------------------------------

def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(
        description="Безопасная оптимизация Windows 10/11 (только настройки).")
    parser.add_argument("--list", action="store_true", help="показать доступные пункты")
    parser.add_argument("--apply", metavar="KEYS",
                        help="применить пункты через запятую (например: telemetry,advertising)")
    parser.add_argument("--all", action="store_true", help="применить все пункты")
    parser.add_argument("--journal", action="store_true",
                        help="показать снимки: какие пункты можно отменить")
    parser.add_argument("--undo", metavar="KEYS",
                        help="отменить пункты через запятую (вернуть прежние значения)")
    parser.add_argument("--undo-all", action="store_true",
                        help="отменить все пункты, для которых есть снимок")
    args = parser.parse_args(argv)

    info = get_windows_info()
    version_suffix = " {}".format(info["version"]) if info.get("version") else ""
    print("ОС: {}{} (build {}) | редакция: {}".format(
        info["display"], version_suffix, info["build"],
        info["edition"] or "—"))

    if args.list:
        for item in OPTIMIZATIONS:
            mark = ""
            if item.get("min_build") is not None:
                mark = "  (build >= {})".format(item["min_build"])
            if item.get("max_build") is not None:
                mark += "  (build <= {})".format(item["max_build"])
            print("  {:<16} [{}]  {}{}".format(
                item["key"], "админ" if item["admin"] else "польз.",
                item["title"], mark))
        return 0

    if args.journal:
        snapshot = journal_snapshot()
        if not snapshot:
            print("Снимков нет — откатывать нечего.")
            return 0
        for key, info_snap in snapshot.items():
            item = get_optimization(key)
            title = item["title"] if item else key
            print("  {:<16} {:>3} знач.  {}  {}".format(
                key, info_snap["count"], info_snap.get("at") or "—", title))
        return 0

    if args.undo or args.undo_all:
        if args.undo_all:
            keys = list(journal_snapshot())
        else:
            raw = [k.strip() for k in args.undo.split(",") if k.strip()]
            keys = [k for k in raw if journal_has(k)]
            missing = [k for k in raw if not journal_has(k)]
            if missing:
                print("Нет снимка (пропущены): " + ", ".join(missing))
        if not keys:
            print("Нечего отменять.")
            return 2
        total_restored = total_failed = 0
        for key in keys:
            restored, failed, error = undo_optimization(key, on_log=print)
            total_restored += restored
            total_failed += failed
            if error and failed:
                print("  [{}] {}".format(key, error))
        print("\nВозвращено значений: {} | не удалось: {}".format(
            total_restored, total_failed))
        return 0 if not total_failed else 1

    if args.apply or args.all:
        if args.all:
            keys = [i["key"] for i in OPTIMIZATIONS]
        else:
            raw = [k.strip() for k in args.apply.split(",") if k.strip()]
            unknown = [k for k in raw if get_optimization(k) is None]
            if unknown:
                print("Неизвестные пункты (пропущены): " + ", ".join(unknown))
            keys = [k for k in raw if get_optimization(k) is not None]
            if not keys:
                print("Нечего применять.")
                return 2
        res = apply_optimizations(keys)
        print("\nВыполнено: {} | Пропущено (нет прав): {} | "
              "Недоступно в этой сборке: {} | Ошибки: {}".format(
                  len(res["done"]), len(res["skipped"]),
                  len(res["unsupported"]), len(res["failed"])))
        print(result_summary(res))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
