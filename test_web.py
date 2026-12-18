"""Tests for the Flask web dashboard routes in web.py."""

from pathlib import Path

import pytest

from api import (
    APIError,
    AirQualityReading,
    AirQualityResponse,
    CityNotFoundError,
    HourlyAirQuality,
    Location,
)
from storage import load_readings, save_reading
import web


def _fake_response(city: str = "Seoul", aqi: float = 115.0) -> AirQualityResponse:
    """Create a deterministic AirQualityResponse for mocked web route tests."""
    loc = Location(name=city, latitude=37.566, longitude=126.9784, country="South Korea")
    current = AirQualityReading(
        timestamp="2026-12-13T17:00",
        city=city,
        latitude=37.566,
        longitude=126.9784,
        pm2_5=28.5,
        pm10=35.0,
        aqi=aqi,
        level="Unhealthy for sensitive groups",
    )
    hourly = HourlyAirQuality(
        times=["2026-12-13T15:00", "2026-12-13T16:00", "2026-12-13T17:00"],
        pm2_5=[22.0, 25.0, 28.5],
        pm10=[30.0, 32.0, 35.0],
        aqi=[85.0, 98.0, aqi],
    )
    return AirQualityResponse(location=loc, current=current, hourly=hourly)


def test_web_index_renders_city_and_saves_csv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET / should display current air quality metrics and save to history.csv."""
    csv_path = tmp_path / "history.csv"
    monkeypatch.setattr(
        web,
        "get_city_air_quality",
        lambda city, past_hours=24: _fake_response(city, aqi=82.0),
    )

    app = web.create_app(history_path=csv_path, config_path=tmp_path / "missing.json")
    client = app.test_client()

    resp = client.get("/?city=Seoul&hours=24&alert=100")
    html = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert "Seoul, South Korea" in html
    assert "82" in html
    assert "28.5" in html
    assert "What this means for you" in html
    assert "Best time to go outside today:" in html
    assert "5:00 PM" in html
    assert "Why use airwatch?" in html
    assert "Auto-refresh every" in html
    assert "Warn me when AQI is above" in html
    assert "Lat " not in html
    assert "Lon " not in html

    saved, _ = load_readings(csv_path)
    assert len(saved) == 1
    assert saved[0].aqi == 82.0


def test_web_unknown_city_returns_404_with_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET / for an unknown city should show a friendly spelling message."""
    monkeypatch.setattr(
        web,
        "get_city_air_quality",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            CityNotFoundError("Unknown city 'Atlantis'. Please check the spelling and try again.")
        ),
    )

    app = web.create_app(history_path=tmp_path / "history.csv")
    client = app.test_client()

    resp = client.get("/?city=Atlantis")
    html = resp.get_data(as_text=True)

    assert resp.status_code == 404
    assert "check the spelling" in html


def test_web_offline_fallback_displays_old_saved_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When offline, GET / should fall back to history.csv and label old saved data."""
    csv_path = tmp_path / "history.csv"
    save_reading(_fake_response("Seoul", aqi=64.0).current, path=csv_path)

    monkeypatch.setattr(
        web,
        "get_city_air_quality",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(APIError("No internet.")),
    )

    app = web.create_app(history_path=csv_path)
    client = app.test_client()

    resp = client.get("/?city=Seoul")
    html = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert "OLD SAVED DATA" in html
    assert "64" in html


def test_web_api_air_json_and_alert_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /api/air should return JSON metrics and trigger alert when AQI > threshold."""
    monkeypatch.setattr(
        web,
        "get_city_air_quality",
        lambda city, past_hours=24: _fake_response(city, aqi=140.0),
    )

    app = web.create_app(history_path=tmp_path / "history.csv")
    client = app.test_client()

    resp = client.get("/api/air?city=Seoul&hours=24&alert=100")
    data = resp.get_json()

    assert resp.status_code == 200
    assert data["aqi"] == 140
    assert data["alert_triggered"] is True
    assert data["banner_text"]
    assert len(data["guidance"]) == 4
    assert data["best_time"]["time_label"] == "3:00 PM"
    assert len(data["history"]) == 1


def test_find_best_outdoor_time_picks_lowest_today_hour() -> None:
    """find_best_outdoor_time should pick the lowest-AQI hour on the current date."""
    hourly = HourlyAirQuality(
        times=[
            "2026-12-12T23:00",
            "2026-12-13T06:00",
            "2026-12-13T12:00",
            "2026-12-13T17:00",
        ],
        pm2_5=[5.0, 10.0, 20.0, 15.0],
        pm10=[8.0, 12.0, 24.0, 18.0],
        aqi=[15.0, 28.0, 65.0, 42.0],
    )

    best = web.find_best_outdoor_time(hourly, "2026-12-13T17:00")
    assert best is not None
    assert best["time_label"] == "6:00 AM"
    assert best["aqi"] == 28
    assert "6:00 AM" in str(best["text"])


def test_web_chart_png_returns_image_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /chart.png should return a valid PNG image response."""
    monkeypatch.setattr(
        web,
        "get_city_air_quality",
        lambda city, past_hours=24: _fake_response(city, aqi=95.0),
    )

    app = web.create_app(history_path=tmp_path / "history.csv")
    client = app.test_client()

    resp = client.get("/chart.png?city=Seoul&hours=24")
    assert resp.status_code == 200
    assert resp.mimetype == "image/png"
    assert resp.data.startswith(b"\x89PNG")
