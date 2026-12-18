"""Tests for CSV persistence, corrupted file handling, and config loading."""

from pathlib import Path

from api import AirQualityReading
from storage import (
    CSV_COLUMNS,
    get_latest_reading,
    load_config,
    load_readings,
    save_reading,
)


def _sample_reading(
    city: str = "Seoul",
    timestamp: str = "2026-12-13T17:00",
    aqi: float = 72.0,
) -> AirQualityReading:
    """Create a sample AirQualityReading for storage tests."""
    return AirQualityReading(
        timestamp=timestamp,
        city=city,
        latitude=37.566,
        longitude=126.9784,
        pm2_5=18.4,
        pm10=24.1,
        aqi=aqi,
        level="Moderate",
    )


def test_save_creates_missing_csv_and_reads_back(tmp_path: Path) -> None:
    """Saving to a missing history.csv should create headers and store the row."""
    csv_path = tmp_path / "history.csv"
    repaired = save_reading(_sample_reading(), path=csv_path)

    assert repaired is False
    assert csv_path.exists()

    lines = csv_path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(CSV_COLUMNS)
    assert len(lines) == 2

    readings, skipped = load_readings(csv_path)
    assert skipped == 0
    assert len(readings) == 1
    assert readings[0].city == "Seoul"
    assert readings[0].aqi == 72.0


def test_get_latest_reading_case_insensitive(tmp_path: Path) -> None:
    """get_latest_reading should return the newest reading matching the city name."""
    csv_path = tmp_path / "history.csv"
    save_reading(_sample_reading("Seoul", "2026-12-13T15:00", 55.0), path=csv_path)
    save_reading(_sample_reading("Tokyo", "2026-12-13T16:00", 30.0), path=csv_path)
    save_reading(_sample_reading("Seoul", "2026-12-13T17:00", 88.0), path=csv_path)

    latest = get_latest_reading("seoul", path=csv_path)
    assert latest is not None
    assert latest.timestamp == "2026-12-13T17:00"
    assert latest.aqi == 88.0
    assert get_latest_reading("Paris", path=csv_path) is None


def test_corrupted_csv_header_is_backed_up_and_repaired(tmp_path: Path) -> None:
    """A corrupted CSV header should not crash reads or writes."""
    csv_path = tmp_path / "history.csv"
    csv_path.write_text("not,a,valid,header\ngarbage,data\n", encoding="utf-8")

    readings, skipped = load_readings(csv_path)
    assert readings == []
    assert skipped == 1

    repaired = save_reading(_sample_reading(), path=csv_path)
    assert repaired is True
    assert csv_path.with_suffix(".csv.bak").exists()

    recovered, skipped_after = load_readings(csv_path)
    assert skipped_after == 0
    assert len(recovered) == 1


def test_corrupted_csv_row_is_skipped_gracefully(tmp_path: Path) -> None:
    """Malformed rows inside an otherwise valid CSV should be skipped cleanly."""
    csv_path = tmp_path / "history.csv"
    csv_path.write_text(
        "timestamp,city,lat,lon,pm2_5,pm10,aqi,level\n"
        "2026-12-13T16:00,Seoul,37.5660,126.9784,bad_number,21.0,80,Moderate\n"
        "2026-12-13T17:00,Seoul,37.5660,126.9784,20.0,22.0,95,Moderate\n",
        encoding="utf-8",
    )

    readings, skipped = load_readings(csv_path)
    assert skipped == 1
    assert len(readings) == 1
    assert readings[0].aqi == 95.0


def test_load_config_handles_valid_and_invalid_json(tmp_path: Path) -> None:
    """load_config should apply valid values and fall back safely on broken JSON."""
    missing = load_config(tmp_path / "missing.json")
    assert missing["interval"] == 30.0

    broken_path = tmp_path / "broken.json"
    broken_path.write_text("{not valid json", encoding="utf-8")
    broken = load_config(broken_path)
    assert broken["alert_threshold"] == 100.0

    valid_path = tmp_path / "config.json"
    valid_path.write_text(
        '{"default_city": "Busan", "alert_threshold": 120, "interval": 15}',
        encoding="utf-8",
    )
    valid = load_config(valid_path)
    assert valid["default_city"] == "Busan"
    assert valid["alert_threshold"] == 120.0
    assert valid["interval"] == 15.0
