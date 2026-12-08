"""Automatic detection and pairing of date, time, timestamp, temperature, and humidity columns."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Dict, List, Optional

from excel.excel_reader import ColumnSummary, SheetInspection


TIMESTAMP_KEYWORDS = ("timestamp", "datetime", "date_time", "ts", "recorded")
DATE_KEYWORDS = ("date", "day")
TIME_KEYWORDS = ("time", "hour", "hr")
TEMP_KEYWORDS = ("temp", "temperature", "celsius", "degc", "deg_c")
HUM_KEYWORDS = ("hum", "humidity", "rh", "moisture")


@dataclass
class DetectedMapping:
    """Suggested column roles and temperature-humidity sensor pairings."""

    timestamp_column: Optional[str] = None
    date_column: Optional[str] = None
    time_column: Optional[str] = None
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
        if kw in tokens or (len(kw) > 2 and kw in lowered):
            return True
    return False


def auto_detect_mapping(inspection: SheetInspection) -> DetectedMapping:
    """Infer date, time, timestamp, temperature, and humidity columns."""
    ts_col: Optional[str] = None
    date_col: Optional[str] = None
    time_col: Optional[str] = None
    temp_cols: List[str] = []
    hum_cols: List[str] = []

    for col in inspection.columns:
        if ts_col is None and _matches_any(col.name, TIMESTAMP_KEYWORDS):
            ts_col = col.name
            continue

        if _matches_any(col.name, TEMP_KEYWORDS) or re.match(r"^t[_\-]?\d+$", col.name.lower()):
            temp_cols.append(col.name)
            continue

        if _matches_any(col.name, HUM_KEYWORDS) or re.match(r"^(h|rh)[_\-]?\d+$", col.name.lower()):
            hum_cols.append(col.name)
            continue

        if date_col is None and _matches_any(col.name, DATE_KEYWORDS):
            date_col = col.name
            continue

        if time_col is None and _matches_any(col.name, TIME_KEYWORDS):
            time_col = col.name
            continue

        # Type-based fallback for unlabeled date/time/timestamp columns
        if col.timestamp_count > 0 and col.timestamp_count >= col.numeric_count:
            has_time = any(isinstance(v, time) for v in col.sample_values)
            has_date_only = any(isinstance(v, date) and not isinstance(v, datetime) for v in col.sample_values)
            if has_time and time_col is None:
                time_col = col.name
            elif has_date_only and date_col is None:
                date_col = col.name
            elif ts_col is None:
                ts_col = col.name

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
        date_column=date_col,
        time_column=time_col,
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
