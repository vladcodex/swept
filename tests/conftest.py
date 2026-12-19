# -*- coding: utf-8 -*-
"""Общие фикстуры: синтетическое окружение и жёсткая песочница.

Тесты запускаются на реальной машине, поэтому изоляция здесь не «по
договорённости», а принудительная:

* переменные путей (USERPROFILE, LOCALAPPDATA, APPDATA, TEMP, ProgramData)
  подменяются на каталог теста, кэши списков защиты сбрасываются;
* фикстура ``sandbox_guard`` перекрывает удаление, переименование, chmod,
  открытие на запись и сокеты: любая попытка выйти за пределы ``tmp_path``
  валит тест с AssertionError до того, как операция выполнится.

Имена путей вида C:\\Windows используются только как строки для проверки
вердиктов: ``is_protected`` и ``is_sane_root`` не открывают файлы. Единственное
чтение с диска — lstat/reparse-проверки, они ничего не меняют.
"""

from __future__ import annotations

import builtins
import os
import pathlib
import socket
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cleaner_core as core  # noqa: E402

# Куда писать можно: сам каталог теста и служебные каталоги Python/pytest,
# которые появляются независимо от тестов (байткод и кэш прогонов).
_EXTRA_WRITABLE = (
    ROOT / "__pycache__",
    ROOT / "tests" / "__pycache__",
    ROOT / ".pytest_cache",
)

_WRITE_MODES = ("w", "a", "x", "+")
_WRITE_FLAGS = (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND
                | os.O_TRUNC)


def _norm(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _is_inside(candidate: str, roots) -> bool:
    for root in roots:
        if candidate == root or candidate.startswith(root + os.sep):
            return True
    return False


@pytest.fixture(autouse=True)
def sandbox_guard(monkeypatch, tmp_path):
    """Запрещает любые изменения файлов за пределами каталога теста.

    Перекрываются именно изменяющие операции: удаление, переименование,
    подмена, chmod, открытие на запись и сетевые соединения. Чтение не
    трогается — иначе тесты не смогли бы проверять reparse-атрибуты.
    """
    roots = tuple(_norm(p) for p in (tmp_path, *_EXTRA_WRITABLE))

    def guard(path, action: str) -> None:
        if isinstance(path, int):
            return
        if _is_inside(_norm(path), roots):
            return
        raise AssertionError(
            "тест пытается выполнить {} с путём вне песочницы: {!r}".format(
                action, str(path)))

    def wrap_one(original, action):
        def wrapper(path, *args, **kwargs):
            guard(path, action)
            return original(path, *args, **kwargs)
        return wrapper

    for name in ("remove", "unlink", "rmdir", "chmod", "truncate"):
        monkeypatch.setattr(os, name, wrap_one(getattr(os, name), name))

    def replace(src, dst, *args, **kwargs):
        guard(src, "os.replace(src)")
        guard(dst, "os.replace(dst)")
        return original_replace(src, dst, *args, **kwargs)

    original_replace = os.replace
    monkeypatch.setattr(os, "replace", replace)

    def rename(src, dst, *args, **kwargs):
        guard(src, "os.rename(src)")
        guard(dst, "os.rename(dst)")
        return original_rename(src, dst, *args, **kwargs)

    original_rename = os.rename
    monkeypatch.setattr(os, "rename", rename)

    def os_open(path, flags, *args, **kwargs):
        if flags & _WRITE_FLAGS:
            guard(path, "os.open на запись")
        return original_os_open(path, flags, *args, **kwargs)

    original_os_open = os.open
    monkeypatch.setattr(os, "open", os_open)

    def builtin_open(file, mode="r", *args, **kwargs):
        if any(ch in mode for ch in _WRITE_MODES):
            guard(file, "open({!r}, {!r})".format(str(file), mode))
        return original_open(file, mode, *args, **kwargs)

    original_open = builtins.open
    monkeypatch.setattr(builtins, "open", builtin_open)

    def no_network(*_args, **_kwargs):
        raise AssertionError("тест пытается открыть сетевое соединение")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket.socket, "connect_ex", no_network)

    yield


