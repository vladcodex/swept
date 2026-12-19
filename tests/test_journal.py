#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
"""Тесты журнала снимков и отката оптимизаций.

Что здесь важно проверить:
    * снимок делается ДО записи и хранит именно прежнее значение;
    * повторное применение не затирает исходный снимок (иначе откат вернёт
      пользователя в середину процесса, а не в состояние «до программы»);
    * откат удаляет значение, которого до Swept не было, и возвращает то,
      которое было;
    * битые данные в журнале не роняют приложение.

Реестр подменён объектом в памяти, настройки — словарём: реальные HKCU и
файлы не затрагиваются. Цели отката берутся только из белого списка
твиков (после аудита 2026-12-19, находка H-1).
"""

from __future__ import annotations

import json

import pytest

import cleaner_optimize as opt

# Whitelisted HKCU targets: written by "widgets_copilot" and "startup_delay".
BRANCH_A = r"software\microsoft\windows\currentversion\explorer\advanced"
NAME_A = "TaskbarDa"
BRANCH_B = r"software\microsoft\windows\currentversion\explorer\serialize"
NAME_B = "StartupDelayInMSec"


class _FakeKey:
    def __init__(self, reg, key):
        self.reg = reg
        self.key = key

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeWinreg:
    """Минимальная in-memory подмена модуля winreg."""

    HKEY_LOCAL_MACHINE = "HKLM"
    HKEY_CURRENT_USER = "HKCU"
    HKEY_CLASSES_ROOT = "HKCR"
    HKEY_USERS = "HKU"
    KEY_READ = 0x20019
    KEY_SET_VALUE = 0x0002
    REG_DWORD = 4
    REG_SZ = 1
    REG_EXPAND_SZ = 2
    REG_BINARY = 3
    REG_MULTI_SZ = 7

    def __init__(self):
        self.data = {}
        self.writes = []
        self.deletes = []

    @staticmethod
    def _norm(hive, path):
        return (hive, str(path).strip("\\").lower())

    def seed(self, hive, path, name, value, vtype=REG_DWORD):
        self.data.setdefault(self._norm(hive, path), {})[str(name).lower()] = (
            value, vtype, str(name))

    def OpenKey(self, hive, path, reserved=0, access=0):
        key = self._norm(hive, path)
        if key not in self.data:
            raise FileNotFoundError(path)
        return _FakeKey(self, key)

    def CreateKeyEx(self, hive, path, reserved=0, access=0):
        key = self._norm(hive, path)
        self.data.setdefault(key, {})
        return _FakeKey(self, key)

    def QueryValueEx(self, key, name):
        entry = self.data.get(key.key, {}).get(str(name).lower())
        if entry is None:
            raise FileNotFoundError(name)
        return entry[0], entry[1]

    def SetValueEx(self, key, name, reserved, vtype, value):
        self.data.setdefault(key.key, {})[str(name).lower()] = (
            value, vtype, str(name))
        self.writes.append((key.key[0], key.key[1], str(name), value, vtype))

    def DeleteValue(self, key, name):
        bucket = self.data.get(key.key)
        if bucket is None or str(name).lower() not in bucket:
            raise FileNotFoundError(name)
        del bucket[str(name).lower()]
        self.deletes.append((key.key[0], key.key[1], str(name)))

    def get(self, hive, path, name, default=None):
        entry = self.data.get(self._norm(hive, path), {}).get(str(name).lower())
        return default if entry is None else entry[0]

    def has(self, hive, path, name):
        return str(name).lower() in self.data.get(self._norm(hive, path), {})


class MemSettings:
    def __init__(self):
        self.data = {}

    def get(self, name, default=""):
        return self.data.get(name, default)

    def set(self, name, value):
        self.data[name] = value
        return True


@pytest.fixture
def reg(monkeypatch):
    """In-memory реестр и настройки; журнал сбрасывается между тестами."""
    fake = FakeWinreg()
    mem = MemSettings()
    monkeypatch.setattr(opt, "winreg", fake)
    monkeypatch.setattr(opt, "_HIVE_NAMES", {})
    monkeypatch.setattr(opt, "_HIVE_BY_NAME", {})
    monkeypatch.setattr(opt, "_journal", None)
    monkeypatch.setattr(opt, "_journal_key", None)
    monkeypatch.setattr(opt.settings, "get_settings", lambda: mem)
    return fake


