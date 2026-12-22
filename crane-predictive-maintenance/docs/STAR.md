# Project stories

Numbers come from synthetic demo data. See [METRICS.md](METRICS.md). Statements about use at the terminal are reported by the author and were not measured.

**How it started.** I worked on-site alongside the maintenance team, saw the gap in the daily work, proposed a tool to close it, and built it once it was approved.

## 1. Planning crane services from equipment data

**Situation.** Cranes at a container terminal were due for service after a number of running hours or a number of days, whichever came first. Every crane was used differently.

**Task.** Use the running hours and cycle counts the cranes already recorded to show which services are due next, in a way that maintenance staff could check.

**Action.** I built a forecast that extends each machine's average daily usage to its service limit, compares that with the calendar interval, and takes the earlier date. I chose simple arithmetic over machine learning because the limits are fixed numbers and there was no failure data to learn from. The dashboard shows the reason for each date, the history behind it, and a what-if limit.

**Result.** The dashboard was used in day-to-day work, helped plan services and revealed real problems that people acted on (reported by the author). In a check of the public version on synthetic data, the median error 60 days ahead was 1.4 days.

## 2. Following a spreader that has no counter

**Situation.** Spreaders move between cranes, but the usage counters belong to the cranes. Two cranes can also report the same spreader by mistake.

**Task.** Work out how much each spreader has been used, wherever it was.

**Action.** I rebuilt each spreader's stays from the id reported by the cranes and linked them to the crane counters. While preparing the public version, a review showed that the calculation still mixed the counters of different cranes, and that it counted work done by a replacement spreader. I changed it to add up the counter increase within each stay only, and wrote tests for both cases. A second review found two more faults: usage stopped counting while two cranes reported the same id, and spreaders in storage became overdue without being used. Both are fixed and tested. Conflicting reports are shown as warnings, and the larger usage increase counts until they are resolved.

**Result.** In the public version, usage follows the spreader and no longer jumps when it moves. The planted conflict in the demo data is found. The remaining errors are documented: up to about one reading interval is missed per move, and usage may be too high during a conflict.

## 3. Keeping the service list fast and up to date

**Situation.** Streamlit runs the page again on every click, and forecasting the whole fleet each time was slow. An early cache fixed the speed, but it was not refreshed when a service was logged, so the list could show work that was already done.

**Task.** Keep pages fast and the list up to date.

**Action.** For the public version, I stored the forecasts with a fingerprint of everything they depend on: the date, the readings, the service log, the configuration and the code. A page load compares fingerprints and recomputes only when something changed. A test logs a service through the real form and checks that the forecast moves.

**Result.** On the demo data, loading forecasts takes about 9 ms from the cache instead of about 640 ms. No page has to clear the cache itself.

## 4. Importing maintenance plans safely

**Situation.** Maintenance plans arrived as files and had to be entered into the schedule. An early prototype used a language model to read them.

**Task.** Import plans so that wrong rows are caught and explained before anything is saved.

**Action.** I replaced document reading with a CSV format and explicit rules. Each row is sorted into valid, duplicate or error, with a reason and a line number. Rows are checked against the fleet map, the stored schedule and each other. Dates are read as day-first or ISO only, and anything that does not fit is refused. Overlaps are checked again at the moment of saving.

**Result.** The same file always gives the same outcome. The demo plan has nine rows: two are accepted, one is a duplicate and six are rejected, each for a different reason.

## Short interview version

"I built a maintenance dashboard for automated cranes and spreaders at a container terminal. It takes the running hours and cycle counts the machines record, compares them with service limits and calendar intervals, and shows what is due next. We used it in day-to-day work and it helped plan services. The forecast is a straight line, not machine learning, so maintenance staff can check every date. The hard part was the spreaders: they move between cranes but have no counters, so I worked out their usage from where they were attached and when. For the public version I rebuilt it with synthetic data and tests. That review turned up real bugs, such as service lists that did not refresh, and those are fixed there."

## Resume bullets

- Built a predictive maintenance dashboard for container cranes and spreaders, used in day-to-day work to help plan services from running hours, cycle counts and calendar intervals
- Tracked usage of spreaders that move between cranes and have no counter of their own, by linking spreader ids to crane counters and flagging conflicting reports
- Handled typical equipment data faults in the public version: counter resets, missing readings and duplicate ids
- Implemented in Python, SQLite and Streamlit. The public version has 109 automated tests, a validated maintenance plan import and a synthetic data generator
