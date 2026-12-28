"""线上案件快照 → 抽取质量信号报告（#74）：律师改得最多的字段、静默错误、状态 / 通道 / confidence 与改动率、断点选择、就绪度；
系统和律师都留空的字段；定稿收到多少件、各字段「可能在 Word 里改过」的次数（#455）；
审核时长与「点开材料后是否修改」另按 run_id 读运行日志（#244）。

报告只有字段 key、类别与计数，不含任何取值，可以把汇总数字贴到 issue。各项口径写在报告里。
只读快照，不往里写。某一件的快照或定稿损坏、读不出的，跳过并在报告里写明件数，其余照常统计。

用法（在服务器上，用当前部署的代码）：
    docker compose exec backend python scripts/snapshot_quality.py /srv/backend/data/snapshots
    docker compose exec backend python scripts/snapshot_quality.py /srv/backend/data/snapshots --since 2026-11-12
运行日志默认取 RUN_LOG_PATH（容器里是 /srv/backend/data/run_log.jsonl），按天切分出的旧日志一并读取；
别处的日志用 --run-log 指定。
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.case_eval.snapshot_quality import load_cases, load_review_logs, render, summarize  # noqa: E402

_CST = timezone(timedelta(hours=8))


def main() -> None:
    parser = argparse.ArgumentParser(description="线上案件快照的抽取质量信号报告")
    parser.add_argument("snapshots", help="快照目录（服务器容器里是 /srv/backend/data/snapshots）")
    parser.add_argument("--since", help="只统计这天（含）以后开始分析的案件，格式 YYYY-MM-DD")
    parser.add_argument("--out", help="报告另存到这个文件（默认只打印）")
    parser.add_argument("--run-log", help="运行日志路径（默认取 RUN_LOG_PATH）；按天切分出的旧日志一并读取")
    args = parser.parse_args()

    unreadable: list[str] = []
    cases = load_cases(args.snapshots, unreadable)
    if args.since:
        start = datetime.strptime(args.since, "%Y-%m-%d").replace(tzinfo=_CST).timestamp()
        cases = [c for c in cases if (c.get("started_at") or 0) >= start]
    logs = load_review_logs({c["run_id"] for c in cases if c.get("run_id")}, args.run_log)
    report = render(summarize(cases, logs, len(unreadable)))
    print(report)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(report)


if __name__ == "__main__":
    main()
