# Metrics

Every number comes from this repository. **Data-based results are synthetic** and say nothing about a real terminal.

## Code facts

| Metric | Value | How to check |
|---|---|---|
| Automated tests | 109, all passing | `python -m pytest -q` |
| Dashboard pages | 8, each opened by a test | `python -m pytest -q tests/test_app.py` |
| Database tables | 6 | `SCHEMA` in `crane_maintenance/database.py` |
| Service tasks in the demo catalogue | 28 | `python scripts/measure.py` |
| Main page script | from about 1,700 lines in one file to 41 lines in `app.py` plus page modules | Line count; the original is private |

## Results on synthetic data

Measured with `python scripts/measure.py`, seed 7, 365 days.

| Metric | Value |
|---|---|
| Demo fleet | 8 cranes, 10 spreaders |
| Generated data | 15,930 readings, 713 service records, 16 maintenance windows |
| Forecasts per run | 242 |
| Overdue tasks found | 14 |
| Possible combined visits, 14-day window | 60 |
| Spreader conflicts found | 1 of 1 planted |
| Full forecast run | about 640 ms (middle of six script runs, which gave 520 to 830 ms) |
| Page data from the cache | about 9 ms (middle of the same six runs, 8 to 12 ms) |

Times are from one Windows laptop with Python 3.12 and will differ elsewhere. The counts are the same on every run.

## Forecast check on synthetic data

Each crane counter is forecast from its first half year. The result is compared with the day the usage 60 days ahead was really reached. There are 40 counters.

| Daily average calculated as | Readings used | Median error | Worst error |
|---|---|---|---|
| Total usage / total time (current) | all | 1.4 days | 4.7 days |
| Mean of the rate in each interval (earlier version) | all | 2.3 days | 3.7 days |
| Total usage / total time (current) | random 30% | 1.5 days | 4.4 days |
| Mean of the rate in each interval (earlier version) | random 30% | 1.6 days | 2.7 days |

How to read this:

- The current method has the lower median error, but the earlier one has the smaller worst case. On this data neither wins clearly.
- The current method was chosen for another reason: a few readings minutes apart can distort a mean of rates badly. `test_average_is_not_skewed_by_uneven_sampling` shows a small example.
- The generator produces steady usage with random noise, which suits any straight-line method. Real workload has seasons and quiet periods, so expect larger errors there.

## Reported by the author, not measured

The original tool was used in day-to-day work at a container terminal, helped plan services and revealed real problems that people acted on. No figures are available for this.

## Not measured

Effect on downtime, cost or planning time, and accuracy on real equipment.
