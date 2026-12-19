# -*- coding: utf-8 -*-
"""Расписание: проверка часа, минуты и дня недели (cleaner_core).

Значения приходят из HKCU\\Software\\Swept, то есть записать их может любой
процесс пользователя, а дальше они попадают в текст PowerShell-скрипта
регистрации задачи. Поэтому проверяется не «похоже на число», а «является
числом в допустимом диапазоне»: всё остальное заменяется умолчанием, и
подставить в скрипт что-то кроме цифр становится невозможно.
"""

from __future__ import annotations

import pytest

import cleaner_core as core


class TestScheduleTime:
    @pytest.mark.parametrize("hour,minute,expected", [
        ("3", "0", (3, 0)),
        ("03", "05", (3, 5)),
        (" 23 ", " 59 ", (23, 59)),
        ("0", "0", (0, 0)),
        (7, 30, (7, 30)),
        ("", "", (3, 0)),
        (None, None, (3, 0)),
        ("abc", "xyz", (3, 0)),
        ("99", "0", (3, 0)),          # вне диапазона — умолчание
        ("-1", "0", (3, 0)),
        ("3", "60", (3, 0)),
        ("1.5", "0", (3, 0)),
        ("23:00", "0", (3, 0)),
    ])
    def test_values(self, hour, minute, expected):
        assert core.schedule_time(hour, minute) == expected

    @pytest.mark.parametrize("payload", [
        '23" ; Start-Process calc ; "',
        "3; whoami",
        "$(Start-Process calc)",
        "3`nStart-Process calc",
    ])
    def test_injection_payloads_become_default(self, payload):
        """Строка с кодом не должна дожить до скрипта даже как текст."""
        hour, minute = core.schedule_time(payload, payload)
        assert isinstance(hour, int) and isinstance(minute, int)
        assert (hour, minute) == (3, 0)

    def test_result_is_always_int(self):
        hour, minute = core.schedule_time("07", "08")
        assert type(hour) is int and type(minute) is int


class TestScheduleWeekday:
    @pytest.mark.parametrize("value,expected", [
        ("0", 0), ("6", 6), (" 3 ", 3), (2, 2),
        ("", 6), (None, 6), ("-1", 6), ("7", 6), ("99", 6), ("sat", 6),
    ])
    def test_values(self, value, expected):
        assert core.schedule_weekday(value) == expected
