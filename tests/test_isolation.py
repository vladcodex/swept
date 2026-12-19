# -*- coding: utf-8 -*-
"""Проверка самой песочницы: за её пределы выйти нельзя.

Это тест на тестовую обвязку. Если он падает, значит `sandbox_guard` из
conftest.py больше не перекрывает изменяющие операции и остальным тестам
нельзя доверять: они могут писать на реальную машину.
"""

from __future__ import annotations

import os
import pathlib
import socket

import pytest

OUTSIDE = pathlib.Path(os.environ.get("SystemRoot") or r"C:\Windows")
# Заведомо несуществующие пути: если бы песочница не сработала, мы получили
# бы FileNotFoundError вместо AssertionError и точно ничего не испортили.
MISSING_OUTSIDE = OUTSIDE / "swept-isolation-probe-does-not-exist.tmp"


class TestSandboxBlocks:
    def test_write_outside_rejected(self):
        with pytest.raises(AssertionError, match="песочниц"):
            open(str(MISSING_OUTSIDE), "w", encoding="utf-8")
        assert not MISSING_OUTSIDE.exists()

    def test_append_outside_rejected(self):
        with pytest.raises(AssertionError, match="песочниц"):
            open(str(MISSING_OUTSIDE), "a", encoding="utf-8")

    def test_remove_outside_rejected(self):
        with pytest.raises(AssertionError, match="песочниц"):
            os.remove(str(MISSING_OUTSIDE))

    def test_replace_outside_rejected(self, tmp_path):
        source = tmp_path / "inside.txt"
        source.write_text("x", encoding="utf-8")
        with pytest.raises(AssertionError, match="песочниц"):
            os.replace(str(source), str(MISSING_OUTSIDE))

    def test_os_open_for_write_outside_rejected(self):
        with pytest.raises(AssertionError, match="песочниц"):
            os.open(str(MISSING_OUTSIDE), os.O_CREAT | os.O_WRONLY)

    def test_network_rejected(self):
        with pytest.raises(AssertionError, match="сетевое"):
            socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect(
                ("127.0.0.1", 9))


class TestSandboxAllows:
    def test_write_inside_allowed(self, tmp_path):
        target = tmp_path / "inside.txt"
        with open(str(target), "w", encoding="utf-8") as handle:
            handle.write("ok")
        assert target.read_text(encoding="utf-8") == "ok"

    def test_remove_inside_allowed(self, tmp_path):
        target = tmp_path / "inside.txt"
        target.write_text("ok", encoding="utf-8")
        os.remove(str(target))
        assert not target.exists()

    def test_atomic_writer_inside_allowed(self, tmp_path):
        import cleaner_safeio as safeio

        target = tmp_path / "file.json"
        with safeio.atomic_writer(str(target)) as handle:
            handle.write("payload")
        assert target.read_text(encoding="utf-8") == "payload"
