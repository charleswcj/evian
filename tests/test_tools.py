"""数据工作区工具层单元测试（临时工作区，不访问真实网络）。"""

import pytest

from agent.tools import file_tools
from agent.tools.knowledge import search_knowledge

SAMPLE_CSV = "地区,销售额,销量\n华东,128000,320\n华南,96000,240\n华北,87000,218\n"


@pytest.fixture()
def workspace(tmp_path, monkeypatch):
    """把数据工作区指向临时目录，避免污染真实数据。"""
    ws = tmp_path / "data_workspace"
    ws.mkdir()
    monkeypatch.setattr(file_tools, "DATA_ROOT", ws)
    (ws / "销售.csv").write_text(SAMPLE_CSV, encoding="utf-8")
    return ws


def test_upload_list_and_sandbox(workspace):
    """上传、列目录正常，且阻止越界路径。"""
    saved = file_tools.save_upload("", "notes.txt", "你好".encode("utf-8"))
    assert saved == "notes.txt"
    names = [entry["name"] for entry in file_tools.list_entries("")]
    assert "notes.txt" in names
    with pytest.raises(ValueError):
        file_tools.resolve_path("../outside.txt")


def test_read_text_decodes_gbk(workspace):
    """GB18030 编码的 CSV 能正确解码预览。"""
    (workspace / "gbk.csv").write_bytes("地区,金额\n华东,100\n".encode("gb18030"))
    content = file_tools.read_text_file("gbk.csv")
    assert "华东" in content


def test_analyze_dataset_summary(workspace):
    """数据集分析返回行列数、字段类型与数值统计。"""
    summary = file_tools._analyze_dataset("销售.csv")
    assert "行数：3，列数：3" in summary
    assert "销售额" in summary
    assert "均值" in summary


def test_search_file_content(workspace):
    """在文本/CSV 中按关键词搜索并返回上下文。"""
    (workspace / "政策.txt").write_text("第一条 年假：入职满一年享受5天年假。\n第二条 病假需要证明。", encoding="utf-8")
    result = file_tools._search_file_content("政策.txt", "年假")
    assert "第 1 行" in result
    assert "5天年假" in result


def test_knowledge_search_hits_data_guide():
    """知识检索命中平台指南文档并带出来源。"""
    result = search_knowledge.invoke("怎么创建文件夹")
    assert "knowledge/guides/" in result


def test_data_agent_single_agent_with_autonomous_knowledge():
    """单一智能体同时包含文件工具与知识库工具，由模型自主决定调用。"""
    import data_agent

    tool_names = {tool.name for tool in data_agent.TOOLS}
    assert {"list_files", "read_file", "search_file_content", "analyze_dataset", "search_knowledge"} <= tool_names
    assert data_agent.get_agent() is data_agent.agent
