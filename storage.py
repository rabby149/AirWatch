"""CSV history persistence and optional JSON configuration loading."""

import csv
import json
from pathlib import Path
from typing import Any

from api import AirQualityReading

HISTORY_FILE = Path("history.csv")
CONFIG_FILE = Path("config.json")
CSV_COLUMNS = ["timestamp", "city", "lat", "lon", "pm2_5", "pm10", "aqi", "level"]


def _has_valid_header(path: Path) -> bool:
    """Return True if the CSV file starts with the expected column header."""
    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, None)
            return header == CSV_COLUMNS
    except (OSError, UnicodeDecodeError, csv.Error):
        return False


def ensure_history_file(path: Path = HISTORY_FILE) -> bool:
    """Create history.csv with headers if missing, or repair a corrupted file.

    Returns True if an existing corrupted file had to be backed up and recreated.
    """
    if path.exists() and path.stat().st_size > 0:
        if _has_valid_header(path):
            return False

        # Preserve corrupted data in a .bak file before recreating a clean CSV.
        backup_path = path.with_suffix(path.suffix + ".bak")
        try:
            path.replace(backup_path)
        except OSError:
            pass
        repaired = True
    else:
        repaired = False

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_COLUMNS)
    return repaired


def save_reading(reading: AirQualityReading, path: Path = HISTORY_FILE) -> bool:
    """Append a single AirQualityReading to the CSV history file.

    Should only be called from the main thread. Returns True if a corrupted
    file was backed up and reset before writing.
    """
    repaired = ensure_history_file(path)
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                reading.timestamp,
                reading.city,
                f"{reading.latitude:.4f}",
                f"{reading.longitude:.4f}",
                f"{reading.pm2_5:.2f}",
                f"{reading.pm10:.2f}",
                f"{reading.aqi:.0f}",
                reading.level,
            ]
        )
    return repaired


def load_readings(path: Path = HISTORY_FILE) -> tuple[list[AirQualityReading], int]:
    """Read valid AirQualityReading rows from history.csv.

    Skips corrupted or incomplete rows gracefully and returns
    (readings, skipped_row_count).
    """
    if not path.exists() or path.stat().st_size == 0:
        return [], 0

    readings: list[AirQualityReading] = []
    skipped = 0

    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or list(reader.fieldnames) != CSV_COLUMNS:
                return [], 1

            for row in reader:
                try:
                    if not row or any(row.get(col) in (None, "") for col in CSV_COLUMNS):
                        skipped += 1
                        continue
                    readings.append(
                        AirQualityReading(
                            timestamp=str(row["timestamp"]),
                            city=str(row["city"]),
                            latitude=float(row["lat"]),
                            longitude=float(row["lon"]),
                            pm2_5=float(row["pm2_5"]),
                            pm10=float(row["pm10"]),
                            aqi=float(row["aqi"]),
                            level=str(row["level"]),
                        )
                    )
                except (KeyError, TypeError, ValueError):
                    skipped += 1
    except (OSError, UnicodeDecodeError, csv.Error):
        return [], 1

    return readings, skipped


def get_latest_reading(city: str, path: Path = HISTORY_FILE) -> AirQualityReading | None:
    """Return the most recent saved reading for the given city, or None."""
    target = city.strip().lower()
    if not target:
        return None

    readings, _ = load_readings(path)
    for reading in reversed(readings):
        if reading.city.strip().lower() == target:
            return reading
    return None


def load_config(path: Path = CONFIG_FILE) -> dict[str, Any]:
    """Load optional defaults from config.json, ignoring missing or invalid files."""
    defaults: dict[str, Any] = {
        "default_city": None,
        "alert_threshold": 100.0,
        "interval": 30.0,
    }
    if not path.exists():
        return defaults

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaults

    if not isinstance(raw, dict):
        return defaults

    if isinstance(raw.get("default_city"), str) and raw["default_city"].strip():
        defaults["default_city"] = raw["default_city"].strip()

    for key in ("alert_threshold", "interval"):
        val = raw.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
            defaults[key] = float(val)

    return defaults
