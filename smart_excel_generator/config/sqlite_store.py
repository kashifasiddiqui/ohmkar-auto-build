"""SQLite persistence for session settings, default sensor presets, and profiles."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config.settings import GenerationProfile, SensorConfig, default_sensor_config


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SQLiteSettingsStore:
    """Persistent SQLite store surviving browser reloads and server restarts."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path, timeout=10.0)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_state (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS default_presets (
                    sensor_type TEXT PRIMARY KEY,
                    config_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS profiles (
                    name TEXT PRIMARY KEY,
                    profile_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    # ------------------------------------------------------------------
    # Default Temperature / Humidity Presets
    # ------------------------------------------------------------------
    def save_default_preset(self, preset: SensorConfig) -> None:
        if preset.sensor_type not in ("temperature", "humidity"):
            raise ValueError(f"Unsupported sensor_type: {preset.sensor_type}")
        payload = json.dumps(preset.to_dict())
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO default_presets (sensor_type, config_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(sensor_type) DO UPDATE SET
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (preset.sensor_type, payload, now),
            )
            conn.commit()

    def load_default_preset(self, sensor_type: str) -> SensorConfig:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT config_json FROM default_presets WHERE sensor_type = ?",
                (sensor_type,),
            ).fetchone()
        if row is not None:
            return SensorConfig.from_dict(json.loads(row[0]))
        return default_sensor_config(f"__default_{sensor_type}__", sensor_type)

    # ------------------------------------------------------------------
    # Generic Key-Value JSON State (Session & Door Study persistence)
    # ------------------------------------------------------------------
    def save_kv(self, key: str, state_payload: Dict[str, Any]) -> None:
        raw = json.dumps(state_payload)
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_state (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (key, raw, now),
            )
            conn.commit()

    def load_kv(self, key: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value_json FROM app_state WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row[0])

    # ------------------------------------------------------------------
    # Last Session Settings (auto-saved across sessions)
    # ------------------------------------------------------------------
    def save_session_state(self, state_payload: Dict[str, Any]) -> None:
        self.save_kv("last_session_settings", state_payload)

    def load_session_state(self) -> Optional[Dict[str, Any]]:
        return self.load_kv("last_session_settings")

    def clear_session_state(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM app_state WHERE key = ?", ("last_session_settings",))
            conn.commit()

    # ------------------------------------------------------------------
    # Named Profiles
    # ------------------------------------------------------------------
    def save_profile(self, profile: GenerationProfile) -> None:
        name = profile.name.strip()
        if not name:
            raise ValueError("Profile name cannot be empty.")
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO profiles (name, profile_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    profile_json = excluded.profile_json,
                    updated_at = excluded.updated_at
                """,
                (name, profile.to_json(), now),
            )
            conn.commit()

    def load_profile(self, name: str) -> Optional[GenerationProfile]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT profile_json FROM profiles WHERE name = ?",
                (name,),
            ).fetchone()
        if row is None:
            return None
        return GenerationProfile.from_json(row[0])

    def list_profiles(self) -> List[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT name FROM profiles ORDER BY updated_at DESC").fetchall()
        return [r[0] for r in rows]

    def delete_profile(self, name: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM profiles WHERE name = ?", (name,))
            conn.commit()
