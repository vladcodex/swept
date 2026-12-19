# -*- coding: utf-8 -*-
"""Тесты оптимизированной логики очистки (cleaner_core).

Проверяют именно то, что изменилось при ускорении горячего пути:

* reparse-точка определяется по st_file_attributes из одного lstat;
* safe_delete_file не вызывает isfile/chmod на успешном пути, а снимает
  «только чтение» лениво — по факту winerror 5;
* статусы удаления (ok / simulated / missing / denied / error / blocked)
  сохранены;
* _in_allowed ищет разрешённый каталог подъёмом по родителям и сверяет
  реальные пути, не ломаясь на корне диска и похожих префиксах;
* строковые проверки (is_protected, is_credential_file, path_danger_reason,
  _is_abs_fast) не разошлись с прежней семантикой.

Изоляция: реальные файлы создаются только в tmp_path (песочница conftest),
системные вызовы при необходимости подменяются заглушками.
"""

from __future__ import annotations

import errno
import os
import stat
import types

import pytest

import cleaner_core as core
from conftest import make_junction


def _winerror(code: int) -> OSError:
    exc = OSError(errno.EACCES, "test error")
    exc.winerror = code
    return exc


class TestIsReparsePoint:
    def test_uses_lstat_attributes_without_islink(self, monkeypatch):
        info = types.SimpleNamespace(
            st_file_attributes=core.FILE_ATTRIBUTE_REPARSE_POINT)
        monkeypatch.setattr(core.os, "lstat", lambda p: info)

        def fail_islink(p):
            raise AssertionError("os.path.islink не должен вызываться")

        monkeypatch.setattr(core.os.path, "islink", fail_islink)
        assert core.is_reparse_point(r"C:\Temp\link") is True

    def test_ordinary_attributes_are_not_reparse(self, monkeypatch):
        info = types.SimpleNamespace(st_file_attributes=0x20)  # ARCHIVE
        monkeypatch.setattr(core.os, "lstat", lambda p: info)

        def fail_islink(p):
            raise AssertionError("os.path.islink не должен вызываться")

        monkeypatch.setattr(core.os.path, "islink", fail_islink)
        assert core.is_reparse_point(r"C:\Temp\file.tmp") is False

    def test_fallback_to_islink_without_attributes(self, monkeypatch):
        info = types.SimpleNamespace(st_file_attributes=None)
        monkeypatch.setattr(core.os, "lstat", lambda p: info)
        monkeypatch.setattr(core.os.path, "islink", lambda p: True)
        assert core.is_reparse_point(r"C:\Temp\x") is True
        monkeypatch.setattr(core.os.path, "islink", lambda p: False)
        assert core.is_reparse_point(r"C:\Temp\x") is False

    def test_missing_path_is_not_reparse(self, monkeypatch):
        def fail_lstat(p):
            raise FileNotFoundError(p)

        monkeypatch.setattr(core.os, "lstat", fail_lstat)
        assert core.is_reparse_point(r"C:\Temp\gone") is False

    def test_real_file_in_sandbox_is_not_reparse(self, tmp_path):
        f = tmp_path / "plain.txt"
        f.write_text("x", encoding="utf-8")
        assert core.is_reparse_point(str(f)) is False

    def test_real_junction_is_reparse(self, tmp_path):
        target = tmp_path / "target"
        target.mkdir()
        link = tmp_path / "link"
        if not make_junction(link, target):
            pytest.skip("junction cannot be created in this environment")
        assert core.is_reparse_point(str(link)) is True


