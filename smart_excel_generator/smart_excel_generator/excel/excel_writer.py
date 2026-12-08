"""OpenPyXL-based Excel writer that preserves original workbook structure and validates exports."""

from __future__ import annotations

import io
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Sequence, Union

import openpyxl

from config.settings import SensorConfig
from engine.validation import ValidationReport, validate_sensor_series
from excel.column_mapper import get_column_by_name
from excel.excel_reader import SheetInspection, load_workbook_from_source


@dataclass
class ExportOutcome:
    """Result of writing generated readings to Excel and validating the reopened file."""

    workbook_bytes: bytes
    written_rows_count: int
    written_columns: List[str]
    validation_reports: Dict[str, ValidationReport]
    all_passed: bool


def _copy_cell_style(src_cell: openpyxl.cell.Cell, dst_cell: openpyxl.cell.Cell) -> None:
    """Copy cell formatting safely without sharing mutable style objects."""
    if src_cell.has_style:
        dst_cell.font = copy(src_cell.font)
        dst_cell.fill = copy(src_cell.fill)
        dst_cell.border = copy(src_cell.border)
        dst_cell.alignment = copy(src_cell.alignment)
        dst_cell.number_format = src_cell.number_format


def _decimal_number_format(decimals: int) -> str:
    if decimals <= 0:
        return "0"
    return "0." + ("0" * decimals)


def _is_cell_blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def export_generated_to_workbook(
    original_bytes: bytes,
    sheet_name: str,
    inspection: SheetInspection,
    operation_mode: str,
    sensor_configs: Dict[str, SensorConfig],
    generated_values: Dict[str, List[float]],
    timestamp_column: Optional[str] = None,
    generated_timestamps: Optional[Sequence[Optional[datetime]]] = None,
    write_timestamps: bool = False,
    is_xlsm: bool = False,
) -> ExportOutcome:
    """
    Modify only the targeted cells in a copy of the original workbook,
    save to bytes, reopen with OpenPyXL, and validate all written values.
    """
    if operation_mode not in ("fill_empty", "replace", "append"):
        raise ValueError(f"Unsupported operation mode: {operation_mode}")

    wb = load_workbook_from_source(original_bytes, keep_vba=is_xlsm, data_only=False)
    ws = wb[sheet_name]

    header_row = inspection.header_row
    existing_data_rows = inspection.data_row_count
    first_data_row = header_row + 1

    # Determine target Excel row indices for each written value
    if operation_mode == "append":
        start_row = header_row + existing_data_rows + 1
        max_len = max((len(vals) for vals in generated_values.values()), default=0)
        if generated_timestamps is not None:
            max_len = max(max_len, len(generated_timestamps))
        target_rows = [start_row + i for i in range(max_len)]
        template_row = header_row + existing_data_rows if existing_data_rows > 0 else None
    else:
        max_len = max((len(vals) for vals in generated_values.values()), default=0)
        if generated_timestamps is not None:
            max_len = max(max_len, len(generated_timestamps))
        target_rows = [first_data_row + i for i in range(max_len)]
        template_row = first_data_row if existing_data_rows > 0 else None

    written_columns: List[str] = []
    written_row_indices_by_col: Dict[str, List[int]] = {}

    # Write timestamps if requested (append, generate, or fill_missing)
    if timestamp_column and generated_timestamps is not None and write_timestamps:
        ts_summary = get_column_by_name(inspection, timestamp_column)
        if ts_summary is not None:
            written_columns.append(timestamp_column)
            for idx, r in enumerate(target_rows):
                if idx >= len(generated_timestamps):
                    break
                ts_val = generated_timestamps[idx]
                if ts_val is None:
                    continue
                cell = ws.cell(row=r, column=ts_summary.col_index)
                if operation_mode == "fill_empty" and not _is_cell_blank(cell.value):
                    continue
                if operation_mode == "append" and template_row is not None:
                    _copy_cell_style(ws.cell(row=template_row, column=ts_summary.col_index), cell)
                cell.value = ts_val
                if cell.number_format in ("General", None, ""):
                    cell.number_format = "yyyy-mm-dd hh:mm:ss"

    # Write sensor values
    for col_name, values in generated_values.items():
        col_summary = get_column_by_name(inspection, col_name)
        if col_summary is None:
            raise ValueError(f"Mapped column '{col_name}' not found in worksheet '{sheet_name}'.")
        cfg = sensor_configs[col_name]
        written_columns.append(col_name)
        written_row_indices_by_col[col_name] = []

        for idx, val in enumerate(values):
            if idx >= len(target_rows):
                break
            r = target_rows[idx]
            cell = ws.cell(row=r, column=col_summary.col_index)

            if operation_mode == "fill_empty" and not _is_cell_blank(cell.value):
                continue

            if operation_mode == "append" and template_row is not None:
                _copy_cell_style(ws.cell(row=template_row, column=col_summary.col_index), cell)

            cell.value = float(val) if cfg.decimals > 0 else int(round(val))
            if cell.number_format in ("General", None, ""):
                cell.number_format = _decimal_number_format(cfg.decimals)
            written_row_indices_by_col[col_name].append(r)

    out_stream = io.BytesIO()
    wb.save(out_stream)
    out_bytes = out_stream.getvalue()

    # Reopen the exported workbook and validate actual persisted cell values
    reopened = load_workbook_from_source(out_bytes, keep_vba=is_xlsm, data_only=False)
    reopened_ws = reopened[sheet_name]

    reports: Dict[str, ValidationReport] = {}
    for col_name, row_indices in written_row_indices_by_col.items():
        col_summary = get_column_by_name(inspection, col_name)
        assert col_summary is not None
        cfg = sensor_configs[col_name]
        persisted_vals: List[float] = []
        for r in row_indices:
            v = reopened_ws.cell(row=r, column=col_summary.col_index).value
            if isinstance(v, (int, float)):
                persisted_vals.append(float(v))
        # When fill_empty skips existing cells, validate contiguous written values for range
        # and only apply step check when written rows are contiguous.
        is_contiguous = (
            len(row_indices) <= 1
            or all(b - a == 1 for a, b in zip(row_indices[:-1], row_indices[1:]))
        )
        reports[col_name] = validate_sensor_series(
            column_name=col_name,
            values=persisted_vals,
            lower_bound=cfg.lower_bound,
            upper_bound=cfg.upper_bound,
            max_change=cfg.max_change if is_contiguous else None,
        )

    all_passed = all(r.passed for r in reports.values())
    return ExportOutcome(
        workbook_bytes=out_bytes,
        written_rows_count=len(target_rows),
        written_columns=written_columns,
        validation_reports=reports,
        all_passed=all_passed,
    )
