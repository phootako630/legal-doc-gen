# Agent checkpoint 的 SQLite 持久化：连接生命周期、会话登记、过期清理。
#
# 为什么落盘：in-memory checkpointer 在服务重启后丢失所有进行中的案件（resume 404）。
# 单进程、少量律师使用，SQLite 足够；将来多实例时只需替换这里的 saver 实现，
# 图与节点层零改动。
#
# 保密：checkpoint 里含案件字段与全文，属客户机密。库文件 0600（SQLite 的 -wal/-shm
# 会沿用主库权限），且不依赖 umask；run_meta 记录每个会话的创建时间，供 purge_expired 按
# CASE_RETENTION_DAYS 连同 checkpoint 一并清除，is_expired 供 resume 时拒绝过期会话。
#
# 幂等：analyze_keys 记录「请求编号（Idempotency-Key）→ 会话」，同一编号的重复分析请求
# 接回已有会话，做完的 OCR / LLM 不重做；分析失败的从中断处接着跑（见 runner.py「幂等」一节）。随会话一起过期清除。
#
# 我的案件（#359）：run_meta 除创建时间、发起账号外，还存律师在审核页的修改、版本号、上次生成起诉状时的版本号与时间。
# 修改含案件内容，按案件数据处理：同库同权限、随登记一起到期删除，不进运行日志。
#
# 律师反馈：feedback 表存律师在审核页提交的字段反馈（分类 + 可选文字说明）；general_feedback 表存
# 页头「意见反馈」按钮提交的意见反馈（#324：分类、所在步骤、账号、可空的会话号、说明）。文字说明可能
# 含案件内容，属案件数据：与 checkpoint 同库同权限，随会话一起过期清除（没有会话号的按提交时间），
# 不进运行日志。字段反馈表要求每条都有会话号，意见反馈可以没有会话，所以另建一张表、不改原表。
from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from dataclasses import dataclass

import aiosqlite
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app import config

_conn: aiosqlite.Connection | None = None
_saver: AsyncSqliteSaver | None = None
# saver 内部的 asyncio.Lock 绑定创建它时的事件循环；服务里只有一个循环，不受影响。
# 记下创建时的循环，若换了循环（如测试里多次 asyncio.run）就重连——状态都在 SQLite 文件里，不丢。
_loop: asyncio.AbstractEventLoop | None = None
# 初始化锁同样按事件循环各建一把，防止并发的首批请求各开一个连接
_init_lock: asyncio.Lock | None = None
_init_lock_loop: asyncio.AbstractEventLoop | None = None


# run_meta 建表之后陆续加的列：旧库启动时就地补上。owner 旧会话为空；version 从 0 起，律师保存修改、回答断点各加一；
# generated_version 为空即还没生成过起诉状；generated_at 是最近一次生成的时间，first_generated_at 是第一次（#392）
_ADDED_COLUMNS = {
    "owner": "TEXT",
    "version": "INTEGER NOT NULL DEFAULT 0",
    "edits": "TEXT",
    "generated_version": "INTEGER",
    "generated_at": "REAL",
    "first_generated_at": "REAL",
}


@dataclass(frozen=True)
class RunRecord:
    """一个案件的会话登记。"""

    run_id: str
    created_at: float
    owner: str | None
    version: int
    edits: dict[str, str]  # 律师的修改：字段 key → 改后的值
    generated_version: int | None
    first_generated_at: float | None = None

    def shown(self, fields: dict, key: str) -> str | None:
        """列表上显示的字段值：律师改过的优先，空白算没有。fields 是 checkpoint 里的 extracted_fields。"""
        node = fields.get(key)
        value = self.edits.get(key, node.get("value") if isinstance(node, dict) else None)
        return str(value or "").strip() or None

    @property
    def expires_at(self) -> float:
        return self.created_at + config.CASE_RETENTION_DAYS * 86400

    @property
    def changed_since_generated(self) -> bool:
        return self.generated_version is not None and self.version > self.generated_version


