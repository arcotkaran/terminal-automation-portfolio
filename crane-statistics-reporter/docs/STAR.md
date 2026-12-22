# STAR stories

The original tool was used in day-to-day work at a container terminal. This repository holds a rebuilt public version. Results marked *reported by the author* come from that use and were not measured. All figures are measured on the public version with synthetic data, see [METRICS.md](METRICS.md).

**How it started.** I worked on-site alongside the maintenance team, saw the gap in the daily work, proposed a tool to close it, and built it once it was approved.

## 1. Crane counters from equipment logs to a maintenance report

**Situation.** Running hours, lifts and brake cycles show how much a crane has been used. For this fleet they were available as lines in equipment logs, mixed with unrelated events and partly in zip archives.

**Task.** Produce one readable overview per crane with the latest value of each counter.

**Action.** I wrote a Python tool that reads recent plain and zipped logs, keeps the newest reading per crane and counter, translates log names into readable labels, and writes an Excel workbook with one sheet per crane and a printable PDF with one page per crane.

**Result.** The tool was used in day-to-day work and saved manual time collecting counter values, and it revealed real problems that people acted on (*reported by the author*). In the public version, one command turns a log folder into both reports. On the synthetic fleet, all 192 crane and counter cells match the known correct values.

## 2. Showing which cranes are not reporting

**Situation.** Not every crane reports every counter. A strict check would reject usable cranes, and no check would hide real gaps.

**Task.** Make the report honest about missing data and still useful.

**Action.** I compared the readings with a full list of expected cranes and counters and made the allowed number of gaps a setting. In the public version I also stopped treating blank values as zero, and added a sheet listing skipped files and malformed lines.

**Result.** In the public version, silent cranes and missing counters are visible as such. In the demo the tool finds the silent crane, the crane with eight missing counters, the damaged archive and all 77 malformed lines.

## 3. Making the scan faster and simpler

**Situation.** The first version tested every log line against one search string per crane and counter, and had the same parsing code twice, for plain and zipped files.

**Task.** Merge two versions of the script into one maintainable tool without losing valid readings.

**Action.** I replaced the search list with one marker test, one regular expression and a set lookup, put both file types behind one reader, and wrote a benchmark that checks both methods give the same result.

**Result.** The scan is more than 10 times faster on the demo logs and more than 25 times faster on logs with more unrelated lines. There is one parser to maintain, covered by tests.

## 4. History without duplicates

**Situation.** Each report showed only the current values. The same logs could be read more than once.

**Task.** Keep past values without filling the database with repeats.

**Action.** I added a SQLite history that stores a reading only when its value differs from the one before it in time, with crane, counter and time as the key.

**Result.** In the demo the first run stores 158 rows and a second run on the same logs stores none. Older logs can be loaded later and land in the right place.

## Short interview version

"Cranes count their own work: hoist hours, brake cycles, lifts. Those numbers tell you how much wear a crane has seen, but ours were buried in equipment logs, some of them zipped. I built a tool that finds the latest value of each counter per crane and writes an Excel and a PDF report. It was used in day-to-day work and saved manual time. The interesting part was missing data: the tool compares against the full list of expected cranes and counters, so a silent crane shows up instead of disappearing. For my public portfolio I rebuilt it with synthetic logs and tests, and made the log scan more than 10 times faster in my benchmark."

## Resume bullets

- Built a crane fleet reporting tool, used in day-to-day terminal work, that turns equipment logs into per-crane running hours, lifts, brake cycles, distance and energy, and saved manual data collection time.
- Designed data checks that show silent cranes, missing counters and damaged log archives, so gaps in equipment data are visible to maintenance staff.
- Added a change-only history of crane counter values in SQLite, so past readings are kept without duplicates.
- Rebuilt the tool in Python as a public version with a synthetic crane log generator and 58 automated tests; the log scan is more than 10 times faster than the original search method in a benchmark on synthetic logs.
