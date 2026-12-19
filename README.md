# airwatch — Air Quality Dashboard

`airwatch` is a beginner-friendly Python command-line dashboard and web dashboard for checking real-time air quality, monitoring pollution spikes with alerts, and plotting recent AQI and PM2.5 trends. It uses the free [Open-Meteo Geocoding and Air Quality APIs](https://open-meteo.com/) with no API key required.

---

## Features

- **Instant Air Quality Check (`now`)**: Displays current PM2.5, PM10, US AQI, color-coded health level, emoji indicator, and a plain-English health tip, while logging readings to `history.csv`.
- **Live Background Watcher (`watch`)**: Polls air quality every *N* minutes on a background thread, prints live updates, highlights `ALERT` warnings when AQI exceeds your threshold, and stops cleanly on `Ctrl+C` with a session summary.
- **Trend Charts (`chart`)**: Generates clean PNG graphs with `matplotlib` showing US AQI (overlaid on colored AQI category bands), PM2.5, and PM10 over the last *N* hours.
- **Web Dashboard (`web.py` / `web`)**: Run a local Flask website at `http://localhost:8080` with a plain-English status banner, "What this means for you" activity cards, best outdoor hour of the day, saved favorite cities, auto-refresh alerts, embedded trend charts, and mobile-friendly layout.
- **Offline Fallback**: Retries failed network requests twice and falls back to the latest saved reading in `history.csv` (clearly labeled as old saved data).
- **Optional Defaults (`config.json`)**: Pre-configure default city, polling interval, and alert threshold.

---

## How Users Benefit

`airwatch` translates raw pollution numbers into clear, practical guidance anyone can act on:

- **Know if it's safe to exercise**: See right away with simple ✅ / ⚠️ / ❌ cards whether outdoor running, cycling, or walking is healthy or better moved indoors.
- **Protect kids and sensitive people**: Get straightforward advice on kids playing outside, opening windows, and wearing a mask—especially helpful for children, seniors, and anyone with asthma or allergies.
- **Plan your day**: Spot the cleanest hour to go outside today, save your favorite cities for one-click checks, and get automatic warnings if air quality rises above your chosen level.

---

## Installation

1. **Clone or open the project folder** (requires **Python 3.10+**).
2. **Create and activate a virtual environment**:

   **Windows (PowerShell):**
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```

   **macOS / Linux:**
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```

3. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

---

## Usage Examples

### 1. Friendly Menu (No Arguments)
```bash
python airwatch.py
```

### 2. Current Air Quality (`now`)
```bash
python airwatch.py now "Seoul"
```
Sample output:
```text
Air Quality for Seoul, South Korea
  Time   : 2026-12-13T17:00
  PM2.5  : 20.0 µg/m³
  PM10   : 21.1 µg/m³
  US AQI : 102
  Level  : 🟠 Unhealthy for sensitive groups
  Advice : Children, older adults, and people with asthma should reduce heavy outdoor exercise.

Saved reading to history.csv.
```

### 3. Live Watch Mode (`watch`)
```bash
python airwatch.py watch "Seoul" --interval 30 --alert 100
```
Sample output:
```text
Watching Seoul, South Korea every 30 min (alert when AQI > 100). Press Ctrl+C to stop.
[2026-12-13T17:00] Seoul | AQI: 102 (🟠 Unhealthy for sensitive groups) | PM2.5: 20.0 µg/m³ | PM10: 21.1 µg/m³
  Advice: Children, older adults, and people with asthma should reduce heavy outdoor exercise.
🚨 ALERT: Seoul AQI is 102, which exceeds your threshold of 100!
^C
Stopping airwatch cleanly... saving queued readings.

=== Watch Summary ===
City           : Seoul, South Korea
Readings saved : 1 -> history.csv
Alerts raised  : 1
AQI range      : min 102, avg 102.0, max 102
```

### 4. Trend Chart (`chart`)
```bash
python airwatch.py chart "Seoul" --hours 24
```
Sample output:
```text
Chart saved to: ...\seoul_24h.png
```

### 5. Web Dashboard (`web`)
```bash
python web.py --port 8080 --open
# or:
python airwatch.py web --port 8080 --open
```
Then open `http://localhost:8080` in your browser to search cities, view trend charts, toggle Live Watch alerts, and browse recent readings.

---

## How It Works (`watch` Threading Architecture)

`watcher.py` demonstrates safe concurrency in Python using three standard-library tools:

1. **Background `threading.Thread`**: A worker thread fetches readings from Open-Meteo on a timer without blocking user input or terminal output.
2. **`queue.Queue` (Thread-Safe Handoff)**: Instead of letting the background thread write directly to `history.csv` (which could cause race conditions), the worker puts each reading onto a `queue.Queue`. Only the **main thread** reads from the queue, prints to the terminal, checks alert thresholds, and writes to `history.csv`.
3. **`threading.Event` + `SIGINT` Handler (`Ctrl+C`)**: Pressing `Ctrl+C` triggers a custom `SIGINT` handler that calls `stop_event.set()`. Because the worker sleeps with `stop_event.wait(timeout=interval_seconds)` instead of `time.sleep(...)`, it wakes up immediately, finishes cleanly, drains any remaining queued readings, saves everything to `history.csv`, and prints a summary.

---

## Project Structure

- `airwatch.py` — CLI entry point (`argparse`), validation, and user-friendly error handling
- `web.py` — Flask web server (`http://localhost:8080`) with dashboard routes and JSON API
- `templates/` & `static/` — HTML/CSS/JS frontend for the web dashboard
- `api.py` — Open-Meteo Geocoding & Air Quality API client with 2 automatic retries
- `levels.py` — US AQI category mapping, colors, emojis, and health advice
- `storage.py` — `history.csv` persistence, corrupted-file recovery, and `config.json` loader
- `charts.py` — `matplotlib` PNG chart generator with colored AQI bands
- `watcher.py` — Background thread, queue, stop event, and `SIGINT` handler
- `tests/` — `pytest` unit and integration tests with mocked API calls

---

## Limitations

- Open-Meteo provides modeled/assimilated air quality estimates rather than readings from a single physical street-level sensor.
- Geocoding picks the top matching city (`count=1`); for cities sharing a name (e.g., `"Portland"`), include a country such as `"Portland, US"` or check the displayed country.
- Live `watch` mode requires an internet connection to start, though `now` and `chart` can fall back to previously saved entries in `history.csv`.

---

---

## Runtime environment

- Python 3.10 or newer
- No database is used. Readings are saved in `history.csv` and settings in `config.json`.

## How to run each demo situation

**1. Normal run and result verification**

```bash
python web.py
```

Open http://localhost:8080, type `Dhaka` and click **Check Air Quality**. The AQI, level, advice and charts appear, and a new row is added to "Recent Saved Readings" and to `history.csv`. The same check in the terminal:

```bash
python airwatch.py now "Dhaka"
```

**2. Invalid input**

```bash
python airwatch.py now "Dhakaa"
```

A friendly "City not found" message is shown and the program does not crash. In the web app, typing a wrong city shows the same kind of message.

**3. Interruption during execution**

```bash
python airwatch.py watch "Dhaka" --interval 1 --alert 100
```

Wait for one or two readings, then press `Ctrl + C`. The program stops cleanly, saves the readings to `history.csv` and prints a session summary.

## Demo video

https://drive.google.com/drive/folders/1uoR087WUNwSZuTp-WZgOza63wL_fjeh1

## Team member
RABBY FOZLE (202616323)

