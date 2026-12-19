# -*- coding: utf-8 -*-
"""Настройки в портативном режиме: атомарная запись без предсказуемого имени."""

from __future__ import annotations

import json

import cleaner_settings as settings


def _store(tmp_path, monkeypatch):
    target = tmp_path / "settings.json"
    monkeypatch.setattr(settings, "_json_path", lambda: str(target))
    return settings.Settings(), target


class TestWriteFile:
    def test_creates_file(self, tmp_path, monkeypatch):
        store, target = _store(tmp_path, monkeypatch)
        assert store._write_file("Language", "en")
        assert json.loads(target.read_text(encoding="utf-8"))["Language"] == "en"

    def test_keeps_other_keys(self, tmp_path, monkeypatch):
        store, target = _store(tmp_path, monkeypatch)
        store._write_file("Language", "en")
        store._write_file("Theme", "dark")
        data = json.loads(target.read_text(encoding="utf-8"))
        assert data == {"Language": "en", "Theme": "dark"}

    def test_no_temp_file_left(self, tmp_path, monkeypatch):
        store, _target = _store(tmp_path, monkeypatch)
        store._write_file("Language", "en")
        leftovers = [p.name for p in tmp_path.iterdir()
                     if p.name.startswith(".settings-")]
        assert leftovers == []

    def test_predictable_temp_name_is_not_reused(self, tmp_path, monkeypatch):
        # Раньше временный файл назывался "settings.json.tmp" и открывался
        # обычным open("w"): заранее созданная ссылка с этим именем увела бы
        # запись в чужой файл. Теперь имя даёт mkstemp, а старый файл не
        # трогается вовсе.
        store, target = _store(tmp_path, monkeypatch)
        decoy = tmp_path / (target.name + ".tmp")
        decoy.write_text("KEEP", encoding="utf-8")
        assert store._write_file("Language", "en")
        assert decoy.read_text(encoding="utf-8") == "KEEP"

    def test_broken_json_is_replaced(self, tmp_path, monkeypatch):
        store, target = _store(tmp_path, monkeypatch)
        target.write_text("{broken", encoding="utf-8")
        assert store._write_file("Language", "ru")
        assert json.loads(target.read_text(encoding="utf-8"))["Language"] == "ru"

    def test_unwritable_target_reports_false(self, tmp_path, monkeypatch):
        store, _target = _store(tmp_path, monkeypatch)
        monkeypatch.setattr(settings.os, "replace",
                            lambda *_args: (_ for _ in ()).throw(OSError("locked")))
        assert store._write_file("Language", "en") is False
