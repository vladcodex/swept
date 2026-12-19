# -*- coding: utf-8 -*-
"""winapp2.ini: разбор и фильтрация недоверенных правил.

Файл правил пишут люди, и он приходит из сети. Здесь проверяется, что
опасные пути отбрасываются ещё до сканирования, а разделы с паролями не
попадают в базу.
"""

from __future__ import annotations

import os

import cleaner_apps as apps


class TestParseIni:
    def test_simple_section(self):
        text = "[Vendor App]\nFileKey1=%LocalAppData%\\Vendor\\App\\Cache|*.*|RECURSE\n"
        sections, skipped = apps.parse_ini(text)
        assert len(sections) == 1
        assert sections[0]["name"] == "Vendor App"
        assert len(sections[0]["file_keys"]) == 1
        assert skipped == 0

    def test_section_without_rules_is_dropped(self):
        sections, _ = apps.parse_ini("[Empty]\nDetectFile=%LocalAppData%\\X\n")
        assert sections == []

    def test_exec_and_special_are_ignored(self):
        text = ("[Vendor]\nFileKey1=%LocalAppData%\\V\\C\\*.*\n"
                "ExecCmd=cmd /c del /q *.*\nSpecialDetect=FOO\n")
        sections, _ = apps.parse_ini(text)
        assert len(sections) == 1
        assert "ExecCmd" not in sections[0]

    def test_broken_reg_key_counted(self):
        text = "[Vendor]\nRegKey1=HKCU\nFileKey1=%LocalAppData%\\V\\C\\*.*\n"
        _sections, skipped = apps.parse_ini(text)
        assert skipped == 1

    def test_garbage_does_not_crash(self):
        sections, skipped = apps.parse_ini("\x00\x01 [x\n====\n|" * 50)
        assert isinstance(sections, list)
        assert isinstance(skipped, int)


class TestJobAllowed:
    def test_protected_system_dir_rejected(self, windir):
        assert not apps._job_allowed(
            {"type": "dir", "path": os.path.join(windir, "System32")})

    def test_windows_root_rejected(self, windir):
        assert not apps._job_allowed({"type": "dir", "path": windir})

    def test_personal_dir_rejected(self):
        home = os.environ["USERPROFILE"]
        assert not apps._job_allowed(
            {"type": "dir", "path": os.path.join(home, "Documents", "Cache")})

    def test_unc_rejected(self):
        assert not apps._job_allowed({"type": "dir", "path": r"\\server\share\x"})

    def test_device_prefix_rejected(self, tmp_path):
        root = tmp_path / "a" / "b"
        root.mkdir(parents=True)
        assert not apps._job_allowed(
            {"type": "dir", "path": "\\\\?\\" + str(root)})

    def test_protected_file_rejected(self, windir):
        assert not apps._job_allowed(
            {"type": "file", "path": os.path.join(windir, "win.ini")})

    def test_ordinary_cache_dir_allowed(self, tmp_path):
        root = tmp_path / "a" / "b"
        root.mkdir(parents=True)
        assert apps._job_allowed({"type": "dir", "path": str(root)})


class TestBuildJobs:
    def test_dangerous_rule_skipped(self, tmp_path):
        root = tmp_path / "a" / "b"
        root.mkdir(parents=True)
        rules = [
            {"path": str(root), "masks": ["*.*"], "recurse": True},
            {"path": os.path.join(os.environ["SystemRoot"], "System32"),
             "masks": ["*.*"], "recurse": True},
        ]
        jobs, skipped = apps.build_jobs(rules, [], env=apps.env_map())
        assert skipped == 1
        assert [job["path"] for job in jobs] == [str(root)]

    def test_duplicate_rules_collapsed(self, tmp_path):
        root = tmp_path / "a" / "b"
        root.mkdir(parents=True)
        rule = {"path": str(root), "masks": ["*.*"], "recurse": True}
        jobs, _skipped = apps.build_jobs([rule, dict(rule)], [], env=apps.env_map())
        assert len(jobs) == 1


class TestFilterSafeRules:
    TEXT = (
        "[Saved Passwords]\n"
        "FileKey1=%LocalAppData%\\Google\\Chrome\\User Data\\Default\\Login Data|*.*\n"
        "\n"
        "[Vendor Cache]\n"
        "FileKey1=%LocalAppData%\\Vendor\\App\\Cache|*.*|RECURSE\n"
    )

    def test_credentials_dropped(self):
        text, stats = apps.filter_safe_rules(self.TEXT)
        assert stats["dropped"] >= 1
        assert "Login Data" not in text
        assert "Vendor Cache" in text

    def test_clean_text_returned_as_is(self):
        clean = "[Vendor Cache]\nFileKey1=%LocalAppData%\\V\\C|*.*\n"
        text, stats = apps.filter_safe_rules(clean)
        assert stats["dropped"] == 0
        assert text == clean

    def test_warning_section_dropped(self):
        text = "[Vendor]\nWarning=\nFileKey1=%LocalAppData%\\V\\C|*.*\n"
        filtered, stats = apps.filter_safe_rules(text)
        assert stats["dropped"] == 1
        assert filtered.strip() == ""
