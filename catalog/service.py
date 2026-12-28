"""数据目录服务层：元数据、血缘导入与查询。"""

import csv
import io
import json
from collections import deque
from pathlib import Path

import sqlglot
from sqlglot import exp

from catalog import db

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = PROJECT_ROOT / "samples" / "catalog"
RELATION_TYPES = {"加工", "同步"}


# ---------- 基础工具 ----------
def full_name(db_name: str, schema_name: str, table_name: str) -> str:
    """拼接展示名称。"""
    return ".".join(part for part in (db_name, schema_name, table_name) if part)


def split_table_ref(ref: str) -> tuple[str, str, str]:
    """把 db.schema.table / db.table / table 拆成三段。"""
    parts = [part.strip().strip("`\"[]") for part in str(ref or "").strip().split(".") if part.strip()]
    if len(parts) >= 3:
        return parts[-3], parts[-2], parts[-1]
    if len(parts) == 2:
        return parts[0], "", parts[1]
    if len(parts) == 1:
        return "", "", parts[0]
    raise ValueError("表名不能为空")


def decode_text(content: bytes) -> str:
    """兼容 UTF-8 / GB18030 解码导入文件。"""
    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def normalize_tags(value) -> list[str]:
    """把逗号/分号/JSON 列表规范为字符串列表。"""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            data = json.loads(text)
            if isinstance(data, list):
                return [str(item).strip() for item in data if str(item).strip()]
        except json.JSONDecodeError:
            pass
    return [part.strip() for part in text.replace(";", ",").replace("，", ",").split(",") if part.strip()]


