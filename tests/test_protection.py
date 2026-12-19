# -*- coding: utf-8 -*-
"""Вердикты защиты: что нельзя трогать ни при каких правилах.

Тесты держат именно те дыры, которые уже находились в этом коде: файл из
чёрного списка внутри разрешённой подпапки, путь через пространство имён
устройств, короткое имя 8.3, хвостовые точки, UNC.
"""

from __future__ import annotations

import os

import pytest

import cleaner_core as core


class TestCriticalFiles:
    def test_critical_file_name_is_always_protected(self, windir):
        assert core.is_protected(os.path.join(windir, "System32", "pagefile.sys"))

    def test_critical_file_inside_allowed_exception_is_still_protected(self, windir):
        # C:\Windows\Temp чистить можно, но pagefile.sys в нём — нет:
        # запрет по имени безусловен и проверяется ДО списка исключений.
        assert core.is_protected(os.path.join(windir, "Temp", "pagefile.sys"))

    def test_critical_file_name_is_case_insensitive(self, windir):
        assert core.is_protected(os.path.join(windir, "Temp", "PAGEFILE.SYS"))

    def test_ordinary_file_in_exception_dir_is_not_protected(self, windir):
        assert not core.is_protected(os.path.join(windir, "Temp", "a1b2.tmp"))


class TestProtectedZones:
    def test_file_directly_in_windows_root(self, windir):
        assert core.is_protected(os.path.join(windir, "win.ini"))

    def test_system_subdirectories(self, windir):
        for sub in ("System32", "SysWOW64", "servicing", "WinSxS"):
            assert core.is_protected(os.path.join(windir, sub, "x.dll")), sub

    def test_program_files(self):
        base = os.environ.get("ProgramFiles") or r"C:\Program Files"
        assert core.is_protected(os.path.join(base, "App", "a.dll"))

    def test_personal_dirs(self):
        home = os.environ["USERPROFILE"]
        for name in ("Documents", "Desktop", "Downloads", "Pictures"):
            path = os.path.join(home, name, "report.docx")
            assert core.is_protected(path), name

    def test_recycle_bin_on_any_drive(self):
        assert core.is_protected(r"D:\$Recycle.Bin\S-1-5-21-1\x")

    def test_unc_is_protected(self):
        # Сетевой шар не чистится: обращение к нему отдаёт учётные данные.
        assert core.is_protected(r"\\server\share\file.tmp")


class TestCanonicalisationBypass:
    def test_device_namespace(self):
        for prefix in ("\\\\?\\", "\\\\.\\", "\\??\\"):
            assert core.is_protected(prefix + r"C:\Windows\win.ini"), prefix

    def test_trailing_dot_and_space(self, windir):
        # Windows игнорирует хвостовые точки и пробелы: это тот же каталог.
        assert core.is_protected(windir + ". \\System32\\x.dll")
        assert core.is_protected(windir + " \\System32\\x.dll")

    def test_forward_slashes(self, windir):
        assert core.is_protected(windir.replace("\\", "/") + "/System32/x.dll")

    def test_short_name_does_not_crash(self):
        # GetLongPathNameW для несуществующего пути возвращает его же.
        assert core.is_protected(r"C:\PROGRA~1\App\x.dll") in (True, False)

    def test_has_device_prefix(self):
        assert core.has_device_prefix("\\\\?\\C:\\x")
        assert core.has_device_prefix("\\\\.\\PhysicalDrive0")
        assert not core.has_device_prefix(r"C:\x")
        assert not core.has_device_prefix(None)


class TestPathDangerReason:
    @pytest.mark.parametrize("path,reason", [
        ("", "empty"),
        ("   ", "empty"),
        ("a\x00b", "nul"),
        ("\\\\?\\C:\\Temp\\x", "device"),
        ("\\\\.\\C:", "device"),
        ("\\\\server\\share\\x", "unc"),
        ("Temp\\x", "relative"),
        ("\\Temp\\x", "nocandrive"),
        (r"C:\Temp\file.txt::$DATA", "ads"),
        (r"C:\Temp\CON", "reserved"),
        (r"C:\Temp\com1.txt", "reserved"),
        (r"C:\Temp\nul.log", "reserved"),
    ])
    def test_reasons(self, path, reason):
        assert core.path_danger_reason(path) == reason

    def test_ordinary_path_is_clean(self):
        assert core.path_danger_reason(r"C:\Temp\sub\file.tmp") == ""


class TestSaneRoot:
    def test_drive_root_rejected(self):
        assert not core.is_sane_root("C:\\")

    def test_too_short_rejected(self):
        assert not core.is_sane_root(r"C:\Temp")

    def test_userprofile_rejected(self):
        assert not core.is_sane_root(os.environ["USERPROFILE"])

    def test_appdata_rejected(self):
        local = os.environ["LOCALAPPDATA"]
        assert not core.is_sane_root(local)
        assert not core.is_sane_root(os.path.dirname(os.path.dirname(local)))

    def test_windows_rejected(self, windir):
        assert not core.is_sane_root(windir)

    def test_deep_ordinary_dir_accepted(self, tmp_path):
        root = tmp_path / "a" / "b"
        root.mkdir(parents=True)
        assert core.is_sane_root(str(root))

    def test_relative_and_unc_rejected(self):
        assert not core.is_sane_root("Temp\\sub")
        assert not core.is_sane_root(r"\\server\share\sub")

    def test_device_prefix_rejected(self, tmp_path):
        root = tmp_path / "a" / "b"
        root.mkdir(parents=True)
        assert not core.is_sane_root("\\\\?\\" + str(root))


