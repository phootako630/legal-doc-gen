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
# 补充材料（#598，docs/adr/0004-supplement-reruns-whole-case.md）：重跑用另一个 thread，成功后把 run_meta.graph_thread 改指过去；
# 没补充过的为空，thread 就是会话编号。进行中、没成功的那一次登记在 supplements 表（一个案件一行）。两处的 thread 都算登记过，
# 随案件一起到期删除；换下来的旧 thread 没人登记，来不及删的由 purge_expired 兜底。改选本案合同（#640）走同一套，下文单说「补充」的
# 也包括它。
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
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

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
# generated_version 为空即当前结果还没生成过起诉状；generated_at 是最近一次生成的时间，first_generated_at 是第一次（#392），补充材料
# 或改选后这两项保留。graph_thread 是当前结果所在的 thread；answers 是律师在断点处的答案（breakpoint_answers），升级后没答过断点的为空；
# before_supplement 是「重新分析后有变化」拿来比的旧值：{"fields": 系统值, "finished": 那时流程是否已跑完, "edits": 最近一次替换时律师的
# 修改, "edits_before_choice": 最近一次改选本案合同（#640）之前律师的修改，生成起诉状之后不再带}，没补充过、没改选过为空。
# 旧值一般是上一次重新分析之前的；停在断点又重新分析的，是更早那一次的，见 swap_in_supplement
_ADDED_COLUMNS = {
    "owner": "TEXT",
    "version": "INTEGER NOT NULL DEFAULT 0",
    "edits": "TEXT",
    "generated_version": "INTEGER",
    "generated_at": "REAL",
    "first_generated_at": "REAL",
    "graph_thread": "TEXT",
    "answers": "TEXT",
    "before_supplement": "TEXT",
}
# supplements 后来加的列。choice 是改选本案合同的那次选的是什么，补充材料的为空
_ADDED_SUPPLEMENT_COLUMNS = {"choice": "TEXT"}


@dataclass(frozen=True)
class Supplement:
    """一次补充材料（或改选本案合同）的尝试。留着没删的：没成功，再试时列出这次的材料、复用已识别的页；或已换好、还没收尾。"""

    run_id: str
    thread: str
    replaces: str  # 开始时案件当前结果所在的 thread，换好后删掉
    files: list[dict]  # 这次的全部材料，同上传时的样子，带 source_id
    unused: list[str]  # 换好后要删的暂存文件：原案件的、历次补充加过的，这次都没用
    applied: list[dict[str, Any]] = field(default_factory=list)  # 这次沿用的断点答案，按先后；换之前才写
    snapshot_saved: bool = False  # 案件快照已换好，收尾时不再换（supplement_swap.settle）
    choice: dict[str, Any] | None = None  # 改选本案合同（#640）的那次：新的选择；补充材料的为 None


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
    thread: str = ""  # 当前结果所在的 LangGraph thread
    answers: list[dict[str, Any]] | None = None
    before_supplement: dict[str, Any] | None = None
    supplement_thread: str | None = None  # supplements 表里登记的那次补充；没有登记为 None
    supplement_choice: dict[str, Any] | None = None  # 登记的那次是改选本案合同：新的选择

    def shown(self, fields: dict, key: str) -> str | None:
        """列表上显示的字段值：律师改过的优先，空白算没有。fields 是 checkpoint 里的 extracted_fields。"""
        node = fields.get(key)
        value = self.edits.get(key, node.get("value") if isinstance(node, dict) else None)
        return str(value or "").strip() or None

    @property
    def expires_at(self) -> float:
        return self.created_at + config.CASE_RETENTION_DAYS * 86400

    @property
    def supplement_unfinished(self) -> bool:
        """有一次补充（或改选）的分析还没换进来：正在跑，或没成功。两个 thread 相同是已经换好、只差收尾（supplement_swap.settle）。"""
        return self.supplement_thread is not None and self.supplement_thread != self.thread

    @property
    def unfinished_thread(self) -> str | None:
        """没换进来的那次补充的 thread；没有、或已换好只差收尾的为 None。"""
        return self.supplement_thread if self.supplement_unfinished else None

    @property
    def generated_before_supplement(self) -> bool:
        """生成过起诉状，但那是补充材料（或改选本案合同）之前的内容。"""
        return self.first_generated_at is not None and self.generated_version is None

    @property
    def edits_before_choice(self) -> dict[str, str]:
        """最近一次改选本案合同之前律师的修改，要律师核对；生成过起诉状的算核对过，没改选过的为空。"""
        if self.generated_version is not None:
            return {}
        return (self.before_supplement or {}).get("edits_before_choice", {})

    @property
    def changed_since_generated(self) -> bool:
        return self.generated_version is not None and self.version > self.generated_version


