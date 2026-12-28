"""Phase 1 基线评测：对工作区文件问答执行 golden cases，输出通过率/引用命中/耗时/Token。"""

import argparse
import json
import shutil
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import data_agent as da  # noqa: E402
from agent.tools import file_tools  # noqa: E402
from app import build_reply  # noqa: E402
from eval.scorer import score_case  # noqa: E402

EVAL_DIR_NAME = "eval_phase1"
CORPUS_DIR = PROJECT_ROOT / "samples" / "eval_corpus"


def prepare_corpus() -> None:
    """把评测语料复制到数据工作区固定目录。"""
    target = file_tools.resolve_path(EVAL_DIR_NAME)
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    for source in CORPUS_DIR.iterdir():
        if source.is_file():
            shutil.copy2(source, target / source.name)


def extract_tool_names(messages: list) -> list[str]:
    """收集本轮实际调用过的工具名（排除内部结构化输出）。"""
    names = []
    for msg in messages:
        if type(msg).__name__ != "AIMessage":
            continue
        for tool_call in getattr(msg, "tool_calls", None) or []:
            name = tool_call.get("name", "")
            if name and name != da.ResponseFormat.__name__:
                names.append(name)
    return names


def extract_tokens(messages: list) -> int:
    """汇总模型消息的 token 用量。"""
    total = 0
    for msg in messages:
        usage = getattr(msg, "usage_metadata", None) or {}
        total += int(usage.get("total_tokens", 0) or 0)
    return total


def run_case(case: dict) -> dict:
    """执行单条评测用例。"""
    question = case["question"]
    expected_files = case.get("expected_files") or []
    if expected_files:
        # 模拟前端上传文件后自动拼接的附件前缀
        question = f"已上传文件：eval_phase1/{expected_files[0]}\n{question}"
    elif "eval_phase1" in question:
        question = question + "（文件位于 eval_phase1 目录）"
    thread_id = f"eval-{case['id']}-{uuid.uuid4().hex[:6]}"
    agent = da.get_agent()
    start = time.perf_counter()
    result = agent.invoke(
        {"messages": [{"role": "user", "content": question}]},
        config={"configurable": {"thread_id": thread_id}},
        context=da.Context(user_id="eval"),
    )
    latency = round(time.perf_counter() - start, 2)
    reply = build_reply(result.get("structured_response"), result.get("messages", []))
    tool_names = extract_tool_names(result.get("messages", []))
    score = score_case(case, reply["answer"], reply.get("citations", []), tool_names)
    return {
        "id": case["id"],
        "question": question,
        "answer": reply["answer"],
        "citations": reply.get("citations", []),
        "tools": tool_names,
        "passed": score["passed"],
        "details": score,
        "latency_s": latency,
        "tokens": extract_tokens(result.get("messages", [])),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default=str(PROJECT_ROOT / "eval" / "golden_cases.json"))
    parser.add_argument("--output", default=str(PROJECT_ROOT / "eval" / "reports" / "latest.json"))
    args = parser.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    prepare_corpus()

    results = []
    for case in cases:
        outcome = run_case(case)
        results.append(outcome)
        status = "PASS" if outcome["passed"] else "FAIL"
        print(
            f"[{status}] {outcome['id']} | tools={outcome['tools']} | "
            f"citations={outcome['citations']} | {outcome['latency_s']}s"
        )
        if not outcome["passed"]:
            print("   answer:", outcome["answer"][:160].replace("\n", " "))

    passed = sum(1 for item in results if item["passed"])
    with_citations = [item for item in results if not item["details"].get("refuse_ok")]
    citation_hits = sum(1 for item in with_citations if item["details"].get("citation_hit"))
    summary = {
        "total": len(results),
        "passed": passed,
        "pass_rate": round(passed / len(results), 3) if results else 0,
        "citation_rate": round(citation_hits / len(with_citations), 3) if with_citations else 0,
        "avg_latency_s": round(sum(item["latency_s"] for item in results) / len(results), 2) if results else 0,
        "total_tokens": sum(item["tokens"] for item in results),
    }
    report = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "model": da.claude_env.get("ANTHROPIC_MODEL", ""),
        "summary": summary,
        "cases": results,
    }
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=" * 60)
    print(json.dumps(summary, ensure_ascii=False))
    print("report:", output_path)


if __name__ == "__main__":
    main()
