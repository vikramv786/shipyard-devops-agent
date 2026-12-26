import sqlite3
from pathlib import Path


class DeliveryStore:
    """Persist GitHub webhook delivery IDs to prevent duplicate processing."""

    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self._initialize_database()

    def _initialize_database(self) -> None:
        """Create the deliveries table if it does not exist."""
        with sqlite3.connect(self.database_path) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS deliveries (
                    delivery_id TEXT PRIMARY KEY,
                    received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

    def record_delivery(self, delivery_id: str) -> bool:
        """Return True for a new delivery and False for a duplicate."""
        with sqlite3.connect(self.database_path) as connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO deliveries (delivery_id)
                VALUES (?)
                """,
                (delivery_id,),
            )

            return cursor.rowcount == 1