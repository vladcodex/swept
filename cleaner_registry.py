#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
r"""
cleaner_registry.py — правила RegKey из winapp2.ini.

Формат
------
    RegKey1=HKCU\Software\Vendor\App\MRU          — удалить ключ (если пуст)
    RegKey2=HKCU\Software\Vendor\App|LastFolder    — удалить одно значение
    RegKey3=HKCU\Software\Vendor\App|RECURSE       — вычистить подразделы
    RegKey4=HKCU\Software\Vendor\App|RECURSE|REMOVESELF — и сам ключ тоже

Почему отдельный модуль: удаление из реестра необратимо, и его нельзя
пропускать через код удаления файлов — там белый список путей, а здесь нужны
свои ограничения. Что здесь гарантируется:

* только HKCU, HKLM и HKU\SID; HKLM/HKU — лишь при правах администратора;
* запрещённые ветки (SYSTEM, Policies, Run/RunOnce, Shell Folders и т.д.)
  не трогаются никогда, вместе со своими подразделами; запрещены и их
  РОДИТЕЛИ — иначе рекурсивная чистка удалила бы защищённую ветку сверху;
* без флага RECURSE ключ со подразделами не трогается вовсе; каждый
  подраздел при RECURSE дополнительно проходит allowed();
* слишком короткие пути («Software», «Software\Microsoft») отбрасываются;
* перед каждым удалением пишутся ДВЕ резервные копии: JSONL (точные данные)
  и .reg (готов к импорту regedit), причём обе до изменения реестра;
* «только сканирование» не пишет в реестр вообще;
* любая ошибка winreg — счётчик errors, а не исключение наружу.

Правила из чужого ini считаются враждебным вводом: всё, что не прошло
проверку, молча пропускается с записью в журнал.
"""

from __future__ import annotations

import json
import os
import re
import sys

import cleaner_i18n as i18n
import cleaner_safeio as safeio

try:  # pragma: no cover - на не-Windows реестра нет
    import winreg
except ImportError:  # pragma: no cover
    winreg = None

IS_WINDOWS = sys.platform == "win32" and winreg is not None

_ROOTS = (
    "HKCU", "HKLM", "HKCR", "HKU", "HKCC",
)
_ROOT_HANDLES = {
    "HKCU": getattr(winreg, "HKEY_CURRENT_USER", None) if winreg else None,
    "HKLM": getattr(winreg, "HKEY_LOCAL_MACHINE", None) if winreg else None,
    # HKU допустим, но только с SID-подключом и только с правами админа:
    # чужие кусты реестра обычному пользователю изменять нельзя.
    "HKU": getattr(winreg, "HKEY_USERS", None) if winreg else None,
}
_ALLOWED_ROOTS = ("HKCU", "HKLM", "HKU")
_SID_RE = re.compile(r"^S-\d-\d+(?:-\d+){2,}$", re.I)

# Ветки, удаление которых ломает загрузку, вход в систему или политики.
# Проверяется по префиксу для полного пути «ROOT\путь» (без учёта регистра).
_DENY = (
    "HKLM\\SYSTEM",
    "HKLM\\SECURITY",
    "HKLM\\SAM",
    "HKLM\\SOFTWARE\\CLASSES",
    "HKLM\\SOFTWARE\\POLICIES",
    "HKLM\\SOFTWARE\\MICROSOFT\\WINDOWS NT",
    "HKLM\\SOFTWARE\\MICROSOFT\\WINDOWS\\CURRENTVERSION\\COMPONENT BASED SERVICING",
    "HKLM\\SOFTWARE\\MICROSOFT\\WINDOWS\\CURRENTVERSION\\RUN",
    "HKLM\\SOFTWARE\\MICROSOFT\\WINDOWS\\CURRENTVERSION\\EXPLORER",
    "HKLM\\SOFTWARE\\MICROSOFT\\WINDOWS\\CURRENTVERSION\\UNINSTALL",
    "HKCU\\CONTROL PANEL",
    "HKCU\\ENVIRONMENT",
    "HKCU\\KEYBOARD LAYOUT",
    "HKCU\\SOFTWARE\\CLASSES",
    "HKCU\\SOFTWARE\\POLICIES",
    "HKCU\\SOFTWARE\\MICROSOFT\\WINDOWS\\CURRENTVERSION\\RUN",
    "HKCU\\SOFTWARE\\MICROSOFT\\WINDOWS\\CURRENTVERSION\\POLICIES",
    "HKCU\\SOFTWARE\\MICROSOFT\\WINDOWS\\CURRENTVERSION\\EXPLORER\\SHELL FOLDERS",
    "HKCU\\SOFTWARE\\MICROSOFT\\WINDOWS\\CURRENTVERSION\\EXPLORER\\USER SHELL FOLDERS",
    "HKCU\\SOFTWARE\\MICROSOFT\\WINDOWS\\CURRENTVERSION\\EXPLORER",
    "HKCU\\SOFTWARE\\MICROSOFT\\WINDOWS\\CURRENTVERSION\\UNINSTALL",
    "HKCU\\SOFTWARE\\MICROSOFT\\WINDOWS NT",
)
# Корень настроек самой программы Swept: ни саму ветку, ни любые её
# подразделы трогать нельзя — там лежат и значения настроек, и данные
# пользователя, и удаление любой части дерева может сломать приложение.
_DENY_SWEPT = ("HKLM\\SOFTWARE\\SWEPT", "HKCU\\SOFTWARE\\SWEPT")

