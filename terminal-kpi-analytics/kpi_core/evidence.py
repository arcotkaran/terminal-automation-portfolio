"""Keep every message, and rebuild moves from them deterministically.

Messages are stored unchanged. Moves are a projection computed from all of them
in event-time order, so the result does not depend on the order in which files
or messages were delivered. A link that cannot be established is reported as an
integrity issue; it is never settled by picking the nearest timestamp.
"""
import hashlib
import json
from collections import Counter, defaultdict

from lxml import etree

from kpi_core import config, messages
from kpi_core.database import insert_rows

# Message types that describe the life of a move.
LIFECYCLE = ("MoveOrdered", "MoveStateChanged", "UnitHandled", "CranePhaseChanged")
FINISHED = ("Completed", "Cancelled", "Rejected")
MILESTONES = ("requested_ts", "assigned_ts", "lifted_ts", "landed_ts", "completed_ts")


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


# ---- Capture --------------------------------------------------------------------
def capture(entry, file_sha, source_file, member, number, log_ts):
    """(message row, source row, parsed message) for one log entry, or None
    when the entry carries no message.

    A message that cannot be parsed is stored anyway, with the reason. The
    message id is a hash of the XML, so the same message found in two files is
    one message with two sources."""
    xml = messages.extract_xml(entry)
    if xml is None:
        return None
    message_id = _hash(xml)
    row = dict(message_id=message_id, message_type=None, event_ts=None, event_ts_raw=None,
               move_id=None, job_id=None, unit_no=None, normalised="{}", raw_xml=xml, problem=None)
    parsed = None
    try:
        parsed = messages.parse(xml)
        row.update(message_type=parsed["type"], event_ts=parsed["at"], event_ts_raw=parsed["at_raw"],
                   move_id=parsed["move_id"], job_id=parsed["job_id"], unit_no=parsed["unit_no"],
                   normalised=_json({k: v for k, v in parsed.items() if k != "at"}),
                   problem=parsed["time_error"] and f"invalid_timestamp: {parsed['time_error']}")
    except (etree.XMLSyntaxError, ValueError, TypeError, AttributeError) as exc:
        row["problem"] = f"unparseable_message: {exc}"
    source = dict(observation_id=_hash(_json([file_sha, member, number])), message_id=message_id,
                  file_sha256=file_sha, source_file=source_file, archive_member=member,
                  entry_number=number, log_ts=log_ts)
    return row, source, parsed


# ---- Reconstruction ----------------------------------------------------------------
class _Issues:
    def __init__(self):
        self.rows = {}

    def add(self, category, move_id=None, event=None, detail=""):
        event = event or {}
        issue_id = _hash(_json([category, move_id, event.get("_id"), detail]))
        self.rows[issue_id] = dict(issue_id=issue_id, category=category, move_id=move_id,
                                   unit_no=event.get("unit_no"), source_message_id=event.get("_id"),
                                   detail=detail)


def _load_events(conn, issues):
    rows = conn.execute("""
        SELECT m.message_id, m.event_ts, m.normalised, m.problem,
               min(s.source_file), min(s.log_ts)
        FROM source_messages m JOIN message_sources s USING (message_id)
        GROUP BY ALL ORDER BY m.event_ts NULLS LAST, m.message_id""").fetchall()
    events = []
    for message_id, ts, normalised, problem, source_file, log_ts in rows:
        event = json.loads(normalised)
        event.update(_id=message_id, _ts=ts, _file=source_file, _log=log_ts)
        if problem:
            category, _, detail = problem.partition(": ")
            issues.add(category, event.get("move_id"), event, detail)
        if event.get("type") in LIFECYCLE:
            events.append(event)
    return events


def _share_between_copies(events):
    """Two systems can report the same physical lift: one knows the job, the
    other the full position. Same unit, action and instant means same lift, so
    each copy gets what only the other one knew."""
    jobs, places = defaultdict(set), defaultdict(set)
    handled = [e for e in events if e["type"] == "UnitHandled"]
    key = lambda e: (e["unit_no"], e["action"], e["_ts"])
    for e in handled:
        if e["job_id"]:
            jobs[key(e)].add(e["job_id"])
        if e["location"]:
            places[key(e)].add(e["location"])
    for e in handled:
        if not e["job_id"] and len(jobs[key(e)]) == 1:
            e["job_id"] = next(iter(jobs[key(e)]))
        if places[key(e)]:
            e["location"] = max(places[key(e)], key=messages.location_rank)


