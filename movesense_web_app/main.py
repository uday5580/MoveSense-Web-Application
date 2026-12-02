"""Python-defined MoveSense web UI and HTTP API."""

from __future__ import annotations

import asyncio
import csv
import io
import math
import os
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from fastapi.staticfiles import StaticFiles
from nicegui import app, ui

from backend import (
    LocationSample,
    MotionBatch,
    MotionSample,
    SensorError,
    clear_sessions,
    compute_speed_kmh,
    get_profile,
    list_sessions,
    summarize_sessions,
    tracker,
    update_profile,
)


ROOT = Path(__file__).resolve().parent
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
ui.colors(primary="#a4e635")
ui.add_head_html(
    '<meta name="theme-color" content="#090914">'
    '<script src="/static/sensor_bridge.js"></script>'
    """
    <style>
      :root { --ms-bg:#090914; --ms-panel:#151523; --ms-panel2:#1d1d2c;
        --ms-line:#2b2a3c; --ms-text:#f4f3fa; --ms-muted:#a3a2b5;
        --ms-lime:#a4e635; --ms-purple:#bd69f4; --ms-blue:#4d9dff; }
      body, .nicegui-content { background:var(--ms-bg); color:var(--ms-text); }
      body { background-image:radial-gradient(ellipse at 86% 60%,#26331b55 0,transparent 34%),
        radial-gradient(ellipse at 70% 0%,#25203b55 0,transparent 34%); }
      .nicegui-content { min-height:100vh; }
      .ms-main { max-width:1600px; margin:auto; }
      .ms-panel { background:linear-gradient(145deg,#171725f5,#12121ff5)!important;
        border:1px solid #ffffff0c!important; border-radius:15px!important;
        color:var(--ms-text); box-shadow:0 12px 36px #00000025; }
      .ms-muted { color:var(--ms-muted); }
      .ms-eyebrow { color:var(--ms-lime); font-size:10px; font-weight:700; letter-spacing:1.6px; }
      .ms-title { font-size:25px; font-weight:600; letter-spacing:-.6px; }
      .ms-heading { font-size:14px; font-weight:600; }
      .ms-subtitle { color:var(--ms-muted); font-size:12px; }
      .ms-stats { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:13px; }
      .ms-dashboard { display:grid; grid-template-columns:minmax(0,1.8fr) minmax(250px,.8fr); gap:13px; }
      .ms-two { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:13px; }
      .ms-monitor { display:grid; grid-template-columns:minmax(0,1.65fr) minmax(260px,.8fr); gap:13px; }
      .ms-gyro { grid-column:1/-1; }
      .ms-activity { border-radius:11px; background:#1b1b2a; padding:11px; }
      .ms-metric { background:#20202f; border:1px solid #ffffff08; border-radius:9px; padding:8px; }
      .ms-metric-label { font-size:9px; color:var(--ms-muted); }
      .ms-filter-active { color:var(--ms-lime)!important; background:#20202f!important; }
      .ms-topbar { display:grid; grid-template-columns:minmax(170px,1fr) auto minmax(220px,1fr);
        align-items:center; gap:14px; }
      .ms-brand { min-width:0; }
      .ms-brand-name { color:var(--ms-text); font-size:17px; font-weight:700; letter-spacing:-.3px; }
      .ms-topnav { flex-wrap:nowrap; justify-content:center; }
      .ms-top-actions { min-width:0; justify-content:flex-end; }
      .ms-search { width:160px; }
      .ms-nav { color:#b3b1c2; }
      .ms-nav-active { color:var(--ms-lime)!important; background:#1b1b2b!important; }
      .q-btn.ms-nav, .q-btn.ms-top-link { color:#b3b1c2!important; text-transform:none!important; }
      .q-btn.ms-top-link { flex:0 0 auto; }
      .q-btn.ms-nav-active { color:var(--ms-lime)!important; background:#1b1b2b!important; }
      .q-btn.ms-nav:hover, .q-btn.ms-top-link:hover { color:var(--ms-lime)!important; }
      .ms-badge { border:1px solid #333246; color:#d5d3df; border-radius:20px; padding:5px 10px; font-size:10px; }
      .ms-map-box { border-radius:14px; overflow:hidden; border:1px solid #2b2a3c; }
      .q-field__control { background:#171725!important; border-radius:12px!important; }
      .q-field__native, .q-field__label, .q-select__dropdown-icon { color:var(--ms-text)!important; }
      .q-table, .q-table__container { background:var(--ms-panel)!important; color:var(--ms-text)!important; }
      .q-table th { color:var(--ms-muted)!important; }
      @media(max-width:950px) {
        .ms-stats { grid-template-columns:repeat(2,minmax(0,1fr)); }
        .ms-dashboard,.ms-monitor,.ms-two { grid-template-columns:1fr; }
        .ms-gyro { grid-column:auto; }
      }
      @media(max-width:1100px) {
        .ms-topbar { grid-template-columns:minmax(140px,1fr) auto; }
        .ms-brand { grid-column:1; grid-row:1; }
        .ms-topnav { grid-column:1/-1; grid-row:2; justify-content:flex-start; overflow-x:auto; }
        .ms-top-actions { grid-column:2; grid-row:1; }
      }
      @media(max-width:600px) {
        .ms-title { font-size:21px; }
        .ms-stats { gap:8px; }
        .ms-sidebar { display:none!important; }
        .ms-topbar { grid-template-columns:1fr; gap:9px; }
        .ms-brand,.ms-top-actions,.ms-topnav { grid-column:1; }
        .ms-brand { grid-row:1; }
        .ms-top-actions { grid-row:2; justify-content:space-between; }
        .ms-topnav { grid-row:3; width:100%; flex-wrap:wrap; overflow:visible; }
        .ms-search { width:min(220px,65vw); }
        .ms-dashboard { grid-template-columns:minmax(0,1fr); }
        .ms-activity { align-items:flex-start; flex-wrap:wrap; }
      }
    </style>
    """
)


@app.get("/api/sensor/status")
def sensor_status() -> dict[str, Any]:
    return tracker.snapshot()


@app.post("/api/sensor/start")
def sensor_start() -> dict[str, bool]:
    try:
        tracker.start("phone")
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return {"ok": True}


@app.post("/api/sensor/sample")
def sensor_sample(sample: MotionSample) -> dict[str, Any]:
    return tracker.process(sample)


@app.post("/api/sensor/samples")
def sensor_samples(batch: MotionBatch) -> dict[str, Any]:
    return tracker.process_batch(batch.samples)


@app.post("/api/sensor/location")
def sensor_location(location: LocationSample) -> dict[str, Any]:
    return tracker.add_location(location)


@app.post("/api/sensor/live-location")
def sensor_live_location(location: LocationSample) -> dict[str, Any]:
    return tracker.update_live_location(location)


@app.post("/api/sensor/gps-status")
def sensor_gps_status(status: SensorError) -> dict[str, bool]:
    tracker.set_gps_status(status.message)
    return {"ok": True}


@app.post("/api/sensor/error")
def sensor_error(error: SensorError) -> dict[str, bool]:
    tracker.set_error(error.message)
    return {"ok": True}


@app.post("/api/sensor/stop")
def sensor_stop() -> dict[str, Any]:
    return {"ok": True, "session": tracker.stop()}


def format_time(seconds: int) -> str:
    return f"{seconds // 60:02}:{seconds % 60:02}"


def session_speed_kmh(session: dict[str, Any]) -> float | None:
    active_seconds = int(session.get("active_seconds") or 0) or int(session.get("seconds") or 0)
    distance_km = float(session.get("distance") or 0)
    speed_kmh = compute_speed_kmh(active_seconds, distance_km)
    return speed_kmh or None


def session_speed_text(session: dict[str, Any]) -> str:
    speed_kmh = session_speed_kmh(session)
    return f"{speed_kmh:.1f} km/h" if speed_kmh is not None else "—"


def device_activity_text(activity: str) -> str:
    return "Waiting for movement" if activity in {"Idle", "Monitoring"} else activity