_DENIED_ROOT_HINT = ("HKCR", "HKCC")

# Защищённые «хвосты» путей под SID'ом в HKU. Получаем их из HKCU-списка,
# чтобы не держать два независимых чёрных списка и не разойтись при правке.
_HKU_DENY_TAILS = tuple(
    prefix.split("\\", 1)[1] for prefix in _DENY
    if prefix.startswith("HKCU\\")
) + ("SOFTWARE\\MICROSOFT", "SOFTWARE\\SWEPT")

# Полный список защищённых веток. Он же используется для проверки РОДИТЕЛЕЙ:
# правило «HKCU\Software\Microsoft\Windows\CurrentVersion» само по себе не
# совпадает ни с одним запрещённым префиксом, но _delete_tree рекурсивно
# вычистил бы из него и Run, и Explorer, и Uninstall. Поэтому опасно не только
# «попасть внутрь» защищённой ветки, но и «накрыть» её сверху.
_PROTECTED_PREFIXES = _DENY + _DENY_SWEPT + ("HKLM\\SOFTWARE\\MICROSOFT",)

# Ограничение на обход ключа: чужое правило не должно заставить нас
# рекурсивно удалить тысячи подразделов.
_MAX_SUBKEYS = 64
_MAX_VALUES = 256
_MIN_PATH_PARTS = 2
# Глубина резервной копии дерева ключа (совпадает с глубиной _delete_tree).
_MAX_DUMP_DEPTH = 4


def parse_reg_key(value: str) -> dict | None:
    """
    Разбирает одну строку RegKey.

    Возвращает {"root", "path", "value", "kind", "recurse", "remove_self"}
    либо None, если строка не похожа на путь к реестру.
    """
    raw = (value or "").strip().strip('"')
    if not raw:
        return None
    parts = [item.strip() for item in raw.split("|")]
    full = parts[0].replace("/", "\\").strip("\\")
    if "\\" not in full:
        return None
    root, _, path = full.partition("\\")
    root = root.upper()
    if root not in _ROOTS or not path:
        return None
    segments = [item.strip() for item in path.split("\\") if item.strip()]
    if (len(segments) < _MIN_PATH_PARTS or any(ch in full for ch in "*?")
            or any(item in (".", "..") for item in segments)):
        return None

    value_name = ""
    recurse = remove_self = False
    for extra in parts[1:]:
        upper = extra.upper()
        if upper == "RECURSE":
            recurse = True
        elif upper in ("REMOVESELF", "REMOVE SELF"):
            remove_self = True
        elif upper in ("FORCE", "WOW6432", "32", "64"):
            continue
        elif extra and not value_name:
            value_name = extra
    return {
        "root": root,
        "path": "\\".join(segments),
        "value": value_name,
        "kind": "value" if value_name else "key",
        "recurse": recurse,
        "remove_self": remove_self,
    }


def full_path(rule: dict) -> str:
    """Полный путь вида HKCU\\Software\\... (для проверок и журнала)."""
    return "{}\\{}".format(rule.get("root", ""), rule.get("path", ""))


# Редиректор 32-битного представления. Один и тот же ключ открывается как
# HKLM\SOFTWARE\Microsoft\... и как HKLM\SOFTWARE\WOW6432Node\Microsoft\...,
# но строковые проверки видят разные пути: правило вида
# "HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run|..." не
# совпадало ни с одним запрещённым префиксом и удаляло элементы автозапуска,
# которые чёрный список закрывает в 64-битном виде.
_WOW_NODE = "\\WOW6432NODE\\"


