# -*- coding: utf-8 -*-
"""Тесты выгрузки отчёта (cleaner_report).

Проверяется то, что видит пользователь в файле: колонки, разделитель,
BOM для Excel, пометка об обрезке, итоги в JSON и отсутствие временных
файлов после записи. Диск не трогается: пути приходят из tmp_path,
а сам sandbox_guard из conftest не даст выйти за его пределы.
"""

import csv
import json
import os

import pytest

import cleaner_core as core
import cleaner_i18n as i18n
import cleaner_report as report


@pytest.fixture
def sample():
    """Небольшой словарь результатов в том виде, в каком его отдаёт core."""
    return {
        "temp_user": {
            "key": "temp_user",
            "files": [
                (r"C:\Users\u\AppData\Local\Temp\a.tmp", 1024),
                (r"C:\Users\u\AppData\Local\Temp\b.log", 2048),
            ],
            "dirs": [r"C:\Users\u\AppData\Local\Temp\sub"],
            "total_size": 3072,
            "total_count": 2,
            "errors": [],
        },
        "logs_dumps": {
            "key": "logs_dumps",
            "files": [(r"C:\Windows\Logs\c.etl", 512)],
            "dirs": [],
            "total_size": 512,
            "total_count": 1,
            "errors": ["доступ запрещён"],
        },
    }


class TestTotals:
    def test_counts_files_folders_and_bytes(self, sample):
        result = report.totals(sample)
        assert result["files"] == 3
        assert result["folders"] == 1
        assert result["size"] == 1024 + 2048 + 512
        assert result["errors"] == 1

    def test_empty_is_zero(self):
        assert report.totals({}) == {
            "files": 0, "folders": 0, "size": 0, "errors": 0}

    def test_tolerates_garbage(self):
        data = {"x": {"files": [None, ("", 5), ("p", "12")], "dirs": None}}
        result = report.totals(data)
        assert result["files"] == 1
        assert result["size"] == 12


class TestRows:
    def test_rows_keep_order_and_kind(self, sample):
        rows = list(report.iter_rows(sample))
        assert [row["kind"] for row in rows] == ["file", "file", "folder", "file"]
        assert rows[0]["size"] == 1024
        assert rows[2]["path"].endswith("sub")

    def test_unknown_category_falls_back_to_key(self):
        rows = list(report.iter_rows({"no.such.key": {"files": [("p", 1)]}}))
        assert rows and rows[0]["category"]


class TestCsv:
    def test_header_and_rows(self, tmp_path, sample):
        target = tmp_path / "report.csv"
        written = report.write_csv(str(target), sample)
        assert written == 4
        with open(target, encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle, delimiter=";"))
        assert rows[0] == [i18n.t("report.col_category"), i18n.t("report.col_kind"),
                           i18n.t("report.col_path"), i18n.t("report.col_size")]
        assert len(rows) == 5  # заголовок + 4 строки
        assert rows[1][2].endswith("a.tmp")
        assert rows[1][3] == "1024"

    def test_bom_for_excel(self, tmp_path, sample):
        target = tmp_path / "report.csv"
        report.write_csv(str(target), sample)
        raw = target.read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf")

    def test_crlf_line_endings(self, tmp_path, sample):
        target = tmp_path / "report.csv"
        report.write_csv(str(target), sample)
        assert b"\r\n" in target.read_bytes()

    def test_truncation_is_visible(self, tmp_path, sample, monkeypatch):
        monkeypatch.setattr(report, "MAX_CSV_ROWS", 2)
        target = tmp_path / "cut.csv"
        written = report.write_csv(str(target), sample)
        assert written == 2
        text = target.read_text(encoding="utf-8-sig")
        assert i18n.t("report.truncated", 2) in text

    def test_no_temp_file_left(self, tmp_path, sample):
        report.write_csv(str(tmp_path / "r.csv"), sample)
        assert not [name for name in os.listdir(tmp_path)
                    if name.startswith(".swept-")]


