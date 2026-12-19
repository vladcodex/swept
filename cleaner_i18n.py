#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
r"""
cleaner_i18n.py — переключение языков интерфейса (русский / английский).

Как это устроено
----------------
    * Все тексты интерфейса собраны в словаре STRINGS по ключам;
      ключ «ru» — исходный текст, «en» — перевод.
    * Модули cleaner_core / cleaner_optimize / cleaner_installer берут
      отсюда же строки журнала и сообщения об ошибках, поэтому журнал
      тоже переключается вместе с интерфейсом.
    * Названия категорий и оптимизаций лежат в самих данных проекта
      (поля title_en / desc_en), а helper fld() выбирает нужный вариант.

Использование:
    import cleaner_i18n as i18n
    i18n.set_language("en")
    print(i18n.t("btn.clean"))          # -> "🧹  Clean"
    print(i18n.fld(item, "title"))      # title_en для en, иначе title
"""

from __future__ import annotations

from cleaner_version import VERSION_TEXT

# Текущий язык: "ru" или "en".
LANG = "ru"

# Названия языков для выпадающего списка. Пишутся на самом языке (эндонимы),
# поэтому список выглядит одинаково при любом текущем языке — как в Reg Organizer.
LANGUAGE_NAMES = {"ru": "Русский", "en": "English"}

# Порядок языков в выпадающем списке.
LANGUAGE_ORDER = ("ru", "en")

# Короткие подписи (использовались прежним переключателем RU/EN).
LANGUAGE_LABELS = tuple((code, code.upper()) for code in LANGUAGE_ORDER)

# Единицы измерения размера (используются в core.format_bytes).
UNITS = {
    "ru": ("Б", "КБ", "МБ", "ГБ", "ТБ"),
    "en": ("B", "KB", "MB", "GB", "TB"),
}


