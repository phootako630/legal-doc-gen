"""手动生成某天的运行小结（服务里每天会自动生成，见 app/services/daily_summary.py，#76）。

用法（在 backend/ 目录下）：
    python scripts/daily_summary.py [--date 2026-10-24] [--no-key-check] [--send-mail]
Docker 部署时：docker compose exec backend python scripts/daily_summary.py
不给 --date 时生成昨天（北京时间）；已存在的同日小结会被覆盖。小结不含案件内容。今天及以后的日期不生成。
每日反馈汇总邮件（#324）：
- 重新生成已有的小结、或服务早已不补的旧日期：默认只写文件、不发；加 --send-mail 才按 backend/.env 的邮箱配置发送；
- 替服务写出它还没写的那一天（如 8 点前手动跑昨天）：配了邮箱就照常发，否则服务看到文件已在、这一天就永远不发了。
  与服务循环恰好同时写这一天时可能多发一封（「至少发一次」）。
已发过的日期不重发，发不出的由服务每小时重试。
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config  # noqa: E402
from app.services.daily_summary import BEIJING, due_days, run_for  # noqa: E402
from app.services.feedback_digest import was_sent  # noqa: E402
from app.services.mailer import configured_mailer  # noqa: E402


def main(argv: list[str] | None = None, now: datetime | None = None) -> int:
    """now 供测试固定时钟（北京时间）。"""
    parser = argparse.ArgumentParser(description="生成某天的运行小结")
    parser.add_argument("--date", type=date.fromisoformat, help="日期 YYYY-MM-DD（默认昨天，北京时间）")
    parser.add_argument("--no-key-check", action="store_true", help="不检查 Key 连通性（不请求模型服务）")
    parser.add_argument(
        "--send-mail", action="store_true", help="同时发这一天的每日反馈汇总邮件（已发过的不重发）"
    )
    args = parser.parse_args(argv)
    now = (now or datetime.now(BEIJING)).astimezone(BEIJING)
    day = args.date or now.date() - timedelta(days=1)
    if day >= now.date():
        print(f"{day.isoformat()} 还没过完，不能生成小结；当天的小结由服务在次日 {config.DAILY_SUMMARY_HOUR} 点后生成")
        return 2
    # 替服务写出它还欠着的那一天：照常发，免得服务看到文件已在就不再写、也不再发
    takes_over = day in due_days(now, by_hour=False)
    mailer = configured_mailer() if args.send_mail or takes_over else None
    path = run_for(day, with_key_check=not args.no_key_check, mailer=mailer, now=now)
    with open(path, encoding="utf-8") as f:
        print(f.read())
    print(f"已写入：{path}")
    if args.send_mail or mailer is not None:
        if mailer is None:
            print("每日反馈汇总：没配发信邮箱（SMTP_HOST / FEEDBACK_MAIL_TO），未发送")
        elif was_sent(day):
            print("每日反馈汇总：已发送")
        else:
            print("每日反馈汇总：未发出（原因见上方警告），服务会每小时重试")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