def session_cadence_text(session: dict[str, Any]) -> str:
    cadence = float(session.get("avg_cadence") or 0)
    if cadence <= 0:
        eff_sec = int(session.get("active_seconds") or 0) or int(session.get("seconds") or 0)
        steps = int(session.get("steps") or 0)
        if steps > 0 and eff_sec > 0:
            cadence = round(steps / (eff_sec / 60.0), 1)
    return f"{cadence:.0f} spm" if cadence > 0 else "—"


def all_metrics() -> dict[str, Any]:
    return summarize_sessions(tracker.snapshot())


def line_chart_options(
    samples: list[dict[str, Any]],
    axes: tuple[tuple[str, str], ...],
) -> dict[str, Any]:
    colors = ["#a4e635", "#ef6c6c", "#4d9dff"]
    return {
        "backgroundColor": "transparent",
        "animation": False,
        "tooltip": {"trigger": "axis"},
        "legend": {
            "top": 0,
            "right": 4,
            "textStyle": {"color": "#a3a2b5", "fontSize": 10},
        },
        "grid": {"left": 44, "right": 18, "top": 35, "bottom": 28},
        "xAxis": {
            "type": "category",
            "data": [sample["time"] for sample in samples],
            "axisLabel": {"color": "#a3a2b5", "hideOverlap": True, "fontSize": 9},
            "axisLine": {"lineStyle": {"color": "#383748"}},
            "splitLine": {"show": False},
        },
        "yAxis": {
            "type": "value",
            "axisLabel": {"color": "#a3a2b5", "fontSize": 9},
            "splitLine": {"lineStyle": {"color": "#292838"}},
        },
        "series": [
            {
                "name": label,
                "type": "line",
                "showSymbol": False,
                "smooth": 0.15,
                "lineStyle": {"width": 1.5, "color": colors[index]},
                "data": [sample[key] for sample in samples],
            }
            for index, (label, key) in enumerate(axes)
        ],
    }


