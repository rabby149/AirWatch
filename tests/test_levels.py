"""Tests for AQI level classification and formatting in levels.py."""

import pytest

from levels import (
    classify_aqi,
    format_level,
    get_banner_summary,
    get_daily_guidance,
    get_level_bands,
)


@pytest.mark.parametrize(
    ("aqi", "expected_name"),
    [
        (-5, "Good"),
        (0, "Good"),
        (50, "Good"),
        (51, "Moderate"),
        (100, "Moderate"),
        (101, "Unhealthy for sensitive groups"),
        (150, "Unhealthy for sensitive groups"),
        (151, "Unhealthy"),
        (200, "Unhealthy"),
        (201, "Very unhealthy"),
        (300, "Very unhealthy"),
        (301, "Hazardous"),
        (550, "Hazardous"),
    ],
)
def test_classify_aqi_boundaries(aqi: int, expected_name: str) -> None:
    """Every US AQI boundary should map to the exact expected level."""
    result = classify_aqi(aqi)
    assert result.name == expected_name
    assert result.advice
    assert result.emoji
    assert result.color_code


def test_get_level_bands_count_and_order() -> None:
    """All six US AQI bands should be returned in ascending order."""
    bands = get_level_bands()
    assert len(bands) == 6
    assert [b.min_aqi for b in bands] == [0, 51, 101, 151, 201, 301]


def test_format_level_plain_and_colored() -> None:
    """format_level should include the level name and omit ANSI codes when disabled."""
    plain = format_level(42, use_color=False)
    assert "Good" in plain
    assert "\033[" not in plain

    colored = format_level(175, use_color=True)
    assert "Unhealthy" in colored
    assert "\033[" in colored


@pytest.mark.parametrize("aqi", [25, 75, 125, 175, 250, 400])
def test_daily_guidance_covers_all_four_activities(aqi: int) -> None:
    """Every AQI level should provide ✅/⚠️/❌ guidance for all four activities."""
    guidance = get_daily_guidance(aqi)
    activities = [item.activity for item in guidance]
    assert activities == [
        "Outdoor exercise",
        "Opening windows",
        "Kids playing outside",
        "Wearing a mask",
    ]
    for item in guidance:
        assert item.status in {"✅", "⚠️", "❌"}
        assert item.summary

    assert get_banner_summary(aqi)
