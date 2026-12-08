"""Timestamp, date, and time parsing, generation, gap filling, and elapsed-time calculation."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, List, Optional, Sequence

import numpy as np
import pandas as pd


EXCEL_EPOCH = datetime(1899, 12, 30)


def parse_timestamp_value(value: Any) -> Optional[datetime]:
    """Parse an Excel cell or string value into a Python datetime, or return None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        return value.to_pydatetime()
    if isinstance(value, date):
        return datetime.combine(value, time(0, 0))
    if isinstance(value, time):
        return datetime.combine(date(2026, 1, 1), value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if np.isnan(value):
            return None
        # Excel serial time (0 <= value < 1) or Excel serial date/datetime (1..100000)
        if 0 <= value < 1:
            base = datetime(2026, 1, 1)
            return base + timedelta(days=float(value))
        if 1 <= value <= 100000:
            return EXCEL_EPOCH + timedelta(days=float(value))
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        for fmt in (
            "%H:%M:%S",
            "%H:%M",
            "%d/%m/%Y %H:%M:%S",
            "%d/%m/%Y %H:%M",
            "%d/%m/%Y",
            "%d-%m-%Y %H:%M:%S",
            "%d-%m-%Y %H:%M",
            "%d-%m-%Y",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y-%m-%d",
        ):
            try:
                parsed_dt = datetime.strptime(text, fmt)
                if fmt in ("%H:%M:%S", "%H:%M"):
                    return datetime.combine(date(2026, 1, 1), parsed_dt.time())
                return parsed_dt
            except ValueError:
                pass
        parsed = pd.to_datetime(text, dayfirst="/" in text, errors="coerce")
        if pd.isna(parsed):
            return None
        return parsed.to_pydatetime()
    return None


def parse_date_value(value: Any) -> Optional[date]:
    """Parse a cell or string into a Python date."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, time):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if np.isnan(value) or value < 1 or value > 100000:
            return None
        return (EXCEL_EPOCH + timedelta(days=float(value))).date()
    parsed = parse_timestamp_value(value)
    return parsed.date() if parsed is not None else None


def parse_time_value(value: Any) -> Optional[time]:
    """Parse a cell or string into a Python time."""
    if value is None:
        return None
    if isinstance(value, time):
        return value
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, date):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if np.isnan(value):
            return None
        if 0 <= value < 1:
            return (datetime(2026, 1, 1) + timedelta(days=float(value))).time()
        if 1 <= value <= 100000:
            return (EXCEL_EPOCH + timedelta(days=float(value))).time()
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        for fmt in ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M:%S %p"):
            try:
                return datetime.strptime(text, fmt).time()
            except ValueError:
                pass
    parsed = parse_timestamp_value(value)
    return parsed.time() if parsed is not None else None


def combine_date_and_time_values(
    raw_dates: Optional[Sequence[Any]],
    raw_times: Optional[Sequence[Any]],
) -> List[Optional[datetime]]:
    """Combine separate raw date and time columns into datetime objects row by row."""
    length = max(len(raw_dates) if raw_dates else 0, len(raw_times) if raw_times else 0)
    combined: List[Optional[datetime]] = []
    for idx in range(length):
        d_raw = raw_dates[idx] if raw_dates is not None and idx < len(raw_dates) else None
        t_raw = raw_times[idx] if raw_times is not None and idx < len(raw_times) else None
        d_val = parse_date_value(d_raw)
        t_val = parse_time_value(t_raw)
        if d_val is not None and t_val is not None:
            combined.append(datetime.combine(d_val, t_val))
        elif d_val is not None:
            combined.append(datetime.combine(d_val, time(0, 0)))
        elif t_val is not None:
            combined.append(datetime.combine(date(2026, 1, 1), t_val))
        else:
            combined.append(None)
    return combined


def generate_timestamps(
    start: datetime,
    count: int,
    interval_seconds: int = 300,
) -> List[datetime]:
    """Generate a sequence of evenly spaced timestamps."""
    if count < 0:
        raise ValueError("Count cannot be negative.")
    if interval_seconds <= 0:
        raise ValueError("Interval seconds must be positive.")
    delta = timedelta(seconds=interval_seconds)
    return [start + delta * i for i in range(count)]


def resolve_timestamps(
    existing_raw: Optional[Sequence[Any]],
    count: int,
    mode: str = "existing",
    start: Optional[datetime] = None,
    interval_seconds: int = 300,
) -> List[Optional[datetime]]:
    """
    Resolve timestamps for generation:
      - 'existing': keep parsed timestamps as-is (missing stay None)
      - 'generate': synthesize a fresh timestamp sequence
      - 'fill_missing': keep valid existing timestamps and interpolate/extrapolate missing ones
    """
    base_start = start or datetime(2026, 1, 1, 9, 0, 0)

    if mode == "generate" or existing_raw is None:
        return list(generate_timestamps(base_start, count, interval_seconds))

    parsed: List[Optional[datetime]] = [parse_timestamp_value(v) for v in existing_raw[:count]]
    while len(parsed) < count:
        parsed.append(None)

    if mode == "existing":
        return parsed

    if mode == "fill_missing":
        return fill_missing_timestamps(
            parsed,
            fallback_start=base_start,
            fallback_interval_seconds=interval_seconds,
        )

    raise ValueError(f"Unsupported timestamp mode: {mode}")


def fill_missing_timestamps(
    timestamps: Sequence[Optional[datetime]],
    fallback_start: Optional[datetime] = None,
    fallback_interval_seconds: int = 300,
) -> List[datetime]:
    """Interpolate internal gaps and extrapolate leading/trailing missing timestamps."""
    n = len(timestamps)
    if n == 0:
        return []

    valid_indices = [i for i, ts in enumerate(timestamps) if ts is not None]
    if not valid_indices:
        start = fallback_start or datetime(2026, 1, 1, 9, 0, 0)
        return generate_timestamps(start, n, fallback_interval_seconds)

    result: List[Optional[datetime]] = list(timestamps)

    step_seconds = float(fallback_interval_seconds)
    if len(valid_indices) >= 2:
        diffs = []
        for idx_a, idx_b in zip(valid_indices[:-1], valid_indices[1:]):
            ts_a = timestamps[idx_a]
            ts_b = timestamps[idx_b]
            assert ts_a is not None and ts_b is not None
            per_step = (ts_b - ts_a).total_seconds() / (idx_b - idx_a)
            if per_step > 0:
                diffs.append(per_step)
        if diffs:
            step_seconds = float(np.median(diffs))

    first_idx = valid_indices[0]
    first_ts = timestamps[first_idx]
    assert first_ts is not None
    for i in range(first_idx - 1, -1, -1):
        result[i] = first_ts - timedelta(seconds=step_seconds * (first_idx - i))

    for idx_a, idx_b in zip(valid_indices[:-1], valid_indices[1:]):
        if idx_b - idx_a > 1:
            ts_a = timestamps[idx_a]
            ts_b = timestamps[idx_b]
            assert ts_a is not None and ts_b is not None
            per_step = (ts_b - ts_a).total_seconds() / (idx_b - idx_a)
            for k in range(idx_a + 1, idx_b):
                result[k] = ts_a + timedelta(seconds=per_step * (k - idx_a))

    last_idx = valid_indices[-1]
    last_ts = timestamps[last_idx]
    assert last_ts is not None
    for i in range(last_idx + 1, n):
        result[i] = last_ts + timedelta(seconds=step_seconds * (i - last_idx))

    return [ts for ts in result if ts is not None]


def compute_dt_ratios(
    timestamps: Sequence[Optional[datetime]],
    default_interval_seconds: Optional[float] = None,
) -> List[float]:
    """
    Compute elapsed time ratios dt_i / dt_ref for irregular timestamp intervals.
    Returns 1.0 for steps where timestamps are absent or uniform.
    """
    n = len(timestamps)
    if n == 0:
        return []

    raw_deltas: List[Optional[float]] = [None]
    positive_deltas: List[float] = []

    for i in range(1, n):
        prev_ts = timestamps[i - 1]
        curr_ts = timestamps[i]
        if prev_ts is not None and curr_ts is not None:
            delta = (curr_ts - prev_ts).total_seconds()
            if delta > 0:
                raw_deltas.append(delta)
                positive_deltas.append(delta)
                continue
        raw_deltas.append(None)

    if not positive_deltas:
        return [1.0] * n

    ref = (
        float(default_interval_seconds)
        if default_interval_seconds and default_interval_seconds > 0
        else float(np.median(positive_deltas))
    )
    if ref <= 0:
        return [1.0] * n

    ratios: List[float] = []
    for delta in raw_deltas:
        if delta is None:
            ratios.append(1.0)
        else:
            ratios.append(float(np.clip(delta / ref, 0.1, 10.0)))
    return ratios
