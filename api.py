"""Open-Meteo API client for geocoding cities and fetching air quality data."""

from dataclasses import dataclass
import time
from typing import Any

import requests

from levels import classify_aqi

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

DEFAULT_TIMEOUT = 10.0
DEFAULT_RETRIES = 2
DEFAULT_RETRY_DELAY = 1.0


class AirWatchError(Exception):
    """Base exception for user-facing errors in airwatch."""


class CityNotFoundError(AirWatchError):
    """Raised when the geocoding service finds no matching city."""


class APIError(AirWatchError):
    """Raised when Open-Meteo cannot be reached or returns an invalid response."""


@dataclass(frozen=True)
class Location:
    """Geographic coordinates and display metadata for a city."""

    name: str
    latitude: float
    longitude: float
    country: str = ""
    admin1: str = ""

    @property
    def display_name(self) -> str:
        """Return a readable city label such as 'Seoul, South Korea'."""
        parts = [self.name]
        if self.admin1 and self.admin1.lower() != self.name.lower():
            parts.append(self.admin1)
        if self.country:
            parts.append(self.country)
        return ", ".join(parts)


@dataclass(frozen=True)
class AirQualityReading:
    """A single point-in-time air quality measurement."""

    timestamp: str
    city: str
    latitude: float
    longitude: float
    pm2_5: float
    pm10: float
    aqi: float
    level: str


@dataclass(frozen=True)
class HourlyAirQuality:
    """Hourly air quality time series returned by Open-Meteo."""

    times: list[str]
    pm2_5: list[float | None]
    pm10: list[float | None]
    aqi: list[float | None]


@dataclass(frozen=True)
class AirQualityResponse:
    """Combined current reading and hourly series for a location."""

    location: Location
    current: AirQualityReading
    hourly: HourlyAirQuality


def _request_json(
    url: str,
    params: dict[str, Any],
    retries: int = DEFAULT_RETRIES,
    timeout: float = DEFAULT_TIMEOUT,
    retry_delay: float = DEFAULT_RETRY_DELAY,
) -> dict[str, Any]:
    """Send a GET request and return parsed JSON, retrying transient failures."""
    last_error: Exception | None = None
    attempts = max(1, retries + 1)

    for attempt in range(attempts):
        try:
            response = requests.get(url, params=params, timeout=timeout)
            if response.status_code >= 500 or response.status_code == 429:
                raise requests.HTTPError(
                    f"Server returned HTTP {response.status_code}",
                    response=response,
                )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise APIError("Unexpected response format from Open-Meteo.")
            return data
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None
            # Do not retry client errors (4xx except 429) because retrying will not fix them.
            if status is not None and 400 <= status < 500 and status != 429:
                raise APIError(f"Open-Meteo rejected the request (HTTP {status}).") from exc
            last_error = exc
        except (requests.RequestException, ValueError) as exc:
            last_error = exc

        if attempt < attempts - 1 and retry_delay > 0:
            time.sleep(retry_delay)

    raise APIError(
        "Could not connect to Open-Meteo after multiple attempts. "
        "Please check your internet connection."
    ) from last_error


def _latest_non_null(values: list[float | None], default: float = 0.0) -> float:
    """Return the last non-None numeric value in a list, or default if all are None."""
    for value in reversed(values):
        if value is not None:
            return float(value)
    return default


