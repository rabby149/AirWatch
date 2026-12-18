"""Matplotlib chart generation for recent air quality trends."""

from datetime import datetime
import io
import math
from pathlib import Path
import re

import matplotlib

# Use a non-interactive backend so charts save cleanly without opening a GUI window.
matplotlib.use("Agg")
import matplotlib.dates as mdates
from matplotlib.figure import Figure
import matplotlib.pyplot as plt

from api import AirQualityReading, AirQualityResponse, HourlyAirQuality, Location
from levels import get_level_bands


def slugify_city(city: str) -> str:
    """Convert a city name into a safe lowercase filename prefix."""
    slug = re.sub(r"[^a-z0-9]+", "_", city.strip().lower()).strip("_")
    return slug or "city"


def build_chart_path(city: str, hours: int, output_dir: Path | None = None) -> Path:
    """Build the output PNG path for a city and hour window (e.g., seoul_24h.png)."""
    filename = f"{slugify_city(city)}_{hours}h.png"
    base = output_dir if output_dir is not None else Path(".")
    return base / filename


def _parse_timestamps(raw_times: list[str]) -> list[datetime]:
    """Parse ISO8601 timestamp strings into datetime objects."""
    parsed: list[datetime] = []
    for ts in raw_times:
        parsed.append(datetime.fromisoformat(ts))
    return parsed


def _clean_series(values: list[float | None]) -> list[float]:
    """Convert None entries to NaN so matplotlib skips missing points cleanly."""
    return [float(v) if v is not None else math.nan for v in values]


def response_from_cached_readings(
    city: str,
    readings: list[AirQualityReading],
) -> AirQualityResponse:
    """Build an AirQualityResponse from saved CSV rows for offline charting."""
    latest = readings[-1]
    location = Location(
        name=latest.city or city,
        latitude=latest.latitude,
        longitude=latest.longitude,
    )
    hourly = HourlyAirQuality(
        times=[r.timestamp for r in readings],
        pm2_5=[r.pm2_5 for r in readings],
        pm10=[r.pm10 for r in readings],
        aqi=[r.aqi for r in readings],
    )
    return AirQualityResponse(location=location, current=latest, hourly=hourly)


def _build_chart_figure(
    response: AirQualityResponse,
    hours: int,
    is_cached: bool = False,
) -> Figure:
    """Build and return the matplotlib Figure for US AQI and PM2.5/PM10 trends."""
    times = _parse_timestamps(response.hourly.times)
    if not times:
        raise ValueError("No hourly data points available to plot.")

    aqi_values = _clean_series(response.hourly.aqi)
    pm25_values = _clean_series(response.hourly.pm2_5)
    pm10_values = _clean_series(response.hourly.pm10)

    valid_aqi = [v for v in aqi_values if not math.isnan(v)]
    max_aqi = max(valid_aqi) if valid_aqi else 100.0
    y_top = max(160.0, max_aqi * 1.15)

    fig, (ax_aqi, ax_pm) = plt.subplots(
        2,
        1,
        figsize=(11, 7),
        sharex=True,
        gridspec_kw={"height_ratios": [1.15, 1.0]},
    )

    # Top subplot: US AQI with colored category background bands.
    for band in get_level_bands():
        if band.min_aqi > y_top:
            break
        band_top = min(float(band.max_aqi), y_top)
        ax_aqi.axhspan(
            band.min_aqi,
            band_top,
            color=band.band_color,
            alpha=0.16,
            label=f"{band.name} ({band.min_aqi}-{band.max_aqi})",
        )

    ax_aqi.plot(
        times,
        aqi_values,
        color="#1f2937",
        linewidth=2.2,
        marker="o",
        markersize=4,
        label="US AQI",
        zorder=4,
    )
    ax_aqi.set_ylim(0, y_top)
    ax_aqi.set_ylabel("US AQI")
    ax_aqi.grid(True, linestyle="--", alpha=0.35)
    ax_aqi.legend(loc="upper left", fontsize=8, ncol=2, framealpha=0.9)

    title_suffix = " (Cached / Old Data)" if is_cached else f" (Last {hours}h)"
    ax_aqi.set_title(
        f"Air Quality Trends — {response.location.display_name}{title_suffix}",
        fontsize=13,
        fontweight="bold",
        pad=10,
    )

    # Bottom subplot: PM2.5 and PM10 particulate concentrations.
    ax_pm.plot(
        times,
        pm25_values,
        color="#1565c0",
        linewidth=2.2,
        marker="o",
        markersize=4,
        label="PM2.5 (µg/m³)",
    )
    ax_pm.plot(
        times,
        pm10_values,
        color="#546e7a",
        linewidth=1.6,
        linestyle="--",
        marker="s",
        markersize=3.5,
        alpha=0.85,
        label="PM10 (µg/m³)",
    )
    valid_pm = [v for v in (*pm25_values, *pm10_values) if not math.isnan(v)]
    pm_top = max(valid_pm) * 1.18 if valid_pm else 50.0
    ax_pm.set_ylabel("Concentration (µg/m³)")
    ax_pm.set_xlabel("Local Time")
    ax_pm.set_ylim(0, max(10.0, pm_top))
    ax_pm.grid(True, linestyle="--", alpha=0.35)
    ax_pm.legend(loc="best", fontsize=9, framealpha=0.9)

    # Format timestamps neatly on the shared x-axis.
    ax_pm.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
    fig.autofmt_xdate(rotation=30)
    fig.tight_layout()
    return fig


def create_air_quality_chart(
    response: AirQualityResponse,
    hours: int,
    output_path: Path | None = None,
    is_cached: bool = False,
) -> Path:
    """Plot US AQI (with colored level bands) and PM2.5/PM10 over time and save as PNG."""
    if output_path is None:
        output_path = build_chart_path(response.location.name, hours)

    fig = _build_chart_figure(response, hours=hours, is_cached=is_cached)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return output_path


def create_air_quality_chart_bytes(
    response: AirQualityResponse,
    hours: int,
    is_cached: bool = False,
) -> bytes:
    """Render the trend chart to in-memory PNG bytes for the web dashboard."""
    fig = _build_chart_figure(response, hours=hours, is_cached=is_cached)
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    return buffer.getvalue()
