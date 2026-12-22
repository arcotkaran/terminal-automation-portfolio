"""Raw logs in, published dataset out."""
import hashlib
import logging
import os
import time
from collections import defaultdict
from datetime import datetime

import duckdb

from kpi_core import config, database, evidence, log_reader, messages, trains
from kpi_core.database import insert_rows

logger = logging.getLogger(__name__)


def run(logs_dir=None, db_file=None):
    """Rebuild the dataset from every log in logs_dir and publish it.

    Each run starts from an empty file. That costs a full parse, and buys a
    result that depends only on the logs present, never on how often or in
    which order they arrived. The live dataset is replaced only after
    everything succeeded; on any error it stays as it was."""
    clock = time.perf_counter()
    logs_dir = os.path.abspath(logs_dir or config.RAW_LOGS_DIR)
    target = os.path.abspath(db_file or config.DB_FILE)
    paths = log_reader.find_log_files(logs_dir, config.LOG_FILE_PATTERNS)
    if not paths:
        raise FileNotFoundError(f"No log files found in {logs_dir}")
    staging = database.prepare_staging(target)
    try:
        conn = duckdb.connect(staging)
        try:
            conn.execute("BEGIN TRANSACTION")
            stats = build(conn, paths, logs_dir)
            conn.execute("COMMIT")
        finally:
            conn.close()
        database.publish_staging(staging, target)
    except BaseException:
        database.discard_staging(staging)
        logger.error("Parse failed. The published dataset is unchanged.")
        raise
    stats["total_seconds"] = time.perf_counter() - clock
    return stats


def _read_files(conn, paths, logs_dir):
    """Store every message of every file. Returns (messages by type, stats)."""
    by_type, seen_files, seen_messages = defaultdict(list), set(), set()
    stats = dict(files_parsed=0, files_skipped=0, entries=0, messages=0, bytes_read=0,
                 text_bytes=0, first_log_ts=None, last_log_ts=None)
    for path in paths:
        with open(path, "rb") as fh:
            raw = fh.read()
        digest = hashlib.sha256(raw).hexdigest()
        if digest in seen_files:
            stats["files_skipped"] += 1
            logger.info("Skipped %s: identical to a file already read", os.path.basename(path))
            continue
        seen_files.add(digest)
        name = os.path.relpath(path, logs_dir).replace(os.sep, "/")
        message_rows, source_rows, entries = [], [], 0
        try:
            for member, number, entry in log_reader.iter_entries(raw, os.path.basename(path)):
                entries += 1
                stats["text_bytes"] += len(entry)
                log_ts = log_reader.entry_time(entry)
                if log_ts:
                    stats["first_log_ts"] = min(log_ts, stats["first_log_ts"] or log_ts)
                    stats["last_log_ts"] = max(log_ts, stats["last_log_ts"] or log_ts)
                captured = evidence.capture(entry, digest, name, member, number, log_ts)
                if captured is None:
                    continue
                row, source, parsed = captured
                source_rows.append(source)
                if row["message_id"] in seen_messages:
                    continue
                seen_messages.add(row["message_id"])
                message_rows.append(row)
                if parsed:
                    by_type[parsed["type"]].append(parsed)
        except Exception as exc:
            raise RuntimeError(f"Could not read {name}") from exc
        insert_rows(conn, "source_messages", message_rows)
        insert_rows(conn, "message_sources", source_rows)
        insert_rows(conn, "parsed_files", [dict(sha256=digest, path=name, size_bytes=len(raw),
                                                entries=entries, messages=len(source_rows))])
        stats["files_parsed"] += 1
        stats["entries"] += entries
        stats["messages"] += len(source_rows)
        stats["bytes_read"] += len(raw)
    return by_type, stats


def _unit_rows(reports):
    """Latest known value of each unit attribute, field by field, so a sparse
    report never wipes out what an earlier one said."""
    units = {}
    for m in sorted((m for m in reports if m["at"] and m["unit_no"]), key=lambda m: m["at"]):
        unit = units.setdefault(m["unit_no"], dict.fromkeys(
            ("size_type", "teu", "size_class", "weight_kg", "height_mm", "direction", "load_state")))
        unit.update({k: m[k] for k in unit if m[k] is not None})
    return units


def _zone_violations(moves):
    """Rail cranes must not work the yard stacks. Expected to find none."""
    for m in moves:
        areas = {messages.area_of(m[k]) for k in ("source_location", "target_location")}
        hit = areas & set(config.STACK_AREAS)
        if m["crane_class"] == "Rail" and hit:
            yield ("crane_zone_rule", m["move_id"], m["unit_no"],
                   f"rail crane {m['crane_id']} worked in yard area {', '.join(sorted(hit))}")


