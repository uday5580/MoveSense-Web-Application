"""SQLite persistence, mobile-style pedometer processing, GPS tracking, and analytics."""

from __future__ import annotations

import json
import math
import os
import sqlite3
import time
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Iterator

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field


DATA_DIR = Path(os.environ.get("MOVESENSE_DATA_DIR", Path(__file__).resolve().parent / "data"))
DATABASE_PATH = DATA_DIR / "movesense.sqlite3"


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _ensure_column(
    connection: sqlite3.Connection,
    table: str,
    column: str,
    definition: str,
) -> None:
    existing = {
        row["name"]
        for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
    }
    if column not in existing:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def initialize_database() -> None:
    with _connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                activity TEXT NOT NULL,
                seconds INTEGER NOT NULL,
                steps INTEGER NOT NULL,
                distance REAL NOT NULL,
                source TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS profile (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                name TEXT NOT NULL,
                step_length_cm REAL NOT NULL
            );
            INSERT OR IGNORE INTO profile (id, name, step_length_cm)
            VALUES (1, 'User', 70);
            """
        )
        _ensure_column(connection, "sessions", "active_seconds", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(connection, "sessions", "avg_pace_sec", "REAL NOT NULL DEFAULT 0")
        _ensure_column(connection, "sessions", "avg_cadence", "REAL NOT NULL DEFAULT 0")
        _ensure_column(connection, "sessions", "calories", "REAL NOT NULL DEFAULT 0")
        _ensure_column(connection, "sessions", "route_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(connection, "sessions", "distance_source", "TEXT NOT NULL DEFAULT 'stride'")
        _ensure_column(connection, "profile", "height_cm", "REAL NOT NULL DEFAULT 170")
        _ensure_column(connection, "profile", "weight_kg", "REAL NOT NULL DEFAULT 70")


def get_profile() -> dict[str, Any]:
    with _connect() as connection:
        row = connection.execute(
            "SELECT name, step_length_cm, height_cm, weight_kg FROM profile WHERE id = 1"
        ).fetchone()
    if row is None:
        raise RuntimeError("MoveSense profile is missing from the database.")
    return dict(row)


def update_profile(
    name: str,
    step_length_cm: float | None = None,
    *,
    height_cm: float | None = None,
    weight_kg: float | None = None,
) -> None:
    normalized_name = name.strip() or "User"
    if len(normalized_name) > 30:
        raise ValueError("Display name must be 30 characters or fewer.")

    current = get_profile()
    new_height = float(current["height_cm"]) if height_cm is None else float(height_cm)
    new_weight = float(current["weight_kg"]) if weight_kg is None else float(weight_kg)
    if not 100 <= new_height <= 230:
        raise ValueError("Height must be between 100 and 230 cm.")
    if not 30 <= new_weight <= 250:
        raise ValueError("Weight must be between 30 and 250 kg.")

    if step_length_cm is not None:
        new_step_cm = float(step_length_cm)
        if not 30 <= new_step_cm <= 120:
            raise ValueError("Average step length must be between 30 and 120 cm.")
    else:
        new_step_cm = round(new_height * 0.415, 1)

    with _connect() as connection:
        connection.execute(
            """
            UPDATE profile
            SET name = ?, step_length_cm = ?, height_cm = ?, weight_kg = ?
            WHERE id = 1
            """,
            (normalized_name, new_step_cm, new_height, new_weight),
        )


def _decode_route(raw_route: str | None) -> list[dict[str, Any]]:
    if not raw_route:
        return []
    try:
        parsed = json.loads(raw_route)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    points: list[dict[str, Any]] = []
    for item in parsed:
        if isinstance(item, dict) and "lat" in item and "lon" in item:
            points.append(item)
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            points.append({"lat": float(item[0]), "lon": float(item[1])})
    return points


def list_sessions(limit: int = 500) -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, date, activity, seconds, steps, distance, source,
                   active_seconds, avg_pace_sec, avg_cadence, calories,
                   route_json, distance_source
            FROM sessions
            ORDER BY date DESC, id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["route"] = _decode_route(item.get("route_json"))
        result.append(item)
    return result


def save_session(session: dict[str, Any]) -> int:
    route_json = json.dumps(session.get("route", []))
    with _connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO sessions (
                date, activity, seconds, steps, distance, source,
                active_seconds, avg_pace_sec, avg_cadence, calories,
                route_json, distance_source
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session["date"],
                session["activity"],
                int(session["seconds"]),
                int(session["steps"]),
                float(session["distance"]),
                session["source"],
                int(session.get("active_seconds", 0)),
                float(session.get("avg_pace_sec", 0.0)),
                float(session.get("avg_cadence", 0.0)),
                float(session.get("calories", 0.0)),
                route_json,
                session.get("distance_source", "stride"),
            ),
        )
        return int(cursor.lastrowid or 0)


def clear_sessions() -> None:
    with _connect() as connection:
        connection.execute("DELETE FROM sessions")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers between two WGS84 coordinates."""
    radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2
    return radius_km * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def format_pace(pace_seconds: float | int | None) -> str:
    """Format seconds per kilometer into 'M:SS min/km'."""
    if not pace_seconds or pace_seconds <= 0:
        return "—"
    rounded = int(round(pace_seconds))
    if rounded <= 0:
        return "—"
    if rounded > 5999:
        return ">99:59 min/km"
    return f"{rounded // 60}:{rounded % 60:02d} min/km"


