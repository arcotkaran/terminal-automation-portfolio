# Architecture

## Components

| Part | Role |
|---|---|
| `synthetic/simulate.py` | Simulates an invented terminal: cranes, stacks, trains, orders. Same seed, same day |
| `synthetic/emit.py` | Turns the simulation into log messages, adds deliberate faults, writes the archives and a manifest of what it did |
| `kpi_core/log_reader.py` | Finds logs, opens nested archives, splits text into entries |
| `kpi_core/messages.py` | The only module that knows the XML format. Turns each message into one common dictionary |
| `kpi_core/evidence.py` | Stores messages, links events to moves, rebuilds moves, reports findings |
| `kpi_core/trains.py` | Railcars to train visits, arrival and departure and what each rests on |
| `kpi_core/database.py` | Schema, bulk writes, staging and swap |
| `kpi_core/pipeline.py` | Runs the steps in one transaction |
| `web/kpis.py` | KPI definitions as pure functions over DataFrames |
| `web/data.py` | One consistent in-memory snapshot for all pages |
| `web/pages/` | One module per page: layout, figures, callbacks |
| `web/report.py` | Calls the same figure functions and writes one HTML file |
| `web/parser_control.py` | Runs the parser as a separate process and reports its state |

## Data flow

```mermaid
sequenceDiagram
    participant U as User
    participant W as Web app
    participant P as Parser process
    participant S as .building file
    participant D as Live dataset
    U->>W: Parse logs
    W->>P: start
    W->>D: keeps serving its snapshot
    P->>S: messages, moves, trains, findings
    alt finished
        P->>D: atomic replace
        W->>D: read a new snapshot
    else failed
        P->>S: discard
        W-->>U: "Parse failed, data unchanged"
    end
```

## The message format

It is invented for this repository. An entry is a log line with an XML document in it (line breaks added here):

```xml
[2030-03-04 06:10:57.650] INFO  bus.planner - <?xml version="1.0" encoding="UTF-8"?>
<UnitHandled xmlns="urn:example:terminal:events:v1" at="2030-03-04T05:10:57.483Z" source="planner" action="lifted">
  <Unit no="DEMO0005106"/>
  <Position area="YA" bay="022" row="B" tier="2"/>
  <Crane id="CRANE-06"/>
</UnitHandled>
```

There are eleven message types: `MoveOrdered`, `MoveStateChanged`, `UnitHandled`, `UnitReported`, `JobIssued`, `CranePhaseChanged`, `CraneModeReported`, `TrainAnnounced`, `ConsistPlaced`, `ConsistRemoved` and `UnitBlocked`. Two simulated senders, a planner and a controller, often report the same event in different ways. The planner gives the full position, the controller gives the job and uses other crane names. The parser combines both.

## Data model

The dataset has 20 tables in four groups.

```mermaid
erDiagram
    source_messages ||--o{ message_sources : "was found in"
    source_messages ||--o{ event_sources : supports
    move_events ||--o{ event_sources : "rests on"
    moves ||--o{ move_events : has
    moves ||--o{ move_jobs : "carried out by"
    moves ||--|| move_quality : "checked in"
    moves ||--o{ integrity_issues : "may have"
    train_visits ||--o{ moves : "is worked by"
    train_visits ||--o{ train_cars : "consists of"
    train_visits ||--o{ car_slots : offers
```

- **Evidence**: `source_messages` (raw XML, one row per distinct message), `message_sources` (file, archive member and entry number of every sighting).
- **Moves**: `moves` is the summary the dashboard uses. `move_events`, `event_sources`, `move_jobs`, `move_quality`, `move_link_basis` and `integrity_issues` say how it was reached.
- **Trains**: `train_visits`, `train_cars`, `car_slots`.
- **Context and bookkeeping**: `units`, `jobs`, `job_steps`, `crane_phases`, `crane_modes`, `blocked_moves`, `parsed_files`, `parser_runs`.

## Design decisions

### Keep the evidence, compute the rest
Messages are stored as received; everything else is computed from them. A wrong rule can be corrected and the dataset rebuilt, and any number can be explained. The price is a larger file.

The id of a message is a hash of its XML. The same message in two files is stored once with two sources.

### Never guess a link
An event is linked by move id, then by job id, then by container number if exactly one move of that container was open at that time. Otherwise it becomes a finding. Taking the nearest move in time instead would give more complete-looking data and some wrong durations that nobody could see. Here a missing milestone leaves the duration empty.

### Rebuild everything on each run
A run starts from an empty file. Results then depend only on the logs present, not on history or order, which the tests check by delivering the same logs in batches and in reverse. The cost is run time. For much larger volumes, stored evidence could be kept between runs and only the projection rebuilt.

### Build beside, then swap
The parser writes to `<dataset>.building` and replaces the live file at the end with `os.replace`. Windows refuses to replace a file that is open, so readers hold connections only for one query and the swap retries for up to two minutes.

### One snapshot for all pages
The app reads the tables behind its pages together and keeps them until the user refreshes. Reading each table on first use looked fine until a parse finished in between: the page then showed new trains with old moves. A browser check found this, and there is now a test for it. The raw history on the Explore page is read on demand, so it can already be from a newer dataset.

### Set-based writes
DuckDB executes `executemany` row by row. `insert_rows` registers a DataFrame and runs one `INSERT ... SELECT`. See [METRICS.md](METRICS.md) for the difference.

### Time
Event times are compared in UTC and shown in site time. A local time that daylight saving makes ambiguous or impossible is refused and reported, because a wrong guess is an error of a full hour.

### Railcars return
A railcar can come back on a later train. A move is therefore credited to the visit the railcar belonged to *at that time*. Arrival and departure each carry a basis, for example "Railcars placed on track" or "Last move completed (no removal seen)".

### Faults with a known answer
The generator records each fault it injects and the finding it should cause. The test compares both lists, so a missed fault and a false alarm both fail.

## Integrity findings

| Category | Meaning |
|---|---|
| `unparseable_message` | Not well-formed XML, or an unknown namespace |
| `invalid_timestamp` | Event time missing, impossible or ambiguous |
| `unmatched_event` | No known move fits: the container or job is unknown, or none of the container's moves was open at that time |
| `ambiguous_link` | Fits more than one open move |
| `conflicting_unit` | Messages of one move name different containers |
| `out_of_order_lifecycle` | A later milestone is stamped before an earlier one |
| `incomplete_lifecycle` | Completed, but a milestone is missing |
| `repeated_assignment` | Assigned more than once; all attempts are kept |
| `crane_zone_rule` | A rail crane worked in the yard stacks |
| `stale_removal` | Railcars reported removed before the train's last move |

## How it developed

1. **First version**: a Streamlit front end on SQLite, with tabs over a database that a separate script filled.
2. **Second version**: DuckDB instead of SQLite, a Dash app with drill-down and filters shared between pages, stored evidence, integrity findings, build-and-swap and the HTML report.
3. **This public version**: rebuilt on an invented format with a simulator. It adds the fault manifest, the time-aware railcar lookup and the single snapshot described above.