def _lock_for(loop: asyncio.AbstractEventLoop) -> asyncio.Lock:
    global _init_lock, _init_lock_loop
    if _init_lock is None or _init_lock_loop is not loop:
        _init_lock, _init_lock_loop = asyncio.Lock(), loop
    return _init_lock


async def get_saver() -> AsyncSqliteSaver:
    """懒初始化并缓存 saver（首次调用时建库建表）。路径取自 config，测试可改写。"""
    global _conn, _saver, _loop
    running = asyncio.get_running_loop()
    async with _lock_for(running):
        if _saver is not None and _loop is running:
            return _saver
        if _saver is not None:
            await close()  # 换了事件循环：关掉旧连接，下面重新打开同一个文件
        path = config.CHECKPOINT_DB_PATH
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", mode=0o700, exist_ok=True)
            # 先以 0600 建好空库文件，SQLite 创建 -wal/-shm 时会沿用它的权限；
            # 库文件已存在（含旧版本留下的）也一并收紧
            os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
            os.chmod(path, 0o600)
        conn = await aiosqlite.connect(path)
        try:
            await conn.execute("PRAGMA journal_mode=WAL")  # 读写互不阻塞，崩溃后更安全
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS run_meta "
                "(thread_id TEXT PRIMARY KEY, created_at REAL NOT NULL)"
            )
            async with conn.execute("PRAGMA table_info(run_meta)") as cur:
                columns = {row[1] async for row in cur}
            for name, spec in _ADDED_COLUMNS.items():
                if name not in columns:
                    await conn.execute(f"ALTER TABLE run_meta ADD COLUMN {name} {spec}")
            # fingerprint：请求内容的摘要，防止同一编号被误用于另一组材料
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS analyze_keys "
                "(key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, "
                "run_id TEXT NOT NULL, created_at REAL NOT NULL)"
            )
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS feedback "
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, "
                "field_key TEXT, category TEXT NOT NULL, comment TEXT, "
                "created_at REAL NOT NULL)"
            )
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS general_feedback "
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL, "
                "step TEXT NOT NULL, username TEXT, run_id TEXT, comment TEXT NOT NULL, "
                "created_at REAL NOT NULL)"
            )
            await conn.commit()
            saver = AsyncSqliteSaver(conn)
            await saver.setup()
        except BaseException:
            # 初始化失败必须关连接：aiosqlite 的工作线程不是 daemon，漏关会让进程无法退出
            await conn.close()
            raise
        _conn, _saver, _loop = conn, saver, running
        return saver


async def close() -> None:
    """关闭连接并重置缓存（服务关闭 / 测试隔离用）。"""
    global _conn, _saver, _loop
    conn, _conn, _saver, _loop = _conn, None, None, None
    if conn is not None:
        await conn.close()


async def probe() -> None:
    """就绪检查：在库里写一行再读回、删掉（磁盘写满、文件权限坏了都会在这里抛异常）。不碰案件数据。
    每次探测用自己的随机行：并发的探测之间有 await，共用一行会互相覆盖、误报读不回（#102 评审）。"""
    await get_saver()
    assert _conn is not None
    token = uuid.uuid4().hex
    await _conn.execute("CREATE TABLE IF NOT EXISTS health_probe (token TEXT PRIMARY KEY, ts REAL)")
    await _conn.execute("INSERT INTO health_probe (token, ts) VALUES (?, ?)", (token, time.time()))
    await _conn.commit()
    async with _conn.execute("SELECT 1 FROM health_probe WHERE token = ?", (token,)) as cur:
        row = await cur.fetchone()
    await _conn.execute("DELETE FROM health_probe WHERE token = ?", (token,))
    await _conn.commit()
    if row is None:
        raise RuntimeError("写入后读不回")


