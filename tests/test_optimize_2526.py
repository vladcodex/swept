# -*- coding: utf-8 -*-
"""Изолированные тесты твиков Windows 11 25H2 / 26H2 (build >= 26200).

Реальный реестр, реальные настройки, DISM/powercfg и файловая система
не затрагиваются: winreg, _run, is_admin и settings.get_settings подменены
на объекты в памяти.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import cleaner_i18n as i18n
import cleaner_optimize as opt

NEW_KEYS = [
    "win11_ai_components",
    "win11_consumer_ads",
    "win11_search_clean",
    "win11_start_widgets",
    "win11_delivery_opt",
    "win11_reserved_storage",
]

P_AI = r"software\policies\microsoft\windows\windowsai"
P_PAINT = r"software\microsoft\windows\currentversion\policies\paint"
P_CLOUD = r"software\policies\microsoft\windows\cloudcontent"
P_SEARCH = r"software\policies\microsoft\windows\windows search"
P_EXPLORER = r"software\policies\microsoft\windows\explorer"
P_DSH = r"software\policies\microsoft\dsh"
P_DO = r"software\policies\microsoft\windows\deliveryoptimization"

EXPECTED_WRITES = {
    "win11_ai_components": [
        (P_AI, "DisableAIDataAnalysis", 1),
        (P_AI, "AllowRecallEnablement", 0),
        (P_AI, "DisableClickToDo", 1),
        (P_AI, "DisableSettingsAgent", 1),
        (P_PAINT, "DisableCocreator", 1),
        (P_PAINT, "DisableGenerativeFill", 1),
        (P_PAINT, "DisableImageCreator", 1),
    ],
    "win11_consumer_ads": [
        (P_CLOUD, "DisableWindowsConsumerFeatures", 1),
        (P_CLOUD, "DisableConsumerAccountStateContent", 1),
        (P_CLOUD, "DisableSoftLanding", 1),
        (P_CLOUD, "DisableCloudOptimizedContent", 1),
    ],
    "win11_search_clean": [
        (P_SEARCH, "DisableWebSearch", 1),
        (P_SEARCH, "ConnectedSearchUseWeb", 0),
        (P_SEARCH, "AllowCloudSearch", 0),
        (P_SEARCH, "AllowSearchToUseLocation", 0),
        (P_SEARCH, "EnableDynamicContentInWSB", 0),
    ],
    "win11_start_widgets": [
        (P_EXPLORER, "HideRecommendedSection", 1),
        (P_DSH, "AllowNewsAndInterests", 0),
    ],
    "win11_delivery_opt": [
        (P_DO, "DownloadMode", 0),
    ],
    "win11_reserved_storage": [],
}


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

    def __init__(self):
        self.data = {}
        self.writes = []
        self.deletes = []

    @staticmethod
    def _norm(hive, path):
        return (hive, str(path).strip("\\").lower())

    def seed(self, hive, path, name, value, vtype=REG_DWORD):
        key = self._norm(hive, path)
        self.data.setdefault(key, {})[str(name).lower()] = (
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
        value, vtype, _orig = entry
        return value, vtype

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
def env(monkeypatch):
    reg = FakeWinreg()
    mem = MemSettings()

    def unexpected_run(cmd, timeout=30):
        raise AssertionError("unexpected _run call: {!r}".format(cmd))

    monkeypatch.setattr(opt, "winreg", reg)
    monkeypatch.setattr(opt, "_HIVE_NAMES", {})
    monkeypatch.setattr(opt, "_HIVE_BY_NAME", {})
    monkeypatch.setattr(opt, "_journal", None)
    monkeypatch.setattr(opt, "_journal_key", None)
    monkeypatch.setattr(opt.settings, "get_settings", lambda: mem)
    monkeypatch.setattr(opt, "is_admin", lambda: True)
    monkeypatch.setattr(opt, "create_system_restore_point",
                        lambda *a, **k: (True, ""))
    monkeypatch.setattr(opt, "_run", unexpected_run)
    return SimpleNamespace(opt=opt, reg=reg, settings=mem,
                           monkeypatch=monkeypatch)


def _info(build=26300):
    return {"major": 10, "minor": 0, "build": build, "display": "Windows 11",
            "edition": "Professional", "version": "26H2", "ubr": 0}


def _patch_build(env, build):
    env.monkeypatch.setattr(opt, "get_windows_info", lambda: _info(build))


def _fake_dism_run(commands, state="Enabled", get_code=0, set_code=0):
    def runner(cmd, timeout=30):
        commands.append((list(cmd), timeout))
        if "/Get-ReservedStorageState" in cmd:
            return get_code, "Reserved storage state : {}\r\n".format(state)
        return set_code, ""
    return runner


# ---------------------------------------------------------------------------
# get_windows_info
# ---------------------------------------------------------------------------

def test_get_windows_info_reads_display_version(env):
    path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    env.reg.seed("HKLM", path, "CurrentVersion", "10.0", env.reg.REG_SZ)
    env.reg.seed("HKLM", path, "CurrentBuildNumber", "26300", env.reg.REG_SZ)
    env.reg.seed("HKLM", path, "EditionID", "Professional", env.reg.REG_SZ)
    env.reg.seed("HKLM", path, "DisplayVersion", "26H2", env.reg.REG_SZ)
    env.reg.seed("HKLM", path, "UBR", 4567, env.reg.REG_DWORD)

    info = opt.get_windows_info()

    assert info["version"] == "26H2"
    assert info["build"] == 26300
    assert info["display"] == "Windows 11"
    assert info["edition"] == "Professional"
    assert info["ubr"] == 4567


def test_get_windows_info_version_defaults_empty(env):
    path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    env.reg.seed("HKLM", path, "CurrentVersion", "10.0", env.reg.REG_SZ)
    env.reg.seed("HKLM", path, "CurrentBuildNumber", "26200", env.reg.REG_SZ)

    info = opt.get_windows_info()

    assert info["version"] == ""
    assert info["build"] == 26200


# ---------------------------------------------------------------------------
# Применение новых твиков и гейт сборки
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("build", [26200, 26300])
def test_apply_all_new_tweaks_on_supported_build(env, build):
    _patch_build(env, build)
    commands = []
    env.monkeypatch.setattr(opt, "_run", _fake_dism_run(commands))

    stats = opt.apply_optimizations(NEW_KEYS, create_restore_point=False)

    assert stats["done"] == NEW_KEYS
    assert stats["skipped"] == []
    assert stats["unsupported"] == []
    assert stats["failed"] == []

    expected = []
    for key in NEW_KEYS:
        for path, name, value in EXPECTED_WRITES[key]:
            expected.append(("HKLM", path, name, value, env.reg.REG_DWORD))
    assert env.reg.writes == expected

    assert len(commands) == 2
    assert commands[0][0][1:] == ["/English", "/Online",
                                   "/Get-ReservedStorageState"]
    assert commands[0][1] == 120
    assert commands[1][0][1:] == ["/English", "/Online",
                                   "/Set-ReservedStorageState",
                                   "/State:Disabled"]
    assert commands[1][1] == 600


@pytest.mark.parametrize("build", [26100, 0])
def test_build_gate_marks_all_unsupported_without_writes(env, build):
    _patch_build(env, build)
    logs = []

    stats = opt.apply_optimizations(NEW_KEYS, on_log=logs.append,
                                    create_restore_point=False)

    assert stats["unsupported"] == NEW_KEYS
    assert stats["done"] == []
    assert stats["skipped"] == []
    assert stats["failed"] == []
    assert env.reg.writes == []
    expected_reason = i18n.t("opt.need_build", 26200)
    assert all(reason == expected_reason
               for _key, kind, reason in stats["details"] if kind == "unsupported")
    assert any(expected_reason in line for line in logs)


def test_new_tweaks_skipped_without_admin(env):
    _patch_build(env, 26300)
    env.monkeypatch.setattr(opt, "is_admin", lambda: False)

    stats = opt.apply_optimizations(NEW_KEYS, create_restore_point=False)

    assert stats["skipped"] == NEW_KEYS
    assert stats["done"] == []
    assert env.reg.writes == []


# ---------------------------------------------------------------------------
# Откат реестра
# ---------------------------------------------------------------------------

def test_undo_restores_old_values_and_deletes_new(env):
    _patch_build(env, 26300)
    env.reg.seed("HKLM", P_AI, "DisableClickToDo", 0, env.reg.REG_DWORD)
    env.reg.seed("HKLM", P_PAINT, "DisableCocreator", 0, env.reg.REG_DWORD)

    keys = ["win11_ai_components"]
    stats = opt.apply_optimizations(keys, create_restore_point=False)
    assert stats["done"] == keys
    assert env.reg.get("HKLM", P_AI, "DisableClickToDo") == 1
    assert env.reg.get("HKLM", P_PAINT, "DisableCocreator") == 1
    assert opt.journal_has("win11_ai_components")

    restored, failed, error = opt.undo_optimization("win11_ai_components")
    assert (restored, failed, error) == (7, 0, "")

    assert env.reg.get("HKLM", P_AI, "DisableClickToDo") == 0
    assert env.reg.get("HKLM", P_PAINT, "DisableCocreator") == 0
    for name in ("DisableAIDataAnalysis", "AllowRecallEnablement",
                 "DisableSettingsAgent"):
        assert not env.reg.has("HKLM", P_AI, name)
    for name in ("DisableGenerativeFill", "DisableImageCreator"):
        assert not env.reg.has("HKLM", P_PAINT, name)

    assert opt.journal_snapshot() == {}


def test_old_ai_journal_keys_migrate_to_one_checkbox(env):
    old_ai = {"kind": "reg", "hive": "HKLM", "path": P_AI,
              "name": "DisableClickToDo", "exists": False, "value": 1,
              "type": 4}
    old_paint = {"kind": "reg", "hive": "HKLM", "path": P_PAINT,
                 "name": "DisableCocreator", "exists": False, "value": 1,
                 "type": 4}
    env.settings.set(opt.JOURNAL_SETTING, json.dumps({
        "win11_ai_off": [old_ai],
        "win11_paint_ai": [old_paint],
        "__meta__": {"win11_ai_off": "2026-12-20T10:00:00",
                     "win11_paint_ai": "2026-12-20T10:01:00"},
    }))

    snapshot = opt.journal_snapshot()
    assert set(snapshot) == {"win11_ai_components"}
    assert snapshot["win11_ai_components"]["count"] == 2
    assert snapshot["win11_ai_components"]["at"] == "2026-12-20T10:00:00"

    migrated = json.loads(env.settings.get(opt.JOURNAL_SETTING))
    assert migrated["win11_ai_components"] == [old_ai, old_paint]
    assert "win11_ai_off" not in migrated
    assert "win11_paint_ai" not in migrated


# ---------------------------------------------------------------------------
# Зарезервированное хранилище (DISM)
# ---------------------------------------------------------------------------

def test_reserved_storage_enabled_then_undo(env):
    _patch_build(env, 26300)
    commands = []
    env.monkeypatch.setattr(opt, "_run", _fake_dism_run(commands, "Enabled"))

    stats = opt.apply_optimizations(["win11_reserved_storage"],
                                    create_restore_point=False)
    assert stats["done"] == ["win11_reserved_storage"]
    assert len(commands) == 2
    assert commands[1][0][1:] == ["/English", "/Online",
                                   "/Set-ReservedStorageState",
                                   "/State:Disabled"]
    raw = json.loads(env.settings.get(opt.JOURNAL_SETTING, "{}"))
    assert raw["win11_reserved_storage"] == [
        {"kind": "reserved_storage", "prev": True}]

    restored, failed, error = opt.undo_optimization("win11_reserved_storage")
    assert (restored, failed, error) == (1, 0, "")
    assert len(commands) == 3
    assert commands[2][0][1:] == ["/English", "/Online",
                                   "/Set-ReservedStorageState",
                                   "/State:Enabled"]
    assert commands[2][1] == 600
    assert opt.journal_snapshot() == {}


def test_reserved_storage_already_disabled_does_not_call_set(env):
    _patch_build(env, 26300)
    commands = []
    env.monkeypatch.setattr(opt, "_run", _fake_dism_run(commands, "Disabled"))

    stats = opt.apply_optimizations(["win11_reserved_storage"],
                                    create_restore_point=False)
    assert stats["done"] == ["win11_reserved_storage"]
    assert len(commands) == 1
    raw = json.loads(env.settings.get(opt.JOURNAL_SETTING, "{}"))
    assert raw["win11_reserved_storage"] == [
        {"kind": "reserved_storage", "prev": False}]

    restored, failed, error = opt.undo_optimization("win11_reserved_storage")
    assert (restored, failed, error) == (1, 0, "")
    assert len(commands) == 1
    assert opt.journal_snapshot() == {}


@pytest.mark.parametrize("get_code,output", [
    (0, "Something completely unexpected\r\n"),
    (1, "Error: 0x800f0906\r\n"),
])
def test_reserved_storage_unknown_output_fails_without_set(env, get_code, output):
    _patch_build(env, 26300)
    commands = []

    def runner(cmd, timeout=30):
        commands.append((list(cmd), timeout))
        return get_code, output

    env.monkeypatch.setattr(opt, "_run", runner)

    stats = opt.apply_optimizations(["win11_reserved_storage"],
                                    create_restore_point=False)
    assert stats["failed"] == ["win11_reserved_storage"]
    assert stats["done"] == []
    assert len(commands) == 1
    assert "/Set-ReservedStorageState" not in commands[0][0]
    assert opt.journal_snapshot() == {}


def test_reserved_storage_access_denied_is_skipped(env):
    _patch_build(env, 26300)
    commands = []

    def runner(cmd, timeout=30):
        commands.append((list(cmd), timeout))
        return 1, "Access is denied.\r\n"

    env.monkeypatch.setattr(opt, "_run", runner)

    stats = opt.apply_optimizations(["win11_reserved_storage"],
                                    create_restore_point=False)
    assert stats["skipped"] == ["win11_reserved_storage"]
    assert len(commands) == 1


# ---------------------------------------------------------------------------
# Delivery Optimization: имя значения
# ---------------------------------------------------------------------------

def test_delivery_opt_writes_downloadmode_not_dodownloadmode(env):
    _patch_build(env, 26300)

    stats = opt.apply_optimizations(["win11_delivery_opt"],
                                    create_restore_point=False)

    assert stats["done"] == ["win11_delivery_opt"]
    assert len(env.reg.writes) == 1
    hive, path, name, value, _vtype = env.reg.writes[0]
    assert hive == "HKLM"
    assert path == P_DO
    assert name == "DownloadMode"
    assert name != "DODownloadMode"
    assert value == 0


# ---------------------------------------------------------------------------
# Метаданные и белый список отката
# ---------------------------------------------------------------------------

def test_ai_components_are_one_checkbox():
    ai_items = [item for item in opt.OPTIMIZATIONS
                if "ИИ" in item["title"] or "AI" in item["title_en"]]
    assert [item["key"] for item in ai_items] == ["win11_ai_components"]


def test_new_items_metadata():
    keys = [item["key"] for item in opt.OPTIMIZATIONS]
    assert len(keys) == len(set(keys))
    assert keys[-len(NEW_KEYS):] == NEW_KEYS

    for key in NEW_KEYS:
        item = opt.get_optimization(key)
        assert item is not None
        assert item["group"] == "win11_2526"
        assert item["admin"] is True
        assert item["min_build"] == 26200
        for field in ("title", "title_en", "desc", "desc_en"):
            assert isinstance(item[field], str) and item[field].strip()

    assert opt.OPT_GROUP_TITLES["win11_2526"] == "Windows 11 25H2 / 26H2"
    assert opt.OPT_GROUP_TITLES_EN["win11_2526"] == "Windows 11 25H2 / 26H2"


def test_all_new_hklm_targets_are_whitelisted_for_undo(env):
    _patch_build(env, 26300)
    commands = []
    env.monkeypatch.setattr(opt, "_run", _fake_dism_run(commands))

    stats = opt.apply_optimizations(NEW_KEYS, create_restore_point=False)
    assert stats["done"] == NEW_KEYS

    assert env.reg.writes
    for hive, path, name, _value, _vtype in env.reg.writes:
        assert hive == "HKLM"
        assert (path.strip("\\").lower(), name.lower()) in opt._UNDO_HKLM_TARGETS

    writes_before = len(env.reg.writes)
    forged = {
        "kind": "reg", "hive": "HKLM",
        "path": r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run",
        "name": "Evil", "exists": True, "value": 1,
        "type": env.reg.REG_DWORD,
    }
    ok, msg = opt._undo_reg_entry(forged)
    assert ok is False
    assert "not a tweak value" in msg
    assert len(env.reg.writes) == writes_before
