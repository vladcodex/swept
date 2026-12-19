# -*- coding: utf-8 -*-
"""Запись файлов из привилегированного процесса (cleaner_safeio).

Проверяется, что журнал не открывается по ссылке и что каталог журнала
создаётся; жёсткая проверка DACL проверяется только когда есть права,
поэтому она вынесена в отдельный тест с пропуском.
"""

from __future__ import annotations

import os

import pytest

import cleaner_safeio as safeio


def _grant_back(path: str) -> None:
    """
    Возвращает текущему пользователю полный доступ на каталог.

    harden_dir по замыслу оставляет DACL, в которой есть только SYSTEM и
    Administrators. Для реального журнала это правильно, но в тестах такой
    каталог остаётся внутри tmp_path — и следующий запуск pytest не может
    его удалить (basetemp чистится на старте сессии). Владелец объекта
    неявно имеет WRITE_DAC, поэтому вернуть себе доступ можно без прав
    администратора.
    """
    if not safeio.IS_WINDOWS:
        return
    try:
        import ntsecuritycon
        import win32api
        import win32security
    except Exception:  # noqa: BLE001 - без pywin32 уборка просто не нужна
        return
    try:
        user_sid, _domain, _kind = win32security.LookupAccountName(
            None, win32api.GetUserName())
        sd = win32security.GetFileSecurity(
            path, win32security.DACL_SECURITY_INFORMATION)
        dacl = sd.GetSecurityDescriptorDacl()
        dacl.AddAccessAllowedAce(win32security.ACL_REVISION,
                                 ntsecuritycon.FILE_ALL_ACCESS, user_sid)
        sd.SetSecurityDescriptorDacl(1, dacl, 0)
        win32security.SetFileSecurity(
            path, win32security.DACL_SECURITY_INFORMATION, sd)
    except Exception:  # noqa: BLE001 - уборка не должна ронять тест
        pass


@pytest.fixture(autouse=True)
def _restore_tmp_dacl(tmp_path):
    """После теста возвращает доступ на каталоги, закрытые harden_dir."""
    yield
    for parts in (("private",), ("ProgramData", "Swept", "logs")):
        _grant_back(str(tmp_path.joinpath(*parts)))


class TestReparse:
    def test_missing_path_is_not_reparse(self, tmp_path):
        assert not safeio.is_reparse(str(tmp_path / "nope"))

    def test_ordinary_file_is_not_reparse(self, tmp_path):
        target = tmp_path / "file.log"
        target.write_text("x", encoding="utf-8")
        assert not safeio.is_reparse(str(target))

    def test_empty_and_none(self):
        assert not safeio.is_reparse("")
        assert not safeio.is_reparse(None)


class TestOpenAppend:
    def test_creates_and_appends(self, tmp_path):
        target = tmp_path / "log.txt"
        with safeio.open_append(str(target)) as handle:
            handle.write("first\n")
        with safeio.open_append(str(target)) as handle:
            handle.write("second\n")
        assert target.read_text(encoding="utf-8") == "first\nsecond\n"

    def test_refuses_reparse_target(self, tmp_path, monkeypatch):
        target = tmp_path / "log.txt"
        target.write_text("x", encoding="utf-8")
        monkeypatch.setattr(safeio, "is_reparse", lambda _path: True)
        with pytest.raises(OSError):
            safeio.open_append(str(target))

    def test_refuses_reparse_parent(self, tmp_path, monkeypatch):
        target = tmp_path / "log.txt"
        target.write_text("x", encoding="utf-8")
        def fake_is_reparse(path):
            return os.path.normcase(os.path.abspath(path)) == os.path.normcase(
                os.path.abspath(str(tmp_path)))

        monkeypatch.setattr(safeio, "is_reparse", fake_is_reparse)
        with pytest.raises(OSError):
            safeio.open_append(str(target))

    def test_refuses_hardlinked_file(self, tmp_path):
        """Жёсткая ссылка не reparse-точка, но писать в неё нельзя.

        У жёсткой ссылки нет атрибута reparse: это второе имя того же файла.
        Проверка идёт по счётчику ссылок на открытом дескрипторе, поэтому
        подмена файла между проверкой пути и открытием ничего не даёт.
        """
        target = tmp_path / "log.txt"
        target.write_text("secret", encoding="utf-8")
        link = tmp_path / "innocent.log"
        try:
            os.link(str(target), str(link))
        except (OSError, NotImplementedError, AttributeError):
            pytest.skip("жёсткие ссылки недоступны на этой ФС")
        with pytest.raises(OSError):
            safeio.open_append(str(link))

    def test_single_link_is_writable(self, tmp_path):
        # Обычный файл (одна ссылка) должен по-прежнему открываться.
        target = tmp_path / "log.txt"
        with safeio.open_append(str(target)) as handle:
            handle.write("ok\n")
        assert target.read_text(encoding="utf-8") == "ok\n"


