"""Rules for turning messages into moves, each on the smallest possible input."""
from datetime import datetime, timedelta

import duckdb
import pytest

from kpi_core import config, database, evidence, messages

LOCAL = datetime(2030, 3, 4, 8, 0)      # the UTC times below are one hour earlier


def xml(name, at, body, **attributes):
    extra = "".join(f' {k}="{v}"' for k, v in attributes.items())
    return f'<?xml version="1.0"?><{name} xmlns="{config.NAMESPACE}" at="{at}"{extra}>{body}</{name}>'


def order(move="M1", unit="BOX1", at="2030-03-04T07:00:00Z"):
    return xml("MoveOrdered", at, f'<Move id="{move}" order="O1" kind="Productive" flow="road"/>'
               f'<Unit no="{unit}"/><Position area="YA" bay="020" row="B" tier="1"/>')


def state(value, at, job="J1", move="M1", unit="BOX1"):
    return xml("MoveStateChanged", at, f'<Move id="{move}"/><State>{value}</State><Unit no="{unit}"/>'
               f'<Crane id="EQ-21"/><Job id="{job}"/>')


def handled(action, at, job="J1", unit="BOX1"):
    job_xml = f'<Job id="{job}"/>' if job else ""
    return xml("UnitHandled", at, f'<Unit no="{unit}"/><Position area="XA" bay="010" row="A" tier="1"/>'
               f'<Crane id="CRANE-04"/>{job_xml}', action=action)


FLOW = [order(), state("Assigned", "2030-03-04T07:01:00Z"), handled("lifted", "2030-03-04T07:02:00Z"),
        handled("landed", "2030-03-04T07:03:00.125Z"), state("Completed", "2030-03-04T07:03:00.250Z")]


@pytest.fixture
def rebuild():
    """Store messages in the given order and return (moves by id, connection)."""
    conn = duckdb.connect()
    database.create_schema(conn)

    def run(xmls):
        captured = [evidence.capture(x, "file", "batch.log", "batch.log", n, LOCAL)
                    for n, x in enumerate(xmls, 1)]
        database.insert_rows(conn, "source_messages", [c[0] for c in captured], key=("message_id",))
        database.insert_rows(conn, "message_sources", [c[1] for c in captured])
        return {m["move_id"]: m for m in evidence.reconstruct(conn)}, conn
    yield run
    conn.close()


def categories(conn):
    return sorted(c for c, in conn.execute("SELECT category FROM integrity_issues").fetchall())


def test_events_link_whatever_order_they_arrive_in(rebuild):
    moves, conn = rebuild(FLOW[::-1])
    move = moves["M1"]
    assert (move["requested_ts"], move["lifted_ts"]) == (LOCAL, LOCAL + timedelta(minutes=2))
    assert (move["crane_id"], move["job_id"], move["status"]) == ("CRANE-04", "J1", "Completed")
    assert [move[k] for k in ("request_to_assigned_seconds", "assigned_to_lifted_seconds",
                              "lifted_to_landed_seconds", "landed_to_completed_seconds",
                              "request_to_completed_seconds")] == [60, 60, 60.125, 0.125, 180.25]
    assert categories(conn) == []


def test_retry_keeps_both_jobs_and_the_first_assignment(rebuild):
    moves, conn = rebuild(FLOW[:-1] + [state("Assigned", "2030-03-04T07:02:30Z", job="J2"),
                                       state("Completed", "2030-03-04T07:03:01Z", job="J2")])
    assert moves["M1"]["assigned_ts"] == LOCAL + timedelta(minutes=1)
    assert conn.execute("SELECT count(*) FROM move_jobs").fetchone() == (2,)
    assert "repeated_assignment" in categories(conn)


def test_ambiguous_event_is_reported_not_guessed(rebuild):
    moves, conn = rebuild([order("M1"), order("M2"), handled("lifted", "2030-03-04T07:02:00Z", job=None)])
    assert [m["lifted_ts"] for m in moves.values()] == [None, None]
    assert categories(conn) == ["ambiguous_link"]


def test_missing_order_leaves_the_duration_empty(rebuild):
    moves, conn = rebuild(FLOW[1:])
    assert moves["M1"]["request_to_completed_seconds"] is None
    assert moves["M1"]["assigned_to_lifted_seconds"] == 60
    assert categories(conn) == ["incomplete_lifecycle"]


def test_broken_and_foreign_messages_are_kept_and_reported(rebuild):
    foreign = '<?xml version="1.0"?><MoveOrdered xmlns="urn:example:other" at="2030-03-04T07:00:00Z"/>'
    _, conn = rebuild(['<?xml version="1.0"?><UnitHandled><broken>', foreign])
    assert conn.execute("SELECT count(*) FROM source_messages WHERE problem IS NOT NULL").fetchone() == (2,)
    assert categories(conn) == ["unparseable_message", "unparseable_message"]


def test_impossible_time_is_reported_and_not_used(rebuild):
    moves, conn = rebuild(FLOW + [state("Assigned", "2030-03-04T25:61:00Z")])
    assert moves["M1"]["request_to_completed_seconds"] == 180.25
    assert categories(conn) == ["invalid_timestamp"]


def test_offsets_give_true_elapsed_time_across_a_clock_change():
    before = messages.parse_utc("2031-10-26T02:55:00+02:00")
    after = messages.parse_utc("2031-10-26T02:05:00+01:00")
    assert (after - before).total_seconds() == 600


@pytest.mark.parametrize("value", ["2031-10-26T02:30:00", "2031-03-30T02:30:00", "", None, "yesterday"])
def test_untrustworthy_times_are_refused(value):
    with pytest.raises(ValueError):
        messages.parse_utc(value)


def test_logger_text_after_the_message_is_trimmed():
    entry = "[2030-03-04 08:00:00.000] INFO  bus.planner - " + FLOW[0] + "\n-- end of entry"
    assert messages.extract_xml(entry) == FLOW[0]
    assert messages.extract_xml("heartbeat ok") is None
