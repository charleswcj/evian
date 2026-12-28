"""真实数据库连接与元数据同步（支持 MySQL / PostgreSQL / SQLite / SQL Server）。"""

import json
import sqlite3
from pathlib import Path

from catalog import db, service

SUPPORTED_TYPES = {
    "mysql": {"label": "MySQL", "default_port": 3306, "dialect": "mysql"},
    "postgres": {"label": "PostgreSQL", "default_port": 5432, "dialect": "postgres"},
    "sqlite": {"label": "SQLite", "default_port": 0, "dialect": "sqlite"},
    "sqlserver": {"label": "SQL Server", "default_port": 1433, "dialect": "tsql"},
}


def connection_file() -> Path:
    """连接配置文件路径（随运行目录本地保存，不进 git）。"""
    return Path(db.CATALOG_DIR) / "connection.json"


def load_connection() -> dict | None:
    """读取已保存的连接配置。"""
    path = connection_file()
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def save_connection(config: dict) -> None:
    """保存连接配置到本地文件。"""
    path = connection_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")


def clear_connection() -> None:
    """删除已保存的连接配置。"""
    path = connection_file()
    if path.exists():
        path.unlink()


def mask_config(config: dict | None) -> dict:
    """返回不含密码的连接信息。"""
    if not config:
        return {"configured": False}
    return {
        "configured": True,
        "db_type": config.get("db_type", "mysql"),
        "host": config.get("host", ""),
        "port": config.get("port", 3306),
        "database": config.get("database", ""),
        "username": config.get("username", ""),
        "include_views": bool(config.get("include_views", True)),
        "has_password": bool(config.get("password")),
    }


def normalize_config(payload: dict) -> dict:
    """规范化连接配置；密码留空时沿用已保存的密码。"""
    db_type = (payload.get("db_type") or "mysql").lower().strip()
    if db_type not in SUPPORTED_TYPES:
        raise ValueError(f"不支持的数据库类型：{db_type}")
    config = {
        "db_type": db_type,
        "host": (payload.get("host") or "").strip(),
        "port": int(payload.get("port") or SUPPORTED_TYPES[db_type]["default_port"] or 0),
        "database": (payload.get("database") or "").strip(),
        "username": (payload.get("username") or "").strip(),
        "password": payload.get("password") or "",
        "include_views": bool(payload.get("include_views", True)),
    }
    if not config["password"]:
        existing = load_connection()
        if existing and existing.get("db_type") == db_type and existing.get("host") == config["host"] and existing.get("username") == config["username"]:
            config["password"] = existing.get("password", "")
    if db_type == "sqlite":
        if not config["database"]:
            raise ValueError("SQLite 请填写数据库文件路径")
        config["host"] = ""
        config["port"] = 0
        config["username"] = ""
        config["password"] = ""
    else:
        if not config["host"] or not config["database"]:
            raise ValueError("请填写主机地址和数据库名")
        if not config["username"]:
            raise ValueError("请填写用户名")
    return config


def _connect_sqlite(database: str):
    path = Path(database).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"SQLite 文件不存在：{path}")
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def _connect_mysql(config: dict):
    import pymysql
    from pymysql.cursors import DictCursor

    return pymysql.connect(
        host=config["host"],
        port=int(config["port"] or 3306),
        user=config["username"],
        password=config["password"],
        database=config["database"],
        charset="utf8mb4",
        connect_timeout=5,
        read_timeout=20,
        cursorclass=DictCursor,
    )


def _connect_postgres(config: dict):
    import psycopg

    return psycopg.connect(
        host=config["host"],
        port=int(config["port"] or 5432),
        dbname=config["database"],
        user=config["username"],
        password=config["password"],
        connect_timeout=5,
    )


