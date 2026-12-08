"""SQLite persistence tests for session settings, default presets, and profiles."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import GenerationProfile, SensorConfig
from config.sqlite_store import SQLiteSettingsStore


def test_sqlite_persists_session_settings_across_instances(tmp_path: Path) -> None:
    db_file = tmp_path / "settings.db"
    store1 = SQLiteSettingsStore(db_file)

    payload = {
        "sensor_configs": {
            "Temp_1": SensorConfig("Temp_1", "temperature", target=22.5, variation=1.5, decimals=1).to_dict(),
            "Hum_1": SensorConfig("Hum_1", "humidity", target=58.0, variation=4.0, decimals=1).to_dict(),
        },
        "generation_settings": {
            "operation_mode": "replace",
            "row_count": 500,
            "seed": 99,
        },
    }
    store1.save_session_state(payload)

    # Simulate a brand-new session opening a fresh store instance
    store2 = SQLiteSettingsStore(db_file)
    loaded = store2.load_session_state()
    assert loaded is not None
    assert loaded["sensor_configs"]["Temp_1"]["target"] == 22.5
    assert loaded["sensor_configs"]["Hum_1"]["target"] == 58.0
    assert loaded["generation_settings"]["row_count"] == 500


def test_sqlite_persists_separate_default_temperature_and_humidity_presets(tmp_path: Path) -> None:
    db_file = tmp_path / "settings.db"
    store1 = SQLiteSettingsStore(db_file)

    t_preset = SensorConfig("__default_temperature__", "temperature", target=21.0, variation=1.0, decimals=1)
    h_preset = SensorConfig("__default_humidity__", "humidity", target=55.0, variation=3.5, decimals=1, correlation_mode="mild")
    store1.save_default_preset(t_preset)
    store1.save_default_preset(h_preset)

    store2 = SQLiteSettingsStore(db_file)
    loaded_t = store2.load_default_preset("temperature")
    loaded_h = store2.load_default_preset("humidity")

    assert loaded_t.target == 21.0
    assert loaded_t.variation == 1.0
    assert loaded_h.target == 55.0
    assert loaded_h.correlation_mode == "mild"


def test_sqlite_profile_save_load_delete(tmp_path: Path) -> None:
    db_file = tmp_path / "settings.db"
    store = SQLiteSettingsStore(db_file)

    prof = GenerationProfile(
        name="Cleanroom 24C",
        operation_mode="append",
        row_count=250,
        seed=12,
        sensors=[SensorConfig("Temp_1", "temperature", target=24.0, variation=1.0)],
    )
    store.save_profile(prof)
    assert "Cleanroom 24C" in store.list_profiles()

    loaded = store.load_profile("Cleanroom 24C")
    assert loaded is not None
    assert loaded.row_count == 250
    assert loaded.sensors[0].target == 24.0

    store.delete_profile("Cleanroom 24C")
    assert "Cleanroom 24C" not in store.list_profiles()
