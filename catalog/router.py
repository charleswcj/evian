"""数据目录 API 路由。"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from catalog import connector, service

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


class ConnectionRequest(BaseModel):
    """数据库连接配置请求。"""

    db_type: str = "mysql"
    host: str = ""
    port: int | None = None
    database: str = ""
    username: str = ""
    password: str = ""
    include_views: bool = True


@router.get("/meta")
def catalog_meta() -> dict:
    """目录统计：表数、边数、分层、域。"""
    return service.get_meta()


@router.get("/tables")
def catalog_tables(
    keyword: str = "",
    layer: str = "",
    domain: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> dict:
    """搜索/分页列出表元数据。"""
    return service.search_tables(keyword=keyword, layer=layer, domain=domain, page=page, page_size=page_size)


@router.get("/tables/{table_id}")
def catalog_table_detail(table_id: int) -> dict:
    """表详情（标签、列信息、上下游数量、任务记录）。"""
    detail = service.get_table_detail(table_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="表不存在")
    return detail


@router.get("/tables/{table_id}/lineage")
def catalog_table_lineage(table_id: int, mode: str = "direct", depth: int = 3) -> dict:
    """表级血缘子图：direct=直连 1 跳，indirect=按深度双向 BFS。"""
    lineage = service.get_lineage(table_id, mode=mode, depth=depth)
    if lineage is None:
        raise HTTPException(status_code=404, detail="表不存在")
    return lineage


# ---------- 数据库连接 ----------
@router.get("/connection")
def get_connection() -> dict:
    """当前数据库连接配置（不返回密码）。"""
    return connector.mask_config(connector.load_connection())


@router.post("/connection/databases")
def list_connection_databases(req: ConnectionRequest) -> dict:
    """列出当前账号可访问的数据库名（不填数据库名也能先查）。"""
    try:
        return {"databases": connector.list_databases(req.model_dump())}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/connection/test")
def test_connection(req: ConnectionRequest) -> dict:
    """测试数据库连接。"""
    try:
        config = connector.normalize_config(req.model_dump())
        return connector.test_connection(config)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/connection")
def save_and_sync_connection(req: ConnectionRequest) -> dict:
    """保存真实数据库连接并同步真实表结构 / 视图血缘。"""
    try:
        config = connector.normalize_config(req.model_dump())
        connector.test_connection(config)
        connector.save_connection(config)
        return connector.sync_from_database(config)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/connection/sync")
def sync_connection() -> dict:
    """使用已保存的连接重新同步数据库表结构。"""
    config = connector.load_connection()
    if not config:
        raise HTTPException(status_code=400, detail="尚未配置数据库连接")
    try:
        return connector.sync_from_database(config)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/connection")
def delete_connection() -> dict:
    """清除已保存的连接配置。"""
    connector.clear_connection()
    return {"ok": True}