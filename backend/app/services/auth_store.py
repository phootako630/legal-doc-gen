# 账号与登录会话存储（SQLite）：密码只存加盐 scrypt 哈希，会话令牌只存 SHA-256 摘要。
#
# 框架无关的纯同步函数，供 routers/auth.py、routers/accounts.py 与 scripts/manage_users.py 共用；
# 邀请 / 重设链接的签发与使用在 account_links.py（同一个库的 account_links 表）。
# users.username 是内部账号名：案件归属、运行日志、反馈都认它，建好后不改。手机号（phone）只是登录名，
# 可以换、可以没有（老账号），只存在这个库里。
# 库文件与案件库分开（config.AUTH_DB_PATH），不随案件过期清除；目录 0700、文件 0600。
import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass

from app import config
from app.services.phone_number import normalize_phone

USERNAME_RE = re.compile(r"[A-Za-z0-9_.-]{2,32}")
DISPLAY_NAME_MAX = 30

ROLE_LAWYER = "lawyer"
ROLE_ADMIN = "admin"

# account_links.kind 的取值
KIND_INVITE = "invite"
KIND_RESET = "reset"

# scrypt 参数：单次校验约几十毫秒，足以拖慢离线暴力破解，又不影响登录体验
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _DKLEN = 2**14, 8, 1, 32

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    password_changed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(username);
CREATE TABLE IF NOT EXISTS account_links (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    username TEXT,
    display_name TEXT,
    phone TEXT,
    created_by TEXT,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    used_at REAL,
    revoked_at REAL
);
"""
# users 表后加的列（#358）：旧库打开时自动补上，新库建表后走同一条路；老账号默认是律师
_ADDED_USER_COLUMNS = {
    "display_name": "TEXT",
    "phone": "TEXT",
    "role": f"TEXT NOT NULL DEFAULT '{ROLE_LAWYER}'",
    "last_login_at": "REAL",
}


class AuthError(ValueError):
    """面向使用者的中文错误（账号格式、密码长度、账号不存在等）。"""


class StaleCredentials(AuthError):
    """密码校验通过（或刚用链接设好）之后、写入之前，账号被停用或密码又被换掉了：这次操作作废。

    文字给刚用过链接的律师看；登录、改密码时不要直接显示，会透露账号状态。
    """


class NotAdmin(AuthError):
    """操作人不是启用中的管理员。"""

    def __init__(self) -> None:
        super().__init__("只有管理员可以进行此操作")


@dataclass
class UserInfo:
    username: str
    active: bool
    created_at: float
    password_changed_at: float
    display_name: str | None
    phone: str | None
    role: str
    last_login_at: float | None

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    @property
    def shown_name(self) -> str:
        """界面上显示的名字：真实姓名；还没补姓名的老账号用原账号名。"""
        return self.display_name or self.username


_USER_SQL = (
    "SELECT username, active, created_at, password_changed_at, display_name, phone, role, "
    "last_login_at FROM users"
)


def _user_info(row: tuple) -> UserInfo:
    return UserInfo(row[0], bool(row[1]), *row[2:])


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=_DKLEN
    )
    b64 = base64.b64encode
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${b64(salt).decode()}${b64(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(digest_b64)
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=base64.b64decode(salt_b64),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


# 账号不存在时也做一次同等耗时的校验，避免靠响应时间判断账号是否存在
_DUMMY_HASH = hash_password(secrets.token_hex(16))


def validate_new_password(password: str) -> None:
    if len(password) < config.PASSWORD_MIN_LENGTH:
        raise AuthError(f"密码至少 {config.PASSWORD_MIN_LENGTH} 位")
    if len(password) > 128:
        raise AuthError("密码不能超过 128 位")


def _connect() -> sqlite3.Connection:
    path = config.AUTH_DB_PATH
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path) or ".", mode=0o700, exist_ok=True)
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
    os.chmod(path, 0o600)
    conn = sqlite3.connect(path, timeout=10)
    conn.executescript(_SCHEMA)
    _add_missing_columns(conn)
    return conn


def _missing_columns(conn: sqlite3.Connection) -> list[str]:
    have = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
    return [name for name in _ADDED_USER_COLUMNS if name not in have]


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    """旧库就地补列。列与手机号唯一索引在同一个事务里建：列齐了索引就一定在。"""
    if not _missing_columns(conn):
        return
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        # 拿到写锁后重查：另一个连接可能刚补完
        for name in _missing_columns(conn):
            conn.execute(f"ALTER TABLE users ADD COLUMN {name} {_ADDED_USER_COLUMNS[name]}")
        # 没有手机号的老账号存 NULL，唯一索引不限制 NULL
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_phone ON users(phone)")


@contextmanager
def read_connection() -> Iterator[sqlite3.Connection]:
    with closing(_connect()) as conn:
        yield conn


@contextmanager
def write_transaction() -> Iterator[sqlite3.Connection]:
    """一开始就拿写锁的事务：「先查再改」的判断（最后一位管理员、链接只用一次）不会被并发请求穿插；
    中途抛异常整体回滚。"""
    with closing(_connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        yield conn


@contextmanager
def admin_transaction(actor: str | None) -> Iterator[sqlite3.Connection]:
    """管理员操作的写事务：拿到写锁后再核对一次操作人 actor 仍是启用中的管理员，不是就抛 NotAdmin、什么都不写。

    接口入口的角色校验在事务之外，之后、写入之前操作人可能刚被停用或取消管理员。
    actor 为 None 时不核对：命令行操作，或本地未开启登录。
    """
    with write_transaction() as conn:
        if actor is not None:
            user = conn.execute(
                "SELECT 1 FROM users WHERE username = ? AND active = 1 AND role = ?",
                (actor, ROLE_ADMIN),
            ).fetchone()
            if user is None:
                raise NotAdmin
        yield conn


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def clean_display_name(raw: str) -> str:
    # 从微信 / 通讯录复制时可能夹带看不见的控制符，直接去掉，不报一个律师看不懂的错
    name = "".join(c for c in " ".join(raw.split()) if c.isprintable()).strip()
    if not name:
        raise AuthError("请填写姓名")
    if len(name) > DISPLAY_NAME_MAX:
        raise AuthError(f"姓名不能超过 {DISPLAY_NAME_MAX} 个字")
    return name


def account_using_phone(conn: sqlite3.Connection, phone: str) -> UserInfo | None:
    """占用这个手机号的账号。老账号的原账号名若恰好是手机号也算占用，否则同一个登录名会对上两个账号。"""
    for row in conn.execute(_USER_SQL):
        user = _user_info(row)
        if phone in (user.phone, normalize_phone(user.username)):
            return user
    return None


# ── 账号管理（「账号管理」页与 scripts/manage_users.py 共用）─────────────────────


def create_user(username: str, password: str) -> None:
    if not USERNAME_RE.fullmatch(username):
        raise AuthError("账号只能用 2–32 位字母、数字、_ . -")
    if normalize_phone(username):
        # 登录时先按原账号名、再按手机号找：账号名长得像手机号会与别人的手机号混淆
        raise AuthError("账号名不能是手机号；用手机号登录请在「账号管理」页发邀请链接")
    validate_new_password(password)
    now = time.time()
    password_hash = hash_password(password)
    with write_transaction() as conn:
        try:
            conn.execute(
                "INSERT INTO users (username, password_hash, created_at, password_changed_at) "
                "VALUES (?, ?, ?, ?)",
                (username, password_hash, now, now),
            )
        except sqlite3.IntegrityError as exc:
            raise AuthError(f"账号「{username}」已存在") from exc


def set_password(
    username: str, password: str, keep_token: str | None = None, verified_hash: str | None = None
) -> None:
    """改密码并让该账号其他已登录的会话失效（keep_token 对应的当前会话保留）；没用过的重设链接一并作废。

    用户自己改密码时传 verified_hash（check_password 的返回值）：旧密码刚被重设掉就不许再改，
    免得知道旧密码的人盖掉本人的新密码。命令行强制改密码不传，不受此限。
    """
    validate_new_password(password)
    password_hash = hash_password(password)
    with write_transaction() as conn:
        if verified_hash is not None:
            _require_current(conn, username, verified_hash)
        replace_password(conn, username, password_hash, keep_token)


def replace_password(
    conn: sqlite3.Connection, username: str, password_hash: str, keep_token: str | None = None
) -> None:
    cur = conn.execute(
        "UPDATE users SET password_hash = ?, password_changed_at = ? WHERE username = ?",
        (password_hash, time.time(), username),
    )
    if cur.rowcount == 0:
        raise AuthError(f"账号「{username}」不存在")
    _delete_sessions(conn, username, keep_token)
    revoke_links(conn, "username = ?", username)


def set_active(username: str, active: bool, actor: str | None = None) -> None:
    """停用 / 启用账号。最后一位管理员不能停用。

    停用时立即踢掉该账号所有会话，发给该账号的、以及该账号（曾是管理员）发出的重设链接都作废，
    否则还能凭自己发出的链接换一个账号进来。该账号发出的邀请改成已过期而不是作废：
    旧链接失效，姓名和手机号仍在「待开通的邀请」里，其他管理员点「重新生成」即可接手。
    """
    with admin_transaction(actor) as conn:
        user = require_user(conn, username)
        conn.execute("UPDATE users SET active = ? WHERE username = ?", (int(active), username))
        if not active:
            _require_remaining_admin(conn, user, "停用")
            _delete_sessions(conn, username, None)
            revoke_links(conn, "username = ?", username)
            revoke_links(conn, "created_by = ? AND kind = ?", username, KIND_RESET)
            now = time.time()
            conn.execute(
                "UPDATE account_links SET expires_at = ? WHERE created_by = ? AND kind = ? "
                "AND used_at IS NULL AND revoked_at IS NULL AND expires_at > ?",
                (now, username, KIND_INVITE, now),
            )


def set_role(username: str, role: str, actor: str | None = None) -> None:
    """指定 / 取消管理员。最后一位启用中的管理员不能取消。

    取消时作废其发出的重设链接（能接管别人的账号）；其发出的邀请保留，律师照常开通。
    """
    if role not in (ROLE_LAWYER, ROLE_ADMIN):
        raise AuthError("角色只能是律师或管理员")
    with admin_transaction(actor) as conn:
        user = require_user(conn, username)
        if role == ROLE_ADMIN and not user.active:
            raise AuthError(f"「{user.shown_name}」已停用，请先启用再设为管理员")
        conn.execute("UPDATE users SET role = ? WHERE username = ?", (role, username))
        if role != ROLE_ADMIN:
            _require_remaining_admin(conn, user, "取消")
            revoke_links(conn, "created_by = ? AND kind = ?", username, KIND_RESET)


def set_profile(
    username: str, display_name: str, phone: str, actor: str | None = None
) -> None:
    """改姓名和手机号（老账号就是在这里补登手机号）；这个手机号没用过的邀请随之作废，免得再开出第二个账号。"""
    name = clean_display_name(display_name)
    number = normalize_phone(phone) if phone.strip() else None
    if phone.strip() and number is None:
        raise AuthError("手机号格式不正确，应为 11 位大陆手机号")
    with admin_transaction(actor) as conn:
        user = require_user(conn, username)
        if number is None and user.phone and user.active:
            # 邀请开通的律师只知道手机号，清空后无法登录；停用的账号可以清空，把号码让给另一个账号
            raise AuthError("启用中的账号不能清空手机号")
        if number is not None:
            holder = account_using_phone(conn, number)
            if holder is not None and holder.username != username:
                raise AuthError(f"这个手机号已经用在「{holder.shown_name}」的账号上")
            revoke_links(conn, "phone = ?", number)
        conn.execute(
            "UPDATE users SET display_name = ?, phone = ? WHERE username = ?",
            (name, number, username),
        )


def require_user(conn: sqlite3.Connection, username: str) -> UserInfo:
    row = conn.execute(f"{_USER_SQL} WHERE username = ?", (username,)).fetchone()
    if row is None:
        raise AuthError(f"账号「{username}」不存在")
    return _user_info(row)


def _require_remaining_admin(conn: sqlite3.Connection, before: UserInfo, action: str) -> None:
    """改完后、提交前检查：改动前是启用中的管理员，而现在一位都不剩，就报错回滚。

    还没指定过管理员时停用律师账号不受限制。
    """
    if not (before.active and before.is_admin):
        return
    left = conn.execute(
        "SELECT COUNT(*) FROM users WHERE active = 1 AND role = ?", (ROLE_ADMIN,)
    ).fetchone()[0]
    if left == 0:
        raise AuthError(f"「{before.shown_name}」是最后一位启用中的管理员，不能{action}；请先指定另一位管理员")


def revoke_links(conn: sqlite3.Connection, where: str, *values: str) -> None:
    """作废符合条件的、没用过的链接，并清掉上面的姓名和手机号。作废只走这一处；where 只能是写死的条件。"""
    conn.execute(
        "UPDATE account_links SET revoked_at = ?, display_name = NULL, phone = NULL "
        f"WHERE {where} AND used_at IS NULL AND revoked_at IS NULL",
        (time.time(), *values),
    )


def list_users() -> list[UserInfo]:
    with read_connection() as conn:
        return [_user_info(r) for r in conn.execute(f"{_USER_SQL} ORDER BY created_at, username")]


def get_user(username: str) -> UserInfo | None:
    with read_connection() as conn:
        row = conn.execute(f"{_USER_SQL} WHERE username = ?", (username,)).fetchone()
    return _user_info(row) if row else None


# ── 登录与会话 ──────────────────────────────────────────────────────────────────


def resolve_login(name: str) -> tuple[str | None, str]:
    """登录名 → (内部账号名, 失败计数用的键)：先按原账号名、再按手机号找。

    计数键取找到的账号，换一种登录名不能多试几次；找不到账号的也照样计数，手机号先归一化，
    换写法（加空格、+86）不算新的登录名。
    """
    phone = normalize_phone(name)
    with read_connection() as conn:
        row = conn.execute(
            "SELECT username FROM users WHERE username = ? OR phone = ? "
            "ORDER BY username = ? DESC LIMIT 1",
            (name, phone, name),
        ).fetchone()
    return (row[0], row[0]) if row else (None, phone or name)


def check_password(username: str, password: str) -> str | None:
    """账号存在、已启用且密码正确时返回校验所用的密码哈希，否则 None；任何失败的耗时都相同。

    校验要几十毫秒，期间密码可能被重设：后面的写入（create_session、set_password）凭这个哈希再核对一次。
    """
    with read_connection() as conn:
        row = conn.execute(
            "SELECT password_hash, active FROM users WHERE username = ?", (username,)
        ).fetchone()
    if row is None:
        verify_password(password, _DUMMY_HASH)
        return None
    ok = verify_password(password, row[0])
    return row[0] if ok and row[1] else None


def _require_current(conn: sqlite3.Connection, username: str, verified_hash: str | None) -> None:
    """在写事务里确认账号仍启用；传了 verified_hash 时还要确认密码没换过。"""
    row = conn.execute(
        "SELECT password_hash FROM users WHERE username = ? AND active = 1", (username,)
    ).fetchone()
    if row is None:
        raise StaleCredentials("这个账号已停用，请联系管理员")
    if verified_hash is not None and row[0] != verified_hash:
        raise StaleCredentials("密码刚刚又被重设，请用最新的密码登录")


def create_session(username: str, verified_hash: str | None = None) -> str:
    """新建会话并记下登录时间，返回给浏览器的明文令牌（库里只存摘要）；顺手清掉已过期的会话。

    账号已停用、或密码与 verified_hash 对不上时抛 StaleCredentials，不建会话。
    """
    token = secrets.token_urlsafe(32)
    now = time.time()
    expires = now + config.SESSION_DAYS * 86400
    with write_transaction() as conn:
        _require_current(conn, username, verified_hash)
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        conn.execute("UPDATE users SET last_login_at = ? WHERE username = ?", (now, username))
        conn.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?)",
            (token_hash(token), username, now, expires),
        )
    return token


def session_user(token: str | None) -> str | None:
    """令牌对应的账号；令牌无效、过期或账号已停用都返回 None。"""
    if not token:
        return None
    with read_connection() as conn:
        row = conn.execute(
            "SELECT s.username FROM sessions s JOIN users u ON u.username = s.username "
            "WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1",
            (token_hash(token), time.time()),
        ).fetchone()
    return row[0] if row else None


def delete_session(token: str | None) -> None:
    if not token:
        return
    with write_transaction() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))


def _delete_sessions(conn: sqlite3.Connection, username: str, keep_token: str | None) -> None:
    if keep_token:
        conn.execute(
            "DELETE FROM sessions WHERE username = ? AND token_hash != ?",
            (username, token_hash(keep_token)),
        )
    else:
        conn.execute("DELETE FROM sessions WHERE username = ?", (username,))
