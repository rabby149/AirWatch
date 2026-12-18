"""Command-line entry point for the airwatch Air Quality Dashboard."""

import argparse
from pathlib import Path
import sys
from typing import Any

from colorama import Fore, Style

from api import (
    APIError,
    AirQualityReading,
    CityNotFoundError,
    geocode_city,
    get_city_air_quality,
)
from charts import build_chart_path, create_air_quality_chart, response_from_cached_readings
from levels import classify_aqi, colorize, format_level
from storage import (
    HISTORY_FILE,
    get_latest_reading,
    load_config,
    load_readings,
    save_reading,
)
from watcher import run_watch


def _configure_stdout() -> None:
    """Ensure UTF-8 output works cleanly on Windows consoles so emojis do not fail."""
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except OSError:
            pass


def _positive_float(value: str) -> float:
    """Argparse validator ensuring a number is strictly greater than zero."""
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"'{value}' is not a valid number.") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("Value must be greater than 0.")
    return parsed


def _positive_int(value: str) -> int:
    """Argparse validator ensuring an integer is strictly greater than zero."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"'{value}' is not a whole number.") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("Value must be a positive integer.")
    return parsed


def _non_negative_float(value: str) -> float:
    """Argparse validator ensuring a threshold is zero or greater."""
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"'{value}' is not a valid number.") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("Value must be 0 or greater.")
    return parsed


def build_parser(config: dict[str, Any]) -> argparse.ArgumentParser:
    """Create and configure the top-level CLI argument parser."""
    default_city = config.get("default_city")
    default_interval = config.get("interval", 30.0)
    default_alert = config.get("alert_threshold", 100.0)

    examples = (
        "Examples:\n"
        '  python airwatch.py now "Seoul"\n'
        '  python airwatch.py watch "Seoul" --interval 30 --alert 100\n'
        '  python airwatch.py chart "Seoul" --hours 24\n'
        "  python airwatch.py web --port 8080 --open\n"
    )

    parser = argparse.ArgumentParser(
        prog="airwatch.py",
        description="airwatch — Beginner-friendly Air Quality Dashboard powered by Open-Meteo.",
        epilog=examples,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", title="Commands")

    city_help = (
        f"City name (default from config.json: {default_city})"
        if default_city
        else 'City name (e.g. "Seoul")'
    )

    now_parser = subparsers.add_parser(
        "now",
        help="Show current PM2.5, PM10, AQI, level, and health advice.",
        description="Fetch current air quality for a city and save it to history.csv.",
    )
    now_parser.add_argument("city", nargs="?", default=default_city, help=city_help)

    watch_parser = subparsers.add_parser(
        "watch",
        help="Monitor a city continuously and alert when AQI exceeds a threshold.",
        description="Poll Open-Meteo every N minutes using a background thread until Ctrl+C.",
    )
    watch_parser.add_argument("city", nargs="?", default=default_city, help=city_help)
    watch_parser.add_argument(
        "--interval",
        type=_positive_float,
        default=default_interval,
        help=f"Polling interval in minutes (must be > 0, default: {default_interval:g}).",
    )
    watch_parser.add_argument(
        "--alert",
        type=_non_negative_float,
        default=default_alert,
        help=f"AQI threshold for alerts (default: {default_alert:g}).",
    )

    chart_parser = subparsers.add_parser(
        "chart",
        help="Generate a PNG trend chart of recent AQI and PM2.5.",
        description="Fetch recent hourly air quality and save a colored PNG chart.",
    )
    chart_parser.add_argument("city", nargs="?", default=default_city, help=city_help)
    chart_parser.add_argument(
        "--hours",
        type=_positive_int,
        default=24,
        help="Number of recent hours to plot (must be > 0, default: 24).",
    )

    web_parser = subparsers.add_parser(
        "web",
        help="Start the local airwatch web dashboard.",
        description="Run the Flask web interface at http://localhost:8080.",
    )
    web_parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface to bind (default: 127.0.0.1).",
    )
    web_parser.add_argument(
        "--port",
        type=_positive_int,
        default=8080,
        help="Port number to serve on (default: 8080).",
    )
    web_parser.add_argument(
        "--open",
        action="store_true",
        help="Automatically open the dashboard in your browser.",
    )

    return parser


def print_welcome_menu(config: dict[str, Any]) -> None:
    """Display a friendly startup menu when airwatch.py is run with no arguments."""
    print(colorize("\n🌤️  airwatch — Air Quality Dashboard", Fore.CYAN + Style.BRIGHT))
    print("Check real-time air quality, watch for pollution spikes, and plot trends.\n")
    print("Available commands:")
    print('  1. python airwatch.py now "Seoul"')
    print("     Show current PM2.5, PM10, AQI, level, and health advice.")
    print('  2. python airwatch.py watch "Seoul" --interval 30 --alert 100')
    print("     Monitor a city continuously with alerts (press Ctrl+C to stop).")
    print('  3. python airwatch.py chart "Seoul" --hours 24')
    print("     Save a PNG trend chart of recent AQI and PM2.5.")
    print("  4. python airwatch.py web --port 8080 --open")
    print("     Launch the web dashboard in your browser.\n")

    default_city = config.get("default_city")
    if default_city:
        print(
            f"Config defaults (config.json): city={default_city}, "
            f"interval={config.get('interval', 30):g} min, "
            f"alert={config.get('alert_threshold', 100):g}"
        )
    print("Run 'python airwatch.py --help' or 'python airwatch.py <command> --help' for options.\n")


def print_reading_card(
    reading: AirQualityReading,
    location_label: str | None = None,
    is_cached: bool = False,
) -> None:
    """Print a formatted air quality summary card for a reading."""
    info = classify_aqi(reading.aqi)
    title_city = location_label or reading.city

    if is_cached:
        print(
            colorize(
                f"⚠️  OFFLINE MODE — Showing OLD SAVED DATA from {reading.timestamp}",
                Fore.YELLOW + Style.BRIGHT,
            )
        )

    print(colorize(f"\nAir Quality for {title_city}", Fore.CYAN + Style.BRIGHT))
    print(f"  Time   : {reading.timestamp}{' (cached)' if is_cached else ''}")
    print(f"  PM2.5  : {reading.pm2_5:.1f} µg/m³")
    print(f"  PM10   : {reading.pm10:.1f} µg/m³")
    print(f"  US AQI : {reading.aqi:.0f}")
    print(f"  Level  : {format_level(reading.aqi)}")
    print(f"  Advice : {info.advice}\n")


def _require_city(city: str | None) -> str:
    """Ensure a city name was provided either via CLI or config.json."""
    if city and city.strip():
        return city.strip()
    raise ValueError(
        'Please specify a city name (for example: python airwatch.py now "Seoul") '
        "or set default_city in config.json."
    )


def handle_now(city: str, history_path: Path = HISTORY_FILE) -> int:
    """Execute the 'now' command with offline CSV fallback."""
    try:
        response = get_city_air_quality(city, past_hours=1)
        repaired = save_reading(response.current, path=history_path)
        if repaired:
            print(
                colorize(
                    f"Notice: {history_path} was corrupted, backed up, and recreated.",
                    Fore.YELLOW,
                )
            )
        print_reading_card(
            response.current,
            location_label=response.location.display_name,
            is_cached=False,
        )
        print(f"Saved reading to {history_path}.")
        return 0
    except APIError as exc:
        print(colorize(f"Notice: {exc}", Fore.YELLOW))
        cached = get_latest_reading(city, path=history_path)
        if cached is not None:
            print_reading_card(cached, is_cached=True)
            return 0
        print(
            colorize(
                f"Error: No saved readings found for '{city}' in {history_path}.",
                Fore.RED,
            )
        )
        return 1


def handle_watch(
    city: str,
    interval: float,
    alert: float,
    history_path: Path = HISTORY_FILE,
) -> int:
    """Execute the 'watch' command."""
    try:
        location = geocode_city(city)
    except APIError as exc:
        print(colorize(f"Notice: {exc}", Fore.YELLOW))
        cached = get_latest_reading(city, path=history_path)
        if cached is not None:
            print_reading_card(cached, is_cached=True)
        print(
            colorize(
                "Error: Live watch mode requires an internet connection to start.",
                Fore.RED,
            )
        )
        return 1

    run_watch(
        location=location,
        interval_minutes=interval,
        alert_threshold=alert,
        history_path=history_path,
    )
    return 0


def handle_chart(
    city: str,
    hours: int,
    history_path: Path = HISTORY_FILE,
    output_dir: Path | None = None,
) -> int:
    """Execute the 'chart' command with offline CSV fallback if saved data exists."""
    try:
        response = get_city_air_quality(city, past_hours=hours)
        output_path = build_chart_path(response.location.name, hours, output_dir=output_dir)
        saved_path = create_air_quality_chart(response, hours=hours, output_path=output_path)
        print(
            colorize(
                f"Chart saved to: {saved_path.resolve()}",
                Fore.GREEN,
            )
        )
        return 0
    except APIError as exc:
        print(colorize(f"Notice: {exc}", Fore.YELLOW))
        all_readings, _ = load_readings(history_path)
        city_readings = [
            r for r in all_readings if r.city.strip().lower() == city.strip().lower()
        ]
        if city_readings:
            print(
                colorize(
                    f"⚠️  OFFLINE MODE — Plotting OLD SAVED DATA from {history_path}.",
                    Fore.YELLOW + Style.BRIGHT,
                )
            )
            cached_response = response_from_cached_readings(city, city_readings)
            output_path = build_chart_path(
                cached_response.location.name,
                hours,
                output_dir=output_dir,
            )
            saved_path = create_air_quality_chart(
                cached_response,
                hours=hours,
                output_path=output_path,
                is_cached=True,
            )
            print(colorize(f"Chart saved to: {saved_path.resolve()}", Fore.GREEN))
            return 0

        print(
            colorize(
                f"Error: Could not fetch chart data and no saved history exists for '{city}'.",
                Fore.RED,
            )
        )
        return 1


def main(argv: list[str] | None = None) -> int:
    """Main entry point for the airwatch CLI."""
    _configure_stdout()
    config = load_config()
    parser = build_parser(config)

    raw_args = sys.argv[1:] if argv is None else argv
    if not raw_args:
        print_welcome_menu(config)
        return 0

    args = parser.parse_args(raw_args)

    try:
        if args.command == "web":
            from web import run_web_server

            run_web_server(host=args.host, port=args.port, open_browser=args.open)
            return 0

        city = _require_city(args.city)
        if args.command == "now":
            return handle_now(city)
        if args.command == "watch":
            return handle_watch(city, interval=args.interval, alert=args.alert)
        if args.command == "chart":
            return handle_chart(city, hours=args.hours)
        print_welcome_menu(config)
        return 0
    except CityNotFoundError as exc:
        print(colorize(f"City not found: {exc}", Fore.RED))
        return 1
    except ValueError as exc:
        print(colorize(f"Input error: {exc}", Fore.RED))
        return 1
    except KeyboardInterrupt:
        print("\nExited by user.")
        return 0
    except Exception as exc:  # noqa: BLE001 - never expose raw tracebacks to the user
        print(colorize(f"Unexpected error: {exc}", Fore.RED))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
