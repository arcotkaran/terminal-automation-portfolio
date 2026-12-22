# Architecture

The system turns crane counters and spreader ids into service dates. This describes the public version.

## Components

| File | Responsibility |
|---|---|
| `app.py` | Start-up, page choice, loads the data every page needs |
| `crane_maintenance/prediction_engine.py` | Service catalogue, usage history, forecast, cache rules |
| `crane_maintenance/database.py` | All SQL. Nothing else opens the database |
| `crane_maintenance/fleet.py` | Translates between machine names and telemetry ids |
| `crane_maintenance/plan_import.py` | Checks uploaded plans, without touching the database |
| `crane_maintenance/health.py` | Health scores |
| `crane_maintenance/planner.py` | Groups services into visits |
| `crane_maintenance/auth.py` | Login, password rules, lock after failures |
| `crane_maintenance/ui/` | One module per page or group of pages |
| `config/` | Fleet map and service catalogue. New machines and tasks need no code |
| `generate_demo_data.py` | Seeded synthetic data |

## Data flow

```mermaid
sequenceDiagram
    participant P as Page
    participant E as Prediction engine
    participant D as SQLite
    P->>E: get_predictions()
    E->>D: row counts and highest ids
    E->>E: fingerprint = day + data + config + code
    alt fingerprint matches the cache
        E->>D: read cached predictions
    else something changed
        E->>D: read counters, spreader stays, last services
        E->>E: forecast every task on every machine
        E->>D: replace cache and fingerprint in one transaction
    end
    E-->>P: predictions
```

## Data model

```mermaid
erDiagram
    crane_stats {
        text timestamp
        text crane_id
        text tag_name
        real tag_value
    }
    service_log {
        text entity_type
        text entity_id
        text task_id
        text service_date
        real serviced_at_value
        text serviced_by
        real duration_hours
    }
    maintenance_windows {
        text entity_type
        text entity_id
        text from_datetime
        text to_datetime
        text service_type
        text task_description
        text notes
    }
    predictions {
        text entity_type PK
        text entity_id PK
        text task_id PK
        text predicted_date
        int days_remaining
        real remaining_fraction
        text due_reason
    }
    cache_info {
        text name PK
        text fingerprint
    }
    users {
        text username
        text hashed_password
        text role
    }
    service_log ||--o{ predictions : "last service feeds"
    crane_stats ||--o{ predictions : "usage feeds"
    cache_info ||--|| predictions : "says if still valid"
```

- `crane_stats` holds one row per reading. A new kind of counter needs no schema change. The spreader a crane carries is stored the same way, under the tag `Spreader ID`.
- `serviced_at_value` is the usage total at the time of service. Usage since service is the current total minus this value.
- The diagram leaves out a few columns of `predictions`. The full schema is in `database.py`.

## Decisions and trade-offs

**Extrapolation instead of machine learning.** Service limits are fixed numbers and usage grows steadily, so a straight line answers the question. A failure model would need labelled failures, which this data does not have. The cost is that sudden changes in workload are picked up slowly.

**Spreader usage is added up stay by stay.** Every crane's counter stands at a different value, so counters from two cranes must never be subtracted from each other. The engine finds each stay of a spreader on a crane, takes the counter increase within that stay, and adds these up. A stay ends when the crane reports another spreader, so storage time does not count. The cost is a small undercount at each move.

When two cranes report the same spreader, their stays overlap. The engine cannot know which crane is right, so for each time slice it takes the larger increase. That can bring a service forward, but it cannot hide one.

**A stored spreader does not age by usage.** If no crane reports a spreader, its remaining allowance is spread out from today, as if it went back to work now. A spreader that was already over its limit stays overdue, and calendar intervals keep running. A crane whose data stops is treated differently: it is probably still working, so its forecast continues from the last reading.

**The cache is checked by its inputs.** Each cached run stores a fingerprint of the date, the readings, the service log, both config files and the code that turns readings into forecasts. If any of them changes, the next page load recomputes. No part of the app has to remember to clear the cache. The whole fleet is recomputed even when one record changes, which is simple and takes under a second on the demo data. Edits made to existing rows directly in SQL are not noticed, because only counts and highest ids are compared. The app itself never edits these rows.

**Missing service records are shown, not hidden.** A time-based task that was never logged is treated as last done five years ago and labelled "No record". It appears as overdue, so somebody has to look at it.

**Database errors stop the page.** If an error came back as an empty result, a broken service log would look like "never serviced".

**Overlaps are checked inside the write.** The check for overlapping maintenance windows and the insert share one transaction, so two people cannot book the same slot. The CSV preview uses the same rule, and the import checks again.

**Dates have one fixed reading.** The import accepts day-first and ISO dates only. A date like `03/13/2030` is an error, because general date parsers may silently swap day and month. A month-first date that also fits day-first, such as `03/12/2030`, cannot be detected and is read as 3 December.

**Health is an average with a safeguard.** A machine's score is the average share of allowance left. One late task barely moves an average, so the card also counts overdue tasks, and a machine with any overdue task is never called healthy.

## Security

- bcrypt hashes, at least 10 characters, no default password anywhere in the code
- After 5 failed attempts, a username is locked for 60 seconds from the last one
- The admin role is read from the database on every page load, so a deleted admin loses access at once. The last admin cannot be deleted
- SQL values are always passed as parameters, and names shown as HTML are escaped

## How it got here

1. **First prototypes:** five tabs, cranes only, time and usage forecasts. One prototype used a language model to read maintenance documents.
2. **Spreaders and planning:** spreader tracking, conflict detection and maintenance windows. A CSV importer with explicit rules took the place of document reading.
3. **Speed and access:** cached predictions, passwords moved from a file into hashed database records, user management, health rings.
4. **This version:** the single 1,700-line page script was split into modules, real data was replaced by a generator, and tests were added. That review also found and fixed the defects below.

| Defect found | Fix |
|---|---|
| Spreader usage compared counters of different cranes | Increase per stay, added up |
| Work done by a replacement spreader was counted as well | A stay ends when the crane reports another spreader |
| Spreader usage stopped counting while two cranes reported the same id | Stays are built per crane, and the larger increase counts |
| Stored spreaders became overdue by usage without being used | Their forecast starts from today |
| Cached forecasts were never refreshed after a service was logged | Input fingerprint |
| The form for logging a service never showed its task list | Rebuilt, with an end-to-end test |
| A machine with every service overdue could show as healthy | Zero is a score, not missing data |
| Planner groups could stretch far beyond the chosen window | The window starts at the group's first task |
| Overlapping rows within one CSV were all accepted | Rows are checked against each other |
| A counter reset made a service look far away | Resets are detected and corrected |
| Tasks due tomorrow could be listed as overdue | Calendar days instead of rounded-down hours |
| Two spreaders with the same id were silently merged | The fleet map rejects duplicates |