def breakdown_options(sessions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if sessions is None:
        sessions = list_sessions()
    walking = sum(session["activity"] == "Walking" for session in sessions)
    running = sum(session["activity"] == "Running" for session in sessions)
    other = len(sessions) - walking - running
    chart_data = (
        [
            {"name": "Walking", "value": walking},
            {"name": "Running", "value": running},
            {"name": "Other", "value": other},
        ]
        if sessions
        else [{"name": "No sessions", "value": 1, "itemStyle": {"color": "#292838"}}]
    )
    return {
        "backgroundColor": "transparent",
        "color": ["#a4e635", "#bd69f4", "#4d9dff"],
        "tooltip": {"trigger": "item"},
        "legend": {
            "bottom": 0,
            "show": bool(sessions),
            "textStyle": {"color": "#a3a2b5", "fontSize": 10},
        },
        "series": [
            {
                "type": "pie",
                "radius": ["56%", "76%"],
                "center": ["50%", "44%"],
                "label": {"show": False},
                "data": chart_data,
            }
        ],
        "graphic": [
            {
                "type": "text",
                "left": "center",
                "top": "38%",
                "style": {
                    "text": f"{len(sessions)}\nTotal",
                    "textAlign": "center",
                    "fill": "#f4f3fa",
                    "fontSize": 16,
                    "fontWeight": 600,
                    "lineHeight": 22,
                },
            }
        ],
    }


page_content: Any = None
page_title: Any = None
current_page = {"name": "dashboard"}
search_term = {"value": ""}
activity_filter = {"value": "all"}
selected_map_target: dict[str, Any] = {"value": "live"}
map_state: dict[str, Any] = {"last_signature": None, "follow_live": True}
page_refs: dict[str, Any] = {}
nav_controls: list[tuple[Any, str]] = []
filter_controls: list[tuple[Any, str]] = []


def metric_card(
    title: str,
    value: str,
    footnote: str,
    icon: str,
) -> ui.label:
    with ui.card().classes("ms-panel w-full"):
        with ui.row().classes("w-full items-center justify-between"):
            ui.label(title).classes("text-xs text-grey-4")
            ui.icon(icon).classes("text-lime-5 text-lg")
        value_label = ui.label(value).classes("text-2xl font-semibold mt-3")
        ui.label(footnote).classes("text-[10px] ms-muted")
    return value_label


def open_session_on_map(session_id: int) -> None:
    selected_map_target["value"] = f"session:{session_id}"
    navigate("maps")


def build_recent_rows(container: Any) -> int:
    container.clear()
    sessions = list_sessions()
    query = search_term["value"].strip().lower()
    selected_filter = activity_filter["value"]
    visible = [
        session
        for session in sessions
        if (
            selected_filter == "all"
            or session["activity"] == selected_filter
            or (
                selected_filter == "other"
                and session["activity"] not in {"Walking", "Running"}
            )
        )
        and (
            not query
            or query
            in " ".join(
                str(session[key])
                for key in ("activity", "date", "steps", "distance", "source")
            ).lower()
        )
    ][:5]
    with container:
        if not visible:
            message = (
                "No activities match this filter."
                if sessions
                else "No sessions yet. Start monitoring or try demo data."
            )
            ui.label(message).classes("ms-muted text-center p-8 w-full")
            return 0
        for session in visible:
            stamp = datetime.fromisoformat(session["date"]).astimezone().strftime("%b %d, %Y")
            badge = "directions_walk" if session["activity"] == "Walking" else "directions_run" if session["activity"] == "Running" else "monitor_heart"
            has_route = bool(session.get("route"))
            with ui.row().classes("w-full items-center gap-3 ms-activity"):
                ui.icon(badge).classes("text-lime-5 text-xl" if session["activity"] == "Walking" else "text-purple-4 text-xl")
                with ui.column().classes("grow gap-0"):
                    with ui.row().classes("items-center gap-2"):
                        ui.label(session["activity"]).classes("text-sm font-medium")
                        if has_route:
                            ui.button(
                                "Route map",
                                icon="map",
                                on_click=partial(open_session_on_map, int(session["id"])),
                            ).props("flat dense no-caps").classes("text-[10px] text-lime-5 px-2")
                    ui.label(f"{stamp} · {format_time(int(session['seconds']))}").classes(
                        "text-[10px] ms-muted"
                    )
                with ui.row().classes("gap-2"):
                    for label, value in (
                        ("Distance", f"{float(session['distance']):.2f} km"),
                        ("Speed", session_speed_text(session)),
                        ("Time", format_time(int(session["seconds"]))),
                        ("Steps", f"{int(session['steps']):,}"),
                    ):
                        with ui.column().classes("ms-metric"):
                            ui.label(label).classes("ms-metric-label")
                            ui.label(value).classes("text-[10px]")
    return len(visible)


def render_dashboard() -> None:
    global page_refs, filter_controls
    page_refs = {}
    filter_controls = []
    with ui.row().classes("w-full items-end justify-between mb-4"):
        with ui.column().classes("gap-1"):
            ui.label("YOUR ACTIVITY HISTORY").classes("ms-eyebrow")
            ui.label("Activities").classes("ms-title")
            ui.label("Your movement sessions, GPS routes, and mobile-style mobility insights.").classes(
                "ms-subtitle"
            )
        with ui.row().classes("gap-2"):
            ui.button(
                "View route map",
                icon="map",
                on_click=lambda: navigate("maps"),
            ).props("outline").classes("rounded-full")
            ui.button(
                "Add activity",
                icon="add",
                on_click=lambda: navigate("monitor"),
            ).props("unelevated").classes("bg-lime-5 text-black rounded-full")

    metrics = all_metrics()
    with ui.element("div").classes("ms-stats mb-4"):
        page_refs["activities"] = metric_card(
            "Total activities",
            str(metrics["activities"]),
            "Saved monitoring sessions",
            "show_chart",
        )
        page_refs["distance"] = metric_card(
            "Total distance",
            f"{metrics['distance']:.2f} km",
            "GPS route & adaptive stride",
            "place",
        )
        page_refs["speed"] = metric_card(
            "Average speed",
            f"{metrics['avg_speed_kmh']:.1f} km/h" if metrics["avg_speed_kmh"] > 0 else "—",
            "Across moving sessions",
            "speed",
        )
        page_refs["steps"] = metric_card(
            "Total steps",
            f"{metrics['steps']:,}",
            "Mobile pedometer peak detection",
            "directions_walk",
        )

    with ui.row().classes("w-full items-center justify-between mb-2"):
        with ui.row().classes("gap-1"):
            for label, value in (
                ("All activities", "all"),
                ("Running", "Running"),
                ("Walking", "Walking"),
                ("Other", "other"),
            ):
                button = ui.button(
                    label,
                    on_click=partial(set_activity_filter, value),
                ).props("flat dense").classes("text-xs")
                if activity_filter["value"] == value:
                    button.classes("ms-filter-active")
                filter_controls.append((button, value))
        ui.label("Latest first").classes("text-xs ms-muted")

    with ui.element("div").classes("ms-dashboard w-full"):
        with ui.card().classes("ms-panel"):
            with ui.row().classes("w-full items-center justify-between mb-2"):
                ui.label("Recent activities").classes("ms-heading")
                page_refs["recent_count"] = ui.label("0 sessions").classes("text-xs ms-muted")
            page_refs["recent_rows"] = ui.column().classes("w-full gap-2")
            count = build_recent_rows(page_refs["recent_rows"])
            page_refs["recent_count"].set_text(f"{count} sessions")
        with ui.card().classes("ms-panel"):
            ui.label("Activity breakdown").classes("ms-heading")
            page_refs["breakdown"] = ui.echart(breakdown_options()).style("height:260px;width:100%")


def render_monitor() -> None:
    global page_refs
    page_refs = {}
    snapshot = tracker.snapshot()
    with ui.row().classes("w-full items-end justify-between mb-4"):
        with ui.column().classes("gap-1"):
            ui.label("DEVICE MOTION & GPS").classes("ms-eyebrow")
            ui.label("Live sensor monitoring").classes("ms-title")
            ui.label("High-rate motion pedometer and GPS route tracking in real time.").classes(
                "ms-subtitle"
            )
        with ui.row().classes("items-center gap-2"):
            page_refs["gps_pill"] = ui.label(f"GPS: {snapshot['gps_status']}").classes("ms-badge")
            page_refs["live_pill"] = ui.label(
                "● SESSION ACTIVE" if snapshot["active"] else "● SESSION STOPPED"
            ).classes("ms-badge")

    with ui.element("div").classes("ms-stats mb-4"):
        page_refs["steps"] = metric_card(
            "Steps", str(snapshot["steps"]), "Mobile step detector", "directions_walk"
        )
        page_refs["live_distance"] = metric_card(
            "Distance", f"{snapshot['distance']:.3f} km", f"Source: {snapshot['distance_source'].upper()}", "place"
        )
        page_refs["live_speed"] = metric_card(
            "Current speed",
            f"{snapshot['speed_kmh']:.1f} km/h",
            "GPS or stride estimate",
            "speed",
        )
        page_refs["live_cadence"] = metric_card(
            "Cadence", f"{snapshot['cadence']:.0f} spm", "Steps per minute", "av_timer"
        )

    with ui.element("div").classes("ms-monitor w-full"):
        with ui.card().classes("ms-panel"):
            with ui.row().classes("w-full justify-between items-center"):
                ui.label("Accelerometer").classes("ms-heading")
                page_refs["elapsed"] = ui.label(format_time(snapshot["seconds"])).classes(
                    "text-xs ms-muted"
                )
            page_refs["accel_chart"] = ui.echart(
                line_chart_options(
                    snapshot["samples"],
                    (("X-axis", "x"), ("Y-axis", "y"), ("Z-axis", "z")),
                )
            ).style("height:340px;width:100%")
            with ui.row().classes("gap-2 mt-3"):
                ui.button("Start sensor session", icon="play_arrow").props(
                    "unelevated id=movesense-start"
                ).classes("bg-lime-5 text-black rounded-full")
                ui.button("Stop session", icon="stop", on_click=stop_sensor_session).props(
                    "outline"
                ).classes("rounded-full")
                ui.button("Try demo data", icon="science", on_click=start_demo).props(
                    "outline"
                ).classes("rounded-full")
                ui.button("Open live map", icon="map", on_click=lambda: navigate("maps")).props(
                    "flat"
                ).classes("text-lime-5 rounded-full")
            ui.label(
                "On iPhone/iPad, use Safari and allow motion & location access. HTTPS or localhost is required "
                "for browser sensors. Demo mode simulates both motion and a walking GPS route."
            ).classes("ms-badge mt-3")
        with ui.card().classes("ms-panel"):
            with ui.row().classes("w-full justify-between items-center"):
                ui.label("Device readings").classes("ms-heading")
                ui.label("Live values").classes("text-xs text-lime-5")
            page_refs["sensor_error"] = ui.label(snapshot["last_error"]).classes(
                "text-xs text-red-3 mt-2"
            )
            with ui.column().classes("w-full gap-2 mt-3"):
                ui.label("ACCELERATION · m/s²").classes("ms-eyebrow")
                for axis, key in (("X AXIS", "x"), ("Y AXIS", "y"), ("Z AXIS", "z")):
                    page_refs[f"axis_{key}"] = sensor_value(axis, snapshot["latest"][key])
                ui.label("ROTATION RATE · °/s").classes("ms-eyebrow mt-3")
                for axis, key in (
                    ("ALPHA", "alpha"),
                    ("BETA", "beta"),
                    ("GAMMA", "gamma"),
                ):
                    page_refs[f"axis_{key}"] = sensor_value(axis, snapshot["latest"][key])
            page_refs["activity"] = ui.label(device_activity_text(snapshot["activity"])).classes(
                "text-3xl font-semibold mt-5"
            )
            page_refs["confidence"] = ui.label("Waiting for sensor input").classes(
                "text-sm ms-muted"
            )
        with ui.card().classes("ms-panel ms-gyro"):
            with ui.row().classes("w-full justify-between items-center"):
                ui.label("Gyroscope tracker").classes("ms-heading")
                ui.label("°/s").classes("text-xs ms-muted")
            page_refs["gyro_chart"] = ui.echart(
                line_chart_options(
                    snapshot["samples"],
                    (("Gyro X", "alpha"), ("Gyro Y", "beta"), ("Gyro Z", "gamma")),
                )
            ).style("height:190px;width:100%")


def sensor_value(label: str, value: float) -> ui.label:
    with ui.row().classes("w-full items-center justify-between ms-metric"):
        ui.label(label).classes("ms-metric-label")
        value_label = ui.label(f"{value:.2f}").classes("font-semibold")
    return value_label


def _intensity_label(snapshot: dict[str, Any]) -> str:
    cadence = float(snapshot.get("cadence") or 0)
    mag = float(snapshot.get("magnitude") or 0)
    if cadence >= 145 or mag > 7.0:
        return "Vigorous"
    if cadence >= 110 or mag > 2.2:
        return "Moderate"
    if cadence > 0 or mag > 0.6:
        return "Light"
    return "Low"


def render_recognition() -> None:
    global page_refs
    page_refs = {}
    snapshot = tracker.snapshot()
    ui.label("ACTIVITY CLASSIFICATION").classes("ms-eyebrow")
    ui.label("Activity recognition").classes("ms-title")
    ui.label("Mobile-style adaptive step detection, cadence, and gait intensity.").classes("ms-subtitle mb-4")
    with ui.element("div").classes("ms-stats"):
        page_refs["activity"] = metric_card(
            "Detected activity", snapshot["activity"], "Current classification", "sensors"
        )
        page_refs["steps"] = metric_card(
            "Step count", str(snapshot["steps"]), "Adaptive pedometer", "directions_walk"
        )
        page_refs["live_speed"] = metric_card(
            "Current speed",
            f"{snapshot['speed_kmh']:.1f} km/h",
            "GPS or stride estimate",
            "speed",
        )
        page_refs["duration"] = metric_card(
            "Session duration", format_time(snapshot["seconds"]), "Current session", "schedule"
        )
    with ui.card().classes("ms-panel w-full mt-4"):
        ui.label("Mobile-style recognition pipeline").classes("ms-heading")
        ui.label(
            "MoveSense removes gravity, tracks a sliding dynamic-acceleration envelope, and confirms "
            "rhythmic step peaks using cadence timing (just like smartphone pedometers). Distance uses "
            "GPS coordinates when available and falls back to cadence-adaptive biomechanical stride."
        ).classes("ms-subtitle leading-7 mt-2")
        with ui.element("div").classes("ms-stats mt-4"):
            page_refs["live_cadence"] = metric_card(
                "Cadence", f"{snapshot['cadence']:.0f} spm", "Steps per minute", "av_timer"
            )
            page_refs["intensity"] = metric_card(
                "Signal intensity", _intensity_label(snapshot), "Cadence & dynamic magnitude", "bolt"
            )
            page_refs["magnitude"] = metric_card(
                "Dynamic magnitude", f"{snapshot['magnitude']:.2f}", "m/s² (gravity-removed)", "waves"
            )
            page_refs["stride_m"] = metric_card(
                "Adaptive stride", f"{snapshot['stride_m']:.2f} m", "Auto biomechanical estimate", "straighten"
            )


def _route_color(activity: str) -> str:
    if activity == "Running":
        return "#bd69f4"
    if activity == "Walking":
        return "#a4e635"
    return "#4d9dff"


def _map_target_options() -> dict[str, str]:
    options: dict[str, str] = {}
    live = tracker.snapshot()
    if live["active"]:
        options["live"] = f"Live location & walk ({live['activity']} · {len(live['route'])} pts)"
    else:
        options["live"] = "Live location (real-time GPS)"
    routed = [s for s in list_sessions() if s.get("route")]
    for s in routed:
        stamp = datetime.fromisoformat(s["date"]).astimezone().strftime("%b %d %H:%M")
        options[f"session:{s['id']}"] = (
            f"{s['activity']} · {stamp} · {float(s['distance']):.2f} km ({len(s['route'])} pts)"
        )
    if len(routed) > 1:
        options["all"] = f"All recorded routes ({len(routed)} sessions)"
    return options


def _resolve_map_selection(options: dict[str, str]) -> str:
    val = selected_map_target["value"]
    if val in options:
        return val
    return "live"


def _update_map_layers(force_fit: bool = False) -> None:
    leaflet_map = page_refs.get("leaflet_map")
    if leaflet_map is None:
        return

    options = _map_target_options()
    target = _resolve_map_selection(options)
    selected_map_target["value"] = target

    routes_to_draw: list[tuple[list[dict[str, Any]], str, str]] = []
    meta = {
        "activity": "Live tracking",
        "distance": "0.000 km",
        "duration": "00:00",
        "speed": "—",
        "steps": "0",
        "cadence": "—",
        "points": "0 pts",
        "source": "Waiting for GPS",
    }

    live = tracker.snapshot()
    live_loc = live.get("live_location")
    sessions_by_id = {f"session:{s['id']}": s for s in list_sessions()}

    if target == "live":
        pts = live["route"] if live["active"] else []
        if pts:
            routes_to_draw.append((pts, _route_color(live["activity"]), "Live walk"))
        if live["active"]:
            meta = {
                "activity": live["activity"],
                "distance": f"{live['distance']:.3f} km",
                "duration": format_time(int(live["seconds"])),
                "speed": f"{live['speed_kmh']:.1f} km/h",
                "steps": f"{int(live['steps']):,}",
                "cadence": f"{live['cadence']:.0f} spm" if live["cadence"] > 0 else "—",
                "points": f"{len(pts)} pts",
                "source": live["gps_status"],
            }
        else:
            speed_txt = (
                f"{live_loc['speed_kmh']:.1f} km/h"
                if live_loc and live_loc.get("speed_kmh") is not None
                else "Ready"
            )
            meta = {
                "activity": "Live GPS",
                "distance": "0.000 km",
                "duration": "00:00",
                "speed": speed_txt,
                "steps": "0",
                "cadence": "—",
                "points": "Live pin" if live_loc else "0 pts",
                "source": live["gps_status"],
            }
    elif target == "all":
        all_routed = [s for s in list_sessions() if s.get("route")]
        for s in all_routed:
            routes_to_draw.append((s["route"], _route_color(s["activity"]), s["activity"]))
        total_dist = sum(float(s["distance"]) for s in all_routed)
        total_sec = sum(int(s["seconds"]) for s in all_routed)
        total_active_sec = sum(
            int(s.get("active_seconds") or 0) or int(s["seconds"]) for s in all_routed
        )
        total_steps = sum(int(s["steps"]) for s in all_routed)
        total_pts = sum(len(s["route"]) for s in all_routed)
        meta = {
            "activity": f"{len(all_routed)} routes",
            "distance": f"{total_dist:.2f} km",
            "duration": format_time(total_sec),
            "speed": (
                f"{total_dist / (total_active_sec / 3600.0):.1f} km/h"
                if total_dist >= 0.0005 and total_active_sec > 0
                else "—"
            ),
            "steps": f"{total_steps:,}",
            "cadence": "—",
            "points": f"{total_pts} pts",
            "source": "All saved GPS routes",
        }
    elif target in sessions_by_id:
        s = sessions_by_id[target]
        pts = s.get("route", [])
        routes_to_draw.append((pts, _route_color(s["activity"]), s["activity"]))
        meta = {
            "activity": s["activity"],
            "distance": f"{float(s['distance']):.3f} km",
            "duration": format_time(int(s["seconds"])),
            "speed": session_speed_text(s),
            "steps": f"{int(s['steps']):,}",
            "cadence": session_cadence_text(s),
            "points": f"{len(pts)} pts",
            "source": f"{s.get('distance_source', 'gps').upper()} ({s['source']})",
        }

    for key, value in meta.items():
        lbl = page_refs.get(f"map_meta_{key}")
        if lbl is not None:
            lbl.set_text(value)

    coords_lbl = page_refs.get("map_coords")
    if coords_lbl is not None:
        if live_loc and target == "live":
            acc_txt = f" · ±{live_loc['accuracy']:.0f} m" if live_loc.get("accuracy") is not None else ""
            coords_lbl.set_text(f"Live position: {live_loc['lat']:.5f}, {live_loc['lon']:.5f}{acc_txt}")
        elif target == "live":
            coords_lbl.set_text("Waiting for browser location access...")
        else:
            coords_lbl.set_text("Showing recorded session route")

    live_sig = (
        (live_loc["lat"], live_loc["lon"], live_loc.get("accuracy"))
        if (target == "live" and live_loc)
        else None
    )
    signature = (
        target,
        live_sig,
        tuple((len(pts), pts[-1]["lat"], pts[-1]["lon"]) if pts else (0, 0, 0) for pts, _, _ in routes_to_draw),
    )
    if not force_fit and map_state["last_signature"] == signature:
        return
    map_state["last_signature"] = signature

    leaflet_map.clear_layers()
    leaflet_map.tile_layer(
        url_template="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
        options={"attribution": "&copy; OpenStreetMap contributors"},
    )

    all_latlngs: list[tuple[float, float]] = []
    for pts, color, label in routes_to_draw:
        if not pts:
            continue
        coords = [[float(p["lat"]), float(p["lon"])] for p in pts]
        all_latlngs.extend((c[0], c[1]) for c in coords)
        if len(coords) >= 2:
            leaflet_map.generic_layer(
                name="polyline",
                args=[coords, {"color": color, "weight": 5, "opacity": 0.9}],
            )
        # Start marker
        leaflet_map.generic_layer(
            name="circleMarker",
            args=[
                coords[0],
                {"radius": 7, "color": "#ffffff", "weight": 2, "fillColor": "#22c55e", "fillOpacity": 1},
            ],
        )
        # End / current marker
        if len(coords) >= 2 and target != "live":
            leaflet_map.generic_layer(
                name="circleMarker",
                args=[
                    coords[-1],
                    {"radius": 8, "color": "#ffffff", "weight": 2, "fillColor": color, "fillOpacity": 1},
                ],
            )

    if target == "live" and live_loc:
        lat, lon = float(live_loc["lat"]), float(live_loc["lon"])
        acc_radius = max(6.0, min(250.0, float(live_loc.get("accuracy") or 15.0)))
        leaflet_map.generic_layer(
            name="circle",
            args=[
                [lat, lon],
                {
                    "radius": acc_radius,
                    "color": "#4d9dff",
                    "weight": 1,
                    "fillColor": "#4d9dff",
                    "fillOpacity": 0.16,
                },
            ],
        )
        leaflet_map.generic_layer(
            name="circleMarker",
            args=[
                [lat, lon],
                {
                    "radius": 9,
                    "color": "#ffffff",
                    "weight": 3,
                    "fillColor": "#4d9dff",
                    "fillOpacity": 1,
                },
            ],
        )
        if map_state["follow_live"] or not all_latlngs:
            leaflet_map.set_center((lat, lon))
            leaflet_map.set_zoom(17)
            return

    if len(all_latlngs) >= 2:
        lats = [p[0] for p in all_latlngs]
        lons = [p[1] for p in all_latlngs]
        min_lat, max_lat = min(lats), max(lats)
        min_lon, max_lon = min(lons), max(lons)
        if abs(max_lat - min_lat) < 1e-5 and abs(max_lon - min_lon) < 1e-5:
            leaflet_map.set_center((min_lat, min_lon))
            leaflet_map.set_zoom(17)
        else:
            leaflet_map.run_map_method(
                "fitBounds",
                [[min_lat, min_lon], [max_lat, max_lon]],
                {"padding": [32, 32], "maxZoom": 18},
            )
    elif len(all_latlngs) == 1:
        leaflet_map.set_center(all_latlngs[0])
        leaflet_map.set_zoom(17)


async def _start_live_map_gps() -> None:
    await ui.run_javascript(
        "if (window.MoveSenseSensors) { window.MoveSenseSensors.startLiveMapWatch(); }",
        timeout=2.0,
    )


async def locate_me_on_map() -> None:
    leaflet_map = page_refs.get("leaflet_map")
    if leaflet_map is None:
        return
    await _start_live_map_gps()
    pos = await ui.run_javascript(
        "return window.MoveSenseSensors ? await window.MoveSenseSensors.getCurrentPosition(15000) : null;",
        timeout=18.0,
    )
    if not pos:
        ui.notify(
            "Could not access location. Allow browser location permission and use HTTPS, or try demo mode.",
            type="warning",
        )
        return
    lat, lon = float(pos["lat"]), float(pos["lon"])
    tracker.update_live_location(
        LocationSample(lat=lat, lon=lon, accuracy=pos.get("accuracy"))
    )
    selected_map_target["value"] = "live"
    map_state["follow_live"] = True
    _update_map_layers(force_fit=True)
    ui.notify("Live location centered on map.", type="positive")


def render_maps() -> None:
    global page_refs
    page_refs = {}
    map_state["last_signature"] = None
    options = _map_target_options()
    target = _resolve_map_selection(options)
    selected_map_target["value"] = target

    with ui.row().classes("w-full items-end justify-between mb-4"):
        with ui.column().classes("gap-1"):
            ui.label("ROUTE TRACKING & LIVE GPS").classes("ms-eyebrow")
            ui.label("Walking & activity maps").classes("ms-title")
            ui.label("Tracks your live GPS position and shows where you walked or ran.").classes(
                "ms-subtitle"
            )
        with ui.row().classes("gap-2"):
            ui.button("Locate me", icon="my_location", on_click=locate_me_on_map).props(
                "outline"
            ).classes("rounded-full")
            ui.button(
                "Try demo walk",
                icon="science",
                on_click=start_demo_from_maps,
            ).props("unelevated").classes("bg-lime-5 text-black rounded-full")

    with ui.card().classes("ms-panel w-full mb-4"):
        with ui.row().classes("w-full items-center justify-between gap-3 flex-wrap"):
            def on_select_route(event: Any) -> None:
                selected_map_target["value"] = str(event.value)
                _update_map_layers(force_fit=True)

            def on_toggle_follow(event: Any) -> None:
                map_state["follow_live"] = bool(event.value)
                if map_state["follow_live"]:
                    _update_map_layers(force_fit=True)

            page_refs["map_select"] = ui.select(
                options=options,
                value=target,
                label="Select live view or recorded session",
                on_change=on_select_route,
            ).classes("min-w-[280px] flex-1")
            ui.switch(
                "Follow live",
                value=map_state["follow_live"],
                on_change=on_toggle_follow,
            ).classes("text-xs")
            ui.button(
                "Fit route",
                icon="fit_screen",
                on_click=lambda: _update_map_layers(force_fit=True),
            ).props("flat").classes("text-lime-5")

        with ui.element("div").classes("ms-stats mt-3"):
            for key, label in (
                ("activity", "Activity"),
                ("distance", "Route distance"),
                ("speed", "Speed (km/h)"),
                ("steps", "Steps & cadence"),
            ):
                with ui.column().classes("ms-metric"):
                    ui.label(label).classes("ms-metric-label")
                    if key == "steps":
                        with ui.row().classes("items-baseline gap-2"):
                            page_refs["map_meta_steps"] = ui.label("0").classes("text-sm font-semibold")
                            page_refs["map_meta_cadence"] = ui.label("—").classes("text-[11px] ms-muted")
                    else:
                        page_refs[f"map_meta_{key}"] = ui.label("—").classes("text-sm font-semibold")

    with ui.card().classes("ms-panel w-full"):
        with ui.row().classes("w-full items-center justify-between mb-2 flex-wrap gap-2"):
            with ui.row().classes("items-center gap-3"):
                ui.label("Live & route map").classes("ms-heading")
                page_refs["map_coords"] = ui.label("Waiting for browser location...").classes(
                    "text-xs text-blue-4"
                )
            with ui.row().classes("items-center gap-3"):
                page_refs["map_meta_duration"] = ui.label("00:00").classes("text-xs ms-muted")
                page_refs["map_meta_points"] = ui.label("0 pts").classes("text-xs text-lime-5")
                page_refs["map_meta_source"] = ui.label("—").classes("ms-badge")

        live_loc = tracker.snapshot().get("live_location")
        initial_center = (
            (float(live_loc["lat"]), float(live_loc["lon"]))
            if live_loc
            else (12.9762, 77.5929)
        )
        with ui.element("div").classes("ms-map-box w-full"):
            leaflet_map = ui.leaflet(center=initial_center, zoom=16 if live_loc else 14).style(
                "height:460px;width:100%"
            )
            page_refs["leaflet_map"] = leaflet_map

        ui.label(
            "Blue pulsing dot = Live person location · Green dot = Start · Lime = Walking · Purple = Running"
        ).classes("text-[11px] ms-muted mt-2")

    _update_map_layers(force_fit=True)
    ui.timer(0.5, _start_live_map_gps, once=True)


def render_analytics() -> None:
    all_sessions = list_sessions()
    recent_sessions = list(reversed(all_sessions[:12]))
    metrics = summarize_sessions(tracker.snapshot())

    ui.label("YOUR MOVEMENT PATTERNS").classes("ms-eyebrow")
    ui.label("Mobility analytics").classes("ms-title")
    ui.label("Speed, cadence, gait efficiency, and activity intensity insights.").classes(
        "ms-subtitle mb-4"
    )

    with ui.element("div").classes("ms-stats mb-4"):
        metric_card(
            "Total distance",
            f"{metrics['distance']:.2f} km",
            f"Avg speed {metrics['avg_speed_kmh']:.1f} km/h · {metrics['gps_sessions']} GPS routes",
            "place",
        )
        metric_card(
            "Average speed",
            f"{metrics['avg_speed_kmh']:.1f} km/h" if metrics["avg_speed_kmh"] > 0 else "—",
            "Across moving sessions",
            "speed",
        )
        metric_card(
            "Average cadence",
            f"{metrics['avg_cadence']:.0f} spm" if metrics["avg_cadence"] > 0 else "—",
            f"Peak cadence {metrics['peak_cadence']:.0f} spm" if metrics["peak_cadence"] > 0 else "Steps per minute",
            "av_timer",
        )
        metric_card(
            "Active time & energy",
            f"{metrics['moving_seconds'] // 60}m {metrics['moving_seconds'] % 60:02d}s",
            f"{metrics['calories']:.0f} kcal · {metrics['active_ratio']:.0f}% active ratio",
            "local_fire_department",
        )

    labels = [
        datetime.fromisoformat(s["date"]).astimezone().strftime("%b %d %H:%M")
        for s in recent_sessions
    ]
    steps_data = [int(s["steps"]) for s in recent_sessions]
    dist_data = [round(float(s["distance"]), 3) for s in recent_sessions]
    speed_data = []
    cadence_data = []
    for s in recent_sessions:
        eff_sec = int(s.get("active_seconds") or 0) or int(s["seconds"])
        d_km = float(s["distance"])
        speed_data.append(
            round(d_km / (eff_sec / 3600.0), 2)
            if eff_sec > 0 and d_km >= 0.0005
            else None
        )
        cad = float(s.get("avg_cadence") or 0) or (
            round(int(s["steps"]) / (eff_sec / 60.0), 1) if eff_sec > 0 and int(s["steps"]) > 0 else 0
        )
        cadence_data.append(cad if cad > 0 else None)

    with ui.element("div").classes("ms-two w-full mb-4"):
        with ui.card().classes("ms-panel"):
            ui.label("Steps & distance by session").classes("ms-heading")
            ui.echart(
                {
                    "backgroundColor": "transparent",
                    "tooltip": {"trigger": "axis"},
                    "legend": {"top": 0, "right": 4, "textStyle": {"color": "#a3a2b5", "fontSize": 10}},
                    "grid": {"left": 45, "right": 48, "top": 32, "bottom": 36},
                    "xAxis": {
                        "type": "category",
                        "data": labels,
                        "axisLabel": {"color": "#a3a2b5", "fontSize": 9, "hideOverlap": True},
                    },
                    "yAxis": [
                        {
                            "type": "value",
                            "name": "Steps",
                            "nameTextStyle": {"color": "#a3a2b5", "fontSize": 9},
                            "axisLabel": {"color": "#a3a2b5", "fontSize": 9},
                            "splitLine": {"lineStyle": {"color": "#292838"}},
                        },
                        {
                            "type": "value",
                            "name": "km",
                            "nameTextStyle": {"color": "#a3a2b5", "fontSize": 9},
                            "axisLabel": {"color": "#a3a2b5", "fontSize": 9},
                            "splitLine": {"show": False},
                        },
                    ],
                    "series": [
                        {
                            "type": "bar",
                            "name": "Steps",
                            "data": steps_data,
                            "itemStyle": {"color": "#a4e635", "borderRadius": [5, 5, 0, 0]},
                        },
                        {
                            "type": "line",
                            "name": "Distance (km)",
                            "yAxisIndex": 1,
                            "smooth": 0.2,
                            "data": dist_data,
                            "lineStyle": {"color": "#4d9dff", "width": 2},
                            "itemStyle": {"color": "#4d9dff"},
                        },
                    ],
                }
            ).style("height:260px;width:100%")

        with ui.card().classes("ms-panel"):
            ui.label("Speed & cadence trend").classes("ms-heading")
            ui.echart(
                {
                    "backgroundColor": "transparent",
                    "tooltip": {"trigger": "axis"},
                    "legend": {"top": 0, "right": 4, "textStyle": {"color": "#a3a2b5", "fontSize": 10}},
                    "grid": {"left": 45, "right": 45, "top": 32, "bottom": 36},
                    "xAxis": {
                        "type": "category",
                        "data": labels,
                        "axisLabel": {"color": "#a3a2b5", "fontSize": 9, "hideOverlap": True},
                    },
                    "yAxis": [
                        {
                            "type": "value",
                            "name": "km/h",
                            "nameTextStyle": {"color": "#a3a2b5", "fontSize": 9},
                            "axisLabel": {"color": "#a3a2b5", "fontSize": 9},
                            "splitLine": {"lineStyle": {"color": "#292838"}},
                        },
                        {
                            "type": "value",
                            "name": "spm",
                            "nameTextStyle": {"color": "#a3a2b5", "fontSize": 9},
                            "axisLabel": {"color": "#a3a2b5", "fontSize": 9},
                            "splitLine": {"show": False},
                        },
                    ],
                    "series": [
                        {
                            "type": "line",
                            "name": "Speed (km/h)",
                            "connectNulls": True,
                            "smooth": 0.2,
                            "data": speed_data,
                            "lineStyle": {"color": "#bd69f4", "width": 2},
                            "itemStyle": {"color": "#bd69f4"},
                        },
                        {
                            "type": "line",
                            "name": "Cadence (spm)",
                            "yAxisIndex": 1,
                            "connectNulls": True,
                            "smooth": 0.2,
                            "data": cadence_data,
                            "lineStyle": {"color": "#a4e635", "width": 2},
                            "itemStyle": {"color": "#a4e635"},
                        },
                    ],
                }
            ).style("height:260px;width:100%")

    with ui.element("div").classes("ms-dashboard w-full"):
        with ui.card().classes("ms-panel"):
            ui.label("Gait & mobility summary").classes("ms-heading mb-2")
            for label, value in (
                ("Mobility score", f"{metrics['mobility_score']} / 100"),
                ("Total steps", f"{metrics['steps']:,}"),
                ("Average stride (auto)", f"{metrics['avg_stride_m']:.2f} m" if metrics["avg_stride_m"] > 0 else "—"),
                ("Walking sessions", str(metrics["walking_count"])),
                ("Running sessions", str(metrics["running_count"])),
                ("Total recorded time", f"{metrics['seconds'] // 60}m {metrics['seconds'] % 60:02d}s"),
                ("Active moving ratio", f"{metrics['active_ratio']:.1f}%"),
                ("Estimated calories", f"{metrics['calories']:.1f} kcal"),
            ):
                with ui.row().classes("w-full justify-between py-2 border-b border-gray-800"):
                    ui.label(label).classes("text-xs ms-muted")
                    ui.label(value).classes("text-xs font-medium")

            # Actionable insight text
            if metrics["steps"] == 0:
                insight = "Start a live sensor walk or try demo data to build your gait and speed profile."
            elif metrics["avg_cadence"] >= 115:
                insight = f"Brisk cadence ({metrics['avg_cadence']:.0f} spm) with an average speed of {metrics['avg_speed_kmh']:.1f} km/h — strong aerobic movement."
            elif metrics["avg_cadence"] >= 85:
                insight = f"Steady walking rhythm ({metrics['avg_cadence']:.0f} spm) averaging {metrics['avg_speed_kmh']:.1f} km/h across {metrics['distance']:.2f} km."
            else:
                insight = f"Light movement recorded ({metrics['steps']:,} steps). Longer continuous walks improve cadence and speed stability."
            ui.label(insight).classes("ms-badge mt-3")

        with ui.card().classes("ms-panel"):
            ui.label("Session activity mix").classes("ms-heading")
            ui.echart(breakdown_options(all_sessions)).style("height:260px;width:100%")


def render_history() -> None:
    ui.label("YOUR ACTIVITY HISTORY").classes("ms-eyebrow")
    ui.label("Session records").classes("ms-title")
    with ui.row().classes("w-full justify-between items-center my-3"):
        ui.label("Sessions, speed metrics, and GPS routes are stored locally in SQLite.").classes("ms-subtitle")
        ui.button("Export CSV", icon="download", on_click=export_csv).props("outline").classes(
            "rounded-full"
        )
    rows = []
    for session in list_sessions():
        pts = session.get("route") or []
        rows.append(
            {
                **session,
                "date": datetime.fromisoformat(session["date"])
                .astimezone()
                .strftime("%b %d, %Y %H:%M"),
                "duration": format_time(int(session["seconds"])),
                "distance": f"{float(session['distance']):.3f} km",
                "speed": session_speed_text(session),
                "cadence": session_cadence_text(session),
                "route_label": f"GPS ({len(pts)} pts)" if pts else "—",
            }
        )
    ui.table(
        columns=[
            {"name": "date", "label": "DATE & TIME", "field": "date", "align": "left"},
            {"name": "activity", "label": "ACTIVITY", "field": "activity", "align": "left"},
            {"name": "duration", "label": "DURATION", "field": "duration", "align": "left"},
            {"name": "steps", "label": "STEPS", "field": "steps", "align": "left"},
            {"name": "distance", "label": "DISTANCE", "field": "distance", "align": "left"},
            {"name": "speed", "label": "AVG SPEED", "field": "speed", "align": "left"},
            {"name": "cadence", "label": "CADENCE", "field": "cadence", "align": "left"},
            {"name": "route_label", "label": "ROUTE", "field": "route_label", "align": "left"},
        ],
        rows=rows,
        row_key="id",
    ).classes("w-full ms-panel")


def render_settings() -> None:
    profile = get_profile()
    ui.label("PREFERENCES").classes("ms-eyebrow")
    ui.label("Profile & settings").classes("ms-title")
    ui.label("Personalize mobile-style biomechanical stride & calorie calculations.").classes(
        "ms-subtitle mb-4"
    )
    with ui.row().classes("w-full gap-3"):
        with ui.card().classes("ms-panel w-full"):
            ui.label("Personal profile").classes("ms-heading")
            name_input = ui.input("Display name", value=profile["name"]).props(
                "maxlength=30"
            ).classes("w-full")
            height_input = ui.number(
                "Height (cm) — used for automatic mobile stride",
                value=float(profile.get("height_cm", 170)),
                min=100,
                max=230,
                step=1,
            ).classes("w-full")
            weight_input = ui.number(
                "Weight (kg) — used for calorie estimation",
                value=float(profile.get("weight_kg", 70)),
                min=30,
                max=250,
                step=1,
            ).classes("w-full")
            ui.label(
                "Steps are counted directly from motion waveforms like mobile fitness apps. "
                "Distance is measured by GPS outdoors and automatic height+cadence stride indoors."
            ).classes("text-[11px] ms-muted mt-1")

            def save_settings() -> None:
                try:
                    update_profile(
                        name_input.value or "User",
                        height_cm=float(height_input.value or 170),
                        weight_kg=float(weight_input.value or 70),
                    )
                except ValueError as error:
                    ui.notify(str(error), type="negative")
                    return
                ui.notify("Preferences saved on this device.", type="positive")
                refresh_visible_data()

            ui.button("Save preferences", icon="save", on_click=save_settings).props(
                "unelevated"
            ).classes("bg-lime-5 text-black rounded-full mt-2")
        with ui.card().classes("ms-panel w-full"):
            ui.label("Data & privacy").classes("ms-heading")
            ui.label(
                "Monitoring sessions, GPS routes, and profile preferences are stored in a local SQLite "
                "database. No movement or location data is uploaded to a cloud service."
            ).classes("ms-subtitle leading-7 mt-2")
            dialog = ui.dialog()
            with dialog, ui.card().classes("ms-panel"):
                ui.label("Delete all saved activity sessions?").classes("text-base")
                with ui.row().classes("w-full justify-end gap-2 mt-3"):
                    ui.button("Cancel", on_click=dialog.close).props("flat")

                    def confirm_clear() -> None:
                        clear_sessions()
                        dialog.close()
                        ui.notify("Saved activity sessions were deleted.", type="positive")
                        refresh_visible_data()

                    ui.button("Delete", on_click=confirm_clear).props("unelevated color=negative")
            ui.button("Clear saved activity data", icon="delete", on_click=dialog.open).props(
                "outline color=negative"
            ).classes("rounded-full mt-4")


def build_page() -> None:
    global page_refs, filter_controls
    page_refs = {}
    filter_controls = []
    page_content.clear()
    with page_content:
        if current_page["name"] == "dashboard":
            render_dashboard()
        elif current_page["name"] == "monitor":
            render_monitor()
        elif current_page["name"] == "recognition":
            render_recognition()
        elif current_page["name"] == "maps":
            render_maps()
        elif current_page["name"] == "analytics":
            render_analytics()
        elif current_page["name"] == "history":
            render_history()
        else:
            render_settings()


def refresh_visible_data() -> None:
    if current_page["name"] in {"dashboard", "analytics", "history", "settings", "maps"}:
        build_page()


async def _stop_live_map_gps() -> None:
    try:
        await ui.run_javascript(
            "if (window.MoveSenseSensors) { window.MoveSenseSensors.stopLiveMapWatch(); }",
            timeout=2.0,
        )
    except Exception:
        pass


def navigate(page: str) -> None:
    prev_page = current_page["name"]
    current_page["name"] = page
    if prev_page == "maps" and page != "maps":
        try:
            asyncio.get_running_loop().create_task(_stop_live_map_gps())
        except RuntimeError:
            pass
    titles = {
        "dashboard": "Activities",
        "monitor": "Live sensors",
        "recognition": "Activity recognition",
        "maps": "Walking & activity maps",
        "analytics": "Analytics",
        "history": "Activity history",
        "settings": "Settings",
    }
    page_title.set_text(titles.get(page, "MoveSense"))
    for button, button_page in nav_controls:
        if button_page == page:
            button.classes("ms-nav-active")
        else:
            button.classes(remove="ms-nav-active")
    build_page()


def set_activity_filter(value: str) -> None:
    activity_filter["value"] = value
    for button, filter_value in filter_controls:
        button.style(
            "color:#a4e635;background:#20202f" if filter_value == value else ""
        )
    if page_refs.get("recent_rows") is not None:
        count = build_recent_rows(page_refs["recent_rows"])
        page_refs["recent_count"].set_text(f"{count} sessions")


async def stop_sensor_session() -> None:
    snapshot = tracker.snapshot()
    if not snapshot["active"]:
        ui.notify("No monitoring session is active.", type="warning")
        return
    if snapshot["source"] == "phone":
        await ui.run_javascript(
            "return await window.MoveSenseSensors.stop();",
            timeout=5.0,
        )
    else:
        session = tracker.stop()
        if session is not None:
            selected_map_target["value"] = f"session:{session.get('id', '')}"
            ui.notify("Demo session saved.", type="positive")
    refresh_visible_data()


async def _get_demo_origin() -> tuple[float, float]:
    try:
        pos = await ui.run_javascript(
            "return window.MoveSenseSensors ? await window.MoveSenseSensors.getCurrentPosition(1500) : null;",
            timeout=2.5,
        )
        if pos and "lat" in pos and "lon" in pos:
            return float(pos["lat"]), float(pos["lon"])
    except Exception:
        pass
    return 12.9762, 77.5929


async def start_demo() -> None:
    if tracker.snapshot()["active"]:
        ui.notify("Stop the current session before starting a demo.", type="warning")
        return
    base_lat, base_lon = await _get_demo_origin()
    tracker.start("demo")
    total_samples = 48
    for index in range(total_samples):
        if not tracker.snapshot()["active"]:
            break
        acceleration = (
            math.sin(index * 0.78) * 2.1,
            math.cos(index * 0.62) * 1.9,
            9.8 + math.sin(index * 0.78) * 3.4,
        )
        sample = MotionSample(
            x=acceleration[0],
            y=acceleration[1],
            z=acceleration[2],
            includes_gravity=True,
            alpha=math.sin(index * 0.4) * 1.4,
            beta=math.cos(index * 0.5) * 1.1,
            gamma=math.sin(index * 0.7) * 0.9,
        )
        tracker.process(sample)
        if index % 4 == 0:
            angle = (index / total_samples) * 2 * math.pi
            # ~60m radius walking arc (~380m full loop, ~80m segment in demo)
            lat = base_lat + 0.00045 * math.sin(angle * 0.5)
            lon = base_lon + 0.00055 * (1 - math.cos(angle * 0.5))
            tracker.add_location(LocationSample(lat=lat, lon=lon, accuracy=6.0))
        await asyncio.sleep(0.14)
    if tracker.snapshot()["active"]:
        session = tracker.stop()
        if session is not None:
            if session.get("id"):
                selected_map_target["value"] = f"session:{session['id']}"
            ui.notify("Demo walk saved with route map & speed.", type="positive")
        refresh_visible_data()


async def start_demo_from_maps() -> None:
    selected_map_target["value"] = "live"
    await start_demo()


def export_csv() -> None:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "Date",
            "Activity",
            "Duration seconds",
            "Active seconds",
            "Steps",
            "Distance km",
            "Avg speed km/h",
            "Avg cadence spm",
            "Calories kcal",
            "Distance source",
            "GPS points",
            "Source",
        ]
    )
    for session in list_sessions():
        writer.writerow(
            [
                session["date"],
                session["activity"],
                session["seconds"],
                session.get("active_seconds", 0),
                session["steps"],
                session["distance"],
                session_speed_kmh(session) or "",
                session.get("avg_cadence", 0),
                session.get("calories", 0),
                session.get("distance_source", "stride"),
                len(session.get("route") or []),
                session["source"],
            ]
        )
    ui.download(output.getvalue(), "movesense-activity-history.csv")


