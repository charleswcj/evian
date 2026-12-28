"""数据目录服务层单元测试（临时 SQLite，不依赖网络）。"""

import pytest

from catalog import db, service

SAMPLE_TABLES = """db_name,schema_name,table_name,layer,domain,tags,columns_json
morningstarUS,,IncomeStatement,采集层,美股财务,"[""原始数据""]","[{""name"":""revenue"",""type"":""decimal"",""comment"":""营业收入""}]"
us_stock_ads,,fin_otc_income_us_qi,中台,东莞中台,"[""财务""]","[{""name"":""revenue"",""type"":""decimal"",""comment"":""营业收入""}]"
us_stock_app,,stock_income_board,应用层,选股,"[""看板""]","[]"
"""

SAMPLE_EDGES = """source_table,target_table,relation_type,task_id,sql_text,source_layer,source_domain,target_layer,target_domain
morningstarUS.IncomeStatement,us_stock_ads.fin_otc_income_us_qi,加工,task_income,INSERT INTO us_stock_ads.fin_otc_income_us_qi SELECT * FROM morningstarUS.IncomeStatement,采集层,美股财务,中台,东莞中台
us_stock_ads.fin_otc_income_us_qi,us_stock_app.stock_income_board,同步,task_sync,,中台,东莞中台,应用层,选股
"""


@pytest.fixture()
def temp_catalog(tmp_path, monkeypatch):
    """将 SQLite 指向临时目录。"""
    monkeypatch.setattr(db, "CATALOG_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "catalog.db")
    return tmp_path


def test_import_tables_and_edges_csv(temp_catalog):
    """CSV 导入表元数据与血缘边，重复导入幂等更新。"""
    result_tables = service.import_tables_csv(SAMPLE_TABLES.encode("utf-8"), "tables.csv")
    assert result_tables["success"] == 3 and result_tables["error_count"] == 0
    result_edges = service.import_edges_csv(SAMPLE_EDGES.encode("utf-8"), "edges.csv")
    assert result_edges["success"] == 2 and result_edges["error_count"] == 0
    # 重复导入不应产生重复边
    service.import_edges_csv(SAMPLE_EDGES.encode("utf-8"), "edges.csv")

    meta = service.get_meta()
    assert meta["table_count"] == 3
    assert meta["edge_count"] == 2
    found = service.search_tables(keyword="fin_otc")
    assert found["total"] == 1
    assert found["items"][0]["layer"] == "中台"
    assert found["items"][0]["upstream_count"] == 1
    assert found["items"][0]["downstream_count"] == 1


def test_parse_sql_lineage_skips_cte_and_handles_join():
    """sqlglot 解析：识别 INSERT/CREATE、多源 JOIN，过滤 CTE 别名。"""
    sql = """
    WITH cte_base AS (
        SELECT * FROM smart_catalog.schema_a.src_table
    )
    INSERT INTO smart_catalog.schema_b.dws_table
    SELECT a.*, b.col
    FROM cte_base a
    JOIN smart_catalog.schema_a.other_table b ON a.id = b.id
    """
    edges = service.parse_sql_lineage(sql, dialect="hive")
    pairs = {(edge["source"], edge["target"]) for edge in edges}
    assert pairs == {
        ("smart_catalog.schema_a.src_table", "smart_catalog.schema_b.dws_table"),
        ("smart_catalog.schema_a.other_table", "smart_catalog.schema_b.dws_table"),
    }


def test_import_sql_lineage_and_lineage_bfs(temp_catalog):
    """SQL 导入生成血缘，BFS 直连/间接查询正确且能处理环。"""
    service.import_tables_csv(SAMPLE_TABLES.encode("utf-8"), "tables.csv")
    service.import_edges_csv(SAMPLE_EDGES.encode("utf-8"), "edges.csv")
    mid = service.search_tables(keyword="fin_otc_income_us_qi")["items"][0]

    sql = """
    CREATE TABLE us_stock_app.fin_metric_dashboard AS
    SELECT * FROM us_stock_app.stock_income_board a
    JOIN us_stock_ads.fin_otc_income_us_qi b ON a.symbol = b.symbol
    """
    result = service.import_sql_lineage(sql, task_id="task_dashboard", dialect="hive")
    assert result["success"] == 2

    direct = service.get_lineage(mid["id"], mode="direct")
    assert direct["node_count"] == 4  # 上游 morningstar + 当前 + 下游 board + dashboard
    indirect = service.get_lineage(mid["id"], mode="indirect", depth=2)
    assert indirect["node_count"] >= 4
    assert any(edge["relation_type"] == "同步" for edge in indirect["edges"])

    # 构造环：dashboard -> income 不应导致死循环
    board_id = service.search_tables(keyword="stock_income_board")["items"][0]["id"]
    with db.db_session() as conn:
        service.add_edge(conn, board_id, mid["id"], "加工", "task_loop")
    cyclic = service.get_lineage(mid["id"], mode="indirect", depth=5)
    assert cyclic["node_count"] <= 10


def test_table_detail_contains_columns_and_tasks(temp_catalog):
    """表详情返回列信息与任务记录。"""
    service.import_tables_csv(SAMPLE_TABLES.encode("utf-8"), "tables.csv")
    service.import_edges_csv(SAMPLE_EDGES.encode("utf-8"), "edges.csv")
    item = service.search_tables(keyword="fin_otc_income_us_qi")["items"][0]
    detail = service.get_table_detail(item["id"])
    assert detail["columns"][0]["name"] == "revenue"
    assert len(detail["tasks"]) == 2
    assert any(task["task_id"] == "task_income" and "INSERT INTO" in task["sql_text"] for task in detail["tasks"])

def test_sqlite_real_connection_sync_and_view_lineage(tmp_path, monkeypatch):
    """通过真实 SQLite 文件连接，自动同步表/字段/视图并解析视图 SQL 生成血缘。"""
    import sqlite3

    monkeypatch.setattr(db, "CATALOG_DIR", tmp_path / "catalog_data")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "catalog_data" / "catalog.db")

    source = tmp_path / "source.db"
    conn = sqlite3.connect(source)
    conn.executescript(
        """
        CREATE TABLE src_income (symbol TEXT, revenue REAL);
        CREATE TABLE src_basic (symbol TEXT, name TEXT);
        CREATE VIEW v_income AS
            SELECT i.symbol, i.revenue, b.name
            FROM src_income i JOIN src_basic b ON i.symbol = b.symbol;
        """
    )
    conn.close()

    from catalog import connector

    config = connector.normalize_config(
        {"db_type": "sqlite", "database": str(source), "include_views": True}
    )
    tested = connector.test_connection(config)
    assert tested["ok"] is True
    assert tested["table_count"] == 2
    assert tested["view_count"] == 1

    connector.save_connection(config)
    assert connector.mask_config(connector.load_connection())["has_password"] is False

    result = connector.sync_from_database(config)
    assert result["tables"] == 3
    assert result["views"] == 1
    assert result["edges"] == 2

    meta = service.get_meta()
    assert meta["table_count"] == 3
    assert meta["edge_count"] == 2

    view_item = service.search_tables(keyword="v_income")["items"][0]
    assert "视图" in view_item["tags"]
    detail = service.get_table_detail(view_item["id"])
    assert {col["name"] for col in detail["columns"]} == {"symbol", "revenue", "name"}
    lineage = service.get_lineage(view_item["id"], mode="direct")
    assert lineage["node_count"] == 3
    assert lineage["edge_count"] == 2
