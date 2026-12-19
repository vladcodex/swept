# -*- coding: utf-8 -*-
"""Пути к штатным утилитам: никогда из PATH.

Регрессия, которую держит этот тест: в cleaner_diagnose оставался откат к
короткому имени "powershell.exe". Для имени без пути CreateProcess ищет в
каталоге exe, текущем каталоге и PATH, а приложение работает с правами
администратора — подложенный файл унаследовал бы повышение прав.
"""

from __future__ import annotations

import os

import cleaner_diagnose as diag


class TestSystemToolPath:
    def test_powershell_path_is_absolute(self):
        path = diag._powershell()
        assert os.path.isabs(path)

    def test_powershell_path_inside_system32(self):
        path = diag._powershell().lower()
        assert "system32" in path
        assert path.endswith("powershell.exe")

    def test_never_bare_name(self):
        assert diag._powershell().strip().lower() != "powershell.exe"

    def test_ignores_path_environment(self, monkeypatch, tmp_path):
        # Подменённый PATH не должен влиять на выбор файла.
        monkeypatch.setenv("PATH", str(tmp_path))
        assert "system32" in diag._powershell().lower()