def refresh_dashboard() -> None:
    if current_page["name"] != "dashboard":
        return
    metrics = all_metrics()
    for key, value in (
        ("activities", str(metrics["activities"])),
        ("steps", f"{metrics['steps']:,}"),
        ("distance", f"{metrics['distance']:.2f} km"),
        ("speed", f"{metrics['avg_speed_kmh']:.1f} km/h" if metrics["avg_speed_kmh"] > 0 else "—"),
    ):
        element = page_refs.get(key)
        if element is not None:
            element.set_text(value)
    recent_rows = page_refs.get("recent_rows")
    if recent_rows is not None:
        count = build_recent_rows(recent_rows)
        count_label = page_refs.get("recent_count")
        if count_label is not None:
            count_label.set_text(f"{count} sessions")
    breakdown = page_refs.get("breakdown")
    if breakdown is not None:
        breakdown.options.update(breakdown_options())
        breakdown.update()


def refresh_monitor() -> None:
    if current_page["name"] not in {"monitor", "recognition"}:
        return
    snapshot = tracker.snapshot()
    refs = page_refs
    live_pill = refs.get("live_pill")
    if live_pill is not None:
        live_pill.set_text(
            "● SESSION ACTIVE" if snapshot["active"] else "● SESSION STOPPED"
        )
    gps_pill = refs.get("gps_pill")
    if gps_pill is not None:
        gps_pill.set_text(f"GPS: {snapshot['gps_status']}")
    for key in ("accel_chart", "gyro_chart"):
        chart = refs.get(key)
        if chart is None:
            continue
        axes = (
            (("X-axis", "x"), ("Y-axis", "y"), ("Z-axis", "z"))
            if key == "accel_chart"
            else (("Gyro X", "alpha"), ("Gyro Y", "beta"), ("Gyro Z", "gamma"))
        )
        chart.options.update(line_chart_options(snapshot["samples"], axes))
        chart.update()
    elapsed = refs.get("elapsed")
    if elapsed is not None:
        elapsed.set_text(format_time(snapshot["seconds"]))
    for axis in ("x", "y", "z", "alpha", "beta", "gamma"):
        label = refs.get(f"axis_{axis}")
        if label is not None:
            label.set_text(f"{snapshot['latest'][axis]:.2f}")
    activity = refs.get("activity")
    if activity is not None:
        activity.set_text(device_activity_text(snapshot["activity"]))
    confidence = refs.get("confidence")
    if confidence is not None:
        intensity = _intensity_label(snapshot)
        confidence.set_text(
            snapshot["last_error"]
            or f"Intensity: {intensity} · {snapshot['cadence']:.0f} spm · {snapshot['speed_kmh']:.1f} km/h"
        )
    error_label = refs.get("sensor_error")
    if error_label is not None:
        error_label.set_text(snapshot["last_error"])
    for key, value in (
        ("steps", str(snapshot["steps"])),
        ("live_distance", f"{snapshot['distance']:.3f} km"),
        ("live_speed", f"{snapshot['speed_kmh']:.1f} km/h"),
        ("live_cadence", f"{snapshot['cadence']:.0f} spm"),
        ("duration", format_time(snapshot["seconds"])),
        ("magnitude", f"{snapshot['magnitude']:.2f}"),
        ("stride_m", f"{snapshot['stride_m']:.2f} m"),
        ("intensity", _intensity_label(snapshot)),
    ):
        label = refs.get(key)
        if label is not None:
            label.set_text(value)