def canon_for_check(path: str) -> str:
    """Путь для сверки с чёрным списком: верхний регистр, без WOW6432Node.

    Заменяются все вхождения, а не одно: вложенный редиректор встречается
    (например SOFTWARE\\WOW6432Node\\Classes\\WOW6432Node\\...), и одного
    прохода replace было бы достаточно только для «простого» случая.
    """
    text = str(path or "").upper()
    while _WOW_NODE in text:
        text = text.replace(_WOW_NODE, "\\")
    return text


def allowed(rule: dict, elevated: bool = False) -> tuple[bool, str]:
    """Можно ли вообще трогать эту ветку. Возвращает (да/нет, причина)."""
    if not isinstance(rule, dict):
        return False, "bad rule"
    root = rule.get("root")
    if root in _DENIED_ROOT_HINT:
        return False, "root {} is not supported".format(root)
    if root not in _ALLOWED_ROOTS:
        return False, "unknown registry root {}".format(root)
    if root in ("HKLM", "HKU") and not elevated:
        return False, "{} needs administrator rights".format(root)
    if root == "HKU":
        segments = [part for part in rule.get("path", "").split("\\") if part]
        if len(segments) < 3 or not _SID_RE.match(segments[0]):
            return False, "HKU needs a SID subkey and a path below it"
        tail = canon_for_check("\\".join(segments[1:]))
        for denied in _HKU_DENY_TAILS:
            if (tail == denied or tail.startswith(denied + "\\")
                    or denied.startswith(tail + "\\")):
                return False, "protected branch"
    path = canon_for_check(full_path(rule))
    # HKLM\SOFTWARE\Microsoft целиком запрещён: это ядро системы, а не мусор.
    if path.startswith("HKLM\\SOFTWARE\\MICROSOFT\\") or path == "HKLM\\SOFTWARE\\MICROSOFT":
        return False, "protected system branch"
    for prefix in _DENY_SWEPT:
        if path == prefix or path.startswith(prefix + "\\"):
            return False, "Swept settings"
        if prefix.startswith(path + "\\"):
            return False, "parent of Swept settings"
    for prefix in _PROTECTED_PREFIXES:
        if path == prefix or path.startswith(prefix + "\\"):
            return False, "protected branch"
        # Родитель защищённой ветки не менее опасен: удаление ключа по
        # такому правилу рекурсивно забирает с собой и её саму.
        if prefix.startswith(path + "\\"):
            return False, "parent of a protected branch"
    if len(rule.get("path", "").split("\\")) < _MIN_PATH_PARTS:
        return False, "path is too shallow"
    return True, ""


def _open(rule: dict, access):
    """Открывает ключ правила. Возвращает (handle, причина) — без исключений."""
    if not IS_WINDOWS:
        return None, "not Windows"
    handle = _ROOT_HANDLES.get(rule["root"])
    try:
        return winreg.OpenKey(handle, rule["path"], 0, access), ""
    except OSError as exc:
        return None, str(exc)


def _dump_key(handle, depth: int = 0) -> dict:
    """Содержимое ключа для резервной копии.

    Раньше подразделы сохранялись только как список имён: после RECURSE
    из такого журнала нельзя было восстановить ни одного значения внутри
    них, хотя модуль обещает полную резервную копию. Теперь каждый подраздел
    несёт собственное содержимое (с ограничением глубины и числа записей,
    чтобы чужое правило не раздуло журнал).
    """
    values, subkeys = [], []
    try:
        count = winreg.QueryInfoKey(handle)[1]
        for index in range(min(count, _MAX_VALUES)):
            try:
                name, data, kind = winreg.EnumValue(handle, index)
            except OSError:
                break
            values.append({"name": name, "type": int(kind),
                           "data": _safe_data(data)})
    except (OSError, ValueError):
        pass
    try:
        count = winreg.QueryInfoKey(handle)[0]
        for index in range(min(count, _MAX_SUBKEYS)):
            try:
                name = winreg.EnumKey(handle, index)
            except OSError:
                break
            item = {"name": name}
            if depth < _MAX_DUMP_DEPTH:
                try:
                    with winreg.OpenKey(
                            handle, name, 0,
                            getattr(winreg, "KEY_READ", 0x20019)) as sub:
                        item["contents"] = _dump_key(sub, depth + 1)
                except OSError:
                    pass  # нет доступа — сохраняем хотя бы имя
            subkeys.append(item)
    except (OSError, ValueError):
        pass
    return {"values": values, "subkeys": subkeys}


