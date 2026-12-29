# 每日反馈汇总（#324）：从每日小结的 run_for / daily_loop 进入，注入假发信器（不发外部请求）、固定时钟、临时目录。
# 守着：标题与五个部分、字段反馈说明原文不出邮件也不进小结文件、7 天统计按不同会话去重、没反馈照发、
# 未配置不发不报错、失败重试与 24 小时放弃、停机补写各自补发、日志不含邮件内容和密码。数据均为虚构
import asyncio
import json
import os
import re
import smtplib
import stat
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import ClassVar

import pytest

from app import config
from app.agent import checkpoint
from app.services import daily_summary as ds
from app.services import feedback_digest as fd
from app.services import run_log
from app.services.mailer import configured_mailer
from scripts import daily_summary as cli

DAY = date(2026, 10, 24)
BJ = ds.BEIJING
SEND_TIME = datetime(2026, 10, 25, 9, 0, tzinfo=BJ)
# 有特征、在邮件和小结的正常内容里不可能巧合出现的说明原文
FIELD_COMMENT = "被告应为虚构梧桐置业有限公司，欠款柒拾玖万叁仟元"
GENERAL_COMMENT = "审核页找不到下载按钮\n- 第二行也要保留"
PASSWORD = "虚构口令-Pa55-word"
RUNS = ["1" * 32, "2" * 32, "3" * 32]


class FakeMailer:
    """记下每封邮件；fail_when(subject) 为真时抛连接失败。"""

    def __init__(self, fail_when=lambda subject: False):
        self.sent: list[tuple[str, str]] = []
        self.attempts: list[str] = []
        self.fail_when = fail_when

    def send(self, subject: str, body: str) -> None:
        self.attempts.append(subject)
        if self.fail_when(subject):
            raise ConnectionRefusedError(f"拒绝连接 {body[:20]}")
        self.sent.append((subject, body))


@pytest.fixture(autouse=True)
def quiet_run(monkeypatch):
    """不检查 Key（会发外部请求）；运行日志里放一行，小结有内容可读。"""
    monkeypatch.setattr(ds, "check_keys", list)
    with open(run_log.RUN_LOG_PATH, "w", encoding="utf-8") as f:
        f.write(json.dumps({"ts": "2026-10-24T02:00:00+00:00", "event": "run_start", "run_id": "r1"}) + "\n")


def _at(monkeypatch, when: datetime, coro_fn):
    """以 when 为提交时间写入一条反馈。"""
    with monkeypatch.context() as m:
        m.setattr(checkpoint, "time", SimpleNamespace(time=lambda: when.timestamp()))
        asyncio.run(coro_fn())


def _field(monkeypatch, when, run_id, field_key="defendant_name", category="wrong_value"):
    _at(monkeypatch, when, lambda: checkpoint.save_feedback(run_id, field_key, category, FIELD_COMMENT))


def _general(monkeypatch, when, run_id=None, category="hard_to_use"):
    _at(monkeypatch, when,
        lambda: checkpoint.save_general_feedback(category, "review", "lawyer01", run_id, GENERAL_COMMENT))


def _summary_text(day=DAY) -> str:
    with open(ds.summary_path(day), encoding="utf-8") as f:
        return f.read()


def _section(body: str, title_start: str) -> str:
    """邮件正文里以 title_start 开头的那一部分（到下一个「X、」部分为止）。"""
    for part in re.split(r"\n\n(?=[一二三四五]、)", body):
        if part.startswith(title_start):
            return part.rstrip("\n")
    raise AssertionError(f"邮件里没有「{title_start}」部分：\n{body}")


def _bj(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=BJ)


def _loop(clock_times, mailer):
    """跑 daily_loop：每轮取下一个时刻，时刻用完就停。"""
    times = iter(clock_times)

    class Stop(Exception):
        pass

    def clock():
        try:
            return next(times)
        except StopIteration:
            raise Stop from None

    with pytest.raises(Stop):
        asyncio.run(ds.daily_loop(interval_s=0, mailer=mailer, clock=clock))


