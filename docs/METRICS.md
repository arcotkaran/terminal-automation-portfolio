# Metrics

Measured on the public versions with synthetic data, on one Windows 11 laptop with Python 3.12. They show how the code performs, not what it achieved at a real terminal. Each project's own page gives the method and the command.

| Project | Metric | Value |
|---|---|---|
| All | Automated tests | 269 (109 + 70 + 58 + 32), all passing |
| [Predictive maintenance](../crane-predictive-maintenance/docs/METRICS.md) | Forecast error, 60 days ahead | 1.4 days median, 4.7 days worst, 40 counters |
| | Page data from the cache | about 9 ms, against about 640 ms for a full forecast |
| [KPI analytics](../terminal-kpi-analytics/docs/METRICS.md) | Log processing | about 3,500 messages per second, from reading files to the published dataset |
| | Planted data faults found | 272 of 272, no false alarms |
| | Bulk database write | 44 times faster than row by row, 5,000 rows |
| [Statistics reporter](../crane-statistics-reporter/docs/METRICS.md) | Report cells correct | 192 of 192 |
| | Log scan | more than 10 times faster than the original search method, rebuilt for the public log format |
| [Config backup](../config-backup-automation/docs/METRICS.md) | Files left after mirroring an empty source | 12 of 12 kept, against 0 with a plain mirror |

## How far to trust these

- The synthetic cranes work at a steady rate, which suits a straight-line forecast. Expect larger errors on real equipment.
- The planted faults and the checks that find them have the same author. The result shows the checks work, not that they cover every fault.
- Timings depend on the machine.

## Reported by the author, not measured

The original tools were used in day-to-day work at a container terminal. The maintenance dashboard helped plan services. The maintenance dashboard, the KPI tool and the statistics reporter each revealed real problems that people acted on. The author estimates that the tools together saved hours of manual work each week.
