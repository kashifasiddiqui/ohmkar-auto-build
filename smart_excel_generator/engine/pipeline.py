"""End-to-end multi-sensor generation and workbook export pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence, Set

import numpy as np

from config.settings import DEFAULT_INTERVAL_UNITS, SensorConfig
from engine.humidity_generator import generate_humidity
from engine.random_generator import compute_valid_rounded_bounds
from engine.temperature_generator import SensorGenerationResult, generate_temperature
from engine.timestamp_handler import (
    combine_date_and_time_values,
    parse_timestamp_value,
    resolve_timestamps,
)
from excel.column_mapper import get_column_by_name
from excel.excel_reader import (
    SheetInspection,
    inspect_worksheet,
    load_workbook_from_source,
    read_column_values,
)
from excel.excel_writer import ExportOutcome, export_generated_to_workbook


@dataclass
class PipelineResult:
    """Complete generation and Excel export bundle for a workbook."""

    sheet_name: str
    inspection: SheetInspection
    timestamps: List[Optional[datetime]]
    sensor_results: Dict[str, SensorGenerationResult]
    export_outcome: ExportOutcome


def _can_set_point(
    values: Sequence[float],
    idx: int,
    new_val: float,
    max_change: Optional[float],
    skip_indices: Optional[Set[int]] = None,
) -> bool:
    if max_change is None:
        return True
    tol = 1e-9
    for neighbor in (idx - 1, idx + 1):
        if 0 <= neighbor < len(values):
            if skip_indices is not None and neighbor in skip_indices:
                continue
            if abs(new_val - values[neighbor]) > max_change + tol:
                return False
    return True


def _nudge_extremum_unique(
    values: List[float],
    is_min: bool,
    forbidden: Set[float],
    min_valid: float,
    max_valid: float,
    decimals: int,
    max_change: Optional[float],
) -> bool:
    """Adjust the series minimum or maximum by minimal valid steps to avoid collisions."""
    if not values:
        return False
    current_ext = min(values) if is_min else max(values)
    if current_ext not in forbidden:
        return True

    tick = 10.0 ** (-decimals) if decimals > 0 else 1.0
    sign_order = (-1, 1) if is_min else (1, -1)

    for step_k in range(1, 16):
        for direction in sign_order:
            candidate = round(current_ext + direction * step_k * tick, decimals)
            if candidate < min_valid - 1e-12 or candidate > max_valid + 1e-12:
                continue
            if candidate in forbidden:
                continue

            expands_outward = (is_min and candidate < current_ext) or (not is_min and candidate > current_ext)
            if expands_outward:
                for idx, val in enumerate(values):
                    if val == current_ext and _can_set_point(values, idx, candidate, max_change):
                        values[idx] = candidate
                        return True
            else:
                target_indices = {
                    i for i, v in enumerate(values)
                    if (v < candidate if is_min else v > candidate)
                }
                if not target_indices or len(target_indices) >= len(values):
                    continue
                if all(
                    _can_set_point(values, i, candidate, max_change, skip_indices=target_indices)
                    for i in target_indices
                ):
                    for i in target_indices:
                        values[i] = candidate
                    return True
    return False


def _nudge_mean_unique(
    values: List[float],
    used_means: Set[float],
    mean_precision: int,
    min_valid: float,
    max_valid: float,
    decimals: int,
    max_change: Optional[float],
    obs_min: float,
    obs_max: float,
) -> None:
    """Make a minimal interior adjustment if rounded average collides with another column."""
    if not values:
        return
    current_mean = round(sum(values) / len(values), mean_precision)
    if current_mean not in used_means:
        return

    tick = 10.0 ** (-decimals) if decimals > 0 else 1.0
    for idx, val in enumerate(values):
        for direction in (1, -1):
            candidate = round(val + direction * tick, decimals)
            if candidate < min_valid - 1e-12 or candidate > max_valid + 1e-12:
                continue
            if candidate < obs_min or candidate > obs_max:
                continue
            if val == obs_min or val == obs_max:
                continue
            if not _can_set_point(values, idx, candidate, max_change):
                continue
            new_mean = round((sum(values) - val + candidate) / len(values), mean_precision)
            if new_mean not in used_means:
                values[idx] = candidate
                return


def _read_existing_temporal_raw(
    wb: object,
    sheet_name: str,
    inspection: SheetInspection,
    timestamp_column: Optional[str],
    date_column: Optional[str],
    time_column: Optional[str],
) -> Optional[List[Optional[datetime]]]:
    """Read existing combined or separate Date+Time columns into datetimes."""
    if inspection.data_row_count <= 0:
        return None

    if timestamp_column:
        ts_col = get_column_by_name(inspection, timestamp_column)
        if ts_col is not None:
            raw_vals = read_column_values(
                wb,
                sheet_name=sheet_name,
                header_row=inspection.header_row,
                col_index=ts_col.col_index,
                data_row_count=inspection.data_row_count,
            )
            return [parse_timestamp_value(v) for v in raw_vals]

    if date_column or time_column:
        raw_dates = None
        raw_times = None
        if date_column:
            d_col = get_column_by_name(inspection, date_column)
            if d_col is not None:
                raw_dates = read_column_values(
                    wb,
                    sheet_name=sheet_name,
                    header_row=inspection.header_row,
                    col_index=d_col.col_index,
                    data_row_count=inspection.data_row_count,
                )
        if time_column:
            t_col = get_column_by_name(inspection, time_column)
            if t_col is not None:
                raw_times = read_column_values(
                    wb,
                    sheet_name=sheet_name,
                    header_row=inspection.header_row,
                    col_index=t_col.col_index,
                    data_row_count=inspection.data_row_count,
                )
        return combine_date_and_time_values(raw_dates, raw_times)

    return None


def run_workbook_generation(
    workbook_bytes: bytes,
    sheet_name: str,
    header_row: Optional[int],
    operation_mode: str,
    sensor_configs: Sequence[SensorConfig],
    row_count: Optional[int] = None,
    timestamp_column: Optional[str] = None,
    date_column: Optional[str] = None,
    time_column: Optional[str] = None,
    timestamp_mode: str = "existing",
    start_timestamp: Optional[datetime] = None,
    interval_value: int = 5,
    interval_unit: str = "minutes",
    date_format: str = "dd/mm/yyyy",
    time_format: str = "hh:mm",
    seed: Optional[int] = None,
    is_xlsm: bool = False,
    ensure_distinct_column_stats: bool = True,
    temp_avg_diff: Optional[float] = None,
    hum_avg_diff: Optional[float] = None,
) -> PipelineResult:
    """
    Execute the complete generation workflow for a single Excel workbook:
      1. Inspect target sheet
      2. Resolve timestamps (separate Date/Time columns or single Timestamp column)
      3. Generate temperature sensors first, then correlated/independent humidity sensors
         with optional per-column min/max/average distinctness across same-type sensors
      4. Write modified cells back into a copy of the workbook and validate round-trip
    """
    if not sensor_configs:
        raise ValueError("At least one sensor configuration is required.")

    unit_seconds = DEFAULT_INTERVAL_UNITS.get(interval_unit, 60)
    interval_seconds = max(1, int(interval_value) * unit_seconds)

    wb = load_workbook_from_source(workbook_bytes, keep_vba=is_xlsm, data_only=False)
    inspection = inspect_worksheet(wb, sheet_name=sheet_name, header_row=header_row)

    if operation_mode == "fill_empty":
        if row_count is None:
            effective_count = inspection.data_row_count if inspection.data_row_count > 0 else 100
        elif inspection.data_row_count > 0:
            effective_count = max(inspection.data_row_count, row_count)
        else:
            effective_count = row_count
    else:
        effective_count = row_count if row_count is not None else (
            inspection.data_row_count if operation_mode == "replace" and inspection.data_row_count > 0 else 100
        )

    if effective_count <= 0:
        raise ValueError("Effective row count must be positive.")

    has_temporal_mapping = bool(timestamp_column or date_column or time_column)
    existing_ts_raw = _read_existing_temporal_raw(
        wb=wb,
        sheet_name=sheet_name,
        inspection=inspection,
        timestamp_column=timestamp_column,
        date_column=date_column,
        time_column=time_column,
    )

    last_existing_ts: Optional[datetime] = None
    if existing_ts_raw:
        for parsed in reversed(existing_ts_raw):
            if parsed is not None:
                last_existing_ts = parsed
                break

    base_start = start_timestamp or datetime(2026, 1, 1, 9, 0, 0)
    if operation_mode == "append":
        append_start = (
            last_existing_ts + timedelta(seconds=interval_seconds)
            if last_existing_ts is not None
            else base_start
        )
        resolved_ts = resolve_timestamps(
            existing_raw=None,
            count=effective_count,
            mode="generate",
            start=append_start,
            interval_seconds=interval_seconds,
        )
        write_timestamps = has_temporal_mapping
    elif (
        operation_mode == "fill_empty"
        and timestamp_mode == "existing"
        and effective_count > inspection.data_row_count
    ):
        existing_part = resolve_timestamps(
            existing_raw=existing_ts_raw,
            count=inspection.data_row_count,
            mode="existing",
            start=base_start,
            interval_seconds=interval_seconds,
        )
        extra_count = effective_count - inspection.data_row_count
        extra_start = (
            last_existing_ts + timedelta(seconds=interval_seconds)
            if last_existing_ts is not None
            else base_start
        )
        extra_part = resolve_timestamps(
            existing_raw=None,
            count=extra_count,
            mode="generate",
            start=extra_start,
            interval_seconds=interval_seconds,
        )
        resolved_ts = existing_part + extra_part
        write_timestamps = has_temporal_mapping
    else:
        resolved_ts = resolve_timestamps(
            existing_raw=existing_ts_raw,
            count=effective_count,
            mode=timestamp_mode,
            start=base_start,
            interval_seconds=interval_seconds,
        )
        write_timestamps = has_temporal_mapping and timestamp_mode in ("generate", "fill_missing")

    temp_configs = [c for c in sensor_configs if c.sensor_type == "temperature"]
    hum_configs = [c for c in sensor_configs if c.sensor_type == "humidity"]

    sensor_results: Dict[str, SensorGenerationResult] = {}
    config_by_name: Dict[str, SensorConfig] = {c.column_name: c for c in sensor_configs}
    temp_innovations: Dict[str, List[float]] = {}

    def _anchored_config(cfg: SensorConfig) -> SensorConfig:
        """If fill_empty has a valid first existing reading and no manual initial_value, anchor on it."""
        if cfg.initial_value is not None or operation_mode != "fill_empty" or inspection.data_row_count == 0:
            return cfg
        col_summary = get_column_by_name(inspection, cfg.column_name)
        if col_summary is None:
            return cfg
        vals = read_column_values(
            wb,
            sheet_name=sheet_name,
            header_row=inspection.header_row,
            col_index=col_summary.col_index,
            data_row_count=inspection.data_row_count,
        )
        for v in vals:
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                fv = float(v)
                if cfg.lower_bound <= fv <= cfg.upper_bound:
                    cloned = SensorConfig.from_dict(cfg.to_dict())
                    cloned.initial_value = fv
                    return cloned
                break
        return cfg

    def _generate_sensor_group(
        group_configs: Sequence[SensorConfig],
        seed_offset: int,
        is_humidity: bool,
        target_avg_diff: Optional[float],
    ) -> None:
        n_sensors = len(group_configs)
        use_distinct = ensure_distinct_column_stats and n_sensors > 1
        div_rng = np.random.default_rng((seed + seed_offset * 313) if seed is not None else None)

        if use_distinct:
            if target_avg_diff is not None and target_avg_diff >= 0:
                avg_var = sum(c.variation for c in group_configs) / n_sensors
                # Keep offsets inside safe interior margin so strict bounds have room to fluctuate
                max_safe_span = max(0.0, 2.0 * 0.42 * avg_var)
                effective_span = min(float(target_avg_diff), max_safe_span)
                spread_values = list(np.linspace(-effective_span / 2.0, effective_span / 2.0, n_sensors))
            else:
                spread_values = [
                    frac * group_configs[i].variation
                    for i, frac in enumerate(np.linspace(-0.32, 0.32, n_sensors))
                ]
            div_rng.shuffle(spread_values)
        else:
            spread_values = [0.0] * n_sensors

        used_mins: Set[float] = set()
        used_maxs: Set[float] = set()
        used_means_coarse: Set[float] = set()
        used_means_fine: Set[float] = set()

        for idx, cfg in enumerate(group_configs):
            base_seed = (seed + (seed_offset + idx) * 101) if seed is not None else int(div_rng.integers(0, 1_000_000))
            anchored = _anchored_config(cfg)
            min_valid, max_valid = compute_valid_rounded_bounds(
                anchored.lower_bound, anchored.upper_bound, anchored.decimals
            )

            paired_z = (
                temp_innovations.get(cfg.paired_temp_column)
                if is_humidity and cfg.paired_temp_column and cfg.correlation_mode != "independent"
                else None
            )

            base_offset = spread_values[idx] if use_distinct else 0.0
            best_res: Optional[SensorGenerationResult] = None
            max_attempts = 35 if use_distinct else 1

            for attempt in range(max_attempts):
                attempt_seed = (base_seed + attempt * 997) if (seed is not None or use_distinct) else None
                jitter_scale = 0.03 if (target_avg_diff is not None) else 0.10
                jitter = (
                    float(div_rng.uniform(-jitter_scale, jitter_scale) * anchored.variation)
                    if (use_distinct and attempt > 0)
                    else 0.0
                )
                offset = base_offset + jitter

                cand_cfg = SensorConfig.from_dict(anchored.to_dict())
                if use_distinct and cand_cfg.initial_value is None:
                    shifted_init = min(max(cand_cfg.target + offset, min_valid), max_valid)
                    cand_cfg.initial_value = round(shifted_init, cand_cfg.decimals)

                if is_humidity:
                    res = generate_humidity(
                        config=cand_cfg,
                        count=effective_count,
                        timestamps=resolved_ts,
                        seed=attempt_seed,
                        paired_temp_innovations=paired_z,
                        default_interval_seconds=float(interval_seconds),
                        target_offset=offset,
                    )
                else:
                    res = generate_temperature(
                        config=cand_cfg,
                        count=effective_count,
                        timestamps=resolved_ts,
                        seed=attempt_seed,
                        default_interval_seconds=float(interval_seconds),
                        target_offset=offset,
                    )

                best_res = res
                if not use_distinct or not res.values:
                    break

                obs_min = min(res.values)
                obs_max = max(res.values)
                mean_val = sum(res.values) / len(res.values)
                mean_coarse = round(mean_val, max(1, cand_cfg.decimals))
                mean_fine = round(mean_val, cand_cfg.decimals + 2)

                mean_collides = (
                    mean_coarse in used_means_coarse
                    if attempt < 18
                    else mean_fine in used_means_fine
                )
                if obs_min not in used_mins and obs_max not in used_maxs and not mean_collides:
                    break

            assert best_res is not None
            if use_distinct and best_res.values:
                _nudge_extremum_unique(
                    best_res.values,
                    is_min=True,
                    forbidden=used_mins,
                    min_valid=min_valid,
                    max_valid=max_valid,
                    decimals=anchored.decimals,
                    max_change=anchored.max_change,
                )
                _nudge_extremum_unique(
                    best_res.values,
                    is_min=False,
                    forbidden=used_maxs,
                    min_valid=min_valid,
                    max_valid=max_valid,
                    decimals=anchored.decimals,
                    max_change=anchored.max_change,
                )
                obs_min = min(best_res.values)
                obs_max = max(best_res.values)
                _nudge_mean_unique(
                    best_res.values,
                    used_means=used_means_fine,
                    mean_precision=anchored.decimals + 2,
                    min_valid=min_valid,
                    max_valid=max_valid,
                    decimals=anchored.decimals,
                    max_change=anchored.max_change,
                    obs_min=obs_min,
                    obs_max=obs_max,
                )

                mean_val = sum(best_res.values) / len(best_res.values)
                used_mins.add(min(best_res.values))
                used_maxs.add(max(best_res.values))
                used_means_coarse.add(round(mean_val, max(1, anchored.decimals)))
                used_means_fine.add(round(mean_val, anchored.decimals + 2))

            sensor_results[cfg.column_name] = best_res
            if not is_humidity:
                temp_innovations[cfg.column_name] = best_res.innovations

    _generate_sensor_group(temp_configs, seed_offset=0, is_humidity=False, target_avg_diff=temp_avg_diff)
    _generate_sensor_group(hum_configs, seed_offset=len(temp_configs), is_humidity=True, target_avg_diff=hum_avg_diff)

    generated_values = {name: res.values for name, res in sensor_results.items()}

    export_outcome = export_generated_to_workbook(
        original_bytes=workbook_bytes,
        sheet_name=sheet_name,
        inspection=inspection,
        operation_mode=operation_mode,
        sensor_configs=config_by_name,
        generated_values=generated_values,
        timestamp_column=timestamp_column,
        date_column=date_column,
        time_column=time_column,
        generated_timestamps=resolved_ts,
        write_timestamps=write_timestamps,
        date_format=date_format,
        time_format=time_format,
        is_xlsm=is_xlsm,
    )

    return PipelineResult(
        sheet_name=sheet_name,
        inspection=inspection,
        timestamps=resolved_ts,
        sensor_results=sensor_results,
        export_outcome=export_outcome,
    )