def build(conn, paths, logs_dir):
    started, clock = datetime.now(), time.perf_counter()
    database.create_schema(conn)
    by_type, stats = _read_files(conn, paths, logs_dir)
    stats["read_seconds"] = time.perf_counter() - clock
    logger.info("Read %s messages from %s files", f"{stats['messages']:,}", stats["files_parsed"])

    moves = evidence.reconstruct(conn)
    units = _unit_rows(by_type["UnitReported"])
    for m in moves:
        unit = units.get(m["unit_no"], {})
        m["teu"], m["size_class"] = unit.get("teu"), unit.get("size_class")

    # Trains
    visits = trains.build_visits(by_type["TrainAnnounced"], by_type["ConsistPlaced"])
    register = trains.CarRegister(visits)
    positions = by_type["UnitReported"] + by_type["UnitHandled"]
    inferred = trains.infer_car_sources(moves, positions, register)
    trains.link_moves(moves, visits, register)
    ignored = trains.resolve_departures(visits, by_type["ConsistRemoved"], moves, register)
    per_visit = defaultdict(list)
    for m in moves:
        per_visit[m["train_visit_id"]].append(m)

    insert_rows(conn, "moves", moves)
    insert_rows(conn, "move_link_basis", inferred)
    insert_rows(conn, "train_visits", [trains.visit_row(v, per_visit[k]) for k, v in sorted(visits.items())])
    insert_rows(conn, "train_cars", [dict(train_visit_id=k, car_id=c)
                                     for k, v in sorted(visits.items()) for c in sorted(v["cars"])])
    insert_rows(conn, "car_slots", [dict(train_visit_id=k, track_id=v["track_id"], placed_ts=v["placed_ts"], **s)
                                    for k, v in sorted(visits.items()) for s in v["slots"]],
                key=("train_visit_id", "car_id", "well_id", "cell_id"))
    insert_rows(conn, "units", [dict(unit_no=k, **v) for k, v in units.items()])

    late = list(_zone_violations(moves))
    late += [("stale_removal", None, None, f"railcars of {v} reported removed at {ts:%Y-%m-%d %H:%M:%S}, "
              "before its last move; not used as departure") for v, ts in ignored]
    evidence.add_issues(conn, late)

    # Crane and job streams
    def crane(m):
        return dict(crane_id=m["crane_id"], crane_class=config.crane_class(m["crane_id"]))

    def timed(kind):
        return [(m, messages.to_local(m["at"])) for m in by_type[kind] if m["at"]]

    insert_rows(conn, "crane_phases", [dict(crane(m), phase=m["phase"], job_id=m["job_id"], event_ts=ts)
                                       for m, ts in timed("CranePhaseChanged")],
                key=("crane_id", "event_ts", "phase"))
    insert_rows(conn, "crane_modes", [dict(crane(m), mode=m["mode"], available=m["available"], event_ts=ts)
                                      for m, ts in timed("CraneModeReported")],
                key=("crane_id", "event_ts", "mode"))
    insert_rows(conn, "blocked_moves", [
        dict(move_id=m["move_id"], unit_no=m["unit_no"], blocking_unit_no=m["blocking_unit_no"],
             crane_id=m["crane_id"], event_ts=ts) for m, ts in timed("UnitBlocked")],
        key=("move_id", "blocking_unit_no", "event_ts"))
    jobs = timed("JobIssued")
    insert_rows(conn, "jobs", [dict(crane(m), job_id=m["job_id"], step_count=len(m["steps"]), issued_ts=ts,
                                    is_restow=len(m["steps"]) > 1 and all(messages.car_of(s["location"]) for s in m["steps"]))
                               for m, ts in jobs], key=("job_id",))
    insert_rows(conn, "job_steps", [dict(job_id=m["job_id"], **s) for m, _ in jobs for s in m["steps"]],
                key=("job_id", "step_id"))

    insert_rows(conn, "parser_runs", [dict(
        started_at=started, finished_at=datetime.now(),
        **{k: stats[k] for k in ("first_log_ts", "last_log_ts", "files_parsed", "files_skipped",
                                 "entries", "messages")})])
    stats.update(moves=len(moves), train_visits=len(visits), inferred_sources=len(inferred),
                 issues=conn.execute("SELECT count(*) FROM integrity_issues").fetchone()[0])
    logger.info("Rebuilt %s moves, %s train visits, %s integrity issues", f"{len(moves):,}",
                len(visits), stats["issues"])
    return stats
