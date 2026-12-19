#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
r"""
cleaner_gui.py — ГРАФИЧЕСКИЙ ИНТЕРФЕЙС (CustomTkinter) для Swept.

Возможности интерфейса
----------------------
    * Современный ТЁМНЫЙ дизайн (CustomTkinter).
    * Переключатель языка (Русский / English), выбор сохраняется в реестре.
    * Вкладка «Очистка»: чек-боксы категорий, кнопки «Анализ»/«Очистить»,
      переключатель «Только сканирование», прогресс-бар, статус.
    * Вкладка «Установка»: поиск программ в каталоге, наборы популярных
      приложений с выбором галочками, установка/обновление пакета,
      обновление всех пакетов.
    * Вкладка «Оптимизация»: безопасные настройки Windows по группам,
      живой ход выполнения, кнопка создания точки восстановления.
    * Вкладка «Расписание»: тихая автоматическая очистка по расписанию
      (ежедневно/еженедельно) с авто-созданием точки восстановления перед
      удалением и опциональным сухим прогоном; есть режим --silent-clean
      для автономной задачи Windows (schtasks).
    * Вкладка «Журнал»: текстовое поле с путями удаляемых файлов и итогами.
    * Индикатор прав администратора.

Запуск:  python cleaner_gui.py
Требуется:  pip install customtkinter
"""

from __future__ import annotations

import base64
import copy
import ctypes
import datetime
import math
import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from collections import deque
from tkinter import filedialog, messagebox

try:
    import customtkinter as ctk
except ImportError:  # pragma: no cover - подсказка при отсутствии библиотеки
    print("Не найдена библиотека CustomTkinter.")
    print("Установите её командой:  pip install customtkinter")
    sys.exit(1)

import cleaner_apps as apps_mod
import cleaner_backup as backup_mod
import cleaner_core as core
import cleaner_diagnose as diag
import cleaner_i18n as i18n
import cleaner_installer as inst
import cleaner_optimize as opt
import cleaner_restore as restore
import cleaner_report as report_mod
import cleaner_safeio as safeio
import cleaner_settings as settings
import cleaner_tray as tray_mod
import cleaner_update as updater

# =============================================================================
# НАСТРОЙКИ ВНЕШНЕГО ВИДА
# =============================================================================

COLOR_BG = "#0c0b14"
COLOR_CARD = "#15132a"
COLOR_CARD_2 = "#1e1b38"
COLOR_ACCENT = "#3b82f6"
COLOR_ACCENT_HOVER = "#2f6fd0"
COLOR_GREEN = "#22c55e"
COLOR_GREEN_HOVER = "#1ea34c"
COLOR_RED = "#ef4444"
COLOR_WARN = "#f59e0b"
COLOR_TEXT = "#e9e6f7"
COLOR_MUTED = "#9b96b8"
COLOR_ROW_SELECTED = "#1f3b63"   # фон выбранной строки списка пакетов
COLOR_MINT = "#57ffc6"           # акцент орбиты и телеметрии
COLOR_VIOLET = "#a98bff"         # второй акцент бренда (знак, кольцо, вердикты)
COLOR_LINE = "#2a2650"           # тонкие обводки панелей

# Цвет вердикта разбора «почему тормозит»: от мятного к красному.
DIAG_VERDICT_COLORS = {
    "excellent": COLOR_MINT,
    "good": COLOR_GREEN,
    "fair": COLOR_WARN,
    "bad": COLOR_RED,
}

# Цвет причины по её важности.
DIAG_SEVERITY_COLORS = {
    "high": COLOR_RED,
    "medium": COLOR_WARN,
    "low": COLOR_MUTED,
}

# Места из diag.measure_junk() → категории «Очистки», которые их разбирают.
# Ключ «temp» встречается дважды (%TEMP% и Windows\Temp), поэтому ему
# соответствует сразу две категории: анализ покажет, где именно больше.
JUNK_CLEANUP_KEYS = {
    "temp": ("temp_user", "temp_system"),
    "update": ("update_cache",),
    "prefetch": ("prefetch",),
    "dumps": ("logs_dumps",),
    "recycle": ("recycle",),
}

# Ширина боковых рельсов новой оболочки (орбита в центре).
RAIL_LEFT = 212
RAIL_RIGHT = 252

# Минимальный размер окна — по фактической вёрстке: два рельса (212 + 252)
# и колонки модуля очистки (380 + 330). Нужен и для изменения размера за
# край окна (см. _resize_to): спросить minsize() у CustomTkinter нельзя —
# его метод принимает только аргументы и не умеет возвращать значение.
MIN_WIDTH = 1260
MIN_HEIGHT = 700

# Порядок узлов на орбите: совпадает с порядком панелей модулей.
# Отдельного узла «Приложения» больше нет: правила winapp2.ini живут в
# двух колонках вкладки «Очистка» (Система / Приложения), и весь выбор
# идёт оттуда же. Дублирующий модуль только путал — галочки в нём и в
# «Очистке» были одними и теми же переменными app_vars.
MODULE_KEYS = ("clean", "install", "optimize", "schedule", "log", "winsxs")

# Модули, действия которых («Анализ»/«Очистить»/«Стоп») живут в нижней ленте.
RIBBON_MODULES = ("clean",)

def module_index(key: str) -> int:
    """Номер модуля по его ключу (-1, если ключа нет)."""
    try:
        return MODULE_KEYS.index(key)
    except ValueError:
        return -1

MAX_LOG_LINES = 3000
# Сколько строк списка пакетов реально создаётся в интерфейсе.
MAX_RESULT_ROWS = 120
# Очередь сообщений от фоновых воркеров: при очистке тысяч файлов туда
# летит по строке журнала на каждый файл. Без дросселирования очередь
# раздувается до сотен тысяч сообщений, и их разбор завешивает интерфейс.
MAX_LOG_QUEUE = 4000        # порог переполнения: старые детальные строки дропаются
MAX_MSGS_PER_TICK = 500     # сообщений, обрабатываемых за один проход опроса
MAX_LOG_BATCH = 1500        # строк журнала, вставляемых за один раз (пачкой)
# Сколько строк библиотеки правил создавать за один проход: полный winapp2.ini
# даёт сотни/тысячи категорий, и единовременное создание всех виджетов в
# главном потоке замораживало окно сразу после надписи «Читаю правила…».
# 25 строк давали ~115 мс на тик (замер в песочнице) — слишком заметно;
# 10 строк удерживают тик в пределах ~40 мс.
LIB_ROWS_PER_TICK = 10
# Пауза между батчами отрисовки, мс. after(1) и after(12) оказались слишком
# «жадными»: просроченные чанки шли подряд и вытесняли обработку ввода
# (замер в песочнице: разрыв heartbeat до 3.7 с). Все series чанков идут
# через ОДИН глобальный планировщик (_schedule_render_chunk), поэтому за
# тик создаётся не более LIB_ROWS_PER_TICK строк суммарно по всем вкладкам.
LIB_RENDER_DELAY_MS = 16
# То же для _poll_queue: при непустой очереди продолжаем не «немедленно»
# (after 0 монополизирует цикл), а с небольшой паузой.
POLL_CONTINUE_DELAY_MS = 12
# Сколько строк каталога держать отрисованными одновременно. Каждая строка —
# это 3 виджета CTk (каркас, галочка, подпись), и CustomTkinter на каждом
# шаге вызывает update_idletasks(): с 600 правил (1800 виджетов) один такой
# вызов стоил до 3.9 с и окно «замирало» при чтении правил. 150 строк на
# вкладку держат задержку в пределах ~0.2 с; остальные доступны через
# «Показать ещё» и поиск (поиск и выбор работают по ПОЛНОМУ каталогу).
LIB_ROWS_PER_PAGE = 150
# «Выбрать все» меняет сотни BooleanVar; каждый .set() будит trace CTk и
# отложенную перерисовку галочки. Все сразу — ~2 с простоя event loop,
# поэтому применяем изменение порциями через общий планировщик.
BULK_SET_PER_TICK = 40
# Сколько старых строк уничтожать за один тик при перестройке панели.
LIB_DESTROY_PER_TICK = 40


# =============================================================================
# НАСТРОЙКИ (реестр Windows: HKEY_CURRENT_USER\Software\Swept)
# =============================================================================
# Вся работа с хранилищем — в cleaner_settings. Здесь только короткие обёртки,
# чтобы интерфейс не знал, реестр это или запасной JSON-файл.

def _load_saved_language() -> str:
    """Язык из реестра ('ru', если записи ещё нет)."""
    try:
        return settings.load_language()
    except Exception:
        return "ru"


def _save_language(code: str) -> None:
    """Сразу записывает выбранный язык в реестр (ошибка не критична)."""
    try:
        settings.save_language(code)
    except Exception:
        pass


def _resource_path(name: str) -> str | None:
    """Путь к файлу, положенному рядом с программой.

    В собранном exe файлы лежат во временной папке PyInstaller (sys._MEIPASS),
    при запуске из исходников — в папке проекта. Возвращает None, если файла
    нет: иконка окна — украшение, а не условие запуска.
    """
    bases = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        bases.append(bundle)
    bases.append(os.path.dirname(os.path.abspath(__file__)))
    for base in bases:
        path = os.path.join(base, name)
        if os.path.isfile(path):
            return path
    return None


# =============================================================================
# ОКНО БЕЗ СИСТЕМНОГО ЗАГОЛОВКА
# =============================================================================
# Ширина полосы у края окна, за которую тянется размер (px). У окна без рамки
# системных граней нет, поэтому край ловится вручную.
EDGE_GRIP = 6

# Курсор Windows для каждой грани и каждого угла окна.
EDGE_CURSORS = {
    "n": "size_ns", "s": "size_ns",
    "w": "size_we", "e": "size_we",
    "nw": "size_nw_se", "se": "size_nw_se",
    "ne": "size_ne_sw", "sw": "size_ne_sw",
}


def _work_area() -> tuple[int, int, int, int] | None:
    """Рабочая область основного экрана без панели задач.

    Нужна для разворота окна: разворачивать на весь экран нельзя — окно
    заехало бы под панель задач. Если Win32 недоступен, возвращаем None,
    и вызывающий код берёт размеры экрана целиком.
    """
    try:
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        spi_getworkarea = 0x0030
        if ctypes.windll.user32.SystemParametersInfoW(
                spi_getworkarea, 0, ctypes.byref(rect), 0):
            width = rect.right - rect.left
            height = rect.bottom - rect.top
            if width > 200 and height > 200:
                return rect.left, rect.top, width, height
    except Exception:
        pass
    return None


def _window_hwnd(window) -> int:
    """HWND верхнего уровня окна Tk (0, если получить не удалось)."""
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        return int(hwnd or window.winfo_id())
    except Exception:
        return 0


# Окно выбора набора: сколько строк списка показываем до появления прокрутки,
# и примерная высота одной строки (имя + ID пакета).
MAX_VISIBLE_ROWS = 7
ROW_H = 46

# Отступы в окне выбора набора. Высота окна считается по ним, поэтому
# менять нужно здесь, а не в самой вёрстке.
PAD_WRAP = 12           # рама окна от краёв
PAD_TITLE = (12, 2)     # заголовок набора
PAD_HINT = (0, 8)       # подсказка под заголовком
PAD_LIST = (0, 8)       # список пакетов
PAD_BUTTONS = (0, 12)   # ряд кнопок внизу


class PresetDialog(ctk.CTkToplevel):
    """Окно выбора программ из набора популярных приложений.

    Набор — это лишь подсказка: в окне показаны все его пакеты с галочками,
    и пользователь сам решает, что установить. Результат работы окна —
    список ``(название, ID пакета)`` в поле ``result``; если окно закрыли
    без выбора, там остаётся ``None``.
    """

    def __init__(self, master, preset: dict):
        super().__init__(master)

        self.preset = preset
        self.result = None
        self._rows = []          # [(название, ID пакета, BooleanVar), ...]

        self.title(i18n.t("presets.dialog_title", i18n.fld(preset, "title")))
        # Ширина 600: ряд кнопок (≈522 px) не должен вылезать за край.
        # Высоту считаем по реальному содержимому в _fit_size().
        self.geometry("600x520")
        self.resizable(False, False)
        self.configure(fg_color=COLOR_BG)
        # Окно модальное относительно главного: transient + grab_set ниже.
        self.transient(master)

        wrap = ctk.CTkFrame(self, fg_color=COLOR_CARD_2, corner_radius=12)
        wrap.pack(fill="both", expand=True, padx=PAD_WRAP, pady=PAD_WRAP)

        ctk.CTkLabel(wrap, text=i18n.fld(preset, "title"),
                     font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=COLOR_TEXT, anchor="w", height=22
                     ).pack(fill="x", padx=14, pady=PAD_TITLE)
        ctk.CTkLabel(wrap, text=i18n.t("presets.dialog_hint"),
                     font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                     justify="left", anchor="w", wraplength=500, height=16
                     ).pack(fill="x", padx=14, pady=PAD_HINT)

        # Ряд кнопок упаковываем ПЕРВЫМ и снизу: так он забирает своё
        # место до того, как список попросит пространство, и не исчезает
        # даже в самом коротком наборе.
        buttons = ctk.CTkFrame(wrap, fg_color="transparent")
        buttons.pack(fill="x", side="bottom", padx=14, pady=PAD_BUTTONS)

        ctk.CTkButton(buttons, text=i18n.t("presets.select_all"),
                      width=130, height=30, fg_color=COLOR_CARD,
                      hover_color=COLOR_ACCENT,
                      command=lambda: self._set_all(True)).pack(side="left")
        ctk.CTkButton(buttons, text=i18n.t("presets.select_none"),
                      width=110, height=30, fg_color=COLOR_CARD,
                      hover_color=COLOR_ACCENT,
                      command=lambda: self._set_all(False)).pack(side="left", padx=6)

        self.install_btn = ctk.CTkButton(
            buttons, text=i18n.t("presets.install_selected", len(preset["packages"])),
            width=170, height=30,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=COLOR_GREEN, hover_color=COLOR_GREEN_HOVER,
            command=self._accept)
        self.install_btn.pack(side="right")
        ctk.CTkButton(buttons, text=i18n.t("presets.close"), width=100, height=30,
                      fg_color=COLOR_CARD, hover_color=COLOR_RED,
                      command=self.destroy).pack(side="right", padx=6)

        # Список пакетов. У CTkScrollableFrame минимальная высота около
        # 220 px — её задаёт полоса прокрутки, — поэтому короткий список
        # рисуем в обычной рамке: она обжимается по содержимому, без
        # пустого места и без лишней полосы прокрутки.
        total = len(preset["packages"])
        if total <= MAX_VISIBLE_ROWS:
            scroll = ctk.CTkFrame(wrap, fg_color=COLOR_BG, corner_radius=10)
        else:
            scroll = ctk.CTkScrollableFrame(
                wrap, height=MAX_VISIBLE_ROWS * ROW_H + 6,
                fg_color=COLOR_BG, corner_radius=10,
                scrollbar_button_color=COLOR_CARD_2,
                scrollbar_button_hover_color=COLOR_ACCENT)
        scroll.pack(fill="x", padx=14, pady=PAD_LIST)

        for name, pkg_id in preset["packages"]:
            var = tk.BooleanVar(value=True)
            self._rows.append((name, pkg_id, var))

            row = ctk.CTkFrame(scroll, fg_color=COLOR_CARD, corner_radius=8)
            row.pack(fill="x", padx=2, pady=2)
            ctk.CTkCheckBox(
                row, text=name, variable=var, height=22,
                font=ctk.CTkFont(size=12), text_color=COLOR_TEXT,
                fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
                checkbox_width=18, checkbox_height=18,
                command=self._refresh_count).pack(anchor="w", padx=10, pady=(4, 0))
            ctk.CTkLabel(row, text=pkg_id, font=ctk.CTkFont(size=10),
                         text_color=COLOR_MUTED, anchor="w", height=14
                         ).pack(anchor="w", padx=36, pady=(0, 4))

        self._refresh_count()
        self._fit_size()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda event: self.destroy())
        self.after(60, self._center_and_focus)

    def _fit_size(self):
        """Подгоняет высоту окна под реальное содержимое.

        Высота считается не по формуле, а по фактическим размерам
        виджетов: так окно всегда точно вмещает шапку, список и ряд
        кнопок — ничего не обрезается и ничего не болтается. Нижняя
        граница — только страховка на случай пустого списка.
        """
        self.update_idletasks()
        content = max(self.winfo_reqheight(), 1)
        height = max(220, min(content, 780))
        self.geometry("600x{}".format(height))

    # ---------------------------------------------------------- вспомогательное
    def _set_all(self, value: bool):
        """Ставит или снимает все галочки сразу."""
        for _, _, var in self._rows:
            var.set(value)
        self._refresh_count()

    def _selected(self) -> list:
        return [(name, pkg_id) for name, pkg_id, var in self._rows if var.get()]

    def _refresh_count(self):
        """Обновляет подпись кнопки установки: «Установить (3)»."""
        count = len(self._selected())
        self.install_btn.configure(
            text=i18n.t("presets.install_selected", count),
            state="normal" if count else "disabled")

    def _accept(self):
        """Запоминает выбор и закрывает окно."""
        packages = self._selected()
        if not packages:
            messagebox.showinfo(i18n.t("presets.title"),
                                i18n.t("presets.nothing_selected"))
            return
        self.result = packages
        self.destroy()

    def _center_and_focus(self):
        """Ставит окно по центру главного окна и забирает фокус."""
        try:
            self.update_idletasks()
            width, height = self.winfo_width(), self.winfo_height()
            x = self.master.winfo_rootx() + max(
                0, (self.master.winfo_width() - width) // 2)
            y = self.master.winfo_rooty() + max(
                0, (self.master.winfo_height() - height) // 3)
            self.geometry(f"+{x}+{y}")
            self.grab_set()
            self.focus_force()
        except tk.TclError:
            # Главное окно могло закрыться — окно выбора просто убираем.
            pass


class SettingsDialog(ctk.CTkToplevel):
    """
    Окно настроек программы.

    Показывает только то, что действительно настраивается и где-то хранится:
    язык интерфейса, режим «только сканирование», место хранения настроек,
    версия с проверкой обновлений. Каждый переключатель здесь куда-то
    пишется — «настроек ради настроек» в окне нет намеренно: пустой тумблер,
    который ничего не меняет, хуже, чем его отсутствие.
    """

    def __init__(self, master):
        super().__init__(master)

        self.app = master
        self._closed = False

        self.title(i18n.t("settings.title"))
        self.geometry("560x620")
        self.resizable(False, False)
        self.configure(fg_color=COLOR_BG)
        self.transient(master)
        self.protocol("WM_DELETE_WINDOW", self._close)

        wrap = ctk.CTkFrame(self, fg_color=COLOR_CARD_2, corner_radius=12)
        wrap.pack(fill="both", expand=True, padx=PAD_WRAP, pady=PAD_WRAP)

        # Своего заголовка внутри окна нет: он уже написан в системной рамке,
        # а дублировать его — значит отнимать высоту у последнего раздела
        # (он и так ужимается первым, когда содержимое не помещается).

        # Ряд кнопок упаковываем сразу и снизу: он забирает своё место
        # до того, как содержимое попросит пространство, и не пропадает.
        buttons = ctk.CTkFrame(wrap, fg_color="transparent")
        buttons.pack(fill="x", side="bottom", padx=14, pady=(6, 12))
        ctk.CTkButton(buttons, text=i18n.t("settings.close"), width=110,
                      height=30, fg_color=COLOR_CARD,
                      hover_color=COLOR_ACCENT,
                      command=self._close).pack(side="right")

        # Содержимое прокручивается: разделов стало больше, и на экране
        # 768 px последний иначе просто обрезался бы. Кнопка «Закрыть»
        # упакована выше и остаётся на месте.
        content = ctk.CTkScrollableFrame(wrap, fg_color="transparent")
        content.pack(fill="both", expand=True)
        wrap = content

        # ------------------------------------------------------- интерфейс
        self._section(wrap, "settings.section_ui", first=True)
        ui_box = self._card(wrap)

        ui_row = ctk.CTkFrame(ui_box, fg_color="transparent")
        ui_row.pack(fill="x", padx=12, pady=(10, 4))
        ctk.CTkLabel(ui_row, text=i18n.t("lang.label"),
                     font=ctk.CTkFont(size=12),
                     text_color=COLOR_TEXT).pack(side="left")
        # Пока идёт очистка, язык менять нельзя: интерфейс перерисовывается,
        # а рабочий поток держит ссылки на старые виджеты.
        self._lang_box = ctk.CTkComboBox(
            ui_row, values=i18n.language_values(),
            command=self._on_language, width=150, height=28,
            font=ctk.CTkFont(size=11), dropdown_font=ctk.CTkFont(size=12),
            state="disabled" if self.app.running else "readonly",
            fg_color=COLOR_CARD_2, border_color=COLOR_LINE,
            button_color=COLOR_CARD_2, button_hover_color=COLOR_ACCENT,
            dropdown_fg_color=COLOR_CARD_2, dropdown_hover_color=COLOR_ACCENT,
            dropdown_text_color=COLOR_TEXT, text_color=COLOR_TEXT)
        self._lang_box.set(i18n.language_name())
        self._lang_box.pack(side="right")
        self._hint(ui_box, "settings.language_hint")

        # -------------------------------------------------------- поведение
        self._section(wrap, "settings.section_behavior")
        beh_box = self._card(wrap)
        # Переменная общая с переключателем на вкладке очистки: менять режим
        # из двух мест — нормально, расходиться они не должны.
        self._scan_switch = ctk.CTkSwitch(
            beh_box, text=i18n.t("settings.scan_only"),
            variable=self.app.scan_only_var,
            command=self._on_scan_only,
            font=ctk.CTkFont(size=12), text_color=COLOR_TEXT,
            progress_color=COLOR_ACCENT, button_color=COLOR_MUTED,
            button_hover_color=COLOR_TEXT)
        self._scan_switch.pack(anchor="w", padx=12, pady=(10, 2))
        self._hint(beh_box, "settings.scan_only_hint")

        # -------------------------------------------------------- библиотека
        self._section(wrap, "settings.section_library")
        lib_box = self._card(wrap)
        self._lib_status = ctk.CTkLabel(
            lib_box, text=self._library_status_text(),
            font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
            anchor="w", justify="left", wraplength=470)
        self._lib_status.pack(fill="x", padx=12, pady=(10, 6))
        # Версия и дата берутся из настроек (записываются только после
        # реальной замены файла), поэтому показываются без чтения базы.
        self._lib_meta = ctk.CTkLabel(
            lib_box, text=self._library_meta_text(),
            font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
            anchor="w", justify="left", wraplength=470)
        self._lib_meta.pack(fill="x", padx=12, pady=(0, 6))
        self._lib_auto_var = tk.BooleanVar(value=settings.get_auto_update())
        self._lib_auto = ctk.CTkCheckBox(
            lib_box, text=i18n.t("settings.library_auto"),
            variable=self._lib_auto_var,
            command=self._on_library_auto_toggle,
            font=ctk.CTkFont(size=11))
        self._lib_auto.pack(anchor="w", padx=12, pady=(0, 6))
        # Звёздочка в winapp2.ini — визуальная метка («no programmatic
        # effect»), а не признак опасности. Все правила сообщества теперь
        # видны в списке, но НЕ отмечены галочкой: CCleaner предполагает
        # Default=False, если ключ Default не задан. Пользователь сам
        # выбирает нужные разделы; Warning= отбрасывается фильтром.
        self._hint(lib_box, "settings.library_community_hint")
        self._lib_check = ctk.CTkButton(
            lib_box, text=i18n.t("settings.library_check"),
            width=200, height=28, font=ctk.CTkFont(size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
            command=self._check_library_updates)
        self._lib_check.pack(anchor="w", padx=12, pady=(0, 8))
        # Адрес источника: по умолчанию — база сообщества, но пользователь
        # может указать ссылку на СВОЙ winapp2.ini (например, в личном
        # GitHub-репозитории) и обновлять уже её. Поле сохраняется при каждом
        # нажатии кнопок загрузки; пустое значение = источник по умолчанию.
        self._rules_url_var = tk.StringVar(value=settings.get_rules_url())
        self._rules_url_entry = ctk.CTkEntry(
            lib_box, textvariable=self._rules_url_var, height=30,
            placeholder_text=i18n.t("settings.library_url_ph"),
            font=ctk.CTkFont(size=11))
        self._rules_url_entry.pack(fill="x", padx=12, pady=(0, 6))
        # Куда сохранять скачанный файл. Пусто = %LOCALAPPDATA%\Swept
        # (в портативной сборке — рядом с exe). Папка запоминается вместе
        # с адресом, поэтому после перезапуска база остаётся рабочей.
        self._rules_dir_var = tk.StringVar(value=settings.get_rules_dir())
        self._rules_dir_entry = ctk.CTkEntry(
            lib_box, textvariable=self._rules_dir_var, height=30,
            placeholder_text=i18n.t("settings.library_dir_ph"),
            font=ctk.CTkFont(size=11))
        self._rules_dir_entry.pack(fill="x", padx=12, pady=(0, 6))
        lib_buttons = ctk.CTkFrame(lib_box, fg_color="transparent")
        lib_buttons.pack(fill="x", padx=12, pady=(0, 6))
        # «Скачать» — явное действие: файл пишется в выбранную папку, путь
        # становится активным. «Обновить» — то же скачивание с проверкой
        # версии в статусе. В сборку база не входит: сообщество распространяет
        # её по CC BY-SA 4.0, проект — по MIT; условия не смешиваем.
        self._lib_download = ctk.CTkButton(
            lib_buttons, text=i18n.t("settings.library_download"),
            width=176, height=30, font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self._download_library)
        self._lib_download.pack(side="left")
        self._lib_button = ctk.CTkButton(
            lib_buttons, text=i18n.t("settings.library_update"),
            width=176, height=30, font=ctk.CTkFont(size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
            command=self._update_library)
        self._lib_button.pack(side="left", padx=(8, 0))
        # Перечитать уже лежащий файл: после ручного редактирования
        # winapp2.ini не надо перезапускать программу.
        self._lib_reload = ctk.CTkButton(
            lib_box, text=i18n.t("settings.library_reload"),
            width=200, height=28, font=ctk.CTkFont(size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
            command=self._reload_local_library)
        self._lib_reload.pack(anchor="w", padx=12, pady=(0, 8))
        self._hint(lib_box, "settings.library_hint")

        # ------------------------------------------------------- обновления
        self._section(wrap, "settings.section_updates")
        upd_box = self._card(wrap)
        upd_row = ctk.CTkFrame(upd_box, fg_color="transparent")
        upd_row.pack(fill="x", padx=12, pady=10)
        ctk.CTkLabel(upd_row, text=i18n.t("settings.version_now",
                                          i18n.t("app.version")),
                     font=ctk.CTkFont(size=12),
                     text_color=COLOR_TEXT).pack(side="left")
        ctk.CTkButton(upd_row, text=i18n.t("settings.check_updates"),
                      width=170, height=30,
                      font=ctk.CTkFont(size=12, weight="bold"),
                      fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
                      command=self._check_updates).pack(side="right")
        self._hint(upd_box, "settings.updates_hint")

        # ---------------------------------------------------------- хранение
        self._section(wrap, "settings.section_storage")
        store_box = self._card(wrap)
        ctk.CTkLabel(store_box, text=self._storage_text(),
                     font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                     anchor="w", justify="left", wraplength=470
                     ).pack(fill="x", padx=12, pady=10)

        # ------------------------------------------------------- о программе
        self._section(wrap, "settings.section_about")
        about_box = self._card(wrap)
        ctk.CTkLabel(about_box,
                     text=i18n.t("settings.about_text", i18n.t("app.version")),
                     font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                     anchor="w", justify="left", wraplength=470
                     ).pack(fill="x", padx=12, pady=(10, 4))
        links = ctk.CTkFrame(about_box, fg_color="transparent")
        links.pack(fill="x", padx=12, pady=(0, 10))
        ctk.CTkButton(links, text=i18n.t("settings.open_releases"),
                      width=170, height=28, fg_color=COLOR_CARD,
                      hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=11),
                      command=lambda: self.app._open_url(updater.RELEASES_URL)
                      ).pack(side="left")
        ctk.CTkLabel(links, text=i18n.t("settings.license"),
                     font=ctk.CTkFont(size=10), text_color=COLOR_MUTED
                     ).pack(side="left", padx=(10, 0))

        self._center()

    # ------------------------------------------------------------ мелочи
    def _section(self, parent, key: str, first: bool = False):
        """Заголовок раздела окна настроек."""
        ctk.CTkLabel(parent, text=i18n.t(key),
                     font=ctk.CTkFont(size=12, weight="bold"),
                     text_color=COLOR_TEXT, anchor="w", height=18
                     ).pack(fill="x", padx=16,
                            pady=(14 if first else 8, 2))

    def _card(self, parent):
        """Рамка одного раздела: карточка на фоне окна."""
        box = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=10)
        box.pack(fill="x", padx=14, pady=(0, 2))
        return box

    def _hint(self, parent, key: str):
        """Пояснение под элементом настройки."""
        ctk.CTkLabel(parent, text=i18n.t(key),
                     font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
                     anchor="w", justify="left", wraplength=470
                     ).pack(fill="x", padx=12, pady=(0, 8))

    def _storage_text(self) -> str:
        """Куда программа пишет настройки — честный ответ, без догадок."""
        try:
            if settings.is_portable():
                return i18n.t("settings.storage_file",
                              settings._json_path())
            return i18n.t("settings.storage_registry",
                          settings.registry_key_path())
        except Exception:
            return i18n.t("settings.storage_unknown")

    def _center(self):
        """Ставит окно по центру главного и делает его модальным."""
        try:
            self.update_idletasks()
            width, height = self.winfo_width(), self.winfo_height()
            x = self.app.winfo_rootx() + max(
                0, (self.app.winfo_width() - width) // 2)
            y = self.app.winfo_rooty() + max(
                0, (self.app.winfo_height() - height) // 3)
            self.geometry(f"+{x}+{y}")
            self.grab_set()
            self.focus_force()
        except tk.TclError:
            # Главное окно могло закрыться — окно настроек просто убираем.
            pass

    # ---------------------------------------------------------- обработчики
    def _on_language(self, name: str):
        """Смена языка: применить к программе и открыть окно заново."""
        code = i18n.language_code(name)
        if not code or code == i18n.get_language():
            return
        self._close()
        # Перерисовка интерфейса уничтожает виджеты этого окна, поэтому
        # его текст на старом языке показывать нельзя — открываем новое.
        self.app.after(10, lambda: self._switch_language(code))

    def _switch_language(self, code: str):
        self.app._apply_language(code)
        self.app._open_settings()

    def _on_scan_only(self):
        """Режим «только сканирование» запоминается между запусками."""
        self.app._save_scan_only()

    def _library_status_text(self) -> str:
        """Что за файл правил работает сейчас и сколько в нём разделов.

        Берём УЖЕ загруженный каталог из кеша: повторный синхронный разбор
        winapp2.ini + detect() в главном потоке замораживал интерфейс. Если
        каталог ещё грузится — показываем «Читаю правила…», а не блокируем UI.
        """
        try:
            catalog = apps_mod.get_cached_catalog()
        except Exception:
            return i18n.t("settings.library_missing")
        if not catalog:
            return i18n.t("clean.lib_loading")
        path = (catalog or {}).get("ini_path") or ""
        if not path:
            return i18n.t("settings.library_missing")
        usable = sum(1 for app in (catalog.get("apps") or [])
                     if app.get("available"))
        if catalog.get("bundled"):
            # Встроенную базу показываем как источник, а не как длинный путь
            # внутри _internal: он ничего не говорит пользователю.
            path_line = i18n.t("settings.library_bundled")
        else:
            path_line = i18n.t("settings.library_path", path)
        lines = [
            path_line,
            i18n.t("settings.library_stats",
                   int(catalog.get("sections") or 0), usable),
        ]
        # Показываем, сколько разделов отбросил фильтр. Раньше сюда попадали
        # и все разделы с «*» (из-за ошибочной трактовки метки), поэтому
        # база выглядела «пустой». Теперь это только Warning=.
        dropped = int(catalog.get("strict_skipped") or 0)
        if dropped:
            lines.append(i18n.t("settings.library_warning_filtered", n=dropped))
        safe = int(catalog.get("safe_default") or 0)
        if safe:
            lines.append(i18n.t("settings.library_safe", n=safe))
        return "\n".join(lines)

    def _library_meta_text(self) -> str:
        """Версия базы и дата её последней загрузки (только из настроек)."""
        # Версию берём у действующей базы: у встроенной её нет в настройках,
        # но показать номер всё равно нужно.
        version = (apps_mod.rules_version()
                   or settings.get_rules_version() or "—")
        updated = settings.get_rules_updated() or ""
        if updated:
            try:
                import datetime
                updated = datetime.datetime.fromisoformat(
                    updated).strftime("%Y-%m-%d %H:%M")
            except ValueError:
                pass
        return i18n.t("settings.library_meta", version=version,
                      updated=updated or "—")

    def _on_library_auto_toggle(self) -> None:
        """Автопроверка при запуске: сохраняем настройку, сеть не трогаем здесь."""
        try:
            settings.set_auto_update(bool(self._lib_auto_var.get()))
        except Exception:
            pass

    def _check_library_updates(self) -> None:
        """Ручная проверка версии: сеть только в фоновом потоке."""
        if getattr(self, "_lib_check_busy", False):
            return
        self._lib_check_busy = True
        try:
            self._lib_check.configure(
                state="disabled", text=i18n.t("settings.library_checking"))
        except Exception:
            pass

        def work():
            try:
                info = apps_mod.check_rules_update()
            except Exception as exc:  # noqa: BLE001 - сеть не должна ронять окно
                self.app.msg_queue.put(
                    ("call", lambda e=exc: self._library_check_failed(e)))
            else:
                self.app.msg_queue.put(
                    ("call", lambda i=info: self._library_check_done(i)))

        threading.Thread(target=work, daemon=True).start()

    def _library_check_done(self, info: dict) -> None:
        self._lib_check_busy = False
        try:
            self._lib_check.configure(
                state="normal", text=i18n.t("settings.library_check"))
        except Exception:
            pass
        version = str((info or {}).get("available") or "?")
        if (info or {}).get("update"):
            text = i18n.t("settings.library_new_available", version=version)
        else:
            text = i18n.t("settings.library_up_to_date",
                          version=str((info or {}).get("current") or "?"))
        try:
            self._lib_status.configure(text=text)
        except Exception:
            pass
        self.app._append_log(text)

    def _library_check_failed(self, exc) -> None:
        self._lib_check_busy = False
        text = i18n.t("settings.library_check_failed", error=str(exc))
        try:
            self._lib_check.configure(
                state="normal", text=i18n.t("settings.library_check"))
            self._lib_status.configure(text=text)
        except Exception:
            pass
        self.app._append_log(text)

    def _save_library_source(self) -> None:
        """Сохраняет адрес и папку до загрузки — ими пользуется воркер."""
        try:
            settings.set_rules_url(self._rules_url_var.get().strip())
            settings.set_rules_dir(self._rules_dir_var.get().strip())
        except Exception:
            pass

    def _library_busy_ui(self, busy: bool) -> None:
        """Блокирует кнопки загрузки базы на время операции."""
        widgets = (getattr(self, "_lib_download", None),
                   getattr(self, "_lib_button", None))
        for widget in widgets:
            if widget is None:
                continue
            try:
                widget.configure(state="disabled" if busy else "normal")
            except Exception:
                pass

    def _update_library(self):
        """Скачивает базу правил в фоновом потоке и обновляет окно."""
        if getattr(self, "_lib_busy", False):
            return
        self._save_library_source()
        self._lib_busy = True
        self._library_busy_ui(True)
        self._lib_button.configure(text=i18n.t("settings.library_updating"))
        self._lib_download.configure(text=i18n.t("settings.library_downloading"))
        self._lib_status.configure(text=i18n.t("settings.library_updating"))

        def work():
            try:
                result = apps_mod.download_rules()
            except Exception as exc:
                self.app.msg_queue.put(
                    ("call", lambda e=exc: self._library_failed(e)))
            else:
                self.app.msg_queue.put(
                    ("call", lambda r=result: self._library_done(r)))

        threading.Thread(target=work, daemon=True).start()

    def _download_library(self):
        """Скачать базу в выбранную папку и запомнить её как рабочую.

        В отличие от проверки версии, файл НЕ удаляется после загрузки:
        он остаётся на диске, путь пишется в Apps.IniPath, а версия и дата —
        в настройки. После перезапуска программа продолжит использовать
        именно сохранённую копию.
        """
        if getattr(self, "_lib_busy", False):
            return
        self._save_library_source()
        folder = self._rules_dir_var.get().strip()
        if folder:
            folder = os.path.abspath(
                os.path.expanduser(os.path.expandvars(folder)))
            # Запоминаем развёрнутый абсолютный путь: после перезапуска
            # программа не будет зависеть от текущего каталога.
            self._rules_dir_var.set(folder)
            settings.set_rules_dir(folder)
            dest = os.path.join(folder, apps_mod.WINAPP2_NAME)
        else:
            dest = None  # стандартное место cleaner_apps.library_path()
        self._lib_busy = True
        self._library_busy_ui(True)
        self._lib_download.configure(text=i18n.t("settings.library_downloading"))
        self._lib_button.configure(text=i18n.t("settings.library_updating"))
        self._lib_status.configure(text=i18n.t("settings.library_downloading"))

        def work():
            try:
                result = apps_mod.download_rules(dest=dest, record=True)
            except Exception as exc:
                self.app.msg_queue.put(
                    ("call", lambda e=exc: self._library_failed(e)))
            else:
                self.app.msg_queue.put(
                    ("call", lambda r=result: self._library_done(r, saved=True)))

        threading.Thread(target=work, daemon=True).start()

    def _reload_local_library(self) -> None:
        """Перечитать текущий winapp2.ini с диска без скачивания и перезапуска.

        Полезно после ручного редактирования файла правил: кеш каталога
        сбрасывается, списки в главном окне обновляются асинхронно, поэтому
        интерфейс не зависает даже на большой базе.
        """
        if getattr(self, "_lib_busy", False):
            return
        self._lib_busy = True
        self._lib_reload.configure(state="disabled")
        self._lib_status.configure(text=i18n.t("settings.library_reloading"))

        def on_done(catalog):
            self._lib_busy = False
            if getattr(self, "_closed", False):
                return
            try:
                self._lib_reload.configure(state="normal")
                self._lib_status.configure(text=self._library_status_text())
                sections = int((catalog or {}).get("sections") or 0)
                self.app._append_log(i18n.t("settings.library_reloaded", sections))
            except Exception:
                pass

        try:
            self.app._reload_library(on_done=on_done)
        except Exception as exc:
            self._lib_busy = False
            self.app._append_log("winapp2.ini: {}".format(exc))
            on_done(None)

    def _library_failed(self, exc) -> None:
        """Скачивание не удалось: показываем понятную причину, ничего не меняем."""
        self._lib_busy = False
        text = ""
        if isinstance(exc, apps_mod.RulesDownloadError) and exc.code:
            text = i18n.t("settings.library_err_" + exc.code)
        if not text:
            text = i18n.t("settings.library_failed", str(exc))
        try:
            self._library_busy_ui(False)
            self._lib_button.configure(text=i18n.t("settings.library_update"))
            self._lib_download.configure(text=i18n.t("settings.library_download"))
            self._lib_status.configure(text=text)
        except Exception:
            pass
        self.app._append_log(text)
        detail = getattr(exc, "detail", "")
        if detail:
            self.app._append_log("  " + str(detail))

    def _library_done(self, result: dict, saved: bool = False) -> None:
        """База скачана: подхватываем её и предлагаем перезапуск.

        `saved=True` используется кнопкой «Скачать библиотеку»: в журнале
        и статусе дополнительно явно указывается, куда файл сохранён.
        """
        self._lib_busy = False
        settings.set_apps_ini_path(result["path"])
        saved_text = (i18n.t("settings.library_saved", path=result["path"])
                      if saved else "")
        try:
            self._library_busy_ui(False)
            self._lib_meta.configure(text=self._library_meta_text())
            self._lib_status.configure(
                text=saved_text or self._library_status_text())
            self._lib_button.configure(text=i18n.t("settings.library_update"))
            self._lib_download.configure(text=i18n.t("settings.library_download"))
        except Exception:
            pass
        if saved_text:
            self.app._append_log(saved_text)
        # Перечитываем списки в главном окне асинхронно: тяжёлый разбор
        # базы не должен вешать окно настроек. Диалог перезапуска показываем
        # уже после того, как каталог разобран и списки обновлены.
        def on_reload_done(catalog):
            if getattr(self, "_closed", False):
                return
            try:
                # Каталог уже разобран — чтение идёт из кеша и мгновенно.
                self._lib_status.configure(text=self._library_status_text())
            except Exception:
                pass
            try:
                sections = int((catalog or {}).get("sections") or 0)
                self.app._append_log(i18n.t("settings.library_done", sections))
                if messagebox.askyesno(
                        i18n.t("dlg.library_title"),
                        i18n.t("dlg.library_restart", sections),
                        icon="question", default="yes"):
                    self._close()
                    self.app.after(50, self.app._restart_app)
            except Exception:
                # TclError при уничтоженном окне или закрытом диалоге не должен
                # прерывать завершение скачивания.
                pass
        try:
            self.app._reload_library(on_done=on_reload_done)
        except Exception as exc:
            self.app._append_log("winapp2.ini: {}".format(exc))
            on_reload_done(None)

    def _check_updates(self):
        """Закрывает настройки и запускает проверку обновлений из шапки."""
        self._close()
        self.app.after(10, self.app._on_update_chip)

    def _close(self):
        """Закрывает окно (повторный вызов безопасен)."""
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass


class RollbackDialog(ctk.CTkToplevel):
    """
    Окно отката: два независимых слоя возврата в одном месте.

    Зачем вместе: пользователю всё равно, «какой механизм» вернёт систему —
    ему нужно понять, что можно отменить. Поэтому сверху лежат снимки
    реестра (наш собственный журнал: точно, быстро, по одному пункту),
    снизу — точки восстановления Windows (широко, но с перезагрузкой).

    Разница между слоями объясняется текстом, а не догадками пользователя:
    снимок возвращает конкретные значения, которые менял Swept; точка
    восстановления откатывает всё, включая чужие установки.

    Тяжёлые операции (PowerShell, powercfg) выполняются в фоновом потоке,
    результат приходит через очередь главного окна — интерфейс не подвисает.
    """

    def __init__(self, master):
        super().__init__(master)

        self.app = master
        self._closed = False
        self._points_loading = False

        self.title(i18n.t("undo.title"))
        self.geometry("760x720")
        self.minsize(680, 560)
        self.configure(fg_color=COLOR_BG)
        self.transient(master)
        self.protocol("WM_DELETE_WINDOW", self._close)

        wrap = ctk.CTkFrame(self, fg_color=COLOR_CARD_2, corner_radius=12)
        wrap.pack(fill="both", expand=True, padx=PAD_WRAP, pady=PAD_WRAP)

        # Ряд кнопок внизу забирает своё место сразу — иначе при нехватке
        # высоты он схлопывается первым.
        bottom = ctk.CTkFrame(wrap, fg_color="transparent")
        bottom.pack(fill="x", side="bottom", padx=14, pady=(6, 12))
        self.status = ctk.CTkLabel(bottom, text="", font=ctk.CTkFont(size=11),
                                   text_color=COLOR_MUTED, anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(bottom, text=i18n.t("undo.close"), width=110, height=30,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      command=self._close).pack(side="right")

        # ------------------------------------------------- снимки реестра
        ctk.CTkLabel(wrap, text=i18n.t("undo.section_reg"),
                     font=ctk.CTkFont(size=12, weight="bold"),
                     text_color=COLOR_VIOLET, anchor="w", height=18
                     ).pack(fill="x", padx=16, pady=(14, 2))
        ctk.CTkLabel(wrap, text=i18n.t("undo.reg_hint"),
                     font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
                     anchor="w", justify="left", wraplength=690
                     ).pack(fill="x", padx=16, pady=(0, 6))

        self.reg_box = ctk.CTkScrollableFrame(wrap, fg_color=COLOR_CARD,
                                              corner_radius=10, height=190)
        self.reg_box.pack(fill="both", expand=True, padx=14, pady=(0, 4))

        reg_buttons = ctk.CTkFrame(wrap, fg_color="transparent")
        reg_buttons.pack(fill="x", padx=14, pady=(0, 8))
        self.undo_all_btn = ctk.CTkButton(
            reg_buttons, text=i18n.t("undo.btn_all"), width=150, height=30,
            font=ctk.CTkFont(size=12), fg_color=COLOR_CARD,
            hover_color=COLOR_WARN, command=self._undo_all)
        self.undo_all_btn.pack(side="left")

        # ------------------------------------ точки восстановления Windows
        ctk.CTkLabel(wrap, text=i18n.t("undo.section_rp"),
                     font=ctk.CTkFont(size=12, weight="bold"),
                     text_color=COLOR_ACCENT, anchor="w", height=18
                     ).pack(fill="x", padx=16, pady=(4, 2))
        ctk.CTkLabel(wrap, text=i18n.t("rp.hint"),
                     font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
                     anchor="w", justify="left", wraplength=690
                     ).pack(fill="x", padx=16, pady=(0, 6))

        rp_buttons = ctk.CTkFrame(wrap, fg_color="transparent")
        rp_buttons.pack(fill="x", padx=14, pady=(0, 4))
        self.rp_status = ctk.CTkLabel(rp_buttons, text="",
                                      font=ctk.CTkFont(size=11),
                                      text_color=COLOR_MUTED, anchor="w",
                                      wraplength=380, justify="left")
        self.rp_status.pack(side="left", fill="x", expand=True)
        self.create_btn = ctk.CTkButton(
            rp_buttons, text=i18n.t("rp.create"), width=130, height=28,
            font=ctk.CTkFont(size=11), fg_color=COLOR_CARD,
            hover_color=COLOR_GREEN, command=self._create_point)
        self.create_btn.pack(side="right")
        self.refresh_btn = ctk.CTkButton(
            rp_buttons, text=i18n.t("rp.refresh"), width=100, height=28,
            font=ctk.CTkFont(size=11), fg_color=COLOR_CARD,
            hover_color=COLOR_ACCENT, command=self.refresh_points)
        self.refresh_btn.pack(side="right", padx=(0, 6))

        self.rp_box = ctk.CTkScrollableFrame(wrap, fg_color=COLOR_CARD,
                                             corner_radius=10, height=170)
        self.rp_box.pack(fill="both", expand=True, padx=14, pady=(0, 10))

        self._render_registry()
        self._center()
        self.refresh_points()

    # ------------------------------------------------------------ мелочи
    def _center(self):
        """Ставит окно по центру главного и делает его модальным."""
        try:
            self.update_idletasks()
            width, height = self.winfo_width(), self.winfo_height()
            x = self.app.winfo_rootx() + max(
                0, (self.app.winfo_width() - width) // 2)
            y = self.app.winfo_rooty() + max(
                0, (self.app.winfo_height() - height) // 3)
            self.geometry(f"+{x}+{y}")
            self.grab_set()
            self.focus_force()
        except tk.TclError:
            pass

    def _clear(self, box):
        """Удаляет строки контейнера перед перерисовкой."""
        for child in box.winfo_children():
            child.destroy()

    def _empty_row(self, box, text: str):
        """Строка-заглушка: «отменять нечего» / «точек нет»."""
        ctk.CTkLabel(box, text=text, font=ctk.CTkFont(size=11),
                     text_color=COLOR_MUTED, anchor="w", justify="left",
                     wraplength=660).pack(fill="x", padx=10, pady=8)

    # ------------------------------------------------- снимки реестра
    def _render_registry(self):
        """Перерисовывает список снимков (после отката он меняется)."""
        self._clear(self.reg_box)
        snapshot = opt.journal_snapshot()
        if not snapshot:
            self._empty_row(self.reg_box, i18n.t("undo.empty"))
            self.undo_all_btn.configure(state="disabled")
            return
        self.undo_all_btn.configure(state="normal")
        for key, info in snapshot.items():
            item = opt.get_optimization(key)
            title = i18n.fld(item, "title") if item else key
            row = ctk.CTkFrame(self.reg_box, fg_color=COLOR_CARD_2,
                               corner_radius=8)
            row.pack(fill="x", padx=4, pady=3)
            text_box = ctk.CTkFrame(row, fg_color="transparent")
            text_box.pack(side="left", fill="x", expand=True, padx=10, pady=6)
            ctk.CTkLabel(text_box, text=title, font=ctk.CTkFont(size=12),
                         text_color=COLOR_TEXT, anchor="w", justify="left",
                         wraplength=480).pack(anchor="w")
            details = i18n.t("undo.values", info.get("count", 0))
            if info.get("at"):
                details += " · " + str(info["at"]).replace("T", " ")
            ctk.CTkLabel(text_box, text=details, font=ctk.CTkFont(size=10),
                         text_color=COLOR_MUTED, anchor="w").pack(anchor="w")
            ctk.CTkButton(row, text=i18n.t("undo.btn_item"), width=100,
                          height=28, font=ctk.CTkFont(size=11),
                          fg_color=COLOR_CARD, hover_color=COLOR_WARN,
                          command=lambda k=key: self._undo_item(k)
                          ).pack(side="right", padx=10)

    def _undo_item(self, key: str):
        """Откат одного пункта: подтверждение, затем фон."""
        item = opt.get_optimization(key)
        title = i18n.fld(item, "title") if item else key
        if not messagebox.askyesno(i18n.t("undo.title"),
                                   i18n.t("undo.confirm_item", title)):
            return
        self._run_undo([key])

    def _undo_all(self):
        """Откат всех пунктов, для которых есть снимок."""
        count = len(opt.journal_snapshot())
        if not count:
            return
        if not messagebox.askyesno(i18n.t("undo.title"),
                                   i18n.t("undo.confirm_all", count)):
            return
        self._run_undo(None)

    def _run_undo(self, keys):
        """Запускает откат в фоне и сообщает об этом окну и журналу."""
        self.status.configure(text=i18n.t("undo.busy"))
        self.app._undo_worker(keys)

    # --------------------------------------------------- точки восстановления
    def refresh_points(self):
        """Запрашивает список точек в фоне (PowerShell отвечает не мгновенно)."""
        if self._points_loading:
            return
        self._points_loading = True
        self._clear(self.rp_box)
        self._empty_row(self.rp_box, i18n.t("rp.loading"))
        self.rp_status.configure(text=i18n.t("rp.loading"))
        self.app._load_restore_points()

    def on_points(self, info: dict):
        """Показывает полученный список точек (вызывается из главного потока)."""
        self._points_loading = False
        if self._closed:
            return
        self._clear(self.rp_box)
        info = info or {}
        if info.get("disabled"):
            self.rp_status.configure(text="")
            self._empty_row(self.rp_box, i18n.t("rp.disabled"))
            self.create_btn.configure(state="disabled")
            return
        if not info.get("ok"):
            self.rp_status.configure(text="")
            error = info.get("error") or "—"
            self._empty_row(self.rp_box, error)
            # Без прав администратора точки не читаются — кнопку создания
            # тоже нет смысла оставлять активной.
            self.create_btn.configure(
                state="disabled" if info.get("needs_admin") else "normal")
            return
        self.create_btn.configure(state="normal")
        points = info.get("points") or []
        if not points:
            self.rp_status.configure(text="")
            self._empty_row(self.rp_box, i18n.t("rp.empty"))
            return
        self.rp_status.configure(text=i18n.t("undo.values", len(points)))
        admin_ok = bool(core.is_admin())
        for point in points:
            row = ctk.CTkFrame(self.rp_box, fg_color=COLOR_CARD_2,
                               corner_radius=8)
            row.pack(fill="x", padx=4, pady=3)
            ctk.CTkLabel(row, text=restore.describe_point(point),
                         font=ctk.CTkFont(size=11), text_color=COLOR_TEXT,
                         anchor="w", justify="left", wraplength=520
                         ).pack(side="left", fill="x", expand=True, padx=10,
                                pady=6)
            ctk.CTkButton(row, text=i18n.t("rp.restore"), width=110, height=28,
                          font=ctk.CTkFont(size=11), fg_color=COLOR_CARD,
                          hover_color=COLOR_RED,
                          state="normal" if admin_ok else "disabled",
                          command=lambda p=point: self._restore_point(p)
                          ).pack(side="right", padx=10)
        if not admin_ok:
            self.status.configure(text=i18n.t("rp.no_admin"))

    def _restore_point(self, point: dict):
        """Восстановление системы по точке — только после явного подтверждения."""
        label = restore.describe_point(point)
        if not messagebox.askyesno(i18n.t("rp.confirm_title"),
                                   i18n.t("rp.confirm_text", label)):
            return
        self.status.configure(text=i18n.t("rp.busy"))
        self.app._restore_point_worker(point.get("seq"))

    def _create_point(self):
        """Создание точки восстановления из этого же окна."""
        self.status.configure(text=i18n.t("opt.restore_running"))
        self.app._create_restore_point_worker()

    def on_restore_done(self, ok: bool, message: str):
        """Итог восстановления/создания точки."""
        if self._closed:
            return
        if ok:
            self.status.configure(text=message or i18n.t("rp.created"))
            messagebox.showinfo(i18n.t("undo.title"), message or i18n.t("rp.created"))
            self.refresh_points()
        else:
            self.status.configure(text=i18n.t("rp.fail", message or "—"))
            messagebox.showwarning(i18n.t("undo.title"),
                                   i18n.t("rp.fail", message or "—"))

    def on_undo_done(self, key, restored: int, failed: int, error: str):
        """Итог отката: обновляем список снимков и подпись."""
        if self._closed:
            return
        if restored and not failed:
            text = i18n.t("undo.done", restored)
        elif restored:
            text = i18n.t("undo.partial", restored, failed, error or "—")
        else:
            text = i18n.t("undo.partial", 0, failed, error or i18n.t("undo.nothing"))
        self.status.configure(text=text)
        self._render_registry()
        self.app._refresh_undo_buttons()

    def _close(self):
        """Закрывает окно (повторный вызов безопасен)."""
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass
        self.app._rollback_dialog = None


class CleanerApp(ctk.CTk):
    """Главное окно приложения."""

    def __init__(self):
        super().__init__()

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        # Язык берём из реестра (HKEY_CURRENT_USER\Software\Swept\Language);
        # если записи нет — русский.
        i18n.set_language(_load_saved_language())

        self.title(i18n.t("app.title"))
        # Оболочка Orbit: два рельса и орбита между ними. Ширина подобрана так,
        # чтобы панель очистки (380 px категорий + управление) не сжималась.
        self.geometry("1360x820")
        # Минимальная ширина — по фактической вёрстке: два рельса (212 + 252)
        # и колонки модуля очистки (380 + 330). При 1180 правый рельс обрезался.
        self.minsize(MIN_WIDTH, MIN_HEIGHT)
        self.configure(fg_color=COLOR_BG)
        self._apply_window_icon()

        # --- Обрамление окна (своя шапка вместо системного заголовка) ---
        self._frameless = True        # системный заголовок отключён
        self._maximized = False       # окно развёрнуто на рабочий стол
        self._restore_geom = None     # геометрия до разворота
        self._drag_offset = None      # смещение курсора при перетаскивании
        self._resize_edge = None      # активная грань при изменении размера
        self._resize_start = None     # геометрия на момент начала тяги за край
        self._frame_cursor = ""       # текущий курсор края окна
        self._max_btn = None          # кнопка «развернуть/восстановить»
        self._setup_frameless()

        # --- Состояние ---
        self.vars = {}
        self.browser_opt = {}          # {ключ_браузера: {подопция: BooleanVar}}
        self._browser_opt_frames = {}  # {ключ_браузера: под-панель под-опций}
        self._browser_opt_rows = {}    # {ключ_браузера: строка (для pack after=)}
        self._group_cards = {}         # {группа: карточка свёрнутого блока}
        self._group_buttons = {}       # {группа: (кнопка, заголовок, число)}
        self._group_expanded = {}      # {группа: раскрыта ли}
        # Разделы «Система» / «Приложения» стоят двумя колонками: тело
        # колонки, её заголовок и счётчик категорий.
        self._section_bodies = {}      # {раздел: рамка со списком}
        self._section_buttons = {}     # {раздел: (подпись, линия-разделитель)}
        self._section_counts = {}      # {раздел: сколько категорий в нём}
        # Блоки библиотеки winapp2.ini в «Очистке»: системные категории —
        # в левой колонке, приложения — в правой. Правила читаются после
        # первой отрисовки, чтобы разбор большого ini не тормозил старт.
        self._lib_blocks = {}          # {"system"/"apps": состояние блока}
        # Токены поколения батчевой отрисовки строк: если фильтр/язык сменили,
        # устаревшие запланированные чанки не должны дорисовывать виджеты.
        self._lib_render_gen = {}      # {scope: int}
        self._apps_render_gen = 0      # вкладка «Приложения»
        # Постраничная отрисовка: {scope: сколько строк показано} и лимит
        # вкладки «Приложения». Галочки (app_vars) создаются для ВСЕХ правил,
        # поэтому очистка и «Выбрать все» не зависят от видимой страницы.
        self._lib_limits = {}
        self._apps_limit = LIB_ROWS_PER_PAGE
        self._apps_filter_token = 0
        # Единый планировщик чанков отрисовки: одновременно могут идти
        # несколько series (system/apps + вкладка «Приложения»), и каждая
        # со своим after() создавала «просроченную» очередь, вытеснявшую
        # heartbeat и ввод. Теперь за один тик выполняется ровно ОДИН чанк.
        self._render_queue = deque()   # [(fn, gen_checker)]
        self._render_scheduled = False
        # Состояние асинхронной загрузки каталога правил (см. _request_catalog):
        # тяжёлый разбор winapp2.ini идёт в фоне, чтобы не вешать интерфейс.
        self._catalog_loading = False
        self._catalog_waiters = []
        self._catalog_pending_refresh = False
        self.scan_results = {}
        # Режим «только сканирование» живёт дольше одного построения панели:
        # модуль очистки создаётся лениво, а флаг нужен и до его открытия.
        self.scan_only_var = tk.BooleanVar(value=self._load_scan_only())
        self.running = False
        self.stop_event = threading.Event()
        self.msg_queue = queue.Queue()
        self.total_freed = 0
        self.installer_results = []   # результаты поиска установщика
        self.selected_pkg = None      # выбранный пакет для установки
        self.pkg_rows = []            # виджеты строк списка пакетов
        self.pkg_cells = []           # текстовые ячейки каждой строки
        self.selected_row = None      # индекс подсвеченной строки
        self._info_widgets = {}       # виджеты-подписи категорий (key -> [label])
        self.pkg_header = None        # шапка таблицы пакетов (вне списка строк)
        self.installer_available = None  # None/True/False — готовность установщика (права админа)
        self.opt_vars = {}            # чек-боксы вкладки «Оптимизация»
        self.opt_os_label = None      # подпись про версию Windows
        # Разбор «почему тормозит»: последний отчёт, балл до применения
        # оптимизаций и флаг «идёт измерение». Отчёт переживает смену языка,
        # чтобы карточка не пустела при перерисовке интерфейса.
        self._diag_report = None
        self._diag_baseline = None
        self._diag_busy = False
        self._closing = False         # флаг закрытия окна
        self._admin_ok = None         # кэш проверки прав администратора
        self._admin_warned = False    # предупреждение показано только один раз
        self._warned_categories = set()   # категории, предупреждение по которым уже принято
        self._suppress_warn = False       # «Выбрать всё» ставит галочки пачкой
        self._tab_index = 0           # активная вкладка (для смены языка)
        self.log_box = None           # поле журнала (строится лениво)
        self._log_backlog = []        # строки, накопленные до его открытия
        # Плашка проверки обновлений: состояние живёт вне шапки, потому что
        # шапка пересоздаётся при смене языка, а результат проверки — нет.
        self.update_chip = None
        self._update_state = "idle"   # idle | checking | update | current | error
        self._update_latest = ""      # номер найденной версии, если она новее
        self._settings_dialog = None  # окно настроек (одно на программу)
        self._total_text = None       # текст «Освобождено…» с учётом режима
        self.winsxs_report = None     # последний отчёт DISM по хранилищу компонентов
        self.winsxs_busy = False      # идёт проверка/очистка WinSxS
        self.winsxs_cleaning = False  # идёт именно очистка (её нельзя прервать)
        self.winsxs_state = None      # подпись «Надо чистить: Да/Нет»
        self.winsxs_detail = None     # размеры и дата последней очистки
        self.winsxs_check_btn = None
        self.winsxs_clean_btn = None
        self.winsxs_progress = None

        # --- Состояние оболочки Orbit ---
        self._current_module = None   # None — открыта орбита, иначе номер модуля
        self.app_vars = {}            # галочки вкладки «Приложения» (key -> BooleanVar)
        self.apps_rows = {}           # строки списка приложений (key -> виджеты)
        self.apps_catalog = None      # последний загруженный каталог приложений
        self.apps_show_missing = None  # «показывать ненайденные» (строится лениво)
        self._apps_show_missing_pref = False  # выбор сохраняется при смене языка
        self.apps_source_label = None  # подпись источника правил
        self.apps_total_label = None   # «Найдено: …» на вкладке приложений
        self.apps_progress = None      # своя полоса прогресса
        self.import_package_btn = None  # «Импорт» правил из пакета
        self.scan_package_btn = None    # «Проверить» пакет без записи
        # Панель правил и компактный итог «Очистки».
        self.rules_frame = None
        self.rules_toggle = None
        self.rules_visible = False
        self.clean_columns = None
        self.clean_strip = None
        self.top_summary = None
        self.body_frame = None
        self.right_rail = None
        self._module_frames = []      # панели модулей внутри сцены (None — ещё не построена)
        self._module_builders = []    # строители панелей, в порядке MODULE_KEYS
        self._node_hits = []          # (x, y, r, index) для кликов по орбите
        self._orbit_progress = 0.0    # дуга прогресса вокруг ядра
        self._core_scheduled = False  # перерисовка центра уже запланирована
        self._hover_node = None       # узел орбиты под курсором (для подсветки)
        # Плавный прогресс: цель и текущее (анимированное) значение.
        self._progress_target = 0.0
        self._progress_shown = 0.0
        self._progress_anim_running = False
        self._feed_lines = deque(maxlen=7)   # короткая лента в правом рельсе
        self._feed_scheduled = False
        self._rail = {}

        # --- Состояние планировщика «тихой очистки по расписанию» ---
        self.schedule_stop_event = threading.Event()
        self.schedule_reschedule = threading.Event()
        self._scheduler_thread = None
        self.sched_vars = {}          # категории для плановой очистки (key -> BooleanVar)
        self.sched_status_label = None
        self.sched_enable_var = None
        self.sched_freq_var = None
        self.sched_weekday_var = None
        self.sched_weekday_menu = None
        self.sched_hour_var = None
        self.sched_minute_var = None
        self.sched_restore_var = None
        self.sched_dry_var = None
        self._freq_by_label = {}
        self._weekday_labels = []
        self._weekday_by_label = {}

        # --- Трей и откат ---
        self._tray = None             # иконка в трее (None — недоступна)
        self._tray_hint_shown = False # подсказку «свёрнут в трей» показываем раз
        self._rollback_dialog = None  # окно отката (одно на программу)
        self._undo_buttons = {}       # {ключ_оптимизации: кнопка «↩» на карточке}

        # --- Построение интерфейса ---
        self._build_shell()
        self._center_window()

        self.after(100, self._poll_queue)
        self.after(300, self._check_admin_warning)
        # Трей поднимаем после окна: иконка должна появиться уже у готового
        # приложения, а не на этапе, когда интерфейс ещё строится.
        self.after(700, self._start_tray)
        # Автопроверка базы правил при запуске: сеть уходит в фоновый поток,
        # окно продолжает строиться и отвечать на ввод.
        if settings.get_auto_update():
            self.after(2500, self._auto_check_library_updates)

        # При закрытии окна останавливаем фоновые операции и завершаем работу.
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Если расписание тихой очистки включено — запускаем фоновый планировщик.
        if self._schedule_enabled():
            self._maybe_start_scheduler()

    # ============================================================== ИКОНКА
    def _apply_window_icon(self) -> None:
        """Ставит иконку окна из PNG-логотипа программы.

        Tk на Windows не читает .ico через ``tk.PhotoImage`` и игнорирует
        ``wm_iconbitmap``, поэтому используем ``iconphoto`` с PNG. Файл
        ищем рядом с программой и во временной папке собранного exe
        (``_resource_path``). Иконка — украшение; при её отсутствии просто
        ничего не делаем, запуск от этого не зависит.
        """
        # 1) .ico — самый надёжный путь для заголовка и панели задач Windows.
        ico = _resource_path("app.ico")
        if ico:
            try:
                self.iconbitmap(ico)
            except Exception:
                pass
        # 2) PNG-логотип через iconphoto. Ссылку на PhotoImage ОБЯЗАТЕЛЬНО
        # храним в атрибуте: иначе Python соберёт объект сборщиком мусора,
        # Tcl-образ исчезнет и Windows вернёт стандартную иконку Tk (синий
        # «лист») — именно это и было видно в заголовке окна.
        path = _resource_path(os.path.join("assets", "swept-logo.png"))
        if not path:
            return
        try:
            self._window_icon = tk.PhotoImage(file=path)
            self.iconphoto(True, self._window_icon)
        except Exception:
            pass

    # ==================================================== РАМКА ОКНА
    def _setup_frameless(self) -> None:
        """Убирает системный заголовок и включает свою шапку.

        У окна без рамки нет ни заголовка, ни граней, поэтому всё, что
        Windows делала сама, берём на себя: перетаскивание за шапку, кнопки
        свернуть/развернуть/закрыть (см. ``_build_header``) и изменение
        размера за край окна.
        """
        if not self._frameless:
            return
        try:
            self.overrideredirect(True)
        except tk.TclError:
            # Окно уже отображено и сменить режим нельзя — остаёмся с
            # системным заголовком: интерфейс от этого не ломается.
            self._frameless = False
            return
        self._apply_taskbar_style()
        # Движение мыши ловим на всём окне: дочерние виджеты наследуют
        # bindtag окна, поэтому обработчик видит и края, и содержимое.
        self.bind("<Motion>", self._on_frame_motion, add="+")
        self.bind("<ButtonPress-1>", self._on_frame_press, add="+")
        self.bind("<B1-Motion>", self._on_frame_drag, add="+")
        self.bind("<ButtonRelease-1>", self._on_frame_release, add="+")

    def _apply_taskbar_style(self) -> None:
        """Возвращает окну кнопку в панели задач и запись в Alt+Tab.

        Окно с ``overrideredirect`` Tk создаёт как tool-window (WS_EX_TOOLWINDOW):
        у него нет ни кнопки на панели задач, ни Alt+Tab. Флаг WS_EX_APPWINDOW
        это исправляет — окно остаётся без заголовка, но ведёт себя как
        обычное приложение.
        """
        hwnd = _window_hwnd(self)
        if not hwnd:
            return
        try:
            import ctypes
            gwl_exstyle = -20
            ws_ex_appwindow = 0x00040000
            ws_ex_toolwindow = 0x00000080
            style = ctypes.windll.user32.GetWindowLongW(hwnd, gwl_exstyle)
            style = (style | ws_ex_appwindow) & ~ws_ex_toolwindow
            ctypes.windll.user32.SetWindowLongW(hwnd, gwl_exstyle, style)
        except Exception:
            pass

    # ------------------------------------------------------------ грань окна
    def _edge_at(self, x_root: int, y_root: int):
        """Грань или угол окна под курсором (None — курсор внутри окна)."""
        x, y = self.winfo_rootx(), self.winfo_rooty()
        width, height = self.winfo_width(), self.winfo_height()
        left = x_root - x <= EDGE_GRIP
        right = x + width - x_root <= EDGE_GRIP
        top = y_root - y <= EDGE_GRIP
        bottom = y + height - y_root <= EDGE_GRIP
        vertical = "n" if top else ("s" if bottom else "")
        horizontal = "w" if left else ("e" if right else "")
        return (vertical + horizontal) or None

    def _on_frame_motion(self, event):
        """Подсказывает курсором, за какую грань сейчас можно тянуть."""
        if not self._frameless or self._maximized:
            return
        if self._drag_offset or self._resize_edge:
            return
        edge = self._edge_at(event.x_root, event.y_root)
        cursor = EDGE_CURSORS.get(edge, "")
        if cursor == self._frame_cursor:
            return
        self._frame_cursor = cursor
        try:
            self.configure(cursor=cursor)
        except Exception:
            self._frame_cursor = ""

    def _on_frame_press(self, event):
        """Начало тяги за край окна (изменение размера)."""
        if not self._frameless or self._maximized:
            return
        if self._drag_offset:
            return                       # уже тянем окно за шапку
        edge = self._edge_at(event.x_root, event.y_root)
        if not edge:
            return
        self._resize_edge = edge
        self._resize_start = (event.x_root, event.y_root,
                              self.winfo_x(), self.winfo_y(),
                              self.winfo_width(), self.winfo_height())

    def _on_frame_drag(self, event):
        if self._resize_edge:
            self._resize_to(event)
        elif self._drag_offset:
            self._move_to(event)

    def _on_frame_release(self, _event=None):
        self._resize_edge = None
        self._resize_start = None
        self._drag_offset = None

    def _move_to(self, event) -> None:
        """Двигает окно так, чтобы точка захвата осталась под курсором."""
        if not self._drag_offset or self._maximized:
            # Развёрнутое окно не двигаем: двойной клик по шапке успевает
            # начать перетаскивание и тут же разворачивает окно.
            return
        dx, dy = self._drag_offset
        self.geometry(f"+{event.x_root - dx}+{event.y_root - dy}")

    def _resize_to(self, event) -> None:
        """Тянет ту грань, за которую взялись; противоположная на месте."""
        if not self._resize_start or not self._resize_edge:
            return
        x0, y0, win_x, win_y, win_w, win_h = self._resize_start
        dx = event.x_root - x0
        dy = event.y_root - y0
        min_w, min_h = MIN_WIDTH, MIN_HEIGHT
        left, top = win_x, win_y
        right, bottom = win_x + win_w, win_y + win_h
        if "w" in self._resize_edge:
            left = min(win_x + dx, right - min_w)
        elif "e" in self._resize_edge:
            right = max(win_x + win_w + dx, left + min_w)
        if "n" in self._resize_edge:
            top = min(win_y + dy, bottom - min_h)
        elif "s" in self._resize_edge:
            bottom = max(win_y + win_h + dy, top + min_h)
        self.geometry(f"{right - left}x{bottom - top}+{left}+{top}")

    # ------------------------------------------------- перетаскивание за шапку
    def _bind_header_drag(self, widget) -> None:
        """Вешает перетаскивание окна на элемент шапки.

        Шапка состоит из нескольких виджетов, поэтому обработчики вешаются
        на каждый: клик по названию или знаку должен двигать окно так же,
        как клик по пустому месту.
        """
        widget.bind("<ButtonPress-1>", self._on_header_press, add="+")
        widget.bind("<B1-Motion>", self._on_header_drag, add="+")
        widget.bind("<ButtonRelease-1>", self._on_frame_release, add="+")
        widget.bind("<Double-Button-1>",
                    lambda _e: self._toggle_maximize(), add="+")

    def _on_header_press(self, event):
        if not self._frameless or self._maximized:
            return
        if self._edge_at(event.x_root, event.y_root):
            return                       # это тяга за край, а не перенос
        self._drag_offset = (event.x_root - self.winfo_x(),
                             event.y_root - self.winfo_y())

    def _on_header_drag(self, event):
        if self._drag_offset:
            self._move_to(event)

    # ------------------------------------------ свернуть / развернуть / закрыть
    def _center_window(self) -> None:
        """Ставит окно по центру рабочей области при запуске.

        Окно без рамки Windows ставит «каскадом» к верхнему левому углу —
        выглядит случайно. Центр рабочей области (без панели задач) читается
        лучше и всегда гарантирует, что шапка на экране.
        """
        area = _work_area()
        if area:
            area_x, area_y, area_w, area_h = area
        else:
            area_x = area_y = 0
            area_w, area_h = self.winfo_screenwidth(), self.winfo_screenheight()
        try:
            width, height = (int(v) for v in self.geometry().split("+")[0].split("x"))
        except Exception:
            width, height = MIN_WIDTH, MIN_HEIGHT
        x = area_x + max(0, (area_w - width) // 2)
        y = area_y + max(0, (area_h - height) // 2)
        self.geometry(f"+{x}+{y}")

    def _minimize_window(self) -> None:
        """Сворачивает окно: в трей, если он есть, иначе в панель задач.

        ``iconify()`` у окна с ``overrideredirect`` падает с TclError
        («override-redirect flag is set»), поэтому просим об этом Windows
        напрямую: сворачивание и восстановление работают как у обычного
        окна, геометрия сохраняется.
        """
        if self._tray is not None:
            self._hide_to_tray()
            return
        hwnd = _window_hwnd(self)
        if hwnd:
            try:
                import ctypes
                ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
                return
            except Exception:
                pass
        try:
            self.iconify()
        except tk.TclError:
            pass

    # =============================================================== ТРЕЙ
    def _tray_labels(self) -> dict:
        """Подписи меню трея на текущем языке."""
        return {"open": i18n.t("tray.open"), "clean": i18n.t("tray.clean"),
                "hide": i18n.t("tray.hide"), "quit": i18n.t("tray.quit")}

    def _tray_tooltip(self) -> str:
        """Подсказка иконки: свободное место на системном диске.

        Это единственное число, за которым пользователь идёт в трей, поэтому
        оно обновляется при каждом показе окна и после очистки.
        """
        try:
            drive = os.environ.get("SystemDrive", "C:") + os.sep
            usage = shutil.disk_usage(drive)
            return i18n.t("tray.tip", core.format_bytes(usage.free))
        except Exception:
            return "Swept"

    def _start_tray(self) -> None:
        """Создаёт иконку в трее. Недоступность трея — не ошибка."""
        if self._tray is not None or not tray_mod.available():
            return
        icon = _resource_path("app.ico") or ""
        self._tray = tray_mod.TrayIcon(
            tooltip=self._tray_tooltip(), icon_path=icon,
            labels=self._tray_labels(), on_action=self._on_tray_action)
        if not self._tray.start():
            self._tray = None
            self._append_log(i18n.t("tray.unavailable"))

    def _refresh_tray_labels(self) -> None:
        """Обновляет подписи меню и подсказку (после смены языка и очистки)."""
        if self._tray is None:
            return
        self._tray.set_labels(self._tray_labels())
        self._tray.set_tooltip(self._tray_tooltip())

    def _on_tray_action(self, action: str) -> None:
        """Событие трея приходит из его потока — только в очередь.

        Трогать Tk из чужого потока нельзя, поэтому обработка всегда
        происходит в главном потоке через _poll_queue.
        """
        self.msg_queue.put(("tray_action", action))

    def _handle_tray_action(self, action: str) -> None:
        """Реакция на пункт меню трея."""
        if action == "open":
            self._show_from_tray()
        elif action == "clean":
            self._tray_quick_clean()
        elif action == "hide":
            self._hide_to_tray()
        elif action == "quit":
            self._on_close()

    def _show_from_tray(self) -> None:
        """Возвращает окно из трея на передний план."""
        hwnd = _window_hwnd(self)
        if hwnd:
            try:
                ctypes.windll.user32.ShowWindow(hwnd, 9)      # SW_RESTORE
                ctypes.windll.user32.SetForegroundWindow(hwnd)
                return
            except Exception:
                pass
        try:
            self.deiconify()
            self.lift()
        except Exception:
            pass

    def _hide_to_tray(self) -> None:
        """Прячет окно в трей и один раз объясняет, куда оно делось."""
        if self._tray is None:
            return
        hwnd = _window_hwnd(self)
        if hwnd:
            try:
                ctypes.windll.user32.ShowWindow(hwnd, 0)      # SW_HIDE
            except Exception:
                return
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self._tray.notify(i18n.t("tray.hint_title"),
                              i18n.t("tray.hint_text"))

    def _tray_quick_clean(self) -> None:
        """Быстрая очистка из трея: %TEMP% и Корзина, с подтверждением.

        Именно эти две категории — то, что не жалко и что чаще всего занимает
        место. Полный набор категорий остаётся на вкладке очистки: из меню
        трея не должно запускаться что-то, чего пользователь не выбирал.
        """
        self._show_from_tray()
        if self.running:
            return
        if not messagebox.askyesno(i18n.t("tray.clean_confirm_title"),
                                   i18n.t("tray.clean_confirm_text")):
            return
        self._set_running(True)
        self.status_label.configure(text=i18n.t("tray.clean"))
        threading.Thread(target=self._tray_clean_worker, daemon=True).start()

    def _tray_clean_worker(self) -> None:
        """Фоновая быстрая очистка (без диалогов, только очередь сообщений)."""
        def log(text):
            self._queue_log(text)
        try:
            keys = ["temp_user", "recycle"]
            results = core.scan_categories(keys, on_log=log)
            summary = core.clean_categories(results, dry_run=False, on_log=log)
            self.msg_queue.put(("tray_cleaned",
                                core.format_bytes(summary.get("freed", 0))))
        except Exception as exc:
            self.msg_queue.put(("tray_cleaned", i18n.t("log.error_text", exc)))


    def _toggle_maximize(self) -> None:
        if self._maximized:
            self._restore_window()
        else:
            self._maximize_window()

    def _maximize_window(self) -> None:
        """Разворачивает окно на рабочую область (без панели задач)."""
        if self._maximized:
            return
        self._restore_geom = (self.winfo_x(), self.winfo_y(),
                              self.winfo_width(), self.winfo_height())
        area = _work_area()
        if area:
            x, y, width, height = area
        else:
            x = y = 0
            width, height = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{width}x{height}+{x}+{y}")
        self._maximized = True
        self._sync_max_button()

    def _restore_window(self) -> None:
        """Возвращает окно к размеру и месту до разворота."""
        if not self._maximized:
            return
        self._maximized = False
        if self._restore_geom:
            x, y, width, height = self._restore_geom
            self.geometry(f"{width}x{height}+{x}+{y}")
        self._sync_max_button()

    def _sync_max_button(self) -> None:
        """Перерисовывает значок кнопки: «развернуть» или «восстановить»."""
        if self._max_btn is None:
            return
        try:
            self._max_btn.configure(text="❐" if self._maximized else "□")
        except Exception:
            pass

    # ============================================================== ШАПКА
    def _build_header(self):
        """Своя шапка окна: знак, название, язык и кнопки управления.

        Системного заголовка у окна нет (``_setup_frameless``), поэтому
        шапка — единственное место, где видно название программы и где окно
        можно перетащить. Кнопки справа повторяют поведение обычного окна.
        """
        header = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=0,
                              height=52)
        header.pack(fill="x")
        header.pack_propagate(False)
        self._bind_header_drag(header)

        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left", padx=(14, 0), pady=11)
        self._bind_header_drag(left)

        mark = tk.Canvas(left, width=26, height=26, bg=COLOR_CARD,
                         highlightthickness=0)
        mark.pack(side="left", padx=(0, 10))
        # Знак бренда: «S» мятного цвета в фиолетовом орбитальном кольце —
        # ровно то, что на иконке программы.
        mark.create_oval(1, 1, 25, 25, outline=COLOR_VIOLET, width=2)
        mark.create_text(13, 13, text="S", fill=COLOR_MINT,
                         font=("Segoe UI", 15, "bold"))
        self._bind_header_drag(mark)

        name = ctk.CTkLabel(left, text=i18n.t("app.name"),
                            font=ctk.CTkFont(size=15, weight="bold"),
                            text_color=COLOR_TEXT)
        name.pack(side="left")
        self._bind_header_drag(name)

        version = ctk.CTkLabel(left, text=i18n.t("app.version"),
                               font=ctk.CTkFont(size=10, weight="bold"),
                               text_color=COLOR_MINT, fg_color=COLOR_CARD_2,
                               corner_radius=8, width=52, height=20)
        version.pack(side="left", padx=(10, 0))
        self._bind_header_drag(version)

        # Проверка обновлений. Это единственное место, где программа ходит
        # в сеть не по своей инициативе, а по нажатию: до клика запроса нет
        # вовсе. Поэтому плашка выглядит как кнопка, а не как уведомление.
        self.update_chip = ctk.CTkLabel(left, text=i18n.t("update.chip"),
                                        font=ctk.CTkFont(size=10, weight="bold"),
                                        text_color=COLOR_MUTED,
                                        fg_color=COLOR_CARD_2,
                                        corner_radius=8, width=104, height=20)
        self.update_chip.pack(side="left", padx=(6, 0))
        self.update_chip.bind("<Button-1>", lambda _e: self._on_update_chip())
        self._sync_update_chip()

        # Ручной бэкап — отдельная кнопка, а не побочный эффект очистки.
        # Нажатие создаёт/обновляет ОДНУ папку с настройками, правилами и
        # реестром; автоматические копии при каждом запуске не плодятся.
        self.backup_btn = ctk.CTkButton(
            left, text=i18n.t("btn.backup"), width=88, height=20,
            corner_radius=8, font=ctk.CTkFont(size=10, weight="bold"),
            command=self.on_backup)
        self.backup_btn.pack(side="left", padx=(6, 0))

        # Браузеры: приватное окно и режим «только кэш». Меню, а не две
        # кнопки — в шапке каждая лишняя кнопка отнимает место у названия.
        self.browser_btn = ctk.CTkButton(
            left, text=i18n.t("browser.menu"), width=104, height=20,
            corner_radius=8, font=ctk.CTkFont(size=10, weight="bold"),
            command=self._open_browser_menu)
        self.browser_btn.pack(side="left", padx=(6, 0))

        # Кнопки окна — у самого правого края, как в обычном окне Windows.
        close_btn = self._window_button(header, "✕", self._on_close,
                                        hover=COLOR_RED, text_color=COLOR_TEXT)
        close_btn.pack(side="right", padx=(0, 10), pady=11)
        self._max_btn = self._window_button(header, "□", self._toggle_maximize)
        self._max_btn.pack(side="right", padx=(0, 2), pady=11)
        self._window_button(header, "—", self._minimize_window).pack(
            side="right", padx=(0, 2), pady=11)
        self._sync_max_button()

        self.admin_label = ctk.CTkLabel(header, text="",
                                        font=ctk.CTkFont(size=10, weight="bold"),
                                        fg_color=COLOR_CARD_2, corner_radius=8,
                                        width=86, height=22)
        self.admin_label.pack(side="right", padx=(0, 14))
        # Без прав эта плашка — кнопка перезапуска с повышением: молча
        # работать «наполовину» хуже, чем одним кликом получить права.
        self.admin_label.bind("<Button-1>", lambda _e: self._on_admin_chip())
        self._refresh_admin_label()

        # Язык интерфейса переехал в окно настроек: в шапке он дублировал то,
        # что и так есть за шестерёнкой, и занимал место в единственной строке,
        # где помещаются только название, версия и кнопки окна.
        self._window_button(header, "⚙", self._open_settings).pack(
            side="right", padx=(0, 8), pady=11)

        # Тонкая линия под шапкой: ею окно отделено от содержимого — иначе
        # шапка и фон сливаются в одно тёмное поле.
        ctk.CTkFrame(self, fg_color=COLOR_LINE, height=1,
                     corner_radius=0).pack(fill="x")

    def _window_button(self, parent, glyph: str, command,
                       hover: str = COLOR_CARD_2,
                       text_color: str = COLOR_MUTED):
        """Кнопка управления окном в шапке (свернуть/развернуть/закрыть)."""
        return ctk.CTkButton(
            parent, text=glyph, width=40, height=30, corner_radius=8,
            fg_color="transparent", hover_color=hover,
            text_color=text_color,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=command)

    def _refresh_admin_label(self):
        """Показывает права администратора на текущем языке (если уже известны)."""
        if self.admin_label is None:
            return
        if self._admin_ok is None:
            self.admin_label.configure(text="")
        elif self._admin_ok:
            self.admin_label.configure(text=i18n.t("admin.chip_yes"),
                                       text_color=COLOR_GREEN)
        else:
            self.admin_label.configure(text=i18n.t("admin.chip_no"),
                                       text_color=COLOR_RED)

    # ------------------------------------------------------------- настройки
    def _open_settings(self):
        """Открывает окно настроек; второе такое окно не создаётся."""
        existing = getattr(self, "_settings_dialog", None)
        try:
            if existing is not None and existing.winfo_exists():
                existing.focus_force()
                return
        except Exception:
            pass
        self._settings_dialog = SettingsDialog(self)

    def _load_scan_only(self) -> bool:
        """Включён ли режим «только сканирование» — помнится между запусками."""
        try:
            return settings.get_settings().get("ScanOnly", "0").strip() == "1"
        except Exception:
            return False

    def _save_scan_only(self) -> None:
        """Запоминает режим «только сканирование» (реестр или settings.json)."""
        try:
            settings.get_settings().set(
                "ScanOnly", "1" if self.scan_only_var.get() else "0")
        except Exception:
            pass

    # ------------------------------------------------- проверка обновлений
    def _sync_update_chip(self):
        """
        Приводит плашку обновлений к текущему состоянию.

        Вызывается после каждой перерисовки шапки: при смене языка виджеты
        создаются заново, а результат уже выполненной проверки должен
        остаться на месте.
        """
        if self.update_chip is None:
            return
        state = self._update_state
        if state == "checking":
            text, color = i18n.t("update.checking"), COLOR_MUTED
        elif state == "update":
            text = i18n.t("update.available",
                          "v" + (self._update_latest or ""))
            color = COLOR_MINT
        elif state == "current":
            text, color = i18n.t("update.current"), COLOR_MUTED
        elif state == "error":
            text, color = i18n.t("update.error"), COLOR_RED
        else:
            text, color = i18n.t("update.chip"), COLOR_MUTED
        try:
            self.update_chip.configure(text=text, text_color=color)
        except Exception:
            pass

    def _on_update_chip(self):
        """
        Клик по плашке: проверить обновления и показать результат.

        Плашка только сообщает, что вышла новая версия. Она ничего не
        скачивает, не открывает и не устанавливает — одно нажатие в шапке
        не должно приводить к загрузке чего-либо. Страница релизов живёт
        в настройках, где её открывают осознанно.
        """
        if self._update_state == "checking":
            return
        self._update_state = "checking"
        self._update_latest = ""
        self._sync_update_chip()
        self._log(i18n.t("update.log_check"))
        threading.Thread(target=self._update_worker, daemon=True).start()

    def _update_worker(self):
        """Фоновый поток: один запрос к GitHub, результат — в очередь."""
        try:
            payload = updater.check()
        except Exception as exc:  # pragma: no cover - защита от неожиданностей
            payload = {"status": updater.STATUS_ERROR, "latest": "",
                       "current": updater.current_version_text(),
                       "url": updater.RELEASES_URL, "name": "",
                       "error": repr(exc)}
        self.msg_queue.put(("update_result", payload))

    def _on_update_result(self, payload: dict):
        """Обрабатывает ответ проверки обновлений (в UI-потоке)."""
        status = payload.get("status")
        if status == updater.STATUS_UPDATE:
            self._update_state = "update"
            self._update_latest = payload.get("latest") or ""
            self._sync_update_chip()
            self._log(i18n.t("update.log_available", self._update_latest))
        elif status == updater.STATUS_CURRENT:
            self._update_state = "current"
            self._update_latest = ""
            self._sync_update_chip()
            self._log(i18n.t("update.log_current",
                             payload.get("current") or ""))
        else:
            self._update_state = "error"
            self._update_latest = ""
            self._sync_update_chip()
            self._log(i18n.t("update.log_error",
                             payload.get("error") or "?"))

    @staticmethod
    def _open_url(url: str):
        """
        Открывает ссылку в браузере по умолчанию (через оболочку Windows).

        Принимаются только http/https. ShellExecuteW умеет запускать файлы
        и обработчики протоколов, поэтому строка, пришедшая извне (например,
        из ответа GitHub), не должна попадать сюда без проверки схемы.
        """
        if not url or not str(url).strip().lower().startswith(("http://", "https://")):
            return
        try:
            ctypes.windll.shell32.ShellExecuteW(
                None, "open", str(url).strip(), None, None, 1)
        except Exception:
            pass

    def _apply_language(self, code: str):
        """
        Переключает язык: сохраняет состояние, перерисовывает окно
        и восстанавливает данные (галочки, журнал, результаты поиска).
        """
        if code == i18n.get_language() or self.running:
            return
        state = self._capture_ui_state()
        i18n.set_language(code)
        _save_language(code)
        self._rebuild_ui(state)

    def _capture_ui_state(self) -> dict:
        """Снимок состояния интерфейса перед перерисовкой."""
        state = {
            "vars": {key: var.get() for key, var in self.vars.items()},
            "app_vars": {key: var.get() for key, var in self.app_vars.items()},
            "opt_vars": {key: var.get() for key, var in self.opt_vars.items()},
            "scan_only": self.scan_only_var.get(),
            "rules_visible": bool(getattr(self, "rules_visible", False)),
            "tab_index": self._tab_index,
            "module_open": self._current_module is not None,
            "results": list(self.installer_results),
            "selected_row": self.selected_row,
            "total_freed": self.total_freed,
            "total_text": self._total_text,
            "installer": self.installer_available,
            "query": "",
            "pkg_text": "",
            "log": self._log_text(),
        }
        try:
            state["query"] = self.search_entry.get()
            state["pkg_text"] = self.pkg_entry.get()
        except Exception:
            pass
        return state

    def _rebuild_ui(self, state: dict):
        """Удаляет все виджеты и строит интерфейс заново на новом языке."""
        # Какие панели пользователь уже открывал — их и восстановим, чтобы
        # после смены языка не пришлось открывать модуль заново.
        built_before = [k for k in range(len(self._module_frames))
                        if self._module_built(k)]
        for child in self.winfo_children():
            child.destroy()

        self.vars = {}
        self.app_vars = {}
        self.apps_rows = {}
        self.apps_catalog = None
        self.apps_show_missing = None
        self.apps_source_label = None
        self.apps_total_label = None
        self.apps_progress = None
        self.import_package_btn = None
        self.scan_package_btn = None
        self.browser_opt = {}
        self._browser_opt_frames = {}
        self._browser_opt_rows = {}
        self._group_cards = {}
        self._group_buttons = {}
        self._group_expanded = {}
        self._section_bodies = {}
        self._section_buttons = {}
        self._section_counts = {}
        self._lib_blocks = {}
        self._lib_render_gen = {}
        self._lib_limits = {}
        self._apps_render_gen = 0
        self._apps_limit = LIB_ROWS_PER_PAGE
        self._apps_filter_token = 0
        self._render_queue = deque()
        self._render_scheduled = False
        self._catalog_loading = False
        self._catalog_waiters = []
        self._catalog_pending_refresh = False
        self.opt_vars = {}
        self._info_widgets = {}
        self.pkg_rows = []
        self.pkg_cells = []
        self.pkg_header = None
        # Кнопка разворота пересоздаётся вместе с шапкой.
        self._max_btn = None
        self.opt_os_label = None
        self.opt_live = None
        self.opt_rows = {}
        self._opt_live_visible = False
        # Виджеты блока WinSxS пересоздаются вместе с модулем WinSxS.
        self.winsxs_state = None
        self.winsxs_detail = None
        self.winsxs_check_btn = None
        self.winsxs_clean_btn = None
        self.winsxs_progress = None
        self._rail = {}
        self.feed_labels = []
        self._feed_scheduled = False
        self._core_scheduled = False
        # Панель журнала пересоздаётся вместе с модулем; накопленные строки
        # остаются в _log_backlog и вставятся при её сборке.
        self.log_box = None
        # Список крупнейших категорий пересоздаётся вместе с модулем очистки.
        self.top_box = None
        self.top_rows = []
        self.top_empty = None
        self.top_header = None
        self.top_summary = None
        # Панель правил спрятана по умолчанию: открывается кнопкой внизу.
        self.rules_frame = None
        self.rules_toggle = None
        self.rules_visible = False
        self.clean_columns = None
        self.clean_strip = None

        self.title(i18n.t("app.title"))
        self._build_shell()

        # Панели строятся лениво, поэтому перед восстановлением состояния
        # собираем те модули, чьи виджеты сейчас понадобятся: уже открывавшиеся
        # и те, чьё состояние нужно вернуть (список, выбор, галочки).
        for index in built_before:
            self._ensure_module(index)
        if state["vars"] or state["total_text"]:
            self._ensure_module(module_index("clean"))
        if state["query"] or state["pkg_text"] or state["results"]:
            self._ensure_module(module_index("install"))
        if state["opt_vars"]:
            self._ensure_module(module_index("optimize"))
        if state["app_vars"]:
            # Галочки winapp2-приложений теперь живут в колонке «Очистки».
            self._ensure_module(module_index("clean"))

        # Восстанавливаем состояние.
        for key, value in state["vars"].items():
            if key in self.vars:
                self.vars[key].set(value)
        for key, value in state["app_vars"].items():
            if key in self.app_vars:
                self.app_vars[key].set(value)
        for key, value in state["opt_vars"].items():
            if key in self.opt_vars:
                self.opt_vars[key].set(value)
        self.scan_only_var.set(state["scan_only"])
        self.rules_visible = bool(state.get("rules_visible"))
        self.total_freed = state["total_freed"]
        self._total_text = state["total_text"]
        self._apply_total_text()

        # Журнал переносим в накопитель: он вставится при первом открытии
        # панели (или сразу, если панель уже построена ниже).
        if state["log"]:
            self._log_backlog = state["log"].splitlines()

        if state["query"]:
            self.search_entry.insert(0, state["query"])
        if state["results"]:
            self._show_installer_results(state["results"])
            if state["selected_row"] is not None:
                self.select_package(state["selected_row"])
        if state["pkg_text"]:
            self.pkg_entry.delete(0, "end")
            self.pkg_entry.insert(0, state["pkg_text"])

        # Возвращаемся к тому же модулю (или остаёмся на орбите).
        try:
            index = int(state.get("tab_index") or 0)
            if not (0 <= index < len(self._module_frames)):
                index = 0
            self._tab_index = index
            if state.get("module_open"):
                self._select_module(index)
            else:
                self._show_orbit()
        except Exception:
            pass

        self._apply_installer_buttons(self.running)
        self._set_running(self.running)

    # ============================================================== ОБОЛОЧКА
    def _build_shell(self):
        """Каркас Orbit: шапка, два рельса с орбитой между ними, нижняя лента."""
        self._build_header()
        self._build_body()
        self._build_ribbon()
        self._show_orbit()
        self.bind("<Escape>", lambda _e: self._show_orbit())
        self._refresh_telemetry()
        self._render_top_categories()
        # Подписи трея живут вне интерфейса: при смене языка каркас
        # пересобирается, а иконка остаётся — её меню нужно обновить здесь.
        self._refresh_tray_labels()

    def _build_body(self):
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=14, pady=(12, 0))
        self.body_frame = body
        body.grid_columnconfigure(0, weight=0, minsize=RAIL_LEFT)
        body.grid_columnconfigure(1, weight=1)
        body.grid_columnconfigure(2, weight=0, minsize=RAIL_RIGHT)
        body.grid_rowconfigure(0, weight=1)
        self._build_left_rail(body)
        self._build_stage(body)
        self._build_right_rail(body)

    # ------------------------------------------------------------ левый рельс
    def _build_left_rail(self, parent):
        rail = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=14,
                            width=RAIL_LEFT)
        rail.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        rail.grid_propagate(False)

        ctk.CTkLabel(rail, text=i18n.t("rail.system").upper(),
                     font=ctk.CTkFont(size=10, weight="bold"),
                     text_color=COLOR_MUTED).pack(anchor="w", padx=16, pady=(14, 12))

        self._rail["disk"] = self._rail_stat(rail, i18n.t("rail.disk"))
        self._rail["temp"] = self._rail_stat(rail, i18n.t("rail.temp"))
        self._rail["bin"] = self._rail_stat(rail, i18n.t("rail.bin"))

        ctk.CTkFrame(rail, fg_color=COLOR_LINE, height=1).pack(
            fill="x", padx=16, pady=(6, 10))

        self._rail["categories"] = self._rail_micro(rail, i18n.t("rail.categories"), "0")
        self._rail["files"] = self._rail_micro(rail, i18n.t("rail.files"), "0")
        self._rail["restore"] = self._rail_micro(rail, i18n.t("rail.restore"), "—")

        bottom = ctk.CTkFrame(rail, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=16, pady=14)
        ctk.CTkLabel(bottom, text=i18n.t("rail.total").upper(),
                     font=ctk.CTkFont(size=10, weight="bold"),
                     text_color=COLOR_MUTED).pack(anchor="w")
        self._rail["total"] = ctk.CTkLabel(
            bottom, text=core.format_bytes(0),
            font=ctk.CTkFont(size=22, weight="bold"), text_color=COLOR_MINT)
        self._rail["total"].pack(anchor="w", pady=(2, 0))

    def _rail_stat(self, parent, title):
        """Строка телеметрии: подпись, значение и тонкая полоса."""
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(fill="x", padx=16, pady=(0, 12))
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x")
        ctk.CTkLabel(row, text=title, font=ctk.CTkFont(size=11),
                     text_color=COLOR_MUTED).pack(side="left")
        value = ctk.CTkLabel(row, text="—", font=ctk.CTkFont(size=11, weight="bold"),
                             text_color=COLOR_TEXT)
        value.pack(side="right")
        bar = ctk.CTkProgressBar(box, height=4, corner_radius=2,
                                 fg_color=COLOR_CARD_2, progress_color=COLOR_MINT)
        bar.set(0)
        bar.pack(fill="x", pady=(6, 0))
        return {"value": value, "bar": bar}

    def _rail_micro(self, parent, title, value):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=2)
        ctk.CTkLabel(row, text=title, font=ctk.CTkFont(size=11),
                     text_color=COLOR_MUTED).pack(side="left")
        val = ctk.CTkLabel(row, text=value, font=ctk.CTkFont(size=11, weight="bold"),
                           text_color=COLOR_TEXT)
        val.pack(side="right")
        return val

    def _refresh_telemetry(self):
        """Обновляет левый рельс по данным последнего сканирования."""
        rail = getattr(self, "_rail", None)
        if not rail:
            return
        try:
            drive = os.environ.get("SystemDrive", "C:") + "\\"
            usage = shutil.disk_usage(drive)
            share = usage.used / usage.total if usage.total else 0.0
            rail["disk"]["value"].configure(text="{}%".format(int(round(share * 100))))
            self._tween_bar(rail["disk"]["bar"], share)
        except Exception:
            pass

        # Плитки «Temp» и «Корзина» теперь считаются по категориям библиотеки:
        # встроенных категорий в списке больше нет.
        temp_size = self._library_size("temporary files")
        bin_size = self._library_size("recycle bin")
        files = sum(int((r or {}).get("total_count", 0))
                    for r in self.scan_results.values())

        for name, size in (("temp", temp_size), ("bin", bin_size)):
            if size:
                rail[name]["value"].configure(text=core.format_bytes(size))
                self._tween_bar(rail[name]["bar"], min(1.0, size / float(1024 ** 3)))
            else:
                rail[name]["value"].configure(text=core.format_bytes(0))
                self._tween_bar(rail[name]["bar"], 0)

        count = self._library_count()
        rail["categories"].configure(text=str(count) if count else "—")
        rail["files"].configure(text="{:,}".format(files).replace(",", " "))
        rail["total"].configure(text=core.format_bytes(self.total_freed))

    # ------------------------------------------------------------- правый рельс
    def _build_right_rail(self, parent):
        rail = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=14,
                            width=RAIL_RIGHT)
        self.right_rail = rail
        rail.grid(row=0, column=2, sticky="nsew", padx=(10, 0))
        rail.grid_propagate(False)

        head = ctk.CTkFrame(rail, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(14, 10))
        ctk.CTkLabel(head, text=i18n.t("feed.title").upper(),
                     font=ctk.CTkFont(size=10, weight="bold"),
                     text_color=COLOR_MUTED).pack(side="left")
        self.feed_count = ctk.CTkLabel(head, text="0",
                                       font=ctk.CTkFont(size=10, weight="bold"),
                                       text_color=COLOR_MINT)
        self.feed_count.pack(side="right")

        self.feed_box = ctk.CTkFrame(rail, fg_color="transparent")
        self.feed_box.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.feed_labels = []
        for _ in range(7):
            lbl = ctk.CTkLabel(self.feed_box, text="", anchor="w", justify="left",
                               font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
                               wraplength=RAIL_RIGHT - 44)
            lbl.pack(fill="x", pady=2)
            self.feed_labels.append(lbl)
        self._render_feed()

    def _set_right_rail_visible(self, visible: bool) -> None:
        """Правая лента нужна не везде: в «Очистке» она только шумит.

        Вместе с виджетом убираем и зарезервированную колонку сетки — иначе
        пустое место оставалось бы и категории не получали свободную ширину.
        """
        rail = getattr(self, "right_rail", None)
        body = getattr(self, "body_frame", None)
        if rail is None or body is None:
            return
        if visible:
            if not rail.winfo_manager():
                rail.grid()
            body.grid_columnconfigure(2, weight=0, minsize=RAIL_RIGHT)
        else:
            rail.grid_remove()
            body.grid_columnconfigure(2, weight=0, minsize=0)

    def _push_feed(self, line: str):
        """Кладёт строку в короткую ленту правого рельса (с ограничением частоты)."""
        if not line:
            return
        self._feed_lines.appendleft(line)
        if self._feed_scheduled:
            return
        self._feed_scheduled = True
        # Пакет строк приходит тысячами — перерисовываем ленту не чаще 8 раз/с.
        self.after(120, self._flush_feed)

    def _flush_feed(self):
        self._feed_scheduled = False
        self._render_feed()

    def _render_feed(self):
        labels = getattr(self, "feed_labels", None)
        if not labels:
            return
        lines = list(self._feed_lines)
        for i, lbl in enumerate(labels):
            text = lines[i] if i < len(lines) else ""
            lbl.configure(text=text, text_color=COLOR_TEXT if i == 0 else COLOR_MUTED)
        try:
            self.feed_count.configure(text=str(len(lines)))
        except Exception:
            pass

    # ------------------------------------------------------------------ сцена
    def _build_stage(self, parent):
        self.stage = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=14)
        self.stage.grid(row=0, column=1, sticky="nsew")
        self.stage.grid_rowconfigure(0, weight=1)
        self.stage.grid_columnconfigure(0, weight=1)

        self.orbit_view = ctk.CTkFrame(self.stage, fg_color="transparent")
        self.orbit_view.grid(row=0, column=0, sticky="nsew")
        self.orbit_canvas = tk.Canvas(self.orbit_view, bg=COLOR_CARD,
                                      highlightthickness=0, bd=0)
        self.orbit_canvas.pack(fill="both", expand=True)
        # Перерисовку при изменении размера пропускаем через тот же
        # планировщик: при перетаскивании края окна события идут потоком,
        # и рисовать на каждое — лишняя работа.
        self.orbit_canvas.bind("<Configure>", lambda _e: self._schedule_core_redraw())
        self.orbit_canvas.bind("<Button-1>", self._on_orbit_click)
        # Подсветка узла под курсором (плавная, через тот же планировщик).
        self.orbit_canvas.bind("<Motion>", self._on_orbit_motion)
        self.orbit_canvas.bind("<Leave>", lambda _e: self._set_hover_node(None))

        self.module_host = ctk.CTkFrame(self.stage, fg_color="transparent")
        self.module_host.grid(row=0, column=0, sticky="nsew")
        self.module_host.grid_rowconfigure(0, weight=1)
        self.module_host.grid_columnconfigure(0, weight=1)

        # Панели модулей строятся лениво: при старте создаётся только журнал
        # (в него пишется первая же строка про права). Остальные панели
        # собираются при первом открытии — это ~1 секунда экономии на запуске.
        # Список собирается ПО КЛЮЧАМ, а не по порядку: иначе вставка нового
        # модуля в середину MODULE_KEYS молча сдвинула бы все панели.
        builders = {
            "clean": self._build_clean_tab,
            "install": self._build_install_tab,
            "optimize": self._build_optimize_tab,
            "schedule": self._build_schedule_tab,
            "log": self._build_log_tab,
            "winsxs": self._build_winsxs_tab,
        }
        self._module_builders = [builders[key] for key in MODULE_KEYS]
        self._module_frames = [None] * len(self._module_builders)
        self.module_host.grid_remove()

    def _ensure_module(self, index: int):
        """Строит панель модуля при первом обращении и возвращает её."""
        if not (0 <= index < len(self._module_builders)):
            return None
        frame = self._module_frames[index]
        if frame is not None:
            return frame
        frame = ctk.CTkFrame(self.module_host, fg_color="transparent")
        frame.grid(row=0, column=0, sticky="nsew")
        # Ссылку сохраняем до вызова строителя: он может обратиться к модулю
        # повторно (например, _build_winsxs_block перерисовывает отчёт).
        self._module_frames[index] = frame
        self._module_builders[index](frame)
        frame.grid_remove()
        return frame

    def _module_built(self, index: int) -> bool:
        """True, если панель модуля уже построена (панели создаются лениво)."""
        return (0 <= index < len(self._module_frames)
                and self._module_frames[index] is not None)

    # ------------------------------------------------------------- навигация
    def _select_module(self, index: int):
        """Открывает панель модуля вместо орбиты."""
        if not (0 <= index < len(self._module_frames)):
            return
        self._current_module = index
        self._tab_index = index
        # Панель собирается здесь же, при первом открытии.
        self._ensure_module(index)
        self.orbit_view.grid_remove()
        self.module_host.grid()
        # На вкладке очистки правая лента событий дублирует журнал и теснит
        # списки. На остальных модулях она остаётся на месте.
        self._set_right_rail_visible(MODULE_KEYS[index] != "clean")
        for k, frame in enumerate(self._module_frames):
            if frame is None:
                continue
            if k == index:
                frame.grid()
                frame.tkraise()
                self._animate_module_in(frame, index)
            else:
                frame.grid_remove()
        try:
            self.ribbon_back.configure(state="normal")
        except Exception:
            pass
        self._update_ribbon()
        if MODULE_KEYS[index] in RIBBON_MODULES:
            self.ribbon_actions.pack(side="right", padx=(0, 8), pady=10)
        else:
            self.ribbon_actions.pack_forget()

    def _show_orbit(self):
        """Возвращает сцену к орбите."""
        self._current_module = None
        try:
            self.module_host.grid_remove()
            self.orbit_view.grid()
            self._set_right_rail_visible(True)
            self.ribbon_back.configure(state="disabled")
            self.ribbon_actions.pack_forget()
        except Exception:
            pass
        self._update_ribbon()
        self._draw_orbit()

    def _animate_module_in(self, frame, index):
        """Короткий «въезд» панели снизу при открытии модуля (~110 мс).

        Анимируется только внешний отступ панели в сетке — это дешевле, чем
        пересобирать содержимое. Важно: grid_configure на скрытой панели снова
        её показывает, поэтому кадр прерывается, если модуль уже не текущий.
        """
        if self._closing:
            return
        try:
            frame.grid_configure(pady=(16, 0))
        except Exception:
            return
        steps = 5
        state = {"i": 0}

        def step():
            if self._closing or self._current_module != index:
                return
            try:
                if not frame.winfo_exists():
                    return
            except Exception:
                return
            state["i"] += 1
            frac = state["i"] / float(steps)
            offset = int(round(16 * (1 - frac)))
            try:
                frame.grid_configure(pady=(offset, 0))
            except Exception:
                return
            if state["i"] < steps:
                try:
                    self.after(22, step)
                except Exception:
                    pass

        self.after(22, step)

    def _update_ribbon(self):
        if self._current_module is None:
            self.ribbon_title.configure(text=i18n.t("app.name"))
            self.ribbon_sub.configure(text=i18n.t("orbit.pick"))
            return
        key = MODULE_KEYS[self._current_module]
        self.ribbon_title.configure(text=i18n.t("mod." + key))
        self.ribbon_sub.configure(text=i18n.t("mod." + key + ".sub"))

    # ---------------------------------------------------------------- орбита
    def _core_state(self):
        """Что показать в центре: подпись, значение, пояснение, подсказка."""
        files = sum(int((r or {}).get("total_count", 0))
                    for r in self.scan_results.values())
        size = sum(int((r or {}).get("total_size", 0))
                   for r in self.scan_results.values())
        if getattr(self, "running", False):
            return (i18n.t("orbit.busy"), "…", i18n.t("orbit.busy_sub"), "")
        if size > 0:
            return (i18n.t("orbit.reclaim"), core.format_bytes(size),
                    i18n.t("orbit.found").format(len(self.scan_results), files),
                    i18n.t("orbit.ready"))
        if self.scan_results:
            return (i18n.t("orbit.freed"), core.format_bytes(0),
                    i18n.t("orbit.done"), "")
        return (i18n.t("orbit.reclaim"), core.format_bytes(0),
                "", i18n.t("orbit.idle"))

    def _draw_orbit(self):
        canvas = getattr(self, "orbit_canvas", None)
        if canvas is None:
            return
        try:
            canvas.delete("all")
        except Exception:
            return
        self._node_hits = []
        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width < 120 or height < 120:
            return

        cx, cy = width / 2.0, height / 2.0
        radius = min(width, height) * 0.315
        node_r = max(24.0, min(34.0, radius * 0.30))

        canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius,
                           outline=COLOR_LINE, width=1)
        canvas.create_oval(cx - radius + 18, cy - radius + 18,
                           cx + radius - 18, cy + radius - 18,
                           outline=COLOR_CARD_2, width=1, dash=(3, 7))

        core_r = radius * 0.56
        canvas.create_oval(cx - core_r, cy - core_r, cx + core_r, cy + core_r,
                           fill=COLOR_CARD_2, outline=COLOR_LINE)

        if self._orbit_progress > 0.002:
            canvas.create_arc(cx - core_r - 6, cy - core_r - 6,
                              cx + core_r + 6, cy + core_r + 6,
                              start=90, extent=-359.9 * self._orbit_progress,
                              style="arc", outline=COLOR_MINT, width=3)

        label, value, sub, hint = self._core_state()
        canvas.create_text(cx, cy - core_r * 0.48, text=label.upper(),
                           fill=COLOR_MUTED, font=("Segoe UI", 8))
        canvas.create_text(cx, cy + 1, text=value, fill=COLOR_TEXT,
                           font=("Segoe UI", max(15, int(core_r * 0.36)), "bold"))
        canvas.create_text(cx, cy + core_r * 0.45, text=sub, fill=COLOR_MUTED,
                           font=("Segoe UI", 9), width=core_r * 1.7,
                           justify="center")
        if hint:
            canvas.create_text(cx, cy + core_r * 0.78, text=hint.upper(),
                               fill=COLOR_MINT, font=("Segoe UI", 7))

        for i, key in enumerate(MODULE_KEYS):
            # Шаг считается от числа модулей: при добавлении узла орбита
            # остаётся ровной, а не с наезжающими друг на друга иконками.
            angle = math.radians(-90 + i * (360.0 / len(MODULE_KEYS)))
            x = cx + radius * math.cos(angle)
            y = cy + radius * math.sin(angle)
            selected = (i == self._current_module)
            hovered = (i == self._hover_node)
            # Лёгкое «раздувание» узла под курсором — живой отклик без лишних
            # кадров (перерисовка идёт через планировщик).
            r = node_r * (1.09 if hovered else 1.0)
            if selected:
                fill, outline, width = COLOR_ACCENT, COLOR_ACCENT, 2
            elif hovered:
                fill, outline, width = COLOR_CARD_2, COLOR_MINT, 2
            else:
                fill, outline, width = COLOR_CARD, COLOR_LINE, 1
            canvas.create_oval(x - r, y - r, x + r, y + r,
                               fill=fill, outline=outline, width=width)
            icon_color = (COLOR_BG if selected
                          else (COLOR_MINT if hovered else COLOR_MUTED))
            self._draw_node_icon(canvas, key, x, y, icon_color)
            label_color = COLOR_MINT if (selected or hovered) else COLOR_MUTED
            canvas.create_text(x, y + r + 12, text=i18n.t("mod." + key),
                               fill=label_color, font=("Segoe UI", 9))
            # Хит-зона — по базовому радиусу (стабильная, без «залипания»).
            self._node_hits.append((x, y, node_r, i))

    def _draw_node_icon(self, canvas, key: str, x: float, y: float, color: str):
        """Простые векторные иконки узлов — без шрифтовых символов."""
        if key == "clean":
            canvas.create_line(x - 7, y - 5, x + 7, y - 5, fill=color, width=2)
            canvas.create_line(x - 3, y - 8, x + 3, y - 8, fill=color, width=2)
            canvas.create_line(x - 5, y - 4, x - 4, y + 8, fill=color, width=2)
            canvas.create_line(x + 5, y - 4, x + 4, y + 8, fill=color, width=2)
            canvas.create_line(x - 4, y + 8, x + 4, y + 8, fill=color, width=2)
        elif key == "install":
            canvas.create_line(x, y - 9, x, y + 5, fill=color, width=2)
            canvas.create_line(x - 4, y + 1, x, y + 6, fill=color, width=2)
            canvas.create_line(x + 4, y + 1, x, y + 6, fill=color, width=2)
            canvas.create_line(x - 7, y + 9, x + 7, y + 9, fill=color, width=2)
        elif key == "optimize":
            canvas.create_polygon(x + 2, y - 10, x - 6, y + 1, x - 1, y + 1,
                                  x - 2, y + 10, x + 6, y - 2, x + 1, y - 2,
                                  fill=color, outline="")
        elif key == "schedule":
            canvas.create_oval(x - 8, y - 8, x + 8, y + 8, outline=color, width=2)
            canvas.create_line(x, y - 4, x, y, x + 4, y + 2, fill=color, width=2)
        elif key == "log":
            canvas.create_rectangle(x - 6, y - 9, x + 6, y + 9,
                                    outline=color, width=2)
            canvas.create_line(x - 3, y - 4, x + 3, y - 4, fill=color, width=1)
            canvas.create_line(x - 3, y, x + 3, y, fill=color, width=1)
            canvas.create_line(x - 3, y + 4, x + 1, y + 4, fill=color, width=1)
        elif key == "winsxs":
            canvas.create_polygon(x, y - 9, x + 8, y - 4, x, y + 1, x - 8, y - 4,
                                  outline=color, fill="", width=2)
            canvas.create_line(x - 8, y + 1, x, y + 6, x + 8, y + 1,
                               fill=color, width=2)
            canvas.create_line(x - 8, y + 6, x, y + 11, x + 8, y + 6,
                               fill=color, width=2)
        elif key == "apps":
            # Сетка 2×2 — «несколько приложений рядом».
            for dx in (-6, 1):
                for dy in (-7, 0):
                    canvas.create_rectangle(x + dx, y + dy, x + dx + 5, y + dy + 6,
                                            outline=color, width=2)

    def _on_orbit_click(self, event):
        for x, y, radius, index in self._node_hits:
            if (event.x - x) ** 2 + (event.y - y) ** 2 <= (radius + 6) ** 2:
                self._select_module(index)
                return

    def _on_orbit_motion(self, event):
        """Запоминает узел под курсором — он подсвечивается при перерисовке."""
        index = None
        for x, y, radius, i in self._node_hits:
            if (event.x - x) ** 2 + (event.y - y) ** 2 <= (radius + 6) ** 2:
                index = i
                break
        self._set_hover_node(index)

    def _set_hover_node(self, index):
        """Меняет подсвеченный узел и просит перерисовать орбиту."""
        if index == self._hover_node:
            return
        self._hover_node = index
        try:
            self.orbit_canvas.configure(cursor="hand2" if index is not None else "")
        except Exception:
            pass
        self._schedule_core_redraw()

    def _refresh_core(self):
        """Перерисовывает центр сцены по текущему прогрессу."""
        bar = getattr(self, "progress", None)
        if bar is not None:
            try:
                self._orbit_progress = float(bar.get())
            except Exception:
                pass
        self._draw_orbit()

    def _set_progress(self, value: float):
        """Ставит ЦЕЛЬ прогресса; полоса и дуга плавно «догоняют» её.

        Полосы может ещё не быть — модуль очистки строится лениво, а плановая
        очистка идёт и без него; тогда анимируется только дуга орбиты.
        """
        try:
            self._progress_target = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            self._progress_target = 0.0
        if not self._progress_anim_running:
            self._progress_anim_running = True
            self.after(16, self._animate_progress)

    def _animate_progress(self):
        """Один кадр плавного прогресса (экспоненциальное приближение)."""
        if self._closing:
            self._progress_anim_running = False
            return
        diff = self._progress_target - self._progress_shown
        if abs(diff) < 0.002:
            self._progress_shown = self._progress_target
            self._apply_progress_visuals()
            self._progress_anim_running = False
            return
        # Быстро в начале, мягко в конце — без рывков при потоке сообщений
        # о прогрессе (они приходят до 20 раз в секунду).
        self._progress_shown += diff * 0.22
        self._apply_progress_visuals()
        try:
            self.after(16, self._animate_progress)
        except Exception:
            self._progress_anim_running = False

    def _apply_progress_visuals(self):
        """Переносит анимированное значение в полосу и в дугу орбиты."""
        self._orbit_progress = self._progress_shown
        bar = getattr(self, "progress", None)
        if bar is not None:
            try:
                bar.set(self._progress_shown)
            except Exception:
                pass
        apps_bar = getattr(self, "apps_progress", None)
        if apps_bar is not None:
            try:
                apps_bar.set(self._progress_shown)
            except Exception:
                pass
        self._schedule_core_redraw()

    def _tween_bar(self, bar, target, duration: int = 260):
        """Плавно доводит полосу до target (ease-out), без наложения твинов.

        Нужна для полос левого рельса и «крупнейших категорий»: мгновенный
        скачок выглядит дёшево, а плавное заполнение читается как отклик.
        """
        try:
            start = float(bar.get())
        except Exception:
            start = 0.0
        target = max(0.0, min(1.0, float(target)))
        gen = getattr(bar, "_swept_tween", 0) + 1
        bar._swept_tween = gen
        if abs(target - start) < 0.004:
            try:
                bar.set(target)
            except Exception:
                pass
            return
        frames = max(1, int(duration / 16.0))
        state = {"i": 0}

        def step():
            if self._closing or getattr(bar, "_swept_tween", 0) != gen:
                return
            state["i"] += 1
            t = state["i"] / float(frames)
            eased = 1 - (1 - t) ** 3
            try:
                bar.set(start + (target - start) * eased)
            except Exception:
                return
            if state["i"] < frames:
                try:
                    self.after(16, step)
                except Exception:
                    pass

        self.after(16, step)

    def _schedule_core_redraw(self):
        """Перерисовывает центр не чаще ~16 раз в секунду.

        Один кадр орбиты стоит около миллисекунды; при потоке сообщений
        о прогрессе перерисовка на каждое съедала бы больше времени, чем
        само удаление файлов.
        """
        if self._core_scheduled:
            return
        self._core_scheduled = True
        try:
            self.after(60, self._flush_core_redraw)
        except Exception:
            self._core_scheduled = False

    def _flush_core_redraw(self):
        self._core_scheduled = False
        if self._closing:
            return
        self._draw_orbit()

    def _apply_total_text(self):
        """Показывает накопленный итог в модуле очистки (если он уже построен)."""
        label = getattr(self, "total_label", None)
        if label is None or not self._total_text:
            return
        try:
            label.configure(text=self._total_text)
        except Exception:
            pass

    # ---------------------------------------------------------------- лента
    def _build_ribbon(self):
        ribbon = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=14)
        ribbon.pack(fill="x", padx=14, pady=(8, 12))

        self.ribbon_back = ctk.CTkButton(
            ribbon, text="← " + i18n.t("ribbon.back"), width=104, height=32,
            font=ctk.CTkFont(size=11), fg_color="transparent",
            hover_color=COLOR_CARD_2, border_width=1, border_color=COLOR_LINE,
            text_color=COLOR_MUTED, state="disabled", command=self._show_orbit)
        self.ribbon_back.pack(side="left", padx=(14, 0), pady=10)

        left = ctk.CTkFrame(ribbon, fg_color="transparent")
        left.pack(side="left", padx=(14, 0), pady=10)
        self.ribbon_title = ctk.CTkLabel(left, text="",
                                         font=ctk.CTkFont(size=15, weight="bold"),
                                         text_color=COLOR_TEXT)
        self.ribbon_title.pack(anchor="w")
        self.ribbon_sub = ctk.CTkLabel(left, text="", font=ctk.CTkFont(size=11),
                                       text_color=COLOR_MUTED)
        self.ribbon_sub.pack(anchor="w")

        # Действия модуля «Очистка» живут в ленте (как в концепте Orbit)
        # и показываются только когда этот модуль открыт.
        self.ribbon_actions = ctk.CTkFrame(ribbon, fg_color="transparent")
        self.analyze_btn = ctk.CTkButton(
            self.ribbon_actions, text=i18n.t("btn.analyze"), width=128, height=34,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self.on_analyze)
        self.analyze_btn.pack(side="left", padx=(0, 8))
        self.clean_btn = ctk.CTkButton(
            self.ribbon_actions, text=i18n.t("btn.clean"), width=128, height=34,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=COLOR_GREEN, hover_color=COLOR_GREEN_HOVER,
            command=self.on_clean)
        self.clean_btn.pack(side="left")
        self.stop_btn = ctk.CTkButton(
            self.ribbon_actions, text=i18n.t("btn.stop"), width=86, height=34,
            font=ctk.CTkFont(size=12), fg_color=COLOR_CARD_2,
            hover_color=COLOR_RED, state="disabled", command=self.on_stop)
        self.stop_btn.pack(side="left", padx=(8, 0))
        # Отчёт появляется только когда есть что выгружать: пустой кнопки
        # в ленте быть не должно, она занимает место у «Очистить».
        self.report_btn = ctk.CTkButton(
            self.ribbon_actions, text=i18n.t("btn.report"), width=110, height=34,
            font=ctk.CTkFont(size=12), fg_color="transparent",
            hover_color=COLOR_CARD_2, border_width=1, border_color=COLOR_LINE,
            state="disabled", command=self.on_export_report)
        self.report_btn.pack(side="left", padx=(8, 0))

        self.status_label = ctk.CTkLabel(ribbon, text=i18n.t("status.ready"),
                                         font=ctk.CTkFont(size=11),
                                         text_color=COLOR_MUTED)
        self.status_label.pack(side="right", padx=16)

    def _on_tab_change(self):
        """Совместимость: раньше запоминала активную вкладку."""
        return

    # ================================================= ВКЛАДКА «ОЧИСТКА»
    def _build_clean_tab(self, parent):
        """
        Вкладка очистки: «Система» и «Приложения» двумя колонками.

        Раньше разделы стояли друг под другом в одной прокручиваемой панели,
        и нижний упирался в край экрана. Теперь оба списка видны сразу, у
        каждого своя прокрутка, а управление ушло в полосу под ними.
        """
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_rowconfigure(1, weight=0)

        # --- Две колонки: системные категории слева, приложения справа ---
        columns = ctk.CTkFrame(parent, fg_color="transparent")
        self.clean_columns = columns
        columns.grid(row=0, column=0, sticky="nsew", padx=10, pady=(10, 0))
        columns.grid_rowconfigure(0, weight=1)

        sections = list(core.CATEGORY_SECTIONS)
        for index, (section_key, _groups) in enumerate(sections):
            columns.grid_columnconfigure(index, weight=1, minsize=250, uniform="clean")
            column = ctk.CTkFrame(columns, fg_color=COLOR_CARD_2, corner_radius=10)
            column.grid(row=0, column=index, sticky="nsew",
                        padx=(0, 6) if index == 0 else (6, 0))
            self._build_section_header(column, section_key)

            body = ctk.CTkFrame(column, fg_color="transparent")
            body.pack(fill="both", expand=True, pady=(0, 6))
            self._section_bodies[section_key] = body
            if section_key in core.LIBRARY_SCOPES:
                self._build_library_block(body, section_key)

        # --- Третья колонка: управление базой правил. Раньше это жило на
        # отдельной вкладке «Приложения»; теперь всё в одном месте.
        columns.grid_columnconfigure(len(sections), weight=0, minsize=250)
        rules = ctk.CTkFrame(columns, fg_color=COLOR_CARD_2, corner_radius=10)
        self.rules_frame = rules
        rules.grid(row=0, column=len(sections), sticky="nsew", padx=(6, 0))
        ctk.CTkLabel(rules, text=i18n.t("apps.control"),
                     font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=COLOR_TEXT).pack(anchor="w", padx=12, pady=(12, 6))

        self.apps_source_label = ctk.CTkLabel(
            rules, text="", font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
            wraplength=240, justify="left")
        self.apps_source_label.pack(anchor="w", padx=12, pady=(0, 6))
        ctk.CTkButton(rules, text=i18n.t("apps.pick_ini"), height=28,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=11),
                      command=self._pick_apps_ini).pack(fill="x", padx=12, pady=2)
        ctk.CTkButton(rules, text=i18n.t("apps.reload"), height=28,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=11),
                      command=self._reload_apps).pack(fill="x", padx=12, pady=2)

        # Пакет правил: сначала можно проверить (ничего не пишется), затем
        # импортировать. Обе кнопки работают только с безопасными разделами.
        package_row = ctk.CTkFrame(rules, fg_color="transparent")
        package_row.pack(fill="x", padx=12, pady=(4, 2))
        self.import_package_btn = ctk.CTkButton(
            package_row, text=i18n.t("apps.import_package"), height=26,
            fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
            font=ctk.CTkFont(size=10), command=self._import_rules_package)
        self.import_package_btn.pack(side="left", expand=True, fill="x")
        self.scan_package_btn = ctk.CTkButton(
            package_row, text=i18n.t("apps.scan_package"), height=26,
            fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
            font=ctk.CTkFont(size=10), command=self._scan_rules_package)
        self.scan_package_btn.pack(side="left", expand=True, fill="x",
                                   padx=(6, 0))

        # Обновление базы и возврат к встроенной: обе кнопки не удаляют
        # пользовательские файлы, только переключают, какая база действует.
        update_row = ctk.CTkFrame(rules, fg_color="transparent")
        update_row.pack(fill="x", padx=12, pady=(2, 2))
        self.update_rules_btn = ctk.CTkButton(
            update_row, text=i18n.t("apps.update_rules"), height=26,
            fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
            font=ctk.CTkFont(size=10), command=self._update_rules_online)
        self.update_rules_btn.pack(side="left", expand=True, fill="x")
        self.bundled_rules_btn = ctk.CTkButton(
            update_row, text=i18n.t("apps.use_bundled"), height=26,
            fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
            font=ctk.CTkFont(size=10), command=self._use_bundled_rules)
        self.bundled_rules_btn.pack(side="left", expand=True, fill="x",
                                    padx=(6, 0))

        self.apps_total_label = ctk.CTkLabel(
            rules, text=i18n.t("apps.total_zero"),
            font=ctk.CTkFont(size=13, weight="bold"), text_color=COLOR_GREEN)
        self.apps_total_label.pack(anchor="w", padx=12, pady=(10, 4))
        self.apps_progress = ctk.CTkProgressBar(rules, height=8, corner_radius=4,
                                                progress_color=COLOR_ACCENT)
        self.apps_progress.set(0)
        self.apps_progress.pack(fill="x", padx=12, pady=(2, 8))
        self.apps_selected_label = ctk.CTkLabel(
            rules, text="", font=ctk.CTkFont(size=10), text_color=COLOR_MUTED)
        self.apps_selected_label.pack(anchor="w", padx=12, pady=(0, 8))

        row_a = ctk.CTkFrame(rules, fg_color="transparent")
        row_a.pack(fill="x", padx=12, pady=2)
        ctk.CTkButton(row_a, text=i18n.t("apps.select_safe"), height=26,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=10),
                      command=self._set_safe_apps).pack(side="left", expand=True,
                                                        fill="x")
        ctk.CTkButton(row_a, text=i18n.t("apps.select_detected"), height=26,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=10),
                      command=self._set_detected_apps).pack(side="left",
                                                            expand=True,
                                                            fill="x", padx=(6, 0))
        row_b = ctk.CTkFrame(rules, fg_color="transparent")
        row_b.pack(fill="x", padx=12, pady=(2, 10))
        ctk.CTkButton(row_b, text=i18n.t("apps.select_all"), height=26,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=10),
                      command=lambda: self._set_all_apps(True)).pack(
                          side="left", expand=True, fill="x")
        ctk.CTkButton(row_b, text=i18n.t("apps.clear_all"), height=26,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=10),
                      command=lambda: self._set_all_apps(False)).pack(
                          side="left", expand=True, fill="x", padx=(6, 0))

        ctk.CTkLabel(rules, text=i18n.t("apps.actions_hint"),
                     font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
                     wraplength=240, justify="left").pack(anchor="w", padx=12,
                                                          pady=(4, 10))

        # --- Компактная полоса: переключатель, прогресс и короткий итог. ---
        # Раньше здесь были дубль «Освобождено», переключатель и прокручиваемый
        # список крупнейших категорий на треть экрана. Теперь итог — одной строкой.
        strip = ctk.CTkFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10,
                             height=86)
        self.clean_strip = strip
        strip.grid(row=1, column=0, sticky="ew", padx=10, pady=(8, 10))
        strip.grid_propagate(False)
        strip.grid_columnconfigure(0, weight=0, minsize=300)
        strip.grid_columnconfigure(1, weight=1)
        strip.grid_rowconfigure(0, weight=1)

        controls = ctk.CTkFrame(strip, fg_color="transparent")
        controls.grid(row=0, column=0, sticky="nw", padx=(14, 10), pady=(14, 10))

        toggle_row = ctk.CTkFrame(controls, fg_color="transparent")
        toggle_row.pack(fill="x")
        ctk.CTkSwitch(toggle_row, text=i18n.t("clean.scan_only"),
                      variable=self.scan_only_var,
                      command=self._save_scan_only,
                      font=ctk.CTkFont(size=12),
                      text_color=COLOR_MUTED,
                      progress_color=COLOR_ACCENT).pack(side="left")
        self.rules_toggle = ctk.CTkButton(
            toggle_row, text=i18n.t("clean.rules_show"), width=78, height=24,
            font=ctk.CTkFont(size=10),
            fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
            command=self._toggle_rules_panel)
        self.rules_toggle.pack(side="left", padx=(10, 0))

        # Метка остаётся как источник текста итога для обработчиков, но
        # больше не дублирует левый рельс на экране.
        self.total_label = ctk.CTkLabel(
            controls, text=i18n.t("clean.total_zero"),
            font=ctk.CTkFont(size=14, weight="bold"), text_color=COLOR_GREEN)

        self.progress = ctk.CTkProgressBar(controls, height=10, corner_radius=5,
                                           progress_color=COLOR_ACCENT)
        self.progress.set(0)
        self.progress.pack(fill="x", pady=(12, 0))

        summary = ctk.CTkFrame(strip, fg_color="transparent")
        summary.grid(row=0, column=1, sticky="nsew", padx=(18, 12), pady=(14, 10))
        self.top_header = ctk.CTkLabel(summary, text=i18n.t("clean.top").upper(),
                                       font=ctk.CTkFont(size=10, weight="bold"),
                                       text_color=COLOR_MUTED)
        self.top_header.pack(anchor="w")
        self.top_summary = ctk.CTkLabel(
            summary, text=i18n.t("clean.top_empty"),
            font=ctk.CTkFont(size=11), text_color=COLOR_TEXT,
            anchor="w", justify="left", wraplength=520)
        self.top_summary.pack(anchor="w", pady=(4, 0))

        self._apply_rules_visibility()
        self._render_top_categories()

        # Правила читаем сразу после первой отрисовки: список категорий
        # не должен пустовать, но и тормозить старт разбором ini — нельзя.
        self.after(300, self._preload_library)


    def _apply_rules_visibility(self) -> None:
        """Показать или спрятать колонку управления правилами.

        Панель остаётся внутри «Очистки», просто не занимает место, пока
        пользователю она не нужна. Заодно убираем зарезервированную ширину
        колонки сетки, иначе список категорий не расширится.
        """
        frame = getattr(self, "rules_frame", None)
        columns = getattr(self, "clean_columns", None)
        if frame is None or columns is None:
            return
        visible = bool(getattr(self, "rules_visible", False))
        if visible:
            if not frame.winfo_manager():
                frame.grid()
            columns.grid_columnconfigure(len(core.CATEGORY_SECTIONS),
                                         weight=0, minsize=250)
        else:
            frame.grid_remove()
            columns.grid_columnconfigure(len(core.CATEGORY_SECTIONS),
                                         weight=0, minsize=0)
        button = getattr(self, "rules_toggle", None)
        if button is not None:
            button.configure(text=i18n.t("clean.rules_hide" if visible
                                         else "clean.rules_show"))

    def _toggle_rules_panel(self) -> None:
        """Кнопка «Правила»: открыть/закрыть панель winapp2 по требованию."""
        self.rules_visible = not bool(getattr(self, "rules_visible", False))
        self._apply_rules_visibility()

    # -------------------------------------------------- разделы и строки
    def _build_section_header(self, parent, section_key: str) -> None:
        """
        Заголовок колонки: «СИСТЕМА · 26» или «ПРИЛОЖЕНИЯ · 70».

        Разделы стоят рядом, поэтому сворачивать их больше не нужно: оба
        списка видны одновременно, у каждого своя прокрутка.
        """
        cats = core.section_categories(section_key)
        label = ctk.CTkLabel(
            parent, text=self._section_text(section_key),
            anchor="w", height=26,
            text_color=COLOR_TEXT,
            font=ctk.CTkFont(size=12, weight="bold"))
        label.pack(fill="x", padx=12, pady=(12, 4))

        # Тонкая линия вместо рамки: граница раздела видна, но не шумит.
        line = ctk.CTkFrame(parent, height=1, fg_color=COLOR_LINE)
        line.pack(fill="x", padx=8, pady=(0, 2))

        self._section_buttons[section_key] = (label, line)
        # Счётчик нужен только разделам без библиотеки: у «Системы» и
        # «Приложений» число берётся из уже построенных строк, иначе в
        # заголовке висело бы количество встроенных категорий, которых в
        # списке больше нет.
        self._section_counts[section_key] = len(cats)

    def _section_count(self, section_key: str) -> int:
        """Сколько категорий в разделе — по полному catalogу, не по странице."""
        block = self._lib_blocks.get(section_key)
        if block is not None:
            total = block.get("total")
            if total is None:
                return len(block.get("rows") or {})
            return total
        count = self._section_counts.get(section_key)
        if count is None:
            count = len(core.section_categories(section_key))
        return count

    def _section_text(self, section_key: str) -> str:
        """Подпись заголовка колонки: название и число категорий."""
        text = core.section_title(section_key).upper()
        count = self._section_count(section_key)
        # Пока правила не прочитаны, числа нет: «0» читалось бы как «пусто».
        if count:
            text += " · {}".format(count)
        return text

    def _refresh_section_header(self, section_key: str) -> None:
        """Переписывает заголовок раздела после пересборки его строк."""
        entry = self._section_buttons.get(section_key)
        if not entry:
            return
        try:
            entry[0].configure(text=self._section_text(section_key))
        except Exception:
            pass

    def _build_library_block(self, parent, scope: str) -> None:
        """
        Блок категорий из winapp2.ini внутри своего раздела.

        В «Системе» — разделы самой Windows, в «Приложениях» — программы.
        Правила читаются не при старте, а при первом раскрытии: разбор
        большого ini стоит почти секунду, а нужен он не всем и не сразу.
        Показываем только найденное на этом ПК — остальное за переключателем,
        иначе список не поместится в панель.
        """
        state = {
            "list": None, "scroll": None, "switch": None,
            "catalog": None, "loaded": False, "loading": False, "rows": {},
            "show_missing": tk.BooleanVar(value=False),
        }
        self._lib_blocks[scope] = state

        state["switch"] = ctk.CTkSwitch(
            parent, text=i18n.t("apps.show_missing"),
            variable=state["show_missing"],
            command=lambda s=scope: self._rebuild_library_rows(s),
            font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
            progress_color=COLOR_ACCENT)
        state["switch"].pack(anchor="w", padx=12, pady=(0, 6))

        # Список прокручивается сам: колонка фиксированной ширины, а строк
        # в полном winapp2.ini десятки. Подсказки живут внутри него же —
        # CTkScrollableFrame в этой версии вложен в canvas, и ставить соседей
        # «до него» через pack(before=…) нельзя.
        scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        state["scroll"] = scroll
        state["list"] = ctk.CTkFrame(scroll, fg_color="transparent")
        state["list"].pack(fill="both", expand=True)
        scroll.pack(fill="both", expand=True, padx=(2, 0), pady=(0, 6))
        self._library_note(state["list"], i18n.t("clean.lib_loading"))

    @staticmethod
    def _app_label(app: dict, name: str | None = None) -> str:
        """
        Подпись строки: иконка и название.

        Заглушка «🧩» в шрифте интерфейса рисуется пустым квадратом, поэтому
        при ней показываем только название. Опасные (затрагивающие реестр)
        категории получают пометку, объясняющую, почему они выключены по
        умолчанию.
        """
        icon = (app.get("icon") or "").strip()
        title = app.get("name") or "" if name is None else name
        # Эмодзи (U+1F000 и выше) в шрифте интерфейса рисуются пустым
        # квадратом: из набора правил они приходят, но показывать их нельзя.
        if not icon or any(ord(ch) >= 0x1F000 for ch in icon):
            base = title
        else:
            base = "{} {}".format(icon, title)
        if app.get("dangerous"):
            return "{}  ⚠ {}".format(base, i18n.t("apps.danger_tag"))
        return base

    @staticmethod
    def _library_note(box, text: str) -> None:
        """Строка-пояснение вместо списка: почему здесь пусто."""
        width = box.winfo_width()
        label = ctk.CTkLabel(
            box, text=text, font=ctk.CTkFont(size=11),
            text_color=COLOR_MUTED, justify="left", anchor="w",
            wraplength=max(180, width - 24) if width > 1 else 250)
        label.pack(anchor="w", padx=6, pady=(2, 6))

    def _library_apps(self, scope: str) -> list:
        """Категории библиотеки, относящиеся к этому разделу."""
        state = self._lib_blocks.get(scope) or {}
        apps = (state.get("catalog") or {}).get("apps") or []
        return [app for app in apps if app.get("scope", "apps") == scope]

    @staticmethod
    def _library_available(app: dict) -> bool:
        """Есть ли что чистить: правила дали задания и путь не защищён."""
        return bool(app.get("available"))

    def _library_count(self) -> int:
        """Сколько категорий библиотеки сейчас в списке."""
        return sum(len(block.get("rows") or {}) for block in self._lib_blocks.values())

    def _library_size(self, *needles) -> int:
        """Найденный объём по категориям, в имени которых есть все needles."""
        total = 0
        for block in self._lib_blocks.values():
            for key, row in (block.get("rows") or {}).items():
                name = (row["app"].get("name") or "").lower()
                if all(needle in name for needle in needles):
                    total += int((self.scan_results.get(key) or {}).get("total_size") or 0)
        return total

    def _preload_library(self) -> None:
        """
        Подгружает правила после первой отрисовки окна.

        Так список категорий не пустует, а старт остаётся быстрым: разбор
        большого ini идёт уже после того, как интерфейс показан.
        """
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        for scope in list(self._lib_blocks):
            try:
                self._load_library(scope)
            except Exception as exc:  # правила — внешние данные
                self._append_log("winapp2.ini: {}".format(exc))
        self._refresh_telemetry()

    def _request_catalog(self, refresh: bool = False, on_ready=None,
                         ini_path=None) -> None:
        """
        Фоновая (без зависания UI) загрузка каталога правил.

        Тяжёлый разбор winapp2.ini выполняется в отдельном потоке, а обработка
        результата — регистрация категорий в ядре и перестройка виджетов — на
        основном потоке через self.after. Поэтому интерфейс не замирает на
        секунду при разборе большой базы.

        Повторные вызовы во время загрузки не дублируют парсинг: берётся
        последний запрошенный refresh, а on_ready ставится в очередь и
        вызывается, когда текущая загрузка завершится.
        """
        if on_ready is not None:
            self._catalog_waiters.append(on_ready)
        if refresh:
            self._catalog_pending_refresh = True
        if self._catalog_loading:
            return
        self._catalog_loading = True

        def worker():
            try:
                refresh_now = self._catalog_pending_refresh
                self._catalog_pending_refresh = False
                catalog = apps_mod.load_catalog(ini_path, refresh=refresh_now)
                # Точная проверка «установлено ли приложение» (ФС/реестр)
                # тоже идёт в фоне: раньше detect() сидел внутри load_catalog
                # и при синхронном вызове вешал интерфейс на секунды.
                try:
                    apps_mod.compute_detected(catalog["apps"])
                except Exception:
                    pass  # приблизительный detected уже есть, список рабочий
            except Exception as exc:  # правила — внешние данные, падать нельзя
                payload = (None, exc)
            else:
                payload = (catalog, None)
            # Через очередь, а не self.after: Tkinter не потокобезопасен,
            # и after() из чужого потока падал с "main thread is not in main
            # loop", если окно закрывали во время загрузки каталога. Очередь
            # разбирает главный поток, и он же решает, живо ли окно.
            self.msg_queue.put(("call", lambda: self._catalog_deliver(payload)))

        threading.Thread(target=worker, daemon=True).start()

    def _catalog_deliver(self, payload) -> None:
        """Раздаёт результат загрузки всем ожидающим на основном потоке."""
        self._catalog_loading = False
        try:
            exists = self.winfo_exists()
        except Exception:
            exists = False
        if not exists:
            # Окно уничтожено: нельзя трогать виджеты, сбрасываем очередь.
            self._catalog_waiters = []
            return
        catalog, err = payload
        if err is not None:
            self._append_log("winapp2.ini: {}".format(err))
            catalog = {"apps": [], "ini_path": "", "sections": 0,
                       "skipped": 0, "reg_skipped": 0}
        # Регистрация в ядре дешёвая — делаем её здесь, на основном потоке.
        try:
            apps_mod.register(catalog["apps"])
        except Exception:
            pass
        waiters = self._catalog_waiters
        self._catalog_waiters = []
        for cb in waiters:
            try:
                cb(catalog)
            except Exception:
                continue
        # Если во время загрузки запросили refresh, догружаем свежим.
        if self._catalog_pending_refresh:
            self._request_catalog(refresh=True)

    def _load_library(self, scope: str) -> None:
        """Читает правила (один раз на программу) и регистрирует категории.

        Загрузка асинхронная (см. _request_catalog): тяжёлый разбор не вешает
        интерфейс. Пока блок грузится, повторные вызовы для того же scope
        ничего не запускают повторно.
        """
        state = self._lib_blocks.get(scope)
        if state is None:
            return
        if state["loaded"]:
            self._rebuild_library_rows(scope)
            return
        if state.get("loading"):
            return
        state["loading"] = True

        def on_ready(catalog):
            st = self._lib_blocks.get(scope)
            if st is None:
                return
            st["loading"] = False
            st["catalog"] = catalog
            st["loaded"] = True
            self._rebuild_library_rows(scope)

        self._request_catalog(on_ready=on_ready)

    def _fit_text(self, text: str, font, limit_px: int) -> str:
        """
        Обрезает подпись по реальной ширине шрифта.

        Длинные имена из winapp2.ini («Windows Credential Manager Saved
        Credentials») иначе наезжали на подпись справа: pack() отдаёт
        галочке её естественную ширину, и текст вылезал под объём.

        Бинарный поиск делал ~10 вызовов font.measure на строку (каждый —
        обращение к Tcl), и порция из 25 строк занимала ~115 мс. Теперь
        результат кешируется, а при промахе ширина оценивается пропорцией
        и доводится не более чем за 3 замера.
        """
        text = str(text or "")
        if limit_px <= 0:
            return text
        cache = getattr(self, "_fit_cache", None)
        if cache is None:
            cache = self._fit_cache = {}
        key = (text, limit_px, id(font))
        hit = cache.get(key)
        if hit is not None:
            return hit
        result = self._fit_text_uncached(text, font, limit_px)
        if len(cache) > 4000:   # защита от неограниченного роста
            cache.clear()
        cache[key] = result
        return result

    @staticmethod
    def _fit_text_uncached(text: str, font, limit_px: int) -> str:
        full = font.measure(text)
        if full <= limit_px:
            return text
        ellipsis = "…"
        ell = font.measure(ellipsis)
        # Пропорциональная оценка: сколько символов примерно влезет.
        room = max(0, limit_px - ell)
        guess = int(len(text) * room / max(1, full))
        guess = max(0, min(len(text), guess))
        # Доводка (не более 3 замеров): сначала убираем лишнее, затем
        # пробуем вернуть по одному символу.
        for _ in range(3):
            width = font.measure(text[:guess] + ellipsis)
            if width <= limit_px:
                if guess < len(text) and font.measure(
                        text[:guess + 1] + ellipsis) <= limit_px:
                    guess += 1
                    continue
                break
            guess -= max(1, (width - limit_px) // max(1, ell // 2 or 1) + 1)
            guess = max(0, guess)
        return text[:guess].rstrip() + ellipsis

    def _rebuild_library_rows(self, scope: str) -> None:
        """Строки категорий библиотеки: галочка, название, объём.

        Виджеты создаются БАТЧАМИ через after(1): полный winapp2.ini даёт
        сотни/тысячи категорий, и единовременное создание всех строк в
        главном потоке замораживало окно сразу после «Читаю правила…».
        """
        state = self._lib_blocks.get(scope)
        if state is None or state.get("list") is None:
            return
        box = state["list"]
        # Убираем подписи именно этого блока из общего реестра перед удалением
        # виджетов (не задевая подписи вкладки «Приложения»).
        self._unregister_info_widgets(
            row.get("info") for row in (state.get("rows") or {}).values())
        state.pop("more_button", None)
        state["rows"] = {}
        # Уничтожение сотен CTk-виджетов за один проход тоже вешало UI:
        # каждый destroy() будит update_idletasks(). Удаляем батчами и
        # только после этого начинаем создавать новые строки.
        children = list(box.winfo_children())
        # Любая новая перестройка (фильтр, язык, обновление правил)
        # инвалидирует уже запланированные чанки старой отрисовки.
        gen = self._lib_render_gen.get(scope, 0) + 1
        self._lib_render_gen[scope] = gen

        apps = self._library_apps(scope)
        show_missing = bool(state["show_missing"].get())
        # Отбор один раз: в чанках не перебираем заново весь каталог.
        matching = [app for app in apps
                    if show_missing or self._library_available(app)]
        # Заголовок раздела считает ВСЕ подходящие правила, а не только
        # отрисованную страницу.
        state["total"] = len(matching)
        # Держим на экране только одну страницу: полный winapp2.ini даёт
        # сотни категорий, и 1800 CTk-виджетов замораживали окно. Остальные
        # правила по-прежнему участвуют в очистке (app_vars создаются для
        # всех) и доступны через кнопку «Показать ещё».
        limit = self._lib_limits.get(scope, LIB_ROWS_PER_PAGE)
        visible = matching[:limit]
        # До первой отрисовки ширина списка ещё 1 — считаем по колонке.
        box_width = box.winfo_width()
        if box_width <= 1:
            box_width = 300
        ctx = {
            "box": box, "visible": visible, "index": 0, "shown": 0,
            "name_font": ctk.CTkFont(size=13),
            "info_font": ctk.CTkFont(size=11),
            "box_width": box_width, "applist": apps,
            "hidden": max(0, len(matching) - len(visible)),
            "scope": scope,
        }
        self._schedule_render_chunk(
            lambda: self._library_clear_chunk(scope, children, ctx, gen))

    def _library_clear_chunk(self, scope: str, children: list,
                             ctx: dict, gen: int) -> None:
        """Удаляет старые строки порциями, затем запускает отрисовку новых."""
        if self._lib_render_gen.get(scope) != gen:
            return  # перестройку успели отменить более свежей
        box = ctx["box"]
        try:
            if not box.winfo_exists():
                return
        except Exception:
            return
        for _ in range(min(len(children), LIB_DESTROY_PER_TICK)):
            try:
                children.pop(0).destroy()
            except Exception:
                pass
        if children:
            self._schedule_render_chunk(
                lambda: self._library_clear_chunk(scope, children, ctx, gen))
            return
        self._schedule_render_chunk(
            lambda: self._library_render_chunk(scope, ctx, gen))

    def _library_render_chunk(self, scope: str, ctx: dict, gen: int) -> None:
        """Создаёт до LIB_ROWS_PER_TICK строк и уступает управление UI."""
        # Устаревший чанк (сменили фильтр/язык/перестроили панель) — выходим:
        # его box уже уничтожен, трогать виджеты нельзя.
        if self._lib_render_gen.get(scope) != gen:
            return
        state = self._lib_blocks.get(scope)
        box = ctx["box"]
        if state is None:
            return
        try:
            if not box.winfo_exists():
                return
        except Exception:
            return

        name_font = ctx["name_font"]
        info_font = ctx["info_font"]
        box_width = ctx["box_width"]
        end = min(ctx["index"] + LIB_ROWS_PER_TICK, len(ctx["visible"]))
        while ctx["index"] < end:
            app = ctx["visible"][ctx["index"]]
            ctx["index"] += 1
            available = self._library_available(app)
            key = app["key"]
            # Переменная общая с вкладкой «Приложения»: галочка там и здесь —
            # это один и тот же выбор, а не две независимые копии.
            var = self._app_var(key, self._app_default_checked(app))
            info_text = self._app_info_text(app)
            # 20 — отступы строки, 44 — галочка с зазором, 10 — зазор до подписи.
            limit = box_width - 20 - 44 - info_font.measure(info_text) - 10
            name = self._fit_text(app["name"], name_font, limit)
            line = ctk.CTkFrame(box, fg_color="transparent")
            line.pack(fill="x", padx=6, pady=3)
            ctk.CTkCheckBox(
                line, text=self._app_label(app, name),
                variable=var, font=name_font,
                text_color=COLOR_TEXT if available else COLOR_MUTED,
                checkbox_width=20, checkbox_height=20,
                fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
                state="normal" if available else "disabled",
                command=self._refresh_apps_selection).pack(side="left")
            info = ctk.CTkLabel(line, text=info_text,
                                font=info_font, text_color=COLOR_MUTED)
            info.pack(side="right")
            self._register_info(key, info)
            state["rows"][key] = {"frame": line, "var": var, "info": info, "app": app}
            ctx["shown"] += 1

        if ctx["index"] < len(ctx["visible"]):
            # Ещё есть строки — продолжаем через ОБЩИЙ планировщик чанков:
            # он гарантирует паузу для event loop между любыми сериями.
            self._schedule_render_chunk(
                lambda: self._library_render_chunk(scope, ctx, gen))
            return

        if not ctx["shown"]:
            # Список пуст: вместо строк — одна подсказка, почему.
            self._library_note(box, self._library_empty_text(scope, ctx["applist"]))
        hidden = ctx.get("hidden") or 0
        state["more_button"] = None
        if hidden:
            # Одна страница на экране, остальные — по явному запросу.
            btn = ctk.CTkButton(
                box, text=i18n.t("apps.show_more",
                                 min(hidden, LIB_ROWS_PER_PAGE)),
                height=28, fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                command=lambda s=scope: self._library_show_more(s),
            )
            btn.pack(fill="x", padx=6, pady=(4, 8))
            state["more_button"] = btn
        # Заголовок раздела считает строки этого блока — обновляем и его.
        self._refresh_section_header(scope)

    def _library_show_more(self, scope: str) -> None:
        """Дорисовывает следующую страницу БЕЗ перестройки уже показанных строк.

        Полная _rebuild_library_rows() здесь уничтожала 150 готовых CTk-
        виджетов и создавала 300 заново: destroy + update_idletasks давали
        разрыв heartbeat до 1.75 с (замер в песочнице). Строки уже на
        экране — достаточно убрать кнопку и добавить только новую пачку.
        """
        state = self._lib_blocks.get(scope)
        if state is None or state.get("list") is None:
            return
        self._lib_limits[scope] = (self._lib_limits.get(scope, LIB_ROWS_PER_PAGE)
                                   + LIB_ROWS_PER_PAGE)
        btn = state.pop("more_button", None)
        if btn is not None:
            try:
                btn.destroy()
            except Exception:
                pass
        apps = self._library_apps(scope)
        show_missing = bool(state["show_missing"].get())
        matching = [app for app in apps
                    if show_missing or self._library_available(app)]
        state["total"] = len(matching)
        limit = self._lib_limits[scope]
        already = len(state.get("rows") or {})
        box = state["list"]
        box_width = box.winfo_width()
        if box_width <= 1:
            box_width = 300
        gen = self._lib_render_gen.get(scope, 0) + 1
        self._lib_render_gen[scope] = gen
        ctx = {
            "box": box, "visible": matching[already:limit], "index": 0,
            # Не 0: подсказка «список пуст» не нужна, строки уже есть.
            "shown": already,
            "name_font": ctk.CTkFont(size=13),
            "info_font": ctk.CTkFont(size=11),
            "box_width": box_width, "applist": apps,
            "hidden": max(0, len(matching) - limit), "scope": scope,
        }
        self._schedule_render_chunk(
            lambda: self._library_render_chunk(scope, ctx, gen))

    def _library_empty_text(self, scope: str, apps: list) -> str:
        """
        Что сказать, если в блоке нечего показать.

        Четыре разных случая, и путать их нельзя: правил нет вовсе, файла
        правил нет (тогда подсказываем, где взять), в файле нет раздела для
        этой части (например, ни одного раздела Windows) и правила есть, но
        ни одно не подошло к этому ПК.
        """
        state = self._lib_blocks.get(scope) or {}
        catalog = state.get("catalog") or {}
        if not (catalog.get("apps") or []):
            return i18n.t("clean.lib_hint")
        if not catalog.get("ini_path"):
            # Встроенный набор есть, но разделов Windows в нём нет — файл
            # правил просто не найден, и «в этом файле» было бы неправдой.
            return i18n.t("clean.lib_hint")
        if not apps:
            return i18n.t("clean.lib_none_" + scope)
        return i18n.t("clean.lib_empty")

    def _app_var(self, key: str, default: bool) -> tk.BooleanVar:
        """Одна переменная на категорию — её делят обе вкладки."""
        var = self.app_vars.get(key)
        if var is None:
            var = tk.BooleanVar(value=default)
            self.app_vars[key] = var
        return var

    def _app_default_checked(self, app: dict) -> bool:
        """Отмечена ли категория по умолчанию (с учётом сохранённого выбора)."""
        saved = settings.get_apps_selection()
        if saved is not None:
            return app["key"] in saved
        return bool(app.get("default"))

    def _build_category_row(self, card, cat) -> None:
        """Одна строка категории: галочка, подпись с размером, при нужде ⚙."""
        var = tk.BooleanVar(value=cat["key"] not in core.WARN_ON_ENABLE)
        self.vars[cat["key"]] = var
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=4)

        ctk.CTkCheckBox(row, text="{} {}".format(cat["icon"], i18n.fld(cat, "title")),
                        variable=var, font=ctk.CTkFont(size=13),
                        text_color=COLOR_TEXT, checkbox_width=20, checkbox_height=20,
                        fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER
                        ).pack(side="left")

        # Категории с заметными последствиями предупреждают в момент включения
        # галочки, а не после удаления: включиться молча она не должна.
        if cat["key"] in core.WARN_ON_ENABLE:
            var.trace_add(
                "write",
                lambda *_, k=cat["key"], v=var: self._on_warn_category(k, v))

        info = ctk.CTkLabel(row, text="", font=ctk.CTkFont(size=11),
                            text_color=COLOR_MUTED)
        info.pack(side="right")
        self._register_info(cat["key"], info)

        # Для браузеров — шестерёнка: раскрывает раздельные настройки
        # очистки (кэш / cookie / история / пароли …), как в Wise.
        if cat["key"] in core.BROWSER_KEYS:
            gear = ctk.CTkButton(
                row, text="⚙", width=26, height=22,
                font=ctk.CTkFont(size=12),
                fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                text_color=COLOR_MUTED,
                command=lambda k=cat["key"]: self._toggle_browser_opts(k))
            gear.pack(side="right", padx=(8, 0))
            sub = ctk.CTkFrame(card, fg_color="transparent")
            sub.pack(fill="x", padx=(22, 10), pady=(0, 4))
            sub.pack_forget()  # скрыта, пока не нажмут ⚙
            self._browser_opt_frames[cat["key"]] = sub
            self._browser_opt_rows[cat["key"]] = row
            self._build_browser_opt_sub(sub, cat["key"])

    def _build_collapsed_group(self, parent, group_key: str, cats: list) -> None:
        """
        Свёрнутая группа: заголовок-кнопка со счётчиком, внутри — обычные
        строки категорий. Список в панели не растёт, а пункты доступны.
        """
        title = core.group_title(group_key).upper()
        btn = ctk.CTkButton(parent, text="▸  {} · {}".format(title, len(cats)),
                            anchor="w", height=26, corner_radius=8,
                            fg_color="transparent", hover_color=COLOR_CARD,
                            text_color=COLOR_ACCENT,
                            font=ctk.CTkFont(size=11, weight="bold"),
                            command=lambda k=group_key: self._toggle_group(k))
        btn.pack(fill="x", padx=6, pady=(12, 2))

        card = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=10)
        for cat in cats:
            self._build_category_row(card, cat)

        self._group_cards[group_key] = card
        self._group_buttons[group_key] = (btn, title, len(cats))
        # Состояние «раскрыта» храним отдельно: winfo_ismapped() врёт, когда
        # модуль очистки ещё не открыт, и заголовок терял бы стрелку.
        self._group_expanded[group_key] = False

    def _group_text(self, group_key: str, expanded: bool) -> str:
        """Подпись заголовка свёрнутой группы: стрелка, название, число, объём."""
        entry = self._group_buttons.get(group_key)
        title = entry[1] if entry else group_key
        count = entry[2] if entry else 0
        total = 0
        for cat in core.CATEGORIES:
            if cat["group"] == group_key:
                total += int((self.scan_results.get(cat["key"]) or {}).get("total_size", 0))
        text = "{}  {} · {}".format("▾" if expanded else "▸", title, count)
        # Объём показываем только когда он есть: пустая группа не должна
        # занимать строку «0 Б».
        if total:
            text += " · " + core.format_bytes(total)
        return text

    def _toggle_group(self, group_key: str) -> None:
        """Раскрывает/сворачивает группу категорий по клику на заголовок."""
        card = self._group_cards.get(group_key)
        entry = self._group_buttons.get(group_key)
        if card is None or entry is None:
            return
        btn = entry[0]
        expanded = not self._group_expanded.get(group_key, False)
        self._group_expanded[group_key] = expanded
        if expanded:
            # after= возвращает карточку ровно под её заголовок
            # (pack_forget теряет исходную позицию в списке).
            card.pack(fill="x", padx=4, pady=2, after=btn)
        else:
            card.pack_forget()
        btn.configure(text=self._group_text(group_key, expanded))

    def _refresh_group_headers(self) -> None:
        """Обновляет подписи свёрнутых групп после анализа (объём в заголовке)."""
        for group_key in self._group_buttons:
            entry = self._group_buttons[group_key]
            try:
                entry[0].configure(text=self._group_text(
                    group_key, self._group_expanded.get(group_key, False)))
            except Exception:
                pass

    # -------------------------------------------------- настройки браузеров
    def _toggle_browser_opts(self, key: str) -> None:
        """Показывает/скрывает вложенную панель под-опций браузера."""
        frame = self._browser_opt_frames.get(key)
        if not frame:
            return
        if frame.winfo_ismapped():
            frame.pack_forget()
        else:
            # pack(after=...) возвращает панель ровно под её строкой-браузером,
            # а не в конец списка (pack_forget теряет исходную позицию).
            anchor = self._browser_opt_rows.get(key)
            if anchor is not None:
                frame.pack(fill="x", padx=(22, 10), pady=(0, 4), after=anchor)
            else:
                frame.pack(fill="x", padx=(22, 10), pady=(0, 4))

    def _build_browser_opt_sub(self, sub, key: str) -> None:
        """Строит вложенную панель раздельных под-опций очистки браузера."""
        self.browser_opt.setdefault(key, {})
        ctk.CTkLabel(sub, text=i18n.t("clean.browser_options"),
                     font=ctk.CTkFont(size=11, weight="bold"),
                     text_color=COLOR_ACCENT).pack(anchor="w", padx=2, pady=(2, 4))
        saved = settings.get_browser_options(key)
        for s in core.get_browser_suboptions(key):
            sv = tk.BooleanVar(value=s["key"] in saved)
            self.browser_opt[key][s["key"]] = sv
            cb = ctk.CTkCheckBox(
                sub, text=i18n.fld(s, "title"),
                variable=sv, font=ctk.CTkFont(size=12),
                text_color=COLOR_TEXT, checkbox_width=18, checkbox_height=18,
                fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
                command=lambda k=key, sub_opt=s, v=sv: self._on_browser_opt(k, sub_opt, v))
            cb.pack(anchor="w", padx=6, pady=1)
            # Под-опции, затрагивающие личные данные, — с пометкой «осторожно».
            if core.is_browser_suboption_caution(s):
                ctk.CTkLabel(sub, text="⚠ " + i18n.t("clean.browser_caution"),
                             font=ctk.CTkFont(size=10),
                             text_color=COLOR_MUTED).pack(
                    anchor="w", padx=26, pady=(0, 2))

    # ============================================== ВКЛАДКА «ПРИЛОЖЕНИЯ» (не в навигации)
    def _build_apps_tab(self, parent):
        """
        Устаревшая отдельная вкладка приложений.

        Оставлена неактивной: пункт «Приложения» убран из главного меню,
        управление правилами и список winapp2-категорий перенесены в
        «Очистку». Методы выбора (_set_all_apps, _reload_apps и т.д.)
        работают из общей панели и используются новой колонкой, поэтому
        удалять их нельзя. Сам строитель здесь больше не вызывается.

        Правила берутся из встроенного набора и из winapp2.ini (если файл
        найден). Сканирование и очистка идут тем же кодом, что и «Очистка»:
        приложения зарегистрированы в ядре как динамические категории.
        """
        parent.grid_columnconfigure(0, weight=1, minsize=380)
        parent.grid_columnconfigure(1, weight=0, minsize=330)
        parent.grid_rowconfigure(0, weight=1)

        # --- Левая панель: список приложений ---
        panel = ctk.CTkScrollableFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10)
        panel.grid(row=0, column=0, sticky="nsew", padx=(10, 8), pady=10)

        head = ctk.CTkFrame(panel, fg_color="transparent")
        head.pack(fill="x", padx=6, pady=(4, 2))
        ctk.CTkLabel(head, text=i18n.t("apps.title"),
                     font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=COLOR_TEXT).pack(side="left")
        self.apps_count = ctk.CTkLabel(head, text="", font=ctk.CTkFont(size=11),
                                       text_color=COLOR_MUTED)
        self.apps_count.pack(side="right")

        self.apps_search = ctk.CTkEntry(panel, height=30,
                                        placeholder_text=i18n.t("apps.search"),
                                        fg_color=COLOR_CARD, border_color=COLOR_LINE,
                                        font=ctk.CTkFont(size=12),
                                        text_color=COLOR_TEXT)
        self.apps_search.pack(fill="x", padx=6, pady=(6, 4))
        self.apps_search.bind("<KeyRelease>", lambda _e: self._filter_apps())

        # Ненайденные приложения по умолчанию скрыты: в полном winapp2.ini
        # сотни разделов, и список установленных программ читается лучше.
        self.apps_show_missing = tk.BooleanVar(
            value=bool(getattr(self, "_apps_show_missing_pref", False)))
        ctk.CTkSwitch(panel, text=i18n.t("apps.show_missing"),
                      variable=self.apps_show_missing,
                      command=self._rebuild_app_rows,
                      font=ctk.CTkFont(size=12), text_color=COLOR_MUTED,
                      progress_color=COLOR_ACCENT).pack(anchor="w", padx=6, pady=(2, 6))

        self.apps_list = ctk.CTkFrame(panel, fg_color="transparent")
        self.apps_list.pack(fill="both", expand=True, padx=0, pady=(2, 4))

        # --- Правая панель: источник правил и управление ---
        right = ctk.CTkFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10)
        right.grid(row=0, column=1, sticky="nsew", padx=(0, 10), pady=10)

        ctk.CTkLabel(right, text=i18n.t("apps.control"),
                     font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=COLOR_TEXT).pack(anchor="w", padx=14, pady=(12, 6))

        self.apps_source_label = ctk.CTkLabel(
            right, text="", font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
            wraplength=290, justify="left")
        self.apps_source_label.pack(anchor="w", padx=14, pady=(0, 8))

        ctk.CTkButton(right, text=i18n.t("apps.pick_ini"), height=30,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=12),
                      command=self._pick_apps_ini).pack(fill="x", padx=14, pady=2)
        ctk.CTkButton(right, text=i18n.t("apps.reload"), height=30,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=12),
                      command=self._reload_apps).pack(fill="x", padx=14, pady=2)

        self.apps_total_label = ctk.CTkLabel(
            right, text=i18n.t("apps.total_zero"),
            font=ctk.CTkFont(size=14, weight="bold"), text_color=COLOR_GREEN)
        self.apps_total_label.pack(anchor="w", padx=14, pady=(10, 4))

        self.apps_progress = ctk.CTkProgressBar(right, height=10, corner_radius=5,
                                                progress_color=COLOR_ACCENT)
        self.apps_progress.set(0)
        self.apps_progress.pack(fill="x", padx=14, pady=(2, 10))

        self.apps_selected_label = ctk.CTkLabel(
            right, text="", font=ctk.CTkFont(size=11), text_color=COLOR_MUTED)
        self.apps_selected_label.pack(anchor="w", padx=14, pady=(0, 6))

        row = ctk.CTkFrame(right, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(0, 8))
        ctk.CTkButton(row, text=i18n.t("apps.select_safe"), width=140, height=28,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=11),
                      command=self._set_safe_apps).pack(side="left")
        ctk.CTkButton(row, text=i18n.t("apps.select_detected"), width=140, height=28,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=11),
                      command=self._set_detected_apps).pack(side="left", padx=(8, 0))
        row2 = ctk.CTkFrame(right, fg_color="transparent")
        row2.pack(fill="x", padx=14, pady=(0, 8))
        ctk.CTkButton(row2, text=i18n.t("apps.select_all"), width=140, height=28,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=11),
                      command=lambda: self._set_all_apps(True)).pack(side="left")
        ctk.CTkButton(row2, text=i18n.t("apps.clear_all"), width=140, height=28,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      font=ctk.CTkFont(size=11),
                      command=lambda: self._set_all_apps(False)).pack(
            side="left", padx=(8, 0))

        ctk.CTkLabel(right, text=i18n.t("apps.actions_hint"),
                     font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                     wraplength=290, justify="left").pack(anchor="w", padx=14, pady=(4, 4))

        # Каталог загружается сразу: без него вкладка пустая, а список нужен
        # уже для первой отрисовки (и для восстановления галочек).
        self._load_apps_catalog()

    # -------------------------------------------------- каталог и строки
    def _load_apps_catalog(self, ini_path=None, refresh: bool = False,
                           on_done=None):
        """Читает правила, регистрирует категории в ядре и строит список.

        Загрузка идёт асинхронно (см. _request_catalog), поэтому интерфейс
        не зависает при разборе большой базы. on_done вызывается уже после
        обновления списка — для дополнительных действий вроде логирования.
        """
        def on_ready(catalog):
            self.apps_catalog = catalog
            self._rebuild_app_rows()
            self._refresh_apps_source()
            if on_done is not None:
                on_done(catalog)
        self._request_catalog(refresh=refresh, on_ready=on_ready,
                             ini_path=ini_path)

    def _refresh_apps_source(self):
        """Подпись источника правил: файл, сколько пропущено и почему."""
        label = self.apps_source_label
        if label is None:
            return
        catalog = self.apps_catalog or {}
        lines = []
        if catalog.get("ini_path"):
            if catalog.get("bundled"):
                # Встроенную базу показываем понятной подписью, а не путём
                # внутри _internal: пользователю важен источник и версия.
                lines.append(i18n.t(
                    "apps.source_bundled",
                    sections=int(catalog.get("sections") or 0),
                    version=catalog.get("rules_version") or "—"))
            else:
                lines.append(i18n.t("apps.source_ini", catalog["ini_path"]))
        else:
            lines.append(i18n.t("apps.source_builtin"))
        if catalog.get("skipped"):
            lines.append(i18n.t("apps.skipped", catalog["skipped"]))
        if catalog.get("reg_skipped"):
            lines.append(i18n.t("apps.reg_skipped", catalog["reg_skipped"]))
        try:
            label.configure(text="\n".join(lines))
        except Exception:
            pass

    def _app_visible(self, app: dict) -> bool:
        """Показывать ли приложение при текущем положении переключателя."""
        if app.get("detected"):
            return True
        try:
            return bool(self.apps_show_missing.get())
        except Exception:
            return False

    def _rebuild_app_rows(self):
        """Пересобирает список строк (после загрузки правил или смены фильтра)."""
        # Запоминаем текущий выбор «показывать ненайденные», чтобы он
        # пережил перестроение интерфейса (например, при смене языка).
        var = getattr(self, "apps_show_missing", None)
        if isinstance(var, tk.BooleanVar):
            self._apps_show_missing_pref = bool(var.get())
        box = getattr(self, "apps_list", None)
        if box is None:
            return
        # Текущее состояние галочек важнее сохранённого: пользователь мог
        # отметить что-то и сразу переключить «показывать ненайденные».
        previous = {key: var.get() for key, var in self.app_vars.items()}
        for child in box.winfo_children():
            child.destroy()
        self.apps_rows = {}
        # app_vars НЕ очищаем. Раньше здесь создавались новые BooleanVar,
        # и строки «Очистки» оставались привязаны к старым объектам; их
        # приходилось перевязывать в финале отрисовки — 600 вызовов
        # winfo_children()+configure() занимали ~1 с в одном тике и
        # замораживали окно. Один и тот же var теперь живёт всё время.
        self._info_widgets = {key: widget for key, widget in self._info_widgets.items()
                              if not key.startswith("app:")}

        saved = settings.get_apps_selection()
        apps = (self.apps_catalog or {}).get("apps", [])
        # Переменные нужны для ВСЕХ правил, а не только для отрисованных
        # строк: сохранение выбора, «Выбрать все», подсчёт объёма и сама
        # очистка работают по полному каталогу.
        for app in apps:
            key = app["key"]
            if key in self.app_vars:
                continue
            if key in previous:
                checked = previous[key]
            elif saved is not None:
                checked = key in saved
            else:
                checked = bool(app.get("default"))
            self.app_vars[key] = tk.BooleanVar(value=checked)
        card = ctk.CTkFrame(box, fg_color=COLOR_CARD, corner_radius=10)
        card.pack(fill="x", padx=4, pady=2)
        self._apps_card = card
        self._apps_more_button = None
        # Новая перестройка инвалидирует ранее запланированные чанки.
        self._apps_render_gen += 1
        gen = self._apps_render_gen
        # Поиск и фильтр «показывать ненайденные» применяются к ПОЛНОМУ
        # каталогу: отрисована только одна страница, но найти можно любое
        # из сотен правил. Раньше поиск перебирал лишь apps_rows (видимые
        # строки) и с постраничным выводом «терял» бы часть категорий.
        query = self._apps_query_text()
        matching = [app for app in apps
                    if self._app_visible(app) and self._app_matches(app, query)]
        visible = matching[:self._apps_limit]
        ctx = {
            "box": box, "card": card, "apps": apps, "saved": saved,
            "previous": previous, "shown": 0,
            "visible": visible, "index": 0,
            "hidden": max(0, len(matching) - len(visible)),
        }
        self._apps_render_chunk(ctx, gen)

    @staticmethod
    def _app_haystack(app: dict) -> str:
        """«Сено» для поиска: имя + ключ + область + источник."""
        return " ".join([
            str(app.get("name") or ""), str(app.get("key") or ""),
            str(app.get("scope") or ""), str(app.get("source") or ""),
        ]).lower()

    @staticmethod
    def _app_matches(app: dict, query: str) -> bool:
        return not query or query in CleanerApp._app_haystack(app)

    def _apps_query_text(self) -> str:
        entry = getattr(self, "apps_search", None)
        if entry is None:
            return ""
        try:
            return (entry.get() or "").strip().lower()
        except Exception:
            return ""

    def _apps_show_more(self) -> None:
        """Дорисовывает страницу приложений, не уничтожая текущие строки."""
        self._apps_limit += LIB_ROWS_PER_PAGE
        btn = getattr(self, "_apps_more_button", None)
        if btn is not None:
            try:
                btn.destroy()
            except Exception:
                pass
        self._apps_more_button = None
        card = getattr(self, "_apps_card", None)
        try:
            if card is None or not card.winfo_exists():
                raise ValueError("no card")
        except Exception:
            self._rebuild_app_rows()
            return
        apps_list = (self.apps_catalog or {}).get("apps", [])
        query = self._apps_query_text()
        matching = [app for app in apps_list
                    if self._app_visible(app) and self._app_matches(app, query)]
        already = len(self.apps_rows)
        self._apps_render_gen += 1
        gen = self._apps_render_gen
        ctx = {
            "box": self.apps_list, "card": card, "apps": apps_list,
            "saved": settings.get_apps_selection(), "previous": {},
            "shown": already, "index": 0,
            "visible": matching[already:self._apps_limit],
            "hidden": max(0, len(matching) - self._apps_limit),
        }
        self._schedule_render_chunk(lambda: self._apps_render_chunk(ctx, gen))

    def _apps_render_chunk(self, ctx: dict, gen: int) -> None:
        """Создаёт до LIB_ROWS_PER_TICK строк вкладки «Приложения» за тик."""
        if self._apps_render_gen != gen:
            return  # устаревшая отрисовка — её виджеты уже уничтожены
        box, card = ctx["box"], ctx["card"]
        try:
            if not box.winfo_exists() or not card.winfo_exists():
                return
        except Exception:
            return
        end = min(ctx["index"] + LIB_ROWS_PER_TICK, len(ctx["visible"]))
        while ctx["index"] < end:
            app = ctx["visible"][ctx["index"]]
            ctx["index"] += 1
            key = app["key"]
            if key in ctx["previous"]:
                checked = ctx["previous"][key]
            elif ctx["saved"] is not None:
                checked = key in ctx["saved"]
            else:
                checked = bool(app.get("default"))
            var = self._app_var(key, checked)
            line = ctk.CTkFrame(card, fg_color="transparent")
            line.pack(fill="x", padx=10, pady=3)
            ctk.CTkCheckBox(
                line, text=self._app_label(app),
                variable=var, font=ctk.CTkFont(size=13),
                text_color=COLOR_TEXT if app.get("available") else COLOR_MUTED,
                checkbox_width=20, checkbox_height=20,
                fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
                state="normal" if app.get("available") else "disabled",
                command=lambda k=key: self._on_app_toggle(k)).pack(side="left")
            info = ctk.CTkLabel(line, text=self._app_info_text(app),
                                font=ctk.CTkFont(size=11), text_color=COLOR_MUTED)
            info.pack(side="right")
            self._register_info(key, info)
            self.apps_rows[key] = {"frame": line, "var": var, "info": info,
                                   "name": app["name"].lower(), "app": app,
                                   # «сено» для поиска: имя + ключ + область +
                                   # источник. Так запрос по слагу («vscode»)
                                   # находит приложение, даже если оно не
                                   # совпадает с отображаемым именем.
                                   "hay": self._app_haystack(app)}
            ctx["shown"] += 1

        if ctx["index"] < len(ctx["visible"]):
            self._schedule_render_chunk(
                lambda: self._apps_render_chunk(ctx, gen))
            return

        # Финал пачки: пустая подсказка, счётчик, синхронизация выбора.
        self.apps_empty_label = None
        if not ctx["shown"]:
            text = (i18n.t("apps.empty") if not ctx["apps"]
                    else i18n.t("apps.filter_empty"))
            self.apps_empty_label = ctk.CTkLabel(
                box, text=text, font=ctk.CTkFont(size=12),
                text_color=COLOR_MUTED, justify="left")
            self.apps_empty_label.pack(anchor="w", padx=10, pady=12)

        if getattr(self, "apps_count", None) is not None:
            detected = sum(1 for app in ctx["apps"] if app.get("detected"))
            try:
                self.apps_count.configure(text=str(detected))
            except Exception:
                pass
        hidden = ctx.get("hidden") or 0
        self._apps_more_button = None
        if hidden:
            btn = ctk.CTkButton(
                box, text=i18n.t("apps.show_more",
                                 min(hidden, LIB_ROWS_PER_PAGE)),
                height=28, fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                command=self._apps_show_more,
            )
            btn.pack(fill="x", padx=10, pady=(4, 8))
            self._apps_more_button = btn
        self._refresh_apps_selection()
        # _filter_apps() здесь больше не вызывается: строки уже отобраны по
        # запросу при построении ctx, а повторный вызов запускал бы цикл
        # «перестроить -> отфильтровать -> перестроить».
        # Те же категории показаны и в «Очистке», и здесь. Раньше в финале
        # вызывалась полная _rebuild_library_rows() (каскад из двух серий
        # чанков), затем — перевязка variable= у 600 чекбоксов (~1 с в
        # одном тике). Ни того, ни другого теперь не требуется: _app_var()
        # создаёт ОДНУ переменную на ключ, а app_vars больше не очищается
        # при перестроении, поэтому обе вкладки всегда смотрят на неё.

    def _app_info_text(self, app: dict) -> str:
        """Подпись справа в строке: объём после анализа или число правил."""
        result = self.scan_results.get(app["key"]) or {}
        size = int(result.get("total_size") or 0)
        reg = int(result.get("reg_items") or 0)
        if size:
            text = core.format_bytes(size)
            if reg:
                text += " · " + i18n.t("apps.reg_items_short", reg)
            return text
        if reg:
            return i18n.t("apps.reg_items", reg)
        if not app.get("detected"):
            return i18n.t("apps.not_found")
        if not app.get("available"):
            # Правила есть, но все пути ведут в защищённые места.
            return i18n.t("apps.no_safe_rules")
        return i18n.t("apps.rules", app.get("rules") or 0)

    def _filter_apps(self):
        """Поиск по ПОЛНОМУ каталогу, а не по отрисованной странице.

        Раньше метод лишь перепаковывал уже созданные apps_rows. С
        постраничным выводом это «теряло» бы правила вне первой страницы,
        поэтому теперь запрос пересобирает список из каталога. Небольшая
        задержка (debounce) не даёт перестраивать 150 виджетов на каждый
        нажатый символ.
        """
        query = self._apps_query_text()
        if query == getattr(self, "_apps_filter_query", None):
            return
        self._apps_filter_query = query
        self._apps_filter_token += 1
        token = self._apps_filter_token
        self.after(120, lambda: self._apply_apps_filter(token))

    def _apply_apps_filter(self, token: int) -> None:
        if token != self._apps_filter_token or getattr(self, "_closing", False):
            return  # запрос успели изменить — перестраивать нечего
        self._apps_limit = LIB_ROWS_PER_PAGE
        self._rebuild_app_rows()

    def _on_app_toggle(self, key: str) -> None:
        """Сохраняет выбор приложения в настройках."""
        settings.set_apps_selection(self._apps_keys())
        self._refresh_apps_selection()

    def _set_all_apps(self, value: bool, skip_dangerous: bool = True) -> None:
        """Ставит/снимает галочки у ВСЕХ доступных приложений каталога.

        При value=True опасные (затрагивающие реестр) категории не
        отмечаются: они выключены по умолчанию намеренно и включаются
        только вручную. Снятие галочек (value=False) затрагивает все.
        Выбор идёт по app_vars (переменные созданы для каждого правила),
        а не по видимым строкам: «Выбрать все» не зависит от страницы.
        """
        apps = (self.apps_catalog or {}).get("apps", [])
        targets = []
        for app in apps:
            if not app.get("available"):
                continue
            if value and skip_dangerous and app.get("dangerous"):
                continue
            var = self.app_vars.get(app["key"])
            if var is not None:
                targets.append(var)
        # Один var.set() будит trace CTkCheckBox и ставит в очередь
        # перерисовку. 600 таких вызовов подряд замораживали окно почти
        # на 2 с (отложенные idle-задачи выполнялись одним блоком).
        # Применяем порциями: между пачками event loop успевает дышать.
        self._bulk_set_state = {
            "vars": [(var, value) for var in targets], "index": 0}
        self._schedule_render_chunk(self._bulk_set_chunk)

    def _set_safe_apps(self) -> None:
        """Пресет «Всё безопасное»: все доступные правила, кроме личных данных."""
        apps = (self.apps_catalog or {}).get("apps", [])
        pairs = []
        for app in apps:
            var = self.app_vars.get(app["key"])
            if var is None:
                continue
            wanted = bool(app.get("available") and app.get("safe_all"))
            pairs.append((var, wanted))
        self._bulk_set_state = {"vars": pairs, "index": 0}
        self._schedule_render_chunk(self._bulk_set_chunk)

    def _set_detected_apps(self) -> None:
        """«Найденные»: отмечаем только реально установленные приложения."""
        apps = (self.apps_catalog or {}).get("apps", [])
        pairs = []
        for app in apps:
            var = self.app_vars.get(app["key"])
            if var is None:
                continue
            wanted = bool(app.get("available") and app.get("detected"))
            pairs.append((var, wanted))
        self._bulk_set_state = {"vars": pairs, "index": 0}
        self._schedule_render_chunk(self._bulk_set_chunk)

    def _bulk_set_chunk(self) -> None:
        state = getattr(self, "_bulk_set_state", None)
        if state is None or getattr(self, "_closing", False):
            return
        end = min(state["index"] + BULK_SET_PER_TICK, len(state["vars"]))
        while state["index"] < end:
            try:
                var, wanted = state["vars"][state["index"]]
                var.set(wanted)
            except Exception:
                pass
            state["index"] += 1
        if state["index"] < len(state["vars"]):
            self._schedule_render_chunk(self._bulk_set_chunk)
            return
        self._bulk_set_state = None
        settings.set_apps_selection(self._apps_keys())
        self._refresh_apps_selection()

    def _apps_keys(self) -> list:
        """Ключи отмеченных приложений (они же — категории ядра)."""
        return [key for key, var in self.app_vars.items() if var.get()]

    def _refresh_apps_selection(self) -> None:
        """Подписи «выбрано» и «найдено» на панели управления."""
        label = getattr(self, "apps_selected_label", None)
        if label is not None:
            try:
                label.configure(text=i18n.t("apps.selected", len(self._apps_keys())))
            except Exception:
                pass
        self._refresh_apps_totals()

    def _refresh_apps_totals(self) -> None:
        """Суммарный найденный объём по приложениям."""
        label = getattr(self, "apps_total_label", None)
        if label is None:
            return
        total = sum(int((self.scan_results.get(key) or {}).get("total_size") or 0)
                    for key in self.app_vars)
        try:
            label.configure(text=i18n.t("apps.found", core.format_bytes(total)))
        except Exception:
            pass
        for row in self.apps_rows.values():
            try:
                row["info"].configure(text=self._app_info_text(row["app"]))
            except Exception:
                continue

    def _pick_apps_ini(self) -> None:
        """Выбор файла правил вручную (путь запоминается в настройках)."""
        path = filedialog.askopenfilename(
            title=i18n.t("apps.pick_ini"),
            filetypes=[("winapp2", "*.ini"), ("All files", "*.*")])
        if not path:
            return
        settings.set_apps_ini_path(path)
        # Ручной выбор — это явное намерение: встроенная база не должна
        # перекрыть файл, даже если его версия старше.
        settings.set_use_bundled(False)
        def on_done(catalog):
            if (catalog or {}).get("sections"):
                self._append_log(i18n.t("apps.ini_loaded", path))
            else:
                self._append_log(i18n.t("apps.ini_empty", path))
                messagebox.showinfo(i18n.t("apps.ini_bad_title"),
                                    i18n.t("apps.ini_empty", path))
        self._load_apps_catalog(refresh=True, on_done=on_done)

    def _reload_apps(self) -> None:
        """Перечитывает правила (файл могли обновить вручную)."""
        def on_done(catalog):
            self._append_log(i18n.t("apps.source_ini",
                                    (catalog or {}).get("ini_path") or "—"))
        self._load_apps_catalog(refresh=True, on_done=on_done)

    # ------------------------------------------- импорт правил из пакета
    def _import_rules_package(self) -> None:
        """Пакет правил: добавить в базу ТОЛЬКО безопасные разделы."""
        self._pick_rules_package(write=True)

    def _scan_rules_package(self) -> None:
        """Пакет правил: показать, что безопасно, ничего не записывая."""
        self._pick_rules_package(write=False)

    def _pick_rules_package(self, write: bool) -> None:
        path = filedialog.askopenfilename(
            title=i18n.t("apps.import_title" if write else "apps.scan_title"),
            filetypes=[(i18n.t("apps.package_filter"), "*.zip *.ini"),
                       ("ZIP", "*.zip"), ("winapp2", "*.ini"),
                       ("All files", "*.*")])
        if not path:
            return
        self._rules_package_task(path, write)

    def _rules_package_task(self, path: str, write: bool) -> None:
        """Разбор пакета в фоне: zip на десятки мегабайт не должен вешать UI."""
        name = os.path.basename(path) or path
        self._append_log(i18n.t("apps.package_working", name))
        try:
            self.status_label.configure(text=i18n.t("status.rules_package"))
        except Exception:
            pass

        def worker():
            try:
                if write:
                    result = apps_mod.import_rules(path)
                else:
                    result = apps_mod.search_safe_rules(path)
                error = None
            except apps_mod.RulesImportError as exc:
                result, error = None, (exc.code, exc.detail)
            except Exception as exc:  # noqa: BLE001 - внешний файл, падать нельзя
                result, error = None, ("unknown", str(exc))
            # Tk трогаем только в основном потоке.
            self.msg_queue.put(("call", lambda: self._rules_package_done(
                path, write, result, error)))

        threading.Thread(target=worker, daemon=True).start()

    def _package_error_text(self, code: str) -> str:
        key = "apps.package_err." + (code or "unknown")
        text = i18n.t(key)
        # Нет перевода для кода — показываем общий текст, а не ключ.
        return text if text != key else i18n.t("apps.package_err.unknown")

    def _rules_package_done(self, path: str, write: bool,
                            result: dict | None, error) -> None:
        """Показывает отчёт проверки или результат импорта (UI-поток)."""
        try:
            self.status_label.configure(text=i18n.t("status.ready"))
        except Exception:
            pass
        if error is not None:
            code, detail = error
            text = self._package_error_text(code)
            self._append_log("{} {}".format(text, detail).strip())
            messagebox.showinfo(i18n.t("apps.package_error_title"), text)
            return

        result = result or {}
        if not write:
            lines = [i18n.t(
                "apps.package_report",
                files=int(result.get("files") or 0),
                sections=int(result.get("sections") or 0),
                safe=int(result.get("safe") or 0),
                dropped=int(result.get("dropped") or 0))]
            reasons = result.get("reasons") or {}
            if int(result.get("dropped") or 0):
                lines.append(i18n.t(
                    "apps.package_reasons",
                    warning=int(reasons.get("warning") or 0),
                    credentials=int(reasons.get("credentials") or 0),
                    unsafe_path=int(reasons.get("unsafe_path") or 0),
                    empty=int(reasons.get("empty") or 0)))
                names = [name for name, _reason
                         in (result.get("dropped_names") or [])[:6] if name]
                if names:
                    lines.append(i18n.t("apps.package_dropped_list",
                                        ", ".join(names)))
            text = "\n".join(lines)
            self._append_log(i18n.t(
                "apps.package_scan_done",
                safe=int(result.get("safe") or 0),
                dropped=int(result.get("dropped") or 0)))
            messagebox.showinfo(i18n.t("apps.package_report_title"), text)
            return

        if not result.get("changed"):
            dropped = int(result.get("dropped") or 0)
            existing = int(result.get("skipped_existing") or 0)
            if dropped and not existing:
                text = i18n.t("apps.package_no_safe", dropped=dropped)
            else:
                text = i18n.t("apps.package_nothing")
            self._append_log(text)
            messagebox.showinfo(i18n.t("apps.package_imported_title"), text)
            return
        text = i18n.t(
            "apps.package_imported",
            added=int(result.get("added") or 0),
            existing=int(result.get("skipped_existing") or 0),
            dropped=int(result.get("dropped") or 0),
            path=result.get("path") or path)
        self._append_log(i18n.t(
            "apps.package_imported_log",
            added=int(result.get("added") or 0),
            existing=int(result.get("skipped_existing") or 0),
            dropped=int(result.get("dropped") or 0)))
        messagebox.showinfo(i18n.t("apps.package_imported_title"), text)
        self._reload_library()

    # ------------------------------------------- обновление базы правил
    def _rules_busy_ui(self, busy: bool) -> None:
        """Блокирует кнопки базы, пока идёт скачивание."""
        for name in ("update_rules_btn", "bundled_rules_btn",
                     "import_package_btn", "scan_package_btn"):
            widget = getattr(self, name, None)
            if widget is None:
                continue
            try:
                widget.configure(state="disabled" if busy else "normal")
            except Exception:
                pass

    def _rules_error_text(self, code: str) -> str:
        """Перевод кода ошибки загрузки; неизвестный код — общий текст."""
        key = "settings.library_err_" + (code or "unknown")
        text = i18n.t(key)
        if text != key:
            return text
        return i18n.t("apps.rules_update_failed", code or "?")

    def _update_rules_online(self) -> None:
        """Скачать свежую базу сообщества и включить её.

        Скачиваемое проходит filter_safe_rules внутри download_rules:
        Warning=, пароли и опасные пути отбрасываются до записи. Старая
        база не удаляется — файл заменяется атомарно, а встроенная копия
        в Program Files остаётся нетронутой.
        """
        if getattr(self, "_rules_net_busy", False):
            return
        self._rules_net_busy = True
        self._rules_busy_ui(True)
        try:
            self.status_label.configure(text=i18n.t("apps.rules_updating"))
        except Exception:
            pass
        self._append_log(i18n.t("apps.rules_updating"))

        def worker():
            try:
                result = apps_mod.download_rules(record=True)
                error = None
            except apps_mod.RulesDownloadError as exc:
                result, error = None, (exc.code, exc.detail)
            except Exception as exc:  # noqa: BLE001 - сеть не должна ронять окно
                result, error = None, ("unknown", str(exc))
            self.msg_queue.put(("call", lambda: self._rules_update_done(
                result, error)))

        threading.Thread(target=worker, daemon=True).start()

    def _rules_update_done(self, result, error) -> None:
        """Итог обновления: сообщение, перечитывание списков (UI-поток)."""
        self._rules_net_busy = False
        self._rules_busy_ui(False)
        try:
            self.status_label.configure(text=i18n.t("status.ready"))
        except Exception:
            pass
        if error is not None:
            code, detail = error
            text = self._rules_error_text(code)
            self._append_log("{} {}".format(text, detail).strip())
            messagebox.showinfo(i18n.t("apps.rules_update_title"), text)
            return

        result = result or {}
        version = settings.get_rules_version() or "?"
        dropped = int(result.get("dropped") or 0)
        self._append_log(i18n.t("apps.rules_updated_log",
                                version=version, dropped=dropped))

        def on_done(catalog):
            sections = int((catalog or {}).get("sections") or 0)
            text = i18n.t("apps.rules_updated", sections=sections,
                          version=version, dropped=dropped)
            self._append_log(text)
            try:
                messagebox.showinfo(
                    i18n.t("apps.rules_update_title"), text)
            except Exception:
                pass

        self._reload_library(on_done=on_done)

    def _use_bundled_rules(self) -> None:
        """Вернуть встроенную безопасную базу (файлы пользователя не трогаем)."""
        try:
            apps_mod.use_bundled_rules()
        except apps_mod.RulesImportError:
            text = i18n.t("apps.bundled_missing")
            self._append_log(text)
            messagebox.showinfo(i18n.t("apps.rules_update_title"), text)
            return
        except Exception as exc:  # noqa: BLE001 - настройки могут быть заняты
            self._append_log(str(exc))
            return

        def on_done(catalog):
            sections = int((catalog or {}).get("sections") or 0)
            self._append_log(i18n.t("apps.rules_bundled_on",
                                    sections=sections))

        self._reload_library(on_done=on_done)

    def _reload_library(self, on_done=None) -> None:
        """Перечитывает базу правил во всех местах, где она показана.

        Кэш сбрасывается, после чего один асинхронный разбор обслуживает и
        вкладку приложений, и все блоки библиотеки — без зависания интерфейса.
        """
        apps_mod.reset_cache()
        self._load_apps_catalog(refresh=True, on_done=on_done)
        for scope, state in self._lib_blocks.items():
            state["loaded"] = False
            state["catalog"] = None
            state["loading"] = False
            self._load_library(scope)

    def _restart_app(self) -> None:
        """
        Перезапуск без повышения прав.

        Нужен после обновления базы правил: списки перечитываются и так, но
        новая база может принести разделы, которых в текущей сессии не было.
        Мьютекс отдаём до запуска копии — иначе новая увидит занятое имя,
        завершится, и окон не останется ни у кого.
        """
        released = core.release_single_instance()
        try:
            if getattr(sys, "frozen", False):
                argv = [sys.executable]
                cwd = os.path.dirname(sys.executable)
            else:
                entry = sys.argv[0] if sys.argv and sys.argv[0] else __file__
                argv = [sys.executable, os.path.abspath(entry)]
                cwd = os.path.dirname(os.path.abspath(entry))
            # argv — список из интерпретатора и пути этого же файла, оболочка
            # не участвует; пользовательских строк здесь нет.
            # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-tainted-env-args.dangerous-subprocess-use-tainted-env-args
            subprocess.Popen(argv, cwd=cwd or None, close_fds=True)
        except Exception as exc:
            if released:
                core.acquire_single_instance()
            self._append_log(i18n.t("log.restart_failed") + repr(exc))
            return
        if core.wait_for_other_instance(5.0):
            self._on_close()
        else:
            if released:
                core.acquire_single_instance()
            self._append_log(i18n.t("log.restart_failed"))

    def _action_keys(self) -> list:
        """Что чистить: все отмеченные категории вкладки «Очистка».

        Отдельной вкладки приложений больше нет — winapp2-категории — такие
        же строки в общем списке, как и системные, поэтому они уже
        входят в _selected_keys() через self.vars/app_vars.
        """
        return self._selected_keys() + self._apps_keys()

    def _on_warn_category(self, key: str, var: tk.BooleanVar) -> None:
        """
        Включение категории с заметными последствиями (кэш шейдеров):
        спрашиваем подтверждение один раз за сессию, при отказе возвращаем
        галочку в выключенное состояние. Тексты берутся по ключу категории,
        поэтому новая «рискованная» категория требует только двух строк в i18n.
        """
        if self._suppress_warn or not var.get() or key in self._warned_categories:
            return
        title = i18n.t("dlg.warn_{}_title".format(key))
        text = i18n.t("dlg.warn_{}_text".format(key))
        if title == "dlg.warn_{}_title".format(key):
            return  # предупреждения для этой категории не описаны
        if messagebox.askyesno(title, text, icon="warning", default="no"):
            self._warned_categories.add(key)
        else:
            var.set(False)

    def _on_browser_opt(self, key: str, sub: dict, var: tk.BooleanVar) -> None:
        """
        Сохраняет выбор под-опции и, если пользователь ВКЛЮЧАЕТ опцию,
        затрагивающую личные данные, спрашивает подтверждение. При отказе —
        возвращает галочку в исходное (выключенное) состояние.
        """
        if var.get() and core.is_browser_suboption_caution(sub):
            if not messagebox.askyesno(
                    i18n.t("dlg.browser_opt_title"),
                    i18n.t("dlg.browser_opt_text", i18n.fld(sub, "title"))):
                var.set(False)
        # Сохраняем актуальный набор и сбрасываем кэш анализа этой категории,
        # чтобы следующий «Анализ»/«Очистить» пересчитал размер под новый выбор.
        current = {sk for sk, v in self.browser_opt.get(key, {}).items() if v.get()}
        settings.set_browser_options(key, current)
        if getattr(self, "scan_results", None):
            self.scan_results.pop(key, None)

    def _browser_selected_map(self) -> dict:
        """
        Собирает {ключ_браузера: множество включённых под-опций} из текущих
        галочек интерфейса — для передачи в ядро при сканировании/очистке.
        """
        result = {}
        for key in core.BROWSER_KEYS:
            if key in self.vars:  # браузер присутствует в списке категорий
                options = self.browser_opt.get(key)
                if options:
                    result[key] = {sk for sk, v in options.items() if v.get()}
                else:
                    # Панель под-опций ещё не построена (например, строку
                    # браузера пересоздали): берём сохранённый выбор, иначе
                    # пустой набор означал бы «не чистить ничего».
                    result[key] = settings.get_browser_options(key)
        return result

    def _build_winsxs_tab(self, parent):
        """Панель модуля WinSxS: заголовок с объяснением и сам блок DISM."""
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10)
        head.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 6))
        ctk.CTkLabel(head, text=i18n.t("winsxs.title"),
                     font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=COLOR_TEXT).pack(anchor="w", padx=14, pady=(12, 2))
        ctk.CTkLabel(head, text=i18n.t("winsxs.hint"),
                     font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                     wraplength=640, justify="left").pack(
            anchor="w", padx=14, pady=(0, 12))

        body = ctk.CTkFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10)
        body.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self._build_winsxs_block(body, with_title=False)

        # Что именно произойдёт — коротко, перед потенциально долгой операцией.
        notes = ctk.CTkFrame(parent, fg_color="transparent")
        notes.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 10))
        for text in ("winsxs.b1", "winsxs.b2", "winsxs.b3"):
            ctk.CTkLabel(notes, text="· " + i18n.t(text),
                         font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                         anchor="w", justify="left", wraplength=620).pack(
                fill="x", padx=6, pady=1)

    def _build_winsxs_block(self, parent, with_title: bool = True):
        """Блок «Хранилище компонентов (WinSxS)»."""
        box = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=10)
        box.pack(fill="x", padx=14, pady=(12, 12))

        if with_title:
            head = ctk.CTkFrame(box, fg_color="transparent")
            head.pack(fill="x", padx=12, pady=(10, 0))

            ctk.CTkLabel(head, text=i18n.t("winsxs.title"),
                         font=ctk.CTkFont(size=13, weight="bold"),
                         text_color=COLOR_TEXT).pack(side="left")

            ctk.CTkLabel(head, text=i18n.t("winsxs.sub"),
                         font=ctk.CTkFont(size=10),
                         text_color=COLOR_MUTED).pack(side="left", padx=(8, 0))

        # Главный ответ на вопрос «надо чистить или нет».
        self.winsxs_state = ctk.CTkLabel(
            box, text=i18n.t("winsxs.state_unknown"),
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=COLOR_MUTED, anchor="w", justify="left")
        self.winsxs_state.pack(fill="x", padx=12, pady=(6, 0))

        self.winsxs_detail = ctk.CTkLabel(
            box, text=i18n.t("winsxs.hint"),
            font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
            anchor="w", justify="left", wraplength=520)
        self.winsxs_detail.pack(fill="x", padx=12, pady=(3, 0))

        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(8, 8))

        self.winsxs_check_btn = ctk.CTkButton(
            row, text=i18n.t("winsxs.check"), width=120, height=30,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self.on_winsxs_check)
        self.winsxs_check_btn.pack(side="left")

        self.winsxs_clean_btn = ctk.CTkButton(
            row, text=i18n.t("winsxs.clean"), width=160, height=30,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=COLOR_GREEN, hover_color=COLOR_GREEN_HOVER,
            state="disabled", command=self.on_winsxs_clean)
        self.winsxs_clean_btn.pack(side="left", padx=(8, 0))

        # Полоса прогресса DISM: показывается только во время операции,
        # чтобы в спокойном состоянии не выглядела как ещё один орган управления.
        self.winsxs_progress = ctk.CTkProgressBar(
            box, height=6, corner_radius=3, progress_color=COLOR_ACCENT)
        self.winsxs_progress.set(0)

        # Состояние могло быть получено до перерисовки интерфейса
        # (например, при смене языка) — восстанавливаем подписи.
        self._render_winsxs_report()

    # ============================================= ВКЛАДКА «УСТАНОВКА»
    def _build_install_tab(self, parent):
        """Вкладка установки программ (прямая установка, без winget).

        Слева — постоянная колонка наборов популярных программ, справа —
        поиск и найденные пакеты. Правая часть построена на grid с одной
        «резиновой» строкой (список пакетов), поэтому при любом размере окна
        верхняя и нижняя панели остаются целиком видимыми.
        """
        parent.grid_columnconfigure(0, weight=0, minsize=380)
        parent.grid_columnconfigure(1, weight=1)
        # Растягивается только строка со списком пакетов: панель поиска
        # и нижняя панель при уменьшении окна остаются целиком видимыми.
        parent.grid_rowconfigure(0, weight=0)
        parent.grid_rowconfigure(1, weight=1, minsize=110)
        parent.grid_rowconfigure(2, weight=0)

        # --- Левая колонка: наборы популярных программ (список столбиком) ---
        # Пользователь сам решает, что ставить: строка набора открывает окно
        # с галочками, а не ставит весь набор целиком.
        left = ctk.CTkFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10)
        left.grid(row=0, column=0, rowspan=3, sticky="nsew",
                  padx=(10, 6), pady=10)
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=1)

        left_head = ctk.CTkFrame(left, fg_color="transparent")
        left_head.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        ctk.CTkLabel(left_head, text=i18n.t("presets.title"),
                     font=ctk.CTkFont(size=14, weight="bold"),
                     text_color=COLOR_TEXT, height=22).pack(anchor="w")
        ctk.CTkLabel(left_head, text=i18n.t("presets.subtitle"),
                     font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                     justify="left", anchor="w", wraplength=330, height=16
                     ).pack(anchor="w", pady=(1, 0))

        self.presets_list = ctk.CTkScrollableFrame(
            left, fg_color=COLOR_BG, corner_radius=10,
            scrollbar_button_color=COLOR_CARD_2,
            scrollbar_button_hover_color=COLOR_ACCENT)
        self.presets_list.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 4))

        # Строка набора: название, счётчик и кнопка, ниже — какие программы внутри.
        self.preset_buttons = {}
        for preset in inst.APP_PRESETS:
            row = ctk.CTkFrame(self.presets_list, fg_color=COLOR_CARD,
                               corner_radius=8)
            row.pack(fill="x", padx=2, pady=2)
            row.grid_columnconfigure(0, weight=1)

            ctk.CTkLabel(row, text=i18n.fld(preset, "title"),
                         font=ctk.CTkFont(size=12, weight="bold"),
                         text_color=COLOR_TEXT, anchor="w", height=20
                         ).grid(row=0, column=0, sticky="w", padx=(10, 6),
                                pady=(4, 0))

            ctk.CTkLabel(row,
                         text=i18n.t("presets.count", len(preset["packages"])),
                         font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
                         anchor="e", height=20
                         ).grid(row=0, column=1, sticky="e",
                                padx=(0, 8), pady=(4, 0))

            button = ctk.CTkButton(
                row, text=i18n.t("presets.choose"), width=86, height=24,
                font=ctk.CTkFont(size=11, weight="bold"),
                fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
                command=lambda p=preset: self.on_install_preset(p))
            button.grid(row=0, column=2, sticky="e", padx=(0, 8), pady=(4, 0))
            self.preset_buttons[preset["key"]] = button

            ctk.CTkLabel(row, text=i18n.fld(preset, "desc"),
                         font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
                         justify="left", anchor="w", wraplength=340, height=16
                         ).grid(row=1, column=0, columnspan=3, sticky="w",
                                padx=10, pady=(0, 4))

        # Быстрая установка Visual C++ Redistributable (все версии, x86 и x64).
        vc_box = ctk.CTkFrame(left, fg_color="transparent")
        vc_box.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 8))
        vc_box.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(vc_box, text=i18n.t("vc.label"),
                     font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
                     justify="left", anchor="w", wraplength=330, height=15
                     ).grid(row=0, column=0, sticky="w")
        self.vc_btn = ctk.CTkButton(
            vc_box, text=i18n.t("btn.install_vc"), height=30,
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self.on_install_vc)
        self.vc_btn.grid(row=1, column=0, sticky="ew", pady=(4, 0))

        # --- Правая часть: поиск ---
        top = ctk.CTkFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10)
        top.grid(row=0, column=1, sticky="ew", padx=(0, 10), pady=(10, 6))
        top.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(top, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        head.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(head, text=i18n.t("install.title"),
                     font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=COLOR_TEXT).grid(row=0, column=0, sticky="w")

        # Статус установщика — под заголовком: рядом с ним он не помещался
        # в узкую колонку и заголовок обрезался.
        self.installer_label = ctk.CTkLabel(head, text="", font=ctk.CTkFont(size=11))
        self.installer_label.grid(row=1, column=0, sticky="w", pady=(2, 0))

        search_row = ctk.CTkFrame(top, fg_color="transparent")
        search_row.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 10))
        search_row.grid_columnconfigure(0, weight=1)

        self.search_entry = ctk.CTkEntry(
            search_row, placeholder_text=i18n.t("install.search_ph"),
            font=ctk.CTkFont(size=13))
        self.search_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.search_entry.bind("<Return>", lambda e: self.on_search())

        self.search_btn = ctk.CTkButton(search_row, text=i18n.t("btn.search"),
                                        width=110, height=32,
                                        font=ctk.CTkFont(size=12, weight="bold"),
                                        fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
                                        command=self.on_search)
        self.search_btn.grid(row=0, column=1, padx=(0, 8))

        self.upgrade_all_btn = ctk.CTkButton(
            search_row, text=i18n.t("btn.upgrade_all"), width=150, height=32,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=COLOR_GREEN, hover_color=COLOR_GREEN_HOVER,
            command=self.on_upgrade_all)
        self.upgrade_all_btn.grid(row=0, column=2)

        # Проверка готовности установщика выполняется в фоне один раз за сеанс:
        # при смене языка интерфейс перерисовывается, а результат сохраняется.
        if self.installer_available is None:
            self.installer_label.configure(text=i18n.t("installer.checking"),
                                        text_color=COLOR_MUTED)
            threading.Thread(target=self._check_installer_worker, daemon=True).start()
        else:
            self._refresh_installer_label()

        # --- Средняя панель: результаты поиска (кликабельный список) ---
        mid = ctk.CTkFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10)
        mid.grid(row=1, column=1, sticky="nsew", padx=(0, 10), pady=6)
        mid.grid_columnconfigure(0, weight=1)
        mid.grid_rowconfigure(1, weight=1)

        title_row = ctk.CTkFrame(mid, fg_color="transparent")
        title_row.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 4))
        ctk.CTkLabel(title_row, text=i18n.t("install.results"),
                     font=ctk.CTkFont(size=14, weight="bold"),
                     text_color=COLOR_TEXT).pack(side="left")
        self.results_count = ctk.CTkLabel(title_row, text="", font=ctk.CTkFont(size=11),
                                          text_color=COLOR_MUTED)
        self.results_count.pack(side="left", padx=(8, 0))

        self.results_scroll = ctk.CTkScrollableFrame(
            mid, fg_color=COLOR_BG, corner_radius=10,
            scrollbar_button_color=COLOR_CARD_2,
            scrollbar_button_hover_color=COLOR_ACCENT)
        self.results_scroll.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 10))
        self.results_scroll.grid_columnconfigure(0, minsize=40)
        self.results_scroll.grid_columnconfigure(1, weight=3)
        self.results_scroll.grid_columnconfigure(2, weight=4)
        self.results_scroll.grid_columnconfigure(3, minsize=90)

        self._clear_results(i18n.t("install.hint"))

        # --- Нижняя панель: выбранный пакет + действия ---
        bot = ctk.CTkFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10)
        bot.grid(row=2, column=1, sticky="ew", padx=(0, 10), pady=(6, 10))
        bot.grid_columnconfigure(0, weight=1)

        row1 = ctk.CTkFrame(bot, fg_color="transparent")
        row1.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 4))
        row1.grid_columnconfigure(0, weight=1)

        self.pkg_label = ctk.CTkLabel(
            row1, text=i18n.t("pkg.not_selected"),
            font=ctk.CTkFont(size=11), text_color=COLOR_MUTED, anchor="w")
        self.pkg_label.grid(row=0, column=0, sticky="w")

        self.install_pkg_btn = ctk.CTkButton(
            row1, text=i18n.t("btn.install"), width=130, height=32,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            state="disabled", command=self.on_install_pkg)
        self.install_pkg_btn.grid(row=0, column=1, padx=(8, 6))

        self.upgrade_pkg_btn = ctk.CTkButton(
            row1, text=i18n.t("btn.upgrade"), width=130, height=32,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=COLOR_GREEN, hover_color=COLOR_GREEN_HOVER,
            state="disabled", command=self.on_upgrade_pkg)
        self.upgrade_pkg_btn.grid(row=0, column=2)

        # Строка ручного ввода: номер из списка или ID пакета.
        row2 = ctk.CTkFrame(bot, fg_color="transparent")
        row2.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 4))
        row2.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(row2, text=i18n.t("pkg.number"),
                     font=ctk.CTkFont(size=12),
                     text_color=COLOR_MUTED).grid(row=0, column=0, padx=(0, 8))

        self.pkg_entry = ctk.CTkEntry(row2, placeholder_text=i18n.t("pkg.entry_ph"),
                                      font=ctk.CTkFont(size=12))
        self.pkg_entry.grid(row=0, column=1, sticky="ew")
        self.pkg_entry.bind("<Return>", lambda e: self.on_select_pkg())

        self.select_btn = ctk.CTkButton(row2, text=i18n.t("btn.select"), width=90, height=28,
                                        font=ctk.CTkFont(size=12),
                                        fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                                        command=self.on_select_pkg)
        self.select_btn.grid(row=0, column=2, padx=(8, 0))

        self.install_status = ctk.CTkLabel(
            bot, text=i18n.t("status.ready"), font=ctk.CTkFont(size=11),
            text_color=COLOR_MUTED, anchor="w")
        self.install_status.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 8))

        # Панель могли открыть во время операции — сразу выставляем блокировку.
        self._apply_installer_buttons(self.running)

    # =========================================== ВКЛАДКА «ОПТИМИЗАЦИЯ»
    def _build_optimize_tab(self, parent):
        """Вкладка оптимизации Windows 10/11 (безопасные, обратимые настройки)."""
        parent.grid_columnconfigure(0, weight=0, minsize=400)
        parent.grid_columnconfigure(1, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        # Кнопки «↩» пересоздаются вместе с карточками.
        self._undo_buttons = {}

        # --- Левая панель: список оптимизаций ---
        panel = ctk.CTkScrollableFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10)
        panel.grid(row=0, column=0, sticky="nsew", padx=(10, 8), pady=10)

        ctk.CTkLabel(panel, text=i18n.t("opt.title"),
                     font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=COLOR_TEXT).pack(anchor="w", padx=6, pady=(4, 8))
        ctk.CTkLabel(panel, text=i18n.t("opt.note"),
                     font=ctk.CTkFont(size=11),
                     text_color=COLOR_MUTED, justify="left", anchor="w"
                     ).pack(anchor="w", padx=6, pady=(0, 8))

        groups = {}
        for item in opt.OPTIMIZATIONS:
            groups.setdefault(item.get("group", "basics"), []).append(item)
        for group_key, items in groups.items():
            title = opt.opt_group_title(group_key)
            ctk.CTkLabel(panel, text=title.upper(),
                         font=ctk.CTkFont(size=11, weight="bold"),
                         text_color=COLOR_ACCENT
                         ).pack(anchor="w", padx=6, pady=(10, 4))
            for item in items:
                var = tk.BooleanVar(value=item["key"] in opt.SAFE_DEFAULT_KEYS)
                self.opt_vars[item["key"]] = var
                card = ctk.CTkFrame(panel, fg_color=COLOR_CARD, corner_radius=10)
                card.pack(fill="x", padx=4, pady=3)
                top = ctk.CTkFrame(card, fg_color="transparent")
                top.pack(fill="x", padx=10, pady=(6, 0))
                badge = i18n.t("opt.badge_admin") if item["admin"] else ""
                # Галочка без текста + отдельная подпись с переносом строк:
                # у CTkCheckBox нет wraplength, и длинные названия обрезались.
                check = ctk.CTkCheckBox(top, text="", width=20, variable=var,
                                        checkbox_width=20, checkbox_height=20,
                                        fg_color=COLOR_ACCENT,
                                        hover_color=COLOR_ACCENT_HOVER)
                check.pack(side="left", anchor="n")
                title_label = ctk.CTkLabel(
                    top, text=i18n.fld(item, "title") + badge,
                    font=ctk.CTkFont(size=13), text_color=COLOR_TEXT,
                    justify="left", anchor="w", wraplength=305)
                title_label.pack(side="left", fill="x", expand=True, padx=(6, 0))
                title_label.bind("<Button-1>",
                                 lambda event, v=var: v.set(not v.get()))
                # Кнопка отката есть только у пунктов, для которых сохранён
                # снимок: «отменять» то, что не менялось, нечего.
                undo_btn = ctk.CTkButton(
                    top, text=i18n.t("btn.undo_item"), width=26, height=22,
                    font=ctk.CTkFont(size=11), fg_color=COLOR_CARD_2,
                    hover_color=COLOR_WARN, corner_radius=6,
                    command=lambda k=item["key"]: self.on_undo_item(k))
                self._undo_buttons[item["key"]] = undo_btn
                if opt.journal_has(item["key"]):
                    undo_btn.pack(side="right", padx=(4, 0), pady=(1, 0))
                ctk.CTkLabel(card, text=i18n.fld(item, "desc"),
                             font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                             justify="left", anchor="w", wraplength=300
                             ).pack(anchor="w", padx=12, pady=(2, 6))

        buttons = ctk.CTkFrame(panel, fg_color="transparent")
        buttons.pack(fill="x", padx=4, pady=(10, 6))
        ctk.CTkButton(buttons, text=i18n.t("btn.mark_safe"), width=155, height=30,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      command=lambda: self._set_opt_defaults()).pack(side="left")
        ctk.CTkButton(buttons, text=i18n.t("btn.clear_all"), width=110, height=30,
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      command=lambda: self._set_all_opt(False)).pack(side="left", padx=6)

        ctk.CTkLabel(panel, text=i18n.t("opt.undo_hint"),
                     font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
                     justify="left", anchor="w", wraplength=360
                     ).pack(anchor="w", padx=10, pady=(0, 8))

        # --- Правая панель: разбор системы и управление ---
        right = ctk.CTkFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10)
        right.grid(row=0, column=1, sticky="nsew", padx=(0, 10), pady=10)

        self._build_diag_card(right)

        ctk.CTkLabel(right, text=i18n.t("opt.control"),
                     font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=COLOR_TEXT).pack(anchor="w", padx=14, pady=(12, 8))

        info = opt.get_windows_info()
        self.opt_os_label = ctk.CTkLabel(
            right, text=i18n.t("opt.os", info["display"], info["build"],
                               info["edition"] or "—"),
            font=ctk.CTkFont(size=12), text_color=COLOR_MUTED)
        self.opt_os_label.pack(anchor="w", padx=14, pady=(0, 4))

        ctk.CTkLabel(right,
                     text=i18n.t("opt.admin_note"),
                     font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                     justify="left", anchor="w").pack(anchor="w", padx=14, pady=(0, 8))

        btn_frame = ctk.CTkFrame(right, fg_color="transparent")
        btn_frame.pack(fill="x", padx=14, pady=(4, 6))
        self.opt_apply_btn = ctk.CTkButton(
            btn_frame, text=i18n.t("btn.apply"), height=38,
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color=COLOR_GREEN, hover_color=COLOR_GREEN_HOVER,
            command=self.on_optimize)
        self.opt_apply_btn.pack(fill="x")

        # Точка восстановления: создаётся через PowerShell Checkpoint-Computer.
        # Безопасная операция — ставим под «Применить» нейтральным цветом:
        # в одну строку две кнопки не помещались и вторая обрезалась.
        self.opt_restore_btn = ctk.CTkButton(
            btn_frame, text=i18n.t("btn.restore_point"), height=34,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
            command=self.on_create_restore_point)
        self.opt_restore_btn.pack(fill="x", pady=(8, 0))

        # Откат: снимки реестра и список точек восстановления в одном окне.
        # Это третья кнопка подряд, поэтому цвет нейтральный: разрушительного
        # действия здесь нет — только возврат к прежнему состоянию.
        self.opt_rollback_btn = ctk.CTkButton(
            btn_frame, text=i18n.t("btn.rollback"), height=34,
            font=ctk.CTkFont(size=12, weight="bold"),
            fg_color=COLOR_CARD, hover_color=COLOR_VIOLET,
            command=self.on_rollback)
        self.opt_rollback_btn.pack(fill="x", pady=(8, 0))
        self._refresh_rollback_button()

        self.opt_status = ctk.CTkLabel(right, text=i18n.t("status.ready"),
                                       font=ctk.CTkFont(size=12),
                                       text_color=COLOR_MUTED)
        self.opt_status.pack(anchor="w", padx=14, pady=(8, 4))

        self.opt_progress = ctk.CTkProgressBar(right, height=12, corner_radius=6,
                                               progress_color=COLOR_ACCENT)
        self.opt_progress.set(0)
        self.opt_progress.pack(fill="x", padx=14, pady=(4, 8))

        # Живой список: что применяется сейчас и что получилось с каждым пунктом.
        # Показывается только во время и после прогона, чтобы не занимать место зря.
        self.opt_live = ctk.CTkScrollableFrame(right, fg_color=COLOR_CARD,
                                               corner_radius=10, height=190)
        self.opt_live_title = ctk.CTkLabel(self.opt_live,
                                           text=i18n.t("opt.live_title"),
                                           font=ctk.CTkFont(size=11, weight="bold"),
                                           text_color=COLOR_ACCENT)
        self.opt_live_title.pack(anchor="w", padx=4, pady=(2, 4))
        self.opt_rows = {}
        self._opt_live_visible = False

        # Отдельного «Совета» про запуск от администратора здесь больше нет:
        # ровно то же сказано строкой выше (opt.admin_note), а место в панели
        # нужно карточке разбора — при минимальном размере окна подсказка
        # обрезалась последней.

        # Первый разбор запускаем сами: пользователь должен увидеть вердикт,
        # не нажимая ничего. При смене языка отчёт уже есть — его перерисуем
        # в _build_diag_card, повторно измерять систему не нужно.
        if self._diag_report is None:
            self.after(350, self._run_diagnose)

    # --------------------------------------- разбор «почему тормозит»
    def _build_diag_card(self, parent):
        """Карточка разбора: балл, вердикт, причины и кнопки.

        Показывает не «найдено 1234 проблемы», а конкретные измерения:
        сколько программ в автозагрузке, сколько места на диске, сколько
        занято ОЗУ. Поэтому вердикт можно проверить, а не принять на веру.
        """
        card = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=10)
        card.pack(fill="x", padx=14, pady=(12, 4))

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=12, pady=(8, 0))
        ctk.CTkLabel(head, text=i18n.t("diag.title"),
                     font=ctk.CTkFont(size=10, weight="bold"),
                     text_color=COLOR_VIOLET).pack(side="left")
        self.diag_run_btn = ctk.CTkButton(
            head, text=i18n.t("diag.run"), width=84, height=24,
            font=ctk.CTkFont(size=11), fg_color=COLOR_CARD_2,
            hover_color=COLOR_ACCENT, command=self._run_diagnose)
        self.diag_run_btn.pack(side="right")

        score_row = ctk.CTkFrame(card, fg_color="transparent")
        score_row.pack(fill="x", padx=12, pady=(4, 0))
        self.diag_score = ctk.CTkLabel(score_row, text="—",
                                       font=ctk.CTkFont(size=26, weight="bold"),
                                       text_color=COLOR_MUTED)
        self.diag_score.pack(side="left")
        self.diag_verdict = ctk.CTkLabel(
            score_row, text=i18n.t("diag.idle"),
            font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
            justify="left", anchor="w", wraplength=260)
        self.diag_verdict.pack(side="left", padx=(8, 0), pady=(8, 0))

        self.diag_bar = ctk.CTkProgressBar(card, height=6, corner_radius=3,
                                           fg_color=COLOR_CARD_2,
                                           progress_color=COLOR_VIOLET)
        self.diag_bar.set(0)
        self.diag_bar.pack(fill="x", padx=12, pady=(6, 6))

        # Список причин пересобирается при каждом замере.
        self.diag_causes = ctk.CTkFrame(card, fg_color="transparent")
        self.diag_causes.pack(fill="x", padx=12)

        self.diag_delta = ctk.CTkLabel(card, text="",
                                       font=ctk.CTkFont(size=11, weight="bold"),
                                       text_color=COLOR_MINT, anchor="w")

        self.diag_fix_btn = ctk.CTkButton(
            card, text=i18n.t("diag.fix_none"), height=28,
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color=COLOR_CARD_2, hover_color=COLOR_ACCENT, state="disabled",
            command=self._apply_diag_fixes)
        self.diag_fix_btn.pack(fill="x", padx=12, pady=(6, 10))

        if self._diag_report:
            self._render_diag(self._diag_report)

    def _run_diagnose(self):
        """Запускает измерение системы в фоне."""
        if self._diag_busy or getattr(self, "diag_score", None) is None:
            return
        self._diag_busy = True
        try:
            self.diag_run_btn.configure(state="disabled")
            self.diag_verdict.configure(text=i18n.t("diag.scanning"),
                                        text_color=COLOR_MUTED)
        except Exception:
            pass
        threading.Thread(target=self._diagnose_worker, daemon=True).start()

    def _diagnose_worker(self):
        """Фоновый разбор: Tk не трогает, только кладёт отчёт в очередь."""
        try:
            # with_junk: заодно считаем, сколько мусора можно освободить.
            # Чтение каталогов ограничено по времени, поэтому разбор не
            # растягивается даже на машине с гигантским кэшем обновлений.
            report = diag.diagnose(with_junk=True)
        except Exception as exc:  # noqa: BLE001 - разбор не должен ронять окно
            report = {"score": 0, "verdict": "bad", "causes": [], "fixes": [],
                      "metrics": {}, "ok": False, "error": repr(exc)}
        self.msg_queue.put(("diag_report", report))

    def _render_diag(self, report):
        """Перерисовывает карточку по готовому отчёту."""
        if getattr(self, "diag_score", None) is None:
            return
        self._diag_busy = False
        self._diag_report = report
        try:
            self.diag_run_btn.configure(state="normal", text=i18n.t("diag.run"))
        except Exception:
            pass

        score = int(report.get("score") or 0)
        verdict = report.get("verdict") or "bad"
        color = DIAG_VERDICT_COLORS.get(verdict, COLOR_MUTED)
        self.diag_score.configure(text=str(score), text_color=color)
        self.diag_verdict.configure(
            text=i18n.t("diag.verdict_" + verdict), text_color=color)
        # Полоса едет к баллу плавно — тем же твином, что и полосы рельса.
        try:
            self.diag_bar.configure(progress_color=color)
        except Exception:
            pass
        self._tween_bar(self.diag_bar, score / 100.0)

        for child in self.diag_causes.winfo_children():
            child.destroy()
        causes = report.get("causes") or []
        if not causes:
            ctk.CTkLabel(self.diag_causes, text=i18n.t("diag.no_causes"),
                         font=ctk.CTkFont(size=11),
                         text_color=COLOR_MINT).pack(anchor="w")
        else:
            # Больше четырёх строк карточка не читается — остальное считаем.
            for cause in causes[:4]:
                row = ctk.CTkFrame(self.diag_causes, fg_color="transparent")
                row.pack(fill="x", pady=1)
                ctk.CTkLabel(
                    row, text="•", width=10, font=ctk.CTkFont(size=12),
                    text_color=DIAG_SEVERITY_COLORS.get(
                        cause.get("severity"), COLOR_MUTED)
                ).pack(side="left", anchor="n")
                ctk.CTkLabel(
                    row, text=self._diag_cause_text(cause), anchor="w",
                    justify="left", wraplength=290,
                    font=ctk.CTkFont(size=11),
                    text_color=COLOR_TEXT if cause.get("severity") != "low"
                    else COLOR_MUTED
                ).pack(side="left", fill="x", expand=True)
            if len(causes) > 4:
                ctk.CTkLabel(self.diag_causes,
                             text=i18n.t("diag.more", n=len(causes) - 4),
                             font=ctk.CTkFont(size=11),
                             text_color=COLOR_MUTED).pack(anchor="w", padx=(16, 0))
        # Мусор — не галочка оптимизации, поэтому кнопка «Отметить
        # исправления» его не отмечает. Показываем подсказку при любом
        # измеренном мусоре, даже если его мало для отдельной причины:
        # пользователь должен видеть, что его можно убрать, и иметь
        # одну кнопку, которая ведёт прямо к нужным категориям.
        metrics = report.get("metrics") or {}
        junk_size = int(metrics.get("junk_size") or 0)
        if junk_size > 0:
            junk_row = ctk.CTkFrame(self.diag_causes, fg_color="transparent")
            junk_row.pack(fill="x", padx=(16, 0), pady=(3, 0))
            ctk.CTkLabel(junk_row, text=i18n.t("diag.junk_hint"),
                         font=ctk.CTkFont(size=10, weight="bold"),
                         text_color=COLOR_MUTED, anchor="w").pack(anchor="w")
            places = metrics.get("junk_places") or []
            # Две записи «temp» (%TEMP% и Windows\Temp) — одно место
            # в глазах пользователя, поэтому складываем их перед max().
            totals = {}
            for place in places:
                if not place:
                    continue
                label = str(place[0])
                totals[label] = totals.get(label, 0) + int(place[1] or 0)
            if totals:
                label, top_size = max(totals.items(), key=lambda item: item[1])
                place_text = i18n.t("diag.junk_place_" + label)
                if place_text.startswith("diag.junk_place_"):
                    place_text = label
                ctk.CTkLabel(junk_row,
                             text=i18n.t("diag.junk_top", place=place_text,
                                         size=core.format_bytes(top_size)),
                             font=ctk.CTkFont(size=10),
                             text_color=COLOR_MUTED, anchor="w",
                             justify="left", wraplength=270
                             ).pack(anchor="w")
            ctk.CTkButton(junk_row, text=i18n.t("diag.junk_action"),
                          height=24, font=ctk.CTkFont(size=10, weight="bold"),
                          fg_color=COLOR_CARD_2, hover_color=COLOR_ACCENT,
                          command=self._jump_to_junk
                          ).pack(anchor="w", pady=(4, 0))

        fixes = report.get("fixes") or []
        if fixes:
            self.diag_fix_btn.configure(text=i18n.t("diag.fix", n=len(fixes)),
                                        state="normal")
        else:
            self.diag_fix_btn.configure(text=i18n.t("diag.fix_none"),
                                        state="disabled")

        # «Было → стало» показываем только если балл реально изменился
        # после применения оптимизаций.
        baseline = self._diag_baseline
        if baseline is not None and score != baseline:
            diff = score - baseline
            self.diag_delta.configure(
                text=i18n.t("diag.delta", old=baseline, new=score,
                            sign="+" if diff > 0 else "−", diff=abs(diff)),
                # Рост — мятный, падение — предупреждающий: цвет должен
                # совпадать со знаком, а не быть всегда «хорошим».
                text_color=COLOR_MINT if diff > 0 else COLOR_WARN)
            if not self.diag_delta.winfo_ismapped():
                self.diag_delta.pack(fill="x", padx=12, pady=(0, 2),
                                     before=self.diag_fix_btn)

    def _diag_cause_text(self, cause) -> str:
        """Текст причины на текущем языке с подставленными измерениями."""
        key = cause.get("key") or ""
        value = dict(cause.get("value") or {})
        if key == "disk_low":
            value["free"] = core.format_bytes(int(value.get("free") or 0))
            value["pct"] = int(round(float(value.get("pct") or 0)))
        elif key == "ram_full":
            value["pct"] = int(value.get("pct") or 0)
        elif key == "junk":
            # Байты в человекочитаемый вид: «3.20 ГБ» вместо «3435973836».
            value["size"] = core.format_bytes(int(value.get("size") or 0))
            value["count"] = int(value.get("count") or 0)
        elif key == "power":
            plan = value.get("plan") or "other"
            value["plan"] = i18n.t("diag.plan_" + plan)
        return i18n.t("diag.cause_" + key, **value)

    def _apply_diag_fixes(self):
        """Отмечает галочки тех оптимизаций, которые закрывают причины.

        Ничего не применяет: пользователь видит список, проверяет его и сам
        нажимает «Применить выбранное» — как и с любым другим пунктом.
        """
        fixes = diag.fix_keys(self._diag_report or {})
        marked = 0
        for key in fixes:
            var = self.opt_vars.get(key)
            if var is not None and not var.get():
                var.set(True)
                marked += 1
        if marked:
            self.opt_status.configure(text=i18n.t("diag.marked", n=marked))
        else:
            self.opt_status.configure(text=i18n.t("diag.already"))
        self._append_log(i18n.t("log.diag_marked", marked))

    def _junk_cleanup_keys(self, report) -> list:
        """Категории под те места, где разбор нашёл мусор."""
        places = ((report.get("metrics") or {}).get("junk_places") or [])
        labels = []
        for place in places:
            if not place:
                continue
            label = str(place[0])
            if label not in labels:
                labels.append(label)
        keys = []
        for label in labels:
            for key in JUNK_CLEANUP_KEYS.get(label, ()):
                if key in self.vars and key not in keys:
                    keys.append(key)
        if not keys:
            # Места не размечены (например, отчёт старый или частичный) —
            # отмечаем проверенный минимум, а не все категории подряд.
            fallback = ("temp_user", "temp_system", "update_cache",
                        "logs_dumps", "recycle", "prefetch")
            keys = [key for key in fallback if key in self.vars]
        return keys

    def _jump_to_junk(self):
        """Одна кнопка из разбора: открыть «Очистку» и найти этот мусор."""
        if self.running:
            messagebox.showinfo(i18n.t("diag.junk_busy_title"),
                                i18n.t("diag.junk_busy"))
            return
        report = self._diag_report or {}
        keys = self._junk_cleanup_keys(report)
        if not keys:
            return
        self._select_module(module_index("clean"))
        # Свёрнутая группа «Дополнительные места» содержит Prefetch —
        # без раскрытия пользователь не увидит только что отмеченную галочку.
        if "prefetch" in keys and not self._group_expanded.get("extra", False):
            self._toggle_group("extra")
        for key in keys:
            var = self.vars.get(key)
            if var is not None:
                var.set(True)
            # Кэш прошлого анализа мог быть пустым (категория была выключена)
            # или устаревшим — заставляем воркер пересканировать эти места.
            self.scan_results.pop(key, None)
        self._refresh_group_headers()
        self._refresh_apps_totals()
        self._append_log(i18n.t("log.junk_jump", len(keys)))
        # Даем панели обновиться, затем запускаем безопасный анализ.
        self.after(10, self.on_analyze)

    # ------------------------------------------- живой список оптимизации
    def _opt_live_show(self, keys):
        """Показывает список выбранных пунктов и сбрасывает их состояние."""
        if not getattr(self, "opt_live", None):
            return
        self.opt_live_title.configure(text=i18n.t("opt.live_title"))
        for widget in self.opt_rows.values():
            widget["row"].destroy()
        self.opt_rows = {}
        for key in keys:
            item = opt.get_optimization(key)
            title = i18n.fld(item, "title") if item else key
            row = ctk.CTkFrame(self.opt_live, fg_color="transparent")
            row.pack(fill="x", padx=4, pady=1)
            icon = ctk.CTkLabel(row, text="•", width=18,
                                font=ctk.CTkFont(size=12), text_color=COLOR_MUTED)
            icon.pack(side="left", anchor="n", pady=(1, 0))
            text = ctk.CTkLabel(row, text=title, anchor="w", justify="left",
                                wraplength=330, font=ctk.CTkFont(size=11),
                                text_color=COLOR_MUTED)
            text.pack(side="left", fill="x", expand=True)
            self.opt_rows[key] = {"row": row, "icon": icon, "text": text,
                                  "title": title}
        if not self._opt_live_visible:
            self.opt_live.pack(fill="both", expand=True, padx=14, pady=(0, 8))
            self._opt_live_visible = True

    def _opt_live_start(self, key, index, total):
        """Помечает пункт как «применяется сейчас»."""
        entry = self.opt_rows.get(key)
        if not entry:
            return
        entry["icon"].configure(text="⏳", text_color=COLOR_ACCENT)
        entry["text"].configure(text_color=COLOR_TEXT)
        self.opt_status.configure(
            text=i18n.t("opt.applying_step", index, total, entry["title"])[:150])

    def _opt_live_done(self, key, kind, reason):
        """Ставит итоговую отметку пункта: готово / пропущено / недоступно / ошибка."""
        entry = self.opt_rows.get(key)
        if not entry:
            return
        marks = {
            "done": ("✔", COLOR_GREEN, COLOR_TEXT),
            "skipped": ("⛔", COLOR_MUTED, COLOR_MUTED),
            "unsupported": ("⛔", COLOR_MUTED, COLOR_MUTED),
            "failed": ("⚠", COLOR_RED, COLOR_RED),
        }
        icon, icon_color, text_color = marks.get(kind, ("•", COLOR_MUTED, COLOR_MUTED))
        entry["icon"].configure(text=icon, text_color=icon_color)
        entry["text"].configure(text_color=text_color)
        if kind in ("skipped", "unsupported", "failed") and reason:
            # Причину пишем прямо в строке: иначе непонятно, почему пункт не сработал.
            entry["text"].configure(
                text="{} — {}".format(entry["title"], reason[:120]))

    def _opt_live_finish(self):
        """Помечает пункты, до которых очередь не дошла (остановка пользователем)."""
        for entry in getattr(self, "opt_rows", {}).values():
            if entry["icon"].cget("text") in ("•", "⏳"):
                entry["icon"].configure(text="—", text_color=COLOR_MUTED)
                entry["text"].configure(
                    text="{} — {}".format(entry["title"],
                                          i18n.t("opt.item_stopped")),
                    text_color=COLOR_MUTED)

    def _set_opt_defaults(self):
        for key, var in self.opt_vars.items():
            var.set(key in opt.SAFE_DEFAULT_KEYS)

    def _set_all_opt(self, value: bool):
        for var in self.opt_vars.values():
            var.set(value)

    def _selected_opt_keys(self) -> list:
        return [key for key, var in self.opt_vars.items() if var.get()]

    # =============================================================== ОТКАТ
    def on_rollback(self):
        """Открывает окно отката: снимки реестра и точки восстановления."""
        if self._rollback_dialog is not None:
            try:
                self._rollback_dialog.focus_force()
                return
            except Exception:
                # Окно могло быть уничтожено при перерисовке интерфейса.
                self._rollback_dialog = None
        self._rollback_dialog = RollbackDialog(self)

    def on_undo_item(self, key: str):
        """Кнопка «↩» на карточке пункта: откат одного пункта."""
        if self.running:
            return
        count = opt.journal_count(key)
        if not count:
            messagebox.showinfo(i18n.t("undo.title"), i18n.t("undo.nothing"))
            return
        item = opt.get_optimization(key)
        title = i18n.fld(item, "title") if item else key
        text = "{}\n\n{}".format(i18n.t("undo.confirm_item", title),
                                 i18n.t("undo.values", count))
        if not messagebox.askyesno(i18n.t("undo.title"), text):
            return
        self._undo_worker([key])

    def _undo_worker(self, keys):
        """
        Фоновый откат.

        keys=None — откатить все пункты со снимком. Реестр отвечает быстро,
        но powercfg — нет, поэтому работа идёт вне главного потока.
        """
        if self.running:
            return
        self._set_running(True)
        self.status_label.configure(text=i18n.t("undo.busy"))

        def log(text):
            self._queue_log(text)

        def run():
            restored = failed = 0
            error = ""
            try:
                if keys is None:
                    result = opt.undo_all(on_log=log)
                    restored = result["restored"]
                    failed = result["failed"]
                    error = result["error"]
                else:
                    for key in keys:
                        done, bad, message = opt.undo_optimization(key, on_log=log)
                        restored += done
                        failed += bad
                        if message:
                            error = message
            except Exception as exc:
                error = repr(exc)
            self.msg_queue.put(("undo_done", keys, restored, failed, error))

        threading.Thread(target=run, daemon=True).start()

    def _refresh_undo_buttons(self) -> None:
        """Показывает кнопки «↩» только у пунктов, для которых есть снимок."""
        for key, button in list(self._undo_buttons.items()):
            try:
                if opt.journal_has(key):
                    button.pack(side="right", padx=(4, 0), pady=(1, 0))
                else:
                    button.pack_forget()
            except Exception:
                pass
        self._refresh_rollback_button()

    def _refresh_rollback_button(self) -> None:
        """Обновляет подпись кнопки отката: сколько пунктов можно вернуть."""
        button = getattr(self, "opt_rollback_btn", None)
        if button is None:
            return
        count = len(opt.journal_snapshot())
        text = i18n.t("btn.rollback")
        if count:
            text += " · {}".format(count)
        try:
            button.configure(text=text)
        except Exception:
            pass

    # ------------------------------------------------ точки восстановления
    def _load_restore_points(self) -> None:
        """Читает список точек в фоне (PowerShell отвечает не мгновенно)."""
        def run():
            try:
                info = restore.list_restore_points()
            except Exception as exc:
                info = {"ok": False, "points": [], "error": repr(exc)}
            self.msg_queue.put(("rp_loaded", info))

        threading.Thread(target=run, daemon=True).start()

    def _restore_point_worker(self, seq) -> None:
        """Восстановление системы по точке (перезагружает компьютер)."""
        def run():
            try:
                ok, message = restore.restore_to_point(seq)
            except Exception as exc:
                ok, message = False, repr(exc)
            self.msg_queue.put(("rp_done", ok,
                                i18n.t("rp.started", seq) if ok else message))

        threading.Thread(target=run, daemon=True).start()

    def _create_restore_point_worker(self) -> None:
        """Создание точки восстановления из окна отката."""
        def run():
            try:
                ok, message = restore.create_restore_point()
            except Exception as exc:
                ok, message = False, repr(exc)
            self.msg_queue.put(("rp_done", ok,
                                i18n.t("rp.created") if ok else message))

        threading.Thread(target=run, daemon=True).start()

    # ================================================= ВКЛАДКА «ЖУРНАЛ»
    def _build_log_tab(self, parent):
        """Вкладка журнала операций."""
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        panel = ctk.CTkFrame(parent, fg_color=COLOR_CARD_2, corner_radius=10)
        panel.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)

        ctk.CTkLabel(panel, text=i18n.t("log.title"),
                     font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=COLOR_TEXT).pack(anchor="w", padx=14, pady=(12, 4))

        self.log_box = ctk.CTkTextbox(panel, fg_color=COLOR_BG, corner_radius=10,
                                      text_color=COLOR_TEXT, font=ctk.CTkFont(size=13),
                                      wrap="word")
        self.log_box.pack(fill="both", expand=True, padx=14, pady=(6, 14))
        self.log_box.configure(state="disabled")

        # Всё, что успело накопиться до первого открытия журнала.
        if self._log_backlog:
            self._insert_log_text(self._log_backlog)
            self._log_backlog = []

    # ======================================================= ВСПОМОГАТЕЛЬНОЕ
    def _check_admin_warning(self):
        self._admin_ok = bool(core.is_admin())
        self._refresh_admin_label()
        if self._admin_ok:
            self._log(i18n.t("log.admin_ok"))
            return
        self._log(i18n.t("log.admin_no_1"))
        self._log(i18n.t("log.admin_no_2"))
        # Предупреждение показываем один раз за запуск (не при смене языка).
        if self._admin_warned:
            return
        self._admin_warned = True
        # Тесты и скрипты съёмки скриншотов поднимают окно без прав нарочно:
        # SWEPT_NO_ELEVATE=1 отключает автоперезапуск, чтобы они не плодили
        # повышенные копии себя.
        if os.environ.get("SWEPT_NO_ELEVATE"):
            return
        # Без прав часть категорий молча пропускается, поэтому перезапуск
        # с повышением предлагаем всегда — и для собранного exe, и при
        # запуске из исходников (там поднимаем тот же интерпретатор).
        # Кнопка по умолчанию — «Нет»: если диалог закроют не читая (или его
        # некому нажать), приложение не начнёт само себя перезапускать.
        if messagebox.askyesno(i18n.t("dlg.no_admin_title"),
                               i18n.t("dlg.no_admin_ask"),
                               icon="warning", default="no"):
            self._restart_elevated()

    def _on_admin_chip(self):
        """Клик по плашке прав: без прав — перезапуск с повышением."""
        if self._admin_ok:
            return
        self._restart_elevated()

    def _restart_elevated(self):
        """Перезапускает программу с правами администратора (запрос UAC)."""
        # Мьютекс единственного экземпляра отдаём ДО запуска новой копии.
        # Иначе новая (уже повышенная) копия увидит занятый мьютекс, решит
        # «Swept уже запущен», завершится — и следом закроется эта копия,
        # оставив пользователя без окна вообще. Если UAC отклонён, мьютекс
        # забирается обратно: работаем дальше без прав, как раньше.
        released = core.release_single_instance()
        try:
            if getattr(sys, "frozen", False):
                exe = sys.executable
                params = ""
            else:
                # Из исходников: тот же интерпретатор + тот же скрипт, что
                # запускал пользователь (sys.argv[0], а не __file__: точкой
                # входа может быть обёртка). Рабочая папка передаётся явно,
                # иначе повышенная копия откроется в System32.
                exe = sys.executable
                entry = sys.argv[0] if sys.argv and sys.argv[0] else __file__
                params = '"{}"'.format(os.path.abspath(entry))
            result = _shell_execute_runas(exe, params)
            if result > 32 and core.wait_for_other_instance(3.0):
                # Повышенная копия действительно заняла мьютекс — можно
                # закрываться. Одного кода возврата для этого мало.
                self._on_close()
            elif result > 32:
                # Запрос ушёл, но новая копия так и не появилась. Закрываться
                # в этом случае нельзя: окон не останется ни у кого.
                if released:
                    core.acquire_single_instance()
                self._log(i18n.t("log.elevate_failed"))
            else:
                # Пользователь отказался в UAC: работаем без прав, как раньше.
                if released:
                    core.acquire_single_instance()
                self._log(i18n.t("log.admin_no_2"))
        except Exception as exc:
            if released:
                core.acquire_single_instance()
            self._log(i18n.t("log.error") + repr(exc))

    def _log(self, text: str):
        self.msg_queue.put(("log", text))

    def _insert_log_text(self, lines: list):
        """Вставляет строки в текстовое поле журнала (если оно уже создано)."""
        box = getattr(self, "log_box", None)
        if box is None:
            return
        text = "\n".join(lines) + "\n"
        try:
            box.configure(state="normal")
            box.insert("end", text)
            line_count = int(box.index("end-1c").split(".")[0])
            if line_count > MAX_LOG_LINES:
                box.delete("1.0", "{}.0".format(line_count - MAX_LOG_LINES))
            box.see("end")
            box.configure(state="disabled")
        except Exception:
            # Окно уже закрыто/уничтожено — молча пропускаем.
            pass

    def _append_log_lines(self, lines: list):
        """Вставляет пачку строк журнала одной операцией.

        Раньше каждая строка вставлялась отдельно, с прокруткой и проверкой
        длины: около 1 мс на строку, то есть 7 секунд на 6000 файлов. Одна
        вставка той же пачки занимает сотые доли секунды.

        Панель журнала строится лениво, поэтому до её первого открытия
        строки копятся в списке и вставляются разом при сборке.
        """
        if not lines:
            return
        if getattr(self, "log_box", None) is None:
            self._log_backlog.extend(lines)
            if len(self._log_backlog) > MAX_LOG_LINES:
                del self._log_backlog[:len(self._log_backlog) - MAX_LOG_LINES]
        else:
            self._insert_log_text(lines)
        # Короткая лента в правом рельсе: последние строки, без путей-простыней.
        for line in lines[-7:]:
            short = line.strip()
            if len(short) > 74:
                short = short[:71] + "…"
            self._push_feed(short)

    def _log_text(self) -> str:
        """Весь журнал строкой: из поля, а если оно ещё не создано — из накопителя."""
        box = getattr(self, "log_box", None)
        if box is None:
            return "\n".join(self._log_backlog)
        try:
            return box.get("1.0", "end-1c")
        except Exception:
            return "\n".join(self._log_backlog)

    def _append_log(self, text: str):
        self._append_log_lines([text])

    def _queue_log(self, text):
        """Кладёт строку журнала в очередь воркера с дросселированием.

        При переполнении очереди отбрасываются только детальные строки
        (пути отдельных файлов — начинаются с двух пробелов или табуляции),
        а заголовки категорий, ошибки и сводки сохраняются всегда. Это не
        даёт очереди вырасти до сотен тысяч сообщений и завесить интерфейс,
        не теряя важную информацию (см. _poll_queue).
        """
        if (isinstance(text, str) and text[:2] in ("  ", "\t")
                and self.msg_queue.qsize() > MAX_LOG_QUEUE):
            return
        self.msg_queue.put(("log", text))

    def _after_auto_rules(self):
        """Обновляем список приложений после автообновы (в UI-потоке)."""
        try:
            self._load_apps_catalog(refresh=True)
        except Exception:
            pass
        try:
            self.status_label.configure(text=i18n.t("status.ready"))
        except Exception:
            pass

    def _auto_install_rules(self, info: dict) -> bool:
        """Поставить безопасную базу, если проверка нашла новую версию.

        Возвращает True, если файл реально заменён. Всё, что скачивается,
        проходит filter_safe_rules внутри download_rules.
        """
        version = str((info or {}).get("available")
                      or apps_mod.rules_version() or "?")
        try:
            result = apps_mod.download_rules(record=True) or {}
        except Exception as exc:  # noqa: BLE001 - офлайн не должен мешать старту
            self._queue_log(i18n.t("settings.library_auto_failed",
                                   error=str(exc)))
            return False
        dropped = int((info or {}).get("dropped")
                      or result.get("dropped") or 0)
        self._queue_log(i18n.t("settings.library_auto_installed",
                               version=version, dropped=dropped))
        self.msg_queue.put(("call", self._after_auto_rules))
        return True

    def _auto_check_library_updates(self):
        """Автообнова базы правил при запуске: сеть — только в фоновом потоке."""
        def work():
            try:
                info = apps_mod.check_rules_update()
            except Exception as exc:  # noqa: BLE001 - офлайн не должен мешать старту
                self._queue_log(i18n.t("settings.library_check_failed",
                                       error=str(exc)))
                return
            if (info or {}).get("update"):
                self._auto_install_rules(info)

        threading.Thread(target=work, daemon=True).start()

    def _set_all(self, value: bool):
        # Галочки ставятся пачкой, поэтому предупреждения показываем после
        # цикла — иначе диалог всплывал бы посреди перебора категорий.
        self._suppress_warn = True
        try:
            for var in self.vars.values():
                var.set(value)
            # Приложения из winapp2.ini — только доступные (найденные):
            # недоступные строки скрыты и не должны помечаться галочкой.
            for row in self.apps_rows.values():
                app = row["app"]
                if not app.get("available"):
                    continue
                # Опасные (реестр) категории не отмечаем автоматически —
                # они включаются только вручную.
                if value and app.get("dangerous"):
                    continue
                try:
                    row["var"].set(value)
                except Exception:
                    continue
        finally:
            self._suppress_warn = False
        if value:
            for key in core.WARN_ON_ENABLE:
                var = self.vars.get(key)
                if var is not None and var.get():
                    self._on_warn_category(key, var)
        if self.app_vars:
            settings.set_apps_selection(self._apps_keys())
            self._refresh_apps_selection()

    def _selected_keys(self) -> list:
        return [key for key, var in self.vars.items() if var.get()]

    def _set_running(self, state: bool):
        self.running = state
        normal_or_disabled = "disabled" if state else "normal"
        self.analyze_btn.configure(state=normal_or_disabled)
        self.clean_btn.configure(state=normal_or_disabled)
        self.stop_btn.configure(state="normal" if state else "disabled")
        # Отчёт доступен только вне операции и только при наличии данных.
        self._refresh_report_button()
        # Пока идёт любая операция, вкладка «Установка» тоже блокируется.
        self._apply_installer_buttons(state)
        # Блок WinSxS зависит и от общей занятости, и от своей собственной.
        self._render_winsxs_report()
        # Список крупнейших категорий актуален и до, и после операции.
        self._render_top_categories()
        # Вкладка приложений показывает те же результаты в своих строках.
        self._refresh_apps_totals()
        # Центр сцены и левый рельс показывают то же состояние.
        self._refresh_core()
        self._refresh_telemetry()

    def _register_info(self, key: str, widget) -> None:
        """
        Запоминает подпись-объём категории.

        Подписей может быть несколько: одно и то же приложение из winapp2.ini
        показано и в «Очистке», и во вкладке «Приложения», и объём должен
        обновиться в обеих строках.
        """
        self._info_widgets.setdefault(key, []).append(widget)

    def _unregister_info_widgets(self, widgets) -> None:
        """Убирает уничтоженные подписи, не задевая чужие (другой вкладки).

        Без этого при каждом переключении «показывать ненайденные» в
        _info_widgets копились мёртвые виджеты: _update_category_info
        пытался их configure() и тратил время на исключения.
        """
        stale = {id(w) for w in widgets}
        if not stale:
            return
        for key, lst in list(self._info_widgets.items()):
            kept = [w for w in lst if id(w) not in stale]
            if kept:
                self._info_widgets[key] = kept
            else:
                self._info_widgets.pop(key, None)

    def _update_category_info(self, key: str, text: str):
        for widget in self._info_widgets.get(key, ()):
            try:
                widget.configure(text=text)
            except Exception:
                continue

    def _top_row(self):
        """Создаёт одну строку списка и возвращает её части для переиспользования."""
        row = ctk.CTkFrame(self.top_box, fg_color="transparent")
        row.grid_columnconfigure(0, weight=1)
        title = ctk.CTkLabel(row, text="", font=ctk.CTkFont(size=11),
                             text_color=COLOR_TEXT, anchor="w")
        title.grid(row=0, column=0, sticky="w")
        value = ctk.CTkLabel(row, text="", font=ctk.CTkFont(size=11, weight="bold"),
                             text_color=COLOR_MINT, anchor="e")
        value.grid(row=0, column=1, sticky="e", padx=(8, 0))
        bar = ctk.CTkProgressBar(row, height=4, corner_radius=2,
                                 fg_color=COLOR_LINE, progress_color=COLOR_ACCENT)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(3, 0))
        return {"frame": row, "title": title, "value": value, "bar": bar}

    def _render_top_categories(self):
        """Короткая строка итога: три крупнейшие категории и их объём.

        Полный прокручиваемый список занимал треть экрана и дублировал
        телеметрию слева. Здесь остаёмся только самому полезному: что именно
        нашлось больше всего и сколько это весит.
        """
        label = getattr(self, "top_summary", None)
        if label is None:
            return

        items = [(key, int((res or {}).get("total_size") or 0))
                 for key, res in self.scan_results.items()]
        items = [item for item in items if item[1] > 0]
        items.sort(key=lambda item: item[1], reverse=True)
        self._set_top_header(len(items))

        if not items:
            label.configure(text=i18n.t("clean.top_empty"))
            return

        parts = []
        for key, size in items[:3]:
            title = core.category_title(key)
            if len(title) > 22:
                cut = title[:22]
                space = cut.rfind(" ")
                if space >= 12:
                    cut = cut[:space]
                title = cut.rstrip(" ,;·—(") + "…"
            parts.append("{} · {}".format(title, core.format_bytes(size)))
        text = "   ·   ".join(parts)
        if len(items) > 3:
            text += "  ·  +{}".format(len(items) - 3)
        label.configure(text=text)

    def _set_top_header(self, count: int):
        """Заголовок списка: «КРУПНЕЙШИЕ КАТЕГОРИИ · 9» (число найденных)."""
        label = getattr(self, "top_header", None)
        if label is None:
            return
        base = i18n.t("clean.top").upper()
        try:
            label.configure(text="{} · {}".format(base, count) if count else base)
        except Exception:
            pass

    # ================================================== ОБРАБОТКА ОЧЕРЕДИ
    def _schedule_render_chunk(self, fn) -> None:
        """Ставит чанк отрисовки в ЕДИНУЮ очередь (не отдельный after на серию).

        За тик _render_tick выполняется ровно один чанк, затем снова уступаем
        event loop. Так несколько параллельных серий (system/apps/панель
        правил) не превращаются в непрерывную «просроченную» очередь.
        """
        self._render_queue.append(fn)
        if not self._render_scheduled:
            self._render_scheduled = True
            try:
                self.after(LIB_RENDER_DELAY_MS, self._render_tick)
            except Exception:
                self._render_scheduled = False

    def _render_tick(self) -> None:
        # Флаг остаётся выставленным НА ВСЁ время чанка. Раньше он
        # сбрасывался в начале, и _schedule_render_chunk() изнутри fn()
        # планировал второй after(16), а затем ещё один ставил этот метод:
        # на 117 чанков приходилось 231 просроченных колбэка подряд, они
        # вытесняли heartbeat и превращали отрисовку в «зависание».
        self._render_scheduled = True
        if getattr(self, "_closing", False):
            self._render_queue.clear()
            self._render_scheduled = False
            return
        try:
            exists = self.winfo_exists()
        except Exception:
            exists = False
        if not exists:
            self._render_queue.clear()
            self._render_scheduled = False
            return
        if not self._render_queue:
            self._render_scheduled = False
            return
        fn = self._render_queue.popleft()
        try:
            fn()
        except Exception as exc:
            # Один битый чанк не должен ронить всю очередь отрисовки.
            self._append_log(i18n.t("log.ui_error") + repr(exc))
        if self._render_queue:
            self.after(LIB_RENDER_DELAY_MS, self._render_tick)
        else:
            self._render_scheduled = False

    def _poll_queue(self):
        # Не трогаем виджеты после закрытия/разрушения окна: дозванный из
        # фонового воркера messagebox/configure бросил бы TclError и уронил
        # поток разбора очереди. Окно уже не существует — обрабатывать нечего.
        if getattr(self, "_closing", False) or not self.winfo_exists():
            return
        # Подряд идущие строки журнала копим и вставляем одной пачкой: построчная
        # вставка с прокруткой стоит около 1 мс на строку, и очистка на несколько
        # тысяч файлов замораживала окно на десятки секунд.
        #
        # Разбор ведём БАТЧАМИ: за один проход берём не более MAX_MSGS_PER_TICK
        # сообщений (и не более MAX_LOG_BATCH строк лога за раз). Если очередь
        # ещё не пуста, продолжаем через after(0) — это даёт event loop
        # обработать накопившийся ввод/перерисовку между тиками, поэтому
        # интерфейс остаётся отзывчивым даже при огромной очереди, вместо
        # того чтобы «зависнуть» на её полной разборке.
        pending = []
        processed = 0
        try:
            while processed < MAX_MSGS_PER_TICK:
                try:
                    msg = self.msg_queue.get_nowait()
                except queue.Empty:
                    break
                if msg[0] == "log":
                    pending.append(msg[1])
                    # Пачку вставки тоже ограничиваем: хвост оставляем на
                    # следующие тики, иначе одна гигантская вставка заблокирует UI.
                    if len(pending) >= MAX_LOG_BATCH:
                        self._append_log_lines(pending)
                        pending = []
                    processed += 1
                    continue
                if pending:
                    self._append_log_lines(pending)
                    pending = []
                try:
                    self._handle_message(msg)
                except Exception as exc:
                    # Ошибка в обработке одного сообщения не должна «ронять»
                    # обработчик очереди и терять остальные сообщения пачки.
                    self._append_log(i18n.t("log.ui_error") + repr(exc))
                processed += 1
        except queue.Empty:
            pass
        finally:
            if pending:
                self._append_log_lines(pending)
            if not self._closing:
                # Очередь ещё не пуста — продолжаем с короткой паузой (НЕ
                # after 0: он вытесняет остальные события цикла и на большой
                # очереди превращается в тот же «зависший» интерфейс).
                # Иначе обычный таймер 100 мс.
                if not self.msg_queue.empty():
                    self.after(POLL_CONTINUE_DELAY_MS, self._poll_queue)
                else:
                    self.after(100, self._poll_queue)

    def _handle_message(self, msg):
        """Обрабатывает одно сообщение от фонового воркера (в UI-потоке)."""
        kind = msg[0]
        if kind == "call":
            # Фоновый поток просит выполнить функцию в UI-потоке (например,
            # после скачивания базы правил): Tk из чужого потока не трогаем.
            msg[1]()
        elif kind == "log":
            self._append_log(msg[1])
        elif kind == "status":
            self.status_label.configure(text=msg[1])
        elif kind == "progress":
            done, total = msg[1], msg[2]
            self._set_progress(0 if not total else done / total)
        elif kind == "progress_reset":
            self._set_progress(0)
        elif kind == "category":
            self._update_category_info(msg[1], msg[2])
        elif kind == "results_reset":
            # Повторный анализ пересканирует свой набор категорий: старые
            # результаты этих ключей больше недействительны. Без сброса они
            # оставались в общем словаре и завышали итоги на вкладке.
            for key in msg[1]:
                self.scan_results.pop(key, None)
            self._refresh_group_headers()
            self._refresh_apps_totals()
            self._refresh_report_button()
        elif kind == "results_update":
            # Воркер прислал новые результаты скана — вливаем в главном потоке.
            self.scan_results.update(msg[1])
            # В заголовке свёрнутой группы показываем её суммарный объём,
            # чтобы её не приходилось раскрывать ради цифры.
            self._refresh_group_headers()
            self._refresh_apps_totals()
            self._refresh_report_button()
        elif kind == "results_prune":
            # После реальной очистки оставляем только то, что реально осталось
            # на диске: занятые/защищённые файлы не должны исчезать из списка.
            for key, patch in msg[1].items():
                current = self.scan_results.get(key)
                if isinstance(current, dict) and isinstance(patch, dict):
                    current.update(patch)
                else:
                    self.scan_results[key] = dict(patch or {})
            self._refresh_group_headers()
            self._refresh_apps_totals()
            self._refresh_report_button()
        elif kind == "results_clear":
            # После реальной очистки сбрасываем устаревшие результаты.
            for key in msg[1]:
                self.scan_results.pop(key, None)
            self._refresh_group_headers()
            # Иначе вкладка «Приложения» продолжала бы показывать в подписи
            # «Найдено: …» объём уже удалённых файлов.
            self._refresh_apps_totals()
            self._refresh_report_button()
        elif kind == "freed_delta":
            # Накопление реально освобождённого места за сессию.
            self.total_freed += msg[1]
            self._total_text = i18n.t("clean.total_session",
                                      core.format_bytes(self.total_freed))
            self._apply_total_text()
        elif kind == "simulated_size":
            self._total_text = i18n.t("clean.total_sim", core.format_bytes(msg[1]))
            self._apply_total_text()
        elif kind == "done":
            self._set_running(False)
            self.status_label.configure(text=msg[1])
            if msg[2]:
                messagebox.showinfo(i18n.t("dlg.ok"), msg[2])
        elif kind == "installer_available":
            self.installer_available = bool(msg[1])
            self._refresh_installer_label()
        elif kind == "installer_log":
            # Подробный вывод установщика — в общий журнал, а в вкладке
            # «Установка» показываем последнюю строку как статус.
            self._append_log(msg[1])
            line = (msg[1] or "").strip()
            if line and self._module_built(module_index("install")):
                self.install_status.configure(text=line[:150])
        elif kind == "installer_status":
            if self._module_built(module_index("install")):
                self.install_status.configure(text=(msg[1] or "")[:150])
        elif kind == "installer_results":
            self._show_installer_results(msg[1])
        elif kind == "installer_done":
            self._set_installer_running(False)
            self.status_label.configure(text=msg[1])
            if msg[2]:
                messagebox.showinfo(i18n.t("dlg.ok"), msg[2])
        elif kind == "opt_status":
            self.opt_status.configure(text=(msg[1] or "")[:150])
        elif kind == "opt_item_start":
            self._opt_live_start(msg[1], msg[2], msg[3])
        elif kind == "opt_item_done":
            self._opt_live_done(msg[1], msg[2], msg[3])
        elif kind == "opt_progress":
            done, total = msg[1], msg[2]
            self.opt_progress.set(0 if not total else done / total)
        elif kind == "opt_done":
            self._set_running(False)
            self.status_label.configure(text=i18n.t("status.opt_done"))
            self.opt_status.configure(text=i18n.t("status.done"))
            self._opt_live_finish()
            # Запоминаем балл до правок и меряем заново: карточка покажет
            # «было → стало», то есть реальный эффект, а не обещание.
            if getattr(self, "_diag_report", None):
                self._diag_baseline = int(self._diag_report.get("score") or 0)
                self.after(200, self._run_diagnose)
            # После прогона появились (или обновились) снимки — кнопки «↩»
            # должны это показать, не дожидаясь перерисовки вкладки.
            self._refresh_undo_buttons()
            if msg[1]:
                messagebox.showinfo(i18n.t("dlg.optimization"), msg[1])
        elif kind == "tray_action":
            self._handle_tray_action(msg[1])
        elif kind == "tray_cleaned":
            self._set_running(False)
            freed = msg[1] or ""
            self._append_log(i18n.t("tray.cleaned", freed))
            self.status_label.configure(text=i18n.t("tray.cleaned", freed))
            if self._tray is not None:
                self._tray.notify("Swept", i18n.t("tray.cleaned", freed))
            self._refresh_tray_labels()
        elif kind == "undo_done":
            self._set_running(False)
            keys, restored, failed, error = msg[1], msg[2], msg[3], msg[4]
            self._refresh_undo_buttons()
            if restored and not failed:
                text = i18n.t("undo.done", restored)
            elif restored:
                text = i18n.t("undo.partial", restored, failed, error or "—")
            else:
                text = i18n.t("undo.partial", 0, failed,
                              error or i18n.t("undo.nothing"))
            self.status_label.configure(text=text)
            # opt_status существует только после сборки вкладки оптимизации.
            if getattr(self, "opt_status", None) is not None:
                self.opt_status.configure(text=i18n.t("undo.reboot_hint")
                                          if restored else text)
            if self._rollback_dialog is not None:
                self._rollback_dialog.on_undo_done(keys, restored, failed, error)
        elif kind == "rp_loaded":
            if self._rollback_dialog is not None:
                self._rollback_dialog.on_points(msg[1])
        elif kind == "rp_done":
            if self._rollback_dialog is not None:
                self._rollback_dialog.on_restore_done(msg[1], msg[2])
        elif kind == "update_result":
            self._on_update_result(msg[1] or {})
        elif kind == "diag_report":
            report = msg[1] or {}
            self._render_diag(report)
            # Разбор пишем в журнал: это след, по которому видно, что
            # программа нашла и с каким баллом.
            self._append_log(i18n.t("log.diag_report",
                                    report.get("score", 0),
                                    len(report.get("causes") or [])))
        elif kind == "backup_done":
            self._set_running(False)
            if getattr(self, "backup_btn", None) is not None:
                self.backup_btn.configure(state="normal")
            ok = bool(msg[1])
            self.status_label.configure(
                text=i18n.t("status.backup_done" if ok else "status.error"))
            if ok:
                messagebox.showinfo(i18n.t("dlg.backup_title"), msg[2])
            else:
                messagebox.showwarning(i18n.t("dlg.backup_title"), msg[2])
        elif kind == "restore_point_done":
            self._set_running(False)
            self.status_label.configure(text=i18n.t("status.restore_done"))
            self.opt_status.configure(text=i18n.t("status.done"))
            if msg[1]:
                messagebox.showinfo(i18n.t("dlg.restore_done"), msg[1])
        elif kind == "winsxs_progress":
            if self.winsxs_progress is not None:
                self.winsxs_progress.set(msg[1])
        elif kind == "winsxs_report":
            self.winsxs_report = msg[1]
            self._render_winsxs_report()
            recommended = (msg[1] or {}).get("recommended")
            if recommended is not None:
                self._append_log(i18n.t(
                    "log.winsxs_recommended",
                    i18n.t("winsxs.need_yes") if recommended
                    else i18n.t("winsxs.need_no")))
        elif kind == "winsxs_cleaned":
            result = msg[1] or {}
            if result.get("ok"):
                self._append_log(i18n.t("log.winsxs_clean_done"))
                self.status_label.configure(text=i18n.t("log.winsxs_clean_done"))
                # После очистки прежний отчёт устарел — просим проверить снова.
                self.winsxs_report = None
                self._render_winsxs_report()
                messagebox.showinfo(i18n.t("dlg.winsxs_title"),
                                    i18n.t("log.winsxs_clean_done"))
            else:
                self._append_log(i18n.t("log.winsxs_failed",
                                        result.get("code")))
                messagebox.showwarning(i18n.t("dlg.winsxs_title"),
                                       i18n.t("winsxs.fail_generic"))
        elif kind == "winsxs_done":
            self._set_winsxs_busy(False)
            self._set_running(False)
        elif kind == "sched_trigger":
            # Планировщик (фоновый поток) просит запустить очистку.
            self._run_scheduled_clean()
        elif kind == "sched_running":
            # Тихая плановая очистка: как _set_running, но БЕЗ всплывающих окон.
            self._set_running(msg[1])
        elif kind == "sched_status":
            if self.sched_status_label is not None:
                self.sched_status_label.configure(text=msg[1])

    def _check_installer_worker(self):
        """Фоновая проверка готовности безопасного установщика (не блокирует UI)."""
        try:
            available = inst.is_installer_available()
        except Exception:
            available = False
        self.msg_queue.put(("installer_available", available))

    def _refresh_installer_label(self):
        """Показывает статус установщика на текущем языке (None — ещё проверяется)."""
        label = getattr(self, "installer_label", None)
        if label is None:
            # Модуль «Установка» ещё не открывали — подпись появится при сборке.
            return
        if self.installer_available is None:
            label.configure(text=i18n.t("installer.checking"),
                            text_color=COLOR_MUTED)
        elif self.installer_available:
            label.configure(text=i18n.t("installer.ok"), text_color=COLOR_GREEN)
        else:
            label.configure(text=i18n.t("installer.missing"), text_color=COLOR_RED)

    def _on_close(self):
        """Закрытие окна: останавливаем фоновые операции и завершаем работу."""
        if self.winsxs_cleaning:
            # DISM-очистку нельзя прервать: процесс продолжит работу уже
            # без окна программы, поэтому предупреждаем отдельно.
            if not messagebox.askyesno(i18n.t("dlg.winsxs_title"),
                                       i18n.t("dlg.winsxs_close")):
                return
        elif self.running:
            # Закрытие во время очистки/установки обрывает операцию на середине:
            # спрашиваем подтверждение, чтобы это не было неожиданностью.
            if not messagebox.askyesno(i18n.t("dlg.close_title"),
                                       i18n.t("dlg.close_text")):
                return
        self._closing = True
        if self.running:
            self.stop_event.set()
        # Останавливаем фоновый планировщик тихой очистки.
        try:
            self.schedule_stop_event.set()
        except Exception:
            pass
        # Иконку в трее убираем сами: без этого она остаётся «мёртвой»
        # до наведения курсора — Windows не всегда замечает смерть процесса.
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None
        self.destroy()

    # ------------------------------------------- список найденных пакетов
    @staticmethod
    def _short(text: str, limit: int) -> str:
        """Обрезает слишком длинный текст, добавляя многоточие."""
        text = text or ""
        return text if len(text) <= limit else text[:limit - 1] + "…"

    def _build_result_header(self):
        """Строит строку-заголовок таблицы пакетов (row 0 в той же сетке).

        Заголовок лежит в том же контейнере, что и строки данных, поэтому
        колонки всегда совпадают и не «уезжают» из-за скроллбара.
        """
        if self.pkg_header is not None:
            self.pkg_header.destroy()
        header = ctk.CTkFrame(self.results_scroll, fg_color=COLOR_CARD_2, corner_radius=8)
        header.grid(row=0, column=0, columnspan=4, sticky="ew", padx=2, pady=(0, 4))
        header.grid_columnconfigure(0, minsize=40)
        header.grid_columnconfigure(1, weight=3)
        header.grid_columnconfigure(2, weight=4)
        header.grid_columnconfigure(3, minsize=90)
        cells = (
            (i18n.t("install.col_num"), 40, (10, 0)),
            (i18n.t("install.col_name"), 0, (4, 10)),
            (i18n.t("install.col_id"), 0, (0, 10)),
            (i18n.t("install.col_version"), 90, (0, 10)),
        )
        for col, (text, width, padx) in enumerate(cells):
            ctk.CTkLabel(header, text=text, width=width, anchor="w",
                         font=ctk.CTkFont(size=11, weight="bold"),
                         text_color=COLOR_ACCENT).grid(row=0, column=col,
                                                       sticky="w", padx=padx)
        self.pkg_header = header

    def _clear_results(self, hint: str = ""):
        """Удаляет строки списка и (необязательно) показывает подсказку."""
        for widget in self.pkg_rows:
            widget.destroy()
        self.pkg_rows = []
        self.pkg_cells = []
        if self.pkg_header is not None:
            self.pkg_header.destroy()
            self.pkg_header = None
        if hint:
            label = ctk.CTkLabel(self.results_scroll, text=hint,
                                 font=ctk.CTkFont(size=12),
                                 text_color=COLOR_MUTED, justify="left", anchor="w")
            label.grid(row=0, column=0, columnspan=4, sticky="w", padx=10, pady=14)
            self.pkg_rows.append(label)
            return
        self._build_result_header()

    def _paint_row(self, index: int, selected: bool):
        """Перекрашивает строку списка (фон и цвет текста)."""
        if not (0 <= index < len(self.pkg_cells)):
            return
        row = self.pkg_rows[index]
        if not isinstance(row, ctk.CTkFrame):
            return
        row.configure(fg_color=COLOR_ROW_SELECTED if selected else COLOR_CARD)
        # На тёмно-синем фоне серый текст нечитаем — делаем его светлым.
        if selected:
            colors = ("#dbeafe", "#ffffff", "#dbeafe", "#dbeafe")
        else:
            colors = (COLOR_MUTED, COLOR_TEXT, COLOR_MUTED, COLOR_MUTED)
        # Строка всегда собирается из четырёх ячеек (см. _show_installer_results),
        # поэтому zip намеренно без strict: если колонок когда-нибудь станет
        # больше, лишние сохранят текущий цвет вместо того, чтобы уронить
        # отрисовку списка исключением из обработчика клика.
        for cell, color in zip(self.pkg_cells[index], colors, strict=False):
            cell.configure(text_color=color)

    def _show_installer_results(self, results: list):
        """Строит кликабельный список найденных пакетов."""
        # Панель «Установка» строится лениво — список живёт внутри неё.
        self._ensure_module(module_index("install"))
        self.installer_results = results
        self.selected_pkg = None
        self.selected_row = None
        self.pkg_label.configure(text=i18n.t("pkg.not_selected"),
                                 text_color=COLOR_MUTED)
        self.results_count.configure(
            text=i18n.t("install.count", len(results)) if results else "")

        if not results:
            self._clear_results(i18n.t("install.no_results"))
            self.install_status.configure(text=i18n.t("pkg.nothing_found"))
            self._apply_installer_buttons(self.running)
            return

        self._clear_results()
        # Список виджетов ограничиваем: каталог на общий запрос может вернуть
        # сотни строк, и создание тысяч элементов «подвешивает» окно.
        # Полный список остаётся в self.installer_results — выбор по номеру
        # и по ID работает для всех найденных пакетов.
        visible = results[:MAX_RESULT_ROWS]
        for index, item in enumerate(visible):
            row = ctk.CTkFrame(self.results_scroll, fg_color=COLOR_CARD, corner_radius=8)
            # row 0 занят шапкой таблицы, строки данных начинаются с row 1.
            row.grid(row=index + 1, column=0, columnspan=4, sticky="ew", padx=2, pady=1)
            row.grid_columnconfigure(0, minsize=40)
            row.grid_columnconfigure(1, weight=3)
            row.grid_columnconfigure(2, weight=4)
            row.grid_columnconfigure(3, minsize=90)

            cells = []
            cells.append(ctk.CTkLabel(row, text=str(index + 1), width=40, anchor="w",
                                      font=ctk.CTkFont(size=12), text_color=COLOR_MUTED))
            cells.append(ctk.CTkLabel(row, text=self._short(item["name"], 48), anchor="w",
                                      font=ctk.CTkFont(size=12, weight="bold"),
                                      text_color=COLOR_TEXT))
            cells.append(ctk.CTkLabel(row, text=self._short(item["id"], 46), anchor="w",
                                      font=ctk.CTkFont(family="Consolas", size=11),
                                      text_color=COLOR_MUTED))
            cells.append(ctk.CTkLabel(row, text=item["version"] or "—", width=90, anchor="w",
                                      font=ctk.CTkFont(size=11), text_color=COLOR_MUTED))

            cells[0].grid(row=0, column=0, sticky="w", padx=(10, 0), pady=6)
            cells[1].grid(row=0, column=1, sticky="w", padx=(4, 10))
            cells[2].grid(row=0, column=2, sticky="w", padx=(0, 10))
            cells[3].grid(row=0, column=3, sticky="w", padx=(0, 10))

            # Клик по любому элементу строки выбирает пакет.
            for widget in [row] + cells:
                widget.bind("<Button-1>",
                            lambda event, i=index: self.select_package(i))

            self.pkg_rows.append(row)
            self.pkg_cells.append(cells)

        self.install_status.configure(
            text=i18n.t("install.found", len(results)))
        if len(results) > len(visible):
            self.results_count.configure(
                text=i18n.t("install.truncated", len(visible), len(results)))
        self._apply_installer_buttons(self.running)

    def select_package(self, index: int):
        """Выбирает пакет по индексу в списке результатов."""
        if not (0 <= index < len(self.installer_results)):
            return
        self._ensure_module(module_index("install"))
        pkg = self.installer_results[index]
        self.selected_pkg = pkg
        self.selected_row = index

        for i in range(len(self.pkg_cells)):
            self._paint_row(i, i == index)

        self.pkg_label.configure(
            text=i18n.t("pkg.selected", self._short(pkg["name"], 40), pkg["id"]),
            text_color=COLOR_TEXT)
        self.pkg_entry.delete(0, "end")
        self.pkg_entry.insert(0, pkg["id"])
        self.install_status.configure(text=i18n.t("pkg.chosen"))
        self._apply_installer_buttons(self.running)
        self.status_label.configure(text=i18n.t("pkg.selected_status", pkg["id"]))

    def on_select_pkg(self):
        """Выбирает пакет по номеру из списка или по ID, введённому вручную."""
        text = self.pkg_entry.get().strip()
        if not text:
            messagebox.showinfo(i18n.t("dlg.pkg_select_title"),
                                i18n.t("dlg.pkg_select_text"))
            return

        # 1) Число — берём пакет по номеру из результатов поиска.
        if text.isdigit():
            index = int(text)
            if 1 <= index <= len(self.installer_results):
                self.select_package(index - 1)
                return
            messagebox.showwarning(
                i18n.t("dlg.bad_number_title"),
                i18n.t("dlg.bad_number_text", len(self.installer_results),
                       len(self.installer_results)))
            return

        # 2) Иначе ищем по ID среди найденных (без учёта регистра).
        lowered = text.lower()
        for index, item in enumerate(self.installer_results):
            if item["id"].lower() == lowered:
                self.select_package(index)
                return

        # 3) Не нашли — считаем введённое значение ID пакета (ручной ввод).
        # ID проверяем до сохранения: он попадёт в аргументы установщика, поэтому
        # не должен содержать пробелов, кавычек и начинаться с дефиса.
        if not inst.is_valid_package_id(text):
            messagebox.showwarning(
                i18n.t("dlg.pkg_select_title"),
                i18n.t("inst.bad_id", self._short(text, 60)))
            return

        self.selected_pkg = {"name": text, "id": text, "version": "",
                             "source": i18n.t("pkg.source_manual")}
        self.selected_row = None
        self._ensure_module(module_index("install"))
        for i in range(len(self.pkg_cells)):
            self._paint_row(i, False)
        self.pkg_label.configure(text=i18n.t("pkg.manual", text), text_color=COLOR_TEXT)
        self.install_status.configure(text=i18n.t("pkg.manual_set", text))
        self._apply_installer_buttons(self.running)

    def _apply_installer_buttons(self, busy: bool):
        """Включает/выключает кнопки вкладки «Установка» по состоянию busy."""
        # Панели строятся лениво: если «Установку» ещё не открывали, кнопок
        # нет — их состояние выставится при сборке панели.
        if not self._module_built(module_index("install")):
            return
        self.search_btn.configure(state="disabled" if busy else "normal")
        self.upgrade_all_btn.configure(state="disabled" if busy else "normal")
        self.vc_btn.configure(state="disabled" if busy else "normal")
        for button in getattr(self, "preset_buttons", {}).values():
            button.configure(state="disabled" if busy else "normal")
        if self._module_built(module_index("optimize")):
            if getattr(self, "opt_apply_btn", None):
                self.opt_apply_btn.configure(state="disabled" if busy else "normal")
            if getattr(self, "opt_restore_btn", None):
                self.opt_restore_btn.configure(state="disabled" if busy else "normal")
        self.select_btn.configure(state="disabled" if busy else "normal")
        can_act = (not busy) and bool(self.selected_pkg)
        self.install_pkg_btn.configure(state="normal" if can_act else "disabled")
        self.upgrade_pkg_btn.configure(state="normal" if can_act else "disabled")

    def _set_installer_running(self, state: bool):
        self.running = state
        self._apply_installer_buttons(state)
        # Блокируем и вкладку «Очистка», чтобы интерфейс оставался целостным.
        if state:
            self.analyze_btn.configure(state="disabled")
            self.clean_btn.configure(state="disabled")
            self.stop_btn.configure(state="normal")
        else:
            self.analyze_btn.configure(state="normal")
            self.clean_btn.configure(state="normal")
            self.stop_btn.configure(state="disabled")
        # Во время установки экспорт тоже недоступен: словарь результатов
        # в этот момент никто не обновляет, но и файл писать незачем.
        self._refresh_report_button()

    # ================================================ ХРАНИЛИЩЕ КОМПОНЕНТОВ
    def _render_winsxs_report(self):
        """Перерисовывает блок WinSxS по сохранённому отчёту DISM."""
        if self.winsxs_state is None:
            return
        busy = self.running or self.winsxs_busy
        report = self.winsxs_report

        if not report:
            self.winsxs_state.configure(text=i18n.t("winsxs.state_unknown"),
                                        text_color=COLOR_MUTED)
            self.winsxs_detail.configure(text=i18n.t("winsxs.hint"),
                                         text_color=COLOR_MUTED)
            self.winsxs_check_btn.configure(text=i18n.t("winsxs.check"),
                                            state="disabled" if busy else "normal")
            self.winsxs_clean_btn.configure(state="disabled")
            return

        if not report.get("ok"):
            reason = report.get("reason") or ""
            if reason == "stopped":
                # Пользователь сам остановил проверку — это не ошибка.
                self.winsxs_state.configure(text=i18n.t("winsxs.state_unknown"),
                                            text_color=COLOR_MUTED)
                self.winsxs_detail.configure(text=i18n.t("winsxs.stopped"),
                                             text_color=COLOR_MUTED)
                self.winsxs_check_btn.configure(text=i18n.t("winsxs.check"),
                                                state="disabled" if busy else "normal")
                self.winsxs_clean_btn.configure(state="disabled")
                return
            if reason == "no_admin":
                detail = i18n.t("winsxs.fail_admin")
            elif reason == "unparsed":
                detail = i18n.t("winsxs.fail_unparsed")
            else:
                detail = i18n.t("winsxs.fail_generic")
            self.winsxs_state.configure(text=i18n.t("winsxs.state_fail"),
                                        text_color=COLOR_RED)
            self.winsxs_detail.configure(text=detail, text_color=COLOR_MUTED)
            self.winsxs_check_btn.configure(text=i18n.t("winsxs.check"),
                                            state="disabled" if busy else "normal")
            self.winsxs_clean_btn.configure(state="disabled")
            return

        recommended = report.get("recommended")
        if recommended is True:
            self.winsxs_state.configure(text=i18n.t("winsxs.state_yes"),
                                        text_color=COLOR_WARN)
        elif recommended is False:
            self.winsxs_state.configure(text=i18n.t("winsxs.state_no"),
                                        text_color=COLOR_GREEN)
        else:
            self.winsxs_state.configure(text=i18n.t("winsxs.state_unknown"),
                                        text_color=COLOR_MUTED)

        parts = []
        if report.get("actual"):
            if recommended is True:
                parts.append(i18n.t("winsxs.detail",
                                    core.format_bytes(report["actual"]),
                                    core.format_bytes(report.get("reclaimable") or 0)))
            else:
                # DISM сказал «нет» — не обещаем освобождение, которого не будет:
                # рядом с «чистить не надо» цифра «освободится» только путает.
                parts.append(i18n.t("winsxs.detail_no",
                                    core.format_bytes(report["actual"])))
        if report.get("packages") is not None:
            parts.append(i18n.t("winsxs.detail_pkgs", report["packages"]))
        if report.get("last_cleanup"):
            parts.append(i18n.t("winsxs.last", report["last_cleanup"]))
        self.winsxs_detail.configure(
            text=" · ".join(parts) if parts else i18n.t("winsxs.hint"),
            text_color=COLOR_MUTED)

        self.winsxs_check_btn.configure(text=i18n.t("winsxs.recheck"),
                                        state="disabled" if busy else "normal")
        self.winsxs_clean_btn.configure(
            state="normal" if (recommended is True and not busy) else "disabled")

    def _set_winsxs_busy(self, state: bool):
        """Блокирует блок WinSxS на время операции DISM."""
        self.winsxs_busy = state
        if state:
            if self.winsxs_progress is not None:
                self.winsxs_progress.pack(fill="x", padx=12, pady=(0, 10))
        else:
            self.winsxs_cleaning = False
            if self.winsxs_progress is not None:
                self.winsxs_progress.set(0)
                self.winsxs_progress.pack_forget()
        self._render_winsxs_report()

    def on_winsxs_check(self):
        """Проверка хранилища компонентов официальной командой DISM."""
        if self.running or self.winsxs_busy:
            return
        if not core.is_admin():
            messagebox.showwarning(i18n.t("dlg.winsxs_title"),
                                   i18n.t("winsxs.fail_admin"))
            return
        # Старый отчёт больше не актуален — иначе на экране висел бы
        # прежний ответ «Да/Нет» во время новой проверки.
        self.winsxs_report = None
        # Флаг остановки мог остаться поднятым с прошлого раза — иначе новая
        # проверка оборвалась бы на первом же шаге.
        self.stop_event.clear()
        self._set_running(True)
        self._set_winsxs_busy(True)
        # Проверку прерывать безопасно: она ничего не меняет.
        self.stop_btn.configure(state="normal")
        self.status_label.configure(text=i18n.t("winsxs.checking"))
        self._append_log("")
        self._append_log(i18n.t("log.winsxs_start"))
        threading.Thread(target=self._winsxs_check_worker, daemon=True).start()

    def _winsxs_check_worker(self):
        def log(text):
            line = (text or "").strip()
            if not line or line.startswith("["):
                return          # прогресс-бар DISM в журнал не пишем
            self._queue_log(line)

        def progress(value):
            self.msg_queue.put(("winsxs_progress", value))

        try:
            report = core.analyze_component_store(
                on_line=log, on_progress=progress, stop_event=self.stop_event)
        except Exception as exc:
            log(i18n.t("log.error") + repr(exc))
            report = {"ok": False, "reason": "failed", "output": ""}
        self.msg_queue.put(("winsxs_report", report))
        self.msg_queue.put(("winsxs_done", False))

    def on_winsxs_clean(self):
        """Очистка хранилища компонентов официальной командой DISM."""
        if self.running or self.winsxs_busy:
            return
        if not core.is_admin():
            messagebox.showwarning(i18n.t("dlg.winsxs_title"),
                                   i18n.t("winsxs.fail_admin"))
            return
        # Очистку запускаем только по свежему вердикту DISM «Да».
        # Кнопка и так заблокирована, но проверка защищает от устаревшего отчёта.
        if (self.winsxs_report or {}).get("recommended") is not True:
            return
        reclaim = (self.winsxs_report or {}).get("reclaimable") or 0
        if not messagebox.askyesno(
                i18n.t("dlg.winsxs_title"),
                i18n.t("dlg.winsxs_text", core.format_bytes(reclaim))):
            return
        # Снимаем флаг прошлой остановки: иначе очистка откажется стартовать.
        self.stop_event.clear()
        self._set_running(True)
        self._set_winsxs_busy(True)
        self.winsxs_cleaning = True
        # Очистку прерывать нельзя — кнопка «Стоп» блокируется.
        self.stop_btn.configure(state="disabled")
        self.status_label.configure(text=i18n.t("winsxs.cleaning"))
        self._append_log("")
        self._append_log(i18n.t("log.winsxs_clean_start"))
        threading.Thread(target=self._winsxs_clean_worker, daemon=True).start()

    def _winsxs_clean_worker(self):
        def log(text):
            line = (text or "").strip()
            if not line or line.startswith("["):
                return
            self._queue_log(line)

        def progress(value):
            self.msg_queue.put(("winsxs_progress", value))

        try:
            result = core.cleanup_component_store(
                on_line=log, on_progress=progress)
        except Exception as exc:
            log(i18n.t("log.error") + repr(exc))
            result = {"ok": False, "reason": "failed", "code": -1, "output": ""}
        self.msg_queue.put(("winsxs_cleaned", result))
        self.msg_queue.put(("winsxs_done", True))

    # ============================================================== ДЕЙСТВИЯ (clean)
    def on_stop(self):
        self.stop_event.set()
        self.status_label.configure(text=i18n.t("status.stopping"))
        self._append_log(i18n.t("log.stop_requested"))

    def _ask_close_browsers(self, names, ready, answer, scan_mode=False):
        """Диалог закрытия браузеров — ВСЕГДА в UI-потоке (через msg_queue)."""
        try:
            text_key = ("dlg.browser_running_scan_text" if scan_mode
                        else "dlg.browser_running_text")
            answer["close"] = bool(messagebox.askyesno(
                i18n.t("dlg.browser_running_title"),
                i18n.t(text_key, names)))
        except Exception:
            answer["close"] = False
        finally:
            ready.set()

    def _ask_recycle(self, count, size, ready, answer):
        """Подтверждение очистки Корзины — только в UI-потоке."""
        try:
            answer["empty"] = bool(messagebox.askyesno(
                i18n.t("dlg.recycle_title"),
                i18n.t("dlg.recycle_text", count,
                       core.format_bytes(size))))
        except Exception:
            # Диалог не открылся — по умолчанию НЕ трогаем Корзину.
            answer["empty"] = False
        finally:
            ready.set()

    def _confirm_recycle(self, results: dict, dry_run: bool, log) -> None:
        """Спросить про Корзину перед реальной очисткой.

        Работает в фоновом потоке: диалог уходит в UI через ("call", ...),
        а воркер ждёт ответ на Event. Без явного «да» категория recycle
        удаляется из списка — Корзина остаётся в покое.
        """
        if dry_run or "recycle" not in results:
            return
        info = (results.get("recycle") or {}).get("recycle") or {}
        answer = {"empty": False}
        ready = threading.Event()

        count, size = info.get("count", 0), info.get("size", 0)

        def ask_recycle(event=ready, result=answer):
            self._ask_recycle(count, size, event, result)

        self.msg_queue.put(("call", ask_recycle))
        # Диалог мог не открыться (окно закрывается) — не держим воркер
        # вечно и в любом случае НЕ трогаем Корзину без ответа.
        ready.wait(timeout=60)
        if not answer["empty"]:
            results.pop("recycle", None)
            log(i18n.t("log.recycle_cancelled"))

    def _refresh_report_button(self):
        """
        Кнопка «Отчёт» активна только когда есть что выгружать.

        Результаты живут в `self.scan_results` и обновляются из воркера
        несколькими сообщениями (results_update / prune / clear), поэтому
        состояние кнопки пересчитывается в каждом из этих мест, а не один раз
        после анализа: иначе после очистки она оставалась бы активной над
        пустым словарём.
        """
        button = getattr(self, "report_btn", None)
        if button is None:
            return
        has_data = bool(self.scan_results) and not self.running
        try:
            button.configure(state="normal" if has_data else "disabled")
        except Exception:
            pass

    def on_export_report(self):
        """Сохраняет найденное в CSV или JSON — файл выбирает пользователь."""
        if not self.scan_results:
            messagebox.showinfo(i18n.t("report.failed_title"),
                                i18n.t("report.empty"))
            return
        path = filedialog.asksaveasfilename(
            title=i18n.t("report.dialog_title"),
            defaultextension=".csv",
            initialfile="swept-report",
            filetypes=[(i18n.t("report.filter_csv"), "*.csv"),
                       (i18n.t("report.filter_json"), "*.json")])
        if not path:
            return
        try:
            result = report_mod.write_report(path, self.scan_results)
        except Exception as exc:
            self._append_log(i18n.t("report.failed", exc))
            messagebox.showerror(i18n.t("report.failed_title"),
                                 i18n.t("report.failed", exc))
            return
        key = ("report.saved_json" if result["format"] == "json"
               else "report.saved")
        self._append_log(i18n.t(key, result["path"], result["rows"],
                                core.format_bytes(result["size"])))

    def on_analyze(self):
        if self.running:
            return
        keys = self._action_keys()
        if not keys:
            messagebox.showinfo(i18n.t("dlg.no_categories_title"),
                                i18n.t("dlg.no_categories_text"))
            return
        browser_keys = [key for key in keys if key in core.BROWSER_KEYS]
        # те же браузеры: если они запущены — предложим закрыть
        # их ДО сканирования, иначе кэш покажется неполным.
        self._start_clean_worker(mode="scan", keys=keys,
                                 selected_map=self._browser_selected_map(),
                                 manage_browsers=bool(browser_keys))

    def on_clean(self):
        if self.running:
            return
        keys = self._action_keys()
        if not keys:
            messagebox.showinfo(i18n.t("dlg.no_categories_title"),
                                i18n.t("dlg.no_categories_text"))
            return
        # Проверка запущенных браузеров и их закрытие ушли в фоновый воркер:
        # перечисление процессов и taskkill в главном потоке подвешивали окно
        # на секунды. Здесь только передаём, что такую проверку надо сделать.
        browser_keys = [key for key in keys if key in core.BROWSER_KEYS]
        dry_run = self.scan_only_var.get()
        if not dry_run:
            # Категории с последствиями упоминаем прямо в подтверждении:
            # отдельный диалог подряд только раздражает.
            confirm_text = i18n.t("dlg.confirm_clean_text")
            for key in core.WARN_ON_ENABLE:
                if key in keys:
                    extra = i18n.t("dlg.confirm_warn_{}".format(key))
                    if not extra.startswith("dlg.confirm_warn_"):
                        confirm_text += "\n\n" + extra
            if not messagebox.askyesno(i18n.t("dlg.confirm_clean_title"),
                                       confirm_text):
                return
        self._start_clean_worker(mode="clean", keys=keys, dry_run=dry_run,
                                 selected_map=self._browser_selected_map(),
                                 manage_browsers=bool(browser_keys))

    def _reusable_results(self, keys: list, selected_map=None) -> dict:
        """Результаты анализа, которые можно безопасно переиспользовать.

        Для браузеров набор под-опций должен совпадать с текущим: иначе
        старый результат мог быть собран с включёнными куки, и очистка
        удалила бы то, что пользователь уже выключил.
        """
        reusable = {}
        for key in keys:
            if key not in self.scan_results:
                continue
            cached = self.scan_results[key]
            if key in core.BROWSER_KEYS and selected_map is not None:
                cached_sel = (cached.get("selected")
                              if isinstance(cached, dict) else None)
                if cached_sel is None:
                    cached_sel = core.default_browser_suboptions(key)
                current = selected_map.get(key)
                if current is not None and set(cached_sel) != set(current):
                    continue
            reusable[key] = copy.deepcopy(cached)
        return reusable

    def _start_clean_worker(self, mode: str, keys: list, dry_run: bool = True,
                            selected_map=None, manage_browsers: bool = False):
        self._set_running(True)
        self.stop_event.clear()
        self._set_progress(0)
        # Переиспользуем результаты уже проведённого анализа (только для очистки)
        # глубокой копией — чтобы удаление не меняло сохранённые результаты скана.
        reusable = (self._reusable_results(keys, selected_map)
                    if mode == "clean" else {})
        thread = threading.Thread(
            target=self._clean_worker,
            args=(mode, keys, dry_run, reusable, selected_map,
                  manage_browsers),
            daemon=True,
        )
        thread.start()

    def _prune_after_clean(self, results: dict) -> dict:
        """Оставляет в результатах только реально существующие файлы.

        Вынесено отдельным методом: так повторную очистку можно проверить
        в песочнице без запуска фонового потока.
        """
        pruned = {}
        for key, res in (results or {}).items():
            if not isinstance(res, dict):
                continue
            files = []
            for entry in (res.get("files") or []):
                try:
                    path, size = entry
                except (TypeError, ValueError):
                    continue
                if isinstance(path, str) and os.path.isfile(path):
                    files.append((path, size))
            total = 0
            for _path, size in files:
                try:
                    total += max(0, int(size))
                except (TypeError, ValueError):
                    pass
            pruned[key] = {
                "files": files,
                "dirs": [d for d in (res.get("dirs") or [])
                         if isinstance(d, str) and os.path.isdir(d)],
                "total_size": total,
                "total_count": len(files),
                "recycle": None,
                # Набор под-опций нужен повторной очистке: без него
                # build_allowed возьмёт умолчание (только кэш) и
                # молча не дочистит выбранные куки/историю.
                "selected": res.get("selected"),
                "reg_items": 0,
            }
        return pruned

    def _clean_worker(self, mode: str, keys: list, dry_run: bool, results: dict,
                      selected_map=None, manage_browsers: bool = False):
        def log(text):
            self._queue_log(text)
        def status(text):
            self.msg_queue.put(("status", text))
        def on_progress(done, total):
            self.msg_queue.put(("progress", done, total))

        try:
            # Браузеры проверяем ДО сканирования: закрытие меняет результат
            # анализа кэшей. Перечисление процессов и taskkill в главном
            # потоке подвешивали окно, поэтому всё это в воркере; диалог
            # уходит в UI через ("call"), воркер ждёт ответ на Event.
            browser_keys = ([key for key in keys if key in core.BROWSER_KEYS]
                            if manage_browsers else [])
            skipped_browsers = set()
            if browser_keys:
                running = core.get_running_browsers(browser_keys)
                if running:
                    names = ", ".join(i18n.fld(core.BROWSERS[k], "title")
                                      for k in running)
                    log("")
                    log(i18n.t("log.browsers_busy", names))
                    answer = {"close": False}
                    ready = threading.Event()
                    self.msg_queue.put(
                        ("call", lambda n=names, e=ready, a=answer,
                         s=(mode == "scan"):
                         self._ask_close_browsers(n, e, a, s)))
                    # Диалог мог не открыться — не держим воркер вечно.
                    ready.wait(timeout=60)
                    if answer["close"]:
                        log(i18n.t("log.browsers_closing", names))
                        closed = core.close_browsers(running)
                        log(i18n.t("log.browsers_closed" if closed
                                   else "log.browsers_close_failed", names))
                    else:
                        log(i18n.t("log.browsers_skipped", names))
                        # Отказ: занятые файлы не анализируем/не чистим —
                        # результат был бы неполным или опасным для данных.
                        skipped_browsers = set(running)
                        if mode == "clean":
                            results = {key: value for key, value in results.items()
                                       if key not in running}

            # Сканируем только те категории, которых ещё нет в результатах
            # (для «Анализа» — все, для «Очистки» — только недостающие).
            missing = [key for key in keys
                       if key not in results and key not in skipped_browsers]
            if missing:
                if mode == "scan":
                    # Старые суммы этих категорий больше не соответствуют
                    # новому набору файлов; пропущенные браузеры тоже
                    # убираем из вида, чтобы не осталось устаревших цифр.
                    self.msg_queue.put(
                        ("results_reset", list(missing) + sorted(skipped_browsers)))
                status(i18n.t("status.scanning"))
                log("")
                log(i18n.t("log.scan_header"))
                scanned = core.scan_categories(missing, on_log=log, on_status=status,
                                               stop_event=self.stop_event,
                                               selected_map=selected_map)
                results.update(scanned)
                # Общий словарь обновляем В ГЛАВНОМ ПОТОКЕ через очередь:
                # воркер не должен мутировать scan_results, пока UI его читает
                # (иначе «dictionary changed size during iteration»).
                self.msg_queue.put(("results_update", scanned))
                for key, res in results.items():
                    self.msg_queue.put(("category", key,
                                        "{} | {}".format(core.format_bytes(res["total_size"]),
                                                         res["total_count"])))
                log(i18n.t("log.scan_total",
                           core.format_bytes(sum(r["total_size"] for r in results.values()))))

            if mode == "scan":
                grand_size = sum(r["total_size"] for r in results.values())
                total_count = sum(r["total_count"] for r in results.values())
                if self.stop_event.is_set():
                    # Остановленный анализ — не «завершён»: иначе частичные
                    # цифры выглядели бы как полный результат.
                    text = i18n.t("log.scan_stopped", total_count,
                                  core.format_bytes(grand_size))
                    log(text)
                    self.msg_queue.put(("done", i18n.t("status.stopped"), text))
                    return
                self.msg_queue.put(("done",
                                    i18n.t("log.analysis_status",
                                           core.format_bytes(grand_size)),
                                    i18n.t("log.analysis_text", total_count,
                                           core.format_bytes(grand_size))))
                return

            self._confirm_recycle(results, dry_run, log)

            status(i18n.t("status.cleaning"))
            log("")
            log(i18n.t("log.clean_header",
                       i18n.t("log.mode_sim") if dry_run else i18n.t("log.mode_real")))
            summary = core.clean_categories(
                results, dry_run=dry_run, on_log=log, on_status=status,
                on_progress=on_progress, stop_event=self.stop_event)
            if dry_run:
                self.msg_queue.put(("simulated_size", summary["freed"]))
            else:
                self.msg_queue.put(("freed_delta", summary["freed"]))
                # После реальной очистки старый список файлов устарел, но
                # НЕ весь: занятые и защищённые файлы остались на диске. Раньше
                # results_clear вычищал всё подряд, и пользователь терял список
                # того, что не удалось удалить (нельзя было повторить очистку,
                # не запуская анализ заново). Оставляем реально существующие
                # файлы и пересчитываем суммы по ним.
                if not self.stop_event.is_set():
                    pruned = self._prune_after_clean(results)
                    # Правка общего словаря — только в главном потоке.
                    self.msg_queue.put(("results_prune", pruned))
                    for key, res in pruned.items():
                        self.msg_queue.put(("category", key, "{} | {}".format(
                            core.format_bytes(res["total_size"]),
                            res["total_count"])))
            result_text = core.cleanup_result_text(summary, dry_run=dry_run)
            stopped = self.stop_event.is_set()
            if stopped:
                result_text = i18n.t("log.clean_stopped") + "\n" + result_text
            log("")
            log(i18n.t("log.result_header"))
            log(result_text)
            self.msg_queue.put((
                "done",
                i18n.t("status.stopped") if stopped else i18n.t("status.done"),
                result_text))
        except Exception as exc:
            log(i18n.t("log.error") + repr(exc))
            self.msg_queue.put(("done", i18n.t("log.finished_error"),
                                i18n.t("log.error_text", exc)))
        finally:
            self.msg_queue.put(("progress_reset",))

    # ============================================================== ДЕЙСТВИЯ (installer)
    def on_search(self):
        if self.running:
            return
        self._ensure_module(module_index("install"))
        query = self.search_entry.get().strip()
        if not query:
            messagebox.showinfo(i18n.t("dlg.empty_query_title"),
                                i18n.t("dlg.empty_query_text"))
            return
        if self.installer_available is not True:
            messagebox.showinfo(
                i18n.t("dlg.installer_title"),
                i18n.t("dlg.installer_text"))
            return
        self._set_installer_running(True)
        self.selected_pkg = None
        self.selected_row = None
        self.pkg_entry.delete(0, "end")
        self.pkg_label.configure(text=i18n.t("pkg.not_selected"),
                                 text_color=COLOR_MUTED)
        self.install_status.configure(text=i18n.t("pkg.searching", query))
        self.results_count.configure(text="")
        self._clear_results(i18n.t("pkg.searching", query))

        thread = threading.Thread(
            target=self._search_worker,
            args=(query,),
            daemon=True,
        )
        thread.start()

    def _search_worker(self, query: str):
        def log(text):
            self.msg_queue.put(("installer_log", text))
        try:
            results = inst.search_packages(query, on_log=log)
            self.msg_queue.put(("installer_results", results))
            self.msg_queue.put(("installer_done", i18n.t("log.search_done"), ""))
        except Exception as exc:
            log(i18n.t("log.error") + repr(exc))
            self.msg_queue.put(("installer_done", i18n.t("log.search_error"), str(exc)))

    def on_install_preset(self, preset: dict):
        """Открывает выбор программ набора и ставит только отмеченные.

        Список наборов — это подсказка «что обычно нужно», поэтому ставить
        весь набор целиком нельзя: сначала пользователь отмечает галочками
        нужные программы, и только они попадают в установщик.
        """
        if self.running:
            return
        if self.installer_available is not True:
            messagebox.showinfo(
                i18n.t("dlg.installer_title"),
                i18n.t("dlg.installer_text"))
            return

        dialog = PresetDialog(self, preset)
        self.wait_window(dialog)          # ждём закрытия окна выбора
        packages = dialog.result
        if not packages:
            return

        title = i18n.fld(preset, "title")
        self._set_installer_running(True)
        self.install_status.configure(text=i18n.t("pkg.installing_set", title))
        self.results_count.configure(text="")
        self._clear_results(i18n.t("install.preset_hint", title))
        thread = threading.Thread(
            target=self._install_preset_worker,
            args=(preset, packages),
            daemon=True,
        )
        thread.start()

    def _install_preset_worker(self, preset: dict, packages: list):
        """Фоновая установка отмеченных программ набора."""
        def log(text):
            self.msg_queue.put(("installer_log", text))
        try:
            log("")
            log(i18n.t("log.preset_header", i18n.fld(preset, "title")))
            ok, msg = inst.install_packages(packages, on_log=log)
            log("")
            log(i18n.t("log.result_prefix",
                       i18n.t("log.preset_all_ok") if ok
                       else i18n.t("log.preset_partial")))
            log(msg[:3000])
            text = (i18n.t("msg.preset_done", len(packages)) if ok
                    else i18n.t("msg.preset_partial"))
            self.msg_queue.put(("installer_done",
                                i18n.t("status.done") if ok else i18n.t("dlg.error"),
                                text))
        except Exception as exc:
            log(i18n.t("log.error") + repr(exc))
            self.msg_queue.put(("installer_done", i18n.t("dlg.error"), str(exc)))

    def on_install_pkg(self):
        if self.running or not self.selected_pkg:
            return
        pkg_id = self.selected_pkg["id"]
        if not messagebox.askyesno(i18n.t("dlg.confirm"),
                                   i18n.t("dlg.install_pkg_text", pkg_id)):
            return
        self._set_installer_running(True)
        thread = threading.Thread(
            target=self._install_worker,
            args=(pkg_id, False),
            daemon=True,
        )
        thread.start()

    def on_upgrade_pkg(self):
        if self.running or not self.selected_pkg:
            return
        pkg_id = self.selected_pkg["id"]
        if not messagebox.askyesno(i18n.t("dlg.confirm"),
                                   i18n.t("dlg.upgrade_pkg_text", pkg_id)):
            return
        self._set_installer_running(True)
        thread = threading.Thread(
            target=self._install_worker,
            args=(pkg_id, True),
            daemon=True,
        )
        thread.start()

    def on_upgrade_all(self):
        if self.running:
            return
        if self.installer_available is not True:
            messagebox.showinfo(
                i18n.t("dlg.installer_title"),
                i18n.t("dlg.installer_text"))
            return
        if not messagebox.askyesno(i18n.t("dlg.confirm"),
                                   i18n.t("dlg.upgrade_all_text")):
            return
        self._set_installer_running(True)
        self.install_status.configure(text=i18n.t("pkg.upgrading_all"))
        self.results_count.configure(text="")
        self._clear_results(i18n.t("install.upgrading_all_hint"))
        thread = threading.Thread(
            target=self._upgrade_all_worker,
            daemon=True,
        )
        thread.start()

    def _install_worker(self, pkg_id: str, is_upgrade: bool):
        def log(text):
            self.msg_queue.put(("installer_log", text))
        try:
            log("")
            if is_upgrade:
                log(i18n.t("log.upgrade_header"))
                self.msg_queue.put(("installer_status",
                                    i18n.t("pkg.updating", pkg_id)))
                ok, msg = inst.upgrade_package(pkg_id, on_log=log)
            else:
                log(i18n.t("log.install_header"))
                self.msg_queue.put(("installer_status",
                                    i18n.t("pkg.installing", pkg_id)))
                ok, msg = inst.install_package(pkg_id, on_log=log)
            log("")
            log(i18n.t("log.result_prefix",
                       i18n.t("log.success") if ok else i18n.t("log.failure")))
            log(msg[:3000])
            if ok:
                text = i18n.t("msg.upgrade_done") if is_upgrade else i18n.t("msg.install_done")
            else:
                text = i18n.t("msg.upgrade_error") if is_upgrade else i18n.t("msg.install_error")
            self.msg_queue.put(("installer_done",
                                i18n.t("status.done") if ok else i18n.t("dlg.error"),
                                text))
        except Exception as exc:
            log(i18n.t("log.error") + repr(exc))
            self.msg_queue.put(("installer_done", i18n.t("dlg.error"), str(exc)))

    def _upgrade_all_worker(self):
        def log(text):
            self.msg_queue.put(("installer_log", text))
        try:
            log("")
            log(i18n.t("log.upgrade_all_header"))
            ok, msg = inst.upgrade_all(on_log=log)
            no_updates = inst.is_no_updates(msg)
            log("")
            if no_updates:
                log(i18n.t("log.result_prefix", i18n.t("log.no_updates")))
            else:
                log(i18n.t("log.result_prefix",
                           i18n.t("log.success") if ok else i18n.t("log.failure")))
            log(msg[:3000])
            if no_updates:
                text = i18n.t("msg.no_updates")
            elif ok:
                text = i18n.t("msg.upgrade_done")
            else:
                text = i18n.t("msg.upgrade_error")
            self.msg_queue.put(("installer_done",
                                i18n.t("status.done") if ok else i18n.t("dlg.error"),
                                text))
        except Exception as exc:
            log(i18n.t("log.error") + repr(exc))
            self.msg_queue.put(("installer_done", i18n.t("dlg.error"), str(exc)))

    def on_install_vc(self):
        """Устанавливает ВСЕ Visual C++ Redistributable (2005–2022, x86 и x64)."""
        if self.running:
            return
        if self.installer_available is not True:
            messagebox.showinfo(
                i18n.t("dlg.installer_title"),
                i18n.t("dlg.installer_text"))
            return
        count = len(inst.VC_REDIST_PACKAGES)
        if not messagebox.askyesno(
                i18n.t("dlg.confirm"),
                i18n.t("dlg.vc_text", count)):
            return
        self._set_installer_running(True)
        self.install_status.configure(text=i18n.t("pkg.installing_vc"))
        self._clear_results(i18n.t("install.vc_hint"))
        thread = threading.Thread(target=self._install_vc_worker, daemon=True)
        thread.start()

    def _install_vc_worker(self):
        def log(text):
            self.msg_queue.put(("installer_log", text))
        try:
            log("")
            log(i18n.t("log.vc_header"))
            ok, msg = inst.install_packages(inst.VC_REDIST_PACKAGES, on_log=log)
            log("")
            log(i18n.t("log.result_prefix",
                       i18n.t("log.vc_all_ok") if ok else i18n.t("log.vc_partial")))
            log(msg[:3000])
            text = i18n.t("msg.vc_done") if ok else i18n.t("msg.vc_partial")
            self.msg_queue.put(("installer_done",
                                i18n.t("status.done") if ok else i18n.t("dlg.error"),
                                text))
        except Exception as exc:
            log(i18n.t("log.error") + repr(exc))
            self.msg_queue.put(("installer_done", i18n.t("dlg.error"), str(exc)))

    # ============================================================== ДЕЙСТВИЯ (optimize)
    def on_optimize(self):
        """Применяет выбранные оптимизации Windows."""
        if self.running:
            return
        keys = self._selected_opt_keys()
        if not keys:
            messagebox.showinfo(i18n.t("dlg.no_items_title"),
                                i18n.t("dlg.no_items_text"))
            return
        # Отдельное подтверждение для отключения гибернации.
        if "hibernate" in keys:
            if not messagebox.askyesno(
                    i18n.t("dlg.hibernate_title"),
                    i18n.t("dlg.hibernate_text")):
                keys.remove("hibernate")
                if not keys:
                    return
        # Отдельное подтверждение для удаления встроенных приложений.
        if "debloat_apps" in keys:
            if not messagebox.askyesno(
                    i18n.t("dlg.debloat_title"),
                    i18n.t("dlg.debloat_text")):
                keys.remove("debloat_apps")
                if not keys:
                    return
        self._set_running(True)
        self.stop_event.clear()
        self.opt_status.configure(text=i18n.t("opt.running"))
        self.opt_progress.set(0)
        self._opt_live_show(keys)
        thread = threading.Thread(
            target=self._optimize_worker, args=(keys,), daemon=True)
        thread.start()

    def on_create_restore_point(self):
        """Создаёт точку восстановления системы через PowerShell."""
        if self.running:
            return
        self._set_running(True)
        self.opt_status.configure(text=i18n.t("opt.restore_running"))
        thread = threading.Thread(target=self._restore_worker, daemon=True)
        thread.start()

    def on_backup(self):
        """Создать один полный бэкап только по нажатию кнопки."""
        if self.running:
            return
        self._set_running(True)
        if getattr(self, "backup_btn", None) is not None:
            self.backup_btn.configure(state="disabled")
        self.status_label.configure(text=i18n.t("status.backup_running"))
        self._queue_log(i18n.t("log.backup_start"))
        threading.Thread(target=self._backup_worker, daemon=True).start()

    def _backup_worker(self):
        try:
            info = backup_mod.create_full_backup()
            if info.get("ok"):
                self._queue_log(i18n.t(
                    "log.backup_ok", info.get("path", ""),
                    info.get("settings", 0), info.get("registry_entries", 0)))
                self.msg_queue.put((
                    "backup_done", True,
                    i18n.t("dlg.backup_done", info.get("path", ""),
                           info.get("settings", 0),
                           info.get("registry_entries", 0))))
            else:
                message = info.get("message") or i18n.t("log.error")
                self._queue_log(i18n.t("log.backup_fail", message))
                self.msg_queue.put(("backup_done", False, message))
        except Exception as exc:  # noqa: BLE001 - показываем сообщение в GUI
            self._queue_log(i18n.t("log.backup_fail", repr(exc)))
            self.msg_queue.put(("backup_done", False, repr(exc)))

    # ---------------------------------------------------------- браузеры
    def _browser_menu(self) -> tk.Menu:
        """Тёмное контекстное меню для кнопки «Браузеры»."""
        options = {
            "tearoff": 0,
            "bg": COLOR_CARD,
            "fg": COLOR_TEXT,
            "activebackground": COLOR_ACCENT,
            "activeforeground": COLOR_TEXT,
            "bd": 0,
            "font": ("Segoe UI", 10),
        }
        return tk.Menu(self, **options)

    def _open_browser_menu(self) -> None:
        """Меню: приватное окно любого найденного браузера + «только кэш»."""
        menu = self._browser_menu()
        private = self._browser_menu()
        found = core.detected_browsers()
        if found:
            for item in found:
                private.add_command(
                    label=i18n.fld(item, "title") or item["key"],
                    command=lambda key=item["key"]: self._launch_private(key))
        else:
            private.add_command(label=i18n.t("browser.none"), state="disabled")
        menu.add_cascade(label=i18n.t("browser.private"), menu=private)
        menu.add_command(label=i18n.t("browser.cache_only"),
                         command=self._browser_cache_only)
        menu.add_separator()
        menu.add_command(label=i18n.t("browser.note"), state="disabled")
        # Ссылка на меню: tk_popup возвращает управление сразу, а подобранный
        # сборщиком объект уничтожил бы виджет прямо во время показа.
        self._browser_menu_ref = (menu, private)
        try:
            x = self.browser_btn.winfo_rootx()
            y = (self.browser_btn.winfo_rooty()
                 + self.browser_btn.winfo_height())
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _launch_private(self, key: str) -> None:
        """Приватное окно: куки и история сессии не сохраняются."""
        if core.launch_private_browser(key):
            title = i18n.fld(core.BROWSERS.get(key, {}), "title") or key
            self._append_log(i18n.t("browser.opened", title))
            try:
                self.status_label.configure(
                    text=i18n.t("browser.opened", title))
            except Exception:
                pass
            return
        text = i18n.t("browser.open_failed")
        self._append_log(text)
        messagebox.showinfo(i18n.t("browser.title"), text)

    def _browser_cache_only(self) -> None:
        """Режим «только кэш»: снимает куки, историю, формы и пароли.

        Настройки под-опций сохраняются сразу, поэтому режим действует и
        для ручной, и для запланированной очистки. Найденные браузеры
        отмечаются в списке — иначе чистить было бы нечего.
        """
        for key, options in core.browser_cache_only_options().items():
            settings.set_browser_options(key, options)
            for sub_key, var in (self.browser_opt.get(key) or {}).items():
                try:
                    var.set(sub_key == "cache")
                except Exception:
                    continue
        enabled = 0
        invalidated = []
        for item in core.detected_browsers():
            var = self.vars.get(item["key"])
            if var is None:
                continue
            enabled += 1
            if not var.get():
                var.set(True)
        # Старый результат анализа собран под прежний набор под-опций.
        # Выбрасываем его у ВСЕХ браузеров, которые есть в списке, а не
        # только у найденных: иначе очистка удалит куки из кэша анализа,
        # хотя пользователь только что включил «только кэш».
        for key in core.BROWSER_KEYS:
            if key not in self.vars:
                continue
            if self.scan_results.pop(key, None) is not None:
                invalidated.append(key)
        for key in invalidated:
            self._update_category_info(key, "")
        if invalidated:
            self._refresh_group_headers()
            self._refresh_apps_totals()
            self._render_top_categories()
        text = i18n.t("browser.cache_only_done", n=enabled)
        self._append_log(text)
        try:
            self.status_label.configure(text=i18n.t("browser.cache_only_status"))
        except Exception:
            pass
        messagebox.showinfo(i18n.t("browser.cache_only_title"), text)

    def _restore_worker(self):
        """Фоновое создание точки восстановления."""
        def log(text):
            self._queue_log(text)
        try:
            log("")
            ok, rmsg = opt.create_system_restore_point()
            if ok:
                log(i18n.t("log.restore_ok"))
            else:
                log(i18n.t("log.restore_fail", rmsg) if rmsg
                    else i18n.t("log.restore_no_admin"))
            self.msg_queue.put(("restore_point_done",
                                i18n.t("dlg.restore_done")))
        except Exception as exc:
            log(i18n.t("log.error") + repr(exc))
            self.msg_queue.put(("restore_point_done",
                                i18n.t("log.error_text", exc)))

    def _optimize_worker(self, keys):
        def log(text):
            self._queue_log(text)
        def status(text):
            self.msg_queue.put(("opt_status", text))
        def on_progress(done, total):
            self.msg_queue.put(("opt_progress", done, total))
        def on_item_start(key, index, total):
            self.msg_queue.put(("opt_item_start", key, index, total))
        def on_item_done(key, kind, reason):
            self.msg_queue.put(("opt_item_done", key, kind, reason))
        try:
            log("")
            log(i18n.t("log.opt_header"))
            info = opt.get_windows_info()
            log(i18n.t("opt.os", info["display"], info["build"],
                       info["edition"] or "—"))
            # Логика применения — в cleaner_optimize, чтобы интерфейс и CLI
            # не расходились в том, что считается пропуском, а что ошибкой.
            stats = opt.apply_optimizations(
                keys, on_log=log, on_status=status,
                stop_event=self.stop_event, on_progress=on_progress,
                on_item_start=on_item_start, on_item_done=on_item_done)
            result_text = opt.result_summary(stats)
            log("")
            log(i18n.t("log.result_header"))
            log(result_text)
            self.msg_queue.put(("opt_done", result_text))
        except Exception as exc:
            log(i18n.t("log.error") + repr(exc))
            self.msg_queue.put(("opt_done", i18n.t("log.error_text", exc)))

    # ============================ ВКЛАДКА «РАСПИСАНИЕ» (тихая очистка)
    def _build_schedule_tab(self, parent):
        """Вкладка «Расписание»: тихая автоматическая очистка по расписанию."""
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        scroll = ctk.CTkScrollableFrame(parent, fg_color=COLOR_CARD_2,
                                        corner_radius=10)
        scroll.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)

        ctk.CTkLabel(scroll, text=i18n.t("sched.title"),
                     font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=COLOR_TEXT).pack(anchor="w", padx=6, pady=(4, 6))
        ctk.CTkLabel(scroll, text=i18n.t("sched.subtitle"),
                     font=ctk.CTkFont(size=11), text_color=COLOR_MUTED,
                     justify="left", anchor="w", wraplength=720
                     ).pack(anchor="w", padx=6, pady=(0, 8))

        # --- Включение планировщика ---
        self.sched_enable_var = tk.BooleanVar(value=self._schedule_enabled())
        ctk.CTkSwitch(scroll, text=i18n.t("sched.enable"),
                      variable=self.sched_enable_var,
                      font=ctk.CTkFont(size=13), text_color=COLOR_TEXT,
                      progress_color=COLOR_ACCENT,
                      command=self._on_schedule_enabled
                      ).pack(anchor="w", padx=6, pady=(4, 10))

        # --- Карточка настроек ---
        cfg = ctk.CTkFrame(scroll, fg_color=COLOR_CARD, corner_radius=10)
        cfg.pack(fill="x", padx=4, pady=6)
        cfg.grid_columnconfigure(1, weight=1)

        # Частота
        ctk.CTkLabel(cfg, text=i18n.t("sched.freq"),
                     font=ctk.CTkFont(size=12), text_color=COLOR_TEXT
                     ).grid(row=0, column=0, sticky="w", padx=10, pady=6)
        self._freq_by_label = {i18n.t("sched.daily"): "daily",
                               i18n.t("sched.weekly"): "weekly"}
        self.sched_freq_var = tk.StringVar(
            value=i18n.t("sched." + self._schedule_setting("Freq", "daily")))
        freq = ctk.CTkSegmentedButton(cfg, values=list(self._freq_by_label.keys()),
                                      variable=self.sched_freq_var,
                                      command=self._on_schedule_freq_changed)
        freq.grid(row=0, column=1, sticky="w", padx=10, pady=6)

        # Время
        ctk.CTkLabel(cfg, text=i18n.t("sched.time"),
                     font=ctk.CTkFont(size=12), text_color=COLOR_TEXT
                     ).grid(row=1, column=0, sticky="w", padx=10, pady=6)
        time_box = ctk.CTkFrame(cfg, fg_color="transparent")
        time_box.grid(row=1, column=1, sticky="w", padx=10, pady=6)
        hours = ["{:02d}".format(h) for h in range(24)]
        minutes = ["00", "15", "30", "45"]
        self.sched_hour_var = tk.StringVar(
            value=self._schedule_setting("Hour", "3").zfill(2))
        self.sched_minute_var = tk.StringVar(
            value=self._schedule_setting("Minute", "0").zfill(2))
        ctk.CTkOptionMenu(time_box, values=hours, variable=self.sched_hour_var,
                          width=70,
                          command=lambda *_: self._on_schedule_setting_changed()
                          ).pack(side="left")
        ctk.CTkLabel(time_box, text=":", text_color=COLOR_TEXT
                     ).pack(side="left", padx=2)
        ctk.CTkOptionMenu(time_box, values=minutes, variable=self.sched_minute_var,
                          width=70,
                          command=lambda *_: self._on_schedule_setting_changed()
                          ).pack(side="left")

        # День недели (только для еженедельно)
        ctk.CTkLabel(cfg, text=i18n.t("sched.weekday"),
                     font=ctk.CTkFont(size=12), text_color=COLOR_TEXT
                     ).grid(row=2, column=0, sticky="w", padx=10, pady=6)
        self._weekday_labels = [i18n.t("sched.mon"), i18n.t("sched.tue"),
                                i18n.t("sched.wed"), i18n.t("sched.thu"),
                                i18n.t("sched.fri"), i18n.t("sched.sat"),
                                i18n.t("sched.sun")]
        self._weekday_by_label = {lab: i for i, lab in enumerate(self._weekday_labels)}
        wd_index = int(self._schedule_setting("Weekday", "6"))
        self.sched_weekday_var = tk.StringVar(value=self._weekday_labels[wd_index])
        self.sched_weekday_menu = ctk.CTkOptionMenu(
            cfg, values=self._weekday_labels, variable=self.sched_weekday_var,
            width=120, command=lambda *_: self._on_schedule_setting_changed())
        self.sched_weekday_menu.grid(row=2, column=1, sticky="w", padx=10, pady=6)

        # Переключатели: точка восстановления и сухой прогон
        self.sched_restore_var = tk.BooleanVar(
            value=self._schedule_setting("Restore", "1") == "1")
        ctk.CTkSwitch(cfg, text=i18n.t("sched.restore"),
                      variable=self.sched_restore_var,
                      font=ctk.CTkFont(size=12), text_color=COLOR_TEXT,
                      progress_color=COLOR_ACCENT,
                      command=lambda: self._on_schedule_setting_changed()
                      ).grid(row=3, column=0, columnspan=2, sticky="w",
                             padx=10, pady=4)
        self.sched_dry_var = tk.BooleanVar(
            value=self._schedule_setting("Dry", "0") == "1")
        ctk.CTkSwitch(cfg, text=i18n.t("sched.dry"), variable=self.sched_dry_var,
                      font=ctk.CTkFont(size=12), text_color=COLOR_TEXT,
                      progress_color=COLOR_ACCENT,
                      command=lambda: self._on_schedule_setting_changed()
                      ).grid(row=4, column=0, columnspan=2, sticky="w",
                             padx=10, pady=(4, 8))

        # --- Категории ---
        cat_card = ctk.CTkFrame(scroll, fg_color=COLOR_CARD, corner_radius=10)
        cat_card.pack(fill="x", padx=4, pady=(4, 6))
        ctk.CTkLabel(cat_card, text=i18n.t("sched.categories"),
                     font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=COLOR_TEXT
                     ).pack(anchor="w", padx=10, pady=(8, 4))

        saved = (self._schedule_setting("Categories", "") or "").split(",")
        saved_set = set(s for s in saved if s)
        # Список категорий, которые существовали на момент сохранения выбора.
        # Нужен, чтобы отличить «пользователь снял галочку» от «категория
        # появилась в новой версии»: вторые включаем, первые уважаем.
        known_set = set(k for k in
                        (self._schedule_setting("CategoriesAll", "") or "").split(",")
                        if k)
        self.sched_vars = {}
        groups = {}
        for cat in core.CATEGORIES:
            groups.setdefault(cat["group"], []).append(cat)
        for group_key, cats in groups.items():
            ctk.CTkLabel(cat_card, text=core.group_title(group_key).upper(),
                         font=ctk.CTkFont(size=10, weight="bold"),
                         text_color=COLOR_ACCENT
                         ).pack(anchor="w", padx=12, pady=(8, 2))
            for cat in cats:
                if known_set:
                    # Новые категории (которых не было в сохранённом списке)
                    # включены по умолчанию — как и на вкладке «Очистка».
                    default = (cat["key"] in saved_set) or (cat["key"] not in known_set)
                else:
                    # Старые настройки без списка известных ключей: не рискуем
                    # включать то, что пользователь мог осознанно отключить.
                    default = (cat["key"] in saved_set) if saved_set else True
                # «Рискованные» категории по умолчанию выключены: расписание
                # не должно удалять их молча, без предупреждения.
                if cat["key"] in core.WARN_ON_ENABLE and cat["key"] not in saved_set:
                    default = False
                var = tk.BooleanVar(value=default)
                self.sched_vars[cat["key"]] = var
                ctk.CTkCheckBox(cat_card,
                                text="{} {}".format(cat["icon"],
                                                    i18n.fld(cat, "title")),
                                variable=var, font=ctk.CTkFont(size=12),
                                text_color=COLOR_TEXT, checkbox_width=18,
                                checkbox_height=18, fg_color=COLOR_ACCENT,
                                hover_color=COLOR_ACCENT_HOVER,
                                command=self._on_sched_cat_toggle
                                ).pack(anchor="w", padx=14, pady=2)

        cat_btns = ctk.CTkFrame(cat_card, fg_color="transparent")
        cat_btns.pack(fill="x", padx=10, pady=(6, 8))
        ctk.CTkButton(cat_btns, text=i18n.t("sched.select_all"), width=120,
                      height=28, fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      command=lambda: self._set_sched_all(True)
                      ).pack(side="left")
        ctk.CTkButton(cat_btns, text=i18n.t("sched.clear_all"), width=120,
                      height=28, fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      command=lambda: self._set_sched_all(False)
                      ).pack(side="left", padx=8)

        # --- Кнопки действий ---
        act = ctk.CTkFrame(scroll, fg_color=COLOR_CARD, corner_radius=10)
        act.pack(fill="x", padx=4, pady=(4, 6))
        action_btns = ctk.CTkFrame(act, fg_color="transparent")
        action_btns.pack(fill="x", padx=10, pady=10)
        ctk.CTkButton(action_btns, text=i18n.t("sched.run_now"), width=140,
                      height=34, font=ctk.CTkFont(size=12, weight="bold"),
                      fg_color=COLOR_GREEN, hover_color=COLOR_GREEN_HOVER,
                      command=self._run_scheduled_clean
                      ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(action_btns, text=i18n.t("sched.save"), width=140,
                      height=34, font=ctk.CTkFont(size=12, weight="bold"),
                      fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
                      command=self._persist_schedule
                      ).pack(side="left", padx=(0, 8))

        # Вторая строка: регистрация/удаление автономной задачи Windows.
        task_btns = ctk.CTkFrame(act, fg_color="transparent")
        task_btns.pack(fill="x", padx=10, pady=(0, 10))
        ctk.CTkButton(task_btns, text=i18n.t("sched.register_task"), width=210,
                      height=34, font=ctk.CTkFont(size=12),
                      fg_color=COLOR_CARD, hover_color=COLOR_ACCENT,
                      command=self._on_register_task
                      ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(task_btns, text=i18n.t("sched.unregister_task"), width=210,
                      height=34, font=ctk.CTkFont(size=12),
                      fg_color=COLOR_CARD, hover_color=COLOR_RED,
                      command=self._on_unregister_task
                      ).pack(side="left")
        ctk.CTkLabel(act, text=i18n.t("sched.register_hint"),
                     font=ctk.CTkFont(size=10), text_color=COLOR_MUTED,
                     justify="left", anchor="w", wraplength=720
                     ).pack(anchor="w", padx=10, pady=(0, 10))

        # --- Статус следующего запуска ---
        self.sched_status_label = ctk.CTkLabel(
            scroll, text="", font=ctk.CTkFont(size=12, weight="bold"),
            text_color=COLOR_ACCENT)
        self.sched_status_label.pack(anchor="w", padx=6, pady=(2, 10))

        # Первичное состояние контролов и статуса.
        self._on_schedule_freq_changed()
        self._update_schedule_status()

    # --------------------------------------------------- хранилище расписания
    def _schedule_setting(self, name, default=""):
        return settings.get_settings().get("Schedule." + name, default)

    def _save_schedule_setting(self, name, value):
        settings.get_settings().set("Schedule." + name, value)

    def _schedule_enabled(self):
        return self._schedule_setting("Enabled", "0") == "1"

    # ----------------------------------------------------- обработчики контролов
    def _on_schedule_enabled(self, *_):
        enabled = self.sched_enable_var.get()
        self._save_schedule_setting("Enabled", "1" if enabled else "0")
        self._update_schedule_status()
        self.schedule_reschedule.set()
        if enabled:
            self._log(i18n.t("sched.enabled"))
            self._maybe_start_scheduler()
        else:
            self._log(i18n.t("sched.disabled"))

    def _on_schedule_freq_changed(self, *_):
        """Переключает доступность выбора дня недели (только для еженедельно)."""
        is_weekly = self._freq_by_label.get(self.sched_freq_var.get()) == "weekly"
        try:
            self.sched_weekday_menu.configure(
                state="normal" if is_weekly else "disabled")
        except Exception:
            pass
        self._persist_schedule()

    def _on_schedule_setting_changed(self, *_):
        self._persist_schedule()

    def _on_sched_cat_toggle(self):
        self._persist_schedule()

    def _set_sched_all(self, value):
        for var in self.sched_vars.values():
            var.set(value)
        self._persist_schedule()

    def _persist_schedule(self):
        """Сохраняет все настройки расписания в реестр/JSON."""
        try:
            self._save_schedule_setting(
                "Enabled", "1" if self.sched_enable_var.get() else "0")
            self._save_schedule_setting(
                "Freq", self._freq_by_label.get(self.sched_freq_var.get(), "daily"))
            self._save_schedule_setting(
                "Weekday", str(self._weekday_by_label.get(
                    self.sched_weekday_var.get(), 6)))
            self._save_schedule_setting("Hour", self.sched_hour_var.get())
            self._save_schedule_setting("Minute", self.sched_minute_var.get())
            self._save_schedule_setting(
                "Restore", "1" if self.sched_restore_var.get() else "0")
            self._save_schedule_setting(
                "Dry", "1" if self.sched_dry_var.get() else "0")
            keys = [k for k, v in self.sched_vars.items() if v.get()]
            self._save_schedule_setting("Categories", ",".join(keys))
            # Полный список категорий на этот момент — чтобы в следующей
            # версии отличить новые пункты от отключённых вручную.
            self._save_schedule_setting("CategoriesAll",
                                        ",".join(self.sched_vars.keys()))
            self.schedule_reschedule.set()
            self._update_schedule_status()
        except Exception as exc:
            self._log(i18n.t("log.error") + repr(exc))

    def _update_schedule_status(self):
        if self.sched_status_label is None:
            return
        when = self._next_run_dt()
        if when is None:
            self.sched_status_label.configure(text=i18n.t("sched.next_off"))
        else:
            self.sched_status_label.configure(
                text=i18n.t("sched.next", when.strftime("%Y-%m-%d %H:%M")))

    # ----------------------------------------------------------- логика планировщика
    def _next_run_dt(self):
        """Возвращает datetime следующего запуска или None, если выключено."""
        if not self._schedule_enabled():
            return None
        freq = self._schedule_setting("Freq", "daily")
        # Проверка диапазона, а не только «это число»: int("99") проходит,
        # а datetime.replace(hour=99) бросает ValueError уже в обработчике
        # Tk — окно расписания перестаёт обновляться.
        hour, minute = core.schedule_time(
            self._schedule_setting("Hour", "3"),
            self._schedule_setting("Minute", "0"))
        now = datetime.datetime.now()
        today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if freq == "weekly":
            wd = core.schedule_weekday(self._schedule_setting("Weekday", "6"))
            days_ahead = (wd - now.weekday()) % 7
            cand = today + datetime.timedelta(days=days_ahead)
            if cand <= now:
                cand += datetime.timedelta(days=7)
            return cand
        cand = today
        if cand <= now:
            cand += datetime.timedelta(days=1)
        return cand

    def _maybe_start_scheduler(self):
        if self._scheduler_thread is None or not self._scheduler_thread.is_alive():
            self.schedule_stop_event.clear()
            self._scheduler_thread = threading.Thread(
                target=self._scheduler_loop, daemon=True)
            self._scheduler_thread.start()

    def _scheduler_loop(self):
        """Фоновый цикл: ждёт наступления времени и запускает тихую очистку."""
        while not self.schedule_stop_event.is_set():
            when = self._next_run_dt()
            if when is None:
                # Расписание выключено — ждём, пока не включат (reschedule разбудит).
                self.schedule_stop_event.wait(5)
                continue
            delay = (when - datetime.datetime.now()).total_seconds()
            if delay <= 0:
                delay = 0.5
            # Спим кусками по ~1с, реагируя на стоп или изменение расписания.
            slept = 0.0
            while (slept < delay and not self.schedule_stop_event.is_set()
                   and not self.schedule_reschedule.is_set()):
                chunk = min(1.0, delay - slept)
                self.schedule_stop_event.wait(chunk)
                slept += chunk
            if self.schedule_stop_event.is_set():
                break
            if self.schedule_reschedule.is_set():
                self.schedule_reschedule.clear()
                continue
            # Время пришло — запускаем, если ничего другого не выполняется.
            if not self.running and self._schedule_enabled():
                # Из фонового потока НЕ трогаем Tk: просим главный поток
                # запустить очистку (он прочитает галочки и стартует воркер).
                self.msg_queue.put(("sched_trigger",))

    def _run_scheduled_clean(self):
        """Запускает тихую очистку (кнопка «Запустить сейчас» или планировщик).

        Всегда вызывается в ГЛАВНОМ потоке: галочки Tk читаем здесь и передаём
        в воркер значениями — фоновый поток не должен обращаться к Tk.
        """
        if self.running:
            self._log(i18n.t("sched.busy"))
            return
        s = settings.get_settings()
        if self.sched_vars:
            keys = [k for k, v in self.sched_vars.items() if v.get()]
        else:
            # Вкладка «Расписание» ещё не открывалась — берём сохранённый выбор.
            saved = s.get("Schedule.Categories", "") or ""
            keys = [k for k in saved.split(",") if k] or [c["key"] for c in core.CATEGORIES]
        if self.sched_restore_var is not None:
            make_restore = bool(self.sched_restore_var.get())
        else:
            make_restore = s.get("Schedule.Restore", "1") == "1"
        if self.sched_dry_var is not None:
            dry = bool(self.sched_dry_var.get())
        else:
            dry = s.get("Schedule.Dry", "0") == "1"
        thread = threading.Thread(target=self._scheduled_clean_worker,
                                  args=(keys, make_restore, dry), daemon=True)
        thread.start()

    def _scheduled_clean_worker(self, keys, make_restore, dry):
        """Фоновый воркер тихой очистки: точка восстановления + очистка.

        keys/make_restore/dry переданы значениями из главного потока —
        к Tk-переменным отсюда не обращаемся.
        """
        def log(text):
            self._queue_log(text)
        def status(text):
            self.msg_queue.put(("status", text))
        def on_progress(done, total):
            self.msg_queue.put(("progress", done, total))
        try:
            self.msg_queue.put(("sched_running", True))
            log("")
            log(i18n.t("sched.header"))
            run_scheduled_cleanup(
                keys,
                make_restore=make_restore,
                dry_run_first=dry,
                on_log=log, on_status=status, on_progress=on_progress,
                stop_event=self.stop_event)
            log(i18n.t("sched.finished"))
        except Exception as exc:
            log(i18n.t("log.error") + repr(exc))
        finally:
            self.msg_queue.put(("progress_reset",))
            self.msg_queue.put(("sched_running", False))

    # --------------------------------------- регистрация автономной задачи Windows
    def _on_register_task(self):
        """Регистрирует задачу планировщика Windows (PowerShell Register-ScheduledTask).

        PowerShell принимает исполняемый файл и аргументы РАЗДЕЛЬНО
        (-Execute/-Argument), поэтому путь с пробелами («win11 cleaner»)
        не ломает разбор аргументов (в отличие от schtasks /TR).
        """
        if self.running:
            return
        try:
            if getattr(sys, "frozen", False):
                execute = sys.executable
                argument = "--silent-clean"
            else:
                execute = sys.executable
                argument = '"{}" --silent-clean'.format(os.path.abspath(__file__))
            # Freq/Weekday/Hour/Minute лежат в HKCU и доступны на запись
            # любому процессу пользователя. В PowerShell они попадают как
            # ТЕКСТ, поэтому проверяются числами и только числами: строка
            # '23" ; Start-Process ...' иначе выполнялась бы здесь — в
            # процессе с правами администратора.
            freq = self._schedule_setting("Freq", "daily")
            if freq not in ("daily", "weekly"):
                freq = "daily"
            hour, minute = core.schedule_time(
                self._schedule_setting("Hour", "3"),
                self._schedule_setting("Minute", "0"))
            # "{:02d}" по int: в строке не может оказаться ничего, кроме цифр.
            at = "{:02d}:{:02d}".format(hour, minute)
            if freq == "weekly":
                wd = core.schedule_weekday(self._schedule_setting("Weekday", "6"))
                days = ["Monday", "Tuesday", "Wednesday", "Thursday",
                        "Friday", "Saturday", "Sunday"]
                trigger = ('New-ScheduledTaskTrigger -Weekly -DaysOfWeek {} -At {}'
                           .format(days[wd], _ps_quote(at)))
            else:
                trigger = 'New-ScheduledTaskTrigger -Daily -At {}'.format(
                    _ps_quote(at))
            ps = (
                '$action = New-ScheduledTaskAction -Execute {exe} -Argument {arg}\n'
                '$trigger = {trig}\n'
                'Register-ScheduledTask -TaskName {name} -Action $action '
                '-Trigger $trigger -RunLevel Highest -Force | Out-Null\n'
            ).format(exe=_ps_quote(execute), arg=_ps_quote(argument),
                     trig=trigger, name=_ps_quote(SCHED_TASK_NAME))
            code, out = _run_task_ps1(ps)
            if code == 0:
                msg = i18n.t("sched.registered", SCHED_TASK_NAME)
                self._log(msg)
                messagebox.showinfo(i18n.t("dlg.ok"), msg)
            else:
                msg = i18n.t("sched.register_failed", (out or "").strip()[:300])
                self._log(msg)
                messagebox.showwarning(i18n.t("dlg.no_admin_title"), msg)
        except Exception as exc:
            self._log(i18n.t("log.error") + repr(exc))

    def _on_unregister_task(self):
        """Удаляет задачу планировщика Windows (PowerShell Unregister-ScheduledTask).

        Симметрично регистрации: та же константа имени задачи, тот же механизм,
        поэтому гарантированно удаляет именно ту задачу, что создаёт регистрация.
        """
        if self.running:
            return
        try:
            ps = 'Unregister-ScheduledTask -TaskName {} -Confirm:$false\n'.format(
                _ps_quote(SCHED_TASK_NAME))
            code, out = _run_task_ps1(ps)
            text = (out or "").strip().lower()
            # «Задачи и так нет» — для пользователя это успех (уже удалена).
            gone = any(s in text for s in (
                "does not exist", "не существует", "не найдена",
                "cannot find", "could not find", "no instance", "no task"))
            if code == 0 or gone:
                msg = i18n.t("sched.unregistered", SCHED_TASK_NAME)
                self._log(msg)
                messagebox.showinfo(i18n.t("dlg.ok"), msg)
            else:
                msg = i18n.t("sched.unregister_failed", (out or "").strip()[:300])
                self._log(msg)
                messagebox.showwarning(i18n.t("dlg.no_admin_title"), msg)
        except Exception as exc:
            self._log(i18n.t("log.error") + repr(exc))


# =============================================================================
# ТОЧКА ВХОДА
# =============================================================================

# =============================================================================
# ТИХАЯ ОЧИСТКА ПО РАСПИСАНИЮ — ОРКЕСТРАЦИЯ (общий код для GUI и CLI)
# =============================================================================
def run_scheduled_cleanup(keys, *, make_restore=True, dry_run_first=False,
                          on_log=None, on_status=None, on_progress=None,
                          stop_event=None, selected_map=None):
    """Выполняет тихую очистку: точка восстановления + (сухой прогон) + удаление.

    Используется и воркером вкладки «Расписание», и фоновой задачей Windows
    (--silent-clean), поэтому не зависит от GUI.
    `selected_map` — выбор под-опций браузеров (по умолчанию берётся из
    сохранённых настроек; None → умолчание ядра, т.е. только кэш).
    """
    on_log = on_log or (lambda text: None)
    on_status = on_status or (lambda text: None)
    on_progress = on_progress or (lambda done, total: None)
    stop_event = stop_event or threading.Event()

    if selected_map is None:
        selected_map = {key: settings.get_browser_options(key)
                        for key in keys if key in core.BROWSER_KEYS}

    if not keys:
        on_log(i18n.t("sched.no_categories"))
        return None

    if make_restore:
        on_log("")
        on_log(i18n.t("sched.restore_creating"))
        ok, rmsg = opt.create_system_restore_point(i18n.t("sched.restore_desc"))
        if ok:
            on_log(i18n.t("log.restore_ok"))
        else:
            on_log(i18n.t("log.restore_fail", rmsg) if rmsg
                   else i18n.t("log.restore_no_admin"))

    if dry_run_first:
        on_status(i18n.t("status.scanning"))
        on_log("")
        on_log(i18n.t("sched.dry_header"))
        scanned = core.scan_categories(keys, on_log=on_log, on_status=on_status,
                                      stop_event=stop_event,
                                      selected_map=selected_map)
        tot = sum(r["total_size"] for r in scanned.values())
        on_log(i18n.t("log.scan_total", core.format_bytes(tot)))
        on_status(i18n.t("status.cleaning"))
        on_log("")
        on_log(i18n.t("log.clean_header", i18n.t("log.mode_real")))
        summary = core.clean_categories(scanned, dry_run=False, on_log=on_log,
                                        on_status=on_status, on_progress=on_progress,
                                        stop_event=stop_event)
    else:
        on_status(i18n.t("status.scanning"))
        on_log("")
        on_log(i18n.t("log.scan_header"))
        scanned = core.scan_categories(keys, on_log=on_log, on_status=on_status,
                                      stop_event=stop_event,
                                      selected_map=selected_map)
        on_status(i18n.t("status.cleaning"))
        on_log("")
        on_log(i18n.t("log.clean_header", i18n.t("log.mode_real")))
        summary = core.clean_categories(scanned, dry_run=False, on_log=on_log,
                                        on_status=on_status, on_progress=on_progress,
                                        stop_event=stop_event)

    on_log("")
    on_log(i18n.t("log.result_header"))
    result_text = core.cleanup_result_text(summary, dry_run=False)
    on_log(result_text)
    return summary


SCHED_TASK_NAME = "SweptQuietCleanup"


def _run_task_ps1(ps_body: str):
    """Выполняет PowerShell-скрипт, передавая его через -EncodedCommand.

    Раньше скрипт писался во временный .ps1 в %TEMP%. Каталог принадлежит
    пользователю, и хотя файл создаёт процесс администратора, DACL отдаёт
    запись владельцу — тому же пользователю (SID при UAC не меняется).
    Значит, успеть подменить файл между записью и запуском теоретически
    можно, а выполнился бы он с повышенными правами. Base64-строка в
    командной строке не создаёт файла вовсе — подменять нечего.

    Возвращает (код_возврата, вывод).
    """
    full = '$ErrorActionPreference = "Stop"\n' + ps_body
    encoded = base64.b64encode(full.encode("utf-16-le")).decode("ascii")
    # Аргументы — списком, без оболочки: кавычки и пробелы не разбираются
    # cmd.exe. -EncodedCommand принимает только base64 от UTF-16LE.
    return _run_cmd([_powershell_exe(), "-NoProfile", "-ExecutionPolicy",
                     "Bypass", "-EncodedCommand", encoded])


def _ps_quote(s: str) -> str:
    """Обёртка строки в одинарные кавычки PowerShell (с экранированием ')."""
    return "'" + str(s).replace("'", "''") + "'"


def _decode_output(raw: bytes) -> str:
    """Декодирует вывод консольной команды с запасными кодировками Windows.

    На русской/локализованной Windows консольные утилиты (schtasks и др.)
    печатают в OEM-кодировке (cp866), ANSI — cp1251. Вариант subprocess с
    text=True и UTF-8 роняет внутренний reader-поток на не-UTF-8 байтах
    (исключение не ловится try/except вокруг run), поэтому захватываем
    байты и декодируем вручную с запасными кодировками.
    """
    for enc in ("utf-8", "cp866", "cp1251", "mbcs"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _powershell_exe() -> str:
    """
    Полный путь к powershell.exe из System32, а не короткое имя из PATH.

    Программа работает с правами администратора, поэтому короткое имя —
    это дыра: Windows ищет исполняемый файл сначала в текущем каталоге,
    а потом в PATH, и подложенный туда powershell.exe унаследовал бы
    повышение прав. core.system_tool() берёт файл из системного каталога.
    """
    return core.system_tool("powershell.exe", "WindowsPowerShell", "v1.0")


def _shell_execute_runas(exe: str, params: str) -> int:
    """
    Запускает копию программы с повышением прав через оболочку Windows.

    Возвращает код ShellExecuteW: значение больше 32 означает «запущено»,
    меньше — ошибку (в том числе отказ пользователя в UAC). Вынесено в
    отдельную функцию, чтобы путь перезапуска можно было проверить тестом,
    не поднимая настоящий запрос UAC.
    """
    return int(ctypes.windll.shell32.ShellExecuteW(
        None, "runas", exe, params, os.getcwd(), 1))


def _run_cmd(argv, timeout: int = 90):
    """
    Запускает внешнюю команду и возвращает (код_возврата, вывод).

    Принимает готовый список аргументов: строка команды через оболочку
    (shell=True) не передаётся никогда — иначе кавычки, пробелы и символы
    вроде `&` в пути разбирались бы cmd.exe, а не нами.
    """
    if isinstance(argv, str):
        # Совместимость: одиночная команда без аргументов.
        argv = [argv]
    try:
        proc = subprocess.run(
            list(argv), shell=False, capture_output=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        raw = (proc.stdout or b"") + (proc.stderr or b"")
        return proc.returncode, _decode_output(raw)
    except Exception as exc:  # pragma: no cover - исключение запуска
        return -1, str(exc)


def _silent_clean_headless() -> int:
    """Фоновый режим для задачи Windows: читает расписание и чистит молча."""
    i18n.set_language(_load_saved_language())
    s = settings.get_settings()
    saved = s.get("Schedule.Categories", "") or ""
    keys = [k for k in saved.split(",") if k] or [c["key"] for c in core.CATEGORIES]
    make_restore = s.get("Schedule.Restore", "1") == "1"
    dry = s.get("Schedule.Dry", "0") == "1"

    # Журнал пишется в приватный каталог, а не рядом с exe. Задача планировщика
    # работает с правами администратора (-RunLevel Highest), а папка рядом с
    # exe в портативной сборке принадлежит обычному пользователю: файл журнала
    # там можно заранее заменить ссылкой, и админ допишет в чужой файл.
    # Подробности — в cleaner_safeio.
    log_path, log_file = safeio.open_private_log("silent-clean.log")

    def on_log(text):
        line = text if text.endswith("\n") else text + "\n"
        try:
            sys.stdout.write(line)
        except Exception:
            pass
        if log_file is None:
            return
        try:
            log_file.write(line)
            log_file.flush()
        except Exception:
            pass

    on_log(i18n.t("sched.header"))
    if log_path:
        # Путь к журналу — единственная строка, которая печатается в stdout
        # всегда: без неё непонятно, куда смотреть после ночного запуска.
        try:
            sys.stdout.write("log: " + log_path + "\n")
        except Exception:
            pass
    try:
        run_scheduled_cleanup(keys, make_restore=make_restore, dry_run_first=dry,
                              on_log=on_log)
        on_log(i18n.t("sched.finished"))
        return 0
    except Exception as exc:
        on_log(i18n.t("log.error") + repr(exc))
        return 1
    finally:
        if log_file is not None:
            try:
                log_file.close()
            except Exception:
                pass


def main():
    # Фоновый режим для автономной задачи Windows (schtasks): без окна, только лог.
    if "--silent-clean" in sys.argv[1:]:
        sys.exit(_silent_clean_headless())

    # Один экземпляр: два окна Swept — это две очистки одного %TEMP%, две
    # записи в журнал и два планировщика. Второй запуск не работает
    # параллельно, а поднимает уже открытое окно.
    first, _handle = core.acquire_single_instance()
    if not first:
        # Заголовок зависит от языка, на котором открыто первое окно, —
        # пробуем оба варианта, не меняя текущий язык процесса.
        titles = [i18n.STRINGS[code]["app.title"] for code in ("ru", "en")]
        if not core.focus_window(titles):
            messagebox.showinfo(i18n.t("app.already_running_title"),
                                i18n.t("app.already_running"))
        return

    app = CleanerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
