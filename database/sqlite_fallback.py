"""Build a local SQLite copy from the bundled MySQL export when needed."""

from pathlib import Path
import re
import sqlite3


_TABLE_RE = re.compile(
    r"CREATE TABLE \x60([^\x60]+)\x60\s*\((.*?)\)\s*ENGINE=",
    re.IGNORECASE | re.DOTALL,
)
_COLUMN_RE = re.compile(
    r"^\s*\x60([^\x60]+)\x60\s+"
    r"(tinyint|smallint|mediumint|bigint|int|"
    r"decimal\s*\(\s*\d+\s*,\s*\d+\s*\)|"
    r"float|double|varchar\s*\(\s*\d+\s*\)|char\s*\(\s*\d+\s*\)|"
    r"text|date|datetime|timestamp)(?=\s|,|$)",
    re.IGNORECASE,
)
_INSERT_RE = re.compile(
    r"INSERT INTO \x60([^\x60]+)\x60 VALUES\s+(.*?);",
    re.IGNORECASE | re.DOTALL,
)
_NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_INTEGER_RE = re.compile(r"^[+-]?\d+$")
_ESCAPES = {
    "0": "\0",
    "b": "\b",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "Z": "\x1a",
    "\\": "\\",
    "'": "'",
    '"': '"',
}


def _read_string(source, index):
    """Read one quoted MySQL string and return its value and next index."""
    index += 1
    value = []
    while index < len(source):
        char = source[index]
        if char == "\\":
            index += 1
            if index >= len(source):
                raise sqlite3.DatabaseError("Incomplete escape in SQL data export.")
            escaped = source[index]
            value.append(_ESCAPES.get(escaped, escaped))
            index += 1
        elif char == "'":
            if index + 1 < len(source) and source[index + 1] == "'":
                value.append("'")
                index += 2
            else:
                return "".join(value), index + 1
        else:
            value.append(char)
            index += 1
    raise sqlite3.DatabaseError("Unterminated string in SQL data export.")


def _read_value(source, index):
    while index < len(source) and source[index].isspace():
        index += 1

    if index < len(source) and source[index] == "'":
        return _read_string(source, index)

    end = index
    while end < len(source) and source[end] not in ",)":
        end += 1
    token = source[index:end].strip()
    if token.upper() == "NULL":
        return None, end
    if _INTEGER_RE.fullmatch(token):
        return int(token), end
    if _NUMBER_RE.fullmatch(token):
        return float(token), end
    raise sqlite3.DatabaseError(f"Unsupported SQL value in data export: {token[:40]}")


def _iter_rows(values):
    index = 0
    while index < len(values):
        while index < len(values) and (values[index].isspace() or values[index] == ","):
            index += 1
        if index >= len(values):
            return
        if values[index] != "(":
            raise sqlite3.DatabaseError("Malformed INSERT data in SQL export.")
        index += 1
        row = []
        while True:
            value, index = _read_value(values, index)
            row.append(value)
            while index < len(values) and values[index].isspace():
                index += 1
            if index >= len(values):
                raise sqlite3.DatabaseError("Unclosed row in SQL export.")
            if values[index] == ",":
                index += 1
                continue
            if values[index] == ")":
                index += 1
                yield row
                break
            raise sqlite3.DatabaseError("Malformed row in SQL export.")


def ensure_sqlite_database(database_path, dump_path):
    """Create a SQLite database once from the supplied MySQL dump.

    Existing local databases are left intact so admin edits are never replaced
    by a refreshed source dump.
    """
    database_path = Path(database_path)
    dump_path = Path(dump_path)
    if not dump_path.is_file():
        raise FileNotFoundError(f"Bundled SQL export not found: {dump_path}")
    if database_path.is_file():
        return

    database_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = database_path.with_suffix(database_path.suffix + ".tmp")
    temporary_path.unlink(missing_ok=True)
    dump = dump_path.read_text(encoding="utf-8")
    tables = {}
    connection = None

    try:
        with sqlite3.connect(temporary_path) as connection:
            connection.execute("PRAGMA foreign_keys = OFF")

            for table_name, body in _TABLE_RE.findall(dump):
                columns = []
                for line in body.splitlines():
                    match = _COLUMN_RE.match(line)
                    if not match:
                        continue
                    column_name, mysql_type = match.groups()
                    kind = mysql_type.lower().split("(", 1)[0].strip()
                    sqlite_type = (
                        "INTEGER"
                        if kind in {"tinyint", "smallint", "mediumint", "bigint", "int"}
                        else "REAL"
                        if kind in {"decimal", "float", "double"}
                        else "TEXT"
                    )
                    columns.append((column_name, sqlite_type))

                if not columns:
                    raise sqlite3.DatabaseError(
                        f"No columns found for table {table_name} in SQL export."
                    )
                primary_key_match = re.search(
                    r"PRIMARY KEY\s*\(([^)]+)\)", body, re.IGNORECASE
                )
                primary_key = (
                    re.findall(r"\x60([^\x60]+)\x60", primary_key_match.group(1))
                    if primary_key_match
                    else []
                )
                definitions = [
                    f'"{name}" {kind}' for name, kind in columns
                ]
                if primary_key:
                    definitions.append(
                        "PRIMARY KEY ("
                        + ", ".join(f'"{name}"' for name in primary_key)
                        + ")"
                    )
                connection.execute(
                    f'CREATE TABLE "{table_name}" ({", ".join(definitions)})'
                )
                tables[table_name] = len(columns)

            if not tables:
                raise sqlite3.DatabaseError("No tables found in SQL data export.")

            for match in _INSERT_RE.finditer(dump):
                table_name, values = match.groups()
                if table_name not in tables:
                    raise sqlite3.DatabaseError(
                        f"INSERT refers to unknown table {table_name}."
                    )
                placeholders = ", ".join("?" for _ in range(tables[table_name]))
                statement = f'INSERT INTO "{table_name}" VALUES ({placeholders})'
                batch = []
                for row in _iter_rows(values):
                    if len(row) != tables[table_name]:
                        raise sqlite3.DatabaseError(
                            f"Unexpected column count in table {table_name}."
                        )
                    batch.append(row)
                    if len(batch) >= 1000:
                        connection.executemany(statement, batch)
                        batch.clear()
                if batch:
                    connection.executemany(statement, batch)

        connection.close()
        connection = None
        temporary_path.replace(database_path)
    except Exception:
        if connection is not None:
            connection.close()
        temporary_path.unlink(missing_ok=True)
        raise