async def record_run(
    run_id: str, owner: str | None = None, request: tuple[str, str] | None = None
) -> None:
    """
    登记会话创建时间（过期清理的依据）与发起分析的登录账号（按账号隔离案件）。登记过的不改，发起时间不变。
    request 是（请求编号，请求摘要），先于案件写：只写成一条时剩下的是编号，重试时会清掉它（runner._known_run）；
    反过来剩下案件的话，重试会多出一个接不下去的案件。
    """
    await get_saver()
    assert _conn is not None
    if request is not None:
        await _conn.execute(
            "INSERT OR REPLACE INTO analyze_keys (key, fingerprint, run_id, created_at) "
            "VALUES (?, ?, ?, ?)",
            (*request, run_id, time.time()),
        )
    await _conn.execute(
        "INSERT OR IGNORE INTO run_meta (thread_id, created_at, owner) VALUES (?, ?, ?)",
        (run_id, time.time(), owner),
    )
    await _conn.commit()


async def can_access(run_id: str, user: str | None) -> bool:
    """
    该账号能否访问这个会话：只有发起分析的账号能看、能继续、能生成。
    未开启登录（user 为空）不限制；升级前建的旧会话没有记录账号，也不限制（随 7 天保留期自然消失）。
    """
    if user is None:
        return True
    await get_saver()
    assert _conn is not None
    async with _conn.execute(
        "SELECT owner FROM run_meta WHERE thread_id = ?", (run_id,)
    ) as cur:
        row = await cur.fetchone()
    return row is None or row[0] is None or row[0] == user


async def accessible(run_id: str, user: str | None) -> bool:
    """会话登记过、未过保留期、且该账号能访问（字段反馈、意见反馈记会话号前共用这一条判断）。"""
    return (
        await run_exists(run_id)
        and not await is_expired(run_id)
        and await can_access(run_id, user)
    )


_RECORD_COLUMNS = (
    "thread_id, created_at, owner, version, edits, generated_version, first_generated_at"
)


def _record(row: tuple) -> RunRecord:
    run_id, created_at, owner, version, edits, *generated = row
    return RunRecord(
        run_id, created_at, owner, version, json.loads(edits) if edits else {}, *generated
    )


async def load_run(run_id: str) -> RunRecord | None:
    """案件的登记；没登记过（或已到期清除）为 None。不判断归属与是否到期。"""
    await get_saver()
    assert _conn is not None
    async with _conn.execute(
        f"SELECT {_RECORD_COLUMNS} FROM run_meta WHERE thread_id = ?", (run_id,)
    ) as cur:
        row = await cur.fetchone()
    return _record(row) if row else None


async def list_runs(user: str | None) -> list[RunRecord]:
    """
    该账号发起、还没到期的案件，最新的在前。没有记录账号的旧会话谁都能凭编号打开（见 can_access），
    但不知道是谁的，不列给任何账号；未开启登录（user 为空）时列出全部。
    """
    await get_saver()
    assert _conn is not None
    async with _conn.execute(
        f"SELECT {_RECORD_COLUMNS} FROM run_meta "
        "WHERE created_at >= ? AND (? IS NULL OR owner = ?) ORDER BY created_at DESC",
        (_cutoff(None), user, user),
    ) as cur:
        return [_record(row) async for row in cur]


async def all_runs() -> list[RunRecord]:
    """登记过的全部案件，含已到期、还没清除的（起诉登记表在清除前抄下最后的状态，见 register_sync）。"""
    await get_saver()
    assert _conn is not None
    async with _conn.execute(f"SELECT {_RECORD_COLUMNS} FROM run_meta") as cur:
        return [_record(row) async for row in cur]


