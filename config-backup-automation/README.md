# Config backup automation

Backs up the configuration of crane control and terminal automation systems. It pulls the files from several servers into dated snapshots, and refuses to replace a good backup with an empty or suspicious one.

## The problem

Cranes in an automated terminal depend on more than the PLC. Equipment control, job planning, fleet monitoring and event collection each keep their settings on their own server. When a setting is changed by mistake, or a server has to be rebuilt, the equipment may not run properly until the last good files are found.

A batch script with one `robocopy /MIR` line per server is a common first answer. The approach has weak points:

- `/MIR` makes the backup equal to the source. If the source folder is empty, it deletes the backup.
- There is only one copy. A bad change overwrites the good version on the next run.
- A failed copy scrolls past, and the script still ends with "finished".

These are weaknesses of the design, not a record of incidents.

## Background: two versions

| | Original batch script | This repository |
|---|---|---|
| Use | real day-to-day work at a container terminal | not used in production |
| Method | mirror and copy commands, one block per server | Python, config file, dated snapshots, safeguards |
| Evidence | saved manual time, as reported by the author, not measured | automated tests and a demo on synthetic data |

The original is not published. Everything below describes the rebuilt version.

## What it does

- Three job types: a whole folder, a list of named files, and a folder on a Linux host over `scp`
- All servers, paths and file lists live in one JSON file
- Dated snapshots, and a new one only when a file changed
- Refuses a source that is empty, lacks an expected file, or suddenly lost many files
- One failed job never stops the others
- Checks every folder and file-list copy against its source with SHA-256 before it counts as a snapshot
- Dry run, run summary, log file, and a non-zero exit code when a job needs attention
- SSH key only. There is no password setting

```mermaid
flowchart LR
    C[config.json] --> T[backup_configs.py]
    W1[Windows servers<br/>network shares] -->|folder, files| T
    L[Local folder] -->|folder| T
    X[Linux host] -->|scp, SSH key| T
    T --> G{Content<br/>looks right?}
    G -->|no| R[Refuse, keep<br/>old snapshots]
    G -->|same as last| U[No new snapshot]
    G -->|changed| S[(Dated snapshot)]
    R --> O[Summary, log,<br/>exit code]
    U --> O
    S --> O
```

## Try it

Needs Python 3.11 or newer and no packages. The demo builds pretend servers in a temporary folder and removes them afterwards. It opens no network connection.

```shell
python demo/run_demo.py
```

It does a dry run, a first backup and a repeat run. Then it empties one source, removes one server and changes one file. On Windows it also shows what `robocopy /MIR` does with the same empty source. Summary of the step with the faults (snapshot times vary, the path is shortened here):

```text
SUMMARY
  crane-control-settings    REFUSED         0 files  source is empty, existing snapshots kept
  power-monitor-files       UNCHANGED       2 files  same as 20260105T020000123Z
  job-planner-rules         FAILED          0 files  OSError: source not found or not reachable: ...
  fleet-monitor-views       SAVED           4 files  0 added, 1 changed, 0 removed
  event-collector-profiles  UNCHANGED       5 files  same as 20260105T020000123Z
  3 of 5 jobs without problems
```

## Use it

Copy `config.example.json` to `config.json`, edit it, then:

```shell
python backup_configs.py --dry-run
python backup_configs.py
```

| Option | Effect |
|---|---|
| `--config FILE` | settings file, default `config.json` |
| `--dry-run` | read the sources and report, write nothing. `scp` jobs only show their command |
| `--only JOB` | run one job (repeatable) |
| `--accept-shrink JOB` | allow this job to lose many files, for this run (repeatable) |

`run_backup.bat` is a launcher for Windows Task Scheduler. It uses the `config.json` beside it and returns the exit code.

| Exit code | Meaning |
|---|---|
| 0 | every job was saved or unchanged |
| 1 | at least one job was `REFUSED`, `FAILED` or `INCOMPLETE` |
| 2 | the run did not start: bad configuration or backup folder |

### Settings

| Setting | Default | Meaning |
|---|---|---|
| `backup_root` | required | where `snapshots/` and `logs/` go |
| `keep_snapshots` | 30 | snapshots kept per job |
| `max_shrink_percent` | 50 | refuse if the file count falls by more than this |
| `scp_command` | `["scp"]` | program to run, a full path is safest |
| `scp_timeout_seconds` | 300 | limit for one transfer |
| `jobs` | required | see `config.example.json` |

A `folder` or `scp` job can add `must_contain`, a list of files that prove it is the right folder. For `scp`, the paths start with the name of the copied folder, for example `profiles/stream-1.json`. Forward slashes work for network paths: `//server/share/folder`. Relative paths start at the config file.

## Why SSH keys, and no password option

For an unattended job, a password has to be stored somewhere the script can read it. Passed as an argument, it can also show up in the process list and in logs. It opens everything that account can do, and changing it means finding every script that uses it.

With a key, the script holds only a path. Each machine can have its own key, one key can be removed without touching the others, and the server can limit what a key may do. So the tool passes only key options to `scp`, turns password and prompt logins off, and rejects any setting whose name contains "pass".

A key is still a secret. A key for an unattended job often has no passphrase, so:

1. Create a separate key for this job and let only the backup account read the file.
2. Use a server account that can read the config folder and nothing more.
3. Limit the key in `authorized_keys`, for example with `restrict` and a `from=` address.
4. Connect once by hand and compare the host fingerprint with one from the server's administrator. The tool will not accept an unknown host key.

Windows shares use the rights of the account that runs the tool, so there is nothing to store for them either.

## Tests

```shell
python -m unittest discover -s tests -v
```

32 tests, using temporary folders as servers and `demo/fake_scp.py` in place of `scp`.

## Limits

- **Real network copies were not tested.** Windows shares were replaced by local folders and `scp` by a stand-in. Test access, speed and time-outs on your own network first.
- Tested on Windows 11 only, with Python 3.11 and 3.12.
- The checks catch empty, wrong and shrunken sources. They cannot tell that a file's content is wrong. That is what older snapshots are for.
- An `scp` copy is trusted if `scp` reports success. It is not compared with the remote files.
- Permissions, owners and empty folders are not saved.
- In `folder` jobs, links to folders are reported and not followed. In `scp` jobs, `scp` itself follows links on the Linux host. Linked content is then copied without a warning, and a link loop or a link to a large folder can make the job fail or time out. This comes from how `scp` is documented to work, not from a live test.
- Jobs run one after another, so an unreachable server delays the rest until Windows gives up.
- Restoring is a manual copy from a snapshot. Log files are never deleted.
- Configuration files can hold secrets of their own. Limit who can read the backup folder.

## Data note

All data is synthetic. Server names, paths and file contents are invented, and `demo/make_demo_data.py` generates them from a fixed seed.

More: [architecture](docs/ARCHITECTURE.md), [metrics](docs/METRICS.md), [STAR stories](docs/STAR.md).
