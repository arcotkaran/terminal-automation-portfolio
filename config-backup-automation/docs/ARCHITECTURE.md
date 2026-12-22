# Architecture

One Python file with no dependencies, a JSON config, and a small batch launcher.

## Components

| Part | Role |
|---|---|
| `load_config` | checks the whole config before any copy, turns paths into absolute ones |
| `run_all` | runs jobs in order and turns any error into a result for that job |
| `run_job` | one job from reading the source to publishing the snapshot |
| `check_content` | the safeguard: decides whether the content may become a snapshot |
| `fetch_scp` | runs `scp` with key-only options |
| `write_summary` | prints the result table and picks the exit code |
| `demo/` | synthetic data, stand-in for `scp`, demo script |

## Data flow of one job

```mermaid
flowchart TD
    A[Read source: path and SHA-256 of each file] --> B{Empty, expected file missing,<br/>or large shrink?}
    B -->|yes| R[REFUSED]
    B -->|no| C{Same as last snapshot?}
    C -->|yes| U[UNCHANGED]
    C -->|no| D[Copy to .partial folder]
    D --> E{Copy equals source?}
    E -->|no| F[FAILED, partial copy removed]
    E -->|yes| G[Rename to dated folder]
    G --> H[Remove snapshots beyond the limit]
    H --> S[SAVED]
```

An `scp` job copies to the `.partial` folder first, because the content cannot be inspected before it arrives. The same checks then run on that copy.

## Data on disk

```text
backups/
  logs/run-20260105T020000123Z.log
  snapshots/
    crane-control-settings/
      20260104T020000087Z/      complete copy
      20260105T020000123Z/      complete copy
```

Snapshots are plain folders, so a restore needs only a file manager. Names are UTC times, so they sort correctly and do not repeat when clocks change. There is no index or database: the last snapshot is read again on every run.

## Decisions and trade-offs

**Snapshots instead of a mirror.** A mirror has one version, so any mistake at the source reaches the only backup. Full copies use more disk space. Configuration files are small and unchanged runs add nothing, so that was acceptable.

**Refuse, then ask.** A large drop in file count may be a real clean-up. The tool stops and names the option that allows it once. An empty source has no override.

**Python copy instead of `robocopy`.** The checks must run before anything is replaced, and a Python copy can be tested on local folders. The cost is losing `robocopy`'s restart mode and permission copying, which matter little for small config files.

**Publish by rename.** A snapshot gets its dated name only when it is complete. After a crash, only a `.partial` folder remains. The next run reports it but does not delete it, because another run could still be using it.

**Named files that are missing give `INCOMPLETE`.** The files that exist are saved, the missing ones are named, and the exit code is 1. An incomplete run removes no old snapshots, so it cannot push out a complete one.

**Strict configuration.** Unknown settings are errors. A misspelt `keep_snapshots` that is silently ignored would be found only when an old snapshot is needed.

**Copy into the current folder with `scp`.** `scp` reads `C:\folder` as host `C` in some builds. Running it inside the target folder and copying to `.` avoids that.
