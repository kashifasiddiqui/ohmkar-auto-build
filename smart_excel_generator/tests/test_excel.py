"""Excel workbook preservation, multi-sensor mapping, and export validation tests."""

from __future__ import annotations

import io
import sys
from datetime import datetime
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import SensorConfig
from engine.pipeline import run_workbook_generation
from excel.column_mapper import auto_detect_mapping
from excel.excel_reader import inspect_worksheet, load_workbook_from_source


def _build_rich_workbook_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Readings"

    ws.append(["Timestamp", "Temp_1", "Hum_1", "Temp_2", "Hum_2", "FormulaNote"])
    header_fill = PatternFill(start_color="DDEBF7", end_color="DDEBF7", fill_type="solid")
    for col_idx in range(1, 7):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = Font(bold=True)
        cell.fill = header_fill

    rows = [
        [datetime(2026, 1, 1, 9, 0), 24.5, 65.2, 26.1, 61.5, "=B2+1"],
        [datetime(2026, 1, 1, 9, 5), None, None, None, None, "=B3+1"],
        [datetime(2026, 1, 1, 9, 10), None, None, None, None, "=B4+1"],
        [datetime(2026, 1, 1, 9, 15), 25.0, None, None, 62.0, "=B5+1"],
    ]
    for row in rows:
        ws.append(row)

    # Unrelated second sheet with merged cells that must be preserved untouched
    notes_ws = wb.create_sheet("Metadata")
    notes_ws["A1"] = "Facility Metadata"
    notes_ws.merge_cells("A1:C1")
    notes_ws["A2"] = "Sensor Location: Cleanroom A"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_column_auto_detection_multi_sensor() -> None:
    raw = _build_rich_workbook_bytes()
    wb = load_workbook_from_source(raw)
    insp = inspect_worksheet(wb, "Readings")
    mapping = auto_detect_mapping(insp)

    assert mapping.timestamp_column == "Timestamp"
    assert mapping.temperature_columns == ["Temp_1", "Temp_2"]
    assert mapping.humidity_columns == ["Hum_1", "Hum_2"]
    assert mapping.suggested_pairs["Hum_1"] == "Temp_1"
    assert mapping.suggested_pairs["Hum_2"] == "Temp_2"


def test_fill_empty_preserves_existing_values_timestamps_formulas_and_other_sheets() -> None:
    raw = _build_rich_workbook_bytes()
    configs = [
        SensorConfig("Temp_1", "temperature", target=25.0, variation=2.0, max_change=0.4),
        SensorConfig("Hum_1", "humidity", target=65.0, variation=5.0, max_change=1.2),
        SensorConfig("Temp_2", "temperature", target=26.0, variation=1.5, max_change=0.3),
        SensorConfig("Hum_2", "humidity", target=61.0, variation=4.0, max_change=1.0),
    ]

    result = run_workbook_generation(
        workbook_bytes=raw,
        sheet_name="Readings",
        header_row=1,
        operation_mode="fill_empty",
        sensor_configs=configs,
        timestamp_column="Timestamp",
        timestamp_mode="existing",
        seed=42,
    )

    assert result.export_outcome.all_passed is True
    reopened = load_workbook_from_source(result.export_outcome.workbook_bytes)

    # Secondary sheet & merged cells preserved
    assert "Metadata" in reopened.sheetnames
    assert "A1:C1" in [str(rng) for rng in reopened["Metadata"].merged_cells.ranges]
    assert reopened["Metadata"]["A2"].value == "Sensor Location: Cleanroom A"

    ws = reopened["Readings"]
    # Header styling preserved
    assert ws["A1"].font.bold is True
    assert ws["A1"].fill.start_color.rgb in ("00DDEBF7", "DDEBF7")

    # Original timestamps preserved
    assert ws["A2"].value == datetime(2026, 1, 1, 9, 0)
    assert ws["A5"].value == datetime(2026, 1, 1, 9, 15)

    # Original non-empty sensor readings preserved
    assert ws["B2"].value == 24.5
    assert ws["C2"].value == 65.2
    assert ws["B5"].value == 25.0
    assert ws["E5"].value == 62.0

    # Empty cells populated inside strict range
    assert 23.0 <= ws["B3"].value <= 27.0
    assert 23.0 <= ws["B4"].value <= 27.0
    assert 60.0 <= ws["C3"].value <= 70.0
    assert 24.5 <= ws["D3"].value <= 27.5
    assert 57.0 <= ws["E3"].value <= 65.0

    # Unrelated formula column preserved
    assert ws["F2"].value == "=B2+1"
    assert ws["F4"].value == "=B4+1"


