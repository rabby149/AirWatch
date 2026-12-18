"""Flask web dashboard for airwatch."""

import argparse
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
import threading
import webbrowser

from flask import Flask, Response, jsonify, render_template, request

from api import (
    APIError,
    AirQualityReading,
    CityNotFoundError,
    HourlyAirQuality,
    get_city_air_quality,
)
from charts import (
    build_chart_path,
    create_air_quality_chart_bytes,
    response_from_cached_readings,
)
from levels import (
    classify_aqi,
    get_banner_summary,
    get_daily_guidance,
    get_level_bands,
)
from storage import (
    CONFIG_FILE,
    HISTORY_FILE,
    get_latest_reading,
    load_config,
    load_readings,
    save_reading,
)

# Prevent concurrent browser requests from writing to history.csv at the same time.
_csv_lock = threading.Lock()

QUICK_CITIES = ("Seoul", "Tokyo", "New York", "London", "Paris")


def _parse_positive_int(raw: str | None, default: int, minimum: int = 1, maximum: int = 168) -> int:
    """Parse an integer query parameter within [minimum, maximum], or return default."""
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def _parse_non_negative_float(raw: str | None, default: float) -> float:
    """Parse a non-negative float query parameter, or return default."""
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value >= 0 else default


def _format_friendly_time(iso_timestamp: str) -> str:
    """Format an ISO timestamp into plain words such as '4:00 PM'."""
    try:
        dt = datetime.fromisoformat(iso_timestamp)
        hour_12 = dt.strftime("%I:%M %p").lstrip("0")
        return hour_12
    except ValueError:
        return iso_timestamp


def _format_friendly_datetime(iso_timestamp: str) -> str:
    """Format an ISO timestamp into a readable date and time."""
    try:
        dt = datetime.fromisoformat(iso_timestamp)
        day = str(dt.day)
        hour_12 = dt.strftime("%I:%M %p").lstrip("0")
        return f"{dt.strftime('%b')} {day}, {dt.year} at {hour_12}"
    except ValueError:
        return iso_timestamp


def find_best_outdoor_time(
    hourly: HourlyAirQuality | None,
    reference_timestamp: str,
) -> dict[str, object] | None:
    """Find the hour with the lowest AQI today and return a plain-English summary."""
    if hourly is None or not hourly.times or not hourly.aqi:
        return None

    target_date = reference_timestamp[:10] if len(reference_timestamp) >= 10 else ""
    today_pairs: list[tuple[str, float]] = []
    all_pairs: list[tuple[str, float]] = []

    for ts, val in zip(hourly.times, hourly.aqi):
        if val is None:
            continue
        numeric = float(val)
        all_pairs.append((ts, numeric))
        if target_date and ts.startswith(target_date):
            today_pairs.append((ts, numeric))

    candidates = today_pairs if today_pairs else all_pairs
    if not candidates:
        return None

    best_ts, best_aqi = min(candidates, key=lambda item: item[1])
    best_info = classify_aqi(best_aqi)
    time_label = _format_friendly_time(best_ts)
    rounded_aqi = round(best_aqi)

    if today_pairs:
        text = f"Around {time_label} looks cleanest today (AQI {rounded_aqi} — {best_info.name})."
    else:
        text = f"Around {time_label} had the cleanest air recently (AQI {rounded_aqi} — {best_info.name})."

    return {
        "timestamp": best_ts,
        "time_label": time_label,
        "aqi": rounded_aqi,
        "level": best_info.name,
        "emoji": best_info.emoji,
        "text": text,
    }


def _save_reading_safe(reading: AirQualityReading, history_path: Path) -> None:
    """Save a reading to history.csv safely under a thread lock."""
    with _csv_lock:
        save_reading(reading, path=history_path)


def _recent_history_rows(history_path: Path, limit: int = 10) -> list[dict[str, object]]:
    """Return the most recent saved readings in reverse chronological order."""
    with _csv_lock:
        readings, _ = load_readings(history_path)
    return [asdict(item) for item in reversed(readings[-limit:])]


def _fetch_city_snapshot(
    city: str,
    hours: int,
    history_path: Path,
) -> tuple[AirQualityReading | None, HourlyAirQuality | None, str, bool, str | None, int]:
    """Fetch current and hourly air quality for a city with offline CSV fallback.

    Returns (reading, hourly, display_name, is_cached, error_message, http_status).
    """
    cleaned = city.strip()
    if not cleaned:
        return None, None, "", False, "Please enter a city name.", 400

    try:
        response = get_city_air_quality(cleaned, past_hours=hours)
        _save_reading_safe(response.current, history_path)
        return response.current, response.hourly, response.location.display_name, False, None, 200
    except CityNotFoundError as exc:
        return None, None, cleaned, False, str(exc), 404
    except APIError as exc:
        with _csv_lock:
            cached = get_latest_reading(cleaned, path=history_path)
        if cached is not None:
            return cached, None, cached.city, True, str(exc), 200
        return (
            None,
            None,
            cleaned,
            False,
            f"{exc} No saved history was found for '{cleaned}'.",
            503,
        )


