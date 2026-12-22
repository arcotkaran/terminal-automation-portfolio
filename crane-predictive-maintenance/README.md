# Crane Predictive Maintenance Dashboard

Usage data from automated container cranes, turned into a service schedule. The dashboard reads equipment counters (hoist, trolley and gantry hours, twistlock cycles), forecasts when each crane and spreader reaches its service limit, and shows what is due next and why.

**Used in practice:** the original tool was used in day-to-day work at a container terminal, helped plan services and revealed real problems that people acted on. This is reported by the author, not measured here.

**All data here is synthetic.** The fleet, counters, service tasks, limits and records are made up. This is a cleaned-up and corrected public version, not the exact code that was in use.

## The problem

Cranes and spreaders wear with use, so they need service after a number of running hours, after a number of days, or whichever comes first. Three things make that hard to track by hand:

- Each crane is used differently, so the same limit falls due on different dates.
- A spreader (the frame that grips the container) moves between cranes and has no usage counter of its own. The counters stay with the crane.
- Equipment data has faults: counters restart at zero after a controller swap, readings go missing, and two cranes can report the same spreader.

## What it does

| Page | Purpose |
|---|---|
| Fleet Health | One card per machine: services and inspections as two rings, plus the number of overdue tasks |
| Detailed Analysis | Forecast for one task, with usage history and a what-if service limit |
| Spreader Movement | Where each spreader is and has been, and which cranes report the same one |
| Maintenance Overview | Services due in the next 7 to 180 days |
| Overdue Services | Everything past its date |
| Smart Planner | Tasks on one machine that fall close enough together for one visit |
| Maintenance Records | Service log and maintenance windows |
| Admin | Log services, book windows, import plans from CSV, manage users (login required) |

## How the forecast works

It is **linear extrapolation, not machine learning**. For each machine and task:

```text
usage date = last reading + (limit - usage since last service) / average daily usage
time date  = last service + calendar interval
due date   = whichever comes first
```

A spreader in storage collects no usage, so its usage date is counted from today instead of from its last reading. If a service was logged after the last reading, the count starts at the service.

The average is total usage divided by total elapsed days. Every forecast can be checked with a calculator, and there is no model to train. It cannot see failures coming: it predicts when a service limit is reached, not when a part breaks.

## Architecture

```mermaid
flowchart LR
    Gen[generate_demo_data.py<br/>seeded, synthetic] --> DB[(SQLite)]
    Fleet[fleet_map.csv] --> Engine
    Cat[service_catalogue.csv] --> Engine
    DB --> Engine[prediction_engine.py<br/>usage + time forecast]
    Engine <--> Cache[(predictions cache)]
    Engine --> UI[Streamlit pages]
    CSV[Plan CSV] --> Import[plan_import.py<br/>validation]
    Import --> UI
    UI -->|admin only| DB
    Auth[auth.py<br/>bcrypt] --> UI
```

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## Run it

Python 3.12 was used for development and testing.

```shell
pip install -r requirements.txt
python generate_demo_data.py
streamlit run app.py
```

The generator prints a random admin password once. To choose your own, set the `DEMO_ADMIN_PASSWORD` environment variable first (at least 10 characters, at most 72 bytes). Running it again with `--force` replaces the demo database.

To try the import, open Admin > Maintenance windows and upload `data/example_plan.csv`. It has two good rows and one example of each kind of rejected row.

## Tests

```shell
pip install -r requirements-dev.txt
python -m pytest
```

109 tests cover the forecast, database, login, CSV validation, planner and health scores. They also open every page of the real app on generated data.

## Technology

| Choice | Why |
|---|---|
| Streamlit | A usable web interface in Python alone. The cost: the page script runs again on every click, so forecasts are cached |
| SQLite | One file and no server. Enough for one site with a few people writing |
| pandas | Counter histories are time series |
| Altair | Charts with tooltips and zoom from a short description |
| bcrypt | Slow, salted password hashes |

## Limits

- The forecast assumes future usage looks like the average of all past usage. It reacts slowly when workload changes.
- Spreader usage is only as good as the spreader id the crane reports. The app warns about duplicates but cannot tell which crane is right. While two cranes report the same one, the larger usage increase counts, so a service may come up too early.
- Usage between the last sighting of a spreader on one crane and the first on the next is not counted: at most about one reading interval per move.
- A false zero reading looks like a counter reset and would add the counter's full value to the usage.
- Only the Admin page needs a login. Everyone who can reach the app can read the other pages, and viewer accounts give no extra access. Run it behind HTTPS on a trusted network.
- The login lock is kept in memory, so a restart clears it.
- Collecting data from real equipment is not included, because that part depended on a proprietary log format.
- Forecast accuracy has only been measured on synthetic data. See [docs/METRICS.md](docs/METRICS.md).

## More

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, data model, decisions
- [docs/METRICS.md](docs/METRICS.md): numbers and how to reproduce them
- [docs/STAR.md](docs/STAR.md): project stories
