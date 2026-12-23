# 起诉登记库（SQLite，#392）：管理员登记的起诉要求，以及每个案件留下的几项信息（合同编号、被告、工程地点、
# 经办账号、开始与生成时间）。框架无关的同步函数；对上哪个案件、是什么状态由 register_match 现算。
#
# 单独一个库文件（config.REGISTER_DB_PATH），不放进 checkpoint 库：登记是手工录入的，要随每日备份保存；
# 案件内容按约定不备份。案件的这几项由 agent/register_sync.py 从会话登记抄来，保留期见 purge()。
# 目录 0700、文件 0600；被告名称、合同编号、备注不进运行日志。
from __future__ import annotations

import os
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import date

from app import config
from app.services.register_match import (
    CaseBrief,
    Entry,
    Mark,
    RegisterView,
    build_view,
    cn_date,
    completed_at,
    normalize_key,
    strip_invisible,
)

DEFENDANT_MAX, CONTRACT_NO_MAX, NOTE_MAX = 200, 100, 1000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id TEXT PRIMARY KEY,
    defendant TEXT NOT NULL,
    contract_no TEXT NOT NULL,
    received_on TEXT NOT NULL,
    note TEXT NOT NULL,
    mark TEXT,
    marked_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    updated_by TEXT,
    version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS case_briefs (
    run_id TEXT PRIMARY KEY,
    ref TEXT NOT NULL UNIQUE,
    owner TEXT,
    contract_no TEXT NOT NULL,
    defendant TEXT NOT NULL,
    project_site TEXT NOT NULL,
    started_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    generated_at REAL,
    case_version INTEGER NOT NULL,
    settled INTEGER NOT NULL,
    linked_entry TEXT
);
CREATE TABLE IF NOT EXISTS dismissed (
    entry_id TEXT NOT NULL,
    case_ref TEXT NOT NULL,
    PRIMARY KEY (entry_id, case_ref)
);
CREATE TABLE IF NOT EXISTS launched (at REAL NOT NULL);
"""


class RegisterError(ValueError):
    """面向管理员的中文错误（没填、日期不对等）。"""


class EntryNotFound(RegisterError):
    """登记（或案件）已被删除或清除。"""


class EntryChanged(RegisterError):
    """别的管理员刚改过这一条。"""


class DuplicateEntry(RegisterError):
    """同一合同编号已登记过，要管理员确认再加。"""


@dataclass
class EntryInput:
    """管理员填的内容。"""

    defendant: str
    contract_no: str
    received_on: date
    note: str = ""


@dataclass
class ImportItem:
    """确认导入的一行：entry_id 为空是新增，否则按所见版本更新那一条。"""

    values: EntryInput
    entry_id: str | None = None
    version: int | None = None


@dataclass
class SyncedCase:
    """从会话登记抄来的一个案件；contract_no 等为 None 表示这次没读到，保留原来的。"""

    run_id: str
    owner: str | None
    contract_no: str | None
    defendant: str | None
    project_site: str | None
    started_at: float
    expires_at: float
    generated_at: float | None
    case_version: int
    settled: bool


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    """case_briefs 后加的列：旧库打开时就地补上，新库建表后走同一条路。"""

    def missing() -> bool:
        return "linked_at" not in {row[1] for row in conn.execute("PRAGMA table_info(case_briefs)")}

    if not missing():
        return
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if missing():  # 拿到写锁后重查：另一个连接可能刚补完
            conn.execute("ALTER TABLE case_briefs ADD COLUMN linked_at REAL")


def _connect() -> sqlite3.Connection:
    path = config.REGISTER_DB_PATH
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path) or ".", mode=0o700, exist_ok=True)
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
    os.chmod(path, 0o600)
    conn = sqlite3.connect(path, timeout=10)
    # 删除时把内容一并抹掉：否则留在空闲页里，还能从库文件里找到
    conn.execute("PRAGMA secure_delete = ON")
    conn.executescript(_SCHEMA)
    _add_missing_columns(conn)
    return conn


@contextmanager
def _read() -> Iterator[sqlite3.Connection]:
    with closing(_connect()) as conn:
        yield conn


@contextmanager
def _write() -> Iterator[sqlite3.Connection]:
    """一开始就拿写锁：版本核对、重复检查不会被另一位管理员的修改穿插；中途抛异常整体回滚。"""
    with closing(_connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        yield conn


def launched_at() -> float:
    """登记表上线的时间（库第一次打开时记下）：只计入之后开始的案件，之前的律师没被告知，不补。"""
    with _write() as conn:
        row = conn.execute("SELECT at FROM launched").fetchone()
        if row is None:
            row = (time.time(),)
            conn.execute("INSERT INTO launched VALUES (?)", row)
    return row[0]


# ── 读 ────────────────────────────────────────────────────────────────────────

_ENTRY_COLUMNS = (
    "id, defendant, contract_no, received_on, note, mark, marked_at, created_at, updated_at, updated_by, version"
)
_BRIEF_COLUMNS = (
    "ref, owner, contract_no, defendant, project_site, started_at, expires_at, generated_at, linked_entry, linked_at"
)


def _entry(row: tuple) -> Entry:
    return Entry(*row[:3], date.fromisoformat(row[3]), *row[4:])


def _entries(conn: sqlite3.Connection) -> list[Entry]:
    return [_entry(r) for r in conn.execute(f"SELECT {_ENTRY_COLUMNS} FROM entries")]


def _view(conn: sqlite3.Connection, now: float) -> RegisterView:
    cases = [CaseBrief(*r) for r in conn.execute(f"SELECT {_BRIEF_COLUMNS} FROM case_briefs")]
    dismissed = set(conn.execute("SELECT entry_id, case_ref FROM dismissed"))
    return build_view(_entries(conn), cases, dismissed, now)


def load_view(now: float | None = None) -> RegisterView:
    with _read() as conn:
        return _view(conn, time.time() if now is None else now)


def list_entries() -> list[Entry]:
    with _read() as conn:
        return _entries(conn)


# ── 登记的增删改 ───────────────────────────────────────────────────────────────


def clean_input(values: EntryInput) -> EntryInput:
    """去掉看不见的字符（换行、制表符保留）和首尾空白，再检查必填、长度与日期；原文写法（全角、大小写）不改。"""

    def clean(text: str) -> str:
        return strip_invisible(text, keep="\n\t").strip()

    cleaned = replace(
        values,
        defendant=clean(values.defendant),
        contract_no=clean(values.contract_no),
        note=clean(values.note),
    )
    for text, label, limit in (
        (cleaned.defendant, "被告名称", DEFENDANT_MAX),
        (cleaned.contract_no, "合同编号", CONTRACT_NO_MAX),
        (cleaned.note, "备注", NOTE_MAX),
    ):
        if len(text) > limit:
            raise RegisterError(f"{label}不能超过 {limit} 个字")
    if not cleaned.defendant:
        raise RegisterError("请填写被告名称")
    if not normalize_key(cleaned.contract_no):
        raise RegisterError("请填写合同编号")
    if cleaned.received_on > cn_date(time.time()):
        raise RegisterError("收到邮件日期不能晚于今天")
    if cleaned.received_on.year < 2000:
        raise RegisterError("收到邮件日期的年份不对")
    return cleaned


def _require(conn: sqlite3.Connection, entry_id: str, version: int | None = None) -> Entry:
    row = conn.execute(f"SELECT {_ENTRY_COLUMNS} FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if row is None:
        raise EntryNotFound("这条登记已被删除，请刷新后再看")
    entry = _entry(row)
    if version is not None and entry.version != version:
        raise EntryChanged("这条登记刚被别人改过，请刷新后再改")
    return entry


def _require_new_number(conn: sqlite3.Connection, contract_no: str, except_id: str | None = None) -> None:
    key = normalize_key(contract_no)
    dates = sorted(
        e.received_on.isoformat()
        for e in _entries(conn)
        if e.id != except_id and normalize_key(e.contract_no) == key
    )
    if dates:
        raise DuplicateEntry(f"合同编号「{contract_no}」已登记过（收到日期 {'、'.join(dates)}）")


def _insert(conn: sqlite3.Connection, v: EntryInput, user: str | None) -> str:
    entry_id, now = uuid.uuid4().hex, time.time()
    conn.execute(
        f"INSERT INTO entries ({_ENTRY_COLUMNS}) VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?, 1)",
        (entry_id, v.defendant, v.contract_no, v.received_on.isoformat(), v.note, now, now, user),
    )
    return entry_id


def _update(conn: sqlite3.Connection, entry_id: str, user: str | None, assignments: str, *args: object) -> None:
    conn.execute(
        f"UPDATE entries SET {assignments}, updated_at = ?, updated_by = ?, version = version + 1 WHERE id = ?",
        (*args, time.time(), user, entry_id),
    )


def _update_values(conn: sqlite3.Connection, entry_id: str, v: EntryInput, user: str | None) -> None:
    _update(
        conn, entry_id, user, "defendant = ?, contract_no = ?, received_on = ?, note = ?",
        v.defendant, v.contract_no, v.received_on.isoformat(), v.note,
    )


def add_entry(
    values: EntryInput, user: str | None, allow_duplicate: bool = False, case_ref: str | None = None
) -> str:
    """新增一条登记，返回编号。case_ref：从「系统里有、表里没有」补登时，同时把那个案件对到这一条。"""
    v = clean_input(values)
    with _write() as conn:
        if not allow_duplicate:
            _require_new_number(conn, v.contract_no)
        entry_id = _insert(conn, v, user)
        if case_ref is not None:
            _link(conn, entry_id, case_ref)
    return entry_id


def update_entry(
    entry_id: str, version: int, values: EntryInput, user: str | None, allow_duplicate: bool = False
) -> None:
    v = clean_input(values)
    with _write() as conn:
        before = _require(conn, entry_id, version)
        if not allow_duplicate and normalize_key(before.contract_no) != normalize_key(v.contract_no):
            _require_new_number(conn, v.contract_no, except_id=entry_id)
        _update_values(conn, entry_id, v, user)


def set_mark(entry_id: str, version: int, mark: Mark | None, user: str | None) -> None:
    """标为「系统外完成」/「不用处理」；mark 为 None 是撤销，状态重新按案件推出。"""
    with _write() as conn:
        _require(conn, entry_id, version)
        _update(conn, entry_id, user, "mark = ?, marked_at = ?", mark, time.time() if mark else None)


def _delete(conn: sqlite3.Connection, entry_id: str) -> None:
    conn.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
    conn.execute("DELETE FROM dismissed WHERE entry_id = ?", (entry_id,))
    _unlink(conn, entry_id)


def delete_entry(entry_id: str, version: int) -> None:
    with _write() as conn:
        _require(conn, entry_id, version)
        _delete(conn, entry_id)


def import_entries(items: list[ImportItem], user: str | None) -> tuple[int, int]:
    """保存管理员确认过的导入内容，返回 (新增, 更新) 条数；有一行不能保存就全部不保存。不删除任何登记。"""
    added = updated = 0
    targets = [i.entry_id for i in items if i.entry_id is not None]
    if len(targets) != len(set(targets)):
        raise RegisterError("有两行要更新同一条登记，请把其中一行改为新增")
    with _write() as conn:
        taken = {(normalize_key(e.contract_no), e.received_on) for e in _entries(conn)}
        for item in items:
            v = clean_input(item.values)
            if item.entry_id is None:
                if (normalize_key(v.contract_no), v.received_on) in taken:
                    raise EntryChanged(f"合同编号「{v.contract_no}」刚被登记过，请重新上传表格比对")
                _insert(conn, v, user)
                added += 1
            else:
                _require(conn, item.entry_id, item.version)
                _update_values(conn, item.entry_id, v, user)
                updated += 1
    return added, updated


# ── 案件与登记的人工对应 ─────────────────────────────────────────────────────────


def _link(conn: sqlite3.Connection, entry_id: str, case_ref: str, linked_at: float | None = None) -> None:
    """linked_at 为空：补登的登记本来就是为这个案件建的，从案件做完起就算完成。"""
    cur = conn.execute(
        "UPDATE case_briefs SET linked_entry = ?, linked_at = ? WHERE ref = ?", (entry_id, linked_at, case_ref)
    )
    if cur.rowcount == 0:
        raise EntryNotFound("这个案件的记录已清除，请刷新后再看")


def _unlink(conn: sqlite3.Connection, entry_id: str) -> None:
    conn.execute(
        "UPDATE case_briefs SET linked_entry = NULL, linked_at = NULL WHERE linked_entry = ?", (entry_id,)
    )


def link_case(entry_id: str, case_ref: str, user: str | None) -> None:
    """管理员确认这个案件就是这条登记；之后自动规则不再改动。"""
    with _write() as conn:
        _require(conn, entry_id)
        _link(conn, entry_id, case_ref, time.time())
        _update(conn, entry_id, user, "id = id")


def unlink_cases(entry_id: str, user: str | None) -> None:
    """撤销这条登记上的人工对应，回到按合同编号自动对。"""
    with _write() as conn:
        _require(conn, entry_id)
        _unlink(conn, entry_id)
        _update(conn, entry_id, user, "id = id")


def dismiss_case(entry_id: str, case_ref: str, user: str | None) -> None:
    """管理员确认不是同一件：这条登记不再提示核对这个案件。"""
    with _write() as conn:
        _require(conn, entry_id)
        conn.execute("INSERT OR IGNORE INTO dismissed VALUES (?, ?)", (entry_id, case_ref))
        _update(conn, entry_id, user, "id = id")


# ── 案件信息的同步与清理 ─────────────────────────────────────────────────────────


def settled_versions() -> dict[str, int]:
    """已跑完的案件抄到的版本：版本没变，合同编号等就没变，不用再读一遍案件。"""
    with _read() as conn:
        return dict(conn.execute("SELECT run_id, case_version FROM case_briefs WHERE settled = 1"))


def save_cases(cases: list[SyncedCase]) -> None:
    """写入或更新案件的几项信息。生成时间只记第一次；没读到的内容保留原来的；旧版本不盖新版本。"""
    with _write() as conn:
        for c in cases:
            conn.execute(
                "INSERT INTO case_briefs (run_id, ref, owner, contract_no, defendant, project_site, "
                "started_at, expires_at, generated_at, case_version, settled) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(run_id) DO UPDATE SET "
                "contract_no = COALESCE(?, contract_no), defendant = COALESCE(?, defendant), "
                "project_site = COALESCE(?, project_site), expires_at = excluded.expires_at, "
                "generated_at = COALESCE(generated_at, excluded.generated_at), "
                "case_version = excluded.case_version, settled = excluded.settled "
                "WHERE excluded.case_version >= case_version",
                (
                    c.run_id, uuid.uuid4().hex, c.owner, c.contract_no or "", c.defendant or "",
                    c.project_site or "", c.started_at, c.expires_at, c.generated_at, c.case_version,
                    int(c.settled), c.contract_no, c.defendant, c.project_site,
                ),
            )


def purge(now: float | None = None) -> tuple[int, int]:
    """
    清除到期的记录，返回 (登记, 案件信息) 条数：
    - 登记：完成（生成、系统外完成、不用处理）满 REGISTER_RETENTION_DAYS 天的，连同对上的、以及因为这一条才没自动
      对上的案件信息：留下后一种，登记没了它们会自己算到别的登记上，让没人做过的显示已生成。没完成的一直留着；
    - 没对上登记的案件信息：没生成的随案件到期，生成过的从生成算起同样的天数。
    """
    now = time.time() if now is None else now
    cutoff = now - config.REGISTER_RETENTION_DAYS * 86400
    entries, refs = 0, set()
    with _write() as conn:
        view = _view(conn, now)
        for v in view.entries:
            cases = view.assigned.get(v.entry.id, [])
            done = completed_at(v.entry, cases)
            if done is not None and done < cutoff:
                _delete(conn, v.entry.id)
                refs |= {c.ref for c in cases + view.held.get(v.entry.id, [])}
                entries += 1
        refs |= {
            c.ref for c in view.unmatched
            if (c.expires_at <= now if c.generated_at is None else c.generated_at < cutoff)
        }
        for ref in refs:
            conn.execute("DELETE FROM case_briefs WHERE ref = ?", (ref,))
            conn.execute("DELETE FROM dismissed WHERE case_ref = ?", (ref,))
    return entries, len(refs)