def _safe_data(data) -> str:
    """Данные значения в виде строки: json их не всегда переваривает."""
    if isinstance(data, bytes):
        return "hex:" + data.hex()
    if isinstance(data, (list, tuple)):
        return repr(list(data))
    return str(data)


def backup_dir() -> str:
    """Каталог для резервных копий: рядом с программой или в %LOCALAPPDATA%."""
    try:
        import cleaner_settings
        portable = cleaner_settings.is_portable()
    except Exception:  # pragma: no cover
        portable = False
    if portable:
        if getattr(sys, "frozen", False):
            return os.path.dirname(sys.executable)
        return os.path.dirname(os.path.abspath(__file__))
    return os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Swept")


def _reg_escape(text: str) -> str:
    """Экранирование имени/строки в синтаксисе .reg."""
    return str(text).replace("\\", "\\\\").replace('"', '\\"')


def _reg_value_line(name: str, type_id: int, data) -> str:
    """Одна строка ``имя=данные`` в .reg."""
    key = "@" if not name else '"{}"'.format(_reg_escape(name))
    try:
        type_id = int(type_id)
    except (TypeError, ValueError):
        type_id = 1
    text = str(data)
    # _safe_data складывает bytes как "hex:<hex>". Для строковых типов
    # превращаем их обратно в текст, иначе .reg восстановит мусор.
    if type_id in (1, 2) and text.startswith("hex:"):
        try:
            text = bytes.fromhex(text[4:]).decode("utf-16-le", "replace").rstrip("\x00")
        except ValueError:
            pass
    if type_id == 4:  # REG_DWORD
        try:
            number = int(text, 0) if text.lower().startswith("0x") else int(text)
        except ValueError:
            number = 0
        return "{}=dword:{:08x}".format(key, number & 0xFFFFFFFF)
    if type_id in (3, 7, 11) or text.startswith("hex:"):
        hex_text = text[4:] if text.startswith("hex:") else text
        pairs = [hex_text[index:index + 2]
                 for index in range(0, len(hex_text), 2)]
        prefix = {3: "hex:", 7: "hex(7):", 11: "hex(b):"}.get(type_id, "hex:")
        return "{}={}{}".format(key, prefix, ",".join(pairs))
    return '{}="{}"'.format(key, _reg_escape(text))


def _reg_lines(entry: dict) -> list[str]:
    """Превращает одну запись журнала в блок строк .reg."""
    root = entry.get("root") or ""
    path = entry.get("path") or ""
    if root not in _ROOT_HANDLES or not path:
        return []
    # Один обратный слэш: в .reg разделитель пути не экранируется. Раньше
    # здесь стояло "\\\\", и заголовок получался "[HKCU\\Software\\Vendor]":
    # regedit такой файл либо не принимает, либо создаёт пустые уровни.
    out = ["[{}\\{}]".format(root, path)]
    if entry.get("kind") == "value":
        out.append(_reg_value_line(entry.get("value", ""),
                                   entry.get("type", 1),
                                   entry.get("data", "")))
        out.append("")
        return out
    contents = entry.get("contents") or {}

    def walk(reg_path: str, node: dict, depth: int) -> None:
        if depth > _MAX_DUMP_DEPTH:
            return
        out.append("[{}]".format(reg_path))
        for value in node.get("values") or []:
            out.append(_reg_value_line(value.get("name", ""),
                                       value.get("type", 1),
                                       value.get("data", "")))
        out.append("")
        for subkey in node.get("subkeys") or []:
            child = subkey.get("contents") or {}
            if child:
                walk(reg_path + "\\" + str(subkey.get("name", "")),
                     child, depth + 1)

    walk("{}\\{}".format(root, path), contents, 0)
    return out


