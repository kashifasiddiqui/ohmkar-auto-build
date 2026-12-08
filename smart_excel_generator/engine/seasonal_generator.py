"""Seasonal and daily time-of-day target profile generation."""

from __future__ import annotations

import math
from datetime import datetime
from typing import List, Optional, Sequence

from config.settings import SEASON_OPTIONS


def compute_effective_targets(
    base_target: float,
    variation: float,
    count: int,
    sensor_type: str,
    timestamps: Optional[Sequence[Optional[datetime]]] = None,
    season: str = "none",
    use_daily_pattern: bool = False,
    daily_amplitude_ratio: float = 0.25,
    seasonal_strength: float = 1.0,
    target_offset: float = 0.0,
) -> List[float]:
    """
    Build per-step effective targets following the hierarchy:
      1. Base target value (+ optional per-sensor target_offset)
      2. Optional daily temperature/humidity pattern (diurnal cycle)
      3. Optional seasonal adjustment (spring, summer, monsoon, winter)
    Always keeps the effective target strictly inside a safe interior margin of [lower, upper]
    so fluctuations retain room to move without hugging boundaries.
    """
    season_norm = season.lower()
    if season_norm not in SEASON_OPTIONS:
        raise ValueError(f"Unsupported season: {season}")

    if count <= 0:
        return []

    lower = base_target - variation
    upper = base_target + variation
    # Leave at least 15% of variation as headroom for natural stochastic motion
    safe_margin = variation * 0.15
    safe_lower = lower + safe_margin
    safe_upper = upper - safe_margin

    targets: List[float] = []
    for idx in range(count):
        ts = timestamps[idx] if timestamps is not None and idx < len(timestamps) else None
        progress = idx / max(count - 1, 1)

        daily_offset = 0.0
        if use_daily_pattern:
            if ts is not None:
                hour_float = ts.hour + ts.minute / 60.0 + ts.second / 3600.0
            else:
                # Fallback 24-hour cycle across sequence when no timestamp exists
                hour_float = (idx % 24)
            # Peak warmth around 14:30, coolest around 02:30
            phase = 2.0 * math.pi * (hour_float - 8.5) / 24.0
            diurnal_wave = math.sin(phase)
            if sensor_type == "humidity":
                # Relative humidity typically peaks at night/early morning and dips mid-afternoon
                diurnal_wave = -diurnal_wave
            daily_offset = diurnal_wave * (variation * daily_amplitude_ratio)

        seasonal_offset = _season_offset(
            season=season_norm,
            sensor_type=sensor_type,
            variation=variation,
            progress=progress,
            strength=seasonal_strength,
        )

        eff = base_target + target_offset + daily_offset + seasonal_offset
        eff = min(max(eff, safe_lower), safe_upper)
        targets.append(eff)

    return targets


def _season_offset(
    season: str,
    sensor_type: str,
    variation: float,
    progress: float,
    strength: float,
) -> float:
    """Return seasonal bias/trend offset in sensor units."""
    if season == "none":
        return 0.0

    s = max(0.0, min(strength, 1.5))

    if sensor_type == "temperature":
        if season == "spring":
            # Gradually warming over the sequence
            return (-0.15 + 0.45 * progress) * variation * s
        if season == "summer":
            return 0.35 * variation * s
        if season == "monsoon":
            # Mild cooling with gentle wave variability
            return (-0.10 + 0.15 * math.sin(2.0 * math.pi * progress)) * variation * s
        if season == "winter":
            return -0.35 * variation * s
    else:
        # Humidity seasonal behavior
        if season == "spring":
            return 0.12 * math.sin(2.0 * math.pi * progress) * variation * s
        if season == "summer":
            return -0.20 * variation * s
        if season == "monsoon":
            # Often higher moisture
            return 0.35 * variation * s
        if season == "winter":
            return -0.10 * variation * s

    return 0.0
