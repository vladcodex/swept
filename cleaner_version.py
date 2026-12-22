#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
r"""
cleaner_version.py — единственный источник номера версии.

Зачем отдельный модуль
----------------------
Номер версии нужен в пяти местах: в шапке окна (через i18n `app.version`),
в ресурсах exe (build.py), в установщике (installer/setup.iss), в снимке
настроек (cleaner_backup) и как запасное значение при проверке обновлений
(cleaner_update). Пока он был продублирован строкой в каждом из них, подъём
версии означал «не забыть пять файлов» — и один забытый давал окно «v1.5.6»
у сборки 1.5.7.

Теперь номер живёт здесь. `build.py` дополнительно сверяет с этим файлом
`installer/setup.iss` и падает, если они разошлись, — установщик остаётся
единственным местом, которое нельзя прочитать из Python (это Inno Setup).

Как поднять версию
------------------
1. `VERSION` и `VERSION_TUPLE` здесь.
2. `MyAppVersion` в `installer/setup.iss`.
Больше нигде править не нужно: `build.py` проверит совпадение.
"""

# Строка для интерфейса и установщика: "1.5.6.1".
VERSION = "1.5.6.1"

# Четырёхчастная версия для ресурсов exe (FileVersion/ProductVersion).
VERSION_TUPLE = (1, 5, 6, 1)

# Готовая подпись для шапки окна.
VERSION_TEXT = "v" + VERSION