def normalize_columns(value) -> list[dict]:
    """把列信息规范为 [{name, type, comment}] 列表。"""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    text = str(value).strip()
    if not text:
        return []
    try:
        data = json.loads(text)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def row_to_table(row) -> dict:
    """数据库行转表元数据字典。"""
    return {
        "id": row["id"],
        "db_name": row["db_name"],
        "schema_name": row["schema_name"],
        "table_name": row["table_name"],
        "full_name": full_name(row["db_name"], row["schema_name"], row["table_name"]),
        "layer": row["layer"],
        "domain": row["domain"],
        "tags": json.loads(row["tags_json"] or "[]"),
        "columns": json.loads(row["columns_json"] or "[]"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def upsert_table(
    conn,
    ref: str | None = None,
    *,
    db_name: str | None = None,
    schema_name: str | None = None,
    table_name: str | None = None,
    layer: str | None = None,
    domain: str | None = None,
    tags=None,
    columns=None,
) -> int:
    """新增或更新表元数据，返回表 ID。"""
    if ref is not None:
        db_name, schema_name, table_name = split_table_ref(ref)
    db_name = (db_name or "").strip()
    schema_name = (schema_name or "").strip()
    table_name = (table_name or "").strip()
    if not table_name:
        raise ValueError("table_name 不能为空")

    existing = conn.execute(
        "SELECT * FROM meta_table WHERE db_name=? AND schema_name=? AND table_name=?",
        (db_name, schema_name, table_name),
    ).fetchone()
    if existing:
        new_layer = layer or existing["layer"]
        new_domain = domain if domain not in (None, "") else existing["domain"]
        new_tags = normalize_tags(tags) if tags not in (None, "") else json.loads(existing["tags_json"] or "[]")
        new_columns = normalize_columns(columns) if columns not in (None, "") else json.loads(existing["columns_json"] or "[]")
        conn.execute(
            """UPDATE meta_table SET layer=?, domain=?, tags_json=?, columns_json=?,
               updated_at=datetime('now') WHERE id=?""",
            (new_layer, new_domain, json.dumps(new_tags, ensure_ascii=False), json.dumps(new_columns, ensure_ascii=False), existing["id"]),
        )
        return existing["id"]

    cursor = conn.execute(
        """INSERT INTO meta_table (db_name, schema_name, table_name, layer, domain, tags_json, columns_json)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            db_name,
            schema_name,
            table_name,
            (layer or "未分层").strip() or "未分层",
            (domain or "").strip(),
            json.dumps(normalize_tags(tags), ensure_ascii=False),
            json.dumps(normalize_columns(columns), ensure_ascii=False),
        ),
    )
    return int(cursor.lastrowid)


def add_edge(
    conn,
    source_table_id: int,
    target_table_id: int,
    relation_type: str = "加工",
    task_id: str = "",
    sql_text: str = "",
) -> int:
    """写入或更新一条血缘边，返回边 ID。"""
    relation_type = (relation_type or "加工").strip() or "加工"
    task_id = (task_id or "").strip()
    conn.execute(
        """INSERT INTO lineage_edge (source_table_id, target_table_id, relation_type, task_id, sql_text)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(source_table_id, target_table_id, relation_type, task_id)
           DO UPDATE SET sql_text=excluded.sql_text, updated_at=datetime('now')""",
        (source_table_id, target_table_id, relation_type, task_id, sql_text or ""),
    )
    row = conn.execute(
        """SELECT id FROM lineage_edge WHERE source_table_id=? AND target_table_id=?
           AND relation_type=? AND task_id=?""",
        (source_table_id, target_table_id, relation_type, task_id),
    ).fetchone()
    return int(row["id"])


def log_import(conn, source_name: str, kind: str, success: int, errors: list[str]) -> None:
    """记录一次导入日志。"""
    conn.execute(
        "INSERT INTO import_log (source_name, kind, success_count, error_count, errors_json) VALUES (?, ?, ?, ?, ?)",
        (source_name, kind, success, len(errors), json.dumps(errors[:50], ensure_ascii=False)),
    )


# ---------- CSV 导入 ----------
def _pick(row: dict, *keys: str) -> str:
    """从 CSV 行中按候选列名取值。"""
    for key in keys:
        if key in row and row[key] not in (None, ""):
            return str(row[key]).strip()
    return ""


def import_tables_csv(content: bytes, source_name: str = "tables.csv") -> dict:
    """导入表元数据 CSV：db_name,schema_name,table_name,layer,domain,tags,columns_json。"""
    text = decode_text(content)
    reader = csv.DictReader(io.StringIO(text))
    success = 0
    errors: list[str] = []
    with db.db_session() as conn:
        for index, row in enumerate(reader, start=2):
            try:
                upsert_table(
                    conn,
                    db_name=_pick(row, "db_name", "db", "库名"),
                    schema_name=_pick(row, "schema_name", "schema", "schema名"),
                    table_name=_pick(row, "table_name", "table", "表名"),
                    layer=_pick(row, "layer", "分层") or None,
                    domain=_pick(row, "domain", "域"),
                    tags=_pick(row, "tags", "标签"),
                    columns=_pick(row, "columns_json", "columns", "列信息"),
                )
                success += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"第 {index} 行：{exc}")
        log_import(conn, source_name, "tables_csv", success, errors)
    return {"success": success, "errors": errors, "error_count": len(errors)}


def import_edges_csv(content: bytes, source_name: str = "edges.csv") -> dict:
    """导入血缘边 CSV：source_table,target_table,relation_type,task_id,sql_text 及可选分层/域。"""
    text = decode_text(content)
    reader = csv.DictReader(io.StringIO(text))
    success = 0
    errors: list[str] = []
    with db.db_session() as conn:
        for index, row in enumerate(reader, start=2):
            try:
                source_ref = _pick(row, "source_table", "source", "upstream", "上游表", "上游")
                target_ref = _pick(row, "target_table", "target", "downstream", "下游表", "下游")
                if not source_ref or not target_ref:
                    raise ValueError("缺少上游表或下游表")
                source_id = upsert_table(
                    conn,
                    source_ref,
                    layer=_pick(row, "source_layer", "上游分层") or None,
                    domain=_pick(row, "source_domain", "上游域") or None,
                    tags=_pick(row, "source_tags", "上游标签") or None,
                )
                target_id = upsert_table(
                    conn,
                    target_ref,
                    layer=_pick(row, "target_layer", "下游分层") or None,
                    domain=_pick(row, "target_domain", "下游域") or None,
                    tags=_pick(row, "target_tags", "下游标签") or None,
                )
                if source_id == target_id:
                    raise ValueError("上下游不能是同一张表")
                add_edge(
                    conn,
                    source_id,
                    target_id,
                    _pick(row, "relation_type", "关系类型") or "加工",
                    _pick(row, "task_id", "任务名", "任务ID", "任务"),
                    _pick(row, "sql_text", "sql", "SQL"),
                )
                success += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"第 {index} 行：{exc}")
        log_import(conn, source_name, "edges_csv", success, errors)
    return {"success": success, "errors": errors, "error_count": len(errors)}


# ---------- SQL 解析 ----------
def _sql_table_parts(table: exp.Table) -> tuple[str, str, str]:
    """把 sqlglot Table 转为 (db, schema, table)。"""
    parts = [part for part in (table.catalog, table.db, table.name) if part]
    if len(parts) >= 3:
        return parts[-3], parts[-2], parts[-1]
    if len(parts) == 2:
        return parts[0], "", parts[1]
    if len(parts) == 1:
        return "", "", parts[0]
    raise ValueError("无法识别表名")


def parse_sql_lineage(sql_text: str, dialect: str = "hive") -> list[dict]:
    """用 sqlglot 解析 SQL，返回 [{source, target}] 表级血缘边。"""
    edges: list[dict] = []
    try:
        statements = sqlglot.parse(sql_text, read=dialect or "hive")
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"SQL 解析失败（dialect={dialect}）：{exc}") from exc

    for stmt in statements:
        if stmt is None:
            continue
        cte_names = {cte.alias_or_name.lower() for cte in stmt.find_all(exp.CTE)}
        target_table = None
        if isinstance(stmt, (exp.Insert, exp.Create)):
            node = stmt.this
            while isinstance(node, exp.Schema):
                node = node.this
            if isinstance(node, exp.Table):
                target_table = node
        if target_table is None:
            continue
        target_parts = _sql_table_parts(target_table)
        target_ref = full_name(*target_parts)

        seen_sources: set[str] = set()
        for table in stmt.find_all(exp.Table):
            if table is target_table:
                continue
            if not table.db and not table.catalog and table.name.lower() in cte_names:
                continue
            source_parts = _sql_table_parts(table)
            source_ref = full_name(*source_parts)
            if not source_ref or source_ref == target_ref or source_ref in seen_sources:
                continue
            seen_sources.add(source_ref)
            edges.append({"source": source_ref, "target": target_ref})
    return edges


def import_sql_lineage(sql_text: str, task_id: str = "", dialect: str = "hive", source_name: str = "sql") -> dict:
    """解析 SQL 并写入表级血缘边（relation_type=加工）。"""
    edges = parse_sql_lineage(sql_text, dialect)
    success = 0
    errors: list[str] = []
    with db.db_session() as conn:
        for edge in edges:
            try:
                source_id = upsert_table(conn, edge["source"])
                target_id = upsert_table(conn, edge["target"])
                add_edge(conn, source_id, target_id, "加工", task_id, sql_text)
                success += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))
        log_import(conn, source_name or task_id or "sql", "sql", success, errors)
    return {"edges": edges, "success": success, "errors": errors, "error_count": len(errors)}


# ---------- 查询 ----------
def search_tables(keyword: str = "", layer: str = "", domain: str = "", page: int = 1, page_size: int = 20) -> dict:
    """按关键字/分层/域搜索表，返回分页结果。"""
    page = max(1, int(page or 1))
    page_size = min(100, max(1, int(page_size or 20)))
    where = []
    params: list = []
    if keyword:
        like = f"%{keyword.strip()}%"
        where.append("(db_name LIKE ? OR schema_name LIKE ? OR table_name LIKE ?)")
        params.extend([like, like, like])
    if layer:
        where.append("layer = ?")
        params.append(layer)
    if domain:
        where.append("domain = ?")
        params.append(domain)
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    with db.db_session() as conn:
        total = conn.execute(f"SELECT COUNT(*) AS c FROM meta_table {where_sql}", params).fetchone()["c"]
        rows = conn.execute(
            f"SELECT * FROM meta_table {where_sql} ORDER BY layer, db_name, table_name LIMIT ? OFFSET ?",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
        items = []
        for row in rows:
            item = row_to_table(row)
            item["upstream_count"] = conn.execute(
                "SELECT COUNT(*) AS c FROM lineage_edge WHERE target_table_id=?", (row["id"],)
            ).fetchone()["c"]
            item["downstream_count"] = conn.execute(
                "SELECT COUNT(*) AS c FROM lineage_edge WHERE source_table_id=?", (row["id"],)
            ).fetchone()["c"]
            items.append(item)
    return {"total": total, "page": page, "page_size": page_size, "items": items}


def get_table_detail(table_id: int) -> dict | None:
    """获取表详情：元数据、列信息、上下游数量与任务记录。"""
    with db.db_session() as conn:
        row = conn.execute("SELECT * FROM meta_table WHERE id=?", (table_id,)).fetchone()
        if row is None:
            return None
        detail = row_to_table(row)
        incoming = conn.execute(
            """SELECT e.*, s.db_name AS s_db, s.schema_name AS s_schema, s.table_name AS s_table
               FROM lineage_edge e JOIN meta_table s ON s.id=e.source_table_id
               WHERE e.target_table_id=? ORDER BY e.id""",
            (table_id,),
        ).fetchall()
        outgoing = conn.execute(
            """SELECT e.*, t.db_name AS t_db, t.schema_name AS t_schema, t.table_name AS t_table
               FROM lineage_edge e JOIN meta_table t ON t.id=e.target_table_id
               WHERE e.source_table_id=? ORDER BY e.id""",
            (table_id,),
        ).fetchall()
        detail["upstream_count"] = len(incoming)
        detail["downstream_count"] = len(outgoing)
        detail["tasks"] = [
            {
                "edge_id": edge["id"],
                "direction": "upstream",
                "relation_type": edge["relation_type"],
                "task_id": edge["task_id"],
                "sql_text": edge["sql_text"],
                "other_table": full_name(edge["s_db"], edge["s_schema"], edge["s_table"]),
                "updated_at": edge["updated_at"],
            }
            for edge in incoming
        ] + [
            {
                "edge_id": edge["id"],
                "direction": "downstream",
                "relation_type": edge["relation_type"],
                "task_id": edge["task_id"],
                "sql_text": edge["sql_text"],
                "other_table": full_name(edge["t_db"], edge["t_schema"], edge["t_table"]),
                "updated_at": edge["updated_at"],
            }
            for edge in outgoing
        ]
        return detail


def get_lineage(table_id: int, mode: str = "direct", depth: int = 3) -> dict | None:
    """查询表级血缘子图：mode=direct 直连 1 跳，indirect 按深度双向 BFS。"""
    mode = "indirect" if mode == "indirect" else "direct"
    depth = min(6, max(1, int(depth or 3)))
    max_nodes = 200

    with db.db_session() as conn:
        current = conn.execute("SELECT * FROM meta_table WHERE id=?", (table_id,)).fetchone()
        if current is None:
            return None
        edge_rows = conn.execute("SELECT * FROM lineage_edge ORDER BY id").fetchall()
        table_rows = conn.execute("SELECT * FROM meta_table").fetchall()
        tables = {row["id"]: row for row in table_rows}

    outgoing: dict[int, list] = {}
    incoming: dict[int, list] = {}
    for edge in edge_rows:
        outgoing.setdefault(edge["source_table_id"], []).append(edge)
        incoming.setdefault(edge["target_table_id"], []).append(edge)

    selected_edge_ids: set[int] = set()
    selected_node_ids: set[int] = {table_id}

    if mode == "direct":
        for edge in incoming.get(table_id, []) + outgoing.get(table_id, []):
            selected_edge_ids.add(edge["id"])
            selected_node_ids.add(edge["source_table_id"])
            selected_node_ids.add(edge["target_table_id"])
    else:
        queue = deque([(table_id, 0)])
        visited_depth = {table_id: 0}
        truncated = False
        while queue:
            node_id, current_depth = queue.popleft()
            if current_depth >= depth:
                continue
            neighbors = []
            for edge in incoming.get(node_id, []):
                neighbors.append((edge["source_table_id"], edge))
            for edge in outgoing.get(node_id, []):
                neighbors.append((edge["target_table_id"], edge))
            for neighbor_id, edge in neighbors:
                selected_edge_ids.add(edge["id"])
                if neighbor_id not in visited_depth:
                    if len(selected_node_ids) >= max_nodes:
                        truncated = True
                        continue
                    visited_depth[neighbor_id] = current_depth + 1
                    selected_node_ids.add(neighbor_id)
                    queue.append((neighbor_id, current_depth + 1))
        if truncated:
            selected_node_ids = set(list(selected_node_ids)[:max_nodes])

    nodes = []
    for node_id in selected_node_ids:
        row = tables.get(node_id)
        if row is None:
            continue
        nodes.append(
            {
                "id": row["id"],
                "db_name": row["db_name"],
                "schema_name": row["schema_name"],
                "table_name": row["table_name"],
                "full_name": full_name(row["db_name"], row["schema_name"], row["table_name"]),
                "layer": row["layer"],
                "domain": row["domain"],
                "current": row["id"] == table_id,
            }
        )
    node_set = {node["id"] for node in nodes}
    edges = []
    for edge in edge_rows:
        if edge["id"] not in selected_edge_ids:
            continue
        if edge["source_table_id"] not in node_set or edge["target_table_id"] not in node_set:
            continue
        edges.append(
            {
                "id": edge["id"],
                "source": edge["source_table_id"],
                "target": edge["target_table_id"],
                "relation_type": edge["relation_type"],
                "label": edge["relation_type"],
                "task_id": edge["task_id"],
                "sql_preview": (edge["sql_text"] or "")[:160],
            }
        )
    return {
        "mode": mode,
        "depth": depth if mode == "indirect" else 1,
        "current_table_id": table_id,
        "nodes": nodes,
        "edges": edges,
        "node_count": len(nodes),
        "edge_count": len(edges),
    }


def get_meta() -> dict:
    """返回目录统计信息（表数、边数、分层、域）。"""
    with db.db_session() as conn:
        table_count = conn.execute("SELECT COUNT(*) AS c FROM meta_table").fetchone()["c"]
        edge_count = conn.execute("SELECT COUNT(*) AS c FROM lineage_edge").fetchone()["c"]
        layers = [
            {"name": row["layer"], "count": row["c"]}
            for row in conn.execute("SELECT layer, COUNT(*) AS c FROM meta_table GROUP BY layer ORDER BY c DESC").fetchall()
        ]
        domains = [
            {"name": row["domain"], "count": row["c"]}
            for row in conn.execute(
                "SELECT domain, COUNT(*) AS c FROM meta_table WHERE domain <> '' GROUP BY domain ORDER BY c DESC"
            ).fetchall()
        ]
    return {"table_count": table_count, "edge_count": edge_count, "layers": layers, "domains": domains}


def get_import_logs(limit: int = 20) -> list[dict]:
    """最近的导入记录。"""
    with db.db_session() as conn:
        rows = conn.execute("SELECT * FROM import_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [
        {
            "id": row["id"],
            "source_name": row["source_name"],
            "kind": row["kind"],
            "success_count": row["success_count"],
            "error_count": row["error_count"],
            "errors": json.loads(row["errors_json"] or "[]"),
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def ensure_seed() -> None:
    """首次启动时导入示例元数据与血缘数据。"""
    with db.db_session() as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM meta_table").fetchone()["c"]
    if count > 0:
        return
    tables_file = SAMPLE_DIR / "tables.csv"
    edges_file = SAMPLE_DIR / "edges.csv"
    if tables_file.exists():
        import_tables_csv(tables_file.read_bytes(), tables_file.name)
    if edges_file.exists():
        import_edges_csv(edges_file.read_bytes(), edges_file.name)