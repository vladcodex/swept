#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""Один ручной бэкап Swept: настройки + правила + реестр.

Папка бэкапа фиксированная — ``<данные Swept>\\Swept-Backup``. Повторное
нажатие перезаписывает только известные файлы внутри неё, поэтому копии
не накапливаются. Все операции — только чтение/original copy; реестр не
изменяется.
"""
from __future__ import annotations

import datetime
import json
import os

import cleaner_apps as apps
import cleaner_core as core
import cleaner_registry as registry
import cleaner_safeio as safeio
import cleaner_settings as settings
from cleaner_version import VERSION

INFO_FILE = "backup-info.json"
SETTINGS_FILE = "settings.json"
RULES_FILE = "winapp2.ini"
REGISTRY_FILE = "registry.jsonl"


def backup_dir() -> str:
    """Единственная папка ручного бэкапа."""
    return os.path.join(registry.backup_dir(), "Swept-Backup")


def _reg_rules() -> list[dict]:
    """Все известные правила RegKey, без дублей."""
    rules = []
    seen = set()
    keys = list(core.dynamic_category_keys())
    if not keys:
        # Бэкап может вызвать пользователь до загрузки каталога приложений.
        try:
            catalog = apps.load_catalog()
            apps.register(catalog.get("apps") or [])
            keys = list(core.dynamic_category_keys())
        except Exception:  # noqa: BLE001 - бэкап не должен ронять GUI
            keys = []
    for key in keys:
        for rule in core.get_reg_rules(key) or []:
            if not isinstance(rule, dict):
                continue
            marker = (str(rule.get("root", "")), str(rule.get("path", "")),
                      str(rule.get("kind", "")), str(rule.get("value", "")))
            if marker in seen:
                continue
            seen.add(marker)
            rules.append(rule)
    return rules


def _entry_for_rule(rule: dict) -> dict | None:
    """Прочитать текущее состояние правила. Возвращает None, если ключа нет."""
    handle, _error = registry._open(
        rule, getattr(registry.winreg, "KEY_READ", 0x20019))
    if handle is None:
        return None
    entry = {"root": rule.get("root", ""), "path": rule.get("path", ""),
             "kind": rule.get("kind", "key")}
    try:
        if entry["kind"] == "value":
            data, kind = registry.winreg.QueryValueEx(handle,
                                                      rule.get("value", ""))
            entry["value"] = rule.get("value", "")
            entry["type"] = int(kind)
            entry["data"] = registry._safe_data(data)
        else:
            entry["contents"] = registry._dump_key(handle)
    finally:
        registry.winreg.CloseKey(handle)
    return entry


def _write_json(path: str, payload) -> None:
    with safeio.atomic_writer(path, encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, default=str)
        handle.write("\n")


def create_full_backup() -> dict:
    """Создать/обновить один полный бэкап. Never modifies the system.

    Возвращает ``{"ok", "path", "settings", "rules", "registry_entries",
    "errors", "message"}``.
    """
    result = {"ok": False, "path": "", "settings": 0, "rules": False,
              "registry_entries": 0, "errors": 0, "message": ""}
    try:
        folder = backup_dir()
        # Папка бэкапа лежит в пользовательском каталоге (или рядом с exe в
        # портативной сборке) и доступна на запись обычному пользователю.
        # Ссылка на её месте увела бы запись файлов от администратора в
        # чужое место, поэтому проверяем и саму папку, и её родителя.
        parent = os.path.dirname(os.path.abspath(folder))
        if safeio.is_reparse(folder) or safeio.is_reparse(parent):
            raise OSError("папка бэкапа является ссылкой")
        os.makedirs(folder, exist_ok=True)
        if safeio.is_reparse(folder):
            raise OSError("папка бэкапа является ссылкой")

        # 1. Настройки (реестр + возможный старый settings.json).
        all_settings = settings.export_all()
        _write_json(os.path.join(folder, SETTINGS_FILE), all_settings)
        result["settings"] = len(all_settings)

        # 2. Активная база правил — копия байт в байт, без перезаписи
        #    оригинала. Только через atomic_writer_bytes: shutil.copy2 идёт
        #    по жёсткой/символической ссылке и перезаписал бы файл, на
        #    который она указывает, от имени администратора. os.replace по
        #    имени подменяет саму запись каталога и цель ссылки не трогает.
        ini_path = apps.active_rules_path()
        if ini_path and os.path.isfile(ini_path):
            with open(ini_path, "rb") as source:
                rules_bytes = source.read()
            with safeio.atomic_writer_bytes(
                    os.path.join(folder, RULES_FILE)) as target:
                target.write(rules_bytes)
            result["rules"] = True

        # 3. Реестр по известным правилам. Один JSONL + один .reg.
        entries = []
        for rule in _reg_rules():
            try:
                entry = _entry_for_rule(rule)
            except Exception:  # noqa: BLE001 - один плохой ключ не рушит бэкап
                entry = None
                result["errors"] += 1
            if entry is not None:
                entries.append(entry)
        # Backup(path=...) подготовит (и очистит) файл — делаем это ДО записи
        # новых строк, иначе конструктор стёр бы уже записанный снимок.
        reg = registry.Backup(path=os.path.join(folder, REGISTRY_FILE))
        reg.write_all(entries)
        result["registry_entries"] = len(entries)

        _write_json(os.path.join(folder, INFO_FILE), {
            "created": datetime.datetime.now().isoformat(timespec="seconds"),
            "version": getattr(core, "APP_VERSION", VERSION),
            "settings_count": result["settings"],
            "rules_source": ini_path,
            "registry_entries": result["registry_entries"],
            "registry_errors": result["errors"],
        })

        result["ok"] = True
        result["path"] = folder
        return result
    except Exception as exc:  # noqa: BLE001 - GUI покажет внятное сообщение
        result["message"] = str(exc)
        return result