def thread_config(thread: str) -> dict:
    """读写 LangGraph 某个 thread 时传的配置。"""
    return {"configurable": {"thread_id": thread}}


def _lock_for(loop: asyncio.AbstractEventLoop) -> asyncio.Lock:
    global _init_lock, _init_lock_loop
    if _init_lock is None or _init_lock_loop is not loop:
        _init_lock, _init_lock_loop = asyncio.Lock(), loop
    return _init_lock


async def _add_columns(conn: aiosqlite.Connection, table: str, added: dict[str, str]) -> None:
    """旧库里没有的列就地补上。"""
    async with conn.execute(f"PRAGMA table_info({table})") as cur:
        columns = {row[1] async for row in cur}
    for name, spec in added.items():
        if name not in columns:
            await conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {spec}")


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
            await _add_columns(conn, "run_meta", _ADDED_COLUMNS)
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
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS supplements "
                "(run_id TEXT PRIMARY KEY, thread TEXT NOT NULL, replaces TEXT NOT NULL, "
                "files TEXT NOT NULL, unused TEXT NOT NULL, applied TEXT, created_at REAL NOT NULL, "
                "snapshot_saved INTEGER NOT NULL DEFAULT 0)"
            )
            await _add_columns(conn, "supplements", _ADDED_SUPPLEMENT_COLUMNS)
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
    "thread_id, created_at, owner, version, edits, generated_version, first_generated_at, "
    "COALESCE(graph_thread, thread_id), answers, before_supplement, "
    "(SELECT thread FROM supplements WHERE run_id = run_meta.thread_id), "
    "(SELECT choice FROM supplements WHERE run_id = run_meta.thread_id)"
)


def _record(row: tuple) -> RunRecord:
    run_id, created_at, owner, version, edits, generated_version, first, thread, answers, before, attempt, choice = row
    return RunRecord(
        run_id=run_id,
        created_at=created_at,
        owner=owner,
        version=version,
        edits=json.loads(edits) if edits else {},
        generated_version=generated_version,
        first_generated_at=first,
        thread=thread,
        answers=json.loads(answers) if answers else None,
        before_supplement=json.loads(before) if before else None,
        supplement_thread=attempt,
        supplement_choice=json.loads(choice) if choice else None,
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


async def graph_thread(run_id: str) -> str:
    """案件当前结果所在的 LangGraph thread；没补充过、或没登记过的就是会话编号。"""
    await get_saver()
    assert _conn is not None
    async with _conn.execute(
        "SELECT COALESCE(graph_thread, thread_id) FROM run_meta WHERE thread_id = ?", (run_id,)
    ) as cur:
        row = await cur.fetchone()
    return row[0] if row else run_id


async def _update_latest(run_id: str, change: Callable[[RunRecord], tuple[str, tuple]]) -> bool:
    """
    按最新的登记算出要写什么，再连同版本一起核对着写：读和写之间插进了别处的保存就重来，不会盖掉它。
    change 返回 UPDATE 的赋值与参数。案件已到期或清除的不写，返回 False。
    """
    while (record := await load_run(run_id)) is not None and record.created_at >= _cutoff(None):
        assignments, args = change(record)
        if await _update_run(run_id, None, record.version, assignments, args):
            return True
    return False


def _json(value: object) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False)


