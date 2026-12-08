"""Timestamp parsing, generation, gap filling, and elapsed-time ratio calculation."""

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
        return datetime.combine(datetime.today().date(), value)
    if isinstance(value, (int, float)):
        if np.isnan(value):
            return None
        # Excel serial dates (typical range 1..100000)
        if 1 <= value <= 100000:
            return EXCEL_EPOCH + timedelta(days=float(value))
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        # Handle bare time strings like "09:00" or "09:05:30"
        for fmt in ("%H:%M:%S", "%H:%M"):
            try:
                parsed_time = datetime.strptime(text, fmt).time()
                return datetime.combine(datetime(2026, 1, 1).date(), parsed_time)
            except ValueError:
                pass
        parsed = pd.to_datetime(text, errors="coerce")
        if pd.isna(parsed):
            return None
        return parsed.to_pydatetime()
    return None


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
        return fill_missing_timestamps(parsed, fallback_start=base_start, fallback_interval_seconds=interval_seconds)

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

    # Estimate typical step from consecutive valid points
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

    # Fill leading missing
    first_idx = valid_indices[0]
    first_ts = timestamps[first_idx]
    assert first_ts is not None
    for i in range(first_idx - 1, -1, -1):
        result[i] = first_ts - timedelta(seconds=step_seconds * (first_idx - i))

    # Fill internal gaps linearly
    for idx_a, idx_b in zip(valid_indices[:-1], valid_indices[1:]):
        if idx_b - idx_a > 1:
            ts_a = timestamps[idx_a]
            ts_b = timestamps[idx_b]
            assert ts_a is not None and ts_b is not None
            per_step = (ts_b - ts_a).total_seconds() / (idx_b - idx_a)
            for k in range(idx_a + 1, idx_b):
                result[k] = ts_a + timedelta(seconds=per_step * (k - idx_a))

    # Fill trailing missing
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

    ref = float(default_interval_seconds) if default_interval_seconds and default_interval_seconds > 0 else float(np.median(positive_deltas))
    if ref <= 0:
        return [1.0] * n

    ratios: List[float] = []
    for delta in raw_deltas:
        if delta is None:
            ratios.append(1.0)
        else:
            # Clamp extreme gaps so single huge breaks do not destabilize step dynamics
            ratios.append(float(np.clip(delta / ref, 0.1, 10.0)))
    return ratios
