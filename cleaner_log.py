#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""Структурированный журнал очистки.

Раньше каждое место в ``cleaner_core`` само склеивало строку журнала:
``i18n.t("core.denied", path)``, ``"  ✔ " + path``, ``i18n.t("core.sim_prefix")
+ path``. Из-за этого:

  * иконка/отступ и текст жили в разных местах (префиксы прямо в переводах);
  * политика «не печатать тысячу одинаковых отказов» была размазана по коду
    (``_MAX_DENIED_LINES`` + ручная строка ``core.denied_more``);
  * нельзя было поменять формат или собрать журнал в тесте без GUI.

Теперь генерация строки — обязанность одного модуля. Ядро передаёт
событие (код, путь, размер), а модуль сам выбирает перевод, уровень,
префикс и решает, пора ли свернуть повторы в одну строку.

Обратная совместимость: ``sink`` по-прежнему получает обычную строку,
поэтому GUI, CLI и все ``on_log=lines.append`` продолжают работать.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import cleaner_i18n as i18n

# Детальные строки начинаются с двух пробелов: GUI (_queue_log) использует
# это как признак «строку можно отбросить при переполнении очереди»,
# сохраняя заголовки и сводки. Уровень — единственный источник отступа.
_PREFIX = {
    "section": "",
    "note": "",
    "ok": "  ✔ ",
    "info": "  ◦ ",
    "warn": "  ⚠ ",
    "error": "  ⛔ ",
}

# Сколько подробных строк одного типа показывать до сворачивания.
DEFAULT_MAX_DETAIL = 5


@dataclass(frozen=True)
class _EventSpec:
    """Описание события: ключ перевода, уровень и аргументы форматирования."""

    key: str
    level: str
    args: tuple[str, ...] = ()
    # Общий счётчик для нескольких кодов: отказ файла и отказ журнала
    # событий сворачиваются одной строкой, как и раньше (denied + evtx_denied).
    bucket: str = ""


_SPECS: dict[str, _EventSpec] = {
    "section": _EventSpec("core.log_section", "section", ("title",)),
    "reg_summary": _EventSpec(
        "core.reg_summary", "note", ("removed", "skipped", "errors", "backup")),
    "removed": _EventSpec("core.log_removed", "ok", ("path",)),
    "simulated": _EventSpec("core.log_simulated", "info", ("path",)),
    "credential": _EventSpec("core.credential", "error", ("path",)),
    "evtx_cleared": _EventSpec("core.evtx_cleared", "ok", ("path",)),
    "evtx_denied": _EventSpec(
        "core.evtx_denied", "error", ("path",), "permission"),
    "evtx_security": _EventSpec("core.evtx_security", "error", ("path",)),
    "evtx_skip": _EventSpec("core.evtx_skip", "warn", ("path",)),
    "protected": _EventSpec("core.protected", "error", ("path",)),
    "denied": _EventSpec("core.denied", "error", ("path",), "permission"),
    "busy": _EventSpec("core.busy", "warn", ("path",)),
    "recycle_simulated": _EventSpec("core.sim_recycle", "info"),
    "recycle_ok": _EventSpec("core.recycle_ok", "ok"),
    "recycle_fail": _EventSpec("core.recycle_fail", "warn"),
}

# Сводка по свёрнутым повторам. Ключ отделён от конкретного события:
# добавлять новую причину отказа не требует нового перевода.
_MORE_KEY = "core.denied_more"


class CleanupLog:
    """Приёмник событий очистки с единым форматированием.

    ``sink`` — callable(str) (обычно ``msg_queue.put``-обёртка из GUI).
    Один экземпляр живёт на одну категорию: в нём считаются повторы,
    ``finish()`` дописывает сводку и сбрасывает счётчики.
    """

    def __init__(self, sink: Callable[[str], None] | None = None,
                 max_detail: int = DEFAULT_MAX_DETAIL) -> None:
        self.sink = sink
        self.max_detail = max(1, int(max_detail))
        # bucket -> [показано, всего]
        self._buckets: dict[str, list[int]] = {}

    def _write(self, text: str) -> None:
        if self.sink is not None:
            self.sink(text)

    def emit(self, code: str, **fields) -> str:
        """Отправить событие в журнал; вернуть готовую строку (для тестов)."""
        spec = _SPECS.get(code)
        if spec is None:
            # Неизвестный код — сообщение не теряем, но и не падаем.
            text = str(fields.get("path") or code)
            self._write(text)
            return text
        values = {name: fields.get(name, "") for name in spec.args}
        line = i18n.t(spec.key, *values.values())
        text = _PREFIX[spec.level] + line
        if spec.bucket:
            state = self._buckets.setdefault(spec.bucket, [0, 0])
            state[1] += 1
            if state[0] < self.max_detail:
                state[0] += 1
                self._write(text)
            return text
        self._write(text)
        return text

    def finish(self) -> None:
        """Дописать сводки по свёрнутым повторам. Повторный вызов безопасен."""
        for state in self._buckets.values():
            shown, total = state
            hidden = total - shown
            if hidden > 0:
                self._write(
                    _PREFIX["error"] + i18n.t(_MORE_KEY, hidden, total))
        self._buckets.clear()