STRINGS = {
    "ru": {
        # ---------------------------------------------------------- общее
        "app.title": "Swept — безопасная очистка системы",
        "admin.chip_yes": "ADMIN",
        "admin.chip_no": "БЕЗ ПРАВ",
        "lang.label": "Язык",

        # ---------------------------------------------- проверка обновлений
        # Плашка в шапке: до нажатия — просто кнопка, сеть не трогается.
        "update.chip": "⭮ ОБНОВЛЕНИЯ",
        "update.checking": "⭮ ПРОВЕРКА…",
        "update.available": "⬆ {0}",
        "update.current": "✔ АКТУАЛЬНО",
        "update.error": "⚠ НЕТ СВЯЗИ",
        "update.log_check": "Проверка обновлений…",
        "update.log_available": "Доступна новая версия {0}. Скачать её можно "
                                "со страницы релизов в настройках.",
        "update.log_current": "Установлена последняя версия ({0}).",
        "update.log_error": "Не удалось проверить обновления: {0}",

        # ------------------------------------------------- окно настроек
        "settings.title": "Настройки",
        "settings.section_ui": "Интерфейс",
        "settings.language_hint": "Язык применяется сразу и запоминается "
                                  "между запусками.",
        "settings.section_behavior": "Поведение",
        "settings.scan_only": "Только сканировать",
        "settings.scan_only_hint": "Кнопка «Очистить» покажет, что удалила бы, "
                                   "но ничего не тронет. Настройка сохраняется.",
        "settings.section_library": "Библиотека правил",
        "settings.library_missing": "Файл правил не найден — работает встроенный "
                                    "набор. Обновление скачает базу winapp2.ini.",
        "settings.library_path": "Файл: {0}",
        "settings.library_bundled": "База: встроенная (безопасные "
                                     "правила Swept)",
        "settings.library_stats": "Разделов в базе: {0} · подходит этому ПК: {1}",
        "settings.library_update": "Обновить библиотеку",
        "settings.library_download": "Скачать библиотеку",
        "settings.library_downloading": "Скачиваю и сохраняю библиотеку…",
        "settings.library_saved": "Библиотека сохранена: {path}",
        "settings.library_dir": "Папка для библиотеки",
        "settings.library_dir_ph": "Пусто = %LOCALAPPDATA%\\Swept "
                                   "(в портативной сборке — рядом с exe)",
        "settings.library_filtered": "Отброшено фильтром безопасности: {n} "
                                     "(разделы с Warning)",
        "settings.library_warning_filtered": "Отброшено фильтром безопасности: "
                                             "{n} (разделы с Warning)",
        "settings.library_safe": "Отмечено по умолчанию (безопасные кэш/лог/temp): {n}",
        "settings.library_community_hint": "Правила сообщества видны в списке, "
                                           "но не отмечены галочкой: по правилам "
                                           "Winapp2/CCleaner их нужно включать "
                                           "самостоятельно. Звёздочка «*» в имени — "
                                           "лишь метка winapp2.ini, а не признак "
                                           "опасности. Разделы с Warning= скрыты "
                                           "фильтром. Проверяйте выбор перед очисткой.",
        "settings.library_updating": "Скачиваю базу правил…",
        "settings.library_done": "База правил обновлена: разделов {0}.",
        "settings.library_failed": "Не удалось обновить базу: {0}",
        "settings.library_err_url": "Внутренняя ошибка: неверный адрес базы.",
        "settings.library_err_write": "Не удалось записать файл: нет прав или места на диске.",
        "settings.library_err_network": "Сетевая ошибка — проверьте подключение к интернету.",
        "settings.library_err_empty": "Сервер вернул пустой файл.",
        "settings.library_err_size": "Файл подозрительно большой — скачивание отменено.",
        "settings.library_err_bad_file": "Скачанный файл не похож на базу winapp2.ini.",
        "settings.library_err_hash": "Файл не совпал с закреплённым SHA-256 — загрузка отменена.",
        "settings.library_url_ph": "Адрес своего winapp2.ini (https, GitHub) — пусто = база сообщества",
        "settings.library_reload": "Перечитать файл с диска",
        "settings.library_reloading": "Перечитываю правила…",
        "settings.library_reloaded": "Файл правил перечитан: разделов {0}.",
        "settings.library_meta": "Версия базы: {version} · обновлена: {updated}",
        "settings.library_auto": "Автообновление безопасных правил при запуске",
        "settings.library_auto_installed": "База правил обновлена автоматически: "
                                           "версия {version}, отфильтровано "
                                           "небезопасных разделов: {dropped}.",
        "settings.library_auto_failed": "Автообновление базы правил не удалось: "
                                        "{error}",
        "settings.library_check": "Проверить версию базы",
        "settings.library_checking": "Проверяю версию базы…",
        "settings.library_new_available": "Доступна новая версия базы: {version}. Нажмите «Обновить библиотеку».",
        "settings.library_up_to_date": "База актуальна: версия {version}.",
        "settings.library_check_failed": "Не удалось проверить версию базы: {error}",
        "settings.library_hint": "По умолчанию — база сообщества с "
                                 "github.com/MoscaDotTo/Winapp2 (лицензия CC BY-SA 4.0, "
                                 "атрибуция и share-alike). Можно указать ссылку на СВОЙ "
                                 "winapp2.ini в GitHub. «Скачать библиотеку» сохраняет "
                                 "файл в выбранной папке и запоминает путь на будущее. "
                                 "Только https с github.com/raw.githubusercontent.com.",
        "settings.section_updates": "Обновления",
        "settings.version_now": "Текущая версия: {0}",
        "settings.check_updates": "Проверить обновления",
        "settings.updates_hint": "Запрос уходит на GitHub только по нажатию — "
                                 "при запуске программа в сеть не ходит.",
        "settings.section_storage": "Где хранятся настройки",
        "settings.storage_registry": "Реестр Windows: {0}",
        "settings.storage_file": "Файл рядом с программой: {0}",
        "settings.storage_unknown": "Расположение определить не удалось.",
        "settings.section_about": "О программе",
        "settings.about_text": "Swept {0} — свободная программа для очистки "
                               "и настройки Windows 10/11. Без рекламы, "
                               "телеметрии и фоновых служб.",
        "settings.open_releases": "Страница релизов",
        "settings.license": "Лицензия MIT",
        "settings.close": "Закрыть",

        # --------------------------------------------------------- вкладки
        # --- оболочка Orbit: модули, рельсы, лента ---
        "app.name": "SWEPT",
        "app.version": VERSION_TEXT,
        "mod.clean": "Очистка",
        "mod.clean.sub": "Категории мусора и кэшей",
        "mod.install": "Установка",
        "mod.install.sub": "Каталог программ и пакеты VC++",
        "mod.optimize": "Оптимизация",
        "mod.optimize.sub": "Безопасные твики Windows",
        "mod.schedule": "Расписание",
        "mod.schedule.sub": "Тихая очистка по расписанию",
        "mod.log": "Журнал",
        "mod.log.sub": "История всех операций",
        "mod.winsxs": "WinSxS",
        "mod.winsxs.sub": "Хранилище компонентов через DISM",
        "mod.apps": "Приложения",
        "mod.apps.sub": "Кэши и логи установленных программ",
        "rail.system": "Система",
        "rail.disk": "Диск C:",
        "rail.temp": "Временные файлы",
        "rail.bin": "Корзина",
        "rail.categories": "Категорий",
        "rail.files": "Файлов к удалению",
        "rail.restore": "Точка восстановления",
        "rail.total": "Освобождено всего",
        "ribbon.back": "Модули",
        "feed.title": "Журнал",
        "orbit.pick": "Выберите модуль на орбите",
        "orbit.reclaim": "Можно освободить",
        "orbit.freed": "Освобождено",
        "orbit.idle": "Нажмите «Анализ», чтобы начать",
        "orbit.ready": "Готово · выберите «Очистить»",
        "orbit.done": "Готово · всё чисто",
        "orbit.busy": "Выполняется…",
        "orbit.busy_sub": "Это может занять время",
        "orbit.found": "{} категорий · {} файлов",
        "clean.actions_hint": "Кнопки «Анализ», «Очистить» и «Стоп» — в нижней ленте.",
        "clean.top": "Крупнейшие категории",
        "clean.top_empty": "Появятся после анализа",
        "clean.rules_show": "Правила",
        "clean.rules_hide": "Скрыть правила",
        "clean.lib_system": "Категории из winapp2.ini",
        "clean.lib_apps": "Приложения из winapp2.ini",
        "clean.lib_loading": "Читаю правила…",
        "clean.lib_hint": "Правила не найдены. Нажмите «Правила» внизу и "
                          "укажите winapp2.ini — или обновите список там же.",
        "clean.lib_empty": "Правила загружены, но ничего подходящего на этом ПК "
                           "в них не найдено.",
        "clean.lib_none_system": "В этом файле правил нет разделов Windows. Они "
                                 "появятся, когда рядом с программой будет "
                                 "полный winapp2.ini.",
        "clean.lib_none_apps": "В этом файле правил нет разделов для программ.",
        "winsxs.b1": "Удаляются только устаревшие компоненты и резервные копии обновлений.",
        "winsxs.b2": "Ключ /ResetBase не используется — последнее обновление остаётся откатываемым.",
        "winsxs.b3": "Очистку нельзя прервать: она занимает от 5 до 20 минут.",

        # ----------------------------- тихая очистка по расписанию
        "sched.title": "Тихая очистка по расписанию",
        "sched.subtitle": "Автоматическая очистка без участия пользователя:\n"
                          "сухой прогон, реальная очистка и авто-создание точки\n"
                          "восстановления перед удалением. Безопасная автоматизация.",
        "sched.enable": "Включить тихую очистку по расписанию",
        "sched.freq": "Частота:",
        "sched.daily": "Ежедневно",
        "sched.weekly": "Еженедельно",
        "sched.time": "Время (чч:мм):",
        "sched.weekday": "День недели:",
        "sched.categories": "Категории для очистки",
        "sched.select_all": "Выбрать всё",
        "sched.clear_all": "Снять всё",
        "sched.restore": "Создавать точку восстановления перед удалением",
        "sched.dry": "Сначала сухой прогон (симуляция), затем реальная очистка",
        "sched.next": "Следующий запуск: {}",
        "sched.next_off": "Расписание выключено",
        "sched.status_idle": "Ожидание расписания…",
        "sched.enabled": "Тихая очистка по расписанию включена.",
        "sched.disabled": "Тихая очистка по расписанию выключена.",
        "sched.busy": "[!] Уже выполняется операция — плановая очистка пропущена.",
        "sched.header": "===== ТИХАЯ ОЧИСТКА ПО РАСПИСАНИЮ =====",
        "sched.dry_header": "===== СУХОЙ ПРОГОН (симуляция) =====",
        "sched.restore_creating": "Создаю точку восстановления перед удалением…",
        "sched.restore_desc": "Swept scheduled cleanup",
        "sched.finished": "Тихая очистка по расписанию завершена.",
        "sched.no_categories": "[!] Не выбрана ни одна категория для тихой очистки — пропускаю.",
        "sched.run_now": "Запустить сейчас",
        "sched.save": "Сохранить расписание",
        "sched.register_task": "Зарегистрировать задачу Windows (нужен админ)",
        "sched.registered": "Задача Windows зарегистрирована: {}",
        "sched.register_failed": "Не удалось зарегистрировать задачу: {}",
        "sched.unregister_task": "Удалить задачу Windows",
        "sched.unregistered": "Задача Windows удалена: {}",
        "sched.unregister_failed": "Не удалось удалить задачу: {}",
        "sched.register_hint": "Автономная задача (schtasks) запускает Swept в фоне,\n"
                               "даже когда окно закрыто. Требует прав администратора.",
        "sched.mon": "Пн", "sched.tue": "Вт", "sched.wed": "Ср",
        "sched.thu": "Чт", "sched.fri": "Пт", "sched.sat": "Сб", "sched.sun": "Вс",

        # --------------------------------------------------------- очистка
        "clean.categories": "Категории очистки",
        "clean.control": "Управление",
        "clean.scan_only": "Только сканирование (не удалять)",
        "clean.total_zero": "Освобождено: 0 Б",
        "clean.total_session": "Освобождено (сессия): {}",
        "clean.total_sim": "Найдено (симуляция): {}",
        "clean.browser_options": "Что очищать",
        "clean.browser_caution": "Удаляет личные данные браузера",

        "dlg.browser_opt_title": "Удаление личных данных",
        "dlg.browser_opt_text": "Вы включаете «{0}». Это безвозвратно удалит "
                                "личные данные браузера (cookie, историю, пароли "
                                "и т.п.). Продолжить?",
        "dlg.warn_shader_cache_title": "Кэш шейдеров видеокарты",
        "dlg.warn_shader_cache_text":
            "«Кэш шейдеров видеокарты» — это уже скомпилированные шейдеры игр "
            "и программ, работающих через GPU.\n\n"
            "Удаление безопасно: они соберутся заново. Но первое время игры "
            "могут подтормаживать и загружаться дольше, пока шейдеры "
            "компилируются. Если место на диске не критично, эту категорию "
            "лучше не отмечать.\n\n"
            "Всё равно включить её?",
        "dlg.confirm_warn_shader_cache":
            "Вместе с остальным будет удалён кэш шейдеров видеокарты: игры "
            "соберут его заново при следующем запуске, возможны "
            "подтормаживания.",
        "btn.analyze": "🔍  Анализ",
        "btn.clean": "🧹  Очистить",
        "btn.stop": "⏹  Стоп",
        "btn.clear_all": "Снять всё",
        "btn.report": "📄  Отчёт",

        # ---------------------------------------------------------- отчёт
        # Выгрузка того, что нашёл анализ: разбор спорной очистки, сравнение
        # двух сканов, передача списка другому человеку.
        "report.dialog_title": "Сохранить отчёт о сканировании",
        "report.saved": "Отчёт сохранён:\n{}\nстрок: {}, размер: {}",
        "report.saved_json": "Отчёт сохранён:\n{}\nкатегорий: {}, размер: {}",
        "report.failed": "Не удалось сохранить отчёт: {}",
        "report.failed_title": "Отчёт",
        "report.empty": "Пока нечего выгружать: сначала выполните анализ.",
        "report.col_category": "Категория",
        "report.col_kind": "Тип",
        "report.col_path": "Путь",
        "report.col_size": "Размер, байт",
        "report.kind_file": "Файл",
        "report.kind_folder": "Папка",
        "report.truncated": "Список обрезан: показаны первые {} строк",
        "report.filter_csv": "Таблица CSV",
        "report.filter_json": "JSON",

        # ------------------------------------------------------- приложения
        "apps.title": "Приложения",
        "apps.search": "Поиск приложения…",
        "apps.show_missing": "Показывать ненайденные",
        "apps.control": "Управление",
        "apps.rules": "{} правил",
        "apps.reg_items": "{} записей реестра",
        "apps.reg_items_short": "+{} реестр",
        "apps.no_safe_rules": "только защищённые пути",
        "apps.not_found": "не найдено",
        "apps.danger_tag": "реестр",
        "apps.empty": "Список пуст: правила не найдены.\n"
                      "Положите winapp2.ini рядом с программой\n"
                      "или укажите файл кнопкой справа.",
        "apps.filter_empty": "Под фильтр ничего не подошло.",
        "apps.show_more": "Показать ещё {}…",
        "apps.selected": "Выбрано приложений: {}",
        "apps.found": "Найдено: {}",
        "apps.total_zero": "Найдено: 0 Б",
        "apps.source_ini": "Файл правил: {}",
        "apps.source_builtin": "winapp2.ini не найден — только встроенные правила.",
        "apps.source_bundled": "Встроенная база: {sections} разделов, "
                               "версия {version}",
        "apps.update_rules": "⬆ Обновить",
        "apps.use_bundled": "↺ Встроенные",
        "apps.rules_updating": "Обновляю базу правил…",
        "apps.rules_update_title": "База правил",
        "apps.rules_updated": "База обновлена: разделов {sections}, "
                              "версия {version}.\n"
                              "Небезопасных отброшено: {dropped}.",
        "apps.rules_updated_log": "База правил обновлена: версия {version}, "
                                  "небезопасных отброшено {dropped}.",
        "apps.rules_update_failed": "Не удалось обновить базу: {}",
        "apps.rules_bundled_on": "Включена встроенная база правил: "
                                 "{sections} разделов.",
        "apps.bundled_missing": "Встроенная база не найдена в этой сборке.",
        "apps.skipped": "Пропущено небезопасных правил: {}",
        "apps.reg_skipped": "Отброшено при разборе правил RegKey: {} (битые или сверх лимита)",
        "apps.pick_ini": "Указать .ini",
        "apps.reload": "Обновить список",
        "apps.import_package": "📦 Импорт",
        "apps.scan_package": "🔎 Проверить",
        "apps.import_title": "Импорт правил из пакета",
        "apps.scan_title": "Проверка пакета правил",
        "apps.package_filter": "Пакет правил (*.zip, *.ini)",
        "apps.package_working": "Разбираю пакет правил: {}",
        "apps.package_report_title": "Проверка пакета",
        "apps.package_report": "Файлов: {files}\nРазделов: {sections}\n"
                               "Безопасных: {safe}\nОтброшено: {dropped}",
        "apps.package_reasons": "Причины: Warning= — {warning}, "
                                "пароли/автозаполнение — {credentials}, "
                                "опасные пути — {unsafe_path}, "
                                "пустые — {empty}",
        "apps.package_dropped_list": "Отброшены, например: {}",
        "apps.package_scan_done": "Проверка пакета: безопасных разделов {safe}, "
                                  "отброшено {dropped}.",
        "apps.package_imported_title": "Правила добавлены",
        "apps.package_imported": "Добавлено разделов: {added}\n"
                                 "Уже было: {existing}\n"
                                 "Отброшено небезопасных: {dropped}\n"
                                 "Файл: {path}",
        "apps.package_imported_log": "Импорт правил: добавлено {added}, уже было "
                                     "{existing}, отброшено небезопасных "
                                     "{dropped}.",
        "apps.package_nothing": "Новых безопасных разделов нет: все уже есть "
                                "в базе или пакет пуст.",
        "apps.package_no_safe": "В пакете нет безопасных разделов: отброшено "
                                "{dropped}. Ничего не добавлено.",
        "apps.package_error_title": "Пакет правил",
        "apps.package_err.unsupported": "Это не пакет правил. Нужен .zip, "
                                        ".ini или папка с .ini.",
        "apps.package_err.empty": "В пакете нет .ini с правилами.",
        "apps.package_err.bad_file": "В пакете не найдено ни одного раздела "
                                     "правил.",
        "apps.package_err.too_big": "Пакет слишком большой — импорт отменён.",
        "apps.package_err.zip": "Архив повреждён или не является zip.",
        "apps.package_err.read": "Не удалось прочитать файл пакета.",
        "apps.package_err.write": "Не удалось записать базу правил.",
        "apps.package_err.missing": "Файл или папка не найдены.",
        "apps.package_err.unknown": "Не удалось разобрать пакет правил.",
        "apps.select_detected": "Выбрать найденные",
        "apps.select_safe": "Всё безопасное",
        "apps.select_all": "Выбрать все",
        "apps.clear_all": "Снять все",
        "apps.actions_hint": "«Анализ» и «Очистить» в нижней ленте работают\n"
                             "с отмеченными приложениями. «Только безопасные»\n"
                             "отмечает все доступные правила, кроме личных данных.",
        "apps.ini_loaded": "Загружен файл правил: {}",
        "apps.ini_empty": "В файле нет правил очистки: {}",
        "apps.ini_bad_title": "Файл правил",
        "apps.scan_hint": "Сначала нажмите «Анализ», чтобы увидеть объём.",

        # --------------------------------------------- хранилище компонентов
        "winsxs.title": "Хранилище компонентов (WinSxS)",
        "winsxs.sub": "официальная команда DISM",
        "winsxs.state_unknown": "Надо чистить: —",
        "winsxs.state_yes": "Надо чистить: ДА",
        "winsxs.state_no": "Надо чистить: НЕТ",
        "winsxs.state_fail": "Надо чистить: не удалось проверить",
        "winsxs.check": "Проверить",
        "winsxs.clean": "Очистить WinSxS",
        "winsxs.recheck": "Проверить снова",
        "winsxs.detail": "Хранилище: {} · освободится ≈{}",
        "winsxs.detail_no": "Хранилище: {}",
        "winsxs.detail_pkgs": "пакетов: {}",
        "winsxs.last": "последняя очистка: {}",
        "winsxs.checking": "Проверяю хранилище компонентов…",
        "winsxs.cleaning": "Очищаю хранилище компонентов (5–20 минут)…",
        "winsxs.hint": "WinSxS нельзя чистить удалением файлов — только штатной "
                       "командой DISM. Очистка безопасна: последнее обновление "
                       "остаётся откатываемым.",
        "winsxs.fail_admin": "Нужны права администратора",
        "winsxs.fail_start": "Не удалось запустить DISM",
        "winsxs.fail_timeout": "Превышено время ожидания DISM",
        "winsxs.fail_generic": "Не удалось выполнить операцию DISM",
        "winsxs.fail_unparsed": "DISM завершился, но отчёт не распознан",
        "winsxs.stopped": "Проверка остановлена",
        "winsxs.need_yes": "нужна",
        "winsxs.need_no": "не нужна",
        "dlg.winsxs_title": "Очистка WinSxS",
        "dlg.winsxs_text": "Запустить официальную очистку хранилища компонентов?\n\n"
                           "Удалятся устаревшие компоненты обновлений "
                           "(≈{}).\n"
                           "Операция занимает 5–20 минут, прерывать её нельзя.\n"
                           "Windows не будет перезагружен.",
        "dlg.winsxs_close": "Очистка хранилища компонентов уже выполняется.\n\n"
                            "Прервать её нельзя: если закрыть программу, DISM "
                            "продолжит работу в фоне.\n\n"
                            "Закрыть окно?",
        "log.winsxs_start": "Проверка хранилища компонентов (DISM)…",
        "log.winsxs_recommended": "Рекомендация DISM: очистка {}",
        "log.winsxs_clean_start": "Очистка хранилища компонентов (DISM)…",
        "log.winsxs_clean_done": "Хранилище компонентов очищено",
        "log.winsxs_failed": "Ошибка DISM (код {})",

        # ------------------------------------------------------- установка
        "install.title": "📦  Установка и обновление программ",
        "install.search_ph": "Название программы, например: 7zip, vscode, notepad++",
        "install.results": "Результаты поиска",
        "install.hint": "Здесь появятся найденные программы.\n"
                        "Введите название в поле выше и нажмите «Поиск».",
        "install.no_results": "Ничего не найдено.\n"
                              "Попробуйте другое название или введите ID пакета вручную.",
        "install.count": "— {} шт.",
        "install.found": "Найдено пакетов: {} — щёлкните нужную строку",
        "install.truncated": "— показаны {} из {} (уточните запрос)",
        "install.upgrading_all_hint": "Обновление пакетов…\n"
                                      "Подробный вывод — на вкладке «Журнал».",
        "install.vc_hint": "Установка Visual C++ Redistributable…\n"
                           "Ход установки — на вкладке «Журнал».",
        "presets.title": "Популярные программы",
        "presets.subtitle": "выберите набор и отметьте нужные программы",
        "presets.count": "{} программ",
        "presets.choose": "Выбрать",
        "presets.dialog_title": "Набор «{}»",
        "presets.dialog_hint": "Отметьте программы, которые нужно установить. "
                               "Уже установленные будут пропущены.",
        "presets.select_all": "Отметить все",
        "presets.select_none": "Снять все",
        "presets.install_selected": "Установить ({})",
        "presets.nothing_selected": "Ничего не отмечено — поставьте галочки "
                                    "или нажмите «Отмена».",
        "presets.close": "Отмена",
        "install.preset_hint": "Установка набора «{}»…\n"
                               "Ход установки — на вкладке «Журнал».",
        "pkg.installing_set": "Установка набора «{}»…",
        "log.preset_header": "--- НАБОР: {} ---",
        "log.preset_all_ok": "Все отмеченные программы установлены",
        "log.preset_partial": "Набор установлен не полностью",
        "msg.preset_done": "Установка набора завершена: отмечено программ — {}.",
        "msg.preset_partial": "Не все программы набора установились.\n"
                              "Подробности — на вкладке «Журнал».",
        "install.col_num": "№",
        "install.col_name": "Название",
        "install.col_id": "ID пакета",
        "install.col_version": "Версия",
        "btn.search": "🔍  Поиск",
        "btn.upgrade_all": "🔄  Обновить всё",
        "btn.install": "⬇  Установить",
        "btn.upgrade": "⬆  Обновить",
        "btn.select": "Выбрать",
        "btn.install_vc": "⬇  Установить всё сразу",
        "vc.label": "Visual C++ Redistributable (все версии 2005–2022, x86 и x64):",
        "installer.checking": "Проверка установщика…",
        "installer.ok": "Прямая установка доступна",
        "installer.missing": "⚠  Нужны права администратора для установки",
        "pkg.not_selected": "Пакет не выбран — щёлкните строку",
        "pkg.selected": "Выбран: {}  —  {}",
        "pkg.manual": "Выбран (вручную): {}",
        "pkg.number": "Номер или ID:",
        "pkg.entry_ph": "например: 1  или  7zip.7zip",
        "pkg.chosen": "Пакет выбран. Нажмите «Установить» или «Обновить».",
        "pkg.manual_set": "Пакет задан вручную: {}",
        "pkg.source_manual": "вручную",
        "pkg.selected_status": "Выбран пакет: {}",
        "pkg.searching": "Поиск '{}'…",
        "pkg.updating": "Обновление {}…",
        "pkg.installing": "Установка {}…",
        "pkg.upgrading_all": "Обновление всех пакетов…",
        "pkg.installing_vc": "Установка VC++ Redistributable…",
        "pkg.nothing_found": "Поиск не дал результатов",

        # ---------------------------------------------------- оптимизация
        "opt.title": "Оптимизации Windows 10/11",
        "opt.note": "Только безопасные и обратимые настройки.\n"
                    "Не удаляет файлы и не ломает систему.",
        "opt.control": "Управление",
        "opt.os": "ОС: {} (build {}) | редакция: {}",
        "opt.admin_note": "Пункты с пометкой «админ» требуют прав администратора.\n"
                          "Без админа они будут безопасно пропущены.",
        "btn.apply": "⚙  Применить выбранное",
        "btn.restore_point": "🛡  Точка восстановления",
        "btn.backup": "💾  Бэкап",
        "browser.menu": "🌐  Браузеры",
        "browser.title": "Браузеры",
        "browser.private": "🕶  Приватное окно",
        "browser.cache_only": "🧹  Очищать только кэш",
        "browser.note": "Куки, история и пароли не удаляются",
        "browser.none": "Браузеры не найдены",
        "browser.opened": "Открыто приватное окно: {}",
        "browser.open_failed": "Не удалось открыть браузер: он не найден "
                               "или не запустился.",
        "browser.cache_only_title": "Только кэш",
        "browser.cache_only_done": "Включён режим «только кэш» для браузеров "
                                   "(отмечено: {n}). Куки, история, формы и "
                                   "пароли не удаляются — нажмите «Очистить».",
        "browser.cache_only_status": "Браузеры: только кэш",
        "btn.mark_safe": "Отметить безопасные",
        "opt.running": "Оптимизация Windows…",
        "opt.restore_running": "Создание точки восстановления…",
        "opt.restore_creating": "Создаю точку восстановления системы…",
        "opt.restore_ok": "Точка восстановления создана.",
        "opt.restore_skip": "Точка восстановления не создана: {}",
        "opt.restore_skip_no_admin": "Без прав администратора точку восстановления создать нельзя — пропускаем.",
        "opt.restore_fail": "Не удалось создать точку восстановления",
        "opt.undo_hint": "Кнопка ↩ возвращает прежнее значение: Swept сохранил его "
                         "перед правкой.",
        "btn.rollback": "↩  Откат изменений",
        "btn.undo_item": "↩",

        # ------------------------------------------- откат: снимки реестра
        "undo.title": "Откат изменений",
        "undo.section_reg": "СНИМКИ РЕЕСТРА",
        "undo.section_rp": "ТОЧКИ ВОССТАНОВЛЕНИЯ WINDOWS",
        "undo.reg_hint": "Перед каждой правкой Swept сохранял прежнее значение. "
                         "Здесь видно, что можно вернуть — и куда.",
        "undo.empty": "Изменений нет — откатывать нечего.",
        "undo.values": "{} значений",
        "undo.btn_item": "Отменить",
        "undo.btn_all": "Отменить всё",
        "undo.confirm_item": "Вернуть прежние значения для «{}»?",
        "undo.confirm_all": "Вернуть прежние значения для всех пунктов ({} шт.)?",
        "undo.done": "Возвращено значений: {}",
        "undo.partial": "Возвращено {}, не удалось {}: {}",
        "undo.nothing": "Для этого пункта нет снимка.",
        "undo.reboot_hint": "Часть настроек вступит в силу после перезапуска "
                            "проводника или Windows.",
        "undo.no_admin": "Для отката нужны права администратора.",
        "undo.busy": "Откатываю…",
        "undo.close": "Закрыть",
        "log.undo_start": "Откат «{}»: {} значений",
        "log.undo_ok": "Возвращено значений: {}",
        "log.undo_error": "Ошибка отката: {}",

        # --------------------------------------- откат: точки восстановления
        "rp.title": "Точки восстановления",
        "rp.hint": "Список точек, созданных Windows. Восстановление откатывает "
                   "систему, драйверы и программы к выбранной точке "
                   "и перезагружает компьютер.",
        "rp.loading": "Читаю список точек…",
        "rp.empty": "Точек восстановления нет.",
        "rp.disabled": "Защита системы выключена для системного диска — Windows "
                       "не создаёт точки. Включается в «Панель управления → "
                       "Восстановление».",
        "rp.seq": "точка №{}",
        "rp.restore": "Восстановить",
        "rp.create": "Создать точку",
        "rp.refresh": "Обновить",
        "rp.confirm_title": "Восстановление системы",
        "rp.confirm_text": "Восстановить систему по точке «{}»?\n\n"
                           "Windows перезагрузится, а изменения после этой точки "
                           "будут потеряны. Сохраните работу.",
        "rp.started": "Восстановление запущено (точка №{}). Компьютер "
                      "перезагрузится.",
        "rp.fail": "Не удалось восстановить: {}",
        "rp.created": "Точка восстановления создана.",
        "rp.create_fail": "Точка не создана: {}",
        "rp.no_admin": "Нужны права администратора.",
        "rp.busy": "Выполняется…",

        # ----------------------------------------------------------- трей
        "tray.open": "Открыть Swept",
        "tray.clean": "Очистить %TEMP% и корзину",
        "tray.hide": "Свернуть в трей",
        "tray.quit": "Выход",
        "tray.tip": "Swept · свободно {}",
        "tray.hint_title": "Swept свёрнут в трей",
        "tray.hint_text": "Программа работает. Двойной клик по иконке вернёт окно.",
        "tray.clean_confirm_title": "Быстрая очистка",
        "tray.clean_confirm_text": "Очистить %TEMP% и Корзину? Файлы будут "
                                   "удалены без возможности отмены.",
        "tray.cleaned": "Очищено: {}",
        "tray.unavailable": "Трей недоступен в этой системе.",
        "app.already_running_title": "Swept уже запущен",
        "app.already_running": "Окно программы уже открыто — оно поднято "
                               "на передний план.",

        # --------------------------------------------- разбор «почему тормозит»
        "diag.title": "РАЗБОР: ПОЧЕМУ ТОРМОЗИТ",
        "diag.run": "Разобрать",
        "diag.scanning": "Измеряю систему…",
        "diag.idle": "Измерю систему и покажу, что именно её замедляет.",
        "diag.verdict_excellent": "Отлично — всё в порядке",
        "diag.verdict_good": "Хорошо, есть мелочи",
        "diag.verdict_fair": "Есть что поправить",
        "diag.verdict_bad": "Сильно тормозит",
        "diag.no_causes": "Причин не найдено",
        "diag.more": "и ещё {n}…",
        "diag.fix": "Отметить исправления ({n})",
        "diag.fix_none": "Исправлять нечего",
        "diag.already": "Всё найденное уже отмечено — проверьте список.",
        "diag.marked": "Отмечено пунктов: {n} — проверьте список и нажмите "
                       "«Применить выбранное».",
        "diag.delta": "Было {old} → стало {new} ({sign}{diff})",
        "diag.cause_startup_many": "Автозагрузка: {n} программ",
        "diag.cause_disk_low": "Диск {drive} — свободно {free} ({pct}%)",
        "diag.cause_disk_hdd": "Системный диск — HDD",
        "diag.cause_ram_low": "ОЗУ всего {gb} ГБ",
        "diag.cause_ram_full": "ОЗУ занята на {pct}%",
        "diag.cause_telemetry": "Телеметрия и диагностика работают",
        "diag.cause_gamedvr": "Game DVR пишет в фоне",
        "diag.cause_background": "Фоновые приложения разрешены",
        "diag.cause_power": "Схема питания: {plan}",
        "diag.cause_visualfx": "Визуальные эффекты на максимум",
        "diag.cause_junk": "Мусора на {size} ({count} файлов) — можно освободить",
        "diag.junk_hint": "Что можно освободить:",
        "diag.junk_top": "Больше всего: {place} — {size}",
        "diag.junk_action": "Найти и отметить",
        "diag.junk_busy": "Сначала дождитесь завершения текущей операции.",
        "diag.junk_busy_title": "Операция уже идёт",
        "diag.junk_place_temp": "временные файлы",
        "diag.junk_place_update": "кэш обновлений",
        "diag.junk_place_prefetch": "Prefetch",
        "diag.junk_place_dumps": "дампы сбоев",
        "diag.junk_place_recycle": "Корзина",
        "diag.plan_high": "высокая производительность",
        "diag.plan_balanced": "сбалансированная",
        "diag.plan_saver": "экономия энергии",
        "diag.plan_other": "своя",

        # ---------------------------------------------------------- журнал
        "log.title": "📋  Журнал операций",
        "status.ready": "Готово к работе",
        "status.rules_package": "Разбираю пакет правил…",
        "status.done": "Готово",
        "status.stopping": "Останавливаю…",
        "status.scanning": "Сканирование…",
        "status.cleaning": "Очистка…",
        "status.opt_done": "Оптимизация завершена",
        "status.restore_done": "Точка восстановления создана",
        "status.backup_running": "Создаю бэкап…",
        "status.backup_done": "Бэкап создан",
        "status.error": "Ошибка",

        # --------------------------------------------------------- диалоги
        "dlg.ok": "Готово",
        "dlg.error": "Ошибка",
        "dlg.optimization": "Оптимизация",
        "dlg.restore_done": "Точка восстановления",
        "dlg.backup_title": "Бэкап Swept",
        "dlg.backup_done": "Бэкап сохранён:\n{}\n\nНастроек: {}\nЗаписей реестра: {}",
        "dlg.confirm": "Подтверждение",
        "dlg.library_title": "Библиотека обновлена",
        "dlg.library_restart": "База правил обновлена: разделов {0}.\n\n"
                               "Перезапустить программу, чтобы применить новые "
                               "правила полностью?",
        "dlg.no_admin_title": "Нет прав администратора",
        "dlg.no_admin_text": "Программа запущена без прав администратора.\n\n"
                             "Часть системных файлов (C:\\Windows\\Temp, кэш обновлений) "
                             "будет недоступна и пропущена.\n\n"
                             "Чтобы получить права, нажмите на плашку «Без прав» "
                             "в шапке окна.",
        "dlg.no_admin_ask": "Программа запущена без прав администратора.\n\n"
                            "Часть системных файлов (C:\\Windows\\Temp, кэш обновлений) "
                            "будет недоступна и пропущена.\n\n"
                            "Перезапустить с правами администратора?",
        "dlg.no_categories_title": "Нет категорий",
        "dlg.no_categories_text": "Отметьте хотя бы одну категорию.",
        "dlg.confirm_clean_title": "Подтверждение очистки",
        "dlg.confirm_clean_text": "Будет выполнено РЕАЛЬНОЕ удаление файлов в выбранных "
                                  "категориях.\n\nПродолжить?",
        "dlg.browser_running_title": "Браузеры запущены",
        "dlg.browser_running_text": "Запущены браузеры: {}.\n\nИх кэш, история и куки могут "
                                    "быть заняты работающими процессами, и очистка пропустит "
                                    "часть файлов или не сможет удалить их.\n\n"
                                    "Закрыть браузеры перед очисткой?",
        "dlg.browser_running_scan_text": "Запущены браузеры: {}.\n\nИх кэш, история и куки "
                                    "могут быть заняты процессами: анализ покажет "
                                    "неполный результат.\n\n"
                                    "Закрыть браузеры перед анализом?",
        "dlg.recycle_title": "Очистка Корзины",
        "dlg.recycle_text": "В Корзине {} объектов ({}).\n\nФайлы будут удалены "
                            "БЕЗВОЗВРАТНО. Очистить Корзину сейчас?",
        "dlg.pkg_select_title": "Выбор пакета",
        "dlg.pkg_select_text": "Введите номер из списка результатов или ID пакета.",
        "dlg.close_title": "Операция выполняется",
        "dlg.close_text": "Идёт операция. Прервать её и закрыть программу?",
        "dlg.bad_number_title": "Неверный номер",
        "dlg.bad_number_text": "В списке {} пакетов. Введите номер от 1 до {}.",
        "dlg.empty_query_title": "Пустой запрос",
        "dlg.empty_query_text": "Введите название программы для поиска.",
        "dlg.installer_title": "Установка",
        "dlg.installer_text": "Безопасный установщик ещё не готов или нет прав администратора.\n"
                           "Запустите Swept от имени администратора и попробуйте снова.",
        "dlg.install_pkg_text": "Установить '{}'?\n\n"
                                "Файл будет скачан с официального сайта, проверен по цифровой "
                                "подписи и запущен в тихом режиме.",
        "dlg.upgrade_pkg_text": "Обновить '{}'?",
        "dlg.upgrade_all_text": "Проверить обновления?\n\n"
                                "Лаунчеры обновляются автоматически при запуске — "
                                "отдельное обновление не требуется.",
        "dlg.vc_text": "Установить все Visual C++ Redistributable (2005–2022) "
                       "для x86 и x64?\n\n"
                       "Всего {} пакетов. Файлы скачиваются с сайта Microsoft, проверяются "
                       "по цифровой подписи и ставятся по очереди.\n"
                       "Ход установки — на вкладке «Журнал».",
        "dlg.no_items_title": "Нет пунктов",
        "dlg.no_items_text": "Отметьте хотя бы один пункт оптимизации.",
        "dlg.hibernate_title": "Гибернация",
        "dlg.hibernate_text": "Вы выбрали «Отключить гибернацию».\n\n"
                              "Это освободит место, но отключит быстрый запуск Windows.\n"
                              "Вернуть можно командой: powercfg /h on\n\nПродолжить?",
        "dlg.debloat_title": "Удаление приложений",
        "dlg.debloat_text": "Вы выбрали «Удалить встроенные приложения».\n\n"
                            "Будут удалены рекламные/доп. приложения (Погода, Новости, "
                            "Карты, Skype, пасьянсы, Candy Crush и т.п.) у текущего "
                            "пользователя.\n"
                            "Системные приложения и ваши данные НЕ затрагиваются.\n"
                            "Вернуть всё можно из Microsoft Store.\n\nПродолжить?",

        # ---------------------------------------------- журнал (интерфейс)
        "log.ui_error": "[ОШИБКА ИНТЕРФЕЙСА] ",
        "log.error": "[ОШИБКА] ",
        "log.admin_ok": "[i] Запущено с правами администратора — доступны все категории.",
        "log.admin_no_1": "[!] Нет прав администратора. Часть системных файлов "
                          "(Windows\\Temp, кэш обновлений) будет пропущена.",
        "log.admin_no_2": "    Для полной очистки запустите программу от имени администратора.",
        "log.elevate_failed": "[!] Запрос на перезапуск с правами ушёл, но новая копия "
                              "не появилась. Работаем в этом окне без прав.",
        "log.restart_failed": "Перезапуск не удался: ",
        "log.stop_requested": "[!] Запрошена остановка…",
        "log.scan_header": "========== СКАНИРОВАНИЕ ==========",
        "log.clean_header": "========== ОЧИСТКА ({}) ==========",
        "log.result_header": "========== ИТОГ ==========",
        "log.mode_sim": "симуляция",
        "log.mode_real": "реальное удаление",
        "log.scan_total": "  Всего найдено: {}",
        "log.browsers_busy": "[!] Запущены браузеры: {} — их кэш/история/куки заняты "
                             "и будут пропущены.",
        "log.browsers_closing": "  ⏳ Закрываю браузеры: {}…",
        "log.browsers_closed": "  ✔ Браузеры закрыты: {}.",
        "log.browsers_close_failed": "  ⚠ Не удалось закрыть браузеры: {} — очистка "
                                     "продолжится без закрытия.",
        "log.browsers_skipped": "  ⚠ Браузеры оставлены открытыми: {} — их правила "
                                "пропущены.",
        "log.recycle_cancelled": "  ⚠ Корзина пропущена: пользователь не подтвердил "
                                 "её очистку.",
        "log.analysis_status": "Анализ завершён: {}",
        "log.analysis_text": "Анализ завершён.\n\nНайдено: {}\nОбъём: {}",
        "log.clean_result": "{}\n"
                            "  Удалено файлов: {}\n"
                            "  Пропущено файлов: {}\n"
                            "  Ошибок удаления: {}\n"
                            "  Освобождено: {}",
        "log.recycle_result": "  Корзина: очищено объектов — {}",
        "log.recycle_result_sim": "  Корзина: будет очищено объектов — {}",
        "log.reg_result": "  Записей реестра: удалено {}, пропущено {}, ошибок {}",
        "log.clean_denied": "  ⛔ Отказано в доступе к {} объектам — они остались "
                            "в списке. Запустите программу от имени "
                            "администратора или проверьте владельца файлов.",
        # Программа собирается с requireAdministrator, поэтому в обычном
        # запуске «запустите от админа» — неверный совет: права уже есть.
        # Отказ в этом случае означает владельца/ACL, а не недостаток прав.
        "log.clean_denied_admin": "  ⛔ Отказано в доступе к {} объектам — они "
                                  "остались в списке. Права администратора уже "
                                  "есть: проверьте владельца файлов "
                                  "(SYSTEM/TrustedInstaller) и отдельные "
                                  "разрешения, например на журнал безопасности.",
        "log.clean_done": "ОЧИСТКА ЗАВЕРШЕНА",
        "log.sim_done": "СИМУЛЯЦИЯ (файлы не удалялись)",
        "log.clean_stopped": "ОЧИСТКА ОСТАНОВЛЕНА ПОЛЬЗОВАТЕЛЕМ — часть "
                             "объектов могла остаться.",
        "log.scan_stopped": "Анализ остановлен. Найдено: {} объектов, {}.",
        "status.stopped": "Остановлено",
        "log.finished_error": "Завершено с ошибкой",
        "log.error_text": "Произошла ошибка:\n{}",
        "log.search_done": "Поиск завершён",
        "log.search_error": "Ошибка поиска",
        "log.install_header": "========== УСТАНОВКА ==========",
        "log.upgrade_header": "========== ОБНОВЛЕНИЕ ==========",
        "log.upgrade_all_header": "========== ОБНОВЛЕНИЕ ВСЕХ ПАКЕТОВ ==========",
        "log.vc_header": "========== УСТАНОВКА VC++ REDISTRIBUTABLE ==========",
        "log.result_prefix": "РЕЗУЛЬТАТ: {}",
        "log.success": "УСПЕХ",
        "log.failure": "ОШИБКА",
        "log.no_updates": "ОБНОВЛЕНИЙ НЕ ТРЕБУЕТСЯ",
        "log.vc_all_ok": "УСПЕХ — все установлены",
        "log.vc_partial": "ЧАСТИЧНО/ЕСТЬ ОШИБКИ — см. выше",
        "log.opt_header": "========== ОПТИМИЗАЦИЯ WINDOWS ==========",
        "log.opt_item": "--- {} {} ---",
        "log.opt_ok": "  ✔ выполнено",
        "log.opt_skipped": "  ⛔ пропущено (нет прав администратора)",
        "log.opt_unsupported": "  ⛔ недоступно: Windows защищает это значение реестра",
        "log.opt_failed": "  ⚠ ошибка: {}",
        "log.opt_unknown": "неизвестная",
        "log.opt_stopped": "[!] Остановлено пользователем.",
        "log.opt_result": "Оптимизация завершена:\n"
                          "  Выполнено: {}\n"
                          "  Пропущено (нет прав админа): {}\n"
                          "  Недоступно в этой сборке Windows: {}\n"
                          "  Ошибки: {}",
        "log.opt_detail": "  • {} — {}",
        "log.diag_marked": "  ✔ разбор: отмечено пунктов — {}",
        "log.junk_jump": "  ✔ переход к очистке: отмечено категорий — {}",
        "log.diag_report": "  • разбор системы: {}/100 — причин: {}",
        "log.restore_ok": "  ✔ точка восстановления системы создана",
        "log.restore_fail": "  ⚠ не удалось создать точку восстановления: {}",
        "log.restore_no_admin": "  ⚠ нужны права администратора — точка восстановления не создана",
        "log.backup_start": "Создаю бэкап настроек, правил и реестра…",
        "log.backup_ok": "  ✔ бэкап создан: {} (настроек: {}, записей реестра: {})",
        "log.backup_fail": "  ⛔ не удалось создать бэкап: {}",
        "msg.install_done": "Установка завершена.",
        "msg.install_error": "Ошибка при установке.",
        "msg.upgrade_done": "Обновление завершено.",
        "msg.upgrade_error": "Ошибка при обновлении.",
        "msg.no_updates": "Обновлений не найдено — все программы уже актуальны.",
        "msg.vc_done": "Установка VC++ завершена.",
        "msg.vc_partial": "Часть пакетов не установилась — подробности в журнале.",

        # ------------------------------------------- сообщения ядра (core)
        "core.recycle_stat": "[Корзина] объектов: {}, объём: {}",
        "core.reg_found": "[Реестр] найдено записей: {}",
        "core.reg_summary": "[Реестр] удалено: {}, пропущено: {}, ошибок: {}, копия: {}",
        # Причины отказа cleaner_registry.allowed(). Раньше они попадали в
        # журнал как есть — по-английски, посреди русского текста. Теперь
        # каждая переводится; см. reg_reason().
        "reg.reason.bad_rule": "некорректное правило",
        "reg.reason.root_unsupported": "корень {} не поддерживается",
        "reg.reason.root_unknown": "неизвестный корень реестра {}",
        "reg.reason.admin": "нужны права администратора ({})",
        "reg.reason.hku_sid": "в HKU нужен подключ с SID и путь ниже него",
        "reg.reason.protected": "защищённая ветка",
        "reg.reason.protected_system": "системная ветка Windows — не трогаем",
        "reg.reason.swept": "настройки Swept",
        "reg.reason.swept_parent": "родитель настроек Swept",
        "reg.reason.protected_parent": "родитель защищённой ветки",
        "reg.reason.too_shallow": "слишком короткий путь",
        "reg.reason.not_windows": "не Windows",
        "core.no_folder": "[пропуск] нет папки: {}",
        "core.root_unsafe": "[пропуск] небезопасный путь: {}",
        "core.root_reparse": "[пропуск] путь является ссылкой (junction/symlink): {}",
        "core.root_personal": "[пропуск] путь ведёт в личную папку пользователя: {}",
        "core.scanning": "Сканирование: {} ({}/{})",
        "core.cleaning": "Очистка: {} ({}/{})",
        # Сообщения журнала ОЧИСТКИ: текст без иконки и отступа — их задаёт
        # уровень события в cleaner_log.py (единый форматтер).
        "core.log_section": "═══ {} ═══",
        "core.log_removed": "удалено: {}",
        "core.log_simulated": "(симуляция) {}",
        "core.protected": "защищено, пропуск: {}",
        "core.busy": "занято/нет доступа: {}",
        "core.evtx_cleared": "журнал событий очищен: {}",
        "core.evtx_denied": "журнал событий защищён: {} — нужны права "
                            "администратора",
        "core.evtx_security": "журнал безопасности защищён: {} — нужно "
                              "право «Управление аудитом и журналом "
                              "безопасности»",
        "core.evtx_skip": "журнал занят службой событий: {} — пропущен",
        "core.denied": "отказано в доступе: {} — нужны права "
                       "администратора или другой владелец файла",
        "core.credential": "учётные данные не удаляются: {} — пароли, "
                           "ключи и автозаполнение остаются на месте",
        "core.denied_more": "…и ещё {} файлов без прав доступа "
                            "(всего {}) — запустите от имени администратора",
        "core.sim_recycle": "(симуляция) очистка Корзины",
        "core.recycle_ok": "Корзина очищена",
        "core.recycle_fail": "не удалось очистить Корзину",

        # -------------------------------------- сообщения оптимизации (opt)
        "opt.admin_required": "нужны права администратора",
        "opt.admin_suffix": " (нужны права администратора)",
        "opt.key_protected": "Windows защищает это значение реестра — изменение недоступно",
        "opt.power_list_fail": "не удалось получить список схем электропитания",
        "opt.not_windows": "[!] Модуль оптимизации работает только в Windows.",
        "opt.need_build": "требуется Windows 11 25H2/26H2 (build {} или новее)",
        "opt.need_build_max": "требуется сборка не новее {}",
        "opt.reserved_storage_unknown": "не удалось определить состояние зарезервированного хранилища",
        "opt.items_count": "Оптимизация: {} пунктов",
        "opt.live_title": "Ход выполнения",
        "opt.badge_admin": " · админ",
        "opt.applying_step": "Применяю {}/{}: {}",
        "opt.item_stopped": "не выполнялось",

        # ------------------------------------ сообщения установщика (installer)
        "inst.timeout": "Превышено время ожидания ({} сек)",
        "inst.latest": "Уже последняя версия.\n",
        "inst.log_install": "Установка '{}'...",
        "inst.log_upgrade": "Обновление '{}'...",
        "inst.log_item": "--- {} ({}) ---",
        "inst.status_ok": "ОК",
        "inst.status_error": "ОШИБКА",
        "inst.log_upgrade_all": "Обновление всех пакетов... "
                                "Это может занять несколько минут.",
        "inst.bad_id": "Некорректный ID пакета: «{}».\n"
                       "Допустимы только латиница, цифры и символы . _ + -",
        "inst.bad_query": "Некорректный поисковый запрос: «{}».\n"
                          "Запрос не должен начинаться с дефиса и быть длиннее 128 символов.",
    },

    "en": {
        # ---------------------------------------------------------- общее
        "app.title": "Swept — safe Windows cleanup",
        "admin.chip_yes": "ADMIN",
        "admin.chip_no": "NO ADMIN",
        "lang.label": "Language",

        # ------------------------------------------------ update check
        # Header chip: a plain button until pressed — no network before that.
        "update.chip": "⭮ UPDATES",
        "update.checking": "⭮ CHECKING…",
        "update.available": "⬆ {0}",
        "update.current": "✔ UP TO DATE",
        "update.error": "⚠ NO CONNECTION",
        "update.log_check": "Checking for updates…",
        "update.log_available": "Version {0} is available. Download it from "
                                "the releases page in Settings.",
        "update.log_current": "The latest version is installed ({0}).",
        "update.log_error": "Could not check for updates: {0}",

        # ---------------------------------------------------- settings window
        "settings.title": "Settings",
        "settings.section_ui": "Interface",
        "settings.language_hint": "Applied immediately and remembered "
                                  "between runs.",
        "settings.section_behavior": "Behaviour",
        "settings.scan_only": "Scan only",
        "settings.scan_only_hint": "The Clean button will report what it would "
                                   "delete without touching anything. Saved.",
        "settings.section_library": "Rule library",
        "settings.library_missing": "No rule file found — the built-in set is in "
                                    "use. Updating downloads the winapp2.ini database.",
        "settings.library_path": "File: {0}",
        "settings.library_bundled": "Database: built-in (Swept "
                                    "safe rules)",
        "settings.library_stats": "Sections in the database: {0} · usable here: {1}",
        "settings.library_update": "Update library",
        "settings.library_download": "Download library",
        "settings.library_downloading": "Downloading and saving the library…",
        "settings.library_saved": "Library saved to: {path}",
        "settings.library_dir": "Save library to folder",
        "settings.library_dir_ph": "Empty = %LOCALAPPDATA%\\Swept "
                                   "(next to the exe in portable mode)",
        "settings.library_filtered": "Dropped by the safety filter: {n} "
                                     "(Warning sections)",
        "settings.library_warning_filtered": "Dropped by the safety filter: {n} "
                                             "(Warning sections)",
        "settings.library_safe": "Checked by default (safe cache/log/temp): {n}",
        "settings.library_community_hint": "Community rules are listed but not "
                                           "checked: Winapp2/CCleaner expects you "
                                           "to enable them yourself. A trailing "
                                           "'*' only marks a winapp2.ini entry — "
                                           "it is not a danger flag. Warning= "
                                           "sections are filtered out. Review "
                                           "your selection before cleaning.",
        "settings.library_updating": "Downloading the rule database…",
        "settings.library_done": "Rule database updated: {0} sections.",
        "settings.library_failed": "Could not update the database: {0}",
        "settings.library_err_url": "Internal error: the database address is invalid.",
        "settings.library_err_write": "Could not write the file: no permission or no disk space.",
        "settings.library_err_network": "Network error — check your internet connection.",
        "settings.library_err_empty": "The server returned an empty file.",
        "settings.library_err_size": "The file is suspiciously large — download cancelled.",
        "settings.library_err_bad_file": "The downloaded file does not look like a winapp2.ini database.",
        "settings.library_err_hash": "The file does not match the pinned SHA-256 — download cancelled.",
        "settings.library_url_ph": "Your winapp2.ini URL (https, GitHub) — empty = community database",
        "settings.library_reload": "Reload file from disk",
        "settings.library_reloading": "Reloading rules…",
        "settings.library_reloaded": "Rules file reloaded: {0} sections.",
        "settings.library_meta": "Database version: {version} · updated: {updated}",
        "settings.library_auto": "Auto-update safe rules at startup",
        "settings.library_auto_installed": "Rules updated automatically: version "
                                           "{version}, unsafe sections filtered: "
                                           "{dropped}.",
        "settings.library_auto_failed": "Could not auto-update the rule "
                                        "database: {error}",
        "settings.library_check": "Check database version",
        "settings.library_checking": "Checking database version…",
        "settings.library_new_available": "A newer database is available: {version}. Click 'Update library'.",
        "settings.library_up_to_date": "Database is up to date: version {version}.",
        "settings.library_check_failed": "Could not check the database version: {error}",
        "settings.library_hint": "By default the community database from "
                                 "github.com/MoscaDotTo/Winapp2 is used (CC BY-SA 4.0, "
                                 "attribution + share-alike). You can point to YOUR OWN "
                                 "winapp2.ini on GitHub. 'Download library' saves the "
                                 "file to the chosen folder and remembers the path. "
                                 "HTTPS on github.com/raw.githubusercontent.com only.",
        "settings.section_updates": "Updates",
        "settings.version_now": "Current version: {0}",
        "settings.check_updates": "Check for updates",
        "settings.updates_hint": "The request goes to GitHub only when you press "
                                 "it — nothing is sent at startup.",
        "settings.section_storage": "Where settings are stored",
        "settings.storage_registry": "Windows registry: {0}",
        "settings.storage_file": "File next to the program: {0}",
        "settings.storage_unknown": "Could not determine the location.",
        "settings.section_about": "About",
        "settings.about_text": "Swept {0} — free software for cleaning and "
                               "tuning Windows 10/11. No ads, no telemetry, "
                               "no background services.",
        "settings.open_releases": "Releases page",
        "settings.license": "MIT license",
        "settings.close": "Close",

        # --------------------------------------------------------- вкладки
        # --- Orbit shell: modules, rails, ribbon ---
        "app.name": "SWEPT",
        "app.version": VERSION_TEXT,
        "mod.clean": "Cleanup",
        "mod.clean.sub": "Junk and cache categories",
        "mod.install": "Install",
        "mod.install.sub": "App catalog and VC++ packages",
        "mod.optimize": "Optimize",
        "mod.optimize.sub": "Safe Windows tweaks",
        "mod.schedule": "Schedule",
        "mod.schedule.sub": "Silent cleanup on a schedule",
        "mod.log": "Log",
        "mod.log.sub": "History of every operation",
        "mod.winsxs": "WinSxS",
        "mod.winsxs.sub": "Component store via DISM",
        "mod.apps": "Applications",
        "mod.apps.sub": "Caches and logs of installed apps",
        "rail.system": "System",
        "rail.disk": "Drive C:",
        "rail.temp": "Temp files",
        "rail.bin": "Recycle Bin",
        "rail.categories": "Categories",
        "rail.files": "Files to remove",
        "rail.restore": "Restore point",
        "rail.total": "Freed in total",
        "ribbon.back": "Modules",
        "feed.title": "Log",
        "orbit.pick": "Pick a module on the orbit",
        "orbit.reclaim": "Reclaimable",
        "orbit.freed": "Freed",
        "orbit.idle": "Press Analyze to start",
        "orbit.ready": "Ready · choose Clean",
        "orbit.done": "Done · all clear",
        "orbit.busy": "Working…",
        "orbit.busy_sub": "This may take a while",
        "orbit.found": "{} categories · {} files",
        "clean.actions_hint": "Analyze, Clean and Stop are in the bottom ribbon.",
        "clean.top": "Largest categories",
        "clean.top_empty": "Appear after analysis",
        "clean.rules_show": "Rules",
        "clean.rules_hide": "Hide rules",
        "clean.lib_system": "Categories from winapp2.ini",
        "clean.lib_apps": "Applications from winapp2.ini",
        "clean.lib_loading": "Reading rules…",
        "clean.lib_hint": "No rules found. Press “Rules” at the bottom and "
                          "point to winapp2.ini — or reload the list there.",
        "clean.lib_empty": "Rules are loaded, but nothing suitable was found "
                           "on this PC.",
        "clean.lib_none_system": "This rule file has no Windows sections. They "
                                 "appear once a full winapp2.ini sits next to "
                                 "the program.",
        "clean.lib_none_apps": "This rule file has no program sections.",
        "winsxs.b1": "Only outdated components and update backups are removed.",
        "winsxs.b2": "/ResetBase is never used — the latest update stays rollbackable.",
        "winsxs.b3": "Cleanup cannot be interrupted: it takes 5 to 20 minutes.",

        # ----------------------------- quiet scheduled cleanup
        "sched.title": "Quiet scheduled cleanup",
        "sched.subtitle": "Automatic cleanup with no user interaction:\n"
                          "dry run, real cleanup and an automatic restore point\n"
                          "before deletion. Safe automation.",
        "sched.enable": "Enable quiet scheduled cleanup",
        "sched.freq": "Frequency:",
        "sched.daily": "Daily",
        "sched.weekly": "Weekly",
        "sched.time": "Time (hh:mm):",
        "sched.weekday": "Weekday:",
        "sched.categories": "Categories to clean",
        "sched.select_all": "Select all",
        "sched.clear_all": "Clear all",
        "sched.restore": "Create a restore point before deletion",
        "sched.dry": "Run a dry run (simulation) first, then real cleanup",
        "sched.next": "Next run: {}",
        "sched.next_off": "Schedule is off",
        "sched.status_idle": "Waiting for the schedule…",
        "sched.enabled": "Quiet scheduled cleanup is enabled.",
        "sched.disabled": "Quiet scheduled cleanup is disabled.",
        "sched.busy": "[!] An operation is already running — scheduled cleanup skipped.",
        "sched.header": "===== QUIET SCHEDULED CLEANUP =====",
        "sched.dry_header": "===== DRY RUN (simulation) =====",
        "sched.restore_creating": "Creating a restore point before deletion…",
        "sched.restore_desc": "Swept scheduled cleanup",
        "sched.finished": "Quiet scheduled cleanup finished.",
        "sched.no_categories": "[!] No category selected for quiet cleanup — skipping.",
        "sched.run_now": "Run now",
        "sched.save": "Save schedule",
        "sched.register_task": "Register Windows task (admin required)",
        "sched.registered": "Windows task registered: {}",
        "sched.register_failed": "Failed to register task: {}",
        "sched.unregister_task": "Remove Windows task",
        "sched.unregistered": "Windows task removed: {}",
        "sched.unregister_failed": "Failed to remove task: {}",
        "sched.register_hint": "An offline task (schtasks) runs Swept in the background,\n"
                               "even with the window closed. Requires admin to register.",
        "sched.mon": "Mon", "sched.tue": "Tue", "sched.wed": "Wed",
        "sched.thu": "Thu", "sched.fri": "Fri", "sched.sat": "Sat", "sched.sun": "Sun",

        # --------------------------------------------------------- очистка
        "clean.categories": "Cleanup categories",
        "clean.control": "Controls",
        "clean.scan_only": "Scan only (do not delete)",
        "clean.total_zero": "Freed: 0 B",
        "clean.total_session": "Freed (session): {}",
        "clean.total_sim": "Found (simulation): {}",
        "clean.browser_options": "What to clean",
        "clean.browser_caution": "Removes the browser's personal data",

        "dlg.browser_opt_title": "Removing personal data",
        "dlg.browser_opt_text": "You are enabling “{0}”. This will permanently "
                                "delete the browser's personal data (cookies, "
                                "history, passwords, etc.). Continue?",
        "dlg.warn_shader_cache_title": "GPU shader cache",
        "dlg.warn_shader_cache_text":
            "The GPU shader cache holds shaders that games and GPU apps have "
            "already compiled.\n\n"
            "Deleting it is safe — they get rebuilt. But for a while games may "
            "stutter and load slower while shaders are compiled again. If you "
            "are not short on disk space, it is better to leave this category "
            "off.\n\n"
            "Enable it anyway?",
        "dlg.confirm_warn_shader_cache":
            "The GPU shader cache will be deleted along with everything else: "
            "games will rebuild it on their next launch, which can cause "
            "temporary stutter.",
        "btn.analyze": "🔍  Analyze",
        "btn.clean": "🧹  Clean",
        "btn.stop": "⏹  Stop",
        "btn.clear_all": "Clear all",
        "btn.report": "📄  Report",

        # ------------------------------------------------------------ report
        # Export of what the analysis found: reviewing a disputed cleanup,
        # comparing two scans, handing the list to someone else.
        "report.dialog_title": "Save scan report",
        "report.saved": "Report saved:\n{}\nrows: {}, size: {}",
        "report.saved_json": "Report saved:\n{}\ncategories: {}, size: {}",
        "report.failed": "Could not save the report: {}",
        "report.failed_title": "Report",
        "report.empty": "Nothing to export yet — run the analysis first.",
        "report.col_category": "Category",
        "report.col_kind": "Kind",
        "report.col_path": "Path",
        "report.col_size": "Size, bytes",
        "report.kind_file": "File",
        "report.kind_folder": "Folder",
        "report.truncated": "List truncated: first {} rows shown",
        "report.filter_csv": "CSV table",
        "report.filter_json": "JSON",

        # ------------------------------------------------------- applications
        "apps.title": "Applications",
        "apps.search": "Search an application…",
        "apps.show_missing": "Show undetected",
        "apps.control": "Control",
        "apps.rules": "{} rules",
        "apps.reg_items": "{} registry entries",
        "apps.reg_items_short": "+{} registry",
        "apps.no_safe_rules": "protected paths only",
        "apps.not_found": "not found",
        "apps.danger_tag": "registry",
        "apps.empty": "The list is empty: no rules were found.\n"
                      "Put winapp2.ini next to the program\n"
                      "or pick a file with the button on the right.",
        "apps.filter_empty": "Nothing matches the filter.",
        "apps.show_more": "Show {} more…",
        "apps.selected": "Applications selected: {}",
        "apps.found": "Found: {}",
        "apps.total_zero": "Found: 0 B",
        "apps.source_ini": "Rules file: {}",
        "apps.source_builtin": "winapp2.ini not found — built-in rules only.",
        "apps.source_bundled": "Built-in database: {sections} sections, "
                               "version {version}",
        "apps.update_rules": "⬆ Update",
        "apps.use_bundled": "↺ Built-in",
        "apps.rules_updating": "Updating the rules database…",
        "apps.rules_update_title": "Rules database",
        "apps.rules_updated": "Database updated: {sections} sections, "
                              "version {version}.\n"
                              "Unsafe sections dropped: {dropped}.",
        "apps.rules_updated_log": "Rules database updated: version {version}, "
                                  "unsafe dropped {dropped}.",
        "apps.rules_update_failed": "Could not update the database: {}",
        "apps.rules_bundled_on": "Built-in rules database enabled: "
                                 "{sections} sections.",
        "apps.bundled_missing": "The built-in database is missing in this build.",
        "apps.skipped": "Unsafe rules skipped: {}",
        "apps.reg_skipped": "RegKey rules dropped while parsing: {} (malformed or over the limit)",
        "apps.pick_ini": "Choose .ini",
        "apps.reload": "Reload list",
        "apps.import_package": "📦 Import",
        "apps.scan_package": "🔎 Check",
        "apps.import_title": "Import rules from a package",
        "apps.scan_title": "Check a rules package",
        "apps.package_filter": "Rules package (*.zip, *.ini)",
        "apps.package_working": "Reading rules package: {}",
        "apps.package_report_title": "Package check",
        "apps.package_report": "Files: {files}\nSections: {sections}\n"
                               "Safe: {safe}\nDropped: {dropped}",
        "apps.package_reasons": "Reasons: Warning= — {warning}, "
                                "passwords/autofill — {credentials}, "
                                "unsafe paths — {unsafe_path}, "
                                "empty — {empty}",
        "apps.package_dropped_list": "Dropped, for example: {}",
        "apps.package_scan_done": "Package check: {safe} safe sections, "
                                  "{dropped} dropped.",
        "apps.package_imported_title": "Rules added",
        "apps.package_imported": "Sections added: {added}\n"
                                 "Already present: {existing}\n"
                                 "Unsafe dropped: {dropped}\n"
                                 "File: {path}",
        "apps.package_imported_log": "Rules import: added {added}, already "
                                     "present {existing}, unsafe dropped "
                                     "{dropped}.",
        "apps.package_nothing": "No new safe sections: everything is already "
                                "in the library or the package is empty.",
        "apps.package_no_safe": "The package has no safe sections: {dropped} "
                                "dropped. Nothing was added.",
        "apps.package_error_title": "Rules package",
        "apps.package_err.unsupported": "This is not a rules package. Use a "
                                        ".zip, .ini or a folder with .ini.",
        "apps.package_err.empty": "The package contains no .ini rules.",
        "apps.package_err.bad_file": "No rules sections found in the package.",
        "apps.package_err.too_big": "The package is too large — import "
                                    "cancelled.",
        "apps.package_err.zip": "The archive is damaged or not a zip.",
        "apps.package_err.read": "Could not read the package file.",
        "apps.package_err.write": "Could not write the rules library.",
        "apps.package_err.missing": "File or folder not found.",
        "apps.package_err.unknown": "Could not parse the rules package.",
        "apps.select_detected": "Select detected",
        "apps.select_safe": "All safe",
        "apps.select_all": "Select all",
        "apps.clear_all": "Clear all",
        "apps.actions_hint": "“Analyze” and “Clean” in the bottom bar work\n"
                             "with the checked applications. “Safe only” keeps\n"
                             "all available rules except personal data checked.",
        "apps.ini_loaded": "Rules file loaded: {}",
        "apps.ini_empty": "No cleanup rules in the file: {}",
        "apps.ini_bad_title": "Rules file",
        "apps.scan_hint": "Run “Analyze” first to see the size.",

        # --------------------------------------------- component store
        "winsxs.title": "Component store (WinSxS)",
        "winsxs.sub": "official DISM command",
        "winsxs.state_unknown": "Cleanup needed: —",
        "winsxs.state_yes": "Cleanup needed: YES",
        "winsxs.state_no": "Cleanup needed: NO",
        "winsxs.state_fail": "Cleanup needed: check failed",
        "winsxs.check": "Check",
        "winsxs.clean": "Clean WinSxS",
        "winsxs.recheck": "Check again",
        "winsxs.detail": "Store: {} · frees ≈{}",
        "winsxs.detail_no": "Store: {}",
        "winsxs.detail_pkgs": "packages: {}",
        "winsxs.last": "last cleanup: {}",
        "winsxs.checking": "Analyzing the component store…",
        "winsxs.cleaning": "Cleaning the component store (5–20 minutes)…",
        "winsxs.hint": "WinSxS cannot be cleaned by deleting files — only with the "
                       "official DISM command. It is safe: the latest update stays "
                       "uninstallable.",
        "winsxs.fail_admin": "Administrator rights required",
        "winsxs.fail_start": "Could not start DISM",
        "winsxs.fail_timeout": "DISM timed out",
        "winsxs.fail_generic": "DISM operation failed",
        "winsxs.fail_unparsed": "DISM finished but the report was not recognized",
        "winsxs.stopped": "Check stopped",
        "winsxs.need_yes": "required",
        "winsxs.need_no": "not required",
        "dlg.winsxs_title": "WinSxS cleanup",
        "dlg.winsxs_text": "Run the official component store cleanup?\n\n"
                           "Superseded update components will be removed "
                           "(≈{}).\n"
                           "It takes 5–20 minutes and cannot be interrupted.\n"
                           "Windows will not be restarted.",
        "dlg.winsxs_close": "The component store cleanup is already running.\n\n"
                            "It cannot be interrupted: if you close the program, "
                            "DISM keeps working in the background.\n\n"
                            "Close the window?",
        "log.winsxs_start": "Analyzing the component store (DISM)…",
        "log.winsxs_recommended": "DISM recommendation: cleanup {}",
        "log.winsxs_clean_start": "Cleaning the component store (DISM)…",
        "log.winsxs_clean_done": "Component store cleaned",
        "log.winsxs_failed": "DISM error (code {})",

        # ------------------------------------------------------- установка
        "install.title": "📦  Install and update apps",
        "install.search_ph": "App name, e.g. 7zip, vscode, notepad++",
        "install.results": "Search results",
        "install.hint": "Found packages will appear here.\n"
                        "Type a name in the field above and press Search.",
        "install.no_results": "Nothing found.\n"
                              "Try another name or enter the package ID manually.",
        "install.count": "— {} found",
        "install.found": "Packages found: {} — click the one you need",
        "install.truncated": "— showing {} of {} (narrow your query)",
        "install.upgrading_all_hint": "Updating packages…\n"
                                      "Detailed output is on the Log tab.",
        "install.vc_hint": "Installing Visual C++ Redistributable…\n"
                           "Progress is shown on the Log tab.",
        "presets.title": "Popular apps",
        "presets.subtitle": "pick a set and tick the apps you need",
        "presets.count": "{} apps",
        "presets.choose": "Choose",
        "presets.dialog_title": "Set “{}”",
        "presets.dialog_hint": "Tick the apps you want to install. "
                               "Already installed ones are skipped.",
        "presets.select_all": "Select all",
        "presets.select_none": "Clear all",
        "presets.install_selected": "Install ({})",
        "presets.nothing_selected": "Nothing is ticked — select at least one app "
                                    "or press Cancel.",
        "presets.close": "Cancel",
        "install.preset_hint": "Installing the “{}” set…\n"
                               "Progress is shown on the Log tab.",
        "pkg.installing_set": "Installing the “{}” set…",
        "log.preset_header": "--- SET: {} ---",
        "log.preset_all_ok": "All selected apps were installed",
        "log.preset_partial": "The set was installed only partially",
        "msg.preset_done": "The set is installed: {} apps selected.",
        "msg.preset_partial": "Not every app from the set was installed.\n"
                              "Details are on the Log tab.",
        "install.col_num": "No.",
        "install.col_name": "Name",
        "install.col_id": "Package ID",
        "install.col_version": "Version",
        "btn.search": "🔍  Search",
        "btn.upgrade_all": "🔄  Update all",
        "btn.install": "⬇  Install",
        "btn.upgrade": "⬆  Upgrade",
        "btn.select": "Select",
        "btn.install_vc": "⬇  Install all at once",
        "vc.label": "Visual C++ Redistributable (all versions 2005–2022, x86 and x64):",
        "installer.checking": "Checking installer…",
        "installer.ok": "Direct install available",
        "installer.missing": "⚠  Administrator rights are required for installation",
        "pkg.not_selected": "No package selected — click a row",
        "pkg.selected": "Selected: {}  —  {}",
        "pkg.manual": "Selected (manual): {}",
        "pkg.number": "Number or ID:",
        "pkg.entry_ph": "e.g. 1  or  7zip.7zip",
        "pkg.chosen": "Package selected. Press Install or Upgrade.",
        "pkg.manual_set": "Package set manually: {}",
        "pkg.source_manual": "manual",
        "pkg.selected_status": "Package selected: {}",
        "pkg.searching": "Searching '{}'…",
        "pkg.updating": "Updating {}…",
        "pkg.installing": "Installing {}…",
        "pkg.upgrading_all": "Updating all packages…",
        "pkg.installing_vc": "Installing VC++ Redistributable…",
        "pkg.nothing_found": "The search returned nothing",

        # ---------------------------------------------------- оптимизация
        "opt.title": "Windows 10/11 optimizations",
        "opt.note": "Safe and reversible settings only.\n"
                    "No files are deleted and the system stays intact.",
        "opt.control": "Controls",
        "opt.os": "OS: {} (build {}) | edition: {}",
        "opt.admin_note": "Items marked “admin” require administrator rights.\n"
                          "Without them they are skipped safely.",
        "btn.apply": "⚙  Apply selected",
        "btn.restore_point": "🛡  Restore point",
        "btn.backup": "💾  Backup",
        "browser.menu": "🌐  Browsers",
        "browser.title": "Browsers",
        "browser.private": "🕶  Private window",
        "browser.cache_only": "🧹  Clean cache only",
        "browser.note": "Cookies, history and passwords are kept",
        "browser.none": "No browsers found",
        "browser.opened": "Private window opened: {}",
        "browser.open_failed": "Could not open the browser: it was not found "
                               "or failed to start.",
        "browser.cache_only_title": "Cache only",
        "browser.cache_only_done": "Cache-only mode enabled for browsers "
                                   "(selected: {n}). Cookies, history, forms "
                                   "and passwords are kept — press Clean.",
        "browser.cache_only_status": "Browsers: cache only",
        "btn.mark_safe": "Mark safe defaults",
        "opt.running": "Optimizing Windows…",
        "opt.restore_running": "Creating restore point…",
        "opt.restore_creating": "Creating a system restore point…",
        "opt.restore_ok": "Restore point created.",
        "opt.restore_skip": "Restore point not created: {}",
        "opt.restore_skip_no_admin": "Without administrator rights a restore point cannot be created — skipping.",
        "opt.restore_fail": "Failed to create a restore point",
        "opt.undo_hint": "The ↩ button restores the previous value: Swept saved "
                         "it before the change.",
        "btn.rollback": "↩  Roll back changes",
        "btn.undo_item": "↩",

        # -------------------------------------- rollback: registry snapshots
        "undo.title": "Roll back changes",
        "undo.section_reg": "REGISTRY SNAPSHOTS",
        "undo.section_rp": "WINDOWS RESTORE POINTS",
        "undo.reg_hint": "Before every change Swept saved the previous value. "
                         "Here you can see what can be restored — and to what.",
        "undo.empty": "No changes recorded — nothing to roll back.",
        "undo.values": "{} values",
        "undo.btn_item": "Undo",
        "undo.btn_all": "Undo all",
        "undo.confirm_item": "Restore the previous values for “{}”?",
        "undo.confirm_all": "Restore the previous values for all items ({})?",
        "undo.done": "Values restored: {}",
        "undo.partial": "Restored {}, failed {}: {}",
        "undo.nothing": "There is no snapshot for this item.",
        "undo.reboot_hint": "Some settings take effect after Explorer or "
                            "Windows restarts.",
        "undo.no_admin": "Rolling back requires administrator rights.",
        "undo.busy": "Rolling back…",
        "undo.close": "Close",
        "log.undo_start": "Rolling back “{}”: {} values",
        "log.undo_ok": "Values restored: {}",
        "log.undo_error": "Rollback error: {}",

        # ------------------------------------ rollback: restore points
        "rp.title": "Restore points",
        "rp.hint": "Points created by Windows. Restoring rolls the system, "
                   "drivers and programs back to the chosen point and reboots "
                   "the computer.",
        "rp.loading": "Reading the list of points…",
        "rp.empty": "No restore points.",
        "rp.disabled": "System Protection is off for the system drive — Windows "
                       "creates no points. Turn it on in Control Panel → "
                       "Recovery.",
        "rp.seq": "point #{}",
        "rp.restore": "Restore",
        "rp.create": "Create point",
        "rp.refresh": "Refresh",
        "rp.confirm_title": "System restore",
        "rp.confirm_text": "Restore the system to “{}”?\n\n"
                           "Windows will reboot and changes made after this "
                           "point will be lost. Save your work.",
        "rp.started": "Restore started (point #{}). The computer will reboot.",
        "rp.fail": "Restore failed: {}",
        "rp.created": "Restore point created.",
        "rp.create_fail": "Point not created: {}",
        "rp.no_admin": "Administrator rights required.",
        "rp.busy": "Working…",

        # ----------------------------------------------------------- tray
        "tray.open": "Open Swept",
        "tray.clean": "Clean %TEMP% and Recycle Bin",
        "tray.hide": "Minimize to tray",
        "tray.quit": "Quit",
        "tray.tip": "Swept · {} free",
        "tray.hint_title": "Swept is in the tray",
        "tray.hint_text": "The program keeps running. Double-click the icon to "
                          "bring the window back.",
        "tray.clean_confirm_title": "Quick cleanup",
        "tray.clean_confirm_text": "Clean %TEMP% and the Recycle Bin? The files "
                                   "will be deleted permanently.",
        "tray.cleaned": "Cleaned: {}",
        "tray.unavailable": "The tray is not available on this system.",
        "app.already_running_title": "Swept is already running",
        "app.already_running": "The window is already open — it has been brought "
                               "to the front.",

        # ------------------------------------------------ "why it's slow" audit
        "diag.title": "AUDIT: WHY IT'S SLOW",
        "diag.run": "Analyse",
        "diag.scanning": "Measuring the system…",
        "diag.idle": "I'll measure the system and show what slows it down.",
        "diag.verdict_excellent": "Excellent — nothing to fix",
        "diag.verdict_good": "Good, minor things only",
        "diag.verdict_fair": "Worth fixing",
        "diag.verdict_bad": "Seriously slow",
        "diag.no_causes": "No causes found",
        "diag.more": "and {n} more…",
        "diag.fix": "Tick fixes ({n})",
        "diag.fix_none": "Nothing to fix",
        "diag.already": "Everything found is already ticked — check the list.",
        "diag.marked": "Ticked {n} item(s) — review the list and press "
                       "\"Apply selected\".",
        "diag.delta": "Was {old} → now {new} ({sign}{diff})",
        "diag.cause_startup_many": "Startup: {n} programs",
        "diag.cause_disk_low": "Drive {drive} — {free} free ({pct}%)",
        "diag.cause_disk_hdd": "System drive is an HDD",
        "diag.cause_ram_low": "Only {gb} GB of RAM",
        "diag.cause_ram_full": "RAM is {pct}% full",
        "diag.cause_telemetry": "Telemetry and diagnostics are running",
        "diag.cause_gamedvr": "Game DVR records in the background",
        "diag.cause_background": "Background apps are allowed",
        "diag.cause_power": "Power plan: {plan}",
        "diag.cause_visualfx": "Visual effects are maxed out",
        "diag.cause_junk": "{size} of junk ({count} files) can be freed",
        "diag.junk_hint": "What can be freed:",
        "diag.junk_top": "Largest: {place} — {size}",
        "diag.junk_action": "Find and select",
        "diag.junk_busy": "Wait for the current operation to finish first.",
        "diag.junk_busy_title": "Operation in progress",
        "diag.junk_place_temp": "temporary files",
        "diag.junk_place_update": "update cache",
        "diag.junk_place_prefetch": "Prefetch",
        "diag.junk_place_dumps": "crash dumps",
        "diag.junk_place_recycle": "Recycle Bin",
        "diag.plan_high": "high performance",
        "diag.plan_balanced": "balanced",
        "diag.plan_saver": "power saver",
        "diag.plan_other": "custom",

        # ---------------------------------------------------------- журнал
        "log.title": "📋  Operations log",
        "status.ready": "Ready",
        "status.rules_package": "Reading rules package…",
        "status.done": "Done",
        "status.stopping": "Stopping…",
        "status.scanning": "Scanning…",
        "status.cleaning": "Cleaning…",
        "status.opt_done": "Optimization finished",
        "status.restore_done": "Restore point created",
        "status.backup_running": "Creating backup…",
        "status.backup_done": "Backup created",
        "status.error": "Error",

        # --------------------------------------------------------- диалоги
        "dlg.ok": "Done",
        "dlg.error": "Error",
        "dlg.optimization": "Optimization",
        "dlg.restore_done": "Restore point",
        "dlg.backup_title": "Swept backup",
        "dlg.backup_done": "Backup saved:\n{}\n\nSettings: {}\nRegistry entries: {}",
        "dlg.confirm": "Confirm",
        "dlg.library_title": "Library updated",
        "dlg.library_restart": "The rule database was updated: {0} sections.\n\n"
                               "Restart the program to apply the new rules in full?",
        "dlg.no_admin_title": "Administrator rights required",
        "dlg.no_admin_text": "The program is running without administrator rights.\n\n"
                             "Some system files (C:\\Windows\\Temp, update cache) will be "
                             "unavailable and skipped.\n\n"
                             "To get them, click the \"NO ADMIN\" badge in the window "
                             "header.",
        "dlg.no_admin_ask": "The program is running without administrator rights.\n\n"
                            "Some system files (C:\\Windows\\Temp, update cache) will be "
                            "unavailable and skipped.\n\n"
                            "Restart with administrator rights?",
        "dlg.no_categories_title": "No categories",
        "dlg.no_categories_text": "Select at least one category.",
        "dlg.confirm_clean_title": "Confirm cleanup",
        "dlg.confirm_clean_text": "Files in the selected categories will be ACTUALLY "
                                  "deleted.\n\nContinue?",
        "dlg.browser_running_title": "Browsers are running",
        "dlg.browser_running_text": "Browsers are running: {}.\n\nTheir cache, history and "
                                    "cookies may be locked by the running processes, so the "
                                    "cleanup will skip or fail to delete some files.\n\n"
                                    "Close the browsers before cleaning?",
        "dlg.browser_running_scan_text": "Browsers are running: {}.\n\nTheir cache, history "
                                    "and cookies may be locked by those processes, so "
                                    "the analysis may be incomplete.\n\n"
                                    "Close the browsers before analysis?",
        "dlg.recycle_title": "Empty the Recycle Bin",
        "dlg.recycle_text": "The Recycle Bin holds {} items ({}).\n\nThese files will "
                            "be deleted PERMANENTLY. Empty it now?",
        "dlg.pkg_select_title": "Select package",
        "dlg.pkg_select_text": "Enter a number from the results list or a package ID.",
        "dlg.close_title": "Operation in progress",
        "dlg.close_text": "An operation is running. Interrupt it and close the app?",
        "dlg.bad_number_title": "Invalid number",
        "dlg.bad_number_text": "The list has {} packages. Enter a number from 1 to {}.",
        "dlg.empty_query_title": "Empty query",
        "dlg.empty_query_text": "Enter an app name to search for.",
        "dlg.installer_title": "Install",
        "dlg.installer_text": "The secure installer is not ready yet, or administrator "
                           "rights are missing.\nRun Swept as administrator and try again.",
        "dlg.install_pkg_text": "Install '{}'?\n\n"
                                "The file is downloaded from the official site, checked "
                                "against its digital signature and run silently.",
        "dlg.upgrade_pkg_text": "Upgrade '{}'?",
        "dlg.upgrade_all_text": "Check for updates?\n\n"
                                "Launchers update themselves on start — a separate "
                                "upgrade is not required.",
        "dlg.vc_text": "Install all Visual C++ Redistributable (2005–2022) "
                       "for x86 and x64?\n\n"
                       "{} packages in total. Files are downloaded from Microsoft, "
                       "verified against their signatures and installed one by one.\n"
                       "Progress is shown on the Log tab.",
        "dlg.no_items_title": "No items",
        "dlg.no_items_text": "Select at least one optimization item.",
        "dlg.hibernate_title": "Hibernation",
        "dlg.hibernate_text": "You selected “Disable hibernation”.\n\n"
                              "This frees disk space but turns off Windows Fast Startup.\n"
                              "Revert with: powercfg /h on\n\nContinue?",
        "dlg.debloat_title": "App removal",
        "dlg.debloat_text": "You selected “Remove built-in apps”.\n\n"
                            "Promotional and extra apps (Weather, News, Maps, Skype, "
                            "Solitaire, Candy Crush, etc.) will be removed for the "
                            "current user.\n"
                            "System apps and your data are NOT affected.\n"
                            "Everything can be reinstalled from the Microsoft Store.\n\n"
                            "Continue?",

        # ---------------------------------------------- журнал (интерфейс)
        "log.ui_error": "[UI ERROR] ",
        "log.error": "[ERROR] ",
        "log.admin_ok": "[i] Running as administrator — all categories are available.",
        "log.admin_no_1": "[!] No administrator rights. Some system files "
                          "(Windows\\Temp, update cache) will be skipped.",
        "log.admin_no_2": "    For a full cleanup run the program as administrator.",
        "log.elevate_failed": "[!] The request to restart with rights was sent, but the "
                              "new copy never appeared. Continuing in this window "
                              "without them.",
        "log.restart_failed": "Restart failed: ",
        "log.stop_requested": "[!] Stop requested…",
        "log.scan_header": "========== SCANNING ==========",
        "log.clean_header": "========== CLEANUP ({}) ==========",
        "log.result_header": "========== RESULT ==========",
        "log.mode_sim": "simulation",
        "log.mode_real": "actual deletion",
        "log.scan_total": "  Total found: {}",
        "log.browsers_busy": "[!] Browsers are running: {} — their cache/history/cookies "
                             "are in use and will be skipped.",
        "log.browsers_closing": "  ⏳ Closing browsers: {}…",
        "log.browsers_closed": "  ✔ Browsers closed: {}.",
        "log.browsers_close_failed": "  ⚠ Could not close the browsers: {} — cleanup will "
                                     "continue without closing them.",
        "log.browsers_skipped": "  ⚠ Browsers left open: {} — their rules were skipped.",
        "log.recycle_cancelled": "  ⚠ Recycle Bin skipped: emptying was not confirmed.",
        "log.analysis_status": "Analysis finished: {}",
        "log.analysis_text": "Analysis finished.\n\nFound: {}\nSize: {}",
        "log.clean_result": "{}\n"
                            "  Files deleted: {}\n"
                            "  Files skipped: {}\n"
                            "  Delete errors: {}\n"
                            "  Freed: {}",
        "log.recycle_result": "  Recycle Bin: objects emptied — {}",
        "log.recycle_result_sim": "  Recycle Bin: objects to empty — {}",
        "log.reg_result": "  Registry entries: removed {}, skipped {}, errors {}",
        "log.clean_denied": "  ⛔ Access denied for {} items — they stay in the "
                            "list. Run the program as administrator or check "
                            "file ownership.",
        "log.clean_denied_admin": "  ⛔ Access denied for {} items — they stay "
                                  "in the list. Administrator rights are already "
                                  "active: check file ownership "
                                  "(SYSTEM/TrustedInstaller) and separate "
                                  "permissions such as the Security event log.",
        "log.clean_done": "CLEANUP FINISHED",
        "log.sim_done": "SIMULATION (no files were deleted)",
        "log.clean_stopped": "CLEANUP STOPPED BY THE USER — some objects may "
                             "remain.",
        "log.scan_stopped": "Analysis stopped. Found: {} objects, {}.",
        "status.stopped": "Stopped",
        "log.finished_error": "Finished with errors",
        "log.error_text": "An error occurred:\n{}",
        "log.search_done": "Search finished",
        "log.search_error": "Search error",
        "log.install_header": "========== INSTALLATION ==========",
        "log.upgrade_header": "========== UPGRADE ==========",
        "log.upgrade_all_header": "========== UPDATING ALL PACKAGES ==========",
        "log.vc_header": "========== INSTALLING VC++ REDISTRIBUTABLE ==========",
        "log.result_prefix": "RESULT: {}",
        "log.success": "SUCCESS",
        "log.failure": "FAILED",
        "log.no_updates": "NO UPDATES REQUIRED",
        "log.vc_all_ok": "SUCCESS — all installed",
        "log.vc_partial": "PARTIAL / ERRORS — see above",
        "log.opt_header": "========== WINDOWS OPTIMIZATION ==========",
        "log.opt_item": "--- {} {} ---",
        "log.opt_ok": "  ✔ done",
        "log.opt_skipped": "  ⛔ skipped (no administrator rights)",
        "log.opt_unsupported": "  ⛔ unavailable: Windows protects this registry value",
        "log.opt_failed": "  ⚠ error: {}",
        "log.opt_unknown": "unknown",
        "log.opt_stopped": "[!] Stopped by the user.",
        "log.opt_result": "Optimization finished:\n"
                          "  Done: {}\n"
                          "  Skipped (no admin rights): {}\n"
                          "  Unavailable on this Windows build: {}\n"
                          "  Errors: {}",
        "log.opt_detail": "  • {} — {}",
        "log.diag_marked": "  ✔ audit: items ticked — {}",
        "log.junk_jump": "  ✔ cleanup view: categories ticked — {}",
        "log.diag_report": "  • system audit: {}/100 — causes: {}",
        "log.restore_ok": "  ✔ system restore point created",
        "log.restore_fail": "  ⚠ failed to create restore point: {}",
        "log.restore_no_admin": "  ⚠ administrator rights required — restore point not created",
        "log.backup_start": "Creating backup of settings, rules and registry…",
        "log.backup_ok": "  ✔ backup created: {} (settings: {}, registry entries: {})",
        "log.backup_fail": "  ⛔ failed to create backup: {}",
        "msg.install_done": "Installation finished.",
        "msg.install_error": "Installation failed.",
        "msg.upgrade_done": "Upgrade finished.",
        "msg.upgrade_error": "Upgrade failed.",
        "msg.no_updates": "No updates found — every app is up to date.",
        "msg.vc_done": "VC++ installation finished.",
        "msg.vc_partial": "Some packages failed to install — see the log.",

        # ------------------------------------------- сообщения ядра (core)
        "core.recycle_stat": "[Recycle Bin] items: {}, size: {}",
        "core.reg_found": "[Registry] entries found: {}",
        "core.reg_summary": "[Registry] removed: {}, skipped: {}, errors: {}, backup: {}",
        "reg.reason.bad_rule": "bad rule",
        "reg.reason.root_unsupported": "root {} is not supported",
        "reg.reason.root_unknown": "unknown registry root {}",
        "reg.reason.admin": "administrator rights required ({})",
        "reg.reason.hku_sid": "HKU needs a SID subkey and a path below it",
        "reg.reason.protected": "protected branch",
        "reg.reason.protected_system": "protected Windows branch",
        "reg.reason.swept": "Swept settings",
        "reg.reason.swept_parent": "parent of Swept settings",
        "reg.reason.protected_parent": "parent of a protected branch",
        "reg.reason.too_shallow": "path is too shallow",
        "reg.reason.not_windows": "not Windows",
        "core.no_folder": "[skip] no such folder: {}",
        "core.root_unsafe": "[skip] unsafe path: {}",
        "core.root_reparse": "[skip] path is a link (junction/symlink): {}",
        "core.root_personal": "[skip] path leads to a personal user folder: {}",
        "core.scanning": "Scanning: {} ({}/{})",
        "core.cleaning": "Cleaning: {} ({}/{})",
        "core.log_section": "═══ {} ═══",
        "core.log_removed": "removed: {}",
        "core.log_simulated": "(simulation) {}",
        "core.protected": "protected, skipped: {}",
        "core.busy": "busy/no access: {}",
        "core.evtx_cleared": "event log cleared: {}",
        "core.evtx_denied": "event log is protected: {} — administrator "
                            "rights required",
        "core.evtx_security": "security log is protected: {} — the "
                              "\"Manage auditing and security log\" privilege "
                              "is required",
        "core.evtx_skip": "event log is held by the event log service: "
                          "{} — skipped",
        "core.denied": "access denied: {} — administrator rights or "
                       "file ownership required",
        "core.credential": "credentials are never deleted: {} — passwords, "
                           "keys and autofill stay in place",
        "core.denied_more": "…and {} more files without access "
                            "({} total) — run the program as administrator",
        "core.sim_recycle": "(simulation) emptying the Recycle Bin",
        "core.recycle_ok": "Recycle Bin emptied",
        "core.recycle_fail": "could not empty the Recycle Bin",

        # -------------------------------------- сообщения оптимизации (opt)
        "opt.admin_required": "administrator rights required",
        "opt.admin_suffix": " (administrator rights required)",
        "opt.key_protected": "Windows protects this registry value — it cannot be changed",
        "opt.power_list_fail": "could not read the power scheme list",
        "opt.not_windows": "[!] The optimization module only works on Windows.",
        "opt.need_build": "requires Windows 11 25H2/26H2 (build {} or later)",
        "opt.need_build_max": "requires build {} or earlier",
        "opt.reserved_storage_unknown": "could not determine the reserved storage state",
        "opt.items_count": "Optimization: {} items",
        "opt.live_title": "Progress",
        "opt.badge_admin": " · admin",
        "opt.applying_step": "Applying {}/{}: {}",
        "opt.item_stopped": "not applied",

        # ------------------------------------ сообщения установщика (installer)
        "inst.timeout": "Timed out ({} s)",
        "inst.latest": "Already the latest version.\n",
        "inst.log_install": "Installing '{}'...",
        "inst.log_upgrade": "Upgrading '{}'...",
        "inst.log_item": "--- {} ({}) ---",
        "inst.status_ok": "OK",
        "inst.status_error": "ERROR",
        "inst.log_upgrade_all": "Upgrading all packages... "
                                "This may take a few minutes.",
        "inst.bad_id": "Invalid package ID: \u201c{}\u201d.\n"
                       "Only Latin letters, digits and . _ + - are allowed.",
        "inst.bad_query": "Invalid search query: \u201c{}\u201d.\n"
                          "The query must not start with a dash and must be at most 128 characters.",
    },
}