def _link(events, issues):
    """Assign events to moves. Returns ({move: explicit events}, {move: all events}).

    Tried in order: the move id in the message; the job id, when that job
    belongs to one move; the unit, when exactly one of its moves was open at
    that moment."""
    explicit, by_unit, by_job = defaultdict(list), defaultdict(set), defaultdict(set)
    for e in events:
        if e["move_id"]:
            explicit[e["move_id"]].append(e)
            if e["unit_no"]:
                by_unit[e["unit_no"]].add(e["move_id"])
            if e["job_id"]:
                by_job[e["job_id"]].add(e["move_id"])

    window, jobs_at = {}, defaultdict(set)
    for move_id, own in explicit.items():
        opened = [e["_ts"] for e in own if e["type"] == "MoveOrdered" and e["_ts"]]
        closed = [e["_ts"] for e in own if e["status"] in FINISHED and e["_ts"]]
        window[move_id] = (min(opened, default=None), max(closed, default=None))
        for e in own:
            if e["job_id"]:
                jobs_at[move_id, e["_ts"]].add(e["job_id"])

    def open_at(move_id, ts):
        start, end = window[move_id]
        return (start is None or start <= ts) and (end is None or ts <= end)

    linked = defaultdict(list)
    for e in events:
        move_id, basis = e["move_id"], "move id"
        if not move_id:
            basis = "job id"
            candidates = set(by_job.get(e["job_id"], ()))
            if candidates and e["unit_no"]:
                candidates &= by_unit.get(e["unit_no"], set())
            if not candidates and e["type"] == "UnitHandled" and e["_ts"] and e["job_id"] not in by_job:
                basis = "only open move of the unit"
                candidates = {m for m in by_unit.get(e["unit_no"], ()) if open_at(m, e["_ts"])}
            if len(candidates) != 1:
                if not (e["action"] or e["job_id"]):
                    continue                # an idle crane: nothing to link
                category = "ambiguous_link" if candidates else "unmatched_event"
                issues.add(category, None, e,
                           f"{e['type']} {e['action'] or ''}: candidate moves "
                           f"{', '.join(sorted(candidates)) or 'none'}, job {e['job_id'] or 'not given'}")
                continue
            move_id = next(iter(candidates))
        known_jobs = jobs_at[move_id, e["_ts"]]
        if not e["job_id"] and len(known_jobs) == 1:
            e = dict(e, job_id=next(iter(known_jobs)))
        linked[move_id].append(dict(e, _basis=basis))
    return explicit, linked


def _seconds(later, earlier):
    """Elapsed seconds, or None when unknown or negative."""
    if later is None or earlier is None or later < earlier:
        return None
    return (later - earlier).total_seconds()


def _summarise(move_id, own, events, issues):
    """One row of `moves` from the events of one move (in event-time order)."""
    move = dict(move_id=move_id, unit_no=None, order_id=None, move_type=None, flow=None,
                source_location=None, target_location=None, status=None)
    units = {e["unit_no"] for e in own if e["unit_no"]}
    if len(units) == 1:
        move["unit_no"] = next(iter(units))
    elif units:
        issues.add("conflicting_unit", move_id, None, "messages name " + ", ".join(sorted(units)))

    timed = [e for e in events if e["_ts"]]
    own_timed = [e for e in own if e["_ts"]]
    orders = [e for e in own_timed if e["type"] == "MoveOrdered"]
    for order in orders:
        for field, source in (("order_id", "order_id"), ("move_type", "move_type"),
                              ("flow", "flow"), ("target_location", "location")):
            move[field] = order[source] or move[field]

    states = [e for e in own_timed if e["status"]]
    if states:
        move["status"] = max(states, key=lambda e: (e["_ts"], e["status"] in FINISHED, e["_id"]))["status"]
    elif orders:
        move["status"] = "Queued"

    def times(status):
        return sorted({e["_ts"] for e in own_timed if e["status"] == status})

    assigned = times("Assigned")
    lifts = [e for e in timed if e["action"] == "lifted"]
    landings = [e for e in timed if e["action"] == "landed"]
    clock = {
        "requested_ts": min((e["_ts"] for e in orders), default=None),
        "assigned_ts": assigned[0] if assigned else None,
        "lifted_ts": min((e["_ts"] for e in lifts), default=None),
        "landed_ts": max((e["_ts"] for e in landings), default=None),
        "completed_ts": max(times("Completed"), default=None),
        "cancelled_ts": max(times("Cancelled"), default=None),
    }
    move.update({name: messages.to_local(ts) for name, ts in clock.items()})

    def place(group, ts):
        found = [e["location"] for e in group if e["_ts"] == ts and e["location"]]
        return max(found, key=messages.location_rank, default=None)

    move["source_location"] = place(lifts, clock["lifted_ts"])
    move["target_location"] = place(landings, clock["landed_ts"]) or move["target_location"]
    with_crane = [e for e in own_timed if e["crane_id"]] or [e for e in timed if e["crane_id"]]
    move["crane_id"] = with_crane[-1]["crane_id"] if with_crane else None
    move["crane_class"] = config.crane_class(move["crane_id"])
    move["source_file"] = min(e["_file"] for e in own)
    move["log_ts"] = max((e["_log"] for e in events if e["_log"]), default=None)
    move.update(
        request_to_assigned_seconds=_seconds(clock["assigned_ts"], clock["requested_ts"]),
        assigned_to_lifted_seconds=_seconds(clock["lifted_ts"], clock["assigned_ts"]),
        lifted_to_landed_seconds=_seconds(clock["landed_ts"], clock["lifted_ts"]),
        landed_to_completed_seconds=_seconds(clock["completed_ts"], clock["landed_ts"]),
        request_to_completed_seconds=_seconds(clock["completed_ts"], clock["requested_ts"]))

    for before, after in zip(MILESTONES, MILESTONES[1:]):
        if clock[before] and clock[after] and clock[after] < clock[before]:
            issues.add("out_of_order_lifecycle", move_id, None, f"{after} is earlier than {before}")
    if move["status"] == "Completed":
        missing = [name for name in MILESTONES if clock[name] is None]
        if missing:
            issues.add("incomplete_lifecycle", move_id, None,
                       "not observed or not safely linked: " + ", ".join(missing))
    if len(assigned) > 1:
        issues.add("repeated_assignment", move_id, None,
                   f"assigned {len(assigned)} times; the summary uses the first")
    return move, len(assigned)


