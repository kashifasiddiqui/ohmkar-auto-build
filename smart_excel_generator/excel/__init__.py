"""Excel reading, column mapping, and structure-preserving writing package."""

from excel.column_mapper import DetectedMapping, auto_detect_mapping, get_column_by_name
from excel.excel_reader import (
    ColumnSummary,
    SheetInspection,
    create_template_workbook_bytes,
    detect_header_row,
    inspect_worksheet,
    load_workbook_from_source,
    read_column_values,
    read_sheet_preview,
)
from excel.excel_writer import ExportOutcome, export_generated_to_workbook

__all__ = [
    "ColumnSummary",
    "DetectedMapping",
    "ExportOutcome",
    "SheetInspection",
    "auto_detect_mapping",
    "create_template_workbook_bytes",
    "detect_header_row",
    "export_generated_to_workbook",
    "get_column_by_name",
    "inspect_worksheet",
    "load_workbook_from_source",
    "read_column_values",
    "read_sheet_preview",
]
