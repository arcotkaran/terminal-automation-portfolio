"""Compact fingerprint of a dataset: row count and one hash per column.

Rows are sorted before hashing, so row order does not matter. Hashes are cut to
16 characters: enough to notice any change, and short in a diff."""
import hashlib

import duckdb

# Wall-clock times of the run itself.
VOLATILE = {"parser_runs": {"started_at", "finished_at"}}
# Where a message was found. Differs when the same messages arrive in other files.
DELIVERY = {"message_sources": None, "parsed_files": None, "parser_runs": None,
            "moves": {"source_file"}}


def snapshot(db_path, ignore=VOLATILE):
    """{table: {"rows": n, "columns": {column: hash}}}. In `ignore`, None drops
    a whole table and a set drops those columns."""
    result = {}
    with duckdb.connect(str(db_path), read_only=True) as conn:
        for (table,) in conn.execute("SELECT table_name FROM information_schema.tables ORDER BY 1").fetchall():
            skip = ignore.get(table, set())
            if skip is None:
                continue
            columns = [c[0] for c in conn.execute(f'DESCRIBE "{table}"').fetchall() if c[0] not in skip]
            names = ", ".join(f'"{c}"' for c in columns)
            rows = conn.execute(f'SELECT {names} FROM "{table}" ORDER BY ALL').fetchall()
            result[table] = {"rows": len(rows), "columns": {
                c: hashlib.sha256("\x01".join(map(repr, values)).encode()).hexdigest()[:16]
                for c, values in zip(columns, zip(*rows))}}
    return result


def differences(expected, actual):
    """Readable list of what changed. Empty when both are the same."""
    found = []
    for table in sorted(expected.keys() | actual.keys()):
        a, b = expected.get(table), actual.get(table)
        if a is None or b is None:
            found.append(f"{table}: only in {'actual' if a is None else 'expected'}")
            continue
        if a["rows"] != b["rows"]:
            found.append(f"{table}: {a['rows']} rows expected, {b['rows']} found")
        for column in sorted(a["columns"].keys() | b["columns"].keys()):
            if a["columns"].get(column) != b["columns"].get(column):
                found.append(f"{table}.{column}: values changed")
    return found