def test_digest_has_subject_and_five_parts_without_field_comments(monkeypatch):
    _general(monkeypatch, _bj(DAY, 10, 15), run_id=RUNS[0], category="bug")
    _general(monkeypatch, _bj(DAY - timedelta(days=1), 23, 59))  # 前一天的不算进当天
    # 当天字段反馈：同一会话同一字段反复提交三次、另一会话同一字段一次、第三个会话整体反馈一次
    for minute in (1, 2, 3):
        _field(monkeypatch, _bj(DAY, 11, minute), RUNS[0])
    _field(monkeypatch, _bj(DAY, 12), RUNS[1])
    _field(monkeypatch, _bj(DAY, 13), RUNS[2], field_key=None, category="other")
    # 近 7 天里更早的：6 天前算进统计（不进当天列表），7 天前不算
    _field(monkeypatch, _bj(DAY - timedelta(days=6), 9), RUNS[2])
    _field(monkeypatch, _bj(DAY - timedelta(days=7), 9), "9" * 32)
    _field(monkeypatch, _bj(DAY - timedelta(days=7), 9), "8" * 32, field_key="contract_no")

    mailer = FakeMailer()
    ds.run_for(DAY, with_key_check=False, mailer=mailer, now=SEND_TIME)

    ((subject, body),) = mailer.sent
    assert subject == "[起诉状系统反馈] 每日反馈汇总 2026-10-24"
    assert _section(body, "一、需要关注") == "一、需要关注\n- 无"
    assert _summary_text().rstrip("\n") in _section(body, "二、运行小结")

    general = _section(body, "三、意见反馈")
    assert "共 1 条" in general
    assert "10:15 [功能异常] 步骤：核对信息；账号：lawyer01；会话：" + RUNS[0] in general
    assert "    审核页找不到下载按钮\n    - 第二行也要保留" in general  # 原文逐行缩进保留

    field = _section(body, "四、字段反馈")
    assert "共 5 条" in field
    assert "11:01 defendant_name [内容错误] 会话 11111111" in field
    assert "13:00 （整体） [其他] 会话 33333333" in field
    assert RUNS[0] not in field  # 只给会话号前 8 位

    stats = _section(body, "五、近 7 天字段反馈统计")
    assert "2026-10-18 至 2026-10-24" in stats
    assert stats.splitlines()[1:] == [
        "字段 | 分类 | 会话数",
        "defendant_name | 内容错误 | 3",  # 会话 1（三次只算一次）、2、3（6 天前）；7 天前的不算
        "（整体） | 其他 | 1",
    ]
    assert "contract_no" not in body

    # 字段反馈说明原文不出邮件；磁盘小结文件不含任何反馈原文
    for secret in (FIELD_COMMENT, "梧桐置业", "柒拾玖万"):
        assert secret not in body
    summary = _summary_text()
    for secret in (FIELD_COMMENT, "梧桐置业", "审核页找不到下载按钮", "defendant_name", "lawyer01"):
        assert secret not in summary


def test_summary_alerts_lead_the_digest(monkeypatch):
    monkeypatch.setattr(config, "ALERT_MAX_NODE_ERRORS", 0)
    with open(run_log.RUN_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": "2026-10-24T03:00:00+00:00", "event": "node", "outcome": "error",
                            "error_category": "internal"}) + "\n")
    mailer = FakeMailer()
    ds.run_for(DAY, with_key_check=False, mailer=mailer, now=SEND_TIME)
    ((_, body),) = mailer.sent
    assert _section(body, "一、需要关注") == "一、需要关注\n- 分析中断 1 次，超过 0 次"


