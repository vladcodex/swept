# -*- coding: utf-8 -*-
"""Резервные копии реестра: журнал и .reg пишутся безопасно.

Страховка перед удалением — последнее, что должно подводить. Здесь
проверяется, что файлы перезаписываются целиком, что дописывание не уходит
по ссылке и что объект не стирает прошлый снимок до первой записи.
"""

from __future__ import annotations

import json

import pytest

import cleaner_registry as registry
import cleaner_safeio as safeio

ENTRY = {
    "root": "HKCU",
    "path": r"Software\Vendor\App",
    "kind": "value",
    "value": "MRU",
    "type": 1,
    "data": "x",
}


def _backup(tmp_path):
    return registry.Backup(path=str(tmp_path / "registry-backup.jsonl"))


class TestBackup:
    def test_does_not_touch_file_before_first_write(self, tmp_path):
        target = tmp_path / "registry-backup.jsonl"
        target.write_text("old\n", encoding="utf-8")
        _backup(tmp_path)
        assert target.read_text(encoding="utf-8") == "old\n"

    def test_first_write_replaces_old_snapshot(self, tmp_path):
        target = tmp_path / "registry-backup.jsonl"
        target.write_text("old\n", encoding="utf-8")
        backup = _backup(tmp_path)
        backup.write(ENTRY)
        lines = target.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1
        assert json.loads(lines[0])["path"] == ENTRY["path"]

    def test_second_write_appends(self, tmp_path):
        backup = _backup(tmp_path)
        backup.write(ENTRY)
        backup.write(dict(ENTRY, value="Other"))
        lines = (tmp_path / "registry-backup.jsonl").read_text(
            encoding="utf-8").splitlines()
        assert len(lines) == 2
        assert backup.ready

    def test_reg_file_written(self, tmp_path):
        backup = _backup(tmp_path)
        backup.write(ENTRY)
        text = (tmp_path / "registry-backup.reg").read_text(encoding="utf-16")
        assert "Windows Registry Editor Version 5.00" in text
        assert r"[HKCU\Software\Vendor\App]" in text

    def test_write_all_replaces_snapshot(self, tmp_path):
        backup = _backup(tmp_path)
        backup.write(ENTRY)
        backup.write_all([ENTRY, ENTRY])
        lines = (tmp_path / "registry-backup.jsonl").read_text(
            encoding="utf-8").splitlines()
        assert len(lines) == 2

    def test_write_all_ignores_non_dicts(self, tmp_path):
        backup = _backup(tmp_path)
        backup.write_all([ENTRY, "junk", None])
        lines = (tmp_path / "registry-backup.jsonl").read_text(
            encoding="utf-8").splitlines()
        assert len(lines) == 1

    def test_write_refuses_reparse_target(self, tmp_path, monkeypatch):
        backup = _backup(tmp_path)
        monkeypatch.setattr(safeio, "is_reparse", lambda _path: True)
        with pytest.raises(OSError):
            backup.write(ENTRY)
        assert not backup.ready

    def test_no_temp_files_left(self, tmp_path):
        backup = _backup(tmp_path)
        backup.write(ENTRY)
        leftovers = [p.name for p in tmp_path.iterdir()
                     if p.name.startswith(".swept-")]
        assert leftovers == []
