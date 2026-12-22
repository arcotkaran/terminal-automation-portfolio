# STAR stories

Two versions appear here. The **original batch script** was used in real day-to-day work at a container terminal. The **rebuilt version** in this repository was tested with synthetic data and simulated servers, and has not been used in production.

**How it started.** I worked on-site alongside the maintenance team, saw the gap in the daily work, proposed a script to close it, and built it once it was approved.

## 1. Crane system settings in one place, and a backup that cannot erase itself

**Situation.** Crane control, job planning and monitoring systems at a container terminal kept their settings on separate servers. A batch script collected them into one backup folder and was used in day-to-day work.

**Task.** Keep the convenience, and make sure a fault at a source server could not destroy the last good settings.

**Action.** I reviewed how the script behaves when a server folder exists but is empty: `robocopy /MIR` then deletes everything in the backup. In the rebuilt version I replaced the mirror with dated snapshots and added checks before each save. The source must not be empty, must hold the files I expect, and must not have lost more than half its files.

**Result.** The original script saved manual time (reported by the author, not measured). For the rebuilt version, the demo with synthetic data shows the difference: `robocopy /MIR` from an empty folder takes the mirror from 12 files to 0, while the new tool refuses that source and keeps all 12. A test covers each check.

## 2. One dead server must not hide or block the rest

**Situation.** Settings for one crane system are spread over several servers. If one server does not answer, the others still need their backup, and someone has to notice the gap. A plain batch script prints "finished" either way.

**Task.** Make each failure visible without letting it stop the other backups.

**Action.** In the rebuilt version, each job has its own result, so an error is recorded and the next job starts. Every run ends with a summary, a log file and an exit code that a scheduler can act on. A dry run shows what would happen first.

**Result.** In the demo, one source is empty and one server is missing. The other three jobs still finish, both problems are named in the summary, and the exit code is 1.

## 3. Access to a Linux server on the control network

**Situation.** Equipment data also passes through Linux servers, and an unattended backup needs a way to log in to them.

**Task.** Design that login for the rebuilt version so that no credential sits in the script, the config or the process list.

**Action.** I chose SSH keys as the only method. The config holds just the path of the key. The tool turns password and prompt logins off, requires a known host key, and rejects any setting that looks like a password. I wrote down how to limit what the key can do on the server.

**Result.** The rebuilt version has no password option, and tests check both the `scp` options and the rejection. The transfer was tested with a stand-in for `scp`, not on a live server.

## Short interview version

"Cranes in an automated terminal depend on settings spread over several servers. We used a batch script in daily work to collect them in one place, and it saved manual time. Later I looked at how it could fail. The weak point was the mirror command: an empty source would wipe the backup. So I rebuilt it in Python with dated snapshots, checks that refuse a suspicious source, and SSH keys for the Linux side. The rebuilt version is a portfolio project. I tested it with simulated servers, including the failure cases, but it has not run in production."

## Resume bullets

- Automated the collection of crane control and terminal system settings from several servers with a batch script used in day-to-day work, which saved manual time.
- Rebuilt the script as a portfolio project with dated snapshots, so an empty, wrong or sharply reduced source cannot replace the last good settings.
- Designed fault isolation for the rebuilt version: one unreachable server is reported and does not stop the other backups.
- Tested the rebuilt version with 32 automated tests on simulated servers, covering missing servers, dropped transfers and damaged copies.
