# 邀请链接与重设链接：签发、查询、作废、使用（存 auth.sqlite 的 account_links 表）。
#
# 链接里的令牌与会话令牌同样处理：库里只存 SHA-256 摘要，明文只在签发时返回一次，看不到旧链接，只能重新生成。
# 打开链接只是查询（微信会预览链接），设好密码才算用掉；「只能用一次」由写事务里的条件更新判定。
# 用掉或作废后清掉链接上的姓名和手机号：开通后以 users 表为准，不多留一份。
import secrets
import sqlite3
import time
from dataclasses import dataclass

from app import config
from app.services import auth_store
from app.services.auth_store import KIND_INVITE, KIND_RESET, AuthError
from app.services.phone_number import normalize_phone

_COLUMNS = (
    "id, kind, username, display_name, phone, created_at, expires_at, used_at, revoked_at"
)


class LinkUnusable(AuthError):
    """链接无效、已用过、已作废或已过期；文字直接给律师看。"""


@dataclass
class Link:
    id: str
    kind: str
    username: str | None  # 重设链接对应的账号；邀请链接还没有账号，为空
    display_name: str | None
    phone: str | None
    created_at: float
    expires_at: float
    used_at: float | None
    revoked_at: float | None

    @property
    def expired(self) -> bool:
        return self.expires_at <= time.time()


@dataclass
class IssuedLink:
    """刚签发的链接：token 是明文，只在这里出现一次。"""

    id: str
    kind: str
    display_name: str
    token: str
    expires_at: float


@dataclass
class LinkTarget:
    """打开链接时给律师核对的信息。"""

    kind: str
    display_name: str
    login_name: str


@dataclass
class Redeemed:
    """用掉链接的结果：password_hash 是刚写入的密码哈希，建会话时凭它确认密码没有紧接着又被换掉。"""

    username: str
    password_hash: str


# ── 签发与作废（管理员）──────────────────────────────────────────────────────────
# created_by / actor：操作人的内部账号名，写入时再核对一次仍是管理员（见 auth_store.admin_transaction）


def issue_invites(people: list[tuple[str, str]], created_by: str | None) -> list[IssuedLink]:
    """按 (姓名, 手机号) 逐人签发邀请链接。任何一行有问题就全部不签发，列出每一行的原因。"""
    if not people:
        raise AuthError("请至少填写一位律师的姓名和手机号")
    issued: list[IssuedLink] = []
    errors: list[str] = []
    seen: set[str] = set()
    with auth_store.admin_transaction(created_by) as conn:
        _drop_old_links(conn)
        for n, (raw_name, raw_phone) in enumerate(people, start=1):
            try:
                name = auth_store.clean_display_name(raw_name)
                phone = normalize_phone(raw_phone)
                if phone is None:
                    raise AuthError("手机号格式不正确，应为 11 位大陆手机号")
                if phone in seen:
                    raise AuthError("手机号与前面的重复")
                seen.add(phone)
                _check_can_invite(conn, phone)
                issued.append(_insert_invite(conn, name, phone, created_by))
            except AuthError as exc:
                prefix = f"第 {n} 位（{raw_name.strip() or '未填姓名'}）：" if len(people) > 1 else ""
                errors.append(f"{prefix}{exc}")
        if errors:
            raise AuthError("\n".join(errors))
    return issued


def _check_can_invite(conn: sqlite3.Connection, phone: str) -> None:
    holder = auth_store.account_using_phone(conn, phone)
    if holder is not None:
        raise AuthError(f"这个手机号已经有账号（{holder.shown_name}），不用再邀请")
    pending = conn.execute(
        "SELECT expires_at FROM account_links "
        "WHERE phone = ? AND used_at IS NULL AND revoked_at IS NULL",
        (phone,),
    ).fetchone()
    if pending is None:
        return
    if pending[0] > time.time():
        raise AuthError("这个手机号已有还没使用的邀请，请在「待开通的邀请」里重新生成")
    auth_store.revoke_links(conn, "phone = ?", phone)  # 过期的旧邀请由新的取代


def _insert_invite(
    conn: sqlite3.Connection, name: str, phone: str, created_by: str | None
) -> IssuedLink:
    expires = time.time() + config.INVITE_LINK_DAYS * 86400
    return _insert(conn, KIND_INVITE, None, name, phone, created_by, expires)


def _insert(
    conn: sqlite3.Connection,
    kind: str,
    username: str | None,
    name: str,
    phone: str | None,
    created_by: str | None,
    expires_at: float,
) -> IssuedLink:
    link_id, token = secrets.token_hex(8), secrets.token_urlsafe(32)
    # 重设链接不存姓名和手机号：打开时从账号现取，管理员中途改了也不会过时
    conn.execute(
        "INSERT INTO account_links (id, kind, token_hash, username, display_name, phone, "
        "created_by, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            link_id, kind, auth_store.token_hash(token), username,
            name if kind == KIND_INVITE else None, phone, created_by, time.time(), expires_at,
        ),
    )
    return IssuedLink(link_id, kind, name, token, expires_at)


def renew_invite(link_id: str, created_by: str | None) -> IssuedLink:
    """重新生成邀请链接（没用过或已过期的）；旧链接立即失效。"""
    with auth_store.admin_transaction(created_by) as conn:
        link = _open_invite(conn, link_id)
        auth_store.revoke_links(conn, "id = ?", link_id)
        return _insert_invite(conn, link.display_name or "", link.phone or "", created_by)


def revoke_invite(link_id: str, actor: str | None) -> None:
    with auth_store.admin_transaction(actor) as conn:
        _open_invite(conn, link_id)
        auth_store.revoke_links(conn, "id = ?", link_id)