def test_sent_even_without_feedback_and_not_twice():
    mailer = FakeMailer()
    ds.run_for(DAY, with_key_check=False, mailer=mailer, now=SEND_TIME)
    ((_, body),) = mailer.sent
    for title in ("三、意见反馈", "四、字段反馈", "五、近 7 天字段反馈统计"):
        assert _section(body, title).endswith("- 无")
    # 手动重新生成同一天：已发过的不重发
    ds.run_for(DAY, with_key_check=False, mailer=mailer, now=SEND_TIME + timedelta(hours=2))
    assert len(mailer.sent) == 1


def test_unconfigured_mail_only_writes_file(caplog, monkeypatch):
    # conftest 已清掉 SMTP_HOST / 收件人：服务循环不发信、不报错、不留发送状态
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    _loop([SEND_TIME], None)
    assert os.path.exists(ds.summary_path(DAY))
    assert not os.path.exists(os.path.normpath(config.DAILY_SUMMARY_DIR) + "_mail")
    assert "反馈汇总" not in caplog.text


def test_failed_digest_retried_hourly_then_given_up_and_reported(caplog, monkeypatch):
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    mailer = FakeMailer(fail_when=lambda subject: subject.endswith("2026-10-24"))
    hours = [SEND_TIME + timedelta(hours=h) for h in range(26)]  # 10-25 09:00 起每小时一轮，到 10-26 10:00
    _loop(hours + [_bj(date(2026, 10, 27), 9), _bj(date(2026, 10, 28), 9)], mailer)

    attempts = [s for s in mailer.attempts if s.endswith("2026-10-24")]
    assert len(attempts) == 24  # 写好即发 1 次 + 之后每小时重试 23 次；首次失败满 24 小时放弃
    assert [s[-10:] for s, _ in mailer.sent] == ["2026-10-25", "2026-10-26", "2026-10-27"]
    # 10-26 08:00 发 10-25 时 10-24 还在重试；放弃后的下一封（10-26）写明放弃，再下一封不再重复
    sections = [_section(body, "一、需要关注") for _, body in mailer.sent]
    assert "2026-10-24 的每日反馈汇总还没发出（已失败 24 次，仍在重试）" in sections[0]
    assert "2026-10-24 的每日反馈汇总 24 小时内没能发出，已放弃重试" in sections[1]
    assert "2026-10-24" not in sections[2]

    assert "每日反馈汇总 2026-10-24 发送失败（第 1 次）：ConnectionRefusedError" in caplog.text
    assert "每日反馈汇总 2026-10-24 24 小时内没能发出，已放弃重试" in caplog.text
    assert "拒绝连接" not in caplog.text  # 异常原文（带邮件开头）不进日志

    state_dir = os.path.normpath(config.DAILY_SUMMARY_DIR) + "_mail"
    assert stat.S_IMODE(os.stat(state_dir).st_mode) == 0o700
    for name in os.listdir(state_dir):
        assert stat.S_IMODE(os.stat(os.path.join(state_dir, name)).st_mode) == 0o600
    # 小结文件照写，与发送状态分开
    assert os.path.exists(ds.summary_path(DAY))


def test_still_retrying_dates_listed_as_unsent(monkeypatch):
    # 停机后同一轮补写两天：前一天发不出、后一天发出，后一天的「需要关注」写明前一天还没发出
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    os.makedirs(config.DAILY_SUMMARY_DIR)
    open(ds.summary_path(date(2026, 10, 22)), "w").close()
    mailer = FakeMailer(fail_when=lambda subject: subject.endswith("2026-10-23"))
    _loop([SEND_TIME], mailer)
    ((subject, body),) = mailer.sent
    assert subject.endswith("2026-10-24")
    assert "2026-10-23 的每日反馈汇总还没发出（已失败 1 次，仍在重试）" in _section(body, "一、需要关注")


