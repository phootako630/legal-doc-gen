# 起诉登记库（SQLite，#392）：管理员登记的起诉要求，以及每个案件留下的几项信息（合同编号、被告、工程地点、
# 经办账号、开始与生成时间）、指派律师的确认收到与每次指派（#438）。框架无关的同步函数；对上哪个案件、是什么状态由
# register_match 现算。
#
# 单独一个库文件（config.REGISTER_DB_PATH），不放进 checkpoint 库：登记是手工录入的，要随每日备份保存；
# 案件内容按约定不备份。案件的这几项由 agent/register_sync.py 从会话登记抄来，保留期见 purge()。
# 目录 0700、文件 0600；被告名称、合同编号、备注不进运行日志。
from __future__ import annotations

import os
import sqlite3
import time
import uuid
from collections import defaultdict
from collections.abc import Collection, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import date

from app import config
from app.services import auth_store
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

# receipts：现在的指派律师点了「已收到」（#438）；assignments：每次指派、改派、取消指派。
# 另建表而不在 entries 上加列：旧代码照常读写 entries，旧库也不用补列。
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
    version INTEGER NOT NULL,
    assignee TEXT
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
    linked_entry TEXT,
    linked_at REAL
);
CREATE TABLE IF NOT EXISTS dismissed (
    entry_id TEXT NOT NULL,
    case_ref TEXT NOT NULL,
    PRIMARY KEY (entry_id, case_ref)
);
CREATE TABLE IF NOT EXISTS launched (at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS receipts (
    entry_id TEXT PRIMARY KEY,
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY,
    entry_id TEXT NOT NULL,
    assignee_before TEXT,
    assignee TEXT,
    at REAL NOT NULL,
    assigned_by TEXT
);
"""

# 换人后前一位的确认作废，改回原来的律师也要重新确认：中间换过人，他可能以为不归自己了。登记删除时两张表的记录一起删。
# 写成触发器：回滚到不认识这两张表的旧代码后，改派、删除登记也照样执行。要用到 assignee，补完列再建。
_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS reassigned AFTER UPDATE OF assignee ON entries
WHEN OLD.assignee IS NOT NEW.assignee
BEGIN
    DELETE FROM receipts WHERE entry_id = OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS entry_deleted AFTER DELETE ON entries
BEGIN
    DELETE FROM receipts WHERE entry_id = OLD.id;
    DELETE FROM assignments WHERE entry_id = OLD.id;
END;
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
    """管理员填的内容。assignee 是指派律师的账号，空为没指派；keep_assignee：没说指派给谁，更新时保留原来的。"""

    defendant: str
    contract_no: str
    received_on: date
    note: str = ""
    assignee: str | None = None
    keep_assignee: bool = False


@dataclass
class ImportItem:
    """确认导入的一行：entry_id 为空是新增，否则按所见版本更新那一条。"""

    values: EntryInput
    entry_id: str | None = None
    version: int | None = None


@dataclass
class BatchItem:
    """
    批量登记的一条。confirmed_duplicates：管理员确认是同一合同再次要求起诉时，看到的同编号登记的 id，只与同一批前面的
    重复时是空列表；没确认过为 None。确认只对当时看到的登记有效：之后别人又登记了同一编号，仍要拦下再问。
    """

    values: EntryInput
    confirmed_duplicates: list[str] | None = None


@dataclass
class Assignment:
    """一次指派：before 为空是从没指派改为指派，assignee 为空是取消指派。都是账号。"""

    before: str | None
    assignee: str | None
    at: float
    by: str | None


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


@dataclass
class ExpiredCase:
    """到期案件给发起律师本人看的几项（范围见 docs/adr/0003），补传定稿时认得出是哪一件。没识别出来的名称为空串。"""

    run_id: str
    defendant: str
    project_site: str
    generated_at: float | None  # 第一次生成起诉状的时间；没记上的为空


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
    _add_assignee_column(conn)
    conn.executescript(_TRIGGERS)
    return conn


def _add_assignee_column(conn: sqlite3.Connection) -> None:
    """#413 之前建的库就地补列；旧代码按列名读写，回滚后照常能用。"""

    def missing() -> bool:
        return "assignee" not in {row[1] for row in conn.execute("PRAGMA table_info(entries)")}

    if missing():
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            if missing():  # 拿到写锁后重查：另一个连接可能刚补完
                conn.execute("ALTER TABLE entries ADD COLUMN assignee TEXT")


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
    "id, defendant, contract_no, received_on, note, mark, marked_at, created_at, updated_at, updated_by, version, "
    "assignee"
)
_ENTRY_SELECT = (
    f"SELECT {_ENTRY_COLUMNS}, (SELECT r.at FROM receipts r WHERE r.entry_id = entries.id) FROM entries"
)
_BRIEF_COLUMNS = (
    "ref, owner, contract_no, defendant, project_site, started_at, expires_at, generated_at, linked_entry, linked_at"
)


def _entry(row: tuple) -> Entry:
    return Entry(*row[:3], date.fromisoformat(row[3]), *row[4:])


def _entries(conn: sqlite3.Connection) -> list[Entry]:
    return [_entry(r) for r in conn.execute(_ENTRY_SELECT)]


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