def reconstruct(conn):
    """Rebuild all move projections from the stored messages.

    Returns the moves as dicts; train linking and unit attributes are added by
    the pipeline before they are written."""
    issues = _Issues()
    events = _load_events(conn, issues)
    _share_between_copies(events)
    explicit, linked = _link(events, issues)

    moves, history, event_sources, move_jobs, assignments = [], {}, set(), [], {}
    for move_id in sorted(explicit):
        own, all_events = explicit[move_id], linked[move_id]
        move, assignments[move_id] = _summarise(move_id, own, all_events, issues)
        job_times = defaultdict(list)
        for e in all_events:
            if e["job_id"] and e["_ts"]:
                job_times[e["job_id"]].append(e["_ts"])
            event = dict(move_id=move_id, job_id=e["job_id"], unit_no=e["unit_no"] or move["unit_no"],
                         crane_id=e["crane_id"], message_type=e["type"], status=e["status"],
                         action=e["action"], phase=e.get("phase"), event_ts=e["_ts"], location=e["location"])
            # Copies of one event become one row; both messages stay reachable
            # through event_sources.
            event_id = _hash(_json(event))
            history.setdefault(event_id, dict(event_id=event_id, **event, link_basis=e["_basis"],
                                              source_message_id=e["_id"]))
            event_sources.add((event_id, e["_id"]))
        move_jobs += [dict(move_id=move_id, job_id=j, first_seen=min(t), last_seen=max(t))
                      for j, t in sorted(job_times.items())]
        # The latest job is shown on the move; move_jobs holds all of them.
        move["job_id"] = max(job_times, key=lambda j: (max(job_times[j]), j), default=None)
        moves.append(move)

    jobs_per_move = Counter(j["move_id"] for j in move_jobs)
    issues_per_move = Counter(i["move_id"] for i in issues.rows.values() if i["move_id"])
    insert_rows(conn, "move_events", list(history.values()))
    insert_rows(conn, "event_sources", [dict(event_id=e, message_id=m) for e, m in sorted(event_sources)])
    insert_rows(conn, "move_jobs", move_jobs)
    insert_rows(conn, "integrity_issues", list(issues.rows.values()))
    insert_rows(conn, "move_quality", [
        dict(move_id=m["move_id"], job_count=jobs_per_move[m["move_id"]],
             assignment_count=assignments[m["move_id"]], issue_count=issues_per_move[m["move_id"]],
             has_full_timing=m["request_to_completed_seconds"] is not None) for m in moves])
    return moves


def add_issues(conn, rows):
    """Issues found after reconstruction: (category, move_id, unit_no, detail)."""
    issues = _Issues()
    for category, move_id, unit_no, detail in rows:
        issues.add(category, move_id, {"unit_no": unit_no}, detail)
    insert_rows(conn, "integrity_issues", list(issues.rows.values()))
    for _, move_id, _, _ in rows:
        if move_id:
            conn.execute("UPDATE move_quality SET issue_count = issue_count + 1 WHERE move_id = ?", [move_id])
