# Terminal automation portfolio

Four tools for automated container cranes: planning their maintenance, finding where crane and train time goes, reporting their counters, and protecting the settings of the systems that run them.

The original versions came from working on-site at a container terminal alongside the maintenance team. I observed gaps and problems in the daily work, proposed a tool for each, and built it once it was approved. They were then used in day-to-day work.

This repository holds rebuilt public versions. **All data here is synthetic**, and the message formats, equipment names and site layout are invented. No company or customer data is included.

| Project | Question it answers | Built with |
|---|---|---|
| [Crane predictive maintenance](crane-predictive-maintenance/) | Which crane or spreader service is due next, and why? | Python, Streamlit, SQLite |
| [Terminal KPI analytics](terminal-kpi-analytics/) | Where does crane and train time go, and can the data be trusted? | Python, DuckDB, Dash |
| [Crane statistics reporter](crane-statistics-reporter/) | What are the latest running hours and cycles of every crane? | Python, Excel, PDF, SQLite |
| [Config backup automation](config-backup-automation/) | Are the control system settings safely backed up? | Python standard library, scp |

![KPI overview page with synthetic data](terminal-kpi-analytics/docs/images/overview.jpg)

## How they fit together

```mermaid
flowchart LR
    subgraph Terminal["Terminal systems (simulated here)"]
        CR[Automated cranes<br/>and spreaders]
        EV[Event logs<br/>moves, trains]
        CO[Counter logs<br/>hours, cycles]
        CF[Server<br/>configuration]
        CR --> EV
        CR --> CO
    end
    EV --> KPI[Terminal KPI analytics]
    CO --> REP[Crane statistics reporter]
    CO -. readings .-> PM[Crane predictive maintenance]
    CF --> BK[Config backup automation]
    KPI --> O1[Crane and train<br/>performance]
    REP --> O2[Excel and PDF<br/>reports]
    PM --> O3[Service forecast<br/>and planning]
    BK --> O4[Dated snapshots]
```

The projects are independent. Each has its own synthetic data and runs alone. The diagram shows where each tool sits around the equipment, not a live connection between them.

## Read more

- [Metrics](docs/METRICS.md): what was measured, on what, and how to repeat it
- [STAR stories](docs/STAR.md): the work in Situation, Task, Action, Result form
- Each project folder has its own README, architecture, metrics and stories

## Run one

Each README has the exact commands. For example, the maintenance dashboard:

```shell
cd crane-predictive-maintenance
pip install -r requirements.txt
python generate_demo_data.py
streamlit run app.py
```

Use a separate virtual environment for each project, because their package versions differ. Everything was tested on Windows 11 with Python 3.12.

## Limits

- The public versions were tested on synthetic data only. They have not been used at a terminal in this form.
- The tools read data and copy files. They do not control equipment.
- Real savings were not measured. The only figure given, hours each week for the tools together, is my own estimate.

## Licence

[MIT](LICENSE)
