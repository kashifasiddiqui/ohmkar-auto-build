"""Unit tests for Door Open/Close Study simulation and Excel export."""

from __future__ import annotations

import io
import sys
from datetime import date, datetime, time
from pathlib import Path

import openpyxl

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.door_study_generator import (
    DoorEvent,
    DoorStudyConfig,
    export_door_study_to_excel,
    generate_door_study,
)


def test_freezer_warms_toward_room_temp_and_humidity_spikes_high() -> None:
    start = datetime(2026, 1, 1, 9, 0)
    events = [
        DoorEvent(datetime(2026, 1, 1, 9, 10), datetime(2026, 1, 1, 9, 13)),
        DoorEvent(datetime(2026, 1, 1, 9, 40), datetime(2026, 1, 1, 9, 45)),
    ]
    cfg = DoorStudyConfig(
        start_dt=start,
        row_count=80,
        interval_seconds=60,
        temp_sv=-20.0,
        temp_variation=1.0,
        room_temp=25.0,
        temp_recovery_minutes=8.0,
        hum_sv=70.0,
        hum_variation=3.0,
        hum_behavior="spike_high",
        hum_peak_target=85.0,
        hum_recovery_minutes=7.0,
        num_temp_sensors=2,
        num_hum_sensors=2,
        decimals=1,
        seed=42,
    )
    res = generate_door_study(cfg, events)

    # Freezer temperature must rise toward room temp during door open (index 10..13)
    t1 = res.temp_series["Temp_1"]
    assert t1[13] > t1[9]
    assert t1[13] <= 25.0
    # Recovers back near -20°C after closing (index 30 is well after 8 min recovery)
    assert abs(t1[30] - (-20.0)) <= 1.5

    # Humidity spikes up toward 85% from 70% then recovers back near 70%
    h1 = res.hum_series["Hum_1"]
    assert max(h1[10:16]) > 75.0
    assert abs(h1[30] - 70.0) <= 3.5


def test_hot_chamber_drops_toward_room_temp_and_recovers_in_5_min() -> None:
    start = datetime(2026, 1, 1, 9, 0)
    events = [DoorEvent(datetime(2026, 1, 1, 9, 10), datetime(2026, 1, 1, 9, 12))]
    cfg = DoorStudyConfig(
        start_dt=start,
        row_count=40,
        interval_seconds=60,
        temp_sv=40.0,
        temp_variation=1.0,
        room_temp=25.0,
        temp_recovery_minutes=5.0,
        hum_sv=75.0,
        hum_variation=3.0,
        hum_behavior="drop_then_spike",
        hum_peak_target=85.0,
        hum_recovery_minutes=5.0,
        num_temp_sensors=1,
        num_hum_sensors=1,
        decimals=1,
        seed=7,
    )
    res = generate_door_study(cfg, events)

    t1 = res.temp_series["Temp_1"]
    assert t1[12] < t1[9]
    assert t1[12] >= 25.0
    # Within ~5-6 minutes after close at 09:12 (index 18 = 09:18), recovers back near 40°C
    assert abs(t1[18] - 40.0) <= 1.5

    raw_xlsx = export_door_study_to_excel(res, cfg, include_door_status=True)
    wb = openpyxl.load_workbook(io.BytesIO(raw_xlsx))
    assert "DoorStudyData" in wb.sheetnames
    assert "StudySummary" in wb.sheetnames
    ws = wb["DoorStudyData"]
    assert ws["A2"].value.date() == date(2026, 1, 1)
    assert ws["A2"].number_format == "dd/mm/yyyy"
    assert ws["B2"].value == time(9, 0)
    assert ws["B2"].number_format == "hh:mm"
    assert ws["D2"].number_format == "0.0"


def test_post_close_overshoot_and_dynamic_recovery_range() -> None:
    start = datetime(2026, 1, 1, 9, 0)
    events = [
        DoorEvent(datetime(2026, 1, 1, 9, 10), datetime(2026, 1, 1, 9, 12)),
        DoorEvent(datetime(2026, 1, 1, 9, 30), datetime(2026, 1, 1, 9, 32)),
        DoorEvent(datetime(2026, 1, 1, 9, 50), datetime(2026, 1, 1, 9, 52)),
    ]
    cfg = DoorStudyConfig(
        start_dt=start,
        row_count=70,
        interval_seconds=60,
        temp_sv=40.0,
        temp_variation=1.0,
        room_temp=25.0,
        temp_recovery_minutes=2.0,
        temp_recovery_max_minutes=4.0,
        hum_sv=70.0,
        hum_variation=3.0,
        room_hum=50.0,
        hum_behavior="drop_then_spike",
        hum_peak_target=83.0,
        hum_peak_max_target=87.0,
        hum_recovery_minutes=2.0,
        hum_recovery_max_minutes=4.0,
        num_temp_sensors=1,
        num_hum_sensors=1,
        decimals=1,
        seed=42,
    )
    res = generate_door_study(cfg, events)

    # Dynamic recovery durations between 2.0 and 4.0 and not all identical
    t_recs = [d["temp_recovery_min"] for d in res.event_recovery_minutes]
    h_recs = [d["hum_recovery_min"] for d in res.event_recovery_minutes]
    assert all(2.0 <= r <= 4.0 for r in t_recs)
    assert all(2.0 <= r <= 4.0 for r in h_recs)
    assert len(set(t_recs)) > 1

    # Post-close overshoot: after event 1 closes at 09:12 (idx 12), humidity climbs gradually and reaches [83, 87]
    h1 = res.hum_series["Hum_1"]
    assert h1[12] < 70.0  # dropped toward room RH while open
    assert h1[13] > h1[12]  # starts climbing upward on first minute after close
    assert h1[14] > h1[13]  # continues climbing on second minute
    assert max(h1[13:17]) >= 82.0  # reaches configured overshoot range!
    assert abs(h1[24] - 70.0) <= 3.5  # recovers back to SV band