class Backup:
    """Две синхронные копии: JSONL (машиночитаемый) и .reg (импортируемый).

    Оба файла пишутся ДО удаления: если сделать .reg только в конце,
    сбой между удалением и записью оставил бы пользователя без копии.
    """

    def __init__(self, path: str | None = None):
        # Один перезаписываемый файл вместо десятков registry-backup-<метка>:
        # пользователь просил не плодить бэкапы. Полный снимок по требованию
        # делает отдельная кнопка в GUI, а здесь остаётся последняя страховка
        # непосредственно перед удалением записей.
        self.path = path or os.path.join(
            backup_dir(), "registry-backup.jsonl")
        self.reg_path = os.path.splitext(self.path)[0] + ".reg"
        self._ready = False
        # Записи этого прогона держим в памяти: файл переписывается целиком
        # через временный и подменяется атомарно (см. safeio.atomic_writer).
        # Дописывание в файл по фиксированному пути опасно тем, что в каталоге
        # рядом с программой файл может быть ссылкой: админ дописал бы в чужой
        # файл. Перезапись целиком заодно убирает риск «половины журнала».
        self._entries: list[dict] = []
        # Файл НЕ трогаем до первой реальной записи: одно только создание
        # объекта (в том числе в режиме анализа) не должно стирать прошлую
        # страховку. Новый прогон начинается с первой записи ниже.

    def write(self, entry: dict) -> None:
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            if not self._ready:
                # Первая запись нового прогона перезаписывает старый журнал,
                # последующие только дополняют его. Пока записи не было, файл
                # прошлой очистки остаётся нетронутым.
                self._entries = []
            self._entries.append(entry)
            with safeio.atomic_writer(self.path, encoding="utf-8") as handle:
                for item in self._entries:
                    handle.write(json.dumps(item, ensure_ascii=False,
                                            default=str) + "\n")
            self._ready = True
            self.export_reg()
        except OSError:
            # Резервная копия — обязательное условие удаления. Если записать
            # её некуда, удалять нельзя: вызывающая сторона это увидит.
            raise

    def write_all(self, entries) -> None:
        """Перезаписывает журнал целиком — полный снимок по требованию.

        Отдельный метод нужен кнопке «бэкап»: она собирает все известные
        записи разом, а не по одной. Запись идёт через временный файл, поэтому
        ссылка на месте журнала запись не уведёт.
        """
        self._entries = [item for item in (entries or [])
                         if isinstance(item, dict)]
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with safeio.atomic_writer(self.path, encoding="utf-8") as handle:
                for item in self._entries:
                    handle.write(json.dumps(item, ensure_ascii=False,
                                            default=str) + "\n")
        except OSError:
            raise
        self._ready = bool(self._entries)
        self.export_reg()

    def export_reg(self) -> str:
        """Пересоздаёт .reg из журнала. Возвращает путь к файлу."""
        lines = ["Windows Registry Editor Version 5.00", ""]
        for entry in self._entries:
            if isinstance(entry, dict):
                lines.extend(_reg_lines(entry))
        with safeio.atomic_writer(self.reg_path, encoding="utf-16",
                                  newline="") as handle:
            handle.write("\r\n".join(lines) + "\r\n")
        return self.reg_path

    @property
    def ready(self) -> bool:
        return self._ready


def scan(rules, elevated: bool = False) -> list:
    """Существующие цели правил (без единой записи в реестр)."""
    found = []
    for rule in rules or []:
        ok, _reason = allowed(rule, elevated)
        if not ok:
            continue
        handle, _err = _open(rule, getattr(winreg, "KEY_READ", 0x20019))
        if handle is None:
            continue
        try:
            if rule["kind"] == "value":
                try:
                    winreg.QueryValueEx(handle, rule["value"])
                except OSError:
                    continue
            found.append(dict(rule))
        finally:
            winreg.CloseKey(handle)
    return found


def _delete_tree(handle, rule: dict, elevated: bool = False,
                 depth: int = 0) -> int:
    """Удаляет подразделы ключа. Возвращает число удалённых.

    Имена собираются заранее: если какой-то подраздел защищён, его нужно
    ПРОПУСТИТЬ, а повторный EnumKey(handle, 0) вернул бы его снова и цикл
    стал бы бесконечным. Каждый подраздел дополнительно проверяется
    allowed() — защита не должна зависеть только от проверки родителя.
    """
    if depth >= 4:  # чужое правило не должно уводить рекурсию вглубь
        return 0
    names = []
    try:
        count = min(winreg.QueryInfoKey(handle)[0], _MAX_SUBKEYS)
        for index in range(count):
            try:
                names.append(winreg.EnumKey(handle, index))
            except OSError:
                break
    except (OSError, ValueError):
        return 0
    removed = 0
    for name in names:
        child = dict(rule)
        child["path"] = rule["path"] + "\\" + name
        child["kind"] = "key"
        if not allowed(child, elevated)[0]:
            continue
        try:
            with winreg.OpenKey(handle, name, 0,
                               getattr(winreg, "KEY_ALL_ACCESS", 0xF003F)) as sub:
                removed += _delete_tree(sub, child, elevated, depth + 1)
            winreg.DeleteKey(handle, name)
            removed += 1
        except OSError:
            continue
    return removed


