"""Application configuration, defaults, and profile persistence."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


SMOOTHNESS_PRESETS: Dict[str, Dict[str, float]] = {
    "smooth": {"alpha": 0.12, "noise_ratio": 0.025, "min_ratio": 0.02, "max_ratio": 0.04},
    "natural": {"alpha": 0.10, "noise_ratio": 0.045, "min_ratio": 0.04, "max_ratio": 0.07},
    "dynamic": {"alpha": 0.08, "noise_ratio": 0.075, "min_ratio": 0.07, "max_ratio": 0.12},
}

CORRELATION_PRESETS: Dict[str, float] = {
    "independent": 0.0,
    "mild": -0.35,
    "strong": -0.75,
}

SEASON_OPTIONS: List[str] = ["none", "spring", "summer", "monsoon", "winter"]

OPERATION_MODES: List[str] = ["fill_empty", "replace", "append"]

DEFAULT_INTERVAL_UNITS: Dict[str, int] = {
    "seconds": 1,
    "minutes": 60,
    "hours": 3600,
    "days": 86400,
}


@dataclass
class SensorConfig:
    """Configuration for a single temperature or humidity sensor column."""

    column_name: str
    sensor_type: str  # "temperature" or "humidity"
    target: float
    variation: float
    decimals: int = 1
    smoothness: str = "natural"
    alpha: Optional[float] = None
    noise_ratio: Optional[float] = None
    max_change: Optional[float] = None
    initial_value: Optional[float] = None
    paired_temp_column: Optional[str] = None
    correlation_mode: str = "independent"  # "independent", "mild", "strong"
    season: str = "none"
    use_daily_pattern: bool = False
    daily_amplitude_ratio: float = 0.25
    seasonal_strength: float = 1.0

    @property
    def lower_bound(self) -> float:
        return self.target - self.variation

    @property
    def upper_bound(self) -> float:
        return self.target + self.variation

    def resolved_alpha(self) -> float:
        if self.alpha is not None:
            return self.alpha
        return SMOOTHNESS_PRESETS[self.smoothness]["alpha"]

    def resolved_noise_ratio(self) -> float:
        if self.noise_ratio is not None:
            return self.noise_ratio
        return SMOOTHNESS_PRESETS[self.smoothness]["noise_ratio"]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SensorConfig":
        return cls(**data)


@dataclass
class GenerationProfile:
    """Serializable generation configuration profile."""

    name: str
    operation_mode: str = "fill_empty"
    row_count: int = 1000
    seed: Optional[int] = 42
    timestamp_mode: str = "existing"  # "existing", "generate", "fill_missing"
    interval_value: int = 5
    interval_unit: str = "minutes"
    start_timestamp: str = "2026-01-01 09:00:00"
    date_format: str = "dd/mm/yyyy"
    time_format: str = "hh:mm"
    ensure_distinct_column_stats: bool = True
    sensors: List[SensorConfig] = field(default_factory=list)

    def to_json(self) -> str:
        payload = asdict(self)
        return json.dumps(payload, indent=2)

    @classmethod
    def from_json(cls, raw: str) -> "GenerationProfile":
        payload = json.loads(raw)
        sensors = [SensorConfig.from_dict(item) for item in payload.pop("sensors", [])]
        return cls(sensors=sensors, **payload)

    def save(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in self.name).strip("_")
        if not safe_name:
            safe_name = "profile"
        path = directory / f"{safe_name}.json"
        path.write_text(self.to_json(), encoding="utf-8")
        return path


def default_sensor_config(column_name: str, sensor_type: str) -> SensorConfig:
    """Create sensible defaults for temperature or humidity sensors."""
    if sensor_type == "temperature":
        return SensorConfig(
            column_name=column_name,
            sensor_type="temperature",
            target=25.0,
            variation=2.0,
            decimals=1,
            smoothness="natural",
            max_change=0.4,
        )
    return SensorConfig(
        column_name=column_name,
        sensor_type="humidity",
        target=65.0,
        variation=5.0,
        decimals=1,
        smoothness="natural",
        max_change=1.2,
    )