@pytest.fixture(autouse=True)
def isolate_env(monkeypatch, tmp_path):
    """Синтетический профиль пользователя и пустые кэши путей на каждый тест."""
    home = tmp_path / "home"
    for name in ("AppData/Local", "AppData/Roaming", "Temp",
                 "Documents", "Desktop", "Downloads", "Pictures"):
        (home / name).mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("TEMP", str(home / "Temp"))
    monkeypatch.setenv("TMP", str(home / "Temp"))
    monkeypatch.setenv("ProgramData", str(tmp_path / "ProgramData"))
    monkeypatch.setenv("SWEPT_PORTABLE", "1")

    core.reset_protection_cache()
    core._short_name_cache.clear()
    core._real_dir_cache.clear()
    yield
    core.reset_protection_cache()
    core._short_name_cache.clear()
    core._real_dir_cache.clear()


@pytest.fixture
def windir() -> str:
    """Каталог Windows текущей машины — как строка, без обращения к диску."""
    return os.environ.get("SystemRoot") or r"C:\Windows"


@pytest.fixture
def allowed_dir(tmp_path):
    """Белый список из одного разрешённого каталога, как его строит build_allowed."""
    root = tmp_path / "cache"
    root.mkdir()
    key = core._norm(str(root))
    return {
        "dirs": {key},
        "files": set(),
        "real_dirs": {key: core._real_norm(str(root))},
    }, root


# ---------------------------------------------------------------------------
# Совместимость со старым набором тестов (test_safety, test_delete, test_cli)
# ---------------------------------------------------------------------------
class FakeSystem:
    """Временная «система»: набор путей, похожий на настоящий Windows."""

    def __init__(self, root):
        self.root = root
        self.home = root / "home"
        self.local = self.home / "AppData" / "Local"
        self.roaming = self.home / "AppData" / "Roaming"
        self.temp = self.local / "Temp"
        self.windir = root / "Windows"
        self.system32 = self.windir / "System32"
        self.program_files = root / "Program Files"
        self.program_files_x86 = root / "Program Files (x86)"
        self.programdata = root / "ProgramData"
        self.steam = self.program_files_x86 / "Steam"

    def make_dirs(self) -> None:
        for path in (
            self.temp,
            self.roaming,
            self.system32,
            self.program_files,
            self.steam,
            self.programdata,
        ):
            path.mkdir(parents=True, exist_ok=True)


@pytest.fixture
def fake_env(tmp_path, monkeypatch):
    """Подменяет переменные окружения на временную систему (как в старых тестах)."""
    system = FakeSystem(tmp_path / "sys")
    system.make_dirs()
    monkeypatch.setenv("USERPROFILE", str(system.home))
    monkeypatch.setenv("LOCALAPPDATA", str(system.local))
    monkeypatch.setenv("APPDATA", str(system.roaming))
    monkeypatch.setenv("TEMP", str(system.temp))
    monkeypatch.setenv("TMP", str(system.temp))
    monkeypatch.setenv("SystemRoot", str(system.windir))
    monkeypatch.setenv("windir", str(system.windir))
    monkeypatch.setenv("ProgramFiles", str(system.program_files))
    monkeypatch.setenv("ProgramFiles(x86)", str(system.program_files_x86))
    monkeypatch.setenv("ProgramData", str(system.programdata))
    monkeypatch.delenv("SWEPT_PORTABLE", raising=False)
    core.reset_protection_cache()
    try:
        yield system
    finally:
        core.reset_protection_cache()


@pytest.fixture
def cache_dir(fake_env):
    """Существующий каталог внутри %LOCALAPPDATA% — типичная цель очистки."""
    path = fake_env.local / "AppDataCache" / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture
def allowed(cache_dir):
    """Белый список ровно из одного каталога (старое имя фикстуры)."""
    normalized = core._norm(str(cache_dir))
    return {
        "dirs": {normalized},
        "files": set(),
        "real_dirs": {normalized: core._real_norm(str(cache_dir))},
    }


def make_junction(link, target) -> bool:
    """Создаёт junction. Возвращает False, если среда этого не позволяет."""
    import subprocess
    if os.name != "nt":
        return False
    try:
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return os.path.exists(str(link))