class TestCsvInjection:
    """Имя раздела приходит извне — Excel не должен его вычислять.

    Заголовок "[Раздел]" — это текст скачанной базы правил, и он попадает
    в первую колонку отчёта. Без экранирования двойной щелчок по CSV
    превращает ячейку в формулу (CWE-1236).
    """

    @pytest.mark.parametrize("name", [
        "=cmd|' /C calc'!A0",
        "+1+1",
        "-2+3",
        "@SUM(A1)",
        "\tleading-tab",
    ])
    def test_category_formula_prefix_is_neutralised(self, tmp_path, name,
                                                    monkeypatch):
        monkeypatch.setattr(report.core, "category_title", lambda _key: name)
        data = {"temp_user": {"files": [(r"C:\Temp\a.tmp", 1)], "dirs": []}}
        target = tmp_path / "report.csv"
        report.write_csv(str(target), data)
        with open(target, encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle, delimiter=";"))
        assert rows[1][0] == "'" + name

    def test_path_cell_is_escaped_too(self, tmp_path):
        """Путь тоже экранируется — на случай неабсолютной записи из кэша."""
        data = {"temp_user": {"files": [('=HYPERLINK("http://x")', 1)],
                              "dirs": []}}
        target = tmp_path / "report.csv"
        report.write_csv(str(target), data)
        with open(target, encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle, delimiter=";"))
        assert rows[1][2].startswith("'=")

    def test_ordinary_path_is_not_quoted(self):
        assert report._csv_cell(r"C:\Temp\a.tmp") == r"C:\Temp\a.tmp"

    def test_number_cell_is_untouched(self):
        # Числовые колонки пишутся как есть: минус в начале — не формула.
        assert report._csv_cell(1024) == "1024"


class TestJson:
    def test_payload_shape(self, sample):
        payload = report.build_payload(sample)
        assert payload["application"] == "Swept"
        assert payload["totals"]["files"] == 3
        assert {item["key"] for item in payload["categories"]} == {
            "temp_user", "logs_dumps"}
        first = next(item for item in payload["categories"]
                     if item["key"] == "temp_user")
        assert len(first["files"]) == 2
        assert first["files"][0]["size"] == 1024
        assert first["folders"] == [r"C:\Users\u\AppData\Local\Temp\sub"]

    def test_file_is_valid_utf8_json(self, tmp_path, sample):
        target = tmp_path / "report.json"
        categories = report.write_json(str(target), sample)
        assert categories == 2
        data = json.loads(target.read_text(encoding="utf-8"))
        assert data["version"]
        assert data["generated"]


class TestWriteReport:
    def test_csv_by_default(self, tmp_path, sample):
        result = report.write_report(str(tmp_path / "r.txt"), sample)
        assert result["format"] == "csv"
        assert result["rows"] == 4
        assert result["size"] > 0

    def test_json_by_extension(self, tmp_path, sample):
        result = report.write_report(str(tmp_path / "R.JSON"), sample)
        assert result["format"] == "json"

    def test_empty_path_is_rejected(self, sample):
        with pytest.raises(ValueError):
            report.write_report("", sample)

    def test_empty_results_still_write_header(self, tmp_path):
        target = tmp_path / "empty.csv"
        written = report.write_csv(str(target), {})
        assert written == 0
        assert target.exists()


class TestDeniedHint:
    """Совет при отказах доступа зависит от того, есть ли уже права.

    Собранный exe имеет requireAdministrator: говорить ему «запустите от
    имени администратора» бессмысленно — 171 отказ в реальной очистке был
    вызван владельцем файлов, а не недостатком повышения.
    """

    def _summary(self):
        return {"removed": 1, "skipped": 0, "file_errors": 0,
                "freed": 10, "denied": 3}

    def test_elevated_hint_points_at_owner(self):
        text = core.cleanup_result_text(self._summary(), elevated=True)
        assert "Права администратора уже есть" in text
        assert "Запустите программу" not in text

    def test_non_elevated_hint_points_at_uac(self):
        text = core.cleanup_result_text(self._summary(), elevated=False)
        assert "Запустите программу от имени" in text
        assert "Права администратора уже есть" not in text

    def test_default_uses_is_admin(self, monkeypatch):
        monkeypatch.setattr(core, "is_admin", lambda: True)
        assert "Права администратора уже есть" in core.cleanup_result_text(
            self._summary())

    def test_dry_run_has_no_denied_hint(self):
        text = core.cleanup_result_text(self._summary(), dry_run=True,
                                        elevated=True)
        assert "Отказано в доступе" not in text
