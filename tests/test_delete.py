#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
"""
Тесты белого списка и удаления.

Проверяется главное обещание программы: удалить можно только то, что попало
в белый список категории, а всё остальное — отказ, даже если путь передан
явно и выглядит безобидно.
"""

from __future__ import annotations

import os
import threading

import pytest

import cleaner_core as core


# --------------------------------------------------------------------------
# build_allowed — построение белого списка
# --------------------------------------------------------------------------
class TestBuildAllowed:
    def test_unsafe_roots_never_enter_whitelist(self, fake_env, monkeypatch):
        monkeypatch.setattr(core, "get_jobs", lambda key, selected=None: [
            {"type": "dir", "path": "C:\\"},
            {"type": "dir", "path": "C:\\Temp"},
            {"type": "dir", "path": str(fake_env.home)},
            {"type": "dir", "path": str(fake_env.home / "Documents" / "cache")},
        ])
        result = core.build_allowed("test")
        assert result["dirs"] == set()

    def test_safe_dir_enters_whitelist(self, fake_env, cache_dir, monkeypatch):
        monkeypatch.setattr(core, "get_jobs", lambda key, selected=None: [
            {"type": "dir", "path": str(cache_dir)},
        ])
        result = core.build_allowed("test")
        assert core._norm(str(cache_dir)) in result["dirs"]
        assert core._norm(str(cache_dir)) in result["real_dirs"]

    def test_file_job_requires_absolute_path(self, fake_env, monkeypatch):
        monkeypatch.setattr(core, "get_jobs", lambda key, selected=None: [
            {"type": "file", "path": "relative.log"},
            {"type": "file", "path": ""},
        ])
        assert core.build_allowed("test")["files"] == set()

    def test_file_job_with_absolute_path_enters_whitelist(
            self, fake_env, tmp_path, monkeypatch):
        target = tmp_path / "dump.dmp"
        target.write_bytes(b"x")
        monkeypatch.setattr(core, "get_jobs", lambda key, selected=None: [
            {"type": "file", "path": str(target)},
        ])
        assert core._norm(str(target)) in core.build_allowed("test")["files"]


# --------------------------------------------------------------------------
# clean_scan_result — пакетная очистка и статистика
# --------------------------------------------------------------------------
class TestCleanScanResult:
    def _result(self, files, dirs=(), **extra):
        result = {
            "key": "test",
            "files": list(files),
            "dirs": list(dirs),
            "errors": [],
            "total_size": sum(size for _path, size in files),
            "total_count": len(files),
            "recycle": None,
            "selected": None,
        }
        result.update(extra)
        return result

    def test_counts_match_reality(self, allowed, cache_dir):
        keep_outside = cache_dir.parent / "outside.tmp"
        keep_outside.write_bytes(b"x")
        blocked = cache_dir / "pagefile.sys"
        blocked.write_bytes(b"x")
        good1 = cache_dir / "a.tmp"
        good1.write_bytes(b"12345")
        good2 = cache_dir / "b.tmp"
        good2.write_bytes(b"123")

        files = [
            (str(good1), 5),
            (str(blocked), 1),
            (str(keep_outside), 1),
            (str(cache_dir / "ghost.tmp"), 0),
            (str(good2), 3),
        ]
        stats = core.clean_scan_result(self._result(files), allowed=allowed)

        assert stats["removed"] == 2
        assert stats["skipped"] == 3          # blocked + outside + missing
        assert stats["errors"] == 0
        assert stats["freed"] == 8
        assert not good1.exists() and not good2.exists()
        assert blocked.exists() and keep_outside.exists()

    def test_dry_run_removes_nothing(self, allowed, cache_dir):
        target = cache_dir / "a.tmp"
        target.write_bytes(b"12345")
        stats = core.clean_scan_result(
            self._result([(str(target), 5)]), dry_run=True, allowed=allowed)
        assert stats["removed"] == 1
        assert stats["freed"] == 5
        assert target.exists()

    def test_stop_event_interrupts_early(self, allowed, cache_dir):
        created = []
        files = []
        for index in range(10):
            path = cache_dir / "f{}.tmp".format(index)
            path.write_bytes(b"x")
            created.append(path)
            files.append((str(path), 1))

        stop = threading.Event()
        stop.set()
        stats = core.clean_scan_result(
            self._result(files), allowed=allowed, stop_event=stop)
        assert stats["removed"] == 0
        assert all(path.exists() for path in created)

    def test_emptied_directories_are_removed(self, allowed, cache_dir, tmp_path):
        # В некоторых песочницах os.rmdir перехватывается окружением (удаление
        # уходит в Корзину и может не сработать). Тогда проверять нечего —
        # сам код тут ни при чём; в обычной среде и в CI тест выполняется.
        probe = tmp_path / "probe_rmdir"
        probe.mkdir()
        try:
            os.rmdir(probe)
        except OSError:
            pass
        if probe.exists():
            pytest.skip("os.rmdir is intercepted by the environment")
        nested = cache_dir / "nested"
        nested.mkdir()
        stats = core.clean_scan_result(
            self._result([], dirs=[str(nested)]), allowed=allowed)
        assert stats["removed"] == 0
        assert not nested.exists()

    def test_progress_is_throttled_but_finishes_on_last_file(self, allowed, cache_dir):
        calls = []
        files = []
        for index in range(50):
            path = cache_dir / "p{}.tmp".format(index)
            path.write_bytes(b"x")
            files.append((str(path), 1))

        core.clean_scan_result(
            self._result(files),
            allowed=allowed,
            on_progress=lambda done, total: calls.append((done, total)),
        )
        # Сигнал не должен уходить на каждый файл, но последний обязан дойти.
        assert len(calls) < len(files)
        assert calls[-1] == (50, 50)