def _open_invite(conn: sqlite3.Connection, link_id: str) -> Link:
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM account_links "
        "WHERE id = ? AND kind = ? AND used_at IS NULL AND revoked_at IS NULL",
        (link_id, KIND_INVITE),
    ).fetchone()
    if row is None:
        raise AuthError("这条邀请已经用过或已作废，请刷新页面")
    return Link(*row)


def purge_old() -> int:
    """定时清理（agent/runner.py 每小时调用）：删除过期满 ACCOUNT_LINK_KEEP_DAYS 天的链接，返回条数。"""
    with auth_store.write_transaction() as conn:
        return _drop_old_links(conn)


def _drop_old_links(conn: sqlite3.Connection) -> int:
    """失效很久的链接（含一直没开通的人的手机号）不再留着。"""
    return conn.execute(
        "DELETE FROM account_links WHERE expires_at < ?",
        (time.time() - config.ACCOUNT_LINK_KEEP_DAYS * 86400,),
    ).rowcount


def open_invites() -> list[Link]:
    """还没使用的邀请，含已过期的（可以重新生成）；新 → 旧。"""
    with auth_store.read_connection() as conn:
        rows = conn.execute(
            f"SELECT {_COLUMNS} FROM account_links WHERE kind = ? AND used_at IS NULL "
            "AND revoked_at IS NULL ORDER BY created_at DESC",
            (KIND_INVITE,),
        ).fetchall()
    return [Link(*r) for r in rows]


def issue_reset(username: str, created_by: str | None) -> IssuedLink:
    """签发重设密码链接；该账号之前没用过的重设链接作废。"""
    with auth_store.admin_transaction(created_by) as conn:
        _drop_old_links(conn)
        user = auth_store.require_user(conn, username)
        if not user.active:
            raise AuthError(f"「{user.shown_name}」已停用，请先启用再发重设链接")
        auth_store.revoke_links(conn, "username = ?", username)
        expires = time.time() + config.RESET_LINK_HOURS * 3600
        return _insert(conn, KIND_RESET, username, user.shown_name, None, created_by, expires)


# ── 打开与使用（律师，未登录）────────────────────────────────────────────────────


def describe(token: str) -> LinkTarget:
    """查询链接对应的人，不算使用；链接不能用时抛 LinkUnusable。"""
    with auth_store.read_connection() as conn:
        link = _usable(conn, token)
        if link.kind == KIND_INVITE:
            return LinkTarget(link.kind, link.display_name or "", link.phone or "")
        user = auth_store.require_user(conn, link.username or "")
    return LinkTarget(link.kind, user.shown_name, user.phone or user.username)


def redeem(token: str, password: str, *, notice_accepted: bool) -> Redeemed:
    """设好密码、用掉链接：邀请链接开通新账号，重设链接换掉旧密码并让原有登录失效。

    开通须先勾选「已知晓」数据存放说明（notice_accepted），没勾选时报错、链接不算用掉；重设密码不要求。
    """
    with auth_store.read_connection() as conn:
        link = _usable(conn, token)  # 先查一次：无效链接不必做昂贵的密码哈希
    if link.kind == KIND_INVITE and not notice_accepted:
        raise AuthError("请先阅读数据存放说明并勾选「已知晓」")
    auth_store.validate_new_password(password)
    password_hash = auth_store.hash_password(password)
    with auth_store.write_transaction() as conn:
        # 拿到写锁之后再取时间：等锁期间邀请可能刚被改成已过期（发出它的管理员被停用）
        now = time.time()
        used = conn.execute(
            "UPDATE account_links SET used_at = ?, display_name = NULL, phone = NULL "
            "WHERE token_hash = ? AND used_at IS NULL AND revoked_at IS NULL AND expires_at > ?",
            (now, auth_store.token_hash(token), now),
        ).rowcount
        if used != 1:
            _usable(conn, token)  # 哈希期间被别的提交用掉或被作废：按最新状态给出原因
            raise LinkUnusable("链接已失效，请联系管理员重新发送")
        if link.kind == KIND_RESET:
            username = link.username or ""
            auth_store.replace_password(conn, username, password_hash)
        else:
            username = _open_account(conn, link, password_hash, now)
    return Redeemed(username, password_hash)


def _open_account(conn: sqlite3.Connection, link: Link, password_hash: str, now: float) -> str:
    # 内部账号名进运行日志和反馈邮件：随机生成，不带姓名、手机号的任何信息
    username = f"user-{secrets.token_hex(4)}"
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, created_at, password_changed_at, "
            "display_name, phone) VALUES (?, ?, ?, ?, ?, ?)",
            (username, password_hash, now, now, link.display_name, link.phone),
        )
    except sqlite3.IntegrityError as exc:
        raise LinkUnusable("这个手机号已经有账号，请直接登录；忘记密码请联系管理员") from exc
    return username


def _usable(conn: sqlite3.Connection, token: str) -> Link:
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM account_links WHERE token_hash = ?",
        (auth_store.token_hash(token),),
    ).fetchone()
    if row is None:
        raise LinkUnusable("链接无效，请核对是否复制完整，或联系管理员重新发送")
    link = Link(*row)
    if link.used_at is not None:
        hint = "账号已开通的话请直接登录，" if link.kind == KIND_INVITE else "密码已重设的话请直接登录，"
        raise LinkUnusable(f"这个链接已经用过了。{hint}否则请联系管理员重新发送")
    if link.revoked_at is not None:
        raise LinkUnusable("这个链接已作废，请联系管理员重新发送")
    if link.expired:
        raise LinkUnusable("这个链接已过期，请联系管理员重新发送")
    return link
