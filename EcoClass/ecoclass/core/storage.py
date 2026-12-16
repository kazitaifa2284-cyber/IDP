"""SQLite telemetry & event persistence layer for EcoClass: Smart Energy Saver."""

import csv
import io
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Dict, List

from ecoclass.config import DB_PATH
from ecoclass.models import SystemSnapshot


class EcoClassStorage:
    """Thread-safe SQLite logger for sensor telemetry, energy history, and discrete events."""

    def __init__(self, db_path: str = DB_PATH) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        if db_path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    occupied INTEGER NOT NULL,
                    is_daylight INTEGER NOT NULL,
                    temperature_c REAL NOT NULL,
                    humidity_pct REAL NOT NULL,
                    mq135_adc_voltage REAL NOT NULL,
                    mq135_sensor_voltage REAL NOT NULL,
                    air_quality_ppm REAL NOT NULL,
                    air_quality_status TEXT NOT NULL,
                    light_on INTEGER NOT NULL,
                    fan_pwm_pct INTEGER NOT NULL,
                    exhaust_on INTEGER NOT NULL,
                    emergency_active INTEGER NOT NULL,
                    current_watts REAL NOT NULL,
                    saved_watts REAL NOT NULL,
                    total_saved_wh REAL NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    level TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    message TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    def log_telemetry(self, snap: SystemSnapshot) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO telemetry (
                    timestamp, mode, occupied, is_daylight,
                    temperature_c, humidity_pct,
                    mq135_adc_voltage, mq135_sensor_voltage,
                    air_quality_ppm, air_quality_status,
                    light_on, fan_pwm_pct, exhaust_on, emergency_active,
                    current_watts, saved_watts, total_saved_wh
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snap.timestamp,
                    snap.mode,
                    int(snap.occupied),
                    int(snap.sensors.is_daylight),
                    snap.sensors.temperature_c,
                    snap.sensors.humidity_pct,
                    snap.sensors.mq135_adc_voltage,
                    snap.sensors.mq135_sensor_voltage,
                    snap.sensors.air_quality_ppm,
                    snap.sensors.air_quality_status,
                    int(snap.actuators.light_on),
                    int(snap.actuators.fan_pwm_pct),
                    int(snap.actuators.exhaust_on),
                    int(snap.emergency_active),
                    snap.energy.current_watts,
                    snap.energy.saved_watts,
                    snap.energy.total_saved_wh,
                ),
            )
            self._conn.commit()

    def log_event(self, event_type: str, message: str, level: str = "INFO") -> None:
        ts = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                "INSERT INTO events (timestamp, level, event_type, message) VALUES (?, ?, ?, ?)",
                (ts, level.upper(), event_type, message),
            )
            self._conn.commit()

    def get_recent_telemetry(self, limit: int = 60) -> List[Dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM telemetry ORDER BY id DESC LIMIT ?",
                (max(1, min(1000, int(limit))),),
            ).fetchall()
        # Return chronological order for charting
        return [dict(r) for r in reversed(rows)]

    def get_recent_events(self, limit: int = 50) -> List[Dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?",
                (max(1, min(500, int(limit))),),
            ).fetchall()
        return [dict(r) for r in rows]

    def export_telemetry_csv(self, limit: int = 2000) -> str:
        """Export recent telemetry rows as CSV text for BAUET IDP report charts."""
        rows = self.get_recent_telemetry(limit=limit)
        buf = io.StringIO()
        fieldnames = [
            "id", "timestamp", "mode", "occupied", "is_daylight",
            "temperature_c", "humidity_pct",
            "mq135_adc_voltage", "mq135_sensor_voltage",
            "air_quality_ppm", "air_quality_status",
            "light_on", "fan_pwm_pct", "exhaust_on", "emergency_active",
            "current_watts", "saved_watts", "total_saved_wh",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
        return buf.getvalue()

    def clear_logs(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM telemetry")
            self._conn.execute("DELETE FROM events")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