class TestSensitiveUserPath:
    """Личные папки защищены в ЛЮБОМ профиле, а не только в своём.

    Программа работает от администратора, поэтому правило из чужого
    winapp2.ini с путём C:\\Users\\Другой\\Documents удаляло бы чужие
    документы: путь «глубокий», не системный и не в профиле запустившего.
    """

    @pytest.fixture
    def home(self):
        return core._norm(os.environ["USERPROFILE"])

    def test_own_personal_folders(self, home):
        assert core.is_sensitive_user_path(os.path.join(home, "documents", "a.txt"))
        assert core.is_sensitive_user_path(os.path.join(home, "downloads", "b.iso"))
        assert core.is_sensitive_user_path(os.path.join(home, "desktop", "c.lnk"))

    def test_own_appdata_is_cleanable(self, home):
        # Свой AppData — основная цель очистки, он не должен считаться личным.
        assert not core.is_sensitive_user_path(
            os.path.join(home, "appdata", "local", "temp", "x.tmp"))

    def test_foreign_profile_is_sensitive(self, home):
        foreign = r"C:\Users\Other"
        if core._norm(foreign) == home:
            pytest.skip("тест запущен под учётной записью Other")
        assert core.is_sensitive_user_path(foreign)
        assert core.is_sensitive_user_path(foreign + r"\Documents\report.docx")
        assert core.is_sensitive_user_path(
            foreign + r"\AppData\Local\Temp\cache.bin")
        assert core.is_sensitive_user_path(r"C:\Users\Public\Documents\shared.docx")

    def test_foreign_profile_blocks_rule(self, home):
        # Главное следствие: путь в чужом профиле считается защищённым.
        foreign = r"C:\Users\Other\Documents"
        if core._norm(r"C:\Users\Other") == home:
            pytest.skip("тест запущен под учётной записью Other")
        assert core.is_protected(foreign)

    def test_ordinary_folder_is_not_sensitive(self):
        assert not core.is_sensitive_user_path(r"D:\Projects\app\cache")

    def test_onedrive_outside_profile(self):
        assert core.is_sensitive_user_path(r"D:\OneDrive\Documents\a.docx")


class TestCredentialFiles:
    @pytest.mark.parametrize("name", [
        "Login Data", "login data-journal", "Web Data",
        "logins.json", "key4.db", "signons.sqlite", "Local State",
    ])
    def test_credential_names(self, name):
        assert core.is_credential_file(r"C:\Users\x\AppData\Local\App" + "\\" + name)

    @pytest.mark.parametrize("name", ["Cookies", "cache", "login_data.txt", ""])
    def test_not_credential(self, name):
        assert not core.is_credential_file(r"C:\Temp" + "\\" + name)


class TestNorm:
    """Нормализация пути, на которой держатся все остальные проверки."""

    def test_empty_input_is_not_current_directory(self):
        # os.path.abspath("") вернул бы CWD — пустой путь стал бы рабочей
        # папкой программы и мог попасть в белый список.
        assert core._norm("") == ""
        assert core._norm(None) == ""

    def test_lowercase_and_no_trailing_separator(self):
        assert core._norm("C:\\Temp\\") == "c:\\temp"

    def test_drive_root_keeps_separator(self):
        assert core._norm("C:\\") == "c:\\"

    def test_forward_slashes_become_backslashes(self):
        assert core._norm("C:/Temp/Sub") == core._norm("C:\\Temp\\Sub")

    def test_relative_path_becomes_absolute(self):
        assert os.path.isabs(core._norm("somefile.tmp"))


class TestAllowedExceptions:
    """Кэши и логи внутри защищённых зон, которые чистить разрешено."""

    def test_system32_logfiles_is_allowed(self, windir):
        assert not core.is_protected(os.path.join(windir, "System32", "LogFiles", "CBS.log"))

    def test_winevt_logs_are_allowed(self, windir):
        assert not core.is_protected(
            os.path.join(windir, "System32", "winevt", "Logs", "System.evtx"))

    @pytest.fixture
    def steam_root(self, tmp_path, monkeypatch):
        root = tmp_path / "pf86" / "Steam"
        root.mkdir(parents=True)
        monkeypatch.setenv("ProgramFiles(x86)", str(root.parent))
        core.reset_protection_cache()
        return root

    @pytest.mark.parametrize("sub", ["appcache", "cache", "logs", "tmp"])
    def test_steam_cache_folders_are_allowed(self, steam_root, sub):
        assert not core.is_protected(str(steam_root / sub / "x.dat"))

    def test_steam_downloading_folder_is_allowed(self, steam_root):
        assert not core.is_protected(
            str(steam_root / "steamapps" / "downloading" / "1.part"))

    def test_steam_game_saves_are_protected(self, steam_root):
        # Соседняя папка внутри той же защищённой зоны — уже нельзя.
        assert core.is_protected(
            str(steam_root / "steamapps" / "common" / "Game" / "save.dat"))

    def test_temporary_folder_is_not_protected(self):
        assert not core.is_protected(
            os.path.join(os.environ["TEMP"], "a.tmp"))