async def _update_run(
    run_id: str, user: str | None, version: int | None, assignments: str, args: tuple
) -> bool:
    """
    核对与写入放在同一条 UPDATE 里：归属、没到期、版本一致都满足才写，返回是否写入（version 为空不核对版本）。
    全进程共用一个连接，checkpointer 也在上面提交，「先查再写」的两条语句之间会插进别人的提交；
    单条语句不会被插队，两处同时保存只有一处写得进去。
    """
    await get_saver()
    assert _conn is not None
    cur = await _conn.execute(
        f"UPDATE run_meta SET {assignments} WHERE thread_id = ? AND created_at >= ? "
        "AND (? IS NULL OR owner IS NULL OR owner = ?) AND (? IS NULL OR version = ?)",
        (*args, run_id, _cutoff(None), user, user, version, version),
    )
    updated = cur.rowcount == 1
    await cur.close()
    await _conn.commit()
    return updated


async def save_edits(run_id: str, user: str | None, version: int, edits: dict[str, str]) -> bool:
    """存下律师的全部修改，版本加一；版本已变、到期或不是本人的案件则不写，返回 False。"""
    return await _update_run(
        run_id,
        user,
        version,
        "edits = ?, version = version + 1",
        (json.dumps(edits, ensure_ascii=False),),
    )


async def mark_generated(run_id: str, user: str | None, version: int | None) -> bool:
    """
    记下这个版本生成过起诉状；条件同 save_edits。version 为空是升级前就开着的旧页面：它不知道服务器上存的修改，
    已有修改时记成早一个版本，让案件显示「之后又改过」，提醒律师用最新内容重新生成。
    """
    generated = "?" if version is not None else "CASE WHEN edits IS NULL THEN version ELSE version - 1 END"
    now = time.time()
    args = (version, now, now) if version is not None else (now, now)
    return await _update_run(
        run_id,
        user,
        version,
        f"generated_version = {generated}, generated_at = ?, "
        "first_generated_at = COALESCE(first_generated_at, ?)",
        args,
    )


async def bump_version(run_id: str) -> None:
    """断点作答已被接受：版本加一，别处还停在旧断点的页面随之失效（调用方已核对版本，见 runner.run_resume）。"""
    await _update_run(run_id, None, None, "version = version + 1", ())


async def is_expired(run_id: str, retention_days: float | None = None) -> bool:
    """会话是否已超过保留期。没有登记记录的视为未过期（由 checkpoint 是否存在另行判断）。"""
    await get_saver()
    assert _conn is not None
    days = config.CASE_RETENTION_DAYS if retention_days is None else retention_days
    async with _conn.execute(
        "SELECT created_at FROM run_meta WHERE thread_id = ?", (run_id,)
    ) as cur:
        row = await cur.fetchone()
    return row is not None and row[0] < time.time() - days * 86400


def _cutoff(retention_days: float | None) -> float:
    days = config.CASE_RETENTION_DAYS if retention_days is None else retention_days
    return time.time() - days * 86400


async def expired_run_ids(retention_days: float | None = None) -> list[str]:
    """超过保留期、即将被清除的会话编号。"""
    await get_saver()
    assert _conn is not None
    async with _conn.execute(
        "SELECT thread_id FROM run_meta WHERE created_at < ?", (_cutoff(retention_days),)
    ) as cur:
        return [row[0] async for row in cur]


async def purge_expired(retention_days: float | None = None) -> int:
    """删除超过保留期的会话（checkpoint + 含律师修改的登记 + 两种反馈）与没有登记的 checkpoint，返回到期会话数。"""
    saver = await get_saver()
    assert _conn is not None
    cutoff = _cutoff(retention_days)
    expired = await expired_run_ids(retention_days)
    for thread_id in expired:
        await saver.adelete_thread(thread_id)
        await _conn.execute("DELETE FROM run_meta WHERE thread_id = ?", (thread_id,))
        await _conn.execute("DELETE FROM analyze_keys WHERE run_id = ?", (thread_id,))
        await _conn.execute("DELETE FROM feedback WHERE run_id = ?", (thread_id,))
        await _conn.execute("DELETE FROM general_feedback WHERE run_id = ?", (thread_id,))
    # 清除时正在处理作答的会话，登记删掉之后流程还会写 checkpoint，按登记再也找不到它，所以没有登记的一并删除。
    # 不会误删正常案件：登记总是先于第一份 checkpoint 写入（见 runner._first_analysis）
    async with _conn.execute(
        "SELECT thread_id FROM checkpoints UNION SELECT thread_id FROM writes "
        "EXCEPT SELECT thread_id FROM run_meta"
    ) as cur:
        unregistered = [row[0] async for row in cur]
    for thread_id in unregistered:
        await saver.adelete_thread(thread_id)
    # 兜底：会话登记已不在的过期编号 / 反馈也一并清掉；没有会话号的意见反馈按提交时间清除
    await _conn.execute("DELETE FROM analyze_keys WHERE created_at < ?", (cutoff,))
    await _conn.execute("DELETE FROM feedback WHERE created_at < ?", (cutoff,))
    await _conn.execute("DELETE FROM general_feedback WHERE created_at < ?", (cutoff,))
    await _conn.commit()
    return len(expired)