async def bump_version(run_id: str, answers: list[dict[str, Any]], decided: Iterable[str]) -> None:
    """
    断点作答已被接受（调用方已核对版本，见 runner.run_resume）：版本加一，别处还停在旧断点的页面随之失效；存下答案；删掉审核页
    对这几栏（decided）的旧修改，否则旧修改会盖住新答案。
    """
    keys = set(decided)

    def without(edits: dict[str, str]) -> dict[str, str]:
        return {k: v for k, v in edits.items() if k not in keys}

    def change(record: RunRecord) -> tuple[str, tuple]:
        before = record.before_supplement
        if before is not None:
            before = {**before, **{k: without(before[k]) for k in ("edits", "edits_before_choice") if k in before}}
        edits = without(record.edits) if record.edits else None
        return (
            "version = version + 1, answers = ?, edits = COALESCE(?, edits), before_supplement = ?",
            (_json(answers), _json(edits), _json(before)),
        )

    await _update_latest(run_id, change)


async def register_supplement(attempt: Supplement) -> None:
    """登记一次补充，换掉上次没成功的那一次。要先于这个 thread 的第一份 checkpoint，否则清理会把它当成没人要的删掉。"""
    await get_saver()
    assert _conn is not None
    await _conn.execute(
        "INSERT OR REPLACE INTO supplements (run_id, thread, replaces, files, unused, choice, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            attempt.run_id, attempt.thread, attempt.replaces,
            _json(attempt.files), _json(attempt.unused), _json(attempt.choice), time.time(),
        ),
    )
    await _conn.commit()


_SUPPLEMENT_COLUMNS = "s.run_id, s.thread, s.replaces, s.files, s.unused, s.applied, s.snapshot_saved, s.choice"


async def _supplement(sql: str, run_id: str) -> Supplement | None:
    """按 _SUPPLEMENT_COLUMNS 查出的一条补充登记。"""
    await get_saver()
    assert _conn is not None
    async with _conn.execute(sql, (run_id,)) as cur:
        row = await cur.fetchone()
    if row is None:
        return None
    files, unused, applied = (json.loads(x) if x else [] for x in row[3:6])
    return Supplement(row[0], row[1], row[2], files, unused, applied, bool(row[6]), json.loads(row[7]) if row[7] else None)


async def load_supplement(run_id: str) -> Supplement | None:
    return await _supplement(f"SELECT {_SUPPLEMENT_COLUMNS} FROM supplements s WHERE s.run_id = ?", run_id)


async def load_swapped(run_id: str) -> Supplement | None:
    """已经换好、还没收尾的那次补充；用一条语句核对，读到的一定是当前结果那一次。"""
    return await _supplement(
        f"SELECT {_SUPPLEMENT_COLUMNS} FROM supplements s JOIN run_meta m ON m.thread_id = s.run_id "
        "WHERE s.run_id = ? AND m.graph_thread = s.thread",
        run_id,
    )


async def mark_snapshot_saved(run_id: str, thread: str) -> None:
    """这次补充的案件快照已经换好，收尾时不再换。"""
    await get_saver()
    assert _conn is not None
    await _conn.execute("UPDATE supplements SET snapshot_saved = 1 WHERE run_id = ? AND thread = ?", (run_id, thread))
    await _conn.commit()


async def supplement_sources() -> set[str]:
    """登记着的各次补充所用原件的 source_id：没成功的还没有案件快照引用，再试成功后要用。"""
    await get_saver()
    assert _conn is not None
    async with _conn.execute("SELECT files FROM supplements") as cur:
        return {f["source_id"] async for row in cur for f in json.loads(row[0]) if f.get("source_id")}


async def unsettled_supplements() -> list[str]:
    """已经换好、还没收尾的案件，原因见 supplement_swap.settle。"""
    await get_saver()
    assert _conn is not None
    async with _conn.execute(
        "SELECT s.run_id FROM supplements s JOIN run_meta m ON m.thread_id = s.run_id "
        "WHERE m.graph_thread = s.thread"
    ) as cur:
        return [row[0] async for row in cur]


