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


def test_multiple_sensors_have_distinct_min_max_and_average() -> None:
    import io
    import openpyxl
    from datetime import date, time
    from engine.pipeline import run_workbook_generation

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sensors"
    ws.append(["Date", "Time", "Temp_1", "Temp_2", "Temp_3", "Temp_4", "Hum_1", "Hum_2", "Hum_3", "Hum_4"])
    ws.append([date(2026, 1, 1), time(9, 0), None, None, None, None, None, None, None, None])
    buf = io.BytesIO()
    wb.save(buf)

    configs = [
        SensorConfig(f"Temp_{i}", "temperature", target=25.0, variation=2.0, decimals=1, max_change=0.4)
        for i in range(1, 5)
    ] + [
        SensorConfig(f"Hum_{i}", "humidity", target=65.0, variation=5.0, decimals=1, max_change=1.2)
        for i in range(1, 5)
    ]

    result = run_workbook_generation(
        workbook_bytes=buf.getvalue(),
        sheet_name="Sensors",
        header_row=1,
        operation_mode="replace",
        sensor_configs=configs,
        row_count=120,
        date_column="Date",
        time_column="Time",
        timestamp_mode="generate",
        seed=42,
        ensure_distinct_column_stats=True,
    )

    assert result.export_outcome.all_passed is True

    temp_mins, temp_maxs, temp_means = set(), set(), set()
    for i in range(1, 5):
        vals = result.sensor_results[f"Temp_{i}"].values
        assert all(23.0 <= v <= 27.0 for v in vals)
        assert np.all(np.abs(np.diff(vals)) <= 0.4 + 1e-9)
        temp_mins.add(min(vals))
        temp_maxs.add(max(vals))
        temp_means.add(round(float(np.mean(vals)), 3))

    assert len(temp_mins) == 4
    assert len(temp_maxs) == 4
    assert len(temp_means) == 4

    hum_mins, hum_maxs, hum_means = set(), set(), set()
    for i in range(1, 5):
        vals = result.sensor_results[f"Hum_{i}"].values
        assert all(60.0 <= v <= 70.0 for v in vals)
        assert np.all(np.abs(np.diff(vals)) <= 1.2 + 1e-9)
        hum_mins.add(min(vals))
        hum_maxs.add(max(vals))
        hum_means.add(round(float(np.mean(vals)), 3))

    assert len(hum_mins) == 4
    assert len(hum_maxs) == 4
    assert len(hum_means) == 4


def test_target_avg_difference_across_temperature_and_humidity_columns() -> None:
    import io
    import openpyxl
    from datetime import date, time
    from engine.pipeline import run_workbook_generation

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sensors"
    ws.append(["Date", "Time", "Temp_1", "Temp_2", "Temp_3", "Temp_4", "Hum_1", "Hum_2", "Hum_3", "Hum_4"])
    ws.append([date(2026, 1, 1), time(9, 0), None, None, None, None, None, None, None, None])
    buf = io.BytesIO()
    wb.save(buf)

    configs = [
        SensorConfig(f"Temp_{i}", "temperature", target=25.0, variation=2.0, decimals=1, max_change=0.4)
        for i in range(1, 5)
    ] + [
        SensorConfig(f"Hum_{i}", "humidity", target=65.0, variation=5.0, decimals=1, max_change=1.2)
        for i in range(1, 5)
    ]

    result = run_workbook_generation(
        workbook_bytes=buf.getvalue(),
        sheet_name="Sensors",
        header_row=1,
        operation_mode="replace",
        sensor_configs=configs,
        row_count=200,
        date_column="Date",
        time_column="Time",
        timestamp_mode="generate",
        seed=42,
        ensure_distinct_column_stats=True,
        temp_avg_diff=1.0,
        hum_avg_diff=3.0,
    )

    temp_means = [float(np.mean(result.sensor_results[f"Temp_{i}"].values)) for i in range(1, 5)]
    hum_means = [float(np.mean(result.sensor_results[f"Hum_{i}"].values)) for i in range(1, 5)]

    temp_diff = max(temp_means) - min(temp_means)
    hum_diff = max(hum_means) - min(hum_means)

    assert 0.7 <= temp_diff <= 1.3
    assert 2.2 <= hum_diff <= 3.8
