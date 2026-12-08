"""OpenPyXL-based Excel reader preserving workbook structure metadata."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import openpyxl
import pandas as pd
from openpyxl.workbook import Workbook

from engine.timestamp_handler import parse_timestamp_value


@dataclass
class ColumnSummary:
    """Metadata for a single column detected in a worksheet."""

    col_index: int  # 1-based Excel column index
    col_letter: str
    name: str
    non_empty_count: int
    empty_count: int
    numeric_count: int
    timestamp_count: int
    sample_values: List[Any]


@dataclass
class SheetInspection:
    """Structural summary of a worksheet."""

    sheet_name: str
    header_row: int
    max_row: int
    max_column: int
    data_row_count: int
    columns: List[ColumnSummary]


def load_workbook_from_source(
    source: Union[bytes, io.BytesIO, str, Path],
    keep_vba: bool = False,
    data_only: bool = False,
) -> Workbook:
    """Load an Excel workbook from bytes, stream, or file path."""
    if isinstance(source, bytes):
        stream = io.BytesIO(source)
        return openpyxl.load_workbook(stream, keep_vba=keep_vba, data_only=data_only)
    if isinstance(source, io.BytesIO):
        source.seek(0)
        return openpyxl.load_workbook(source, keep_vba=keep_vba, data_only=data_only)
    path = Path(source)
    use_vba = keep_vba or path.suffix.lower() == ".xlsm"
    return openpyxl.load_workbook(path, keep_vba=use_vba, data_only=data_only)


def detect_header_row(ws: Any, scan_rows: int = 15) -> int:
    """Auto-detect the most likely header row in a worksheet."""
    limit = min(ws.max_row or 1, scan_rows)
    best_row = 1
    best_score = -1

    for row_idx in range(1, limit + 1):
        row_values = [ws.cell(row=row_idx, column=c).value for c in range(1, (ws.max_column or 1) + 1)]
        non_empty = [v for v in row_values if v is not None and str(v).strip() != ""]
        if not non_empty:
            continue
        str_count = sum(1 for v in non_empty if isinstance(v, str))
        score = len(non_empty) + str_count * 2
        if score > best_score:
            best_score = score
            best_row = row_idx
            # Row 1 with predominantly text headers is overwhelmingly standard
            if row_idx == 1 and str_count >= max(1, len(non_empty) // 2):
                return 1
    return best_row


def _find_last_populated_row(ws: Any, header_row: int, col_indices: List[int]) -> int:
    """Find the last row containing any non-empty value across mapped/detected columns."""
    last_row = header_row
    for r in range(header_row + 1, (ws.max_row or header_row) + 1):
        if any(ws.cell(row=r, column=c).value not in (None, "") for c in col_indices):
            last_row = r
    return last_row


def inspect_worksheet(
    wb: Workbook,
    sheet_name: str,
    header_row: Optional[int] = None,
) -> SheetInspection:
    """Analyze worksheet headers, columns, empty cells, and types."""
    ws = wb[sheet_name]
    resolved_header_row = header_row if header_row is not None else detect_header_row(ws)
    max_col = ws.max_column or 0

    col_indices: List[int] = []
    raw_names: List[str] = []
    seen_names: Dict[str, int] = {}

    for c in range(1, max_col + 1):
        header_val = ws.cell(row=resolved_header_row, column=c).value
        col_letter = openpyxl.utils.get_column_letter(c)
        base_name = str(header_val).strip() if header_val is not None and str(header_val).strip() else f"Column_{col_letter}"

        # Ensure unique column names if duplicate headers exist
        if base_name in seen_names:
            seen_names[base_name] += 1
            unique_name = f"{base_name}_{seen_names[base_name]}"
        else:
            seen_names[base_name] = 1
            unique_name = base_name

        # Check whether this column has a header or any data below header_row
        has_header = header_val is not None and str(header_val).strip() != ""
        has_data = any(
            ws.cell(row=r, column=c).value not in (None, "")
            for r in range(resolved_header_row + 1, (ws.max_row or resolved_header_row) + 1)
        )
        if has_header or has_data:
            col_indices.append(c)
            raw_names.append(unique_name)

    last_data_row = _find_last_populated_row(ws, resolved_header_row, col_indices) if col_indices else resolved_header_row
    data_row_count = max(0, last_data_row - resolved_header_row)

    columns: List[ColumnSummary] = []
    for c, name in zip(col_indices, raw_names):
        col_letter = openpyxl.utils.get_column_letter(c)
        non_empty = 0
        empty = 0
        numeric_count = 0
        timestamp_count = 0
        samples: List[Any] = []

        for r in range(resolved_header_row + 1, last_data_row + 1):
            val = ws.cell(row=r, column=c).value
            if val is None or (isinstance(val, str) and val.strip() == ""):
                empty += 1
                continue
            non_empty += 1
            if len(samples) < 5:
                samples.append(val)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                numeric_count += 1
            elif parse_timestamp_value(val) is not None:
                timestamp_count += 1

        columns.append(
            ColumnSummary(
                col_index=c,
                col_letter=col_letter,
                name=name,
                non_empty_count=non_empty,
                empty_count=empty,
                numeric_count=numeric_count,
                timestamp_count=timestamp_count,
                sample_values=samples,
            )
        )

    return SheetInspection(
        sheet_name=sheet_name,
        header_row=resolved_header_row,
        max_row=ws.max_row or 0,
        max_column=ws.max_column or 0,
        data_row_count=data_row_count,
        columns=columns,
    )


def read_sheet_preview(
    wb: Workbook,
    sheet_name: str,
    inspection: SheetInspection,
    max_rows: int = 200,
) -> pd.DataFrame:
    """Read worksheet data rows into a DataFrame for UI preview."""
    ws = wb[sheet_name]
    if not inspection.columns or inspection.data_row_count == 0:
        return pd.DataFrame(columns=[col.name for col in inspection.columns])

    end_row = min(
        inspection.header_row + inspection.data_row_count,
        inspection.header_row + max_rows,
    )
    records = []
    for r in range(inspection.header_row + 1, end_row + 1):
        row_dict = {col.name: ws.cell(row=r, column=col.col_index).value for col in inspection.columns}
        records.append(row_dict)
    return pd.DataFrame(records)


def read_column_values(
    wb: Workbook,
    sheet_name: str,
    header_row: int,
    col_index: int,
    data_row_count: int,
) -> List[Any]:
    """Extract raw cell values for a single column across data rows."""
    ws = wb[sheet_name]
    return [
        ws.cell(row=r, column=col_index).value
        for r in range(header_row + 1, header_row + 1 + data_row_count)
    ]


def create_template_workbook_bytes() -> bytes:
    """Create a clean multi-sensor Excel template with separate Date (dd/mm/yyyy), Time (hh:mm), and vv.v readings."""
    from datetime import date, time

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "SensorData"
    headers = ["Date", "Time", "Temp_1", "Hum_1", "Temp_2", "Hum_2"]
    ws.append(headers)
    sample_rows = [
        [date(2026, 1, 1), time(9, 0), 24.5, 65.2, 26.1, 61.5],
        [date(2026, 1, 1), time(9, 5), None, None, None, None],
        [date(2026, 1, 1), time(9, 10), None, None, None, None],
        [date(2026, 1, 1), time(9, 15), None, None, None, None],
        [date(2026, 1, 1), time(9, 20), None, None, None, None],
    ]
    for row_idx, row in enumerate(sample_rows, start=2):
        ws.append(row)
        ws.cell(row=row_idx, column=1).number_format = "dd/mm/yyyy"
        ws.cell(row=row_idx, column=2).number_format = "hh:mm"
        for col_idx in range(3, 7):
            ws.cell(row=row_idx, column=col_idx).number_format = "0.0"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
