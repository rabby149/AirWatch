"""Tests for Open-Meteo API client, retries, and error handling."""

from typing import Any
from unittest.mock import Mock

import pytest
import requests

from api import APIError, CityNotFoundError, Location, fetch_air_quality, geocode_city


def _mock_response(status_code: int = 200, payload: dict[str, Any] | None = None) -> Mock:
    """Build a mock requests.Response object."""
    resp = Mock()
    resp.status_code = status_code
    resp.json.return_value = payload if payload is not None else {}
    resp.raise_for_status = Mock()
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(
            f"HTTP {status_code}",
            response=resp,
        )
    return resp


def test_geocode_city_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """geocode_city should parse coordinates from the first geocoding result."""
    mock_get = Mock(
        return_value=_mock_response(
            200,
            {
                "results": [
                    {
                        "name": "Seoul",
                        "latitude": 37.566,
                        "longitude": 126.9784,
                        "country": "South Korea",
                        "admin1": "Seoul",
                    }
                ]
            },
        )
    )
    monkeypatch.setattr("api.requests.get", mock_get)

    location = geocode_city("Seoul", retry_delay=0)
    assert location.name == "Seoul"
    assert location.latitude == pytest.approx(37.566)
    assert location.longitude == pytest.approx(126.9784)
    assert location.display_name == "Seoul, South Korea"


def test_geocode_unknown_city_raises_city_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty geocoding response should raise CityNotFoundError."""
    mock_get = Mock(return_value=_mock_response(200, {"generationtime_ms": 0.1}))
    monkeypatch.setattr("api.requests.get", mock_get)

    with pytest.raises(CityNotFoundError, match="check the spelling"):
        geocode_city("AtlantisXYZ", retry_delay=0)


def test_api_retries_twice_and_raises_on_persistent_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Network errors should be retried twice (3 total attempts) before raising APIError."""
    mock_get = Mock(side_effect=requests.ConnectionError("No internet"))
    monkeypatch.setattr("api.requests.get", mock_get)

    with pytest.raises(APIError, match="multiple attempts"):
        geocode_city("Seoul", retries=2, retry_delay=0)

    assert mock_get.call_count == 3


def test_api_recovers_on_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """A transient failure followed by a 200 OK response should succeed."""
    mock_get = Mock(
        side_effect=[
            requests.Timeout("Timed out"),
            _mock_response(
                200,
                {
                    "results": [
                        {
                            "name": "Seoul",
                            "latitude": 37.566,
                            "longitude": 126.9784,
                            "country": "South Korea",
                        }
                    ]
                },
            ),
        ]
    )
    monkeypatch.setattr("api.requests.get", mock_get)

    location = geocode_city("Seoul", retries=2, retry_delay=0)
    assert location.name == "Seoul"
    assert mock_get.call_count == 2


def test_fetch_air_quality_parses_current_and_hourly(monkeypatch: pytest.MonkeyPatch) -> None:
    """fetch_air_quality should parse current readings and trim hourly arrays."""
    mock_get = Mock(
        return_value=_mock_response(
            200,
            {
                "current": {
                    "time": "2026-12-13T17:00",
                    "pm2_5": 20.0,
                    "pm10": 25.5,
                    "us_aqi": 102,
                },
                "hourly": {
                    "time": [
                        "2026-12-13T15:00",
                        "2026-12-13T16:00",
                        "2026-12-13T17:00",
                    ],
                    "pm2_5": [22.0, 21.0, 20.0],
                    "pm10": [28.0, 26.0, 25.5],
                    "us_aqi": [105, 103, 102],
                },
            },
        )
    )
    monkeypatch.setattr("api.requests.get", mock_get)

    loc = Location(name="Seoul", latitude=37.566, longitude=126.9784, country="South Korea")
    result = fetch_air_quality(loc, past_hours=2, retry_delay=0)

    assert result.current.aqi == 102.0
    assert result.current.level == "Unhealthy for sensitive groups"
    assert len(result.hourly.times) == 2
    assert result.hourly.times[-1] == "2026-12-13T17:00"