def test_backfilled_days_each_sent(monkeypatch):
    # 10-22 的小结在配邮箱前写过（没有发送记录，不补发）；服务停到 10-26 09:00：10-23 至 10-25 逐日补写、各发一封
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    os.makedirs(config.DAILY_SUMMARY_DIR)
    open(ds.summary_path(date(2026, 10, 22)), "w").close()
    mailer = FakeMailer()
    _loop([_bj(date(2026, 10, 26), 9), _bj(date(2026, 10, 26), 10)], mailer)
    assert [s for s, _ in mailer.sent] == [
        "[起诉状系统反馈] 每日反馈汇总 2026-10-23",
        "[起诉状系统反馈] 每日反馈汇总 2026-10-24",
        "[起诉状系统反馈] 每日反馈汇总 2026-10-25",
    ]


class FakeSMTP:
    """顶替 smtplib.SMTP / SMTP_SSL：记录调用，不连网络。"""

    instances: ClassVar[list["FakeSMTP"]] = []
    fail_login = False
    # send_message 的返回值：至少一个收件人被接受时，smtplib 不抛异常、只返回被拒的收件人
    refused: ClassVar[dict] = {}

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.ssl = host, port, context is not None
        self.calls: list[str] = []
        self.messages = []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, username, password):
        self.calls.append(f"login:{username}")
        if FakeSMTP.fail_login:
            raise smtplib.SMTPAuthenticationError(535, f"bad credentials {password}".encode())

    def send_message(self, msg):
        self.messages.append(msg)
        return dict(FakeSMTP.refused)


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.instances, FakeSMTP.fail_login, FakeSMTP.refused = [], False, {}
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.invalid")
    monkeypatch.setattr(config, "SMTP_USERNAME", "digest@example.invalid")
    monkeypatch.setattr(config, "SMTP_PASSWORD", PASSWORD)
    monkeypatch.setattr(config, "SMTP_FROM", "digest@example.invalid")
    monkeypatch.setattr(config, "FEEDBACK_MAIL_TO", ["dev1@example.invalid", "dev2@example.invalid"])
    return FakeSMTP


@pytest.mark.parametrize("port, starttls", [(465, False), (587, True)])
def test_configured_smtp_sends_plain_utf8(smtp, monkeypatch, port, starttls):
    # 服务循环按配置取 SMTP 发信器
    monkeypatch.setattr(config, "SMTP_PORT", port)
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    _loop([SEND_TIME], None)
    (conn,) = smtp.instances
    assert conn.port == port and (("starttls" in conn.calls) == starttls)
    assert conn.calls[-1] == "login:digest@example.invalid"
    (msg,) = conn.messages
    assert msg["Subject"] == "[起诉状系统反馈] 每日反馈汇总 2026-10-24"
    assert msg["To"] == "dev1@example.invalid, dev2@example.invalid"
    assert msg.get_content_type() == "text/plain" and msg.get_content_charset() == "utf-8"
    assert "二、运行小结" in msg.get_content()


def test_mail_switch_off_disables_sending(smtp, monkeypatch):
    monkeypatch.setattr(config, "FEEDBACK_MAIL_ENABLED", False)
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    _loop([SEND_TIME], None)
    assert smtp.instances == []
    assert os.path.exists(ds.summary_path(DAY))


def test_failure_log_has_no_mail_content_or_password(smtp, monkeypatch, caplog):
    smtp.fail_login = True
    _general(monkeypatch, _bj(DAY, 10))
    path = ds.run_for(DAY, with_key_check=False, mailer=configured_mailer(), now=SEND_TIME)  # 发信失败不抛异常
    assert os.path.exists(path)
    assert "每日反馈汇总 2026-10-24 发送失败（第 1 次）：SMTPAuthenticationError" in caplog.text
    for secret in (PASSWORD, "审核页找不到下载按钮", "运行小结", "dev1@example.invalid"):
        assert secret not in caplog.text
    # 发送状态里也只有时间与次数
    state_dir = os.path.normpath(config.DAILY_SUMMARY_DIR) + "_mail"
    (name,) = os.listdir(state_dir)
    with open(os.path.join(state_dir, name), encoding="utf-8") as f:
        state = json.load(f)
    assert state["failures"] == 1 and PASSWORD not in json.dumps(state, ensure_ascii=False)


