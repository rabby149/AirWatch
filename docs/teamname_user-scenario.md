# User Scenarios: AirWatch Air Quality Dashboard (Python)

| Item | Details |
|---|---|
| Team name | [RABBY FOZLE] |
| Team members (name / student ID) | [202616323] |
| Submission date | 2026-12-20 |
| Document version | (final) |

## 1. Project Overview

AirWatch is a Python application that shows the air quality of any city in simple language. The user types a city and sees the US AQI, PM2.5 and PM10, a color-coded health level, everyday advice (exercise, windows, kids, mask), the best hour to go outside, and a 24-hour trend chart. Data comes from the free Open-Meteo APIs (no API key). The program is available as a Flask web dashboard (`web.py`, http://localhost:8080) and as a command-line tool (`airwatch.py` with `now`, `watch` and `chart`). The interface supports 10+ languages. Readings are saved in `history.csv`; no database is used.

## 2. Users

| User | Description |
|---|---|
| Resident | Checks if it is safe to exercise or open the windows today. |
| Parent / sensitive person | Decides if children, older adults or people with asthma should stay indoors. |
| Student / researcher | Collects readings over time and compares cities using charts and the saved history. |

## 3. Scenarios

### SC-01. Check the air quality of a city (normal case)

- **User**: Resident
- **Context**: The user wants to know today's air quality in Dhaka.
- **Goal**: See the AQI, health level, advice and trend.

**Workflow**

1. The user starts the web app with `python web.py` and opens http://localhost:8080.
2. The user types `Dhaka`, keeps the warning level at 100 and clicks **Check Air Quality**.
3. The program converts the city name to coordinates, then requests PM2.5, PM10 and US AQI from Open-Meteo.
4. The page shows the AQI ring, level (for example Unhealthy), advice cards, the best outdoor hour and the 24-hour chart.
5. Because the AQI is above the user's warning level, a red warning banner is shown.
6. The reading is added to "Recent Saved Readings" and to `history.csv`.

**Example (from the demo)**: Dhaka, AQI 196 (Unhealthy), PM2.5 87.1 µg/m³, PM10 89.2 µg/m³. Advice: skip outdoor exercise, keep windows closed, keep kids indoors, wear a mask outside.

**Outcome**: The result is displayed and one new row is saved. Nothing else is changed.

### SC-02. Invalid city or network failure (exception case)

- **User**: Resident
- **Context**: The user mistypes a city name, or the internet or API is not available.
- **Expected behavior**: The program never shows a raw traceback. It explains the problem, and for network failures it falls back to the last saved reading.

**Workflow**

1. The user enters an unknown city such as `Dhakaa` (web app, or `python airwatch.py now "Dhakaa"`).
2. The geocoding API finds no match, and the program shows a friendly "City not found" message. No reading is saved.
3. In a second case, the API request fails (timeout or no connection).
4. The program retries the request twice.
5. If it still fails, the latest saved reading for that city in `history.csv` is shown and clearly labeled as old saved data.
6. If there is no saved reading, a clear error message is shown and the program exits with a non-zero code.

**Outcome**: The user always gets an understandable message, and `history.csv` stays valid.

### SC-03. Live watch with alerts and Ctrl+C interruption

- **User**: Student / researcher
- **Context**: The user wants to track the air quality of a city over time and be warned about pollution spikes.
- **Goal**: Collect readings automatically, see alerts, and stop safely at any time.

**Workflow**

1. The user runs `python airwatch.py watch "Dhaka" --interval 1 --alert 100`.
2. A background thread fetches the air quality every interval and puts each reading into a queue.
3. The main thread takes readings from the queue, prints them, saves them to `history.csv`, and prints an `ALERT` line when the AQI is above the threshold.
4. The user presses **Ctrl + C**.
5. The program stops the background thread, keeps the readings already saved, prints a session summary and exits.

**Outcome**: No half-written data and no leftover thread. A rerun continues normally.

### SC-04. Use the dashboard in another language

- **User**: Resident
- **Context**: The user prefers a language other than English.
- **Workflow**: The user opens the **Language** menu in the web app and selects a language (for example Bangla or Korean). The labels and texts on the page change immediately and the current result stays on screen.
- **Outcome**: The same air quality information is shown in the selected language.

## 4. System Architecture

### 4.1 Processes and Threads

```text
[main thread] ── CLI / web request handling, printing, alerts, saving to history.csv
      ▲
      │ queue.Queue
      │
[watcher thread] ── fetches air quality every N minutes (watch mode only)
      │
      └── stops when stop_event is set (Ctrl+C)
```

| Thread | Role | Creation / Termination |
|---|---|---|
| main thread | Parses arguments, serves the web app, prints readings, checks the alert threshold, writes `history.csv` | Started by the user; exits after joining the watcher |
| watcher thread | Requests data on a timer and puts readings in the queue | `threading.Thread`; stopped with `threading.Event`; joined by the main thread |

### 4.2 Synchronization

| Where used | Method | Reason |
|---|---|---|
| watcher to main | `queue.Queue` | Thread-safe transfer of readings |
| Stopping the watcher | `threading.Event` | Clean shutdown without killing the thread |
| Ctrl+C | `KeyboardInterrupt` / SIGINT handling | Saves data and prints a summary before exit |
| History file | Only the main thread writes | Avoids concurrent write problems |

### 4.3 Data Storage

| File | Format | Content |
|---|---|---|
| `history.csv` | Text (CSV) | Time, city, US AQI, PM2.5, PM10, level |
| `config.json` | Text (JSON) | Default city, polling interval, alert threshold |
| Chart images (`*.png`) | Binary (PNG) | Trend charts made with matplotlib |

AQI levels used: Good (0–50), Moderate (51–100), Unhealthy for sensitive groups (101–150), Unhealthy (151–200), Very unhealthy (201–300), Hazardous (301–500).

## 5. Division of Responsibilities

| Team member | Responsibility |
|---|---|
| [Member 1] | [for example API client, error handling, offline fallback] |
| [Member 2] | [for example web dashboard, languages, saved cities] |
| [Member 3] | [for example watch mode, charts, tests, documentation] |

## 6. Additional Notes

- Python 3.10+, libraries listed in `requirements.txt`.
- Data source: Open-Meteo Geocoding and Air Quality APIs.
- Tests are written with pytest and use mocked API responses.