# --------------------------------------------------------------------------
# Кодирование значений
# --------------------------------------------------------------------------
class TestValueEncoding:
    def test_bytes_roundtrip(self):
        data = opt._encode_value(b"\x00\x01\xff")
        assert isinstance(data, dict) and "__bytes__" in data
        assert opt._decode_value(data) == b"\x00\x01\xff"

    def test_multistring_roundtrip(self):
        assert opt._decode_value(opt._encode_value(["a", "b"])) == ["a", "b"]

    def test_int_passthrough(self):
        assert opt._encode_value(5) == 5
        assert opt._decode_value(5) == 5


# --------------------------------------------------------------------------
# Хранение журнала
# --------------------------------------------------------------------------
class TestJournalStorage:
    def test_empty_journal(self, reg):
        assert opt.journal_snapshot() == {}
        assert opt.journal_has("telemetry") is False
        assert opt.journal_count("telemetry") == 0

    def test_entries_are_saved_with_timestamp(self, reg):
        opt._journal_begin("telemetry")
        opt._journal_add({"kind": "reg", "hive": "HKCU", "path": BRANCH_A, "name": NAME_A,
                          "exists": False, "value": None, "type": None})
        opt._journal_end()

        snapshot = opt.journal_snapshot()
        assert snapshot["telemetry"]["count"] == 1
        assert snapshot["telemetry"]["at"]  # дата заполнена

    def test_nothing_is_saved_when_no_writes_happened(self, reg):
        opt._journal_begin("telemetry")
        opt._journal_end()
        assert opt.journal_snapshot() == {}

    def test_second_run_keeps_original_snapshot(self, reg):
        opt._journal_begin("power")
        opt._journal_add({"kind": "power", "prev": "first"})
        opt._journal_end()

        # Повторный прогон: сбор не должен даже начаться.
        opt._journal_begin("power")
        assert opt._journal is None
        opt._journal_add({"kind": "power", "prev": "second"})
        opt._journal_end()

        assert opt.journal_count("power") == 1

    def test_broken_json_is_not_fatal(self, reg, monkeypatch):
        mem = MemSettings()
        mem.set(opt.JOURNAL_SETTING, "{ это не json")
        monkeypatch.setattr(opt.settings, "get_settings", lambda: mem)
        assert opt.journal_snapshot() == {}

    def test_clear_one_key(self, reg):
        opt._journal_begin("telemetry")
        opt._journal_add({"kind": "power", "prev": "x"})
        opt._journal_end()
        opt._journal_begin("power")
        opt._journal_add({"kind": "power", "prev": "y"})
        opt._journal_end()

        assert opt.journal_clear("telemetry") is True
        assert set(opt.journal_snapshot()) == {"power"}
        assert opt.journal_clear() is True
        assert opt.journal_snapshot() == {}

    def test_meta_does_not_leak_into_snapshot(self, reg, monkeypatch):
        mem = MemSettings()
        mem.set(opt.JOURNAL_SETTING, json.dumps(
            {"__meta__": {"telemetry": "2026-01-01T00:00:00"}, "telemetry": []}))
        monkeypatch.setattr(opt.settings, "get_settings", lambda: mem)
        assert opt.journal_snapshot() == {}


