"""AQI level classification, terminal colors, emojis, and health advice."""

from dataclasses import dataclass

from colorama import Fore, Style, init

# Initialize colorama once so ANSI colors work properly on Windows terminals.
init(autoreset=False)

# ANSI 256-color orange for "Unhealthy for sensitive groups" (not built into Fore).
ANSI_ORANGE = "\033[38;5;208m"
ANSI_MAROON = "\033[38;5;124m"


@dataclass(frozen=True)
class AQILevel:
    """Represents a US AQI category and its display metadata."""

    name: str
    min_aqi: int
    max_aqi: int
    color_code: str
    emoji: str
    advice: str
    band_color: str


# Standard US EPA AQI breakpoints used by Open-Meteo's us_aqi variable.
AQI_BANDS: tuple[AQILevel, ...] = (
    AQILevel(
        name="Good",
        min_aqi=0,
        max_aqi=50,
        color_code=Fore.GREEN,
        emoji="🟢",
        advice="Air quality is clean; enjoy your outdoor activities.",
        band_color="#4caf50",
    ),
    AQILevel(
        name="Moderate",
        min_aqi=51,
        max_aqi=100,
        color_code=Fore.YELLOW,
        emoji="🟡",
        advice="Air quality is acceptable; unusually sensitive people should limit prolonged outdoor effort.",
        band_color="#ffeb3b",
    ),
    AQILevel(
        name="Unhealthy for sensitive groups",
        min_aqi=101,
        max_aqi=150,
        color_code=ANSI_ORANGE,
        emoji="🟠",
        advice="Children, older adults, and people with asthma should reduce heavy outdoor exercise.",
        band_color="#ff9800",
    ),
    AQILevel(
        name="Unhealthy",
        min_aqi=151,
        max_aqi=200,
        color_code=Fore.RED,
        emoji="🔴",
        advice="Everyone should cut back on prolonged or heavy outdoor exertion.",
        band_color="#f44336",
    ),
    AQILevel(
        name="Very unhealthy",
        min_aqi=201,
        max_aqi=300,
        color_code=Fore.MAGENTA,
        emoji="🟣",
        advice="Avoid outdoor exercise; keep windows closed and stay indoors when possible.",
        band_color="#9c27b0",
    ),
    AQILevel(
        name="Hazardous",
        min_aqi=301,
        max_aqi=500,
        color_code=ANSI_MAROON,
        emoji="☠️",
        advice="Health emergency: stay indoors and avoid all physical activity outside.",
        band_color="#7e0023",
    ),
)


def get_level_bands() -> tuple[AQILevel, ...]:
    """Return all US AQI level bands in ascending order."""
    return AQI_BANDS


def classify_aqi(aqi: float | int) -> AQILevel:
    """Map a numeric US AQI value to its matching AQILevel category."""
    rounded = round(float(aqi))
    if rounded <= 0:
        return AQI_BANDS[0]

    for band in AQI_BANDS:
        if band.min_aqi <= rounded <= band.max_aqi:
            return band

    # Anything above 500 remains Hazardous.
    return AQI_BANDS[-1]


def colorize(text: str, color_code: str, use_color: bool = True) -> str:
    """Wrap text in a terminal color code and reset suffix when color is enabled."""
    if not use_color:
        return text
    return f"{color_code}{text}{Style.RESET_ALL}"


def format_level(aqi: float | int, use_color: bool = True) -> str:
    """Format an AQI level with its emoji and terminal color."""
    info = classify_aqi(aqi)
    label = f"{info.emoji} {info.name}"
    return colorize(label, info.color_code, use_color=use_color)


@dataclass(frozen=True)
class ActivityGuidance:
    """Plain-English guidance for an everyday activity at a given AQI level."""

    activity: str
    status: str  # "✅", "⚠️", or "❌"
    summary: str


_BANNER_SUMMARIES: dict[str, str] = {
    "Good": "The air is clean and fresh — it's a great day to be outside.",
    "Moderate": "The air is mostly okay, though sensitive people may notice mild irritation.",
    "Unhealthy for sensitive groups": "Sensitive groups may feel symptoms; take it easier outdoors today.",
    "Unhealthy": "Air pollution is high — everyone should limit time spent outside.",
    "Very unhealthy": "Air quality is poor — stay indoors and avoid outdoor activity.",
    "Hazardous": "Emergency air conditions — stay inside with windows shut.",
}

_ACTIVITY_GUIDANCE: dict[str, tuple[ActivityGuidance, ...]] = {
    "Good": (
        ActivityGuidance("Outdoor exercise", "✅", "Great time to run, walk, or bike outside"),
        ActivityGuidance("Opening windows", "✅", "Safe to open windows for fresh air"),
        ActivityGuidance("Kids playing outside", "✅", "Safe for outdoor play all day"),
        ActivityGuidance("Wearing a mask", "✅", "Not needed for air quality"),
    ),
    "Moderate": (
        ActivityGuidance("Outdoor exercise", "✅", "Fine for most people; take breaks if sensitive"),
        ActivityGuidance("Opening windows", "✅", "Okay to air out rooms briefly"),
        ActivityGuidance("Kids playing outside", "⚠️", "Usually fine; watch kids with asthma"),
        ActivityGuidance("Wearing a mask", "✅", "Optional, mainly for very sensitive people"),
    ),
    "Unhealthy for sensitive groups": (
        ActivityGuidance("Outdoor exercise", "⚠️", "Go lighter or move intense workouts indoors"),
        ActivityGuidance("Opening windows", "⚠️", "Keep windows closed during busy traffic hours"),
        ActivityGuidance("Kids playing outside", "⚠️", "Keep outdoor playtime short with breaks"),
        ActivityGuidance("Wearing a mask", "⚠️", "Recommended for asthma, kids, and seniors"),
    ),
    "Unhealthy": (
        ActivityGuidance("Outdoor exercise", "❌", "Skip outdoor workouts and exercise inside"),
        ActivityGuidance("Opening windows", "❌", "Keep windows closed to block polluted air"),
        ActivityGuidance("Kids playing outside", "❌", "Keep kids indoors as much as possible"),
        ActivityGuidance("Wearing a mask", "⚠️", "Wear a fitted N95/KF94 mask if going out"),
    ),
    "Very unhealthy": (
        ActivityGuidance("Outdoor exercise", "❌", "Avoid all outdoor exercise"),
        ActivityGuidance("Opening windows", "❌", "Keep windows shut and run an air purifier"),
        ActivityGuidance("Kids playing outside", "❌", "Do not let kids play outside"),
        ActivityGuidance("Wearing a mask", "❌", "Stay inside; wear an N95/KF94 if you must go out"),
    ),
    "Hazardous": (
        ActivityGuidance("Outdoor exercise", "❌", "Do not exercise outdoors"),
        ActivityGuidance("Opening windows", "❌", "Seal windows and doors tightly"),
        ActivityGuidance("Kids playing outside", "❌", "Keep children indoors at all times"),
        ActivityGuidance("Wearing a mask", "❌", "Avoid going outside; N95/KF94 essential if urgent"),
    ),
}


def get_banner_summary(aqi: float | int) -> str:
    """Return a short plain-English one-sentence summary for the AQI level."""
    level = classify_aqi(aqi)
    return _BANNER_SUMMARIES.get(level.name, level.advice)


def get_daily_guidance(aqi: float | int) -> tuple[ActivityGuidance, ...]:
    """Return plain-English ✅ / ⚠️ / ❌ guidance for everyday activities."""
    level = classify_aqi(aqi)
    return _ACTIVITY_GUIDANCE[level.name]
