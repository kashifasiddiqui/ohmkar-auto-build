"""Door Open/Close Study simulation engine for cold/freezer and hot chambers."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import openpyxl
from openpyxl.styles import Font, PatternFill

from engine.random_generator import reflect_within_bounds


@dataclass
class DoorEvent:
    """A single door open/close interval."""

    open_dt: datetime
    close_dt: datetime

    def __post_init__(self) -> None:
        if self.close_dt <= self.open_dt:
            raise ValueError("Door close time must be after door open time.")


@dataclass
class DoorStudyConfig:
    """Configuration for a Door Open/Close Chamber Study."""

    start_dt: datetime
    row_count: int = 120
    interval_seconds: int = 60

    # Temperature chamber parameters
    temp_sv: float = -20.0
    temp_variation: float = 1.0
    room_temp: float = 25.0
    temp_excursion_intensity: float = 0.22  # per-minute approach rate toward room temp
    temp_recovery_minutes: float = 3.0
    temp_recovery_max_minutes: Optional[float] = None  # When set > min, each event picks a dynamic duration

    # Humidity chamber parameters
    hum_sv: float = 70.0
    hum_variation: float = 3.0
    room_hum: float = 50.0
    hum_behavior: str = "drop_then_spike"  # "spike_high", "toward_room", "drop_then_spike"
    hum_peak_target: float = 82.0
    hum_peak_max_target: Optional[float] = None
    hum_excursion_intensity: float = 0.45
    hum_recovery_minutes: float = 3.0
    hum_recovery_max_minutes: Optional[float] = None

    # Multi-sensor & formatting
    num_temp_sensors: int = 2
    num_hum_sensors: int = 2
    decimals: int = 1
    seed: Optional[int] = 42


@dataclass
class DoorStudyResult:
    """Simulation output for a Door Open/Close Study."""

    timestamps: List[datetime]
    door_states: List[str]  # "CLOSED", "OPEN", "RECOVERING"
    temp_series: Dict[str, List[float]] = field(default_factory=dict)
    hum_series: Dict[str, List[float]] = field(default_factory=dict)
    events: List[DoorEvent] = field(default_factory=list)
    event_recovery_minutes: List[Dict[str, float]] = field(default_factory=list)


def _classify_step_state(
    ts: datetime,
    events: Sequence[DoorEvent],
    per_event_recovery: Sequence[float],
) -> Tuple[str, Optional[int], float, float]:
    """
    Determine whether timestamp `ts` is OPEN, RECOVERING, or CLOSED.
    Returns (state, event_index, minutes_since_close, event_recovery_minutes).
    """
    for idx, ev in enumerate(events):
        if ev.open_dt <= ts <= ev.close_dt:
            return "OPEN", idx, 0.0, per_event_recovery[idx]

    latest_idx: Optional[int] = None
    for idx, ev in enumerate(events):
        if ev.close_dt < ts:
            if latest_idx is None or ev.close_dt > events[latest_idx].close_dt:
                latest_idx = idx

    if latest_idx is not None:
        ev_rec = per_event_recovery[latest_idx]
        mins_since_close = (ts - events[latest_idx].close_dt).total_seconds() / 60.0
        if mins_since_close <= max(ev_rec * 1.25, 1.0):
            return "RECOVERING", latest_idx, mins_since_close, ev_rec

    return "CLOSED", None, 0.0, 0.0


def _sample_event_durations(
    rng: np.random.Generator,
    n_events: int,
    min_val: float,
    max_val: Optional[float],
) -> List[float]:
    """Sample dynamic per-event recovery durations inside [min_val, max_val]."""
    lo = max(0.5, float(min_val))
    hi = max(lo, float(max_val)) if max_val is not None else lo
    if n_events == 0:
        return []
    if math.isclose(lo, hi, rel_tol=1e-9):
        return [lo] * n_events
    # Spread across [lo, hi] with random jitter so e.g. 2-4 min yields 2.x, 3.x, 4.0 naturally
    if n_events >= 2:
        grid = np.linspace(lo, hi, n_events)
        rng.shuffle(grid)
        span = hi - lo
        return [
            round(float(np.clip(g + rng.uniform(-0.15 * span, 0.15 * span), lo, hi)), 2)
            for g in grid
        ]
    return [round(float(rng.uniform(lo, hi)), 2)]


def generate_door_study(
    config: DoorStudyConfig,
    events: Sequence[DoorEvent],
) -> DoorStudyResult:
    """
    Simulate realistic chamber temperature & humidity readings across door open/close events:
      - Cold/freezer chambers (SV < Room Temp) warm toward Room Temp when opened.
      - Hot chambers (SV > Room Temp) cool toward Room Temp when opened.
      - Each door event gets its own dynamic recovery time within [min, max] minutes.
      - Humidity supports spiking high on/after door close (e.g. 70% -> 85% -> 70%),
        moving toward room RH, or dropping while open then overshooting high on close.
    """
    if config.row_count <= 0:
        raise ValueError("Row count must be positive.")
    if config.interval_seconds <= 0:
        raise ValueError("Reading interval must be positive.")
    if config.temp_variation <= 0 or config.hum_variation <= 0:
        raise ValueError("Steady-state variations must be positive.")
    if config.hum_behavior not in ("spike_high", "toward_room", "drop_then_spike"):
        raise ValueError(f"Unsupported humidity behavior: {config.hum_behavior}")

    sorted_events = sorted(events, key=lambda e: e.open_dt)
    delta = timedelta(seconds=config.interval_seconds)
    timestamps = [config.start_dt + delta * i for i in range(config.row_count)]
    dt_min = config.interval_seconds / 60.0

    rng = np.random.default_rng(config.seed)

    temp_ev_recoveries = _sample_event_durations(
        rng, len(sorted_events), config.temp_recovery_minutes, config.temp_recovery_max_minutes
    )
    hum_ev_recoveries = _sample_event_durations(
        rng, len(sorted_events), config.hum_recovery_minutes, config.hum_recovery_max_minutes
    )
    hum_ev_peaks = _sample_event_durations(
        rng, len(sorted_events), config.hum_peak_target, config.hum_peak_max_target
    )
    max_ev_recoveries = [max(t, h) for t, h in zip(temp_ev_recoveries, hum_ev_recoveries)]

    event_recovery_details = [
        {"temp_recovery_min": t, "hum_recovery_min": h, "hum_peak_rh": p}
        for t, h, p in zip(temp_ev_recoveries, hum_ev_recoveries, hum_ev_peaks)
    ]

    door_states: List[str] = []
    for ts in timestamps:
        state, _, _, _ = _classify_step_state(ts, sorted_events, max_ev_recoveries)
        door_states.append(state)

    temp_series: Dict[str, List[float]] = {}
    for s_idx in range(config.num_temp_sensors):
        col_name = f"Temp_{s_idx + 1}"
        exposure = 1.0 + (0.08 * (s_idx % 3 - 1)) + float(rng.uniform(-0.04, 0.04))
        steady_bias = float(rng.uniform(-0.20, 0.20) * config.temp_variation)
        sv = config.temp_sv + steady_bias
        low = config.temp_sv - config.temp_variation
        high = config.temp_sv + config.temp_variation

        current = sv + float(rng.normal(0.0, config.temp_variation * 0.15))
        current = min(max(current, low), high)
        vals: List[float] = []

        for idx, ts in enumerate(timestamps):
            t_state, _, mins_since, ev_rec = _classify_step_state(ts, sorted_events, temp_ev_recoveries)

            if idx == 0 and t_state == "CLOSED":
                vals.append(round(current, config.decimals))
                continue

            if t_state == "OPEN":
                k_open = max(0.02, config.temp_excursion_intensity * exposure)
                step_frac = 1.0 - math.exp(-k_open * dt_min)
                noise = float(rng.normal(0.0, max(0.05, abs(config.room_temp - config.temp_sv) * 0.008)))
                current = current + step_frac * (config.room_temp - current) + noise
                if config.temp_sv < config.room_temp:
                    current = min(current, config.room_temp)
                else:
                    current = max(current, config.room_temp)
            elif t_state == "RECOVERING":
                tau = max(ev_rec / 3.0, 0.25)
                k_rec = 1.0 / tau
                step_frac = 1.0 - math.exp(-k_rec * dt_min)
                noise = float(rng.normal(0.0, config.temp_variation * 0.06))
                current = current + step_frac * (sv - current) + noise
                if mins_since >= ev_rec:
                    current = reflect_within_bounds(current, low, high)
            else:
                pull = 0.15 * (sv - current)
                noise = float(rng.normal(0.0, config.temp_variation * 0.10))
                current = reflect_within_bounds(current + pull + noise, low, high)

            vals.append(round(float(current), config.decimals))
        temp_series[col_name] = vals

    hum_series: Dict[str, List[float]] = {}
    for s_idx in range(config.num_hum_sensors):
        col_name = f"Hum_{s_idx + 1}"
        exposure = 1.0 + (0.07 * (s_idx % 3 - 1)) + float(rng.uniform(-0.04, 0.04))
        steady_bias = float(rng.uniform(-0.20, 0.20) * config.hum_variation)
        sv = config.hum_sv + steady_bias
        low = config.hum_sv - config.hum_variation
        high = config.hum_sv + config.hum_variation

        current = sv + float(rng.normal(0.0, config.hum_variation * 0.15))
        current = min(max(current, low), high)
        vals = []
        close_anchor: Dict[int, float] = {}

        for idx, ts in enumerate(timestamps):
            h_state, ev_idx, mins_since, ev_rec = _classify_step_state(ts, sorted_events, hum_ev_recoveries)

            if idx == 0 and h_state == "CLOSED":
                vals.append(round(current, config.decimals))
                continue

            if h_state == "OPEN":
                k_open = max(0.04, config.hum_excursion_intensity * exposure)
                step_frac = 1.0 - math.exp(-k_open * dt_min)
                ev_peak = hum_ev_peaks[ev_idx] if ev_idx is not None else config.hum_peak_target
                target_open = ev_peak if config.hum_behavior == "spike_high" else config.room_hum
                noise = float(rng.normal(0.0, 0.30))
                current = current + step_frac * (target_open - current) + noise
                current = min(max(current, 5.0), 99.5)
            elif h_state == "RECOVERING":
                assert ev_idx is not None
                if ev_idx not in close_anchor:
                    close_anchor[ev_idx] = current
                anchor_val = close_anchor[ev_idx]
                ev_peak = hum_ev_peaks[ev_idx]

                # Post-close overshoot window: climb smoothly to actually reach ev_peak over 2-3+ steps
                overshoot_dur = max(ev_rec * 0.45, dt_min * 2.2)
                if config.hum_behavior == "drop_then_spike" and mins_since <= overshoot_dur + 1e-9:
                    progress = min(1.0, mins_since / max(overshoot_dur, dt_min))
                    eased = 1.0 - (1.0 - progress) ** 1.35
                    jitter = float(rng.normal(0.0, 0.18)) if progress < 0.99 else float(rng.uniform(-0.2, 0.2))
                    current = anchor_val + eased * (ev_peak - anchor_val) + jitter
                elif config.hum_behavior == "spike_high" and mins_since <= max(ev_rec * 0.35, dt_min * 2.0):
                    rise_win = max(ev_rec * 0.35, dt_min * 2.0)
                    progress = min(1.0, mins_since / max(rise_win, dt_min))
                    eased = 1.0 - (1.0 - progress) ** 1.35
                    target_hi = max(anchor_val, ev_peak)
                    jitter = float(rng.normal(0.0, 0.18)) if progress < 0.99 else float(rng.uniform(-0.2, 0.2))
                    current = anchor_val + eased * (target_hi - anchor_val) + jitter
                else:
                    rem_window = max(ev_rec * 0.55, dt_min * 2.0) if config.hum_behavior == "drop_then_spike" else ev_rec
                    tau = max(rem_window / 2.6, 0.35)
                    k_rec = 1.0 / tau
                    step_frac = 1.0 - math.exp(-k_rec * dt_min)
                    noise = float(rng.normal(0.0, config.hum_variation * 0.08))
                    current = current + step_frac * (sv - current) + noise
                    if mins_since >= max(ev_rec, overshoot_dur + rem_window * 0.8):
                        current = reflect_within_bounds(current, low, high)
                current = min(max(current, 5.0), 99.5)
            else:
                pull = 0.15 * (sv - current)
                noise = float(rng.normal(0.0, config.hum_variation * 0.10))
                current = reflect_within_bounds(current + pull + noise, low, high)

            vals.append(round(float(current), config.decimals))
        hum_series[col_name] = vals

    return DoorStudyResult(
        timestamps=timestamps,
        door_states=door_states,
        temp_series=temp_series,
        hum_series=hum_series,
        events=list(sorted_events),
        event_recovery_minutes=event_recovery_details,
    )


def export_door_study_to_excel(
    result: DoorStudyResult,
    config: DoorStudyConfig,
    include_door_status: bool = True,
    date_format: str = "dd/mm/yyyy",
    time_format: str = "hh:mm",
) -> bytes:
    """Export Door Open/Close Study readings + Study Summary to an Excel workbook."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "DoorStudyData"

    temp_cols = list(result.temp_series.keys())
    hum_cols = list(result.hum_series.keys())
    headers = ["Date", "Time"]
    if include_door_status:
        headers.append("Door_Status")
    headers.extend(temp_cols)
    headers.extend(hum_cols)
    ws.append(headers)

    header_fill = PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid")
    header_font = Font(bold=True, color="1E1B4B")
    for c_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c_idx)
        cell.fill = header_fill
        cell.font = header_font

    num_fmt = f"0.{'0' * config.decimals}" if config.decimals > 0 else "0"
    strip_seconds = time_format == "hh:mm"

    for r_idx, ts in enumerate(result.timestamps, start=2):
        i = r_idx - 2
        row_vals: List[object] = [
            ts.date(),
            ts.time().replace(second=0, microsecond=0) if strip_seconds else ts.time().replace(microsecond=0),
        ]
        if include_door_status:
            row_vals.append(result.door_states[i])
        for t_col in temp_cols:
            row_vals.append(result.temp_series[t_col][i])
        for h_col in hum_cols:
            row_vals.append(result.hum_series[h_col][i])

        ws.append(row_vals)
        ws.cell(row=r_idx, column=1).number_format = date_format
        ws.cell(row=r_idx, column=2).number_format = time_format
        sensor_start_col = 4 if include_door_status else 3
        for c_idx in range(sensor_start_col, len(headers) + 1):
            ws.cell(row=r_idx, column=c_idx).number_format = num_fmt

    summary = wb.create_sheet("StudySummary")
    summary.append(["Parameter", "Value"])
    summary["A1"].font = header_font
    summary["B1"].font = header_font
    t_max_rec = config.temp_recovery_max_minutes or config.temp_recovery_minutes
    h_max_rec = config.hum_recovery_max_minutes or config.hum_recovery_minutes
    summary_rows = [
        ("Start Date & Time", result.timestamps[0].strftime("%d/%m/%Y %H:%M") if result.timestamps else ""),
        ("Total Readings", len(result.timestamps)),
        ("Reading Interval (sec)", config.interval_seconds),
        ("Temperature SV (°C)", config.temp_sv),
        ("Temperature Steady Variation (± °C)", config.temp_variation),
        ("Room Temperature (°C)", config.room_temp),
        ("Temperature Recovery Range (min)", f"{config.temp_recovery_minutes} - {t_max_rec}"),
        ("Humidity SV (%)", config.hum_sv),
        ("Humidity Steady Variation (± %)", config.hum_variation),
        ("Room Humidity (%)", config.room_hum),
        ("Humidity Door Behavior", config.hum_behavior),
        ("Humidity Excursion Peak (%)", config.hum_peak_target),
        ("Humidity Recovery Range (min)", f"{config.hum_recovery_minutes} - {h_max_rec}"),
    ]
    for k, v in summary_rows:
        summary.append([k, v])

    summary.append([])
    summary.append([
        "Event #",
        "Door Open",
        "Door Close",
        "Duration (min)",
        "Temp Recovery (min)",
        "Humidity Recovery (min)",
    ])
    for ev_idx, ev in enumerate(result.events, start=1):
        dur = round((ev.close_dt - ev.open_dt).total_seconds() / 60.0, 2)
        rec_info = (
            result.event_recovery_minutes[ev_idx - 1]
            if ev_idx - 1 < len(result.event_recovery_minutes)
            else {}
        )
        summary.append([
            ev_idx,
            ev.open_dt.strftime("%d/%m/%Y %H:%M"),
            ev.close_dt.strftime("%d/%m/%Y %H:%M"),
            dur,
            rec_info.get("temp_recovery_min", config.temp_recovery_minutes),
            rec_info.get("hum_recovery_min", config.hum_recovery_minutes),
        ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
