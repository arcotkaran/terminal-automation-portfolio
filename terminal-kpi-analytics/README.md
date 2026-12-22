# Terminal KPI analytics

Shows how automated yard and rail cranes perform and where train time is lost, using the event logs the equipment and control systems already write. It rebuilds every container move from those logs, and each number can be followed back to the log message it came from.

I built the original for a container terminal, where it was used in day-to-day work. This is a rebuilt public version with an invented message format, an invented terminal and synthetic logs. **All data in this repository is synthetic.**

![Overview page on synthetic data](docs/images/overview.jpg)

## Problem

Cranes at an automated container terminal are driven by several systems that report what they do as events: a move is ordered, a crane is assigned, a container is lifted, a train is placed on a track. No single system stores the whole story of a move. It is spread over log files in different archive formats, with duplicates, late messages, broken messages and events that do not say which move they belong to.

Questions such as "is this crane slow, or is it given longer moves?", "how often did an operator have to take over?" or "why did this train wait?" need that story in one place. The answer also has to be checkable, because a KPI nobody can verify is not used for decisions.

## Use in practice

Reported by the author, not measured: the original tool was used in day-to-day work and revealed real problems that people acted on. The author estimates that the terminal tools in this repository, taken together, saved hours of manual work each week. Measured results, all on synthetic data, are kept separate in [docs/METRICS.md](docs/METRICS.md).

## What it shows about the equipment

- **Crane work:** moves, duration and travel per crane, with and without a container.
- **Automation:** time in automatic, remote and manual mode per crane, on a timeline.
- **Waiting or handling:** whether time was lost before a crane was assigned, on the way to the container, or while carrying it.
- **Rail cranes:** distance travelled along the track compared with the least distance the same containers needed.
- **Equipment data faults:** clock errors, missing steps, repeated assignments, and a rail crane working in an area it should not enter.

It analyses performance from logs after the fact. It does not control equipment and does not monitor its condition.

## How it works

1. **Reads** plain, gzip and zip logs, including zips inside zips, and skips files delivered twice.
2. **Stores** every message unchanged, also the ones it cannot parse.
3. **Rebuilds** moves, train visits and crane activity from the messages in event-time order. The result does not depend on the order in which files arrive.
4. **Checks** the data and lists ten kinds of problem. An event that fits two moves is reported, not guessed.
5. **Publishes** a DuckDB dataset by swapping a finished file in. A failed run leaves the live dataset as it was.
6. **Shows** it in an eight-page web app, and exports the current view as one HTML file that opens without a server.

```mermaid
flowchart TB
    G[generate_logs.py<br/>seeded simulation] --> L[raw_logs/<br/>log, gz, zip, nested zip]
    L --> R[log_reader<br/>open archives, split entries]
    R --> M[messages<br/>XML to one common shape]
    M --> E[(source_messages<br/>kept unchanged)]
    E --> V[evidence<br/>link events, rebuild moves]
    V --> T[trains<br/>visits, arrival, departure]
    T --> S[terminal_kpi.duckdb.building]
    S -- atomic swap --> D[(terminal_kpi.duckdb)]
    D --> W[Dash web app<br/>8 pages]
    W --> H[Standalone<br/>HTML report]
```

## Features

| Page | What it answers |
|---|---|
| Overview | Moves, moves per hour, duration, cancellations, rehandles |
| Terminal | Throughput over time and by category, with a click-through to the moves |
| Trains | Lateness, waiting, discharge and load time per train, slot planning on the rail side |
| Moves | Duration of each step; click a bar to list the moves in it |
| Cranes | Work, travel and operating mode per crane |
| Explore | The full history of one container |
| Data | Any table of the dataset, with filters |
| Integrity | Every finding. If it is about a single message, also the original text with file and entry number |

- One set of filters (time, crane class, move type) for all analysis pages.
- **Parse logs** runs the parser in the background; the app keeps working on the current dataset meanwhile.
- Every chart has a short "What this tells us" explanation, which is also included in the report.

![Train timing](docs/images/trains.jpg)

![Integrity page listing the deliberate faults](docs/images/integrity.jpg)

## Run it

Python 3.12 was used for development and testing.

```sh
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

python generate_logs.py      # 24 hours of synthetic logs in raw_logs/
python run_parser.py         # builds data/terminal_kpi.duckdb, a few seconds
python web/app.py            # http://localhost:8050
```

`generate_logs.py` prints how many of each deliberate fault it put in. The Integrity page should list exactly those.

Other options:

```sh
python generate_logs.py --out other_logs --hours 72 --seed 3 --faults 0
python run_parser.py --logs other_logs --db data/other.duckdb
python web/app.py --db data/other.duckdb --logs other_logs --port 8051
python -m web.report --out kpi_report.html
```

`--logs` tells the app which folder Parse logs rebuilds that dataset from. Without it the button is switched off, so the dataset cannot be replaced with other logs.

## Tests

```sh
python -m pytest
```

70 tests, about half a minute. They generate their own logs from a seed. They cover a regression baseline over every table, "faults injected equals faults found", independence from file order, a failed run, a reader blocking the file swap, time zones, KPI definitions, train timings under a time filter, which logs Parse logs may use, all pages and the report. After an intended change of results, run `python -m tests.generate_baseline`.

## Technology and why

- **DuckDB**: one file and no server, and fast for the grouping and filtering a dashboard does.
- **Dash and Plotly**: interactive charts in Python, with the same figures reused in the exported report.
- **lxml**: strict XML parsing, so a damaged message is noticed.
- **pandas**: KPI calculations as plain functions that are easy to test.

## Limits

- The message format, terminal layout, distances and times are invented. A real source needs its own version of `kpi_core/messages.py` and `kpi_core/config.py`.
- Each run parses all logs again. That keeps results reproducible, but run time grows with the amount of logs. All messages are held in memory during a run.
- If no removal of the railcars was logged, departure is taken from the last completed move. This can look like a departure when loading has not been ordered yet. The dataset records which basis was used.
- The slot planning score does not know which slots were already occupied.
- The web app is a local tool for one team. It has no login and runs on Dash's development server, so it should not be exposed to a network as it is.
- Tested on Windows 11 only.

## More

- [Architecture](docs/ARCHITECTURE.md): message format, data model, design decisions
- [Metrics](docs/METRICS.md): what was measured, and how to repeat it
- [STAR stories](docs/STAR.md)
