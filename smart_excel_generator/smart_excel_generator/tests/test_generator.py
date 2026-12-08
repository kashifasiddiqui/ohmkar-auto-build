"""Behavioral tests for reproducibility, smoothness modes, direction changes, correlation, and timestamps."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import GenerationProfile, SensorConfig
from engine.humidity_generator import generate_humidity
from engine.random_generator import generate_smooth_values
from engine.temperature_generator import generate_temperature
from engine.timestamp_handler import compute_dt_ratios, resolve_timestamps


def test_reproducibility_with_same_seed_and_difference_with_new_seed() -> None:
    seq_a = generate_smooth_values(25, 2, 100, smoothness="natural", max_change=0.4, seed=42)
    seq_b = generate_smooth_values(25, 2, 100, smoothness="natural", max_change=0.4, seed=42)
    seq_c = generate_smooth_values(25, 2, 100, smoothness="natural", max_change=0.4, seed=99)

    assert seq_a == seq_b
    assert seq_a != seq_c


def test_smoothness_modes_fluctuation_magnitude_ordering() -> None:
    smooth_vals = generate_smooth_values(25, 2, 1000, smoothness="smooth", seed=10)
    natural_vals = generate_smooth_values(25, 2, 1000, smoothness="natural", seed=10)
    dynamic_vals = generate_smooth_values(25, 2, 1000, smoothness="dynamic", seed=10)

    smooth_step = float(np.mean(np.abs(np.diff(smooth_vals))))
    natural_step = float(np.mean(np.abs(np.diff(natural_vals))))
    dynamic_step = float(np.mean(np.abs(np.diff(dynamic_vals))))

    assert smooth_step < natural_step < dynamic_step


def test_natural_direction_changes_and_no_boundary_sticking() -> None:
    vals = generate_smooth_values(
        target=25,
        variation=2,
        count=300,
        smoothness="natural",
        initial_value=24.5,
        max_change=0.4,
        seed=42,
    )
    diffs = np.diff(vals)
    positive_moves = int(np.sum(diffs > 0))
    negative_moves = int(np.sum(diffs < 0))
    assert positive_moves > 40
    assert negative_moves > 40

    # Should not repeatedly hit boundaries
    boundary_hits = sum(1 for v in vals if abs(v - 23.0) < 1e-6 or abs(v - 27.0) < 1e-6)
    assert boundary_hits / len(vals) < 0.15


def test_temperature_humidity_environmental_correlation() -> None:
    t_cfg = SensorConfig(column_name="Temp_1", sensor_type="temperature", target=25, variation=2, smoothness="natural")
    t_res = generate_temperature(t_cfg, count=500, seed=101)

    h_ind = generate_humidity(
        SensorConfig(
            column_name="Hum_1",
            sensor_type="humidity",
            target=65,
            variation=5,
            correlation_mode="independent",
        ),
        count=500,
        seed=202,
        paired_temp_innovations=t_res.innovations,
    )
    h_strong = generate_humidity(
        SensorConfig(
            column_name="Hum_1",
            sensor_type="humidity",
            target=65,
            variation=5,
            correlation_mode="strong",
            paired_temp_column="Temp_1",
        ),
        count=500,
        seed=202,
        paired_temp_innovations=t_res.innovations,
    )

    corr_ind = float(np.corrcoef(t_res.values, h_ind.values)[0, 1])
    corr_strong = float(np.corrcoef(t_res.values, h_strong.values)[0, 1])

    assert abs(corr_ind) < 0.25
    assert corr_strong < -0.45


def test_missing_and_irregular_timestamp_handling() -> None:
    raw = [
        datetime(2026, 1, 1, 9, 0),
        None,
        datetime(2026, 1, 1, 9, 10),
        datetime(2026, 1, 1, 9, 40),  # 30-min irregular jump
    ]
    filled = resolve_timestamps(raw, count=4, mode="fill_missing")
    assert filled[1] == datetime(2026, 1, 1, 9, 5)

    ratios = compute_dt_ratios(filled)
    assert ratios[0] == 1.0
    assert ratios[3] > ratios[1]


def test_generation_profile_round_trip() -> None:
    prof = GenerationProfile(
        name="Lab Room A",
        operation_mode="fill_empty",
        row_count=500,
        seed=77,
        sensors=[
            SensorConfig(column_name="Temp_1", sensor_type="temperature", target=24.0, variation=1.5),
            SensorConfig(column_name="Hum_1", sensor_type="humidity", target=60.0, variation=5.0),
        ],
    )
    restored = GenerationProfile.from_json(prof.to_json())
    assert restored.name == "Lab Room A"
    assert len(restored.sensors) == 2
    assert restored.sensors[0].target == 24.0