def expired_cases(owner: str | None, now: float | None = None) -> list[ExpiredCase]:
    """这个账号发起、已经到期的案件，按第一次生成的时间排，晚的在前；到期的界线与「我的案件」（checkpoint.list_runs）相接，不重不漏。"""
    with _read() as conn:
        rows = conn.execute(
            "SELECT run_id, defendant, project_site, generated_at FROM case_briefs "
            "WHERE owner IS ? AND expires_at < ? ORDER BY COALESCE(generated_at, started_at) DESC",
            (owner, time.time() if now is None else now),
        )
        return [ExpiredCase(*r) for r in rows]


def assignment_history() -> dict[str, list[Assignment]]:
    """登记编号 → 先后指派给过谁，先发生的在前。#438 上线前的没有记录。"""
    history: dict[str, list[Assignment]] = defaultdict(list)
    with _read() as conn:
        rows = conn.execute("SELECT entry_id, assignee_before, assignee, at, assigned_by FROM assignments ORDER BY id")
        for entry_id, *rest in rows:
            history[entry_id].append(Assignment(*rest))
    return history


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


def _active_accounts() -> set[str]:
    return {u.username for u in auth_store.list_users() if u.active}


def _require_assignable(assignee: str | None, active: set[str], before: str | None = None) -> None:
    """指派给的账号要存在、启用着；原来就指派给他、后来账号停用的，可以原样保留。"""
    if assignee is not None and assignee != before and assignee not in active:
        raise RegisterError("指派的律师账号已停用或不存在，请重新选择")


def _require(conn: sqlite3.Connection, entry_id: str, version: int | None = None) -> Entry:
    row = conn.execute(f"{_ENTRY_SELECT} WHERE id = ?", (entry_id,)).fetchone()
    if row is None:
        raise EntryNotFound("这条登记已被删除，请刷新后再看")
    entry = _entry(row)
    if version is not None and entry.version != version:
        raise EntryChanged("这条登记刚被别人改过，请刷新后再改")
    return entry


def _require_new_number(conn: sqlite3.Connection, contract_no: str, except_ids: Collection[str] = ()) -> None:
    key = normalize_key(contract_no)
    dates = sorted(
        e.received_on.isoformat()
        for e in _entries(conn)
        if e.id not in except_ids and normalize_key(e.contract_no) == key
    )
    if dates:
        raise DuplicateEntry(f"合同编号「{contract_no}」已登记过（收到日期 {'、'.join(dates)}）")


def _insert(conn: sqlite3.Connection, v: EntryInput, user: str | None, now: float | None = None) -> str:
    entry_id, now = uuid.uuid4().hex, time.time() if now is None else now
    conn.execute(
        f"INSERT INTO entries ({_ENTRY_COLUMNS}) VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?, 1, ?)",
        (entry_id, v.defendant, v.contract_no, v.received_on.isoformat(), v.note, now, now, user, v.assignee),
    )
    _record_assignment(conn, entry_id, None, v.assignee, user)
    return entry_id


def _record_assignment(
    conn: sqlite3.Connection, entry_id: str, before: str | None, assignee: str | None, user: str | None
) -> None:
    """换了人才记；前一位的确认由触发器作废（见 _TRIGGERS）。"""
    if before == assignee:
        return
    conn.execute(
        "INSERT INTO assignments (entry_id, assignee_before, assignee, at, assigned_by) VALUES (?, ?, ?, ?, ?)",
        (entry_id, before, assignee, time.time(), user),
    )


def _update(conn: sqlite3.Connection, entry_id: str, user: str | None, assignments: str, *args: object) -> None:
    conn.execute(
        f"UPDATE entries SET {assignments}, updated_at = ?, updated_by = ?, version = version + 1 WHERE id = ?",
        (*args, time.time(), user, entry_id),
    )


def _update_values(
    conn: sqlite3.Connection, before: Entry, v: EntryInput, user: str | None, active: set[str]
) -> None:
    assignee = before.assignee if v.keep_assignee else v.assignee
    _require_assignable(assignee, active, before.assignee)
    _update(
        conn, before.id, user, "defendant = ?, contract_no = ?, received_on = ?, note = ?, assignee = ?",
        v.defendant, v.contract_no, v.received_on.isoformat(), v.note, assignee,
    )
    _record_assignment(conn, before.id, before.assignee, assignee, user)


def _add(
    conn: sqlite3.Connection, values: EntryInput, user: str | None, active: set[str],
    allow_duplicate: bool = False, except_ids: Collection[str] = (), now: float | None = None,
) -> str:
    """
    检查后新增一条，返回编号：单条新增与批量登记的规则在这里保持一致。allow_duplicate 完全不查编号重复，except_ids
    只是查重时不算这几条。导入的查重口径不同，见 import_entries。
    """
    v = clean_input(values)
    _require_assignable(v.assignee, active)
    if not allow_duplicate:
        _require_new_number(conn, v.contract_no, except_ids)
    return _insert(conn, v, user, now)