def _reading_payload(
    reading: AirQualityReading,
    hourly: HourlyAirQuality | None,
    display_name: str,
    alert_threshold: float,
    is_cached: bool,
) -> dict[str, object]:
    """Build a JSON/template-friendly dictionary from an AirQualityReading."""
    level_info = classify_aqi(reading.aqi)
    guidance_items = [
        {"activity": item.activity, "status": item.status, "summary": item.summary}
        for item in get_daily_guidance(reading.aqi)
    ]
    return {
        "city": reading.city,
        "display_name": display_name,
        "timestamp": reading.timestamp,
        "friendly_time": _format_friendly_datetime(reading.timestamp),
        "pm2_5": round(reading.pm2_5, 1),
        "pm10": round(reading.pm10, 1),
        "aqi": round(reading.aqi),
        "level": level_info.name,
        "emoji": level_info.emoji,
        "advice": level_info.advice,
        "banner_text": get_banner_summary(reading.aqi),
        "band_color": level_info.band_color,
        "guidance": guidance_items,
        "best_time": find_best_outdoor_time(hourly, reading.timestamp),
        "alert_triggered": reading.aqi > alert_threshold,
        "is_cached": is_cached,
    }


def create_app(
    history_path: Path = HISTORY_FILE,
    config_path: Path = CONFIG_FILE,
) -> Flask:
    """Create and configure the Flask web application."""
    flask_app = Flask(__name__)

    @flask_app.get("/")
    def index() -> tuple[str, int] | str:
        """Render the main airwatch web dashboard."""
        config = load_config(config_path)
        default_city = str(config.get("default_city") or "Seoul")
        default_alert = float(config.get("alert_threshold") or 100.0)
        default_interval = float(config.get("interval") or 30.0)

        city = (request.args.get("city") or default_city).strip()
        hours = _parse_positive_int(request.args.get("hours"), default=24)
        alert_threshold = _parse_non_negative_float(
            request.args.get("alert"),
            default=default_alert,
        )

        reading, hourly, display_name, is_cached, error_message, status = _fetch_city_snapshot(
            city=city,
            hours=hours,
            history_path=history_path,
        )

        card = (
            _reading_payload(reading, hourly, display_name, alert_threshold, is_cached)
            if reading is not None
            else None
        )
        history_rows = _recent_history_rows(history_path, limit=10)

        html = render_template(
            "index.html",
            city=city,
            hours=hours,
            alert_threshold=int(alert_threshold)
            if alert_threshold.is_integer()
            else alert_threshold,
            interval=default_interval,
            card=card,
            error_message=error_message,
            is_cached=is_cached,
            history_rows=history_rows,
            quick_cities=QUICK_CITIES,
            bands=get_level_bands(),
        )
        return html, status

    @flask_app.get("/api/air")
    def api_air() -> tuple[Response, int] | Response:
        """Return live air quality JSON for the dashboard auto-refresh mode."""
        config = load_config(config_path)
        default_city = str(config.get("default_city") or "Seoul")
        default_alert = float(config.get("alert_threshold") or 100.0)

        city = (request.args.get("city") or default_city).strip()
        hours = _parse_positive_int(request.args.get("hours"), default=24)
        alert_threshold = _parse_non_negative_float(
            request.args.get("alert"),
            default=default_alert,
        )

        reading, hourly, display_name, is_cached, error_message, status = _fetch_city_snapshot(
            city=city,
            hours=hours,
            history_path=history_path,
        )
        history_rows = _recent_history_rows(history_path, limit=10)

        if reading is None:
            return jsonify({"error": error_message, "history": history_rows}), status

        payload = _reading_payload(reading, hourly, display_name, alert_threshold, is_cached)
        payload["notice"] = error_message if is_cached else None
        payload["history"] = history_rows
        return jsonify(payload), 200

    @flask_app.get("/chart.png")
    def chart_png() -> Response:
        """Generate and serve the PNG air quality trend chart for a city."""
        config = load_config(config_path)
        default_city = str(config.get("default_city") or "Seoul")
        city = (request.args.get("city") or default_city).strip()
        hours = _parse_positive_int(request.args.get("hours"), default=24)

        try:
            response = get_city_air_quality(city, past_hours=hours)
            png_bytes = create_air_quality_chart_bytes(response, hours=hours)
            filename = build_chart_path(response.location.name, hours).name
            return Response(
                png_bytes,
                mimetype="image/png",
                headers={
                    "Content-Disposition": f'inline; filename="{filename}"',
                    "Cache-Control": "no-store",
                },
            )
        except CityNotFoundError as exc:
            return Response(str(exc), status=404, mimetype="text/plain")
        except APIError:
            with _csv_lock:
                all_readings, _ = load_readings(history_path)
            city_readings = [
                r for r in all_readings if r.city.strip().lower() == city.lower()
            ]
            if city_readings:
                cached_response = response_from_cached_readings(city, city_readings)
                png_bytes = create_air_quality_chart_bytes(
                    cached_response,
                    hours=hours,
                    is_cached=True,
                )
                return Response(
                    png_bytes,
                    mimetype="image/png",
                    headers={"Cache-Control": "no-store"},
                )
            return Response(
                "Chart unavailable offline with no saved history.",
                status=503,
                mimetype="text/plain",
            )

    @flask_app.get("/health")
    def health() -> Response:
        """Simple health-check endpoint."""
        return jsonify({"status": "ok"})

    return flask_app


app = create_app()


def run_web_server(
    host: str = "127.0.0.1",
    port: int = 8080,
    open_browser: bool = False,
) -> None:
    """Start the local airwatch Flask web server."""
    url = f"http://localhost:{port}"
    print(f"airwatch web dashboard running at {url} (Press Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port, debug=False, use_reloader=False)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for launching the airwatch web server."""
    parser = argparse.ArgumentParser(
        prog="web.py",
        description="Run the airwatch Air Quality Dashboard website.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host interface (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Port number (default: 8080)")
    parser.add_argument(
        "--open",
        action="store_true",
        help="Automatically open the dashboard in your default browser.",
    )
    args = parser.parse_args(argv)
    run_web_server(host=args.host, port=args.port, open_browser=args.open)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
