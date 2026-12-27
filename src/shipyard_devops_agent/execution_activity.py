import sqlite3
from contextlib import closing
from pathlib import Path


def execution_rows(database_path, repository):
    path = Path(database_path)

    if not path.is_file():
        return []

    with closing(sqlite3.connect(
        path.resolve().as_uri() + "?mode=ro",
        uri=True,
    )) as db:
        db.row_factory = sqlite3.Row

        tables = {
            row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

        if "execution_intents" not in tables:
            return []

        rows = db.execute(
            '''
            SELECT repository, pr_number, action, expected_sha,
                   state, updated_at
            FROM execution_intents
            WHERE repository = ?
            ORDER BY updated_at DESC
            LIMIT 100
            ''',
            (repository,),
        ).fetchall()

        return [dict(row) for row in rows]