class TestPrivateLog:
    def test_writes_into_private_dir(self, tmp_path):
        """Журнал пишется в приватный каталог, доступный ЭТОМУ процессу.

        Без повышения прав DACL «только SYSTEM и Administrators» закрывает
        каталог и для самого пользователя: harden_dir отрабатывает (владелец
        вправе менять DACL), а запись уже невозможна — тогда open_private_log
        штатно уходит в %LOCALAPPDATA%. Тест не должен зависеть от того,
        запущен ли он от администратора, поэтому проверяем оба допустимых
        места и то, что запись реально проходит.
        """
        import cleaner_core as core

        path, handle = safeio.open_private_log("test.log")
        assert path and handle is not None
        normalised = os.path.normcase(path)
        program_data = os.path.normcase(os.environ["ProgramData"])
        local_app_data = os.path.normcase(os.environ["LOCALAPPDATA"])
        if core.is_admin():
            # С правами администратора приватный каталог доступен на запись.
            assert normalised.startswith(program_data)
        else:
            # Без прав — либо приватный каталог, либо честный фолбэк.
            assert (normalised.startswith(program_data)
                    or normalised.startswith(local_app_data))
        handle.write("line\n")
        handle.close()
        assert open(path, encoding="utf-8").read() == "line\n"

    def test_falls_back_to_local_appdata(self, tmp_path, monkeypatch):
        # Прав на приватный каталог нет — журнал уходит в профиль пользователя.
        # Повышение прав отключаем явно: с правами фолбэк запрещён (см. ниже).
        monkeypatch.setattr(safeio, "ensure_private_dir", lambda *_a, **_k: False)
        monkeypatch.setattr(safeio, "is_elevated", lambda: False)
        path, handle = safeio.open_private_log("test.log")
        assert path and handle is not None
        assert os.path.normcase(path).startswith(
            os.path.normcase(os.environ["LOCALAPPDATA"]))
        handle.close()

    def test_elevated_refuses_insecure_fallback(self, monkeypatch):
        """С правами и без приватного каталога журнал не пишется вообще.

        Каталог в профиле пользователя доступен на запись кому угодно: туда
        можно подложить жёсткую ссылку, и админ дописал бы в чужой файл.
        Лучше остаться без журнала.
        """
        monkeypatch.setattr(safeio, "ensure_private_dir", lambda *_a, **_k: False)
        monkeypatch.setattr(safeio, "is_elevated", lambda: True)
        assert safeio.open_private_log("test.log") == ("", None)

    def test_never_raises_without_any_target(self, monkeypatch):
        monkeypatch.setattr(safeio, "ensure_private_dir", lambda *_a, **_k: False)
        monkeypatch.setattr(safeio, "is_elevated", lambda: False)

        def boom(*_args, **_kwargs):
            raise OSError("no access")

        monkeypatch.setattr(safeio, "open_append", boom)
        monkeypatch.setattr(safeio.os, "makedirs", boom)
        path, handle = safeio.open_private_log("test.log")
        assert (path, handle) == ("", None)

    def test_private_dir_is_used_when_available(self, tmp_path, monkeypatch):
        """Приватный каталог важнее фолбэка, даже когда прав хватает."""
        monkeypatch.setenv("ProgramData", str(tmp_path))
        monkeypatch.setattr(safeio, "ensure_private_dir", lambda *_a, **_k: True)
        monkeypatch.setattr(safeio, "dir_is_private", lambda _path: True)
        monkeypatch.setattr(safeio, "is_elevated", lambda: True)
        (tmp_path / "Swept" / "logs").mkdir(parents=True)
        path, handle = safeio.open_private_log("test.log")
        assert path and handle is not None
        assert os.path.normcase(path).startswith(os.path.normcase(str(tmp_path)))
        handle.close()


@pytest.mark.skipif(not safeio.IS_WINDOWS, reason="DACL есть только в Windows")
def test_harden_dir_is_verified(tmp_path):
    """harden_dir возвращает True только если DACL действительно приватная."""
    if safeio._pywin32() is None:
        pytest.skip("pywin32 не установлен")
    target = tmp_path / "private"
    target.mkdir()
    result = safeio.harden_dir(str(target))
    # Либо закрыли и проверили, либо честно сообщили, что не смогли.
    assert result == safeio.dir_is_private(str(target))


class TestAtomicWriter:
    def test_writes_target(self, tmp_path):
        target = tmp_path / "file.json"
        with safeio.atomic_writer(str(target)) as handle:
            handle.write("payload")
        assert target.read_text(encoding="utf-8") == "payload"

    def test_no_leftover_temp(self, tmp_path):
        target = tmp_path / "file.json"
        with safeio.atomic_writer(str(target)) as handle:
            handle.write("payload")
        assert [p.name for p in tmp_path.iterdir()
                if p.name.startswith(".swept-")] == []

    def test_failure_keeps_old_content(self, tmp_path):
        target = tmp_path / "file.json"
        target.write_text("old", encoding="utf-8")
        with pytest.raises(RuntimeError):
            with safeio.atomic_writer(str(target)) as handle:
                handle.write("new")
                raise RuntimeError("boom")
        assert target.read_text(encoding="utf-8") == "old"
        assert [p.name for p in tmp_path.iterdir()
                if p.name.startswith(".swept-")] == []

    def test_predictable_decoy_untouched(self, tmp_path):
        target = tmp_path / "file.json"
        decoy = tmp_path / "file.json.tmp"
        decoy.write_text("KEEP", encoding="utf-8")
        with safeio.atomic_writer(str(target)) as handle:
            handle.write("payload")
        assert decoy.read_text(encoding="utf-8") == "KEEP"

    def test_refuses_reparse_target(self, tmp_path, monkeypatch):
        target = tmp_path / "file.json"
        monkeypatch.setattr(safeio, "is_reparse", lambda _path: True)
        with pytest.raises(OSError):
            with safeio.atomic_writer(str(target)):
                pass

    def test_encoding_is_honoured(self, tmp_path):
        target = tmp_path / "file.reg"
        with safeio.atomic_writer(str(target), encoding="utf-16",
                                  newline="") as handle:
            handle.write("line1\r\nline2\r\n")
        # newline="" в read_text обязателен: иначе universal newlines
        # превратит \r\n в \n и тест проверял бы не то, что записали.
        with open(target, encoding="utf-16", newline="") as handle:
            assert handle.read() == "line1\r\nline2\r\n"