def add_entry(
    values: EntryInput, user: str | None, allow_duplicate: bool = False, case_ref: str | None = None
) -> str:
    """新增一条登记，返回编号。case_ref：给没找到登记的案件补登时，同时把那个案件对到这一条。"""
    active = _active_accounts()
    with _write() as conn:
        entry_id = _add(conn, values, user, active, allow_duplicate)
        if case_ref is not None:
            _link(conn, entry_id, case_ref)
    return entry_id


def add_entries(items: list[BatchItem], user: str | None) -> None:
    """
    批量登记；有一条不能保存就全部不保存，原因前写明是第几条。编号重复与单条新增一样要先确认，同一批里
    前面几条的编号也算登记过。
    """
    active = _active_accounts()
    with _write() as conn:
        now = time.time()  # 同一批的算同时登记，见 import_entries
        added: list[str] = []
        for n, item in enumerate(items, start=1):
            confirmed = item.confirmed_duplicates
            except_ids = [] if confirmed is None else [*confirmed, *added]
            try:
                added.append(_add(conn, item.values, user, active, except_ids=except_ids, now=now))
            except RegisterError as exc:
                raise type(exc)(f"第 {n} 条：{exc}") from exc


def update_entry(
    entry_id: str, version: int, values: EntryInput, user: str | None, allow_duplicate: bool = False
) -> None:
    v, active = clean_input(values), _active_accounts()
    with _write() as conn:
        before = _require(conn, entry_id, version)
        if not allow_duplicate and normalize_key(before.contract_no) != normalize_key(v.contract_no):
            _require_new_number(conn, v.contract_no, except_ids=[entry_id])
        _update_values(conn, before, v, user, active)


def set_mark(entry_id: str, version: int, mark: Mark | None, user: str | None) -> None:
    """标为「未用系统，已完成」/「不用处理」；mark 为 None 是撤销，状态重新按案件推出。"""
    with _write() as conn:
        _require(conn, entry_id, version)
        _update(conn, entry_id, user, "mark = ?, marked_at = ?", mark, time.time() if mark else None)


def acknowledge(entry_id: str, user: str) -> None:
    """
    指派律师确认收到，记第一次的时间。不算修改登记：version、最后修改人都不变，否则管理员正在编辑的会保存不了。
    打开页面后登记的状态变了（如已经开始）也照记，律师确实看到了。
    """
    with _write() as conn:
        # 不存在与不是本人的不区分：律师不能借此知道别人有没有这条登记
        if conn.execute("SELECT 1 FROM entries WHERE id = ? AND assignee = ?", (entry_id, user)).fetchone() is None:
            raise EntryNotFound("这条起诉要求已不在您名下，可能已改派或删除")
        conn.execute(
            "INSERT INTO receipts (entry_id, at) VALUES (?, ?) ON CONFLICT(entry_id) DO NOTHING",
            (entry_id, time.time()),
        )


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
        raise RegisterError("有两行要更新同一条登记，请把其中一行改选另一条，或改为不导入")
    active = _active_accounts()
    with _write() as conn:
        now = time.time()  # 同一批的算同时登记：哪一条先写进库，不影响案件算到哪一条
        taken = {(normalize_key(e.contract_no), e.received_on) for e in _entries(conn)}
        for item in items:
            v = clean_input(item.values)
            if item.entry_id is None:
                if (normalize_key(v.contract_no), v.received_on) in taken:
                    raise EntryChanged(f"合同编号「{v.contract_no}」刚被登记过，请重新上传表格比对")
                _require_assignable(v.assignee, active)
                _insert(conn, v, user, now)
                added += 1
            else:
                before = _require(conn, item.entry_id, item.version)
                _update_values(conn, before, v, user, active)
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
    """撤销这条登记上的人工对应，回到按规则自动对。"""
    with _write() as conn:
        _require(conn, entry_id)
        _unlink(conn, entry_id)
        _update(conn, entry_id, user, "id = id")


def dismiss_case(entry_id: str, case_ref: str, user: str | None) -> None:
    """管理员确认不是同一件：这条登记不再提示核对这个案件，也不自动算上它；仍可人工对上。"""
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
    - 登记：完成（生成、未用系统，已完成、不用处理）满 REGISTER_RETENTION_DAYS 天的，连同对上的、以及因为这一条才没自动
      对上的案件信息：留下后一种，登记没了它们会自己算到别的登记上，让没人做过的显示已生成。这些案件里还有没到期的
      （最近几天又重做过），等都到期了再一起清，最多晚 CASE_RETENTION_DAYS 天：案件还在时清掉，下次同步又会抄回来。
      没完成的一直留着；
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
            tied = cases + view.held.get(v.entry.id, [])
            if done is not None and done < cutoff and all(c.expires_at <= now for c in tied):
                _delete(conn, v.entry.id)
                refs |= {c.ref for c in tied}
                entries += 1
        refs |= {
            c.ref for c in view.unmatched
            if (c.expires_at <= now if c.generated_at is None else c.generated_at < cutoff)
        }
        for ref in refs:
            conn.execute("DELETE FROM case_briefs WHERE ref = ?", (ref,))
            conn.execute("DELETE FROM dismissed WHERE case_ref = ?", (ref,))
    return entries, len(refs)
