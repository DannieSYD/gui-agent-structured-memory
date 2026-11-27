"""Write a paired desktop experiment report, retaining exclusions and regressions."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import time

from examples.desktop_report import alive


def paired_test(wins, regressions):
    """Two-sided exact McNemar test on discordant binary outcome pairs."""
    discordant = wins + regressions
    if not discordant:
        return 1.0
    return min(1.0, 2 * sum(math.comb(discordant, k)
                           for k in range(min(wins, regressions) + 1)) / 2 ** discordant)


def response_diagnostics(root, rows):
    """Summarize recorded transport and token-limit evidence for completed episodes."""
    statuses = Counter()
    truncated_before_action = 0
    tool_errors = Counter()
    failed_tool_turns = 0
    for row in rows:
        trajectory_path = root / row["task"] / "trajectory.json"
        if trajectory_path.exists():
            trajectory = json.loads(trajectory_path.read_text())["extra_records"]["trajectory"]
            for turn in trajectory["chat_history"]:
                failed = [item for item in turn["tool_responses"] if item.get("ok") is False]
                failed_tool_turns += bool(failed)
                for item in failed:
                    error = item.get("error")
                    tool_errors[error.get("code", "unknown_error") if isinstance(error, dict)
                                else "unstructured_error"] += 1
        path = root / row["task"] / "api_requests.jsonl"
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            event = json.loads(line)
            if event["event"] == "api_attempt":
                statuses[str(event.get("status_code") or "transport_error")] += 1
            elif event["event"] == "model_response":
                truncated_before_action += event.get("finish_reason") == "length" and not event.get("tool_calls")
    return {"http_status_counts": dict(statuses),
            "token_limit_responses_without_tool_call": truncated_before_action,
            "failed_tool_calls": sum(tool_errors.values()),
            "failed_tool_turns": failed_tool_turns,
            "tool_error_codes": dict(tool_errors),
            "reasoning_tokens": sum(row.get("usage", {}).get("total", {})
                .get("completion_tokens_details", {}).get("reasoning_tokens", 0) for row in rows)}


def build_report(root):
    summary = json.loads((root / "summary.json").read_text())
    progress = json.loads((root / "progress.json").read_text())
    manifest = json.loads((root / "run_manifest.json").read_text())
    comparison = json.loads((root / "comparison.json").read_text())
    if hashlib.sha256((root / "library.json").read_bytes()).hexdigest() != manifest["library_sha256"]:
        raise ValueError("Library differs from the frozen experiment manifest")
    for name, digest in manifest["code_sha256"].items():
        path = root / "source_snapshot" / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Frozen source snapshot differs: " + name)
    all_names = summary["task_names"]
    seen = [row["task"] for row in summary["tasks"]]
    if len(set(seen)) != len(seen) or not set(seen).issubset(all_names):
        raise ValueError("Duplicate or unexpected task records")
    complete = progress["state"] == "finished" and set(seen) == set(all_names)
    primary = comparison["transfer"]["paired"]
    primary_count = primary["valid_pairs"]
    primary_summary = (
        f"非开发任务的有效同题配对：对照版 {primary['control_passed']}/{primary_count}，"
        f"经验库版 {primary['evolved_passed']}/{primary_count}；"
        f"新增通过 {len(primary['wins'])}，回退 {len(primary['regressions'])}。"
        if primary_count else "当前没有双方均有效的非开发任务配对，无法判断迁移收益。")
    lines = ["# OSExpert self-evolve 配对复测结果", "",
        "状态：" + ("全部任务已结束。" if complete else "运行中；以下为阶段性结果。"), "",
        primary_summary, "",
        "两组均使用 Kimi K3、50 次桌面动作、75 次模型迭代、4096 输出 token、900 秒 rollout、"
        "5 次额外 API 重试。每题相邻运行两组，先后次序固定随机化，VM 状态和缓存隔离。", "",
        "## 按预先声明的范围汇总", "",
        "| 范围 | 可评测题数/组 | 对照版：通过/有效 | 经验库版：通过/有效 | 同题有效配对 | 新增通过 | 回退 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for key, label in [("all_released", "完整发布集"), ("audited", "排除预声明五题"),
                       ("development", "开发任务（按预声明排除表）"), ("transfer", "非开发任务（按预声明排除表）")]:
        values = comparison[key]
        control, evolved, paired = (values[name] for name in ("control", "evolved", "paired"))
        lines.append(f"| {label} | {values['eligible_tasks']} | {control['passed']}/{control['valid']} | "
            f"{evolved['passed']}/{evolved['valid']} | {paired['valid_pairs']} | {len(paired['wins'])} | "
            f"{len(paired['regressions'])} |")
    paired = comparison["transfer"]["paired"]
    count = paired["valid_pairs"]
    effect = paired["net_successes"] / count if count else None
    p_value = paired_test(len(paired["wins"]), len(paired["regressions"])) if count else None
    released = comparison["all_released"]
    lines.extend(["", f"完整发布集已记录的基础设施错误：对照版 {released['control']['infrastructure_errors']} 次，"
        f"经验库版 {released['evolved']['infrastructure_errors']} 次；这些记录不计入模型成功率。",
        "", "主比较采用非开发、按评测前声明的五题排除表筛选且双方都有有效结果的同题配对。"
        "这不表示其余评分器均已验证无误；评测中新发现的评分问题保留原分数，单独诊断。",
        (f"观察到的配对通过率差为 {effect:+.1%}；精确 McNemar p={p_value:.4f}。"
         if effect is not None else "当前没有可用于主比较的有效配对，不能判断提升。"),
        "该检验是小样本探索性分析；回溯划分、分析者已看过全量 baseline，以及 teacher 收到的"
        "聚合超时通过信息，均限制泛化解释。提炼还保留了 Writer T5 在已知评分缺陷下的原始零分反馈，"
        "训练标签存在噪声。不能把正向差值或未显著直接解释为普遍提升/等价。", "",
        "## 主比较中的改进与回退", "",
        "新增通过：" + ("、".join(paired["wins"]) or "无"), "",
        "回退：" + ("、".join(paired["regressions"]) or "无"), "",
        "## 两组实际成本", "",
        "以下汇总全部已结束任务，包含开发题及评分排除题；进行中任务不计入表内。", "",
        "| 组别 | 任务 wall time（小时） | 模型及重试（分钟） | 重试等待（分钟） | 桌面步骤 | 逻辑模型请求 | prompt token | completion token | reasoning token | HTTP 503 / 429 | 无动作的 token 截断响应 | 失败工具调用 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
    diagnostics = {}
    for arm, label in [("control", "对照版"), ("evolved", "经验库版")]:
        rows = [row for row in summary["tasks"] if row["variant"] == arm]
        diagnostics[arm] = response_diagnostics(root, rows)
        api = lambda field: sum(row.get("api", {}).get(field, 0) for row in rows)
        tokens = lambda field: sum(row.get("usage", {}).get("total", {}).get(field, 0) for row in rows)
        lines.append(f"| {label} | {sum(row.get('seconds', 0) for row in rows) / 3600:.2f} | "
            f"{api('seconds') / 60:.1f} | {api('retry_wait_seconds') / 60:.1f} | "
            f"{sum(row.get('steps', 0) for row in rows)} | {api('requests')} | "
            f"{tokens('prompt_tokens')} | {tokens('completion_tokens')} | "
            f"{diagnostics[arm]['reasoning_tokens']} | {diagnostics[arm]['http_status_counts'].get('503', 0)} / "
            f"{diagnostics[arm]['http_status_counts'].get('429', 0)} | "
            f"{diagnostics[arm]['token_limit_responses_without_tool_call']} | "
            f"{diagnostics[arm]['failed_tool_calls']} |")
    lines.extend(["", "900 秒 rollout 包含 API 等待和重试。超时且有有效评分的记录按原协议保留；"
        "结合服务负担和推理 token 解释两组差异。这些计数不能直接分离服务端排队、prefill 和生成时间。"
        "表中重试等待取逻辑请求总时间减去 HTTP 尝试时间，包含退避等待及少量客户端处理开销，"
        "不是服务端排队时间。", "",
        "提炼成本另计；拒绝候选的成本不可删除。第一轮提炼未保存 token usage，"
        "因此完整训练 token 成本未知。新旧历史运行的服务负载不同，历史 baseline 不作为因果对照。", "",
        "## 逐题结果", "",
        "| 任务 | 开发/迁移 | 对照分数与状态 | 经验库分数与状态 | 评分审计说明 |",
        "| --- | --- | --- | --- | --- |"])
    indexed = {(row["variant"], row["original_task"]): row for row in summary["tasks"]}
    names = sorted({name.split("/", 1)[1] for name in all_names})
    for name in names:
        def cell(arm):
            row = indexed.get((arm, name))
            return f"{row.get('score')} / {row['status']}" if row else "未结束"
        fold = "开发" if name in summary["development_tasks"] else "迁移"
        lines.append(f"| {name} | {fold} | {cell('control')} | {cell('evolved')} | "
                     f"{summary['audit_exclusions'].get(name, '')} |")
    lines.extend(["", "## 评分诊断与运行限制", "",
        "模型只直接看到桌面步数预算，剩余 wall-clock/API 等待时间未显式反馈。"
        "超时后得分通过也不能证明 agent 已主动保存和调用 DONE；原生评分 postconfig 会尝试 Ctrl+S，"
        "但模态窗口仍可能阻止修改提交或保存。"])
    notes_path = root / "diagnostic_notes.md"
    if notes_path.exists():
        lines.extend(["", notes_path.read_text().strip()])
    lines.extend(["", "上述观察不改变预先声明的五题排除表、原始分数或胜负统计。"
        "这些评测盲点限制了从原始评分推断任务能力的范围，真实能力变化仍需独立验证。"])
    return "\n".join(lines) + "\n", {"complete": complete, "transfer_paired_effect": effect,
        "transfer_exact_mcnemar_p": p_value, "comparison": comparison,
        "response_diagnostics": diagnostics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--watch-pid", type=int,
                        help="Wait for this existing experiment process before writing its report")
    args = parser.parse_args()
    while args.watch_pid and alive(args.watch_pid):
        progress = json.loads((args.run_dir / "progress.json").read_text())
        if progress["state"] in {"finished", "interrupted"}:
            break
        time.sleep(10)
    markdown, details = build_report(args.run_dir)
    (args.run_dir / "comparison_report.md").write_text(markdown)
    (args.run_dir / "comparison_statistics.json").write_text(json.dumps(details, indent=2))
    print(json.dumps({"complete": details["complete"], "report": str(args.run_dir / "comparison_report.md")}))


if __name__ == "__main__":
    main()
