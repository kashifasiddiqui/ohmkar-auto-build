"""Temperature generation module with strict range, seasonal, and timestamp support."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Sequence

from config.settings import CORRELATION_PRESETS, SensorConfig
from engine.random_generator import generate_smooth_series
from engine.seasonal_generator import compute_effective_targets
from engine.timestamp_handler import compute_dt_ratios


@dataclass
class SensorGenerationResult:
    """Generated readings together with innovation vector and effective target trace."""

    column_name: str
    sensor_type: str
    values: List[float]
    innovations: List[float]
    effective_targets: List[float]
    lower_bound: float
    upper_bound: float


def run_sensor_generation(
    config: SensorConfig,
    count: int,
    timestamps: Optional[Sequence[Optional[datetime]]] = None,
    seed: Optional[int] = None,
    external_z: Optional[Sequence[float]] = None,
    default_interval_seconds: Optional[float] = None,
    target_offset: float = 0.0,
) -> SensorGenerationResult:
    """Shared generation pipeline for temperature and humidity sensors."""
    if config.sensor_type not in ("temperature", "humidity"):
        raise ValueError(f"Unsupported sensor_type: {config.sensor_type}")

    effective_targets = compute_effective_targets(
        base_target=config.target,
        variation=config.variation,
        count=count,
        sensor_type=config.sensor_type,
        timestamps=timestamps,
        season=config.season,
        use_daily_pattern=config.use_daily_pattern,
        daily_amplitude_ratio=config.daily_amplitude_ratio,
        seasonal_strength=config.seasonal_strength,
        target_offset=target_offset,
    )

    dt_ratios = (
        compute_dt_ratios(timestamps, default_interval_seconds=default_interval_seconds)
        if timestamps is not None
        else None
    )

    corr_value = 0.0
    if config.sensor_type == "humidity" and external_z is not None:
        if config.correlation_mode not in CORRELATION_PRESETS:
            raise ValueError(f"Unsupported correlation mode: {config.correlation_mode}")
        corr_value = CORRELATION_PRESETS[config.correlation_mode]

    values, innovations = generate_smooth_series(
        target=config.target,
        variation=config.variation,
        count=count,
        smoothness=config.smoothness,
        initial_value=config.initial_value,
        max_change=config.max_change,
        seed=seed,
        decimals=config.decimals,
        alpha=config.alpha,
        noise_ratio=config.noise_ratio,
        target_series=effective_targets if count > 0 else None,
        dt_ratios=dt_ratios,
        external_z=external_z,
        correlation=corr_value,
    )

    return SensorGenerationResult(
        column_name=config.column_name,
        sensor_type=config.sensor_type,
        values=values,
        innovations=innovations,
        effective_targets=effective_targets,
        lower_bound=config.lower_bound,
        upper_bound=config.upper_bound,
    )


def generate_temperature(
    config: SensorConfig,
    count: int,
    timestamps: Optional[Sequence[Optional[datetime]]] = None,
    seed: Optional[int] = None,
    default_interval_seconds: Optional[float] = None,
    target_offset: float = 0.0,
) -> SensorGenerationResult:
    """Generate realistic bounded temperature readings for a configured sensor."""
    if config.sensor_type != "temperature":
        raise ValueError("SensorConfig must have sensor_type='temperature'.")
    return run_sensor_generation(
        config=config,
        count=count,
        timestamps=timestamps,
        seed=seed,
        default_interval_seconds=default_interval_seconds,
        target_offset=target_offset,
    )
