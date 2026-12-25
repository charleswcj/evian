"""评测用例的纯函数评分逻辑（不调用模型，可单元测试）。"""


def score_case(case: dict, answer: str, citations: list[str], tool_names: list[str]) -> dict:
    """按引用命中、关键词、工具调用与拒答要求计算单条用例得分。"""
    answer_lower = (answer or "").lower()
    citations = citations or []
    tool_names = tool_names or []

    must_refuse = bool(case.get("must_refuse"))
    if must_refuse:
        keywords = case.get("refuse_keywords") or ["无法", "未找到", "没有"]
        refuse_ok = any(keyword.lower() in answer_lower for keyword in keywords)
        return {
            "passed": refuse_ok,
            "refuse_ok": refuse_ok,
            "citation_hit": None,
            "keywords_ok": None,
            "tool_hit": None,
        }

    expected_files = case.get("expected_files") or []
    citation_hit = True
    if expected_files or case.get("citations_required"):
        if expected_files:
            citation_hit = any(
                any(filename.lower() in citation.lower() for citation in citations)
                for filename in expected_files
            )
        else:
            citation_hit = bool(citations)

    expected_keywords = case.get("expected_keywords") or []
    keywords_ok = True
    if expected_keywords:
        keywords_ok = any(keyword.lower() in answer_lower for keyword in expected_keywords)

    expected_tools = case.get("expect_tool_any") or []
    tool_hit = True
    if expected_tools:
        tool_hit = any(tool in tool_names for tool in expected_tools)

    forbidden_tools = case.get("must_not_tools") or []
    tool_discipline_ok = True
    if forbidden_tools:
        tool_discipline_ok = not any(tool in tool_names for tool in forbidden_tools)

    return {
        "passed": citation_hit and keywords_ok and tool_hit and tool_discipline_ok,
        "refuse_ok": None,
        "citation_hit": citation_hit,
        "keywords_ok": keywords_ok,
        "tool_hit": tool_hit,
        "tool_discipline_ok": tool_discipline_ok,
    }
