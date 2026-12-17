"""Background thread air quality watcher using Queue, Event, and SIGINT."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import queue
import signal
import threading
from types import FrameType

from colorama import Fore, Style

from api import AirQualityReading, AirQualityResponse, Location, fetch_air_quality
from levels import classify_aqi, colorize, format_level
from storage import HISTORY_FILE, save_reading


@dataclass(frozen=True)
class WatchEvent:
    """Message sent from the background fetcher thread to the main thread."""

    kind: str  # "reading" or "error"
    reading: AirQualityReading | None = None
    message: str = ""


@dataclass(frozen=True)
class WatchSummary:
    """Summary statistics returned when watch mode stops."""

    city: str
    readings_saved: int
    alerts_triggered: int
    min_aqi: float | None
    max_aqi: float | None
    avg_aqi: float | None
    history_path: Path


def _fetcher_worker(
    location: Location,
    interval_seconds: float,
    result_queue: queue.Queue[WatchEvent],
    stop_event: threading.Event,
    fetch_fn: Callable[[Location], AirQualityResponse],
    max_cycles: int | None = None,
) -> None:
    """Fetch air quality periodically in a background thread until stop_event is set."""
    cycles = 0
    while not stop_event.is_set():
        try:
            response = fetch_fn(location)
            result_queue.put(WatchEvent(kind="reading", reading=response.current))
        except Exception as exc:  # noqa: BLE001 - worker must never die silently
            result_queue.put(WatchEvent(kind="error", message=str(exc)))

        cycles += 1
        if max_cycles is not None and cycles >= max_cycles:
            stop_event.set()
            break

        # Wait wakes up immediately when stop_event.set() is called on Ctrl+C.
        if stop_event.wait(timeout=interval_seconds):
            break


def _print_watch_reading(
    reading: AirQualityReading,
    alert_threshold: float,
    use_color: bool = True,
) -> bool:
    """Print one live reading line and an ALERT line if AQI exceeds threshold."""
    info = classify_aqi(reading.aqi)
    level_text = format_level(reading.aqi, use_color=use_color)
    print(
        f"[{reading.timestamp}] {reading.city} | "
        f"AQI: {reading.aqi:.0f} ({level_text}) | "
        f"PM2.5: {reading.pm2_5:.1f} µg/m³ | "
        f"PM10: {reading.pm10:.1f} µg/m³"
    )
    print(f"  Advice: {info.advice}")

    if reading.aqi > alert_threshold:
        alert_msg = (
            f"🚨 ALERT: {reading.city} AQI is {reading.aqi:.0f}, "
            f"which exceeds your threshold of {alert_threshold:.0f}!"
        )
        print(colorize(alert_msg, Fore.RED + Style.BRIGHT, use_color=use_color))
        return True
    return False


def _print_summary(summary: WatchSummary, use_color: bool = True) -> None:
    """Print a clean end-of-session summary after stopping watch mode."""
    print()
    print(colorize("=== Watch Summary ===", Fore.CYAN + Style.BRIGHT, use_color=use_color))
    print(f"City           : {summary.city}")
    print(f"Readings saved : {summary.readings_saved} -> {summary.history_path}")
    print(f"Alerts raised  : {summary.alerts_triggered}")
    if (
        summary.min_aqi is not None
        and summary.max_aqi is not None
        and summary.avg_aqi is not None
    ):
        print(
            f"AQI range      : min {summary.min_aqi:.0f}, "
            f"avg {summary.avg_aqi:.1f}, max {summary.max_aqi:.0f}"
        )
    else:
        print("AQI range      : No readings were recorded.")


def run_watch(
    location: Location,
    interval_minutes: float = 30.0,
    alert_threshold: float = 100.0,
    history_path: Path = HISTORY_FILE,
    use_color: bool = True,
    fetch_fn: Callable[[Location], AirQualityResponse] = fetch_air_quality,
    stop_event: threading.Event | None = None,
    max_cycles: int | None = None,
) -> WatchSummary:
    """Monitor a city continuously until Ctrl+C (SIGINT) or stop_event is set."""
    stop_flag = stop_event if stop_event is not None else threading.Event()
    result_queue: queue.Queue[WatchEvent] = queue.Queue()
    interval_seconds = interval_minutes * 60.0

    previous_handler = signal.getsignal(signal.SIGINT)

    def handle_sigint(_signum: int, _frame: FrameType | None) -> None:
        """Handle Ctrl+C cleanly by signaling the worker thread to stop."""
        if not stop_flag.is_set():
            print("\nStopping airwatch cleanly... saving queued readings.")
            stop_flag.set()

    # Signal handlers can only be registered from the main thread.
    in_main_thread = threading.current_thread() is threading.main_thread()
    if in_main_thread:
        signal.signal(signal.SIGINT, handle_sigint)

    print(
        colorize(
            f"Watching {location.display_name} every {interval_minutes:g} min "
            f"(alert when AQI > {alert_threshold:g}). Press Ctrl+C to stop.",
            Fore.CYAN,
            use_color=use_color,
        )
    )

    worker = threading.Thread(
        target=_fetcher_worker,
        args=(location, interval_seconds, result_queue, stop_flag, fetch_fn, max_cycles),
        name="airwatch-fetcher",
        daemon=True,
    )
    worker.start()

    saved_readings: list[AirQualityReading] = []
    alerts_triggered = 0

    def process_event(event: WatchEvent) -> None:
        nonlocal alerts_triggered
        if event.kind == "reading" and event.reading is not None:
            # Main thread owns all writes to history.csv.
            save_reading(event.reading, path=history_path)
            saved_readings.append(event.reading)
            if _print_watch_reading(event.reading, alert_threshold, use_color=use_color):
                alerts_triggered += 1
        elif event.kind == "error":
            print(colorize(f"Warning: {event.message}", Fore.YELLOW, use_color=use_color))

    try:
        while not stop_flag.is_set() or not result_queue.empty():
            try:
                event = result_queue.get(timeout=0.25)
                process_event(event)
            except queue.Empty:
                continue
            except KeyboardInterrupt:
                stop_flag.set()
    finally:
        stop_flag.set()
        worker.join(timeout=2.0)

        # Drain any last message placed right before worker exit.
        while not result_queue.empty():
            try:
                process_event(result_queue.get_nowait())
            except queue.Empty:
                break

        if in_main_thread:
            signal.signal(signal.SIGINT, previous_handler)

    aqi_values = [r.aqi for r in saved_readings]
    summary = WatchSummary(
        city=location.display_name,
        readings_saved=len(saved_readings),
        alerts_triggered=alerts_triggered,
        min_aqi=min(aqi_values) if aqi_values else None,
        max_aqi=max(aqi_values) if aqi_values else None,
        avg_aqi=(sum(aqi_values) / len(aqi_values)) if aqi_values else None,
        history_path=history_path,
    )
    _print_summary(summary, use_color=use_color)
    return summary
