import math
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

import backend
from backend import LocationSample, MotionSample, SessionTracker


class SessionTrackerTests(unittest.TestCase):
    def run_with_clock(self, tracker: SessionTracker, samples: list[MotionSample], step: float = 0.06):
        current_time = [0.0]

        def clock() -> float:
            current_time[0] += step
            return current_time[0]

        with patch("backend.time.monotonic", side_effect=clock):
            tracker.start("phone")
            for sample in samples:
                tracker.process(sample)
            return tracker.snapshot()

    def test_completed_session_is_saved_with_estimated_distance_and_pace(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            with patch.multiple(
                backend,
                DATA_DIR=data_dir,
                DATABASE_PATH=data_dir / "test.sqlite3",
            ):
                backend.initialize_database()
                backend.update_profile("Test", height_cm=175, weight_kg=72)
                tracker = SessionTracker()
                current_time = [0.0]

                def clock() -> float:
                    current_time[0] += 0.06
                    return current_time[0]

                with patch("backend.time.monotonic", side_effect=clock):
                    tracker.start("phone")
                    for index in range(100):
                        tracker.process(
                            MotionSample(
                                x=2.2 * math.sin(index * 2 * math.pi / 12),
                                y=0,
                                z=0,
                            )
                        )
                    saved = tracker.stop()
                sessions = backend.list_sessions()
                summary = backend.summarize_sessions()

        self.assertIsNotNone(saved)
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["source"], "phone")
        self.assertGreaterEqual(sessions[0]["steps"], 3)
        self.assertGreater(sessions[0]["distance"], 0)
        self.assertGreater(sessions[0]["avg_pace_sec"], 0)
        self.assertNotEqual(summary["pace"], "—")
        self.assertGreater(summary["avg_cadence"], 0)

    def test_average_speed_ignores_idle_zero_distance_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            with patch.multiple(
                backend,
                DATA_DIR=data_dir,
                DATABASE_PATH=data_dir / "test.sqlite3",
            ):
                backend.initialize_database()
                backend.save_session(
                    {
                        "date": "2026-11-23T03:54:03+00:00",
                        "activity": "Monitoring",
                        "seconds": 300,
                        "active_seconds": 0,
                        "steps": 0,
                        "distance": 0.0,
                        "source": "phone",
                    }
                )
                backend.save_session(
                    {
                        "date": "2026-11-24T03:54:03+00:00",
                        "activity": "Walking",
                        "seconds": 600,
                        "active_seconds": 600,
                        "steps": 1200,
                        "distance": 1.0,
                        "avg_pace_sec": 600,
                        "avg_cadence": 120.0,
                        "calories": 50.0,
                        "source": "phone",
                    }
                )
                summary = backend.summarize_sessions()

        self.assertEqual(summary["avg_speed_kmh"], 6.0)

    def test_speed_conversion_returns_zero_without_movement(self) -> None:
        self.assertEqual(backend.compute_speed_kmh(600, 1.0), 6.0)
        self.assertEqual(backend.compute_speed_kmh(600, 0), 0.0)
        self.assertEqual(backend.compute_speed_kmh(0, 1.0), 0.0)

    def test_sample_is_rejected_when_session_is_stopped(self) -> None:
        tracker = SessionTracker()
        with self.assertRaises(HTTPException):
            tracker.process(MotionSample(x=0, y=0, z=9.8))

    def test_stationary_samples_are_not_counted_as_steps(self) -> None:
        tracker = SessionTracker()
        snapshot = self.run_with_clock(
            tracker,
            [MotionSample(x=0, y=0, z=0) for _ in range(60)],
        )
        self.assertEqual(snapshot["steps"], 0)
        self.assertEqual(snapshot["activity"], "Idle")

    def test_repeated_movement_is_classified_as_walking_or_running(self) -> None:
        tracker = SessionTracker()
        snapshot = self.run_with_clock(
            tracker,
            [
                MotionSample(
                    x=2.2 * math.sin(index * 2 * math.pi / 12),
                    y=0,
                    z=0,
                )
                for index in range(100)
            ],
        )
        self.assertGreater(snapshot["steps"], 0)
        self.assertEqual(snapshot["activity"], "Walking")

    def test_lower_amplitude_repeated_steps_are_counted(self) -> None:
        tracker = SessionTracker()
        snapshot = self.run_with_clock(
            tracker,
            [
                MotionSample(
                    x=1.0 * math.sin(index * 2 * math.pi / 12),
                    y=0,
                    z=0,
                )
                for index in range(100)
            ],
        )
        self.assertGreater(snapshot["steps"], 0)

    def test_lower_amplitude_steps_with_gravity_are_counted(self) -> None:
        tracker = SessionTracker()
        snapshot = self.run_with_clock(
            tracker,
            [
                MotionSample(
                    x=1.0 * math.sin(index * 2 * math.pi / 12),
                    y=0,
                    z=9.8,
                    includes_gravity=True,
                )
                for index in range(100)
            ],
        )
        self.assertGreater(snapshot["steps"], 0)

    def test_isolated_motion_spikes_do_not_count_as_steps(self) -> None:
        tracker = SessionTracker()
        samples = []
        for index in range(100):
            x = 2.5 if index in {10, 55} else 0
            samples.append(MotionSample(x=x, y=0, z=0))
        snapshot = self.run_with_clock(tracker, samples)
        self.assertEqual(snapshot["steps"], 0)
        self.assertEqual(snapshot["activity"], "Idle")

    def test_stationary_gravity_samples_do_not_count_as_steps(self) -> None:
        tracker = SessionTracker()
        samples = [
            MotionSample(
                x=9.8 + (0.08 if index % 2 else -0.08),
                y=0.05 if index % 3 else -0.05,
                z=0,
                includes_gravity=True,
            )
            for index in range(100)
        ]
        snapshot = self.run_with_clock(tracker, samples)
        self.assertEqual(snapshot["steps"], 0)
        self.assertEqual(snapshot["activity"], "Idle")

    def test_batch_samples_and_gps_route_persist_correctly(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            with patch.multiple(
                backend,
                DATA_DIR=data_dir,
                DATABASE_PATH=data_dir / "test.sqlite3",
            ):
                backend.initialize_database()
                tracker = SessionTracker()
                tracker.start("phone")
                batch = [
                    MotionSample(
                        x=2.4 * math.sin(i * 2 * math.pi / 20),
                        y=0.4 * math.cos(i * 2 * math.pi / 20),
                        z=9.8 + 1.8 * math.sin(i * 2 * math.pi / 20),
                        includes_gravity=True,
                        timestamp=100.0 + i * 0.03,
                    )
                    for i in range(120)
                ]
                tracker.process_batch(batch)
                tracker.add_location(LocationSample(lat=12.9760, lon=77.5920, accuracy=5.0))
                with patch("backend.time.time", side_effect=[1000.0, 1020.0, 1040.0]):
                    tracker._route[-1]["t"] = 980.0
                    tracker.add_location(LocationSample(lat=12.9768, lon=77.5920, accuracy=5.0))
                    # Inaccurate spike should be ignored
                    tracker.add_location(LocationSample(lat=12.9900, lon=77.6100, accuracy=150.0))
                saved = tracker.stop()
                sessions = backend.list_sessions()

        self.assertIsNotNone(saved)
        self.assertEqual(sessions[0]["distance_source"], "gps")
        self.assertEqual(len(sessions[0]["route"]), 2)
        self.assertGreater(sessions[0]["distance"], 0.05)
        self.assertGreater(sessions[0]["steps"], 4)

    def test_live_location_updates_even_without_active_session(self) -> None:
        tracker = SessionTracker()
        snap = tracker.update_live_location(LocationSample(lat=12.9762, lon=77.5929, accuracy=12.0, speed=1.4))
        self.assertFalse(snap["active"])
        self.assertIsNotNone(snap["live_location"])
        self.assertEqual(snap["live_location"]["lat"], 12.9762)
        self.assertEqual(snap["live_location"]["lon"], 77.5929)
        self.assertEqual(snap["live_location"]["accuracy"], 12.0)
        self.assertEqual(snap["live_location"]["speed_kmh"], 5.0)

    def test_legacy_sqlite_schema_migrates_without_losing_data(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            db_path = data_dir / "legacy.sqlite3"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    activity TEXT NOT NULL,
                    seconds INTEGER NOT NULL,
                    steps INTEGER NOT NULL,
                    distance REAL NOT NULL,
                    source TEXT NOT NULL
                );
                CREATE TABLE profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    name TEXT NOT NULL,
                    step_length_cm REAL NOT NULL
                );
                INSERT INTO profile (id, name, step_length_cm) VALUES (1, 'Kiran', 40);
                INSERT INTO sessions (date, activity, seconds, steps, distance, source)
                VALUES ('2026-11-23T03:54:03+00:00', 'Monitoring', 20, 0, 0.0, 'phone');
                """
            )
            conn.commit()
            conn.close()

            with patch.multiple(backend, DATA_DIR=data_dir, DATABASE_PATH=db_path):
                backend.initialize_database()
                profile = backend.get_profile()
                sessions = backend.list_sessions()

        self.assertEqual(profile["name"], "Kiran")
        self.assertEqual(profile["height_cm"], 170.0)
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["route"], [])


if __name__ == "__main__":
    unittest.main()