def test_replace_and_append_operations() -> None:
    raw = _build_rich_workbook_bytes()
    configs = [
        SensorConfig("Temp_1", "temperature", target=25.0, variation=2.0, max_change=0.4),
        SensorConfig("Hum_1", "humidity", target=65.0, variation=5.0, max_change=1.2),
    ]

    # Replace 6 rows
    replace_res = run_workbook_generation(
        workbook_bytes=raw,
        sheet_name="Readings",
        header_row=1,
        operation_mode="replace",
        sensor_configs=configs,
        row_count=6,
        timestamp_column="Timestamp",
        timestamp_mode="existing",
        seed=123,
    )
    assert replace_res.export_outcome.all_passed is True
    rep_wb = load_workbook_from_source(replace_res.export_outcome.workbook_bytes)
    rep_ws = rep_wb["Readings"]
    for r in range(2, 8):
        assert 23.0 <= rep_ws.cell(row=r, column=2).value <= 27.0
        assert 60.0 <= rep_ws.cell(row=r, column=3).value <= 70.0

    # Append 5 rows after the 4 existing rows
    append_res = run_workbook_generation(
        workbook_bytes=raw,
        sheet_name="Readings",
        header_row=1,
        operation_mode="append",
        sensor_configs=configs,
        row_count=5,
        timestamp_column="Timestamp",
        interval_value=5,
        interval_unit="minutes",
        seed=456,
    )
    assert append_res.export_outcome.all_passed is True
    app_wb = load_workbook_from_source(append_res.export_outcome.workbook_bytes)
    app_ws = app_wb["Readings"]

    # Existing row 2 untouched
    assert app_ws["B2"].value == 24.5
    # New appended rows 6..10 have extended timestamps and valid sensor readings
    assert app_ws["A6"].value == datetime(2026, 1, 1, 9, 20)
    assert app_ws["A10"].value == datetime(2026, 1, 1, 9, 40)
    for r in range(6, 11):
        assert 23.0 <= app_ws.cell(row=r, column=2).value <= 27.0
        assert 60.0 <= app_ws.cell(row=r, column=3).value <= 70.0


def test_fill_empty_can_extend_beyond_existing_rows() -> None:
    raw = _build_rich_workbook_bytes()
    configs = [
        SensorConfig("Temp_1", "temperature", target=25.0, variation=2.0, max_change=0.4),
        SensorConfig("Hum_1", "humidity", target=65.0, variation=5.0, max_change=1.2),
    ]

    result = run_workbook_generation(
        workbook_bytes=raw,
        sheet_name="Readings",
        header_row=1,
        operation_mode="fill_empty",
        sensor_configs=configs,
        row_count=20,
        timestamp_column="Timestamp",
        timestamp_mode="existing",
        interval_value=5,
        interval_unit="minutes",
        seed=77,
    )

    assert result.export_outcome.all_passed is True
    wb = load_workbook_from_source(result.export_outcome.workbook_bytes)
    ws = wb["Readings"]

    # Existing values and timestamps preserved
    assert ws["B2"].value == 24.5
    assert ws["B5"].value == 25.0
    assert ws["A5"].value == datetime(2026, 1, 1, 9, 15)

    # Extended rows populated with continued timestamps and valid readings
    assert ws["A6"].value == datetime(2026, 1, 1, 9, 20)
    assert ws["A21"].value == datetime(2026, 1, 1, 10, 35)
    for r in range(2, 22):
        assert 23.0 <= ws.cell(row=r, column=2).value <= 27.0
        assert 60.0 <= ws.cell(row=r, column=3).value <= 70.0


def test_separate_date_time_columns_and_vv_v_formatting() -> None:
    from datetime import date, time
    from excel.excel_reader import create_template_workbook_bytes

    raw = create_template_workbook_bytes()
    wb_in = load_workbook_from_source(raw)
    insp = inspect_worksheet(wb_in, "SensorData")
    detected = auto_detect_mapping(insp)

    assert detected.date_column == "Date"
    assert detected.time_column == "Time"
    assert detected.timestamp_column is None
    assert detected.temperature_columns == ["Temp_1", "Temp_2"]
    assert detected.humidity_columns == ["Hum_1", "Hum_2"]

    configs = [
        SensorConfig("Temp_1", "temperature", target=25.0, variation=2.0, decimals=1, max_change=0.4),
        SensorConfig("Hum_1", "humidity", target=65.0, variation=5.0, decimals=1, max_change=1.2),
    ]
    res = run_workbook_generation(
        workbook_bytes=raw,
        sheet_name="SensorData",
        header_row=1,
        operation_mode="fill_empty",
        sensor_configs=configs,
        row_count=10,
        date_column="Date",
        time_column="Time",
        timestamp_mode="existing",
        interval_value=5,
        interval_unit="minutes",
        date_format="dd/mm/yyyy",
        time_format="hh:mm",
        seed=42,
    )

    assert res.export_outcome.all_passed is True
    out_wb = load_workbook_from_source(res.export_outcome.workbook_bytes)
    ws = out_wb["SensorData"]

    # Separate Date (dd/mm/yyyy) & Time (hh:mm) cells and 1-decimal vv.v format
    assert ws["A7"].value.date() == date(2026, 1, 1)
    assert ws["A7"].number_format == "dd/mm/yyyy"
    assert ws["B7"].value == time(9, 25)
    assert ws["B7"].number_format == "hh:mm"
    assert ws["C7"].number_format == "0.0"
    assert ws["D7"].number_format == "0.0"
    assert round(ws["C7"].value, 1) == ws["C7"].value
