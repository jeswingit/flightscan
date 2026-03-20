"""SQLite database for storing flight price history."""
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "flight_prices.db"


def get_connection():
    """Return a connection to the SQLite database."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create tables if they don't exist."""
    conn = get_connection()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS price_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            origin TEXT NOT NULL,
            destination TEXT NOT NULL,
            departure_date TEXT NOT NULL,
            return_date TEXT,
            price REAL NOT NULL,
            currency TEXT NOT NULL,
            scraped_at TEXT NOT NULL,
            booking_lead_days INTEGER,
            UNIQUE(origin, destination, departure_date, scraped_at)
        )
    """)
    # Add return_date column if missing (migration for existing DBs)
    try:
        conn.execute("ALTER TABLE price_logs ADD COLUMN return_date TEXT")
    except sqlite3.OperationalError:
        pass  # column already exists
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_price_logs_route
        ON price_logs(origin, destination, departure_date)
    """)
    conn.commit()
    conn.close()


def insert_price(
    origin: str,
    destination: str,
    departure_date: str,
    price: float,
    currency: str,
    return_date: str | None = None,
):
    """Insert a price record. scraped_at is set to now, booking_lead_days computed."""
    scraped_at = datetime.utcnow().isoformat()
    try:
        scraped_dt = datetime.fromisoformat(scraped_at.replace("Z", "+00:00"))
        dep_dt = datetime.strptime(departure_date, "%Y-%m-%d")
        lead_days = (dep_dt - scraped_dt.replace(tzinfo=None)).days
    except (ValueError, TypeError):
        lead_days = None

    conn = get_connection()
    conn.execute(
        """
        INSERT OR REPLACE INTO price_logs
        (origin, destination, departure_date, return_date, price, currency, scraped_at, booking_lead_days)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (origin.upper(), destination.upper(), departure_date, return_date, price, currency, scraped_at, lead_days),
    )
    conn.commit()
    conn.close()


def get_prices(origin: str, destination: str, limit: int = 500) -> list[dict]:
    """Fetch price logs for a route, most recent first."""
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT departure_date, price, currency, scraped_at, booking_lead_days
        FROM price_logs
        WHERE origin = ? AND destination = ?
        ORDER BY scraped_at DESC
        LIMIT ?
        """,
        (origin.upper(), destination.upper(), limit),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_latest_prices_per_date(origin: str, destination: str) -> list[dict]:
    """Get the most recent price for each departure_date (for analysis)."""
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT departure_date, price, currency, scraped_at, booking_lead_days
        FROM (
            SELECT *, ROW_NUMBER() OVER (PARTITION BY departure_date ORDER BY scraped_at DESC) as rn
            FROM price_logs
            WHERE origin = ? AND destination = ?
        )
        WHERE rn = 1
        ORDER BY departure_date
        """,
        (origin.upper(), destination.upper()),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]