def _to_float_or_none(value: Any) -> float | None:
    """Convert a JSON value to float, returning None when missing or non-numeric."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def geocode_city(
    city: str,
    retries: int = DEFAULT_RETRIES,
    timeout: float = DEFAULT_TIMEOUT,
    retry_delay: float = DEFAULT_RETRY_DELAY,
) -> Location:
    """Look up latitude and longitude for a city name using Open-Meteo Geocoding."""
    cleaned = city.strip()
    if not cleaned:
        raise CityNotFoundError("Please enter a non-empty city name.")

    params = {
        "name": cleaned,
        "count": 1,
        "language": "en",
        "format": "json",
    }
    data = _request_json(
        GEOCODING_URL,
        params=params,
        retries=retries,
        timeout=timeout,
        retry_delay=retry_delay,
    )

    results = data.get("results") or []
    if not results:
        raise CityNotFoundError(
            f"Unknown city '{cleaned}'. Please check the spelling and try again."
        )

    match = results[0]
    try:
        return Location(
            name=str(match["name"]),
            latitude=float(match["latitude"]),
            longitude=float(match["longitude"]),
            country=str(match.get("country") or ""),
            admin1=str(match.get("admin1") or ""),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise APIError("Geocoding response was missing location coordinates.") from exc


def fetch_air_quality(
    location: Location,
    past_hours: int = 24,
    retries: int = DEFAULT_RETRIES,
    timeout: float = DEFAULT_TIMEOUT,
    retry_delay: float = DEFAULT_RETRY_DELAY,
) -> AirQualityResponse:
    """Fetch current and recent hourly air quality metrics for a Location."""
    params = {
        "latitude": location.latitude,
        "longitude": location.longitude,
        "current": "pm2_5,pm10,us_aqi",
        "hourly": "pm2_5,pm10,us_aqi",
        "past_hours": max(1, int(past_hours)),
        "forecast_hours": 1,
        "timezone": "auto",
    }
    data = _request_json(
        AIR_QUALITY_URL,
        params=params,
        retries=retries,
        timeout=timeout,
        retry_delay=retry_delay,
    )

    hourly_raw = data.get("hourly") or {}
    times = [str(item) for item in (hourly_raw.get("time") or [])]
    pm2_5_series = [_to_float_or_none(v) for v in (hourly_raw.get("pm2_5") or [])]
    pm10_series = [_to_float_or_none(v) for v in (hourly_raw.get("pm10") or [])]
    aqi_series = [_to_float_or_none(v) for v in (hourly_raw.get("us_aqi") or [])]

    current_raw = data.get("current") or {}
    pm2_5_val = _to_float_or_none(current_raw.get("pm2_5"))
    pm10_val = _to_float_or_none(current_raw.get("pm10"))
    aqi_val = _to_float_or_none(current_raw.get("us_aqi"))

    # Fall back to the latest non-null hourly value if a current field is missing.
    if pm2_5_val is None:
        pm2_5_val = _latest_non_null(pm2_5_series)
    if pm10_val is None:
        pm10_val = _latest_non_null(pm10_series)
    if aqi_val is None:
        aqi_val = _latest_non_null(aqi_series)

    timestamp = str(current_raw.get("time") or (times[-1] if times else ""))
    if not timestamp:
        raise APIError("Air quality response did not include a timestamp or measurements.")

    level_name = classify_aqi(aqi_val).name
    current = AirQualityReading(
        timestamp=timestamp,
        city=location.name,
        latitude=location.latitude,
        longitude=location.longitude,
        pm2_5=pm2_5_val,
        pm10=pm10_val,
        aqi=aqi_val,
        level=level_name,
    )

    # Keep all arrays aligned to the shortest length and trim to the requested window.
    min_len = min(len(times), len(pm2_5_series), len(pm10_series), len(aqi_series))
    keep = max(1, int(past_hours))
    start_idx = max(0, min_len - keep)

    hourly = HourlyAirQuality(
        times=times[start_idx:min_len],
        pm2_5=pm2_5_series[start_idx:min_len],
        pm10=pm10_series[start_idx:min_len],
        aqi=aqi_series[start_idx:min_len],
    )
    return AirQualityResponse(location=location, current=current, hourly=hourly)


def get_city_air_quality(
    city: str,
    past_hours: int = 24,
    retries: int = DEFAULT_RETRIES,
    timeout: float = DEFAULT_TIMEOUT,
    retry_delay: float = DEFAULT_RETRY_DELAY,
) -> AirQualityResponse:
    """Resolve a city name and fetch its current and hourly air quality."""
    location = geocode_city(
        city,
        retries=retries,
        timeout=timeout,
        retry_delay=retry_delay,
    )
    return fetch_air_quality(
        location,
        past_hours=past_hours,
        retries=retries,
        timeout=timeout,
        retry_delay=retry_delay,
    )
