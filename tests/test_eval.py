"""评测评分逻辑单元测试。"""

from eval.scorer import score_case


def test_score_case_passes_with_citation_and_tool():
    case = {
        "expected_files": ["员工手册_节选.md"],
        "expected_keywords": ["5 天", "5天"],
        "expect_tool_any": ["search_file_content", "read_file"],
        "citations_required": True,
    }
    score = score_case(
        case,
        "新员工满一年有 5 天年假。",
        ["eval_phase1/员工手册_节选.md:第4行"],
        ["search_file_content"],
    )
    assert score["passed"] is True


def test_score_case_fails_without_citation():
    case = {"expected_files": ["员工手册_节选.md"], "citations_required": True}
    score = score_case(case, "5 天。", [], ["read_file"])
    assert score["citation_hit"] is False
    assert score["passed"] is False


def test_score_case_refusal():
    case = {"must_refuse": True, "refuse_keywords": ["未找到", "没有"]}
    assert score_case(case, "手册中未找到远程办公规定。", [], ["search_file_content"])["passed"] is True
    assert score_case(case, "远程办公每周两天。", [], ["search_file_content"])["passed"] is False