def compute_pace_seconds(seconds: float, distance_km: float) -> int:
    """Return pace in seconds/km when measurable movement occurred."""
    if distance_km < 0.0005 or seconds <= 0:
        return 0
    return max(1, round(seconds / distance_km))


def compute_speed_kmh(seconds: float, distance_km: float) -> float:
    """Return average speed in km/h when measurable movement occurred."""
    if distance_km < 0.0005 or seconds <= 0:
        return 0.0
    return distance_km / (seconds / 3600.0)


def compute_stride_meters(height_cm: float, cadence_spm: float, amplitude: float) -> float:
    """Biomechanical stride estimate from height, cadence, and acceleration amplitude."""
    height_m = max(1.0, min(2.3, height_cm / 100.0))
    if cadence_spm >= 145:
        base = 0.63 * height_m
    elif cadence_spm >= 115:
        base = 0.46 * height_m
    else:
        base = 0.415 * height_m
    amp_scale = (max(amplitude, 0.4) / 1.8) ** 0.25
    amp_scale = max(0.85, min(1.22, amp_scale))
    return max(0.45, min(1.45, base * amp_scale))


def summarize_sessions(live_snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compute dashboard and mobility analytics across stored sessions and optional live run."""
    sessions = list_sessions()
    steps = sum(int(s["steps"]) for s in sessions)
    seconds = sum(int(s["seconds"]) for s in sessions)
    distance = sum(float(s["distance"]) for s in sessions)
    calories = sum(float(s.get("calories") or 0.0) for s in sessions)
    count = len(sessions)

    moving_seconds = 0
    moving_distance = 0.0
    walking_count = 0
    running_count = 0
    walking_seconds = 0
    walking_distance = 0.0
    running_seconds = 0
    running_distance = 0.0
    cadences: list[float] = []
    peak_cadence = 0.0
    gps_sessions = 0

    for s in sessions:
        s_dist = float(s["distance"])
        s_sec = int(s["seconds"])
        s_active = int(s.get("active_seconds") or 0)
        eff_sec = s_active if s_active > 0 else s_sec
        s_steps = int(s["steps"])
        s_cad = float(s.get("avg_cadence") or 0.0)
        if s_cad <= 0 and s_steps > 0 and eff_sec > 0:
            s_cad = round(s_steps / (eff_sec / 60.0), 1)
        if s_cad > 0:
            cadences.append(s_cad)
            peak_cadence = max(peak_cadence, s_cad)
        if s.get("route"):
            gps_sessions += 1

        if s_dist >= 0.0005 and eff_sec > 0:
            moving_seconds += eff_sec
            moving_distance += s_dist

        if s["activity"] == "Walking":
            walking_count += 1
            if s_dist >= 0.0005 and eff_sec > 0:
                walking_seconds += eff_sec
                walking_distance += s_dist
        elif s["activity"] == "Running":
            running_count += 1
            if s_dist >= 0.0005 and eff_sec > 0:
                running_seconds += eff_sec
                running_distance += s_dist

    if live_snapshot and live_snapshot.get("active"):
        live_steps = int(live_snapshot.get("steps", 0))
        live_sec = int(live_snapshot.get("seconds", 0))
        live_active = int(live_snapshot.get("active_seconds", 0)) or live_sec
        live_dist = float(live_snapshot.get("distance", 0.0))
        live_cad = float(live_snapshot.get("cadence", 0.0))
        steps += live_steps
        seconds += live_sec
        distance += live_dist
        calories += float(live_snapshot.get("calories", 0.0))
        count += 1
        if live_dist >= 0.0005 and live_active > 0:
            moving_seconds += live_active
            moving_distance += live_dist
        if live_cad > 0:
            cadences.append(live_cad)
            peak_cadence = max(peak_cadence, live_cad)
        if live_snapshot.get("activity") == "Walking":
            walking_count += 1
        elif live_snapshot.get("activity") == "Running":
            running_count += 1

    avg_pace_sec = compute_pace_seconds(moving_seconds, moving_distance)
    walking_pace_sec = compute_pace_seconds(walking_seconds, walking_distance)
    running_pace_sec = compute_pace_seconds(running_seconds, running_distance)
    avg_speed_kmh = round(compute_speed_kmh(moving_seconds, moving_distance), 2)
    avg_cadence = round(sum(cadences) / len(cadences), 1) if cadences else 0.0
    avg_stride_m = round((distance * 1000.0) / steps, 2) if steps > 0 and distance > 0 else 0.0
    active_ratio = round(min(100.0, (moving_seconds / seconds) * 100.0), 1) if seconds > 0 else 0.0

    # Mobility score (0-100) blending active time, cadence quality, and step volume
    step_score = min(40.0, (steps / 5000.0) * 40.0)
    active_score = min(35.0, (moving_seconds / 1800.0) * 35.0)
    cadence_score = min(25.0, (avg_cadence / 120.0) * 25.0) if avg_cadence > 0 else 0.0
    mobility_score = round(step_score + active_score + cadence_score)

    return {
        "activities": count,
        "steps": steps,
        "seconds": seconds,
        "moving_seconds": moving_seconds,
        "distance": distance,
        "avg_pace_sec": avg_pace_sec,
        "pace": format_pace(avg_pace_sec),
        "walking_pace": format_pace(walking_pace_sec),
        "running_pace": format_pace(running_pace_sec),
        "avg_speed_kmh": avg_speed_kmh,
        "avg_cadence": avg_cadence,
        "peak_cadence": round(peak_cadence, 1),
        "avg_stride_m": avg_stride_m,
        "calories": round(calories, 1),
        "active_ratio": active_ratio,
        "walking_count": walking_count,
        "running_count": running_count,
        "other_count": max(0, count - walking_count - running_count),
        "gps_sessions": gps_sessions,
        "mobility_score": mobility_score,
    }


class MotionSample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=-1000, le=1000)
    y: float = Field(ge=-1000, le=1000)
    z: float = Field(ge=-1000, le=1000)
    includes_gravity: bool = False
    alpha: float = Field(default=0, ge=-10000, le=10000)
    beta: float = Field(default=0, ge=-10000, le=10000)
    gamma: float = Field(default=0, ge=-10000, le=10000)
    timestamp: float | None = Field(default=None, ge=0)


class MotionBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    samples: list[MotionSample] = Field(min_length=1, max_length=120)


class LocationSample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    accuracy: float | None = Field(default=None, ge=0, le=50000)
    speed: float | None = Field(default=None, ge=0, le=200)
    timestamp: float | None = Field(default=None, ge=0)


class SensorError(BaseModel):
    message: str = Field(min_length=1, max_length=300)


class SessionTracker:
    """Adaptive mobile-style pedometer, GPS route tracker, and SQLite session store."""

    def __init__(self) -> None:
        self._lock = RLock()
        self.active = False
        self.source = "phone"
        self.started_at = 0.0
        self.steps = 0
        self.peaks = 0
        self.smoothed = 0.0
        self._last_peak_at: float | None = None
        self._peak_times: deque[float] = deque(maxlen=8)
        self._cadence_intervals = 0
        self._start_time = 0.0
        self._sensor_base_ts: float | None = None
        self._gravity = {"x": 0.0, "y": 0.0, "z": 9.8}
        self._gravity_samples = 0
        self._mag_window: deque[float] = deque(maxlen=24)
        self._previous_smoothed = 0.0
        self._previous_previous_smoothed = 0.0
        self._previous_sample_at = 0.0
        self._previous_previous_sample_at = 0.0
        self._last_sample_at = 0.0
        self._trough_since_peak = 0.0
        self._active_seconds = 0.0
        self._stride_distance_km = 0.0
        self._gps_distance_km = 0.0
        self._calories = 0.0
        self._route: list[dict[str, Any]] = []
        self.live_location: dict[str, Any] | None = None
        self._gps_status = "Waiting for GPS"
        self._height_cm = 170.0
        self._weight_kg = 70.0
        self.samples: deque[dict[str, Any]] = deque(maxlen=80)
        self.activity = "Idle"
        self.latest = {"x": 0.0, "y": 0.0, "z": 0.0, "alpha": 0.0, "beta": 0.0, "gamma": 0.0}
        self.last_error = ""

    def start(self, source: str) -> None:
        if source not in {"phone", "demo"}:
            raise ValueError("Unknown sensor source.")
        with self._lock:
            if self.active:
                raise ValueError("A monitoring session is already active.")
            profile = get_profile()
            self._height_cm = float(profile.get("height_cm", 170.0))
            self._weight_kg = float(profile.get("weight_kg", 70.0))
            self.active = True
            self.source = source
            self.started_at = time.monotonic()
            self.steps = 0
            self.peaks = 0
            self.smoothed = 0.0
            self._last_peak_at = None
            self._peak_times.clear()
            self._cadence_intervals = 0
            self._gravity = {"x": 0.0, "y": 0.0, "z": 9.8}
            self._gravity_samples = 0
            self._mag_window.clear()
            self._start_time = time.monotonic()
            self._sensor_base_ts = None
            self._previous_smoothed = 0.0
            self._previous_previous_smoothed = 0.0
            self._previous_sample_at = self._start_time
            self._previous_previous_sample_at = self._start_time
            self._last_sample_at = self._start_time
            self._trough_since_peak = 0.0
            self._active_seconds = 0.0
            self._stride_distance_km = 0.0
            self._gps_distance_km = 0.0
            self._calories = 0.0
            self._route = []
            self._gps_status = "Simulated route" if source == "demo" else "Acquiring GPS..."
            self.samples.clear()
            self.activity = "Monitoring"
            self.last_error = ""

    def _resolve_sample_time(self, sample_ts: float | None) -> float:
        if sample_ts is None:
            return time.monotonic()
        if self._sensor_base_ts is None:
            self._sensor_base_ts = sample_ts - (time.monotonic() - self._start_time)
        return self._start_time + max(0.0, sample_ts - self._sensor_base_ts)

    def _process_single(self, sample: MotionSample) -> float:
        if not self.active:
            raise HTTPException(status_code=409, detail="No sensor session is active.")
        self.latest = sample.model_dump(exclude={"timestamp"})
        now = self._resolve_sample_time(sample.timestamp)
        dt = max(0.0, min(0.5, now - self._last_sample_at))
        self._last_sample_at = now

        if sample.includes_gravity:
            alpha = 0.25 if self._gravity_samples < 12 else 0.05
            self._gravity["x"] += alpha * (sample.x - self._gravity["x"])
            self._gravity["y"] += alpha * (sample.y - self._gravity["y"])
            self._gravity["z"] += alpha * (sample.z - self._gravity["z"])
            self._gravity_samples += 1
            dx = sample.x - self._gravity["x"]
            dy = sample.y - self._gravity["y"]
            dz = sample.z - self._gravity["z"]
            dynamic = math.sqrt(dx * dx + dy * dy + dz * dz)
        else:
            dynamic = math.sqrt(sample.x**2 + sample.y**2 + sample.z**2)

        self.smoothed = self.smoothed * 0.62 + dynamic * 0.38
        self._mag_window.append(self.smoothed)
        win_min = min(self._mag_window)
        win_max = max(self._mag_window)
        win_range = win_max - win_min
        adaptive_threshold = max(0.45, win_min + 0.45 * win_range)

        if (
            self._previous_smoothed >= self._previous_previous_smoothed
            and self._previous_smoothed > self.smoothed
            and self._previous_smoothed >= adaptive_threshold
            and self._previous_smoothed - self._trough_since_peak >= 0.22
            and win_range >= 0.32
        ):
            peak_at = self._previous_sample_at
            if self._last_peak_at is None or peak_at - self._last_peak_at >= 0.24:
                amplitude = self._previous_smoothed - self._trough_since_peak
                self._record_peak(peak_at, amplitude)
            self._trough_since_peak = self.smoothed
        else:
            self._trough_since_peak = min(self._trough_since_peak, self.smoothed)

        self._previous_previous_smoothed = self._previous_smoothed
        self._previous_smoothed = self.smoothed
        self._previous_previous_sample_at = self._previous_sample_at
        self._previous_sample_at = now

        elapsed = now - self._start_time
        cadence_spm = self._current_cadence_spm(now)
        if elapsed < 1.2 and self.steps == 0:
            self.activity = "Monitoring"
        elif self._cadence_intervals >= 1 and self._last_peak_at is not None:
            if now - self._last_peak_at > 1.8:
                self.activity = "Idle"
            else:
                self.activity = "Running" if cadence_spm >= 145 else "Walking"
        else:
            self.activity = "Idle"

        if self.activity in {"Walking", "Running"}:
            self._active_seconds += dt
            met = 8.5 if self.activity == "Running" else (4.3 if cadence_spm >= 115 else 3.5)
            self._calories += met * self._weight_kg * (dt / 3600.0)

        self.samples.append(
            {
                "time": datetime.now().astimezone().strftime("%H:%M:%S"),
                **self.latest,
            }
        )
        return now

    def process(self, sample: MotionSample) -> dict[str, Any]:
        with self._lock:
            self._process_single(sample)
            return self.snapshot()

    def process_batch(self, samples: list[MotionSample]) -> dict[str, Any]:
        with self._lock:
            for sample in samples:
                self._process_single(sample)
            return self.snapshot()

    def update_live_location(self, loc: LocationSample) -> dict[str, Any]:
        with self._lock:
            now_ts = time.time()
            self.live_location = {
                "lat": round(loc.lat, 6),
                "lon": round(loc.lon, 6),
                "accuracy": round(loc.accuracy, 1) if loc.accuracy is not None else None,
                "speed_kmh": round(loc.speed * 3.6, 1) if loc.speed is not None and loc.speed >= 0 else None,
                "t": round(now_ts, 2),
            }
            if not self.active:
                self._gps_status = (
                    f"Live GPS (±{loc.accuracy:.0f} m)"
                    if loc.accuracy is not None
                    else "Live GPS active"
                )
            return self.snapshot()

    def add_location(self, loc: LocationSample) -> dict[str, Any]:
        with self._lock:
            if not self.active:
                raise HTTPException(status_code=409, detail="No sensor session is active.")
            now_ts = time.time()
            self.live_location = {
                "lat": round(loc.lat, 6),
                "lon": round(loc.lon, 6),
                "accuracy": round(loc.accuracy, 1) if loc.accuracy is not None else None,
                "speed_kmh": round(loc.speed * 3.6, 1) if loc.speed is not None and loc.speed >= 0 else None,
                "t": round(now_ts, 2),
            }
            if loc.accuracy is not None and loc.accuracy > 80 and len(self._route) > 0:
                self._gps_status = f"Low GPS accuracy ({loc.accuracy:.0f} m)"
                return self.snapshot()
            if loc.accuracy is not None and loc.accuracy > 200 and len(self._route) == 0:
                self._gps_status = f"Waiting for accurate GPS ({loc.accuracy:.0f} m)"
                return self.snapshot()

            point = {
                "lat": round(loc.lat, 6),
                "lon": round(loc.lon, 6),
                "accuracy": round(loc.accuracy, 1) if loc.accuracy is not None else None,
                "activity": self.activity,
                "t": round(now_ts, 2),
            }
            if not self._route:
                self._route.append(point)
                self._gps_status = "GPS locked"
            else:
                prev = self._route[-1]
                delta_km = haversine_km(prev["lat"], prev["lon"], point["lat"], point["lon"])
                dt = max(0.5, now_ts - float(prev.get("t", now_ts - 1.0)))
                implied_kmh = delta_km / (dt / 3600.0)
                if delta_km >= 0.002 and implied_kmh <= 45.0:
                    self._gps_distance_km += delta_km
                    self._route.append(point)
                    self._gps_status = (
                        f"GPS locked (±{loc.accuracy:.0f} m)"
                        if loc.accuracy is not None
                        else "GPS locked"
                    )
            return self.snapshot()

    def set_gps_status(self, message: str) -> None:
        with self._lock:
            self._gps_status = message

    def _current_cadence_spm(self, now: float) -> float:
        if self._last_peak_at is None or (now - self._last_peak_at) > 2.0 or len(self._peak_times) < 2:
            return 0.0
        recent = list(self._peak_times)[-5:]
        span = recent[-1] - recent[0]
        if span <= 0:
            return 0.0
        return round(((len(recent) - 1) / span) * 60.0, 1)

    def _record_peak(self, now: float, amplitude: float) -> None:
        if self._peak_times:
            interval = now - self._peak_times[-1]
            if 0.24 <= interval <= 1.6:
                self._cadence_intervals += 1
                recent_cadence = 60.0 / interval
                stride_m = compute_stride_meters(self._height_cm, recent_cadence, amplitude)
                if self._cadence_intervals == 1:
                    # Confirm walking after 2 consecutive rhythmic peaks (prevents isolated spike false positives)
                    self.steps += 2
                    self._stride_distance_km += (2 * stride_m) / 1000.0
                else:
                    self.steps += 1
                    self._stride_distance_km += stride_m / 1000.0
            else:
                self._peak_times.clear()
                self._cadence_intervals = 0
        self._peak_times.append(now)
        self._last_peak_at = now
        self.peaks = self._cadence_intervals

    def _effective_distance_km(self) -> tuple[float, str]:
        if self._gps_distance_km >= 0.01:
            return self._gps_distance_km, "gps"
        return self._stride_distance_km, "stride"

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            seconds = int(time.monotonic() - self.started_at) if self.active else 0
            distance_km, distance_source = self._effective_distance_km()
            active_sec = int(round(self._active_seconds))
            pace_base_sec = active_sec if active_sec >= 1 else seconds
            pace_sec = compute_pace_seconds(pace_base_sec, distance_km)
            cadence_spm = self._current_cadence_spm(self._last_sample_at) if self.active else 0.0
            speed_kmh = (
                round(distance_km / (pace_base_sec / 3600.0), 2)
                if pace_base_sec > 0 and distance_km >= 0.0005
                else 0.0
            )
            stride_m = round((distance_km * 1000.0) / self.steps, 2) if self.steps > 0 and distance_km > 0 else 0.0
            return {
                "active": self.active,
                "source": self.source,
                "seconds": seconds,
                "active_seconds": active_sec,
                "steps": self.steps,
                "peaks": self.peaks,
                "activity": self.activity,
                "magnitude": self.smoothed,
                "distance": round(distance_km, 4),
                "distance_source": distance_source,
                "pace_sec": pace_sec,
                "pace": format_pace(pace_sec),
                "speed_kmh": speed_kmh,
                "cadence": cadence_spm,
                "stride_m": stride_m,
                "calories": round(self._calories, 1),
                "route": list(self._route),
                "live_location": dict(self.live_location) if self.live_location else None,
                "gps_status": self._gps_status,
                "latest": dict(self.latest),
                "samples": list(self.samples),
                "last_error": self.last_error,
            }

    def set_error(self, message: str) -> None:
        with self._lock:
            self.last_error = message

    def stop(self) -> dict[str, Any] | None:
        with self._lock:
            if not self.active:
                return None
            seconds = max(1, int(time.monotonic() - self.started_at))
            self.active = False
            activity = self.activity if self.activity not in {"Idle", "Monitoring"} else "Movement session"
            if self.steps > 0 and activity == "Movement session":
                activity = "Walking"
            steps = self.steps
            source = self.source
            distance_km, distance_source = self._effective_distance_km()
            active_sec = max(0, min(seconds, int(round(self._active_seconds))))
            if active_sec == 0 and steps > 0:
                active_sec = seconds
            pace_sec = compute_pace_seconds(active_sec or seconds, distance_km)
            avg_cadence = round(steps / ((active_sec or seconds) / 60.0), 1) if steps > 0 else 0.0
            calories = round(self._calories if self._calories > 0 else steps * 0.04, 1)
            route = list(self._route)
            session = {
                "date": datetime.now(timezone.utc).isoformat(),
                "activity": activity,
                "seconds": seconds,
                "active_seconds": active_sec,
                "steps": steps,
                "distance": round(distance_km, 4),
                "avg_pace_sec": pace_sec,
                "avg_cadence": avg_cadence,
                "calories": calories,
                "route": route,
                "distance_source": distance_source,
                "source": source,
            }
        if steps > 0 or distance_km >= 0.005 or seconds > 5:
            session_id = save_session(session)
            session["id"] = session_id
            return session
        return None


initialize_database()
tracker = SessionTracker()
