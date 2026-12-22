# STAR stories

One lead story for each project. The project pages hold the rest.

**How they started:** I worked on-site at a container terminal alongside the maintenance team. Each tool began as a gap or problem I observed there. I proposed a solution, and built it once it was approved. Together the tools saved hours of manual work each week, by my own estimate. Statements about use at the terminal are reported by the author; all figures are from synthetic data ([METRICS.md](METRICS.md)).

## Planning crane services from equipment data

- **Situation:** Cranes were due for service after a number of running hours or days, whichever came first, and every crane was used differently.
- **Task:** Show which services are due next, in a way maintenance staff could check.
- **Action:** I built a dashboard that extends each machine's average daily usage to its service limit, compares that with the calendar interval and takes the earlier date. It shows the reason for every date.
- **Result:** It was used in day-to-day work, helped plan services and revealed real problems that people acted on. On synthetic data, the median error 60 days ahead was 1.4 days.

[More stories](../crane-predictive-maintenance/docs/STAR.md)

## Finding where crane and train time goes

- **Situation:** Cranes and the systems around them logged everything, but finding out why a train waited meant searching large log files.
- **Task:** Turn the raw events into a picture of performance that people could trust.
- **Action:** I built a tool that rebuilds every container move from the logs and splits its time into steps. It links an event only when the match is certain and lists the rest as findings.
- **Result:** It was used in day-to-day work and revealed real problems that people acted on. In the public version, the checks find all 272 planted faults with no false alarms.

[More stories](../terminal-kpi-analytics/docs/STAR.md)

## Making crane counters readable

- **Situation:** Running hours, lifts and brake cycles were spread over equipment logs, some of them zipped.
- **Task:** Produce one overview per crane with the latest value of each counter.
- **Action:** I wrote a tool that finds the newest reading per crane and counter and writes Excel and PDF reports. It compares them with the full list of cranes, so a silent crane is visible.
- **Result:** It was used in day-to-day work, saved manual time and revealed real problems that people acted on. In the public version, all 192 report cells match the known values.

[More stories](../crane-statistics-reporter/docs/STAR.md)

## Backups that cannot erase themselves

- **Situation:** Settings for crane control and planning systems were kept on separate servers. A batch script collected them into one place.
- **Task:** Make sure a fault at a source server could not destroy the last good copy.
- **Action:** I rebuilt the script with dated snapshots, and checks that refuse an empty or suspicious source.
- **Result:** The original script saved manual time. In the demo, mirroring an empty source leaves 0 of 12 files, while the rebuilt version keeps all 12.

[More stories](../config-backup-automation/docs/STAR.md)

## Resume bullets

- Identified gaps while working on-site with the maintenance team at an automated container terminal, then proposed and, once approved, built four tools for crane maintenance, performance, reporting and configuration backup, saving hours of manual work each week by my own estimate.
- Built a predictive maintenance dashboard for automated cranes and spreaders, used in day-to-day work to help plan services from running hours, cycle counts and calendar intervals.
- Developed a performance analysis tool that rebuilds crane moves and train visits from raw equipment logs and shows where time is lost.
- Automated crane counter reporting from equipment logs, saving manual collection time and making silent cranes and missing data visible.
- Automated configuration backups for crane control and terminal systems, then rebuilt the tool so a faulty source cannot replace the last good settings.
