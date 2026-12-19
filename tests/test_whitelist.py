# -*- coding: utf-8 -*-
"""Белый список и решения об удалении.

Проверяется то, что защищает от «чистки не того»: файл вне разрешённого
каталога, ссылка внутри каталога, подмена родительского каталога на junction.
Реальные удаления выполняются только во временном каталоге теста.
"""

from __future__ import annotations

import os

import cleaner_core as core
from conftest import make_junction


class TestInAllowed:
    def test_file_inside_allowed_dir(self, allowed_dir):
        allowed, root = allowed_dir
        target = root / "a.tmp"
        target.write_text("x", encoding="utf-8")
        assert core._in_allowed(str(target), allowed)

    def test_file_outside_allowed_dir(self, allowed_dir, tmp_path):
        allowed, _root = allowed_dir
        other = tmp_path / "other.tmp"
        other.write_text("x", encoding="utf-8")
        assert not core._in_allowed(str(other), allowed)

    def test_sibling_with_similar_prefix(self, allowed_dir, tmp_path):
        # "cache2" не должен считаться частью "cache".
        allowed, root = allowed_dir
        sibling = tmp_path / "cache2"
        sibling.mkdir()
        target = sibling / "a.tmp"
        target.write_text("x", encoding="utf-8")
        assert not core._in_allowed(str(target), allowed)

    def test_reparse_file_blocked(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        target = root / "link.tmp"
        target.write_text("x", encoding="utf-8")
        monkeypatch.setattr(core, "is_reparse_point", lambda _path: True)
        assert not core._in_allowed(str(target), allowed)

    def test_junction_escape_blocked(self, allowed_dir, monkeypatch):
        # Родитель «находится» в разрешённом каталоге, но реальный путь ведёт
        # в System32 — удаление обязано быть запрещено.
        allowed, root = allowed_dir
        target = root / "kernel32.dll"
        target.write_text("x", encoding="utf-8")
        monkeypatch.setattr(core, "_real_dir",
                            lambda _path: core._norm(r"C:\Windows\System32"))
        assert not core._in_allowed(str(target), allowed)

    def test_real_junction_escape_blocked(self, allowed_dir, tmp_path):
        # Настоящий junction внутри разрешённого каталога ведёт в другой
        # каталог: файл по этому пути удалять нельзя.
        allowed, root = allowed_dir
        target = tmp_path / "elsewhere"
        target.mkdir()
        link = root / "link"
        if not make_junction(link, target):
            import pytest
            pytest.skip("junction cannot be created in this environment")
        assert not core._in_allowed(str(link / "a.txt"), allowed)

    def test_explicit_file_outside_personal_dirs(self, allowed_dir):
        allowed, _root = allowed_dir
        home = os.environ["USERPROFILE"]
        doc = os.path.join(home, "Documents", "report.docx")
        allowed["files"].add(core._norm(doc))
        assert not core._in_allowed(doc, allowed)


class TestSafeDeleteFile:
    def test_empty_path_blocked(self, allowed_dir):
        allowed, _root = allowed_dir
        assert core.safe_delete_file("", allowed) == "blocked"

    def test_nul_byte_blocked(self, allowed_dir, tmp_path):
        allowed, _root = allowed_dir
        assert core.safe_delete_file(str(tmp_path) + "\x00a", allowed) == "blocked"

    def test_device_prefix_blocked(self, allowed_dir, tmp_path):
        allowed, _root = allowed_dir
        assert core.safe_delete_file("\\\\?\\" + str(tmp_path), allowed) == "blocked"

    def test_ads_blocked(self, allowed_dir, tmp_path):
        allowed, _root = allowed_dir
        target = str(tmp_path / "file.txt") + "::$DATA"
        assert core.safe_delete_file(target, allowed) == "blocked"

    def test_protected_path_blocked(self, allowed_dir, windir):
        allowed, _root = allowed_dir
        assert core.safe_delete_file(os.path.join(windir, "win.ini"), allowed) == "blocked"

    def test_outside_whitelist_blocked(self, allowed_dir, tmp_path):
        allowed, _root = allowed_dir
        other = tmp_path / "outside.tmp"
        other.write_text("x", encoding="utf-8")
        assert core.safe_delete_file(str(other), allowed) == "blocked"
        assert other.exists()

    def test_missing_file_reported(self, allowed_dir):
        allowed, root = allowed_dir
        assert core.safe_delete_file(str(root / "nope.tmp"), allowed) == "missing"

    def test_dry_run_does_not_delete(self, allowed_dir):
        allowed, root = allowed_dir
        target = root / "keep.tmp"
        target.write_text("x", encoding="utf-8")
        assert core.safe_delete_file(str(target), allowed, dry_run=True) == "simulated"
        assert target.exists()

    def test_real_file_is_deleted(self, allowed_dir):
        allowed, root = allowed_dir
        target = root / "gone.tmp"
        target.write_text("x", encoding="utf-8")
        assert core.safe_delete_file(str(target), allowed) == "ok"
        assert not target.exists()

    def test_reparse_file_not_deleted(self, allowed_dir, monkeypatch):
        allowed, root = allowed_dir
        target = root / "link.tmp"
        target.write_text("x", encoding="utf-8")
        monkeypatch.setattr(core, "is_reparse_point", lambda _path: True)
        assert core.safe_delete_file(str(target), allowed) == "blocked"
        assert target.exists()
