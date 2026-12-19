# 发信器：每日反馈汇总（#324）经这里发纯文本邮件。
#
# Mailer 是可替换的接口（测试注入假发信器，不发外部请求）；生产用标准库 smtplib 的 SmtpMailer：
# 端口 465 走 SSL 直连，其他端口先连上再 STARTTLS 升级，不支持不加密发信（密码不能明文过网）。
# 没配 SMTP_HOST 或收件人（或 FEEDBACK_MAIL_ENABLED=0）时 configured_mailer 返回 None，调用方只写文件、不报错。
# 出错时原样抛出 smtplib / OSError 的异常，由调用方只记异常类型（异常原文可能带服务器回显的地址）。
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

from app import config


class Mailer(Protocol):
    def send(self, subject: str, body: str) -> None:
        """发一封纯文本（UTF-8）邮件；失败时抛异常。"""


class SmtpMailer:
    def __init__(
        self,
        host: str,
        port: int,
        username: str | None,
        password: str | None,
        sender: str | None,
        recipients: list[str],
        timeout: float = 30,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.sender = sender
        self.recipients = recipients
        self.timeout = timeout

    def _message(self, subject: str, body: str) -> EmailMessage:
        msg = EmailMessage()
        msg["Subject"] = subject
        if self.sender:  # SMTP_FROM、SMTP_USERNAME 都没填时没有发件人，多数服务器会拒收，按发送失败记录
            msg["From"] = self.sender
        msg["To"] = ", ".join(self.recipients)
        msg.set_content(body, subtype="plain", charset="utf-8")
        return msg

    def send(self, subject: str, body: str) -> None:
        context = ssl.create_default_context()
        if self.port == 465:
            smtp: smtplib.SMTP = smtplib.SMTP_SSL(
                self.host, self.port, timeout=self.timeout, context=context
            )
        else:
            smtp = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
        with smtp:
            if self.port != 465:
                smtp.starttls(context=context)
            if self.username:
                smtp.login(self.username, self.password or "")
            # 至少一个收件人被接受时 smtplib 不抛异常，只返回被拒的收件人：有被拒的就按发送失败处理，
            # 进入失败与重试流程（异常里带被拒地址，调用方只记异常类型）。重试时整封重发，
            # 已收到的收件人会再收一封，属于「至少发一次」
            refused = smtp.send_message(self._message(subject, body))
            if refused:
                raise smtplib.SMTPRecipientsRefused(refused)


def configured_mailer() -> Mailer | None:
    """按 config 建 SMTP 发信器；未启用（没配主机或收件人、或开关关闭）返回 None。"""
    if not (config.FEEDBACK_MAIL_ENABLED and config.SMTP_HOST and config.FEEDBACK_MAIL_TO):
        return None
    return SmtpMailer(
        config.SMTP_HOST,
        config.SMTP_PORT,
        config.SMTP_USERNAME,
        config.SMTP_PASSWORD,
        config.SMTP_FROM,  # 没填时 config 已回退到 SMTP_USERNAME
        list(config.FEEDBACK_MAIL_TO),
        config.SMTP_TIMEOUT,
    )
