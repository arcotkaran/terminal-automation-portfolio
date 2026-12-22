# STAR stories

The original tool was used in day-to-day work at a container terminal. What it changed there is reported by the author and was not measured. All measured numbers below come from the synthetic data in this repository ([METRICS.md](METRICS.md)).

**How it started.** I worked on-site alongside the maintenance team, saw the gap in the daily work, proposed a tool to close it, and built it once it was approved.

## 1. Showing where crane and train time goes

**Situation.** Automated cranes and the systems around them log every order, assignment, lift and landing. The information was there, but spread over large log files, so finding out why a crane was slow or a train waited meant searching by hand.

**Task.** Turn the equipment events into a clear picture of crane and train performance.

**Action.** I built a tool that rebuilds every move from the logs and splits its time into steps: waiting for a crane, approach, lift to landing. Per crane it shows moves, travel with and without a container, and time in automatic, remote and manual mode. Per train it separates late arrival, waiting for work, waiting for a crane, discharge and loading. For rail cranes it compares the distance travelled with the least distance the same containers needed.

**Result.** The tool was used in day-to-day work. It revealed real problems that people acted on, and the terminal tools in this repository together saved hours of manual work each week by the author's estimate. In the public version, a synthetic day of 1,061 moves and 6 trains can be explored down to a single crane and hour.

## 2. Equipment data that can be trusted

**Situation.** Equipment logs are not clean. The same lift is reported by two systems under different crane names, messages arrive late or twice, clocks disagree, and some events do not say which move they belong to.

**Task.** Make sure that a crane is not judged on wrong data.

**Action.** I kept every message unchanged and rebuilt the moves from them in event-time order. An event is linked only when the link is certain. Otherwise it is listed as a finding, never guessed. Ten checks cover, among others, impossible times, missing steps, repeated assignments and a rail crane working in an area it should not enter. From each finding about a message, the user can open the original text with its file and entry number.

**Result.** The same logs give the same result in any order, which tests confirm. In 8 simulated periods with 272 expected findings, none was missed and none was false.

## 3. Fast updates that never break the running dashboard

**Situation.** New logs have to be loaded while people are using the dashboard. Row-by-row database writes made that slow, and a crash halfway could have left no usable data.

**Task.** Make a full update fast, and safe to start at any time.

**Action.** I replaced the row-by-row writes with one set-based insert. The parser builds a separate file and swaps it in only when it is complete. On Windows an open file cannot be replaced, so reads are kept short and the swap waits for them.

**Result.** The bulk write is 44 times faster in a 5,000-row benchmark, and a synthetic day of about 18,700 messages is processed in about 5 seconds on a laptop. After a failed run the live file is identical byte for byte, which a test confirms.

## Short version for an interview

"At a container terminal, automated cranes and the systems around them log everything they do, but the answer to 'why did this train wait?' was buried in those logs. I built a tool that rebuilds each container move from the raw events and shows where time goes: per crane, per train and per step, including travel and automatic, remote or manual mode. The difficult part was trust, because equipment logs contain duplicates, late messages and clock errors. The tool never guesses. It reports what it cannot link, and you can open the original message behind it. It was used in day-to-day work. The public version runs on a terminal simulator that injects known faults, so I can show that the checks find all of them."

## Resume bullets

- Built a performance analysis tool for automated yard and rail cranes, used in day-to-day work at a container terminal. It reconstructs container moves and train visits from raw equipment event logs.
- Broke crane and train time down into waiting, travel, handling and operating mode, and compared rail crane travel with the least travel possible, to show where time is lost.
- Designed ten data integrity checks for equipment logs, covering clock errors, missing steps and zone violations: 272 of 272 expected findings detected with no false alarms (synthetic data).
- Developed the Python, DuckDB and Dash application behind it, with drill-down to the source message, report export, and updates that leave the live data untouched if they fail.