def get_language() -> str:
    """Возвращает текущий код языка ('ru' или 'en')."""
    return LANG


def set_language(code: str) -> str:
    """Устанавливает язык. Неизвестный код игнорируется (остаётся прежний)."""
    global LANG
    if code in STRINGS:
        LANG = code
    return LANG


def t(key: str, *args, **kwargs) -> str:
    """
    Возвращает текст по ключу для текущего языка.

    Поддерживает .format(): можно передавать позиционные аргументы
    или именованные. Если ключа нет — возвращается сам ключ (чтобы
    ошибка перевода была видна, но интерфейс не падал).
    """
    text = STRINGS.get(LANG, {}).get(key)
    if text is None:
        text = STRINGS["ru"].get(key, key)
    if args or kwargs:
        try:
            return text.format(*args, **kwargs)
        except (IndexError, KeyError, ValueError):
            # Несовпадение числа аргументов или битые фигурные скобки в шаблоне
            # не должны ронять интерфейс — отдаём строку как есть.
            return text
    return text


def pick(ru_text: str, en_text: str = "") -> str:
    """Выбирает русский или английский вариант готовой строки."""
    if LANG == "en" and en_text:
        return en_text
    return ru_text


# Точные причины отказа cleaner_registry.allowed() -> ключ перевода.
_REG_REASONS = {
    "bad rule": "reg.reason.bad_rule",
    "HKU needs a SID subkey and a path below it": "reg.reason.hku_sid",
    "protected branch": "reg.reason.protected",
    "protected system branch": "reg.reason.protected_system",
    "Swept settings": "reg.reason.swept",
    "parent of Swept settings": "reg.reason.swept_parent",
    "parent of a protected branch": "reg.reason.protected_parent",
    "path is too shallow": "reg.reason.too_shallow",
    "not Windows": "reg.reason.not_windows",
}