def apply(rules, dry_run: bool = False, elevated: bool = False,
          on_log=None, backup: Backup | None = None,
          stop_event=None) -> dict:
    """
    Применяет правила RegKey одной категории.

    Возвращает {"removed", "skipped", "errors", "backup"}. При dry_run=True
    в реестр и в файл резервной копии не пишется ничего: анализ должен быть
    чтением, а не скрытой перезаписью прошлой страховки.
    """
    stats = {"removed": 0, "skipped": 0, "errors": 0,
             "backup": "", "backup_reg": ""}

    def log(text):
        if on_log:
            on_log(text)

    if not IS_WINDOWS:
        return stats
    if backup is None and not dry_run:
        backup = Backup()
    for rule in rules or []:
        if stop_event is not None and stop_event.is_set():
            break
        ok, reason = allowed(rule, elevated)
        if not ok:
            stats["skipped"] += 1
            # Причина приходит технической строкой; в журнал её отдаём
            # переведённой — иначе без прав администратора посреди русского
            # текста появлялось «HKLM needs administrator rights».
            log("  [!] {} — {}".format(full_path(rule),
                                       i18n.reg_reason(reason)))
            continue
        handle, err = _open(rule, getattr(winreg, "KEY_READ", 0x20019))
        if handle is None:
            stats["skipped"] += 1
            continue
        try:
            entry = {"root": rule["root"], "path": rule["path"],
                     "kind": rule["kind"], "value": rule["value"]}
            if rule["kind"] == "value":
                try:
                    data, kind = winreg.QueryValueEx(handle, rule["value"])
                except OSError:
                    stats["skipped"] += 1
                    continue
                entry["data"] = _safe_data(data)
                entry["type"] = int(kind)
            else:
                entry["contents"] = _dump_key(handle)
        finally:
            winreg.CloseKey(handle)

        if not dry_run:
            try:
                backup.write(entry)
            except OSError as exc:
                stats["errors"] += 1
                log("  [!] {} — нет резервной копии: {}".format(full_path(rule), exc))
                continue
            stats["backup"] = backup.path
            stats["backup_reg"] = backup.reg_path

        if dry_run:
            stats["skipped"] += 1
            log("  [dry] {}".format(full_path(rule)))
            continue

        recurse = bool(rule.get("recurse"))
        remove_self = bool(rule.get("remove_self"))
        if rule["kind"] == "key" and not recurse:
            # Обычный RegKey (без RECURSE) по спецификации winapp2.ini
            # удаляет сам ключ, но НЕ вычищает его подразделы. Раньше тут
            # безусловно вызывался _delete_tree: одно короткое правило из
            # чужого ini удаляло всё дерево вместе с защищёнными ветками.
            remove_self = True
            if (entry.get("contents") or {}).get("subkeys"):
                # Windows всё равно не даст удалить непустой ключ; честно
                # говорим «пропущено» вместо загадочной ошибки доступа.
                stats["skipped"] += 1
                log("  [!] {} — key has subkeys (add |RECURSE to remove them)"
                    .format(full_path(rule)))
                continue
        try:
            if rule["kind"] == "value":
                with winreg.OpenKey(_ROOT_HANDLES[rule["root"]], rule["path"], 0,
                                   getattr(winreg, "KEY_SET_VALUE", 0x2)) as target:
                    winreg.DeleteValue(target, rule["value"])
            else:
                if recurse:
                    with winreg.OpenKey(
                            _ROOT_HANDLES[rule["root"]], rule["path"], 0,
                            getattr(winreg, "KEY_ALL_ACCESS", 0xF003F)) as target:
                        _delete_tree(target, rule, elevated)
                if remove_self:
                    winreg.DeleteKey(_ROOT_HANDLES[rule["root"]], rule["path"])
            stats["removed"] += 1
            log("  [reg] {}".format(full_path(rule)))
        except PermissionError as exc:
            # Занятый/защищённый ключ — не ошибка правила и не повод прерывать
            # остальные: пропускаем с внятной причиной в журнале.
            stats["skipped"] += 1
            log("  [!] {} — нет прав: {}".format(full_path(rule), exc))
        except OSError as exc:
            stats["errors"] += 1
            log("  [!] {} — {}".format(full_path(rule), exc))
    return stats
