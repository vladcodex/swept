#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
r"""
cleaner_report.py — выгрузка результатов сканирования в файл.

Зачем
-----
До этого модуля всё, что нашёл анализ, жило только на экране и в журнале
сессии: закрыл окно — и «покажи, что именно удалил» показать нечем. Отчёт
решает три задачи: разбор спорной очистки, сравнение двух сканов и передача
списка другому человеку.

Что пишется
-----------
CSV (разделитель «;», UTF-8 с BOM) — открывается в Excel двойным щелчком
и в русской локали не разваливается на одну колонку. JSON — та же информация
с итогами, удобная для diff и для скриптов.

Безопасность
------------
Запись идёт через `cleaner_safeio.atomic_writer`: цель подменяется только
после успешной записи, поэтому оборванный экспорт не оставит пустой файл
вместо прежнего. Каталог и цель проверяются на reparse-точку.

Модуль намеренно не знает про GUI и не читает диск: на вход приходит словарь
`scan_results` (ключ категории → результат `cleaner_core.scan_category`),
на выходе — файл и сводка. Поэтому его легко тестировать.
"""

from __future__ import annotations

import csv
import datetime
import json
import os
from collections.abc import Iterator, Mapping

import cleaner_core as core
import cleaner_i18n as i18n
import cleaner_safeio as safeio
from cleaner_version import VERSION

# Предел строк в CSV. Полный скан диска может дать сотни тысяч файлов;
# такой отчёт открывается в Excel минутами и почти никому не нужен целиком.
# Сводка и итоги пишутся всегда, а список обрезается с явной пометкой.
MAX_CSV_ROWS = 200_000

CSV_DELIMITER = ";"
CSV_ENCODING = "utf-8"


def _entry_path_size(entry) -> tuple[str, int]:
    """
    Приводит запись файла к паре (путь, размер).

    `scan_category` отдаёт кортежи (путь, размер), но результаты приходят
    и из других мест (кэш между сканами, патчи после очистки), поэтому
    словарь с теми же полями тоже принимается. Мусор пропускается молча:
    отчёт не должен падать из-за одной кривой записи.
    """
    if isinstance(entry, str):
        # Папки приходят просто путями: у каталога нет «своего» размера,
        # его объём уже посчитан по файлам внутри.
        return entry, 0
    if isinstance(entry, Mapping):
        path = entry.get("path") or entry.get("name") or ""
        size = entry.get("size") or entry.get("total_size") or 0
    elif isinstance(entry, (tuple, list)) and entry:
        path = entry[0]
        size = entry[1] if len(entry) > 1 else 0
    else:
        return "", 0
    try:
        size = int(size or 0)
    except (TypeError, ValueError):
        size = 0
    return str(path or ""), max(0, size)


def iter_rows(scan_results: Mapping[str, dict]) -> Iterator[dict]:
    """Отдаёт по одной строке отчёта: категория, вид, путь, размер."""
    if not isinstance(scan_results, Mapping):
        return
    for key, result in scan_results.items():
        if not isinstance(result, Mapping):
            continue
        try:
            title = core.category_title(key)
        except Exception:
            title = str(key)
        for entry in result.get("files") or ():
            path, size = _entry_path_size(entry)
            if path:
                yield {"category": title, "kind": "file", "path": path, "size": size}
        for entry in result.get("dirs") or ():
            path, size = _entry_path_size(entry)
            if path:
                yield {"category": title, "kind": "folder", "path": path, "size": size}


def totals(scan_results: Mapping[str, dict]) -> dict:
    """Считает итоги: файлы, папки, байты, ошибки."""
    files = folders = size = errors = 0
    if isinstance(scan_results, Mapping):
        for result in scan_results.values():
            if not isinstance(result, Mapping):
                continue
            file_list = result.get("files") or ()
            for entry in file_list:
                path, entry_size = _entry_path_size(entry)
                if path:
                    files += 1
                    size += entry_size
            folders += sum(1 for entry in (result.get("dirs") or ())
                           if _entry_path_size(entry)[0])
            err = result.get("errors") or ()
            errors += len(err) if isinstance(err, (list, tuple)) else int(err or 0)
    return {"files": files, "folders": folders, "size": size, "errors": errors}


