# Crane statistics reporter

Collects the maintenance counters of a container crane fleet (running hours, lifts, brake cycles, distance, energy) from equipment logs and puts the latest value per crane into an Excel and a PDF report. It shows which cranes and counters are missing, and can keep a history in SQLite.

I built the original tool for a container terminal, where it was used in day-to-day work. This is a rebuilt public version with an invented log format and synthetic data.

## Problem

Wear on a crane follows its use: hoist hours, brake cycles, lifts, distance travelled. The crane controls count all of this, and maintenance and reliability staff need the current values per crane. Here the values are only available as lines in large text logs, mixed with unrelated events, spread over many files, and partly in zip archives. Some cranes or counters may be missing, and that has to be visible in the report.

## Use in practice

Reported by the author, not measured: the original tool was used in day-to-day work and saved manual time collecting counter values, and it revealed real problems that people acted on. No separate figure is available for this tool. Measured results, all on synthetic data, are kept separate in [docs/METRICS.md](docs/METRICS.md).

## What it does

- Reads the most recent `.log` and `.zip` files in a folder.
- Keeps the newest reading per crane and counter, by the timestamp in the line, not by its position in the file.
- Converts raw units (s, m, kg, Wh) to report units (h, km, t, kWh).
- Marks each crane complete or incomplete against a threshold you set. Missing values show as `N/A`, never as zero.
- Writes an Excel workbook: a summary, one sheet per crane, and a sheet with run details (files read, files skipped, malformed lines).
- Writes a PDF: a fleet summary, then one page per complete crane.
- Optionally stores changed values in SQLite. Running it again on the same logs adds no rows.

```mermaid
flowchart LR
    A[Log folder<br/>.log and .zip] --> B[Pick the N most<br/>recent files]
    B --> C[Parse counter lines,<br/>keep the newest reading]
    D[counters.csv<br/>labels, units] --> C
    D --> E
    C --> E[Convert units,<br/>check completeness]
    E --> F[Excel report]
    E --> G[PDF report]
    C -. optional .-> H[(SQLite history)]
```

## Run it with demo data

Needs Python 3.10 or newer (tested on 3.12, Windows). Use a virtual environment.

Windows Command Prompt:

```shell
python -m venv .venv
.venv\Scripts\activate
```

Linux or macOS:

```shell
python3 -m venv .venv
source .venv/bin/activate
```

Then install, generate the demo logs and run the tool:

```shell
python -m pip install -r requirements.txt
python tools/generate_logs.py
python -m crane_stats --logs demo/logs --output demo/output --db demo/history.db
```

This writes `demo/output/crane_statistics.xlsx` and `demo/output/crane_statistics.pdf`. The demo logs contain faults on purpose, so expect 6 of 8 complete cranes, one skipped zip file and 77 malformed lines.

**If you see `FPDF.cell() got an unexpected keyword argument 'new_x'`:** the old `fpdf` package is installed next to `fpdf2`. Both use the import name `fpdf`, and the old one can overwrite the new one. A new virtual environment avoids this. To repair an existing one, activate it and run:

```shell
python -m pip uninstall -y fpdf fpdf2
python -m pip install -r requirements.txt
```

| Option | Default | Meaning |
|---|---|---|
| `--logs` | required | Folder with `.log` and `.zip` files |
| `--output` | required | Folder for the reports |
| `--recent-files N` | 20 | Read only the N most recently modified files |
| `--max-missing N` | 2 | A crane is complete with at most N counters missing |
| `--cranes N` | 8 | Fleet size: expect `CRANE-01` to `CRANE-N` |
| `--counters CSV` | bundled file | Counters to report, with labels and units |
| `--db FILE` | off | Also keep history in this SQLite file |

The exit code is 0 on success, 1 if a report or the history could not be written or no readings were found, and 2 for wrong arguments.

## Tests

In the same virtual environment:

```shell
python -m pip install -r requirements-dev.txt
python -m pytest
```

There are 58 tests. The main one compares all 192 Excel cells (8 cranes x 24 counters) with what the log generator recorded while writing the logs.

## Tech choices

| Choice | Why |
|---|---|
| Python, plain command line | Easy to schedule, no server needed |
| Streaming scan with a dictionary | Only the newest reading per counter stays in memory, so no data frame library is needed |
| openpyxl | Writes real numbers and dates, so the sheets can be sorted and filtered |
| fpdf2 | Makes a simple table PDF without an external program |
| SQLite | History in one file, and part of Python |

More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), measurements in [docs/METRICS.md](docs/METRICS.md), project stories in [docs/STAR.md](docs/STAR.md).

## Limits

- Files are chosen by modification time. Copying logs can change that time and so the choice.
- A counter that last reported before the chosen files is shown as missing. Raise `--recent-files` to look further back.
- The newest timestamp wins. A crane with its clock set in the future would hide later readings.
- Counter resets, for example after replacing a controller, are not detected.
- Crane names must follow `CRANE-NN`. Subfolders and zip files inside zip files are not read.
- The history has no report or chart yet. Query it with any SQLite tool.

## Data note

All data is synthetic. The log format, crane names, counter names and values were invented for this repository and come from a seeded generator.
