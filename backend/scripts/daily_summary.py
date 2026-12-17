"""手动生成某天的运行小结（服务里每天会自动生成，见 app/services/daily_summary.py，#76）。

用法（在 backend/ 目录下）：
    python scripts/daily_summary.py [--date 2026-10-24] [--no-key-check] [--send-mail]
Docker 部署时：docker compose exec backend python scripts/daily_summary.py
不给 --date 时生成昨天（北京时间）；已存在的同日小结会被覆盖。小结不含案件内容。
默认只写小结文件、不发每日反馈汇总邮件（#324）；加 --send-mail 才按 backend/.env 的邮箱配置发送，
已发过的日期不重发，发不出的由服务每小时重试。
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.daily_summary import BEIJING, run_for  # noqa: E402
from app.services.feedback_digest import was_sent  # noqa: E402
from app.services.mailer import configured_mailer  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成某天的运行小结")
    parser.add_argument("--date", type=date.fromisoformat, help="日期 YYYY-MM-DD（默认昨天，北京时间）")
    parser.add_argument("--no-key-check", action="store_true", help="不检查 Key 连通性（不请求模型服务）")
    parser.add_argument(
        "--send-mail", action="store_true", help="同时发这一天的每日反馈汇总邮件（已发过的不重发）"
    )
    args = parser.parse_args(argv)
    day = args.date or datetime.now(BEIJING).date() - timedelta(days=1)
    mailer = configured_mailer() if args.send_mail else None
    path = run_for(day, with_key_check=not args.no_key_check, mailer=mailer)
    with open(path, encoding="utf-8") as f:
        print(f.read())
    print(f"已写入：{path}")
    if args.send_mail:
        if mailer is None:
            print("每日反馈汇总：没配发信邮箱（SMTP_HOST / FEEDBACK_MAIL_TO），未发送")
        elif was_sent(day):
            print("每日反馈汇总：已发送")
        else:
            print("每日反馈汇总：未发出（原因见上方警告），服务会每小时重试")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
