# Metrics

All results come from synthetic data (seed 7) or are plain facts about the code. Nothing here was measured on real terminal data. The effect of the original tool in daily use was not measured, so it is described in words in [STAR.md](STAR.md) and has no figure here.

Run the commands from this folder, in a virtual environment set up as in the [README](../README.md#run-it-with-demo-data), after `python -m pip install -r requirements-dev.txt`.

| Metric | Value | How measured | Command |
|---|---|---|---|
| Tests | 58 passed | pytest | `python -m pytest` |
| Report accuracy (synthetic) | 192 of 192 crane and counter cells correct | Excel values, units and times compared with what the generator recorded, including 34 cells that must be `N/A` | `python -m pytest tests/test_reports.py` |
| Malformed lines found (synthetic) | 77 of 77 | Count on the Run details sheet compared with the generator, 20 newest files | same |
| Damaged files (synthetic) | 1 of 1 skipped and named in the report | Zip file cut in half by the generator | same |
| Rows added by a second run | 0 (first run: 158) | Same logs, same database | same |
| Demo run time (synthetic) | about 0.3 s for 83,970 lines | `Done in` line, single run | see README |
| Scan speed, 3 unrelated lines per counter line (synthetic) | More than 10x faster (12x to 16x seen). Example: 0.13 s, was 1.84 s | Range over repeated benchmark runs, 106,085 lines | `python tools/benchmark.py` |
| Scan speed, 20 unrelated lines per counter line (synthetic) | More than 25x faster (28x to 36x seen). Example: 0.42 s, was 13.42 s | Range over repeated benchmark runs, 576,099 lines | `python tools/benchmark.py --noise 20 --repeats 2` |
| Counters reported | 24 per crane | Rows in `counters.csv` | - |
| Runtime dependencies | 2 (openpyxl, fpdf2) | `requirements.txt` | - |

In the accuracy test, raw values, times and gaps come from the generator, which does not use the tool's parser. The unit conversion is the tool's own function, checked separately in `tests/test_summary.py`.

## About the speed comparison

"Was" is the search method of the first version (one search string per crane and counter, here 192), rebuilt for the public log format in `tools/benchmark.py`. It is not the original script. Both methods share the same file reading and line parsing, and the benchmark stops if their results differ.

Each benchmark run reports medians. The ratio still varies between runs, so the table gives the range seen and a rounded-down headline. It also depends on the share of unrelated lines, the fleet size and the number of counters. Times are from one Windows 11 laptop with Python 3.12.8 and will differ elsewhere.
