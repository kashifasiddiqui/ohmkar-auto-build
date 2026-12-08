"""Humidity generation module with optional environmental correlation."""

from __future__ import annotations

from datetime import datetime
from typing import Optional, Sequence

from config.settings import SensorConfig
from engine.temperature_generator import SensorGenerationResult, run_sensor_generation


def generate_humidity(
    config: SensorConfig,
    count: int,
    timestamps: Optional[Sequence[Optional[datetime]]] = None,
    seed: Optional[int] = None,
    paired_temp_innovations: Optional[Sequence[float]] = None,
    default_interval_seconds: Optional[float] = None,
    target_offset: float = 0.0,
) -> SensorGenerationResult:
    """Generate realistic bounded humidity readings with optional temperature correlation."""
    if config.sensor_type != "humidity":
        raise ValueError("SensorConfig must have sensor_type='humidity'.")
    return run_sensor_generation(
        config=config,
        count=count,
        timestamps=timestamps,
        seed=seed,
        external_z=paired_temp_innovations,
        default_interval_seconds=default_interval_seconds,
        target_offset=target_offset,
    )
