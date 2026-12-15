import os
import sqlite3
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def db_path():
    path = Path(os.getenv("DB_PATH", "todo.db"))
    return path if path.is_absolute() else BASE_DIR / path


def get_conn(path=None):
    conn = sqlite3.connect(path or db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path=None):
    schema = (BASE_DIR / "schema.sql").read_text(encoding="utf-8")
    with get_conn(path) as conn:
        conn.executescript(schema)