# --------------------------------------------------------------------------
# Откат значений реестра
# --------------------------------------------------------------------------
class TestUndoRegistry:
    def test_previous_value_is_restored(self, reg):
        reg.seed("HKCU", BRANCH_A, NAME_A, 5)
        opt._journal_begin("widgets_copilot")
        ok, _msg = opt._reg_write(reg.HKEY_CURRENT_USER, BRANCH_A, NAME_A, 0)
        assert ok is True
        opt._journal_end()
        assert reg.get("HKCU", BRANCH_A, NAME_A) == 0

        restored, failed, error = opt.undo_optimization("widgets_copilot")
        assert (restored, failed, error) == (1, 0, "")
        assert reg.get("HKCU", BRANCH_A, NAME_A) == 5

    def test_value_absent_before_is_deleted(self, reg):
        opt._journal_begin("startup_delay")
        ok, _msg = opt._reg_write(reg.HKEY_CURRENT_USER, BRANCH_B, NAME_B, 0)
        assert ok is True
        opt._journal_end()
        assert reg.has("HKCU", BRANCH_B, NAME_B)

        restored, _failed, _error = opt.undo_optimization("startup_delay")
        assert restored == 1
        assert not reg.has("HKCU", BRANCH_B, NAME_B)

    def test_snapshot_is_dropped_after_successful_undo(self, reg):
        reg.seed("HKCU", BRANCH_A, NAME_A, 5)
        opt._journal_begin("widgets_copilot")
        opt._reg_write(reg.HKEY_CURRENT_USER, BRANCH_A, NAME_A, 0)
        opt._journal_end()
        opt.undo_optimization("widgets_copilot")
        assert opt.journal_has("widgets_copilot") is False

    def test_unknown_key_reports_nothing_to_undo(self, reg):
        restored, failed, message = opt.undo_optimization("no-such-key")
        assert (restored, failed) == (0, 0)
        assert message

    def test_undo_all_walks_every_snapshot(self, reg):
        reg.seed("HKCU", BRANCH_A, NAME_A, 5)
        opt._journal_begin("widgets_copilot")
        opt._reg_write(reg.HKEY_CURRENT_USER, BRANCH_A, NAME_A, 0)
        opt._journal_end()
        opt._journal_begin("startup_delay")
        opt._reg_write(reg.HKEY_CURRENT_USER, BRANCH_B, NAME_B, 0)
        opt._journal_end()

        result = opt.undo_all()
        assert result["restored"] == 2
        assert result["failed"] == 0
        assert set(result["keys"]) == {"widgets_copilot", "startup_delay"}
        assert reg.get("HKCU", BRANCH_A, NAME_A) == 5
        assert not reg.has("HKCU", BRANCH_B, NAME_B)

    def test_unknown_snapshot_value_is_not_guessed(self, reg):
        # exists=None — прочитать прежнее значение не удалось. Откат обязан
        # честно сказать «не смог», а не записать «наверное, ноль».
        reg.seed("HKCU", BRANCH_A, NAME_A, 5)
        opt._journal_begin("widgets_copilot")
        opt._journal_add({"kind": "reg", "hive": "HKCU", "path": BRANCH_A,
                          "name": NAME_A, "exists": None,
                          "value": None, "type": None})
        opt._journal_end()

        restored, failed, error = opt.undo_optimization("widgets_copilot")
        assert (restored, failed) == (0, 1)
        assert error
        assert reg.get("HKCU", BRANCH_A, NAME_A) == 5
        # Запись осталась в журнале: её всё ещё можно вернуть вручную.
        assert opt.journal_has("widgets_copilot") is True

    def test_bad_hive_name_is_rejected(self, reg):
        reg.seed("HKCU", BRANCH_A, NAME_A, 5)
        opt._journal_begin("widgets_copilot")
        opt._journal_add({"kind": "reg", "hive": "NOPE", "path": BRANCH_A,
                          "name": NAME_A, "exists": True, "value": 0,
                          "type": 4})
        opt._journal_end()
        restored, failed, _error = opt.undo_optimization("widgets_copilot")
        assert (restored, failed) == (0, 1)
        assert reg.get("HKCU", BRANCH_A, NAME_A) == 5


# --------------------------------------------------------------------------
# Откат через штатные утилиты
# --------------------------------------------------------------------------
class TestUndoUtilities:
    def test_bad_power_guid_is_refused(self, reg):
        # GUID приходит из журнала, но всё равно проверяется шаблоном:
        # строка из JSON не должна попадать в командную строку.
        opt._journal_begin("power")
        opt._journal_add({"kind": "power", "prev": "not-a-guid; calc"})
        opt._journal_end()
        restored, failed, _error = opt.undo_optimization("power")
        assert (restored, failed) == (0, 1)

    def test_hibernate_that_was_off_needs_no_action(self, reg, monkeypatch):
        calls = []
        monkeypatch.setattr(opt, "_run", lambda *a, **k: calls.append(a) or (0, ""))
        opt._journal_begin("hibernate")
        opt._journal_add({"kind": "hibernate", "prev": False})
        opt._journal_end()
        restored, failed, _error = opt.undo_optimization("hibernate")
        assert (restored, failed) == (1, 0)
        assert calls == []

    def test_hibernate_that_was_on_is_reenabled(self, reg, monkeypatch):
        calls = []
        monkeypatch.setattr(opt, "_run", lambda cmd, **k: calls.append(cmd) or (0, ""))
        opt._journal_begin("hibernate")
        opt._journal_add({"kind": "hibernate", "prev": True})
        opt._journal_end()
        restored, _failed, _error = opt.undo_optimization("hibernate")
        assert restored == 1
        assert calls and "/h" in calls[0] and "on" in calls[0]

    def test_unknown_entry_kind_fails_cleanly(self, reg):
        opt._journal_begin("telemetry")
        opt._journal_add({"kind": "teleport"})
        opt._journal_end()
        restored, failed, error = opt.undo_optimization("telemetry")
        assert (restored, failed) == (0, 1)
        assert error