async def find_analyze_key(key: str) -> tuple[str, str] | None:
    """查请求编号对应的 (fingerprint, run_id)；没有则 None。"""
    await get_saver()
    assert _conn is not None
    async with _conn.execute(
        "SELECT fingerprint, run_id FROM analyze_keys WHERE key = ?", (key,)
    ) as cur:
        row = await cur.fetchone()
    return (row[0], row[1]) if row else None


async def forget_analyze_key(key: str) -> None:
    """会话已不存在（过期 / 被清除）时删掉编号，让下一次请求重新分析。"""
    await get_saver()
    assert _conn is not None
    await _conn.execute("DELETE FROM analyze_keys WHERE key = ?", (key,))
    await _conn.commit()


async def run_exists(run_id: str) -> bool:
    """会话是否登记过（分析过且未被清除）。"""
    await get_saver()
    assert _conn is not None
    async with _conn.execute(
        "SELECT 1 FROM run_meta WHERE thread_id = ?", (run_id,)
    ) as cur:
        return await cur.fetchone() is not None


async def save_feedback(
    run_id: str, field_key: str | None, category: str, comment: str | None
) -> None:
    """保存一条律师反馈（随该会话一起过期清除）。"""
    await get_saver()
    assert _conn is not None
    await _conn.execute(
        "INSERT INTO feedback (run_id, field_key, category, comment, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (run_id, field_key, category, comment, time.time()),
    )
    await _conn.commit()


async def list_feedback(run_id: str | None = None) -> list[dict]:
    """按时间顺序列出反馈；给 run_id 时只列该会话的。"""
    await get_saver()
    assert _conn is not None
    sql = "SELECT run_id, field_key, category, comment, created_at FROM feedback"
    args: tuple = ()
    if run_id is not None:
        sql += " WHERE run_id = ?"
        args = (run_id,)
    async with _conn.execute(sql + " ORDER BY created_at, id", args) as cur:
        rows = await cur.fetchall()
    keys = ("run_id", "field_key", "category", "comment", "created_at")
    return [dict(zip(keys, row)) for row in rows]


async def save_general_feedback(
    category: str, step: str, username: str | None, run_id: str | None, comment: str
) -> None:
    """保存一条意见反馈（有会话号的随该会话删除，都按 CASE_RETENTION_DAYS 过期清除）。"""
    await get_saver()
    assert _conn is not None
    await _conn.execute(
        "INSERT INTO general_feedback (category, step, username, run_id, comment, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (category, step, username, run_id, comment, time.time()),
    )
    await _conn.commit()


async def list_general_feedback() -> list[dict]:
    """按时间顺序列出意见反馈。"""
    await get_saver()
    assert _conn is not None
    keys = ("category", "step", "username", "run_id", "comment", "created_at")
    async with _conn.execute(
        f"SELECT {', '.join(keys)} FROM general_feedback ORDER BY created_at, id"
    ) as cur:
        rows = await cur.fetchall()
    return [dict(zip(keys, row)) for row in rows]
