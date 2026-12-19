# -*- coding: utf-8 -*-
"""Реестр: разбор правил RegKey и запреты на ветки.

Удаление из реестра необратимо, поэтому здесь проверяется именно политика,
а не запись: что разбор отвергает, и какие ветки закрыты всегда.
"""

from __future__ import annotations

import pytest

import cleaner_registry as registry


class TestParseRegKey:
    def test_simple_key(self):
        rule = registry.parse_reg_key(r"HKCU\Software\Vendor\App\MRU")
        assert rule["root"] == "HKCU"
        assert rule["path"] == r"Software\Vendor\App\MRU"
        assert rule["kind"] == "key"
        assert rule["value"] == ""

    def test_value(self):
        rule = registry.parse_reg_key(r"HKCU\Software\Vendor\App|LastFolder")
        assert rule["kind"] == "value"
        assert rule["value"] == "LastFolder"

    def test_flags(self):
        rule = registry.parse_reg_key(r"HKCU\Software\Vendor\App|RECURSE|REMOVESELF")
        assert rule["recurse"] and rule["remove_self"]
        assert rule["kind"] == "key"

    def test_quoted_and_forward_slashes(self):
        rule = registry.parse_reg_key('"HKCU/Software/Vendor/App"')
        assert rule["path"] == r"Software\Vendor\App"

    @pytest.mark.parametrize("bad", [
        "", "HKCU", r"HKCU\Software", r"HKXX\Software\Vendor",
        r"HKCU\Software\Vendor\*", r"HKCU\Software\..\Vendor",
        r"HKCU\Software\Vendor\App?",
    ])
    def test_rejected(self, bad):
        assert registry.parse_reg_key(bad) is None


class TestAllowed:
    def _rule(self, root, path, elevated=False):
        rule = registry.parse_reg_key(root + "\\" + path)
        assert rule is not None
        return registry.allowed(rule, elevated=elevated)

    def test_hkcu_user_key_allowed(self):
        assert self._rule("HKCU", r"Software\Vendor\App\Cache")[0]

    def test_hklm_needs_admin(self):
        assert not self._rule("HKLM", r"Software\Vendor\App\Cache")[0]
        assert self._rule("HKLM", r"Software\Vendor\App\Cache", elevated=True)[0]

    @pytest.mark.parametrize("path", [
        r"SYSTEM\CurrentControlSet\Services",
        r"SAM\SAM",
        r"SECURITY\Policy",
        r"SOFTWARE\Policies\Vendor",
        r"SOFTWARE\Classes\Vendor",
        r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon",
    ])
    def test_hklm_protected_branches(self, path):
        assert not self._rule("HKLM", path, elevated=True)[0]

    @pytest.mark.parametrize("path", [
        r"Software\Microsoft\Windows\CurrentVersion\Run",
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
        r"Software\Microsoft\Windows NT\CurrentVersion\Windows",
        r"Environment\Temp",
        r"Keyboard Layout\Preload",
        r"Control Panel\Desktop",
        r"Software\Policies\Vendor",
    ])
    def test_hkcu_protected_branches(self, path):
        assert not self._rule("HKCU", path)[0]

    def test_parent_of_protected_branch_rejected(self):
        # Само правило не внутри запрещённой ветки, но RECURSE забрал бы её.
        assert not self._rule("HKCU", r"Software\Microsoft\Windows\CurrentVersion")[0]

    def test_swept_own_settings_rejected(self):
        assert not self._rule("HKCU", r"Software\Swept")[0]
        assert not self._rule("HKCU", r"Software\Swept\Journal")[0]

    def test_denied_roots(self):
        for root in ("HKCR", "HKCC"):
            rule = {"root": root, "path": r"Software\Vendor\App", "kind": "key",
                    "value": "", "recurse": False, "remove_self": False}
            assert not registry.allowed(rule, elevated=True)[0]

    def test_hku_needs_sid(self):
        assert not self._rule("HKU", r"Software\Vendor\App", elevated=True)[0]

    def test_hku_with_sid_allowed(self):
        sid = "S-1-5-21-1111111111-2222222222-3333333333-1001"
        assert self._rule("HKU", sid + r"\Software\Vendor\App", elevated=True)[0]

    def test_hku_protected_tail(self):
        sid = "S-1-5-21-1111111111-2222222222-3333333333-1001"
        path = sid + r"\Software\Microsoft\Windows\CurrentVersion\Run"
        assert not self._rule("HKU", path, elevated=True)[0]

    def test_bad_rule_dict(self):
        assert not registry.allowed(None)[0]
        assert not registry.allowed({"root": "HKCU"})[0]

    @pytest.mark.parametrize("path", [
        r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run",
        r"SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Winlogon",
        r"SOFTWARE\WOW6432Node\Classes\Vendor",
        r"SOFTWARE\wow6432node\Microsoft\Windows\CurrentVersion\Explorer",
    ])
    def test_wow6432node_does_not_bypass_denylist(self, path):
        r"""32-битное представление того же ключа — та же защищённая ветка.

        Редиректор меняет только строку пути: Win32 открывает по ней тот же
        ключ, поэтому правило вида WOW6432Node\...\Run удаляло бы элементы
        автозапуска, закрытые чёрным списком в 64-битном виде.
        """
        assert not self._rule("HKLM", path, elevated=True)[0]

    def test_wow6432node_parent_rejected(self):
        # Родитель защищённой ветки опасен так же, как сама ветка.
        assert not self._rule(
            "HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion",
            elevated=True)[0]

    def test_wow6432node_still_allows_vendor_keys(self):
        # Редиректор не должен превращаться в запрет всего 32-битного софта.
        assert self._rule(
            "HKLM", r"SOFTWARE\WOW6432Node\Vendor\App\Cache", elevated=True)[0]

    def test_canon_for_check(self):
        assert registry.canon_for_check(
            r"hklm\software\wow6432node\microsoft") == r"HKLM\SOFTWARE\MICROSOFT"
        assert registry.canon_for_check("") == ""