def test_old_send_states_purged_with_summaries(monkeypatch):
    monkeypatch.setattr(config, "RUN_LOG_RETENTION_DAYS", 30)
    mailer = FakeMailer(fail_when=lambda s: True)
    ds.run_for(date(2026, 9, 1), with_key_check=False, mailer=mailer, now=_bj(date(2026, 9, 2), 9))
    state_dir = os.path.normpath(config.DAILY_SUMMARY_DIR) + "_mail"
    assert os.listdir(state_dir) == ["2026-09-01.json"]
    ds.run_for(DAY, with_key_check=False, mailer=FakeMailer(), now=SEND_TIME)
    assert os.listdir(state_dir) == ["2026-10-24.json"]



# ── 文件已写、发送没有结果（进程被杀 / 记不下状态）也不能静默丢一天（#326 第 1 轮评审第 1 条）


class Killed(BaseException):
    """模拟发信途中进程被杀：不是 Exception，send_day 接不住。"""


class KillMailer:
    def send(self, subject, body):
        raise Killed


def test_killed_while_sending_is_resent_next_round(monkeypatch):
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    with pytest.raises(Killed):
        _loop([SEND_TIME], KillMailer())
    assert os.path.exists(ds.summary_path(DAY))  # 小结文件已写，due_days 不会再算这一天
    mailer = FakeMailer()
    _loop([SEND_TIME + timedelta(hours=1)], mailer)  # 重启后的下一轮补发
    assert [s for s, _ in mailer.sent] == ["[起诉状系统反馈] 每日反馈汇总 2026-10-24"]


def test_interrupted_send_given_up_after_24h_and_reported_once(monkeypatch):
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    with pytest.raises(Killed):
        _loop([SEND_TIME], KillMailer())
    # 服务停到 10-26 09:00 才恢复：从首次尝试起已满 24 小时，放弃、不再发；之后两封照常
    mailer = FakeMailer()
    _loop([_bj(date(2026, 10, 26), 9), _bj(date(2026, 10, 27), 9)], mailer)
    assert not [s for s in mailer.attempts if s.endswith("2026-10-24")]
    assert [s[-10:] for s, _ in mailer.sent] == ["2026-10-25", "2026-10-26"]
    sections = [_section(body, "一、需要关注") for _, body in mailer.sent]
    assert "2026-10-24 的每日反馈汇总发送中断、未确认发出，24 小时内没能补发，已放弃重试" in sections[0]
    assert "2026-10-24" not in sections[1]
    assert "已失败 0 次" not in "".join(body for _, body in mailer.sent)


def test_interrupted_send_listed_as_unconfirmed_while_retrying(monkeypatch):
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    os.makedirs(config.DAILY_SUMMARY_DIR)
    open(ds.summary_path(date(2026, 10, 22)), "w").close()
    # 停机后同一轮补写 10-23、10-24：10-23 发信途中进程被杀
    with pytest.raises(Killed):
        _loop([SEND_TIME], KillMailer())
    # 重启后 10-23 重试仍发不出（连接失败），10-24 照常发出，「需要关注」写明 10-23 还没发出
    mailer = FakeMailer(fail_when=lambda subject: subject.endswith("2026-10-23"))
    _loop([SEND_TIME + timedelta(minutes=5)], mailer)
    ((subject, body),) = mailer.sent
    assert subject.endswith("2026-10-24")
    assert "2026-10-23 的每日反馈汇总还没发出（已失败 1 次，仍在重试）" in _section(body, "一、需要关注")


def _broken_save(*_a, **_k):
    raise OSError("No space left on device 虚构")