def _connect_sqlserver(config: dict):
    import pyodbc

    drivers = [name for name in pyodbc.drivers() if "SQL Server" in name]
    if not drivers:
        raise RuntimeError("系统中未找到 SQL Server ODBC 驱动")
    driver = next((name for name in drivers if "17" in name or "18" in name), drivers[0])
    return pyodbc.connect(
        f"DRIVER={{{driver}}};SERVER={config['host']},{int(config['port'] or 1433)};"
        f"DATABASE={config['database']};UID={config['username']};PWD={config['password']};"
        "TrustServerCertificate=yes",
        timeout=5,
    )


def connect(config: dict):
    """按数据库类型建立连接。"""
    db_type = config.get("db_type")
    if db_type == "sqlite":
        return _connect_sqlite(config["database"])
    if db_type == "mysql":
        return _connect_mysql(config)
    if db_type == "postgres":
        return _connect_postgres(config)
    if db_type == "sqlserver":
        return _connect_sqlserver(config)
    raise ValueError(f"不支持的数据库类型：{db_type}")


def _fetch_all(cursor, sql: str, params: tuple = ()) -> list[dict]:
    cursor.execute(sql, params)
    rows = cursor.fetchall()
    if rows and isinstance(rows[0], dict):
        return [dict(row) for row in rows]
    columns = [desc[0] for desc in cursor.description]
    return [dict(zip(columns, row)) for row in rows]


