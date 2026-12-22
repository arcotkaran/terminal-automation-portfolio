# Architecture

## Components

| File | Job |
|---|---|
| `crane_stats/cli.py` | Arguments, order of steps, messages, exit code |
| `crane_stats/counters.py`, `counters.csv` | Counter list: log name, label, units, report order |
| `crane_stats/logs.py` | Choose files, open plain and zipped logs, parse lines, keep the newest reading |
| `crane_stats/summary.py` | One table per expected crane, missing values, completeness |
| `crane_stats/excel_report.py`, `pdf_report.py` | Layout only, no calculations on the data |
| `crane_stats/history.py` | Optional SQLite history |
| `tools/generate_logs.py` | Synthetic logs with known faults, plus the correct answer |
| `tools/benchmark.py` | Compares two ways to find counter lines |

## Data flow

1. `recent_files` sorts `.log` and `.zip` files by modification time and keeps the newest N.
2. `scan_file` reads one file line by line into its own result: newest reading per (crane, counter), plus counts.
3. `scan_files` merges the results. A file that fails is listed with its reason and contributes nothing.
4. `build_tables` goes through every expected crane and counter, so gaps show up as rows without a value.
5. Both reports are written from the same tables. History, if enabled, is written from the raw readings.

## Log format

The format was invented for this repository. A counter line is:

```
2026-01-15T08:30:00.250Z STAT crane=CRANE-01 counter=hoist_run_time value=123456
```

Times are UTC. Crane and counter names may hold letters, digits, `_`, `.` and `-`. Values are whole or decimal numbers, zero or higher. All lines without ` STAT ` are ignored. A line with ` STAT ` that does not match the full format is counted as malformed.

## Data model

In memory: `(crane, counter) -> Reading(timestamp, raw value)`.

In SQLite, one table:

| Column | Type | Note |
|---|---|---|
| `crane` | TEXT | Primary key, part 1 |
| `counter` | TEXT | Primary key, part 2. The log name, not the label |
| `read_at` | TEXT | Primary key, part 3. UTC, ISO 8601 with milliseconds |
| `raw_value` | REAL | In the unit used by the log |

## Design decisions

**One parser for plain and zipped logs.** `read_lines` hides the difference and yields text lines. The first version of the tool had the same parsing code twice, once per file type, so each fix had to be made twice.

**Marker first, then regex, then set lookup.** The first version built one search string per crane and counter and tested each line against all of them. The work per line grew with fleet size times counters. Now a line needs one substring test, and only counter lines reach the regex. See [METRICS.md](METRICS.md).

**Newest by timestamp.** Lines can reach a log late and archives can overlap, so position is not reliable. If two readings have the same timestamp, the one read later wins.

**A blank value is malformed, not zero.** The first version read a blank as 0. For a counter that only grows, a false zero looks like a reset, so the previous good value is kept instead.

**All or nothing per file.** If any part of an archive is damaged, none of its readings are used. This can lose good readings, but the report never rests on a file that failed its checksum. The Run details sheet names the file.

**Expected cranes come from the arguments, not from the logs.** A silent crane still gets a row and a sheet. Crane or counter names that are not expected are counted on the Run details sheet, so a misspelled name can be noticed.

**Completeness is a threshold.** A few counters may be missing for harmless reasons, and requiring all of them would reject usable cranes. A crane with no readings is never complete, whatever the threshold.

**History stores raw values under log names.** Changing a label or unit in `counters.csv` then does not split the history. A value is stored only if it differs from the stored one just before it in time. The trade-off: the history shows when a value changed, not each time it was checked.

**The counter list is one CSV file.** Search list, labels, order and units used to be separate or missing. Someone who does not write Python can edit the file. Invalid or duplicate rows stop the run with the row number.