@pytest.mark.parametrize("mail_ok", [False, True], ids=["发信失败", "发信成功"])
def test_state_write_failure_never_breaks_summary(monkeypatch, caplog, mail_ok):
    # 记发送状态时磁盘满：run_for 不抛异常，小结清理照常，同一轮后续补写的日期照发，日志只有异常类型
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    monkeypatch.setattr(config, "RUN_LOG_RETENTION_DAYS", 30)
    os.makedirs(config.DAILY_SUMMARY_DIR)
    open(ds.summary_path(date(2026, 10, 22)), "w").close()
    stale = ds.summary_path(date(2020, 1, 1))
    open(stale, "w").close()
    monkeypatch.setattr(fd, "_save", _broken_save)
    mailer = FakeMailer(fail_when=lambda subject: not mail_ok and subject.endswith("2026-10-23"))
    _loop([SEND_TIME], mailer)
    assert [s[-10:] for s, _ in mailer.sent] == (["2026-10-23", "2026-10-24"] if mail_ok else ["2026-10-24"])
    assert not os.path.exists(stale)  # purge_old 照常执行
    assert "OSError" in caplog.text
    assert "No space" not in caplog.text and "虚构" not in caplog.text
    # 没发出又记不下状态：不会重试也不会提醒，要用 ERROR 级别让维护者在日志里看得到
    errors = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    if mail_ok:
        assert errors == []
    else:
        assert errors == ["每日反馈汇总 2026-10-23 没发出，且记不下发送状态：不会重试，也不会在下一封邮件里提醒"]
    assert "每日小结生成失败" not in caplog.text


