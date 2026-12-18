"""Tests for CLI commands, offline fallback, charts, and watcher thread."""

from pathlib import Path

import pytest

import airwatch
from api import (
    APIError,
    AirQualityReading,
    AirQualityResponse,
    CityNotFoundError,
    HourlyAirQuality,
    Location,
)
from charts import create_air_quality_chart
from storage import load_readings, save_reading
from watcher import run_watch


def _fake_response(city: str = "Seoul", aqi: float = 115.0) -> AirQualityResponse:
    """Create a deterministic AirQualityResponse for mocked CLI/watcher tests."""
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


def test_no_arguments_shows_friendly_menu(capsys: pytest.CaptureFixture[str]) -> None:
    """Running airwatch.py with no arguments should print a welcome menu and exit 0."""
    exit_code = airwatch.main([])
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "airwatch" in captured.out
    assert "Available commands:" in captured.out


def test_now_unknown_city_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Unknown cities should show a spelling suggestion and exit with code 1."""
    monkeypatch.setattr(
        airwatch,
        "get_city_air_quality",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            CityNotFoundError("Unknown city 'Xyz'. Please check the spelling and try again.")
        ),
    )

    exit_code = airwatch.main(["now", "Xyz"])
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "check the spelling" in captured.out


def test_now_offline_fallback_uses_saved_csv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When the API fails, 'now' should display saved CSV data labeled as old data."""
    csv_path = tmp_path / "history.csv"
    save_reading(_fake_response("Seoul", aqi=64.0).current, path=csv_path)

    monkeypatch.setattr(
        airwatch,
        "get_city_air_quality",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(APIError("No internet.")),
    )

    exit_code = airwatch.handle_now("Seoul", history_path=csv_path)
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "OLD SAVED DATA" in captured.out
    assert "Seoul" in captured.out
    assert "64" in captured.out


def test_now_offline_without_saved_data_exits_nonzero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When offline and no saved data exists, 'now' must exit with non-zero code."""
    csv_path = tmp_path / "history.csv"
    monkeypatch.setattr(
        airwatch,
        "get_city_air_quality",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(APIError("No internet.")),
    )

    exit_code = airwatch.handle_now("Seoul", history_path=csv_path)
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "No saved readings found" in captured.out


@pytest.mark.parametrize(
    "argv",
    [
        ["watch", "Seoul", "--interval", "0"],
        ["watch", "Seoul", "--interval", "-5"],
        ["watch", "Seoul", "--alert", "-1"],
        ["chart", "Seoul", "--hours", "0"],
        ["chart", "Seoul", "--hours", "-10"],
    ],
)
def test_invalid_numeric_flags_fail_cleanly(argv: list[str]) -> None:
    """Non-positive interval/hours and negative alert should fail argparse validation."""
    with pytest.raises(SystemExit) as exc_info:
        airwatch.main(argv)
    assert exc_info.value.code != 0


def test_create_chart_writes_png(tmp_path: Path) -> None:
    """create_air_quality_chart should write a valid non-empty PNG file."""
    response = _fake_response("Seoul", aqi=115.0)
    out_file = tmp_path / "seoul_24h.png"

    saved = create_air_quality_chart(response, hours=24, output_path=out_file)
    assert saved == out_file
    assert saved.exists()
    assert saved.stat().st_size > 1000


def test_watcher_thread_queue_alerts_and_csv_save(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """run_watch should collect worker readings via Queue, alert, and save on main thread."""
    csv_path = tmp_path / "history.csv"
    loc = Location(name="Seoul", latitude=37.566, longitude=126.9784, country="South Korea")

    summary = run_watch(
        location=loc,
        interval_minutes=1.0,
        alert_threshold=100.0,
        history_path=csv_path,
        use_color=False,
        fetch_fn=lambda _loc: _fake_response("Seoul", aqi=125.0),
        max_cycles=1,
    )
    captured = capsys.readouterr()

    assert summary.readings_saved == 1
    assert summary.alerts_triggered == 1
    assert summary.max_aqi == 125.0
    assert "ALERT:" in captured.out
    assert "Watch Summary" in captured.out

    saved_rows, _ = load_readings(csv_path)
    assert len(saved_rows) == 1
    assert saved_rows[0].aqi == 125.0
