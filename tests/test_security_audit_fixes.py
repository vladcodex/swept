# -*- coding: utf-8 -*-
"""Регрессионные тесты по аудиту безопасности 2026-12-19.

Каждый класс закрывает одну находку и воспроизводит атаку в изолированном
виде: реестр и настройки подменены объектами в памяти, файлы создаются
только в tmp_path (песочница conftest), сеть не используется.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import stat
import types
import urllib.request

import pytest

import cleaner_apps as apps
import cleaner_backup as backup
import cleaner_core as core
import cleaner_diagnose as diag
import cleaner_installer as installer
import cleaner_optimize as opt
import cleaner_safeio as safeio
import cleaner_settings as cs


# ---------------------------------------------------------------------------
# H-1: подделанный журнал отката (cleaner_optimize)
# ---------------------------------------------------------------------------

class _FakeKey:
    def __init__(self, reg, key):
        self.reg = reg
        self.key = key

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeWinreg:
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
    REG_QWORD = 11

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


class _MemSettings:
    def __init__(self):
        self.data = {}

    def get(self, name, default=""):
        return self.data.get(name, default)

    def set(self, name, value):
        self.data[name] = value
        return True


@pytest.fixture
def opt_env(monkeypatch):
    reg = _FakeWinreg()
    mem = _MemSettings()
    monkeypatch.setattr(opt, "winreg", reg)
    monkeypatch.setattr(opt, "_HIVE_NAMES", {})
    monkeypatch.setattr(opt, "_HIVE_BY_NAME", {})
    monkeypatch.setattr(opt, "_journal", None)
    monkeypatch.setattr(opt, "_journal_key", None)
    monkeypatch.setattr(opt.settings, "get_settings", lambda: mem)
    monkeypatch.setattr(opt, "is_admin", lambda: True)
    monkeypatch.setattr(opt, "create_system_restore_point",
                        lambda *a, **k: (True, ""))
    monkeypatch.setattr(opt, "get_windows_info", lambda: {
        "major": 10, "minor": 0, "build": 26300, "display": "Windows 11",
        "edition": "Professional", "version": "26H2", "ubr": 0})
    monkeypatch.setattr(opt, "_run", lambda cmd, timeout=30: (_ for _ in ()).throw(
        AssertionError("unexpected _run: {!r}".format(cmd))))
    return types.SimpleNamespace(opt=opt, reg=reg, settings=mem,
                                 monkeypatch=monkeypatch)


def _set_journal(env, key, entries):
    env.settings.set(opt.JOURNAL_SETTING, json.dumps({key: entries}))


class TestH1UndoJournal:
    def test_hkcr_hku_hkcc_are_rejected(self, opt_env):
        entries = [
            {"kind": "reg", "hive": "HKCR",
             "path": r"Software\Classes\ms-settings\shell\open\command",
             "name": "DelegateExecute", "exists": True, "value": "",
             "type": opt_env.reg.REG_SZ},
            {"kind": "reg", "hive": "HKU",
             "path": r".DEFAULT\Software\Microsoft\Windows\CurrentVersion\Run",
             "name": "SysUpdater", "exists": True,
             "value": r"C:\Users\Public\evil.exe", "type": opt_env.reg.REG_SZ},
            {"kind": "reg", "hive": "HKCC", "path": r"Software\Policies",
             "name": "Injected", "exists": True, "value": 1,
             "type": opt_env.reg.REG_DWORD},
        ]
        _set_journal(opt_env, "telemetry", entries)
        restored, failed, error = opt.undo_optimization("telemetry")
        assert (restored, failed) == (0, 3)
        assert error == "hive is not allowed for undo"
        assert opt_env.reg.writes == []
        assert opt_env.reg.deletes == []

    def test_hkcu_non_tweak_target_is_rejected(self, opt_env):
        _set_journal(opt_env, "advertising", [{
            "kind": "reg", "hive": "HKCU",
            "path": r"Software\Microsoft\Windows\CurrentVersion\Run",
            "name": "Updater", "exists": True, "value": r"C:\evil.exe",
            "type": opt_env.reg.REG_SZ,
        }])
        restored, failed, error = opt.undo_optimization("advertising")
        assert (restored, failed) == (0, 1)
        assert "not a tweak value" in error
        assert opt_env.reg.writes == []

    def test_bad_type_and_value_are_rejected(self, opt_env):
        path = r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo"
        _set_journal(opt_env, "advertising", [
            {"kind": "reg", "hive": "HKCU", "path": path, "name": "Enabled",
             "exists": True, "value": 0, "type": 0},
            {"kind": "reg", "hive": "HKCU", "path": path, "name": "Enabled",
             "exists": True, "value": "not-an-int", "type": 4},
            {"kind": "reg", "hive": "HKCU", "path": path, "name": "Enabled",
             "exists": True, "value": True, "type": 4},
        ])
        restored, failed, error = opt.undo_optimization("advertising")
        assert (restored, failed) == (0, 3)
        assert "bad value" in error
        assert opt_env.reg.writes == []

    def test_unknown_journal_key_is_ignored(self, opt_env):
        _set_journal(opt_env, "totally_made_up_key", [{
            "kind": "reg", "hive": "HKLM",
            "path": r"SOFTWARE\Policies\Microsoft\Windows\DataCollection",
            "name": "AllowTelemetry", "exists": True, "value": 0, "type": 4,
        }])
        assert opt.journal_snapshot() == {}
        restored, failed, error = opt.undo_optimization("totally_made_up_key")
        assert (restored, failed) == (0, 0)
        assert error == "unknown optimization"
        assert opt_env.reg.writes == []

    def test_util_entry_under_foreign_key_is_rejected(self, opt_env):
        _set_journal(opt_env, "telemetry", [{
            "kind": "power",
            "prev": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
        }])
        restored, failed, error = opt.undo_optimization("telemetry")
        assert (restored, failed) == (0, 1)
        assert error == "bad entry"

    def test_entry_limit_is_enforced(self, opt_env):
        entries = [{
            "kind": "reg", "hive": "HKCU",
            "path": r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo",
            "name": "Enabled", "exists": False,
        }] * (opt._UNDO_MAX_ENTRIES + 1)
        _set_journal(opt_env, "advertising", entries)
        restored, failed, error = opt.undo_optimization("advertising")
        assert (restored, failed) == (0, 0)
        assert "limit" in error

    def test_valid_hkcu_undo_still_works(self, opt_env):
        stats = opt.apply_optimizations(["advertising"],
                                        create_restore_point=False)
        assert stats["done"] == ["advertising"]
        path = r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo"
        assert opt_env.reg.get("HKCU", path, "Enabled") == 0
        restored, failed, error = opt.undo_optimization("advertising")
        assert (restored, failed, error) == (6, 0, "")
        assert not opt_env.reg.has("HKCU", path, "Enabled")

    def test_every_tweak_reg_target_is_whitelisted_for_undo(self, opt_env):
        # Любая запись любого твика должна быть разрешена откату: иначе
        # «Отменить» на своём же снимке получит "not a tweak value".
        opt_env.monkeypatch.setattr(opt, "_run",
                                    lambda cmd, timeout=30: (1, ""))
        keys = [item["key"] for item in opt.OPTIMIZATIONS]
        opt.apply_optimizations(keys, create_restore_point=False)
        assert opt_env.reg.writes
        for hive, path, name, _value, _vtype in opt_env.reg.writes:
            target = (path.strip("\\").lower(), name.lower())
            allowed = (opt._UNDO_HKLM_TARGETS if hive == "HKLM"
                       else opt._UNDO_HKCU_TARGETS)
            assert target in allowed, (hive, path, name)


# ---------------------------------------------------------------------------
# M-1: бэкап не идёт по ссылке
# ---------------------------------------------------------------------------

class TestM1BackupLinks:
    def _prepare(self, tmp_path, monkeypatch, ini_bytes):
        folder = tmp_path / "Swept-Backup"
        folder.mkdir()
        ini = tmp_path / "source.ini"
        ini.write_bytes(ini_bytes)
        monkeypatch.setattr(backup, "backup_dir", lambda: str(folder))
        monkeypatch.setattr(backup.apps, "active_rules_path", lambda: str(ini))
        monkeypatch.setattr(backup.settings, "export_all", lambda: {})
        monkeypatch.setattr(backup, "_reg_rules", lambda: [])
        return folder, ini

    def test_hardlink_target_is_not_overwritten(self, tmp_path, monkeypatch):
        folder, _ini = self._prepare(
            tmp_path, monkeypatch,
            "[Some]\nFileKey1=%TEMP%\\*.tmp|*.tmp\n".encode("utf-16"))
        victim = tmp_path / "victim.cfg"
        victim.write_text("VICTIM CONTENT", encoding="utf-8")
        link = folder / backup.RULES_FILE
        try:
            os.link(str(victim), str(link))
        except (OSError, NotImplementedError, AttributeError):
            pytest.skip("жёсткие ссылки недоступны на этой ФС")

        result = backup.create_full_backup()

        assert result["ok"] is True
        assert result["rules"] is True
        assert victim.read_text(encoding="utf-8") == "VICTIM CONTENT"
        assert not os.path.samefile(str(victim), str(link))
        assert link.read_bytes() == (
            "[Some]\nFileKey1=%TEMP%\\*.tmp|*.tmp\n".encode("utf-16"))

    def test_rules_copy_is_byte_exact(self, tmp_path, monkeypatch):
        raw = b"\xff\xfe[Some]\r\nFileKey1=x\r\n\x00\x01"
        folder, _ini = self._prepare(tmp_path, monkeypatch, raw)
        result = backup.create_full_backup()
        assert result["ok"] is True
        assert (folder / backup.RULES_FILE).read_bytes() == raw
        leftovers = [p.name for p in folder.iterdir()
                     if p.name.startswith(".swept-")]
        assert leftovers == []

    def test_reparse_backup_folder_is_refused(self, tmp_path, monkeypatch):
        folder = tmp_path / "Swept-Backup"
        monkeypatch.setattr(backup, "backup_dir", lambda: str(folder))

        def fake_is_reparse(path):
            return os.path.normcase(os.path.abspath(path)) == os.path.normcase(
                str(folder))

        monkeypatch.setattr(backup.safeio, "is_reparse", fake_is_reparse)
        result = backup.create_full_backup()
        assert result["ok"] is False
        assert "ссылкой" in result["message"]
        assert not folder.exists()


# ---------------------------------------------------------------------------
# M-2: powercfg только по полному пути из System32
# ---------------------------------------------------------------------------

class TestM2PowercfgPath:
    def test_active_power_plan_uses_system_tool(self, monkeypatch):
        calls = []

        def fake_run(cmd, timeout=15):
            calls.append((list(cmd), timeout))
            return 0, ("Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  "
                       "(Balanced)")

        monkeypatch.setattr(diag, "_run", fake_run)
        assert diag._active_power_plan() == "balanced"
        assert len(calls) == 1
        assert os.path.isabs(calls[0][0][0])
        assert calls[0][0][0].lower().endswith(
            os.path.join("system32", "powercfg.exe"))
        assert calls[0][0][1:] == ["/getactivescheme"]


# ---------------------------------------------------------------------------
# M-3: пути записи правил из пользовательских настроек
# ---------------------------------------------------------------------------

@pytest.fixture
def apps_env(monkeypatch):
    state = {"ini": "", "bundled": None}

    def set_ini(path):
        state["ini"] = path
        return True

    def set_bundled(value):
        state["bundled"] = value
        return True

    monkeypatch.setattr(cs, "is_portable", lambda: False)
    monkeypatch.setattr(cs, "get_apps_ini_path", lambda: state["ini"])
    monkeypatch.setattr(cs, "set_apps_ini_path", set_ini)
    monkeypatch.setattr(cs, "get_use_bundled", lambda: state["bundled"])
    monkeypatch.setattr(cs, "set_use_bundled", set_bundled)
    monkeypatch.setattr(cs, "set_rules_version", lambda _v: True)
    monkeypatch.setattr(cs, "set_rules_updated", lambda _v: True)
    return state


class TestM3RulesWriteTargets:
    def test_configured_victim_is_not_an_import_target(self, tmp_path, apps_env):
        victim = tmp_path / "victim.cfg"
        victim.write_text("ORIGINAL CONTENT\n", encoding="utf-8")
        apps_env["ini"] = str(victim)

        assert not apps._rules_target_allowed(str(victim))
        target = apps.import_target()
        assert target != str(victim)
        assert target == apps.library_path()

    def test_import_rules_refuses_arbitrary_dest(self, tmp_path, apps_env):
        pkg = tmp_path / "pkg.ini"
        pkg.write_text("[Vendor App]\nFileKey1=%LocalAppData%\\Vendor\\App\\Cache|*.*|RECURSE\n",
                       encoding="utf-8")
        victim = tmp_path / "victim.cfg"
        victim.write_text("ORIGINAL CONTENT\n", encoding="utf-8")

        with pytest.raises(apps.RulesImportError) as excinfo:
            apps.import_rules(str(pkg), dest=str(victim))

        assert excinfo.value.code == "write"
        assert victim.read_text(encoding="utf-8") == "ORIGINAL CONTENT\n"

    def test_import_rules_allows_swept_data_dir(self, tmp_path, apps_env):
        pkg = tmp_path / "pkg.ini"
        pkg.write_text("[Vendor App]\nFileKey1=%LocalAppData%\\Vendor\\App\\Cache|*.*|RECURSE\n",
                       encoding="utf-8")
        dest = os.path.join(os.environ["LOCALAPPDATA"], "Swept", "winapp2.ini")

        result = apps.import_rules(str(pkg), dest=dest)

        assert result["added"] == 1
        assert result["path"] == dest
        assert os.path.isfile(dest)
        with open(dest, encoding="utf-8") as handle:
            assert "[Vendor App]" in handle.read()

    def test_download_rules_refuses_dest_outside_allowed(self, tmp_path, apps_env):
        victim = tmp_path / "victim.cfg"
        victim.write_text("ORIGINAL CONTENT\n", encoding="utf-8")
        with pytest.raises(apps.RulesDownloadError) as excinfo:
            apps.download_rules(dest=str(victim))
        assert excinfo.value.code == "write"
        assert victim.read_text(encoding="utf-8") == "ORIGINAL CONTENT\n"

    def test_portable_allows_only_library_file(self, tmp_path, apps_env,
                                               monkeypatch):
        app_dir = tmp_path / "portable"
        app_dir.mkdir()
        monkeypatch.setattr(cs, "is_portable", lambda: True)
        monkeypatch.setattr(apps, "_app_dir", lambda: str(app_dir))
        assert apps._rules_target_allowed(
            str(app_dir / "winapp2.ini")) is True
        assert apps._rules_target_allowed(
            str(app_dir / "sub" / "victim.cfg")) is False
        assert apps._rules_target_allowed(
            str(app_dir / "Swept.exe")) is False

    def test_reparse_target_is_not_allowed(self, tmp_path, apps_env, monkeypatch):
        target = tmp_path / "rules.ini"
        target.write_text("[x]\n", encoding="utf-8")
        monkeypatch.setattr(apps.safeio, "is_reparse",
                            lambda path: os.path.normcase(os.path.abspath(path))
                            == os.path.normcase(str(target)))
        assert not apps._rules_target_allowed(str(target))


# ---------------------------------------------------------------------------
# L-1: владелец приватного каталога и проверка после открытия
# ---------------------------------------------------------------------------

class _FakeSD:
    def __init__(self, owner, protected=True, aces=None):
        self.owner = owner
        self.protected = protected
        self.aces = aces if aces is not None else [
            (0, safeio._GENERIC_ALL, "S-1-5-18"),
            (0, safeio._GENERIC_ALL, "S-1-5-32-544"),
        ]

    def GetSecurityDescriptorOwner(self):
        return self.owner

    def GetSecurityDescriptorControl(self):
        return (0x0400 if self.protected else 0, 1)

    def GetSecurityDescriptorDacl(self):
        return self

    def GetAceCount(self):
        return len(self.aces)

    def GetAce(self, index):
        return self.aces[index]


class _FakeSecurity:
    SDDL_REVISION_1 = 1
    DACL_SECURITY_INFORMATION = 0x4
    OWNER_SECURITY_INFORMATION = 0x1
    SE_DACL_PROTECTED = 0x0400
    SE_RESTORE_NAME = "SeRestorePrivilege"
    SE_TAKE_OWNERSHIP_NAME = "SeTakeOwnershipPrivilege"

    def __init__(self, sd, apply_harden=True):
        self.sd = sd
        self.apply_harden = apply_harden
        self.set_calls = []
        self.sddl = ""

    def ConvertSidToStringSid(self, sid):
        return sid

    def GetFileSecurity(self, path, info):
        self.last_info = info
        return self.sd

    def ConvertStringSecurityDescriptorToSecurityDescriptor(self, sddl, rev):
        self.sddl = sddl
        return sddl

    def SetFileSecurity(self, path, info, sd):
        self.set_calls.append((path, info, sd))
        if self.apply_harden:
            self.sd = _FakeSD("S-1-5-32-544", True)

    def OpenProcessToken(self, *args, **kwargs):
        raise OSError("no token in test")


class TestL1PrivateDirOwner:
    def test_foreign_owner_is_not_private(self, monkeypatch):
        sd = _FakeSD("S-1-5-21-1-2-3-1001")
        monkeypatch.setattr(safeio, "_pywin32", lambda: _FakeSecurity(sd))
        assert safeio.dir_is_private(r"C:\ProgramData\Swept\logs") is False

    def test_trusted_owner_is_private(self, monkeypatch):
        for owner in ("S-1-5-18", "S-1-5-32-544"):
            sd = _FakeSD(owner)
            monkeypatch.setattr(safeio, "_pywin32", lambda sd=sd: _FakeSecurity(sd))
            assert safeio.dir_is_private(r"C:\ProgramData\Swept\logs") is True

    def test_harden_dir_sets_owner_and_dacl(self, monkeypatch):
        fake = _FakeSecurity(_FakeSD("S-1-5-21-1-2-3-1001"))
        monkeypatch.setattr(safeio, "_pywin32", lambda: fake)
        assert safeio.harden_dir(r"C:\ProgramData\Swept\logs") is True
        assert fake.sddl.startswith("O:BA")
        assert fake.set_calls
        _path, info, _sd = fake.set_calls[0]
        assert info & _FakeSecurity.OWNER_SECURITY_INFORMATION
        assert info & _FakeSecurity.DACL_SECURITY_INFORMATION

    def test_harden_dir_fails_when_owner_not_changed(self, monkeypatch):
        fake = _FakeSecurity(_FakeSD("S-1-5-21-1-2-3-1001"),
                             apply_harden=False)
        monkeypatch.setattr(safeio, "_pywin32", lambda: fake)
        assert safeio.harden_dir(r"C:\ProgramData\Swept\logs") is False

    def test_ensure_private_dir_hardens_parent_first(self, tmp_path, monkeypatch):
        calls = []

        def fake_harden(path):
            calls.append(os.path.basename(path))
            return True

        monkeypatch.setattr(safeio, "harden_dir", fake_harden)
        base = tmp_path / "Swept"
        target = base / "logs"
        assert safeio.ensure_private_dir(str(target), parent=str(base)) is True
        assert calls == ["Swept", "logs"]
        assert target.is_dir()

    def test_ensure_private_dir_stops_if_parent_not_hardened(self, tmp_path,
                                                             monkeypatch):
        base = tmp_path / "Swept"
        target = base / "logs"
        monkeypatch.setattr(safeio, "harden_dir", lambda path: False)
        assert safeio.ensure_private_dir(str(target), parent=str(base)) is False
        assert not target.exists()

    def test_open_append_requires_private_parent(self, tmp_path, monkeypatch):
        target = tmp_path / "log.txt"
        target.write_text("x", encoding="utf-8")
        monkeypatch.setattr(safeio, "dir_is_private", lambda _p: False)
        with pytest.raises(OSError):
            safeio.open_append(str(target), require_private_parent=True)
        assert target.read_text(encoding="utf-8") == "x"

    def test_open_append_rejects_swapped_path(self, tmp_path, monkeypatch):
        target = tmp_path / "log.txt"
        target.write_text("x", encoding="utf-8")
        monkeypatch.setattr(safeio, "_final_path_from_handle",
                            lambda fd: str(tmp_path / "other.txt"))
        with pytest.raises(OSError):
            safeio.open_append(str(target))
        assert target.read_text(encoding="utf-8") == "x"

    def test_installer_rejects_untrusted_owner(self, tmp_path, monkeypatch):
        monkeypatch.setattr(installer, "IS_WINDOWS", True)
        monkeypatch.setattr(installer, "_is_admin", lambda: True)
        monkeypatch.setattr(installer, "SECURE_DIR",
                            str(tmp_path / "SweptSecureTemp"))
        monkeypatch.setattr(installer, "_assert_not_reparse", lambda _p: None)
        monkeypatch.setattr(installer, "_harden_dir", lambda _p: None)
        monkeypatch.setattr(installer, "_read_acl", lambda _p: (
            True, [installer.SID_SYSTEM, installer.SID_ADMINS],
            "S-1-5-21-1-2-3-1001"))
        with pytest.raises(installer.InstallerSecurityError):
            installer._ensure_secure_dir()

    def test_installer_accepts_trusted_owner(self, tmp_path, monkeypatch):
        secure_dir = tmp_path / "SweptSecureTemp"
        monkeypatch.setattr(installer, "IS_WINDOWS", True)
        monkeypatch.setattr(installer, "_is_admin", lambda: True)
        monkeypatch.setattr(installer, "SECURE_DIR", str(secure_dir))
        monkeypatch.setattr(installer, "_assert_not_reparse", lambda _p: None)
        monkeypatch.setattr(installer, "_harden_dir", lambda _p: None)
        monkeypatch.setattr(installer, "_read_acl", lambda _p: (
            True, [installer.SID_SYSTEM, installer.SID_ADMINS],
            installer.SID_ADMINS))
        assert installer._ensure_secure_dir() == str(secure_dir)


# ---------------------------------------------------------------------------
# L-2: удаление по дескриптору
# ---------------------------------------------------------------------------

def _winerror(code: int) -> OSError:
    exc = OSError(errno.EACCES, "test error")
    exc.winerror = code
    return exc


class TestL2DeleteByHandle:
    def test_delete_blocked_maps_to_blocked(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        target = root / "file.tmp"
        target.write_text("x", encoding="utf-8")

        def fake_delete(path):
            raise core._DeleteBlocked("swapped")

        monkeypatch.setattr(core, "_delete_one", fake_delete)
        assert core.safe_delete_file(str(target), allowed) == "blocked"
        assert target.exists()

    def test_hardlink_delete_keeps_other_name(self, allowed_dir, tmp_path):
        allowed, root = allowed_dir
        victim = tmp_path / "victim.txt"
        victim.write_text("KEEP", encoding="utf-8")
        link = root / "link.tmp"
        try:
            os.link(str(victim), str(link))
        except (OSError, NotImplementedError, AttributeError):
            pytest.skip("жёсткие ссылки недоступны на этой ФС")

        assert core.safe_delete_file(str(link), allowed) == "ok"
        assert not link.exists()
        assert victim.read_text(encoding="utf-8") == "KEEP"

    def test_delete_by_handle_rejects_changed_final_path(self, tmp_path,
                                                         monkeypatch):
        target = tmp_path / "file.tmp"
        target.write_text("x", encoding="utf-8")
        monkeypatch.setattr(safeio, "_final_path_by_handle",
                            lambda handle: str(tmp_path / "other.tmp"))
        with pytest.raises(core._DeleteBlocked):
            core._delete_by_handle(str(target))
        assert target.exists()

    def test_readonly_file_deleted_by_handle(self, tmp_path):
        target = tmp_path / "ro.tmp"
        target.write_text("x", encoding="utf-8")
        os.chmod(str(target), stat.S_IREAD)
        core._delete_by_handle(str(target))
        assert not target.exists()


# ---------------------------------------------------------------------------
# Старый L-1: необязательный пин SHA-256 для скачиваемой базы правил
# ---------------------------------------------------------------------------

class _FakeResponse:
    def __init__(self, data: bytes, url: str):
        self.data = data
        self.url = url
        self.pos = 0
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def geturl(self):
        return self.url

    def read(self, size=-1):
        if self.pos >= len(self.data):
            return b""
        if not size or size < 0:
            size = len(self.data) - self.pos
        chunk = self.data[self.pos:self.pos + size]
        self.pos += len(chunk)
        return chunk


def _rules_text() -> str:
    parts = ["; test rules"]
    for index in range(12):
        parts.append(
            "[Vendor Cache {}]\n"
            "FileKey1=%LocalAppData%\\Vendor\\App{}\\Cache|*.*|RECURSE\n".format(
                index, index))
    return "\n".join(parts)


class TestRulesSha256Pin:
    URL = "https://raw.githubusercontent.com/MoscaDotTo/Winapp2/master/Winapp2.ini"

    def _run(self, tmp_path, monkeypatch, pin, data):
        monkeypatch.setattr(apps, "rules_url", lambda: self.URL)
        monkeypatch.setattr(cs, "get_rules_sha256", lambda: pin)
        monkeypatch.setattr(
            urllib.request, "urlopen",
            lambda request, timeout=30: _FakeResponse(data, self.URL))
        dest = os.path.join(os.environ["TEMP"], "winapp2.ini")
        return dest, apps.download_rules(
            dest=dest, record=False, safe_only=False)

    def test_mismatched_pin_cancels_download(self, tmp_path, monkeypatch):
        data = _rules_text().encode("utf-8")
        dest = os.path.join(os.environ["TEMP"], "winapp2.ini")
        with pytest.raises(apps.RulesDownloadError) as excinfo:
            self._run(tmp_path, monkeypatch, "0" * 64, data)
        assert excinfo.value.code == "hash"
        assert not os.path.exists(dest)

    def test_matching_pin_accepts_download(self, tmp_path, monkeypatch):
        data = _rules_text().encode("utf-8")
        digest = hashlib.sha256(data).hexdigest()
        dest, result = self._run(tmp_path, monkeypatch, digest, data)
        assert result["bytes"] == len(data)
        with open(dest, "rb") as handle:
            assert handle.read() == data

    def test_settings_sha256_validation(self, monkeypatch):
        store = {}
        monkeypatch.setattr(cs, "_settings", types.SimpleNamespace(
            get=lambda name, default="": store.get(name, default),
            set=lambda name, value: store.update({name: value}) or True))
        assert cs.get_rules_sha256() == ""
        assert cs.set_rules_sha256("not-a-hash") is False
        good = "a" * 64
        assert cs.set_rules_sha256(good.upper()) is True
        assert cs.get_rules_sha256() == good
        assert cs.set_rules_sha256("") is True
        assert cs.get_rules_sha256() == ""
