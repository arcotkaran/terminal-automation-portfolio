# Metrics

All figures were measured on synthetic logs from this repository. They say how the code performs, not what it achieved at a real terminal.

**Machine:** laptop, 11th Gen Intel Core i7-11850H (16 logical processors), Windows 11, Python 3.12.8, DuckDB 1.4.3. Timings on another machine will differ.

## Measured

| Metric | Value | How it was measured |
|---|---|---|
| Parse, 24 h of logs | 5.3 s for 18,742 messages, 6.1 MB of text (1.2 MB on disk): about 3,500 messages/s | Median of 3 full runs of `pipeline.run()`: reading, building, commit, checkpoint and file swap |
| Parse, 96 h of logs | 20.2 s for 76,529 messages, 24.8 MB of text (8.3 MB on disk): about 3,800 messages/s | Same |
| Bulk write | 0.054 s with `insert_rows`, 2.39 s with `executemany`, for 5,000 rows: 44 times faster | Median of 3, same rows and table, in-memory database, one transaction each |
| Fault detection | 272 expected findings, 0 missed, 0 unexpected | 8 simulated periods of 14 h with different seeds, compared by category with the generator's manifest |
| Report export | 1.0 s, 5.3 MB | One run on the 24 h dataset |

```sh
python -m tools.benchmark
```

It takes about two to three minutes and prints all of the above. The values come from one complete run. Timings vary between runs with the load on the laptop.

Fault detection shows that the checks find the ten kinds of problem they were written for. The generator and the checks have the same author, so it says nothing about kinds of problem that neither of them knows.

Four times as many logs took 3.8 times as long, so run time grows about in proportion within this range. Larger volumes were not measured.

## Tests

| Metric | Value | Command |
|---|---|---|
| Automated tests | 70, all passing | `python -m pytest` |
| Tables covered by the regression baseline | 20 of 20, one hash per column (except the two run times in `parser_runs`) | `python -m pytest tests/test_pipeline.py` |

## Facts from the code

| Fact | Value | Where |
|---|---|---|
| Message types | 11 | `kpi_core/messages.py`, `synthetic/emit.py` |
| Tables | 20 | `kpi_core/database.py` |
| Kinds of integrity finding | 10 | [ARCHITECTURE.md](ARCHITECTURE.md#integrity-findings) |
| Web app pages | 8 | `web/app.py` |

## Demo dataset

`python generate_logs.py` with default settings writes 20,182 log entries for 1,061 moves and 6 trains. The parser finds 1,063 moves: two of the deliberate faults are second orders for the same container, each with its own move id. It reports 23 findings, all of them expected.