# --------------------------------------------------------------------------
# Битые записи в результате скана
#
# Результат приходит из scan_category и всегда содержит пары (путь, размер).
# Но если запись окажется испорченной, очистка обязана продолжить работу:
# к этому моменту часть файлов уже удалена, и падение на середине оставило бы
# статистику недосчитанной, а пользователя — без итога.
# --------------------------------------------------------------------------
class TestCleanScanResultBadInput:
    def _result(self, files):
        return {"key": "test", "files": files, "dirs": [], "errors": [],
                "total_size": 0, "total_count": len(files), "recycle": None,
                "selected": None}

    def test_entry_without_size_is_skipped(self, allowed, cache_dir):
        good = cache_dir / "good.tmp"
        good.write_bytes(b"12345")
        stats = core.clean_scan_result(
            self._result([("only-path",), (str(good), 5)]), allowed=allowed)
        assert stats["skipped"] == 1
        assert stats["removed"] == 1
        assert stats["freed"] == 5
        assert not good.exists()

    def test_none_entry_is_skipped(self, allowed, cache_dir):
        stats = core.clean_scan_result(self._result([None]), allowed=allowed)
        assert stats["skipped"] == 1
        assert stats["removed"] == 0
        assert stats["freed"] == 0

    def test_negative_size_does_not_subtract(self, allowed, cache_dir):
        """Отрицательный размер раньше вычитался из итога."""
        good = cache_dir / "neg.tmp"
        good.write_bytes(b"x")
        stats = core.clean_scan_result(
            self._result([(str(good), -1024)]), allowed=allowed)
        assert stats["removed"] == 1
        assert stats["freed"] == 0

    def test_non_numeric_size_counts_as_zero(self, allowed, cache_dir):
        good = cache_dir / "str.tmp"
        good.write_bytes(b"x")
        stats = core.clean_scan_result(
            self._result([(str(good), "abc")]), allowed=allowed)
        assert stats["removed"] == 1
        assert stats["freed"] == 0
        assert not good.exists()

    @pytest.mark.parametrize("bad", [None, [], "nope", 42])
    def test_non_dict_result_returns_empty_stats(self, bad, allowed):
        """Прерванное сканирование отдаёт None вместо словаря — очистка
        должна вернуть нули, а не упасть на result.get()."""
        stats = core.clean_scan_result(bad, allowed=allowed)
        assert stats == {"removed": 0, "skipped": 0, "errors": 0, "denied": 0,
                         "file_errors": 0, "freed": 0, "recycle_done": None,
                         "recycle_count": 0}

    @pytest.mark.parametrize("bad", ["oops", 42, [1, 2]])
    def test_bad_recycle_info_does_not_empty_bin(self, bad, allowed, monkeypatch):
        def forbidden():
            pytest.fail("real Recycle Bin must not be touched for bad input")

        monkeypatch.setattr(core, "empty_recycle_bin", forbidden)
        result = self._result([])
        result["recycle"] = bad
        stats = core.clean_scan_result(result, allowed=allowed)
        assert stats["recycle_done"] is None
        assert stats["recycle_count"] == 0
        assert stats["freed"] == 0