def _kind_label(kind: str) -> str:
    return i18n.t("report.kind_folder" if kind == "folder" else "report.kind_file")


# Символы, с которых Excel и LibreOffice начинают разбирать ячейку как
# формулу. Путь и имя раздела приходят извне: файл с именем
# "=cmd|' /C calc'!A0.tmp" в %TEMP% может создать любой процесс, а заголовок
# "[Раздел]" — это текст из скачанной базы правил. Без экранирования такой
# отчёт превращается в исполняемое содержимое при двойном щелчке (CSV
# injection, CWE-1236). Апостроф в начале заставляет таблицу показать
# строку текстом.
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_cell(value) -> str:
    """Текст для ячейки CSV: формула не должна начинаться с первого символа."""
    text = str(value)
    if text.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + text
    return text


def write_csv(path: str, scan_results: Mapping[str, dict]) -> int:
    """Пишет CSV и возвращает число строк данных."""
    columns = (
        ("report.col_category", "category"),
        ("report.col_kind", "kind"),
        ("report.col_path", "path"),
        ("report.col_size", "size"),
    )
    written = 0
    truncated = False
    with safeio.atomic_writer(path, encoding=CSV_ENCODING, newline="") as handle:
        # BOM — чтобы Excel открыл русский текст как UTF-8, а не как ANSI.
        handle.write("\ufeff")
        writer = csv.writer(handle, delimiter=CSV_DELIMITER,
                            quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
        writer.writerow([i18n.t(key) for key, _ in columns])
        for row in iter_rows(scan_results):
            if written >= MAX_CSV_ROWS:
                truncated = True
                break
            writer.writerow([
                _csv_cell(row["category"]),
                _kind_label(row["kind"]),
                _csv_cell(row["path"]),
                row["size"],
            ])
            written += 1
        if truncated:
            # Пометка прямо в файле: иначе обрезанный список выглядит полным.
            writer.writerow([i18n.t("report.truncated", MAX_CSV_ROWS), "", "", ""])
    return written


def build_payload(scan_results: Mapping[str, dict]) -> dict:
    """Собирает JSON-представление отчёта (без записи на диск)."""
    categories = []
    if isinstance(scan_results, Mapping):
        for key, result in scan_results.items():
            if not isinstance(result, Mapping):
                continue
            try:
                title = core.category_title(key)
            except Exception:
                title = str(key)
            files = []
            for entry in result.get("files") or ():
                path, size = _entry_path_size(entry)
                if path:
                    files.append({"path": path, "size": size})
            folders = []
            for entry in result.get("dirs") or ():
                path, _size = _entry_path_size(entry)
                if path:
                    folders.append(path)
            categories.append({
                "key": str(key),
                "title": title,
                "files": files,
                "folders": folders,
                "total_size": int(result.get("total_size") or 0),
                "total_count": int(result.get("total_count") or len(files)),
            })
    summary = totals(scan_results)
    return {
        "application": "Swept",
        "version": VERSION,
        "generated": datetime.datetime.now().isoformat(timespec="seconds"),
        "totals": summary,
        "categories": categories,
    }


def write_json(path: str, scan_results: Mapping[str, dict]) -> int:
    """Пишет JSON и возвращает число записанных категорий."""
    payload = build_payload(scan_results)
    with safeio.atomic_writer(path, encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return len(payload["categories"])


def write_report(path: str, scan_results: Mapping[str, dict]) -> dict:
    """
    Пишет отчёт по расширению файла.

    `.json` — JSON, всё остальное — CSV: пользователь мог сохранить файл без
    расширения или вписать своё, и молча ничего не записать было бы хуже,
    чем выдать таблицу.

    Возвращает {"path", "rows", "size", "format"} — по ним интерфейс говорит,
    что именно сохранилось.
    """
    if not path:
        raise ValueError("пустой путь отчёта")
    extension = os.path.splitext(path)[1].lower()
    if extension == ".json":
        rows = write_json(path, scan_results)
        kind = "json"
    else:
        rows = write_csv(path, scan_results)
        kind = "csv"
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    return {"path": path, "rows": rows, "size": size, "format": kind}
