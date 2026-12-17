"""列出律师提交的反馈（按时间顺序）：审核页的字段反馈，以及页头「意见反馈」按钮提交的意见反馈（#324）。

用法（在 backend/ 目录下）：
    python scripts/list_feedback.py [checkpoint 库路径] [--run RUN_ID]
库路径默认取环境变量 CHECKPOINT_DB_PATH，未设置时为 data/checkpoints.sqlite。
Docker 部署时：docker compose exec backend python scripts/list_feedback.py
给 --run 时只列该会话的字段反馈与意见反馈。

反馈与案件数据同库，超过 CASE_RETENTION_DAYS 会随案件一起被清除，请在保留期内查看。
文字说明可能含案件内容，查看后不要复制到 issue / 聊天记录里。
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import feedback_records as fr  # noqa: E402
from app.services.feedback_digest import BEIJING  # noqa: E402


def _ts(created_at: float) -> str:
    return datetime.fromtimestamp(created_at, BEIJING).strftime("%Y-%m-%d %H:%M")


def _print_field(rows: list[fr.FieldFeedback]) -> None:
    if not rows:
        print("暂无反馈。")
        return
    print(f"共 {len(rows)} 条反馈\n")
    for r in rows:
        print(
            f"{_ts(r.created_at)}  会话 {r.run_id[:8]}  {r.field_key or '（整体）'}  "
            f"[{fr.FIELD_CATEGORY_LABELS.get(r.category, r.category)}]"
        )
        if r.comment:
            print(f"    {r.comment}")


def _print_general(rows: list[fr.GeneralFeedback]) -> None:
    if not rows:
        print("暂无意见反馈。")
        return
    print(f"共 {len(rows)} 条意见反馈\n")
    for r in rows:
        print(
            f"{_ts(r.created_at)}  [{fr.GENERAL_CATEGORY_LABELS.get(r.category, r.category)}]  "
            f"步骤 {fr.STEP_LABELS.get(r.step, r.step)}  账号 {r.username or '（未登录）'}  "
            f"会话 {r.run_id[:8] if r.run_id else '无'}"
        )
        for line in r.comment.splitlines():
            print(f"    {line}")


def main() -> int:
    parser = argparse.ArgumentParser(description="列出律师反馈")
    parser.add_argument(
        "db",
        nargs="?",
        default=os.getenv("CHECKPOINT_DB_PATH") or "data/checkpoints.sqlite",
    )
    parser.add_argument("--run", help="只看某个会话（run_id）的反馈")
    args = parser.parse_args()

    if not os.path.exists(args.db):
        print(f"找不到案件库：{args.db}")
        return 1
    # 只读打开，不影响正在运行的服务
    field_rows = fr.field_feedback(run_id=args.run, db_path=args.db)
    general_rows = fr.general_feedback(db_path=args.db)
    if args.run:
        general_rows = [r for r in general_rows if r.run_id == args.run]

    print("== 字段反馈（审核页） ==")
    _print_field(field_rows)
    print("\n== 意见反馈（页头按钮） ==")
    _print_general(general_rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
