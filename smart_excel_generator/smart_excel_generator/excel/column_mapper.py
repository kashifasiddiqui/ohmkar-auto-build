"""Automatic detection and pairing of timestamp, temperature, and humidity columns."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from excel.excel_reader import ColumnSummary, SheetInspection


TIMESTAMP_KEYWORDS = ("timestamp", "datetime", "date_time", "time", "date", "ts", "recorded")
TEMP_KEYWORDS = ("temp", "temperature", "celsius", "degc", "deg_c")
HUM_KEYWORDS = ("hum", "humidity", "rh", "moisture")


@dataclass
class DetectedMapping:
    """Suggested column roles and temperature-humidity sensor pairings."""

    timestamp_column: Optional[str] = None
    temperature_columns: List[str] = field(default_factory=list)
    humidity_columns: List[str] = field(default_factory=list)
    suggested_pairs: Dict[str, Optional[str]] = field(default_factory=dict)


def _extract_suffix_token(name: str) -> Optional[str]:
    """Extract numeric or alphanumeric suffix such as '1', '2', 'A', 'room1' for pairing."""
    match = re.search(r"[_\-\s]?(\d+|[a-zA-Z])$", name.strip())
    if match:
        return match.group(1).lower()
    return None


def _matches_any(text: str, keywords: tuple[str, ...]) -> bool:
    lowered = text.lower()
    tokens = re.split(r"[^a-z0-9]+", lowered)
    for kw in keywords:
        if kw in lowered or kw in tokens:
            return True
    return False


def auto_detect_mapping(inspection: SheetInspection) -> DetectedMapping:
    """Infer timestamp, temperature, and humidity columns from headers and sample cell types."""
    ts_col: Optional[str] = None
    temp_cols: List[str] = []
    hum_cols: List[str] = []

    for col in inspection.columns:
        if ts_col is None and (
            _matches_any(col.name, TIMESTAMP_KEYWORDS)
            or (col.timestamp_count > 0 and col.timestamp_count >= col.numeric_count)
        ):
            ts_col = col.name
            continue

        if _matches_any(col.name, TEMP_KEYWORDS) or re.match(r"^t[_\-]?\d+$", col.name.lower()):
            temp_cols.append(col.name)
        elif _matches_any(col.name, HUM_KEYWORDS) or re.match(r"^(h|rh)[_\-]?\d+$", col.name.lower()):
            hum_cols.append(col.name)

    # Fallback: if no keyword matched for timestamp, pick first column with timestamp values
    if ts_col is None:
        for col in inspection.columns:
            if col.timestamp_count > 0:
                ts_col = col.name
                break

    # Pair each humidity column with a matching temperature column by suffix or order
    suggested_pairs: Dict[str, Optional[str]] = {}
    temp_by_suffix = {_extract_suffix_token(t): t for t in temp_cols if _extract_suffix_token(t)}

    for idx, h_col in enumerate(hum_cols):
        suffix = _extract_suffix_token(h_col)
        if suffix and suffix in temp_by_suffix:
            suggested_pairs[h_col] = temp_by_suffix[suffix]
        elif len(temp_cols) == 1:
            suggested_pairs[h_col] = temp_cols[0]
        elif idx < len(temp_cols):
            suggested_pairs[h_col] = temp_cols[idx]
        else:
            suggested_pairs[h_col] = None

    return DetectedMapping(
        timestamp_column=ts_col,
        temperature_columns=temp_cols,
        humidity_columns=hum_cols,
        suggested_pairs=suggested_pairs,
    )


def get_column_by_name(inspection: SheetInspection, name: str) -> Optional[ColumnSummary]:
    """Lookup a ColumnSummary by its resolved name."""
    for col in inspection.columns:
        if col.name == name:
            return col
    return None
