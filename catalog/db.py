"""数据目录 SQLite 存储与建表。"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CATALOG_DIR = PROJECT_ROOT / "data_catalog"
DB_PATH = CATALOG_DIR / "catalog.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta_table (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    db_name TEXT NOT NULL DEFAULT '',
    schema_name TEXT NOT NULL DEFAULT '',
    table_name TEXT NOT NULL,
    layer TEXT NOT NULL DEFAULT '未分层',
    domain TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    columns_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(db_name, schema_name, table_name)
);

CREATE TABLE IF NOT EXISTS lineage_edge (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_table_id INTEGER NOT NULL REFERENCES meta_table(id) ON DELETE CASCADE,
    target_table_id INTEGER NOT NULL REFERENCES meta_table(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL DEFAULT '加工',
    task_id TEXT NOT NULL DEFAULT '',
    sql_text TEXT NOT NULL DEFAULT '',
    is_direct INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(source_table_id, target_table_id, relation_type, task_id)
);

CREATE INDEX IF NOT EXISTS idx_edge_source ON lineage_edge(source_table_id);
CREATE INDEX IF NOT EXISTS idx_edge_target ON lineage_edge(target_table_id);
CREATE INDEX IF NOT EXISTS idx_table_name ON meta_table(table_name);

CREATE TABLE IF NOT EXISTS import_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    success_count INTEGER NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0,
    errors_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect() -> sqlite3.Connection:
    """打开 SQLite 连接并启用外键。"""
    CATALOG_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """初始化表结构（幂等）。"""
    conn.executescript(SCHEMA)
    conn.commit()


@contextmanager
def db_session():
    """提供自动提交/回滚并关闭的连接上下文。"""
    conn = connect()
    try:
        init_db(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()