def refresh_maps() -> None:
    if current_page["name"] != "maps":
        return
    _update_map_layers(force_fit=False)


def build_navigation_button(
    label: str,
    page: str,
    icon: str | None = None,
    compact: bool = False,
    accessible_label: str | None = None,
) -> Any:
    button = ui.button(
        label,
        icon=icon,
        on_click=partial(navigate, page),
    ).props("flat")
    button.classes("ms-nav" if not compact else "ms-top-link text-xs")
    if page == current_page["name"]:
        button.classes("ms-nav-active")
    if not compact:
        title = accessible_label or label
        button.props(f'title="{title}" aria-label="{title}"')
    nav_controls.append((button, page))
    return button


with ui.row().classes("w-full min-h-screen no-wrap"):
    with ui.column().classes("ms-sidebar items-center gap-2 p-3 border-r border-gray-900"):
        ui.label("M").classes(
            "grid place-items-center w-10 h-10 rounded-xl bg-lime-5 text-black font-black text-xl mb-4"
        )
        for label, page, icon in (
            ("Overview", "dashboard", "dashboard"),
            ("Live monitoring", "monitor", "show_chart"),
            ("Recognition", "recognition", "sensors"),
            ("Maps", "maps", "map"),
            ("Analytics", "analytics", "bar_chart"),
            ("History", "history", "history"),
            ("Settings", "settings", "settings"),
        ):
            build_navigation_button("", page, icon, accessible_label=label)
    with ui.column().classes("ms-main flex-1 min-w-0 p-4 md:p-7"):
        with ui.element("header").classes("ms-topbar w-full mb-5"):
            with ui.column().classes("ms-brand gap-0"):
                ui.label("MOVEMENT INTELLIGENCE").classes("ms-eyebrow")
                ui.label("MoveSense").classes("ms-brand-name")
            with ui.row().classes("ms-topnav items-center gap-1"):
                for label, page in (
                    ("Dashboard", "dashboard"),
                    ("Activities", "history"),
                    ("Live sensors", "monitor"),
                    ("Maps", "maps"),
                    ("Analytics", "analytics"),
                    ("Settings", "settings"),
                ):
                    build_navigation_button(label, page, compact=True)
            with ui.row().classes("ms-top-actions items-center gap-2"):
                ui.input(
                    placeholder="Search activities",
                    on_change=lambda event: update_search(event.value),
                ).props('dense outlined clearable aria-label="Search activities"').classes("ms-search")
                with ui.row().classes("items-center gap-2 no-wrap"):
                    ui.avatar("U").classes("bg-lime-7 text-black")
                    ui.label(get_profile()["name"]).classes("text-xs")
            page_title = ui.label("Activities").classes("sr-only")
        page_content = ui.column().classes("w-full")
        with page_content:
            render_dashboard()


def update_search(value: str | None) -> None:
    search_term["value"] = value or ""
    rows = page_refs.get("recent_rows")
    if rows is not None:
        count = build_recent_rows(rows)
        count_label = page_refs.get("recent_count")
        if count_label is not None:
            count_label.set_text(f"{count} sessions")


ui.timer(0.5, refresh_monitor)
ui.timer(1.0, refresh_dashboard)
ui.timer(1.5, refresh_maps)


if __name__ in {"__main__", "__mp_main__"}:
    ui.run(
        title="MoveSense | Activity Intelligence",
        host=os.environ.get("MOVESENSE_HOST", "127.0.0.1"),
        port=int(os.environ.get("MOVESENSE_PORT", os.environ.get("PORT", "8000"))),
        reload=False,
        show=False,
    )
