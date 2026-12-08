"""Strict range and rounding safety tests."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import SEASON_OPTIONS, SensorConfig
from engine.humidity_generator import generate_humidity
from engine.random_generator import generate_smooth_values
from engine.temperature_generator import generate_temperature
from engine.validation import validate_sensor_series


def test_temperature_strict_range_25_plus_minus_2() -> None:
    vals = generate_smooth_values(
        target=25,
        variation=2,
        count=1000,
        smoothness="natural",
        max_change=0.4,
        seed=42,
    )
    assert len(vals) == 1000
    assert all(23.0 <= v <= 27.0 for v in vals)


def test_humidity_strict_range_65_plus_minus_5() -> None:
    vals = generate_smooth_values(
        target=65,
        variation=5,
        count=1000,
        smoothness="natural",
        max_change=1.2,
        seed=7,
    )
    assert len(vals) == 1000
    assert all(60.0 <= v <= 70.0 for v in vals)


def test_ten_thousand_records_strict_bounds_and_validation() -> None:
    vals = generate_smooth_values(
        target=25,
        variation=2,
        count=10000,
        smoothness="dynamic",
        max_change=0.5,
        seed=99,
    )
    assert len(vals) == 10000
    report = validate_sensor_series("Temp_1", vals, lower_bound=23.0, upper_bound=27.0, max_change=0.5)
    assert report.passed is True
    assert report.out_of_bounds_count == 0
    assert report.step_violations_count == 0
    assert report.constant_sequence is False


@pytest.mark.parametrize(
    "target,variation,decimals",
    [
        (25.03, 0.04, 1),   # [24.99, 25.07] -> only 25.0 valid at 1 decimal
        (24.96, 0.08, 1),   # [24.88, 25.04] -> 24.9, 25.0 valid; 25.1 invalid
        (25.0, 2.0, 0),     # [23, 27] integers
        (25.1234, 0.5678, 4),
    ],
)
def test_rounding_never_escapes_strict_bounds(target: float, variation: float, decimals: int) -> None:
    lower = target - variation
    upper = target + variation
    vals = generate_smooth_values(
        target=target,
        variation=variation,
        count=500,
        smoothness="dynamic",
        decimals=decimals,
        seed=123,
    )
    assert len(vals) == 500
    assert all(lower - 1e-12 <= v <= upper + 1e-12 for v in vals)


def test_max_change_respected_strictly() -> None:
    vals = generate_smooth_values(
        target=25.0,
        variation=2.0,
        count=1000,
        smoothness="dynamic",
        max_change=0.4,
        decimals=2,
        seed=55,
    )
    diffs = np.abs(np.diff(vals))
    assert np.all(diffs <= 0.4 + 1e-9)


@pytest.mark.parametrize("season", SEASON_OPTIONS)
def test_seasonal_and_diurnal_profiles_stay_within_strict_bounds(season: str) -> None:
    timestamps = [datetime(2026, 6, 1, 0, 0) + timedelta(minutes=30 * i) for i in range(200)]
    t_cfg = SensorConfig(
        column_name="Temp_1",
        sensor_type="temperature",
        target=25.0,
        variation=2.0,
        season=season,
        use_daily_pattern=True,
        max_change=0.4,
    )
    h_cfg = SensorConfig(
        column_name="Hum_1",
        sensor_type="humidity",
        target=65.0,
        variation=5.0,
        season=season,
        use_daily_pattern=True,
        max_change=1.2,
    )
    t_res = generate_temperature(t_cfg, count=200, timestamps=timestamps, seed=11)
    h_res = generate_humidity(h_cfg, count=200, timestamps=timestamps, seed=22)

    assert all(23.0 <= v <= 27.0 for v in t_res.values)
    assert all(60.0 <= v <= 70.0 for v in h_res.values)