class TestSafeDeleteFileStatuses:
    def test_writable_file_deleted_without_chmod(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        f = root / "a.tmp"
        f.write_text("x", encoding="utf-8")

        def fail_chmod(path, mode):
            raise AssertionError("chmod не должен вызываться для обычного файла")

        monkeypatch.setattr(core.os, "chmod", fail_chmod)
        assert core.safe_delete_file(str(f), allowed) == "ok"
        assert not f.exists()

    def test_readonly_file_is_deleted(self, allowed_dir):
        allowed, root = allowed_dir
        f = root / "ro.tmp"
        f.write_text("x", encoding="utf-8")
        os.chmod(str(f), stat.S_IREAD)

        assert core.safe_delete_file(str(f), allowed) == "ok"
        assert not f.exists()

    def test_lazy_chmod_on_access_denied(self, allowed_dir, monkeypatch):
        # Первый отказ (winerror 5) на файле доступном на запись: chmod не
        # нужен, повторять удаление не за чем — "denied".
        allowed, root = allowed_dir
        f = root / "locked.tmp"
        f.write_text("x", encoding="utf-8")
        calls = {"delete": 0, "chmod": 0}

        def fake_delete(path):
            calls["delete"] += 1
            raise _winerror(5)

        def fake_chmod(path, mode):
            calls["chmod"] += 1

        monkeypatch.setattr(core, "_delete_one", fake_delete)
        monkeypatch.setattr(core.os, "chmod", fake_chmod)
        assert core.safe_delete_file(str(f), allowed) == "denied"
        assert calls == {"delete": 1, "chmod": 0}
        assert f.exists()

    def test_chmod_retry_when_file_is_readonly(self, allowed_dir, monkeypatch):
        # «Только чтение» снимается на дескрипторе (FileBasicInfo), без
        # os.chmod по имени: файл удаляется, chmod не вызывается вовсе.
        allowed, root = allowed_dir
        f = root / "ro2.tmp"
        f.write_text("x", encoding="utf-8")
        os.chmod(str(f), stat.S_IREAD)

        def fail_chmod(path, mode):
            raise AssertionError("chmod по имени не должен вызываться")

        monkeypatch.setattr(core.os, "chmod", fail_chmod)
        assert core.safe_delete_file(str(f), allowed) == "ok"
        assert not f.exists()

    def test_missing_file_reported(self, allowed_dir):
        allowed, root = allowed_dir
        assert core.safe_delete_file(str(root / "nope.tmp"), allowed) == "missing"

    def test_winerror_2_and_3_are_missing(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        for code in (2, 3):
            f = root / "race{}.tmp".format(code)
            f.write_text("x", encoding="utf-8")

            def fake_delete(path, code=code):
                raise _winerror(code)

            monkeypatch.setattr(core, "_delete_one", fake_delete)
            assert core.safe_delete_file(str(f), allowed) == "missing", code

    def test_is_a_directory_error_is_missing(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        f = root / "dir.tmp"
        f.write_text("x", encoding="utf-8")

        def fake_delete(path):
            raise IsADirectoryError(path)

        monkeypatch.setattr(core, "_delete_one", fake_delete)
        assert core.safe_delete_file(str(f), allowed) == "missing"

    def test_real_directory_returns_missing(self, allowed_dir):
        allowed, root = allowed_dir
        sub = root / "sub"
        sub.mkdir()
        assert core.safe_delete_file(str(sub), allowed) == "missing"
        assert sub.is_dir()

    def test_sharing_violation_retries_then_ok(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        f = root / "busy.tmp"
        f.write_text("x", encoding="utf-8")
        real_delete = core._delete_one
        sleeps = []
        attempts = {"n": 0}

        def fake_delete(path):
            attempts["n"] += 1
            if attempts["n"] <= 2:
                raise _winerror(32)
            return real_delete(path)

        monkeypatch.setattr(core, "_delete_one", fake_delete)
        monkeypatch.setattr(core.time, "sleep", lambda s: sleeps.append(s))
        assert core.safe_delete_file(str(f), allowed) == "ok"
        assert attempts["n"] == 3
        assert sleeps == [0.15, 0.3]
        assert not f.exists()

    def test_sharing_violation_exhausts_retries(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        f = root / "busy2.tmp"
        f.write_text("x", encoding="utf-8")
        sleeps = []
        attempts = {"n": 0}

        def fake_delete(path):
            attempts["n"] += 1
            raise _winerror(32)

        monkeypatch.setattr(core, "_delete_one", fake_delete)
        monkeypatch.setattr(core.time, "sleep", lambda s: sleeps.append(s))
        assert core.safe_delete_file(str(f), allowed) == "error"
        # 1 попытка + 3 повтора (attempt < 3), задержка удваивается
        assert attempts["n"] == 4
        assert sleeps == [0.15, 0.3, 0.6]
        assert f.exists()

    def test_unknown_error_returns_error(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        f = root / "err.tmp"
        f.write_text("x", encoding="utf-8")

        def fake_delete(path):
            raise _winerror(1)

        monkeypatch.setattr(core, "_delete_one", fake_delete)
        assert core.safe_delete_file(str(f), allowed) == "error"

    def test_dry_run_simulates_and_does_not_delete(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        f = root / "dry.tmp"
        f.write_text("x", encoding="utf-8")

        def fail_remove(path):
            raise AssertionError("в dry_run удаление недопустимо")

        monkeypatch.setattr(core.os, "remove", fail_remove)
        assert core.safe_delete_file(str(f), allowed, dry_run=True) == "simulated"
        assert f.exists()
        assert core.safe_delete_file(str(root / "gone.tmp"), allowed,
                                     dry_run=True) == "missing"

    def test_reparse_is_blocked(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        f = root / "link.tmp"
        f.write_text("x", encoding="utf-8")
        monkeypatch.setattr(core, "is_reparse_point", lambda p: True)
        assert core.safe_delete_file(str(f), allowed) == "blocked"
        assert f.exists()


class TestInAllowedFastPath:
    def test_nested_file_with_many_allowed_dirs(self, allowed_dir):
        allowed, root = allowed_dir
        deep = root / "a" / "b" / "c"
        deep.mkdir(parents=True)
        f = deep / "x.tmp"
        f.write_text("x", encoding="utf-8")
        for i in range(200):
            key = core._norm(r"C:\Fake\cat{}".format(i))
            allowed["dirs"].add(key)
            allowed["real_dirs"][key] = key
        assert core._in_allowed(str(f), allowed) is True

    def test_sibling_prefix_is_rejected(self, allowed_dir):
        allowed, root = allowed_dir
        sibling = root.parent / (root.name + "2")
        sibling.mkdir()
        f = sibling / "x.tmp"
        f.write_text("x", encoding="utf-8")
        assert core._in_allowed(str(f), allowed) is False

    def test_allowed_root_itself_is_allowed(self, allowed_dir):
        allowed, root = allowed_dir
        assert core._in_allowed(str(root), allowed) is True

    def test_check_reparse_false_skips_probe(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        f = root / "x.tmp"
        f.write_text("x", encoding="utf-8")

        def fail_probe(path):
            raise AssertionError("reparse-проверка не должна вызываться")

        monkeypatch.setattr(core, "is_reparse_point", fail_probe)
        assert core._in_allowed(str(f), allowed, check_reparse=False) is True
        with pytest.raises(AssertionError):
            core._in_allowed(str(f), allowed)

    def test_allowed_root_on_drive_root(self, monkeypatch):
        # Регрессия: у корня "C:\Temp" родитель "C:\" уже оканчивается
        # слэшем; склейка "родитель + sep + имя" давала "c:\\temp", и сам
        # разрешённый каталог выпадал из белого списка.
        root = r"C:\Temp"
        key = core._norm(root)
        allowed = {"dirs": {key}, "files": set(), "real_dirs": {key: key}}
        monkeypatch.setattr(core, "_real_dir", lambda d: core._norm(d))
        monkeypatch.setattr(core, "_is_sensitive_norm", lambda p: False)
        monkeypatch.setattr(core, "is_reparse_point", lambda p: False)
        assert core._in_allowed(root, allowed) is True
        assert core._in_allowed(root + r"\sub\file.tmp", allowed) is True
        assert core._in_allowed(r"C:\Temp2\file.tmp", allowed) is False

    def test_personal_folder_is_still_blocked(self, tmp_path):
        home = os.environ["USERPROFILE"]
        root = os.path.join(home, "Documents", "cache")
        os.makedirs(root, exist_ok=True)
        key = core._norm(root)
        allowed = {
            "dirs": {key},
            "files": set(),
            "real_dirs": {key: core._real_norm(root)},
        }
        f = os.path.join(root, "x.tmp")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("x")
        assert core._in_allowed(f, allowed) is False


class TestStringHelpers:
    @pytest.mark.parametrize("path", [
        "", "C:\\x", "C:/x", "C:", "C:\\", "\\x", "\\\\srv\\share\\x",
        "\\\\?\\C:\\x", "relative", "relative\\x", "c:/a/b", "1:\\x",
    ])
    def test_is_abs_fast_matches_isabs(self, path):
        assert core._is_abs_fast(path) == os.path.isabs(path)

    @pytest.mark.parametrize("path,expected", [
        (r"C:\Users\A\AppData\Local\Google\Chrome\User Data\Default\Login Data", True),
        (r"C:\Users\A\LOGIN DATA", True),
        (r"C:/Users/A/Login Data", True),
        (r"C:\Users\A\Login Data ", True),
        (r"C:\Users\A\Local State", True),
        (r"C:\Users\A\login data-journal", True),
        (r"C:\Users\A\Login Data.bak", False),
        (r"C:\Users\A\Local State2", False),
        ("Login Data", True),
        ("", False),
    ])
    def test_credential_file(self, path, expected):
        assert core.is_credential_file(path) is expected

    def test_protected_zone_regressions(self, windir):
        assert core.is_protected(os.path.join(windir, "Temp", "pagefile.sys"))
        assert core.is_protected(os.path.join(windir, "win.ini"))
        assert not core.is_protected(os.path.join(windir, "Temp", "a1b2.tmp"))
        assert core.is_protected(r"C:\Users\Other\Documents\a.docx")
        home = os.environ["USERPROFILE"]
        assert core.is_protected(os.path.join(home, "Documents", "a.docx"))
        assert not core.is_protected(os.path.join(home, "Temp", "a.tmp"))
        assert core.is_protected(r"E:\$Recycle.Bin\S-1-5-21-1\x")

    @pytest.mark.parametrize("path,reason", [
        (r"C:\Temp\con.txt", "reserved"),
        (r"C:\Temp\CON", "reserved"),
        (r"C:\Temp\aux .jpg", "reserved"),
        (r"C:\Temp\prn.", "reserved"),
        (r"C:\Temp\lpt9", "reserved"),
        (r"C:\Temp\com10.log", ""),
        (r"C:\Temp\conin$", ""),
        (r"C:\Temp\clock$.x", "reserved"),
        (r"C:\Temp\file.txt::$DATA", "ads"),
        (r"C:\Temp\sub\file.tmp", ""),
    ])
    def test_danger_reason_reserved_names(self, path, reason):
        assert core.path_danger_reason(path) == reason

    def test_sensitive_cache_is_populated_and_reset(self):
        core.reset_protection_cache()
        assert core.is_sensitive_user_path(r"C:\Users\Other\Documents\x") is True
        assert core.is_sensitive_user_path(r"C:\Users\Other\Documents\y") is True
        assert len(core._sensitive_dir_cache) >= 1
        core.reset_protection_cache()
        assert core._sensitive_dir_cache == {}
        assert core._norm_cache == {}
        assert core._danger_cache == {}
        assert core._canon_cache == {}