async def swap_in_supplement(
    attempt: Supplement,
    old_fields: dict[str, str | None],
    old_finished: bool,
    answers: list[dict[str, Any]],
    applied: list[dict[str, Any]],
) -> bool:
    """
    补充材料的分析成功，一条 UPDATE 换成当前结果：版本加一（别处打开的旧页面、登记表抄下的内容随之失效），回到「待审核」
    （generated_version 置空，生成过的时间保留），记下拿来比变化的旧值与此刻律师的修改。案件已到期或清除的不换，返回 False。

    old_fields、old_finished 是当前结果的系统值与是否已跑完。没跑完、之前又补充过的，上一次的变化还没列给律师看过，仍从上一次的旧值
    比起，不记这一次的。

    改选本案合同的（attempt.choice），另记下此刻律师的修改，审核页提醒核对；改选之后又补充材料的接着带着，生成过起诉状的算核对过。
    """

    def to_check(record: RunRecord) -> dict[str, str]:
        if attempt.choice:
            return record.edits
        return record.edits_before_choice

    def before(record: RunRecord) -> dict[str, Any]:
        kept = None if old_finished else record.before_supplement
        old = kept or {"fields": old_fields, "finished": old_finished}
        return {**old, "edits": record.edits, "edits_before_choice": to_check(record)}

    await get_saver()
    assert _conn is not None
    # 收尾（supplement_swap.settle）要用；先写，免得换完之后、写它之前被重启打断。没换成时留着也无妨，不会用到
    await _conn.execute(
        "UPDATE supplements SET applied = ? WHERE run_id = ? AND thread = ?",
        (_json(applied), attempt.run_id, attempt.thread),
    )
    return await _update_latest(
        attempt.run_id,
        lambda record: (
            "graph_thread = ?, version = version + 1, generated_version = NULL, answers = ?, before_supplement = ?",
            (attempt.thread, _json(answers), _json(before(record))),
        ),
    )


async def drop_supplement(run_id: str, thread: str) -> None:
    """删掉这次补充的登记；登记的已经是另一次的不动。"""
    await get_saver()
    assert _conn is not None
    await _conn.execute("DELETE FROM supplements WHERE run_id = ? AND thread = ?", (run_id, thread))
    await _conn.commit()


async def delete_thread(thread: str) -> None:
    await (await get_saver()).adelete_thread(thread)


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
    """删除超过保留期的会话（checkpoint + 含律师修改的登记 + 补充的登记 + 两种反馈）与没有登记的 checkpoint，返回到期会话数。"""
    saver = await get_saver()
    assert _conn is not None
    cutoff = _cutoff(retention_days)
    expired = await expired_run_ids(retention_days)
    for thread_id in expired:
        # 案件自己的、补充过的各个 thread 随登记删掉后都成了没有登记的，由下面一并删除
        await _conn.execute("DELETE FROM supplements WHERE run_id = ?", (thread_id,))
        await _conn.execute("DELETE FROM run_meta WHERE thread_id = ?", (thread_id,))
        await _conn.execute("DELETE FROM analyze_keys WHERE run_id = ?", (thread_id,))
        await _conn.execute("DELETE FROM feedback WHERE run_id = ?", (thread_id,))
        await _conn.execute("DELETE FROM general_feedback WHERE run_id = ?", (thread_id,))
    # 受理补充的途中案件被清除、登记写在清除之后的：案件不在了，按案件清除再也找不到它
    await _conn.execute("DELETE FROM supplements WHERE run_id NOT IN (SELECT thread_id FROM run_meta)")
    # 清除时正在处理作答的会话，登记删掉之后流程还会写 checkpoint，按登记再也找不到它，所以没有登记的一并删除。
    # 不会误删正常案件：登记总是先于第一份 checkpoint 写入（见 runner._first_analysis、supplement._rerun）
    async with _conn.execute(
        "SELECT thread_id FROM checkpoints UNION SELECT thread_id FROM writes "
        "EXCEPT SELECT COALESCE(graph_thread, thread_id) FROM run_meta "
        "EXCEPT SELECT thread FROM supplements"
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
