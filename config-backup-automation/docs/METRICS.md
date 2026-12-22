# Metrics

These are results of the rebuilt version in this repository, which has not been used in production. They come from synthetic data on one Windows 11 laptop with Python 3.11 and 3.12. They describe how the tool behaves, not its effect at a real site. Real network copies were not measured. Run the commands from the project folder.

| Metric | Value | How measured | Command |
|---|---|---|---|
| Files left after an empty source, `robocopy /MIR` | 0 of 12 | demo step 5, local folders | `python demo/run_demo.py` |
| Files left after an empty source, this tool | 12 of 12 | demo step 4 | `python demo/run_demo.py` |
| Jobs that still finish when one source is empty and one server is missing | 3 of 3 healthy jobs | demo step 4 | `python demo/run_demo.py` |
| New snapshots when nothing changed | 0 for 5 jobs | demo step 3 | `python demo/run_demo.py` |
| Demo checks passed | 7 of 7 | the demo exits with 1 if any fails | `python demo/run_demo.py` |
| Automated tests passed | 32 of 32 | `unittest` result | `python -m unittest discover -s tests` |
| Third-party packages | 0 | only standard library imports | read the imports in `backup_configs.py` |
| Settings that accept a password | 0 | such settings are rejected, three spellings tested | `python -m unittest discover -s tests -k password` |

On a system other than Windows, the demo skips step 5 (6 checks) and three tests are skipped. That case was not run.

## Reported by the author, not measured

The original batch script, which is not published, was used in day-to-day work and saved manual time. No figure was recorded, so none is given. This says nothing about the rebuilt version.