def reg_reason(reason: str) -> str:
    """
    Переводит причину отказа cleaner_registry.allowed() на текущий язык.

    cleaner_registry намеренно не зависит от i18n: его причины — технические
    строки, по которым принимается решение. Но в журнал они попадали как
    есть, и без прав администратора пользователь видел посреди русского
    текста «HKLM needs administrator rights». Переводятся здесь, у места
    вывода. Неизвестная причина (например, текст ошибки Windows из _open)
    возвращается без изменений — врать про неё хуже, чем показать как есть.
    """
    if not isinstance(reason, str) or not reason:
        return reason or ""
    key = _REG_REASONS.get(reason)
    if key:
        return t(key)
    if reason.endswith(" needs administrator rights"):
        return t("reg.reason.admin", reason.split(" ")[0])
    if reason.startswith("root ") and reason.endswith(" is not supported"):
        return t("reg.reason.root_unsupported", reason[5:-17].strip())
    if reason.startswith("unknown registry root "):
        return t("reg.reason.root_unknown", reason[22:].strip())
    return reason


def fld(item: dict, field: str) -> str:
    """
    Возвращает поле словаря с учётом языка.

    Для английского сначала ищется поле с суффиксом _en (например
    title_en), и только если его нет — обычное поле.
    """
    if not item:
        return ""
    if LANG == "en":
        value = item.get(field + "_en")
        if value:
            return value
    return item.get(field, "") or ""


def units() -> tuple:
    """Единицы измерения размера для текущего языка."""
    return UNITS.get(LANG, UNITS["ru"])


def language_name(code: str = "") -> str:
    """Название языка для выпадающего списка ('Русский' / 'English')."""
    return LANGUAGE_NAMES.get(code or LANG, code or LANG)


def language_code(name: str) -> str:
    """
    Обратное преобразование: 'English' -> 'en'.

    Возвращает "" если название неизвестно (тогда язык не меняем).
    """
    text = (name or "").strip()
    for code in LANGUAGE_ORDER:
        if LANGUAGE_NAMES[code] == text:
            return code
    # Разрешаем также ввести код напрямую ("en"/"ru") — удобно для тестов.
    lowered = text.lower()
    return lowered if lowered in LANGUAGE_NAMES else ""


def language_values() -> list:
    """Список названий языков в порядке отображения."""
    return [LANGUAGE_NAMES[code] for code in LANGUAGE_ORDER]
