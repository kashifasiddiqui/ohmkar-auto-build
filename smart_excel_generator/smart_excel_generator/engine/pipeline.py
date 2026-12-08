"""End-to-end multi-sensor generation and workbook export pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence

from config.settings import DEFAULT_INTERVAL_UNITS, SensorConfig
from engine.humidity_generator import generate_humidity
from engine.temperature_generator import SensorGenerationResult, generate_temperature
from engine.timestamp_handler import parse_timestamp_value, resolve_timestamps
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


def run_workbook_generation(
    workbook_bytes: bytes,
    sheet_name: str,
    header_row: Optional[int],
    operation_mode: str,
    sensor_configs: Sequence[SensorConfig],
    row_count: int = 100,
    timestamp_column: Optional[str] = None,
    timestamp_mode: str = "existing",
    start_timestamp: Optional[datetime] = None,
    interval_value: int = 5,
    interval_unit: str = "minutes",
    seed: Optional[int] = None,
    is_xlsm: bool = False,
) -> PipelineResult:
    """
    Execute the complete generation workflow for a single Excel workbook:
      1. Inspect target sheet
      2. Resolve timestamps (existing, fill_missing, generate, or append continuation)
      3. Generate temperature sensors first, then correlated/independent humidity sensors
      4. Write modified cells back into a copy of the workbook and validate round-trip
    """
    if not sensor_configs:
        raise ValueError("At least one sensor configuration is required.")

    unit_seconds = DEFAULT_INTERVAL_UNITS.get(interval_unit, 60)
    interval_seconds = max(1, int(interval_value) * unit_seconds)

    wb = load_workbook_from_source(workbook_bytes, keep_vba=is_xlsm, data_only=False)
    inspection = inspect_worksheet(wb, sheet_name=sheet_name, header_row=header_row)

    if operation_mode == "fill_empty":
        effective_count = inspection.data_row_count if inspection.data_row_count > 0 else row_count
    else:
        effective_count = row_count

    if effective_count <= 0:
        raise ValueError("Effective row count must be positive.")

    # Resolve timestamps
    existing_ts_raw: Optional[List[object]] = None
    last_existing_ts: Optional[datetime] = None
    if timestamp_column:
        ts_col = get_column_by_name(inspection, timestamp_column)
        if ts_col is not None and inspection.data_row_count > 0:
            existing_ts_raw = read_column_values(
                wb,
                sheet_name=sheet_name,
                header_row=inspection.header_row,
                col_index=ts_col.col_index,
                data_row_count=inspection.data_row_count,
            )
            for raw in reversed(existing_ts_raw):
                parsed = parse_timestamp_value(raw)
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
        write_timestamps = timestamp_column is not None
    else:
        resolved_ts = resolve_timestamps(
            existing_raw=existing_ts_raw,
            count=effective_count,
            mode=timestamp_mode,
            start=base_start,
            interval_seconds=interval_seconds,
        )
        write_timestamps = timestamp_column is not None and timestamp_mode in ("generate", "fill_missing")

    # Separate temperature and humidity sensors so temperature innovations feed correlated humidity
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

    for idx, cfg in enumerate(temp_configs):
        sensor_seed = (seed + idx * 101) if seed is not None else None
        anchored = _anchored_config(cfg)
        res = generate_temperature(
            config=anchored,
            count=effective_count,
            timestamps=resolved_ts,
            seed=sensor_seed,
            default_interval_seconds=float(interval_seconds),
        )
        sensor_results[cfg.column_name] = res
        temp_innovations[cfg.column_name] = res.innovations

    offset = len(temp_configs)
    for idx, cfg in enumerate(hum_configs):
        sensor_seed = (seed + (offset + idx) * 101) if seed is not None else None
        anchored = _anchored_config(cfg)
        paired_z = (
            temp_innovations.get(cfg.paired_temp_column)
            if cfg.paired_temp_column and cfg.correlation_mode != "independent"
            else None
        )
        res = generate_humidity(
            config=anchored,
            count=effective_count,
            timestamps=resolved_ts,
            seed=sensor_seed,
            paired_temp_innovations=paired_z,
            default_interval_seconds=float(interval_seconds),
        )
        sensor_results[cfg.column_name] = res

    generated_values = {name: res.values for name, res in sensor_results.items()}

    export_outcome = export_generated_to_workbook(
        original_bytes=workbook_bytes,
        sheet_name=sheet_name,
        inspection=inspection,
        operation_mode=operation_mode,
        sensor_configs=config_by_name,
        generated_values=generated_values,
        timestamp_column=timestamp_column,
        generated_timestamps=resolved_ts,
        write_timestamps=write_timestamps,
        is_xlsm=is_xlsm,
    )

    return PipelineResult(
        sheet_name=sheet_name,
        inspection=inspection,
        timestamps=resolved_ts,
        sensor_results=sensor_results,
        export_outcome=export_outcome,
    )