def introspect_schema(conn, db_type: str, database: str) -> dict:
    """读取真实库表结构、字段与视图定义。"""
    if db_type == "sqlite":
        rows = []
        for row in conn.execute(
            "SELECT name, type, sql FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall():
            columns = []
            for col in conn.execute(f'PRAGMA table_info("{row["name"]}")').fetchall():
                columns.append({"name": col["name"], "type": col["type"] or "", "comment": ""})
            rows.append(
                {
                    "db_name": "",
                    "schema_name": "",
                    "table_name": row["name"],
                    "layer": "未分层",
                    "domain": "",
                    "tags": ["视图"] if row["type"] == "view" else [],
                    "columns": columns,
                    "is_view": row["type"] == "view",
                    "view_sql": row["sql"] or "",
                }
            )
        return {"tables": rows, "dialect": "sqlite"}

    cursor = conn.cursor()
    if db_type == "mysql":
        table_rows = _fetch_all(
            cursor,
            "SELECT table_name AS table_name, table_type AS table_type, table_comment AS table_comment "
            "FROM information_schema.tables WHERE table_schema=%s ORDER BY table_name",
            (database,),
        )
        col_rows = _fetch_all(
            cursor,
            "SELECT table_name AS table_name, column_name AS column_name, column_type AS data_type, "
            "column_comment AS comment FROM information_schema.columns WHERE table_schema=%s "
            "ORDER BY table_name, ordinal_position",
            (database,),
        )
        view_rows = _fetch_all(
            cursor,
            "SELECT table_name AS table_name, view_definition AS view_definition "
            "FROM information_schema.views WHERE table_schema=%s",
            (database,),
        )
        default_schema = ""
    elif db_type == "postgres":
        table_rows = _fetch_all(
            cursor,
            "SELECT table_schema AS schema_name, table_name AS table_name, table_type AS table_type "
            "FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema') "
            "ORDER BY table_schema, table_name",
        )
        col_rows = _fetch_all(
            cursor,
            "SELECT table_schema AS schema_name, table_name AS table_name, column_name AS column_name, "
            "data_type AS data_type FROM information_schema.columns "
            "WHERE table_schema NOT IN ('pg_catalog','information_schema') "
            "ORDER BY table_schema, table_name, ordinal_position",
        )
        view_rows = _fetch_all(
            cursor,
            "SELECT table_schema AS schema_name, table_name AS table_name, view_definition AS view_definition "
            "FROM information_schema.views WHERE table_schema NOT IN ('pg_catalog','information_schema')",
        )
        default_schema = "public"
    elif db_type == "sqlserver":
        table_rows = _fetch_all(
            cursor,
            "SELECT TABLE_SCHEMA AS schema_name, TABLE_NAME AS table_name, TABLE_TYPE AS table_type "
            "FROM INFORMATION_SCHEMA.TABLES ORDER BY TABLE_SCHEMA, TABLE_NAME",
        )
        col_rows = _fetch_all(
            cursor,
            "SELECT TABLE_SCHEMA AS schema_name, TABLE_NAME AS table_name, COLUMN_NAME AS column_name, "
            "DATA_TYPE AS data_type FROM INFORMATION_SCHEMA.COLUMNS "
            "ORDER BY TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION",
        )
        view_rows = _fetch_all(
            cursor,
            "SELECT TABLE_SCHEMA AS schema_name, TABLE_NAME AS table_name, VIEW_DEFINITION AS view_definition "
            "FROM INFORMATION_SCHEMA.VIEWS",
        )
        default_schema = "dbo"
    else:
        raise ValueError(f"不支持的数据库类型：{db_type}")

    columns_by_table: dict[tuple[str, str], list[dict]] = {}
    for row in col_rows:
        schema = row.get("schema_name", default_schema) or ""
        key = (schema, row["table_name"])
        columns_by_table.setdefault(key, []).append(
            {
                "name": row["column_name"],
                "type": row.get("data_type") or "",
                "comment": row.get("comment") or "",
            }
        )

    views = {}
    for row in view_rows:
        schema = row.get("schema_name", default_schema) or ""
        views[(schema, row["table_name"])] = row.get("view_definition") or ""

    tables = []
    for row in table_rows:
        schema = row.get("schema_name", default_schema) or ""
        name = row["table_name"]
        is_view = "VIEW" in str(row.get("table_type", "")).upper()
        tables.append(
            {
                "db_name": database,
                "schema_name": schema,
                "table_name": name,
                "layer": "未分层",
                "domain": "",
                "tags": ["视图"] if is_view else [],
                "columns": columns_by_table.get((schema, name), []),
                "is_view": is_view,
                "view_sql": views.get((schema, name), ""),
            }
        )
    return {"tables": tables, "dialect": SUPPORTED_TYPES[db_type]["dialect"]}


def test_connection(config: dict) -> dict:
    """测试连接并返回数据库版本与表数量。"""
    conn = None
    try:
        conn = connect(config)
        schema = introspect_schema(conn, config["db_type"], config["database"])
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.fetchall()
        except Exception:  # noqa: BLE001
            pass
        return {
            "ok": True,
            "db_type": config["db_type"],
            "database": config["database"],
            "table_count": len([t for t in schema["tables"] if not t["is_view"]]),
            "view_count": len([t for t in schema["tables"] if t["is_view"]]),
        }
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass



def list_databases(payload: dict) -> list[str]:
    """用当前账号连接实例默认库，列出可访问的数据库名（便于选择真实数据库名）。"""
    db_type = (payload.get("db_type") or "mysql").lower().strip()
    if db_type == "sqlite":
        return []
    host = (payload.get("host") or "").strip()
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
    port = int(payload.get("port") or SUPPORTED_TYPES[db_type]["default_port"] or 0)
    if not host or not username:
        raise ValueError("请先填写主机和用户名")
    if not password:
        existing = load_connection()
        if existing and existing.get("db_type") == db_type and existing.get("host") == host and existing.get("username") == username:
            password = existing.get("password", "")

    if db_type == "mysql":
        import pymysql

        conn = pymysql.connect(host=host, port=port, user=username, password=password, connect_timeout=5)
        try:
            with conn.cursor() as cursor:
                cursor.execute("SHOW DATABASES")
                return sorted(row[0] for row in cursor.fetchall())
        finally:
            conn.close()
    if db_type == "postgres":
        import psycopg

        conn = psycopg.connect(host=host, port=port, dbname="postgres", user=username, password=password, connect_timeout=5)
        try:
            rows = conn.execute(
                "SELECT datname FROM pg_database WHERE datistemplate = false ORDER BY datname"
            ).fetchall()
            return [row[0] for row in rows]
        finally:
            conn.close()
    if db_type == "sqlserver":
        import pyodbc

        drivers = [name for name in pyodbc.drivers() if "SQL Server" in name]
        if not drivers:
            raise RuntimeError("系统中未找到 SQL Server ODBC 驱动")
        driver = next((name for name in drivers if "17" in name or "18" in name), drivers[0])
        conn = pyodbc.connect(
            f"DRIVER={{{driver}}};SERVER={host},{port};DATABASE=master;UID={username};PWD={password};TrustServerCertificate=yes",
            timeout=5,
        )
        try:
            rows = conn.cursor().execute("SELECT name FROM sys.databases ORDER BY name").fetchall()
            return [row[0] for row in rows]
        finally:
            conn.close()
    raise ValueError(f"不支持的数据库类型：{db_type}")

def _qualify_source(source: str, db_name: str, schema_name: str, known: set[str]) -> str:
    """把视图里未带库名的源表补全为完整名称。"""
    if source in known:
        return source
    if "." not in source:
        for candidate in (
            service.full_name(db_name, schema_name, source),
            service.full_name(db_name, "", source),
            service.full_name("", schema_name, source),
        ):
            if candidate in known:
                return candidate
    return source


def sync_from_database(config: dict, replace: bool = True) -> dict:
    """连接真实数据库，同步表/视图/列元数据，并解析视图 SQL 生成血缘。"""
    conn = connect(config)
    errors: list[str] = []
    try:
        schema = introspect_schema(conn, config["db_type"], config["database"])
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass

    tables = schema["tables"]
    known_refs = {service.full_name(t["db_name"], t["schema_name"], t["table_name"]) for t in tables}
    success_tables = 0
    success_edges = 0

    with db.db_session() as catalog_conn:
        if replace:
            catalog_conn.execute("DELETE FROM lineage_edge")
            catalog_conn.execute("DELETE FROM meta_table")
        for table in tables:
            try:
                service.upsert_table(
                    catalog_conn,
                    db_name=table["db_name"],
                    schema_name=table["schema_name"],
                    table_name=table["table_name"],
                    layer=table["layer"],
                    domain=table["domain"],
                    tags=table["tags"],
                    columns=table["columns"],
                )
                success_tables += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{table['table_name']}: {exc}")

        if config.get("include_views", True):
            for table in tables:
                if not table["is_view"] or not table["view_sql"]:
                    continue
                target_ref = service.full_name(table["db_name"], table["schema_name"], table["table_name"])
                sql_text = table["view_sql"]
                try:
                    parse_sql = sql_text
                    if not sql_text.strip().upper().startswith("CREATE"):
                        parse_sql = f"CREATE VIEW {target_ref} AS {sql_text}"
                    edges = service.parse_sql_lineage(parse_sql, dialect=schema["dialect"])
                    for edge in edges:
                        source_ref = _qualify_source(edge["source"], table["db_name"], table["schema_name"], known_refs)
                        source_id = service.upsert_table(catalog_conn, source_ref)
                        target_id = service.upsert_table(catalog_conn, target_ref)
                        service.add_edge(
                            catalog_conn,
                            source_id,
                            target_id,
                            "加工",
                            f"view:{table['table_name']}",
                            sql_text,
                        )
                        success_edges += 1
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"视图 {table['table_name']} 血缘解析失败：{exc}")
        service.log_import(catalog_conn, config["database"], "database_sync", success_tables, errors)

    return {
        "ok": True,
        "db_type": config["db_type"],
        "database": config["database"],
        "tables": success_tables,
        "views": len([t for t in tables if t["is_view"]]),
        "edges": success_edges,
        "errors": errors,
        "error_count": len(errors),
    }