def test_one_bad_day_does_not_stop_retrying_others(monkeypatch, caplog):
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    os.makedirs(config.DAILY_SUMMARY_DIR)
    open(ds.summary_path(date(2026, 10, 22)), "w").close()
    _loop([SEND_TIME], FakeMailer(fail_when=lambda s: True))  # 10-23、10-24 都发不出
    # 10-23 的状态文件被改坏（时间读不出来）
    path = os.path.join(os.path.normpath(config.DAILY_SUMMARY_DIR) + "_mail", "2026-10-23.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"failures": 1, "attempted_at": "坏时间"}, f)
    mailer = FakeMailer()
    _loop([SEND_TIME + timedelta(hours=1)], mailer)
    assert [s[-10:] for s, _ in mailer.sent] == ["2026-10-24"]
    assert "每日反馈汇总 2026-10-23 重试出错：ValueError" in caplog.text


# ── 手动重新生成小结的脚本默认不发信（#326 第 1 轮评审第 2 条）


CLI_NOW = _bj(date(2026, 10, 25), 10)


def _mail_dir_exists() -> bool:
    return os.path.exists(os.path.normpath(config.DAILY_SUMMARY_DIR) + "_mail")


def test_cli_does_not_send_mail_by_default(smtp):
    # 重新生成已有的小结（没有发送状态：配邮箱前写的 / 从备份恢复的）默认不发
    os.makedirs(config.DAILY_SUMMARY_DIR)
    open(ds.summary_path(DAY), "w").close()
    assert cli.main(["--date", "2026-10-24", "--no-key-check"], now=CLI_NOW) == 0
    assert "运行小结 2026-10-24" in _summary_text()
    assert smtp.instances == []
    assert not _mail_dir_exists()


def test_cli_send_mail_sends_once(smtp, capsys):
    os.makedirs(config.DAILY_SUMMARY_DIR)
    open(ds.summary_path(DAY), "w").close()
    assert cli.main(["--date", "2026-10-24", "--no-key-check", "--send-mail"], now=CLI_NOW) == 0
    assert [m["Subject"] for c in smtp.instances for m in c.messages] == [
        "[起诉状系统反馈] 每日反馈汇总 2026-10-24"]
    assert "每日反馈汇总：已发送" in capsys.readouterr().out
    cli.main(["--date", "2026-10-24", "--no-key-check", "--send-mail"], now=CLI_NOW)  # 已发过的不重发
    assert sum(len(c.messages) for c in smtp.instances) == 1


def _sent_days(smtp) -> list[str]:
    return [m["Subject"][-10:] for c in smtp.instances for m in c.messages]


def test_cli_writing_day_service_still_owes_sends_it(smtp, monkeypatch):
    # 8 点前手动跑脚本（不带 --send-mail）替服务写出了昨天：这一天照常发，不能因为服务看到文件已在就丢了
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    os.makedirs(config.DAILY_SUMMARY_DIR)
    open(ds.summary_path(date(2026, 10, 23)), "w").close()
    assert cli.main(["--no-key-check"], now=_bj(date(2026, 10, 25), 7, 30)) == 0
    _loop([_bj(date(2026, 10, 25), 9), _bj(date(2026, 10, 25), 10), _bj(date(2026, 10, 26), 9)], None)
    assert _sent_days(smtp) == ["2026-10-24", "2026-10-25"]


def test_cli_regenerating_existing_or_old_day_does_not_send(smtp, monkeypatch):
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    os.makedirs(config.DAILY_SUMMARY_DIR)
    open(ds.summary_path(date(2026, 10, 23)), "w").close()
    open(ds.summary_path(DAY), "w").close()  # 已有小结、没有发送状态
    assert cli.main(["--date", "2026-10-24", "--no-key-check"], now=CLI_NOW) == 0
    assert cli.main(["--date", "2026-10-01", "--no-key-check"], now=CLI_NOW) == 0  # 很旧、服务早已不补的日期
    assert smtp.instances == []
    assert not _mail_dir_exists()


def test_cli_owed_day_without_smtp_only_writes_file(monkeypatch, capsys):
    # conftest 已清掉 SMTP 配置：替服务写出的那一天也只写文件、不报错、不提示发信
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    assert cli.main(["--no-key-check"], now=_bj(date(2026, 10, 25), 7, 30)) == 0
    assert os.path.exists(ds.summary_path(DAY))
    assert not _mail_dir_exists()
    assert "每日反馈汇总" not in capsys.readouterr().out


@pytest.mark.parametrize("day", ["2026-10-25", "2026-10-26"])
def test_cli_rejects_today_or_later(smtp, capsys, day):
    assert cli.main(["--date", day, "--no-key-check", "--send-mail"], now=CLI_NOW) != 0
    assert not os.path.exists(ds.summary_path(date.fromisoformat(day)))
    assert smtp.instances == [] and not _mail_dir_exists()
    assert "还没过完" in capsys.readouterr().out


def test_partly_refused_recipients_count_as_failure_and_retry(smtp, monkeypatch, caplog):
    # 部分收件人被拒（smtplib 不抛异常，只返回被拒名单）：不能记成已发送，下一轮重试；日志不含收件人地址
    monkeypatch.setattr(config, "DAILY_SUMMARY_HOUR", 8)
    smtp.refused = {"dev2@example.invalid": (450, b"mailbox busy dev2@example.invalid")}
    _loop([SEND_TIME], None)
    state_path = os.path.join(os.path.normpath(config.DAILY_SUMMARY_DIR) + "_mail", "2026-10-24.json")
    with open(state_path, encoding="utf-8") as f:
        state = json.load(f)
    assert state["failures"] == 1 and not state.get("sent_at")
    assert "每日反馈汇总 2026-10-24 发送失败（第 1 次）：SMTPRecipientsRefused" in caplog.text

    smtp.refused = {}
    _loop([SEND_TIME + timedelta(hours=1)], None)
    assert sum(len(c.messages) for c in smtp.instances) == 2  # 重试时整封重发
    with open(state_path, encoding="utf-8") as f:
        assert json.load(f).get("sent_at")
    assert "dev2@example.invalid" not in caplog.text and "dev1@example.invalid" not in caplog.text
