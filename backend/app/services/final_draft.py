# 定稿（#452）：律师下载起诉状后自行修改（或确认不用修改）、实际使用的那一份文书，自愿交回，存进案件快照。
# 为什么留、留多久、谁能看：docs/adr/0003-keep-final-drafts.md。
#
# 放在该案件的快照目录里（布局见 case_snapshot.py）：
#   final_draft.json        交的是文件还是「未修改」、时间，以及交上时所对应的系统全文、最终字段和生成时间
#   final_draft-<编号>.docx  定稿原文件；不存原来的文件名，它常含当事人名称
#   final_draft_dismissed   空文件：律师把这个到期案件从「待补传定稿」里去掉了（#453）。放在这里而不放登记库：
#                           只跟定稿有关，不该影响登记状态、进每日备份；随快照一起删，不用另外清理
# 与 case.json 分开：重新生成会整份改写 case.json；清理按 case.json 的修改时间算保留期，这里从不碰它，所以不延长。
#
# 归属只看快照里记的发起账号：案件 7 天到期后会话登记已清除，只有快照还知道是谁的。
# 与写案件快照不同，这里没存上要让律师知道：出错照常抛出，由路由说明。
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel

from app import config
from app.services import case_snapshot
from app.services.case_mention import mentions_case
from app.services.docx_check import docx_text
from app.services.snapshot_store import write_bytes, write_text

logger = logging.getLogger(__name__)
_RECORD = "final_draft.json"
_DOCX_PREFIX = "final_draft-"
_DISMISSED = "final_draft_dismissed"

DraftStatus = Literal["none", "unmodified", "uploaded", "outdated"]


class FinalDraft(BaseModel):
    """一个案件的定稿状态。outdated：交上（或标记未修改）之后又重新生成过起诉状。"""

    status: DraftStatus
    at: float | None = None  # 什么时候交上、标记的


class NotSubmittable(Exception):
    """不存在、不是本人的、快照已清除、还没生成过起诉状：对外不区分。"""


class NeedsConfirmation(Exception):
    """文件里既没有本案合同编号，也没有被告名称，可能传成了别的案件。"""


class AlreadySubmitted(Exception):
    """补传时已经交过了：案件到期后不能再更换，已交的原样不动。"""


def enabled() -> bool:
    return config.FINAL_DRAFT_ENABLED and config.SNAPSHOT_ENABLED


def _load_case(run_id: str, user: str | None) -> dict[str, Any]:
    case = case_snapshot.load(run_id)
    if case is None or case.get("owner") != user or not case.get("generated_at"):
        raise NotSubmittable
    return case


def _load_record(run_id: str) -> dict[str, Any] | None:
    try:
        with open(os.path.join(case_snapshot.case_dir(run_id), _RECORD), encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return None


def load_draft(run_id: str) -> tuple[dict[str, Any], bytes | None] | None:
    """
    定稿的记录与文件内容（标记未修改的没有文件），没交过为 None。只给维护者导出 eval 案卷用（#454）：
    不看开关（关掉之后已有的仍可导出）、不核对归属，不能给接口用。
    """
    record = _load_record(run_id)
    if record is None:
        return None
    if not record["file"]:
        return record, None
    with open(os.path.join(case_snapshot.case_dir(run_id), record["file"]), "rb") as fh:
        return record, fh.read()


def state(run_id: str, user: str | None) -> FinalDraft | None:
    """定稿状态，页面据此显示入口；功能没开、或这个案件不能提交时为 None。读不出时也为 None，不影响案件列表。"""
    if not enabled():
        return None
    try:
        case, record = _load_case(run_id, user), _load_record(run_id)
        if record is None:
            return FinalDraft(status="none")
        current = record["generated_at"] == case["generated_at"]
        return FinalDraft(status=record["kind"] if current else "outdated", at=record["at"])
    except NotSubmittable:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("读取定稿状态失败：%s", type(exc).__name__)
        return None


def is_pending(run_id: str, user: str | None) -> bool | None:
    """
    能交、还没交过、也没有从待补传里去掉。交过之后又重新生成的算交过。案件到没到期由调用方判断。
    None：快照一时读不出，不知道能不能交，要让律师知道没列全。内容损坏的不算：刷新也好不了，本来就交不了，
    等于已清除；说没列全的话，提示会一直留到快照清除。
    """
    # 交过、去掉了的不用再读快照，读不出也不用提醒；记录只看在不在，损坏了也是交过
    folder = case_snapshot.case_dir(run_id)
    if any(os.path.exists(os.path.join(folder, name)) for name in (_RECORD, _DISMISSED)):
        return False
    try:
        _load_case(run_id, user)
    except NotSubmittable:
        return False
    except (OSError, ValueError) as exc:
        logger.warning("读取待补传案件的快照失败：%s", type(exc).__name__)
        return None if isinstance(exc, OSError) else False
    return True


def dismiss(run_id: str, user: str | None) -> None:
    """从待补传里去掉，不影响交定稿本身。"""
    with case_snapshot.CASES_LOCK:
        _load_case(run_id, user)
        write_text(os.path.join(case_snapshot.case_dir(run_id), _DISMISSED), "")


def submit(
    run_id: str, user: str | None, filename: str, content: bytes, confirmed: bool, late: bool
) -> FinalDraft:
    """
    存下定稿，换掉之前交的。文件不能用抛 UnsupportedFileError；认不出是本案的、律师又没确认过，抛 NeedsConfirmation。
    late：从「待补传定稿」里交的，已经交过就不换，抛 AlreadySubmitted。
    """
    case = _load_case(run_id, user)
    text = docx_text(filename, content)
    if not confirmed and not mentions_case(text, case["final"]):
        raise NeedsConfirmation
    return _store(run_id, user, "uploaded", content, late)


def mark_unmodified(run_id: str, user: str | None, late: bool) -> FinalDraft:
    """律师没改，直接用了系统生成的那一份；之前交过文件的一并删掉。late 同 submit。"""
    return _store(run_id, user, "unmodified", None, late)


def withdraw(run_id: str, user: str | None) -> FinalDraft:
    """撤回：删掉文件与记录。先删文件：中途出错时状态还在，律师能再撤一次。"""
    with case_snapshot.CASES_LOCK:
        _load_case(run_id, user)
        folder = case_snapshot.case_dir(run_id)
        _remove_docx(folder)
        try:
            os.remove(os.path.join(folder, _RECORD))
        except FileNotFoundError:
            pass
    return FinalDraft(status="none")


def _store(
    run_id: str, user: str | None, kind: Literal["unmodified", "uploaded"], content: bytes | None, late: bool
) -> FinalDraft:
    # 同一案件一次只存一份，也不与到期清理同时进行：否则清理刚删掉的目录会被重新建出来，多留 180 天
    with case_snapshot.CASES_LOCK:
        case = _load_case(run_id, user)  # 检查文件期间可能到期清除、重新生成过，以现在的为准
        folder = case_snapshot.case_dir(run_id)
        # 待补传列表可能是旧的：另一个标签页交过了，或上次已经存上、只是没收到答复。拿着锁看，两份同时到也只存一份；
        # 只看记录在不在，损坏了也是交过
        if late and os.path.exists(os.path.join(folder, _RECORD)):
            raise AlreadySubmitted
        previous = (_load_record(run_id) or {}).get("file")
        name = f"{_DOCX_PREFIX}{uuid.uuid4().hex}.docx" if content is not None else None
        record = {
            "kind": kind,
            "at": time.time(),
            "file": name,
            "generated_at": case["generated_at"],
            "final": case["final"],
            "system_text": case.get("system_text"),  # 功能打开之前生成的没有
        }
        try:
            if name and content is not None:
                write_bytes(os.path.join(folder, name), content)
            write_text(os.path.join(folder, _RECORD), json.dumps(record, ensure_ascii=False, indent=1))
        except BaseException:
            _remove_docx(folder, keep=previous)  # 没存上：之前交的还在，这次的不留
            raise
        _remove_docx(folder, keep=name)
    return FinalDraft(status=kind, at=record["at"])


def _remove_docx(folder: str, keep: str | None = None) -> None:
    """删掉定稿文件（keep 除外）和没写完的临时文件。"""
    for name in os.listdir(folder):
        unfinished = name.startswith(f"{_RECORD}.")
        if unfinished or (name.startswith(_DOCX_PREFIX) and name != keep):
            os.remove(os.path.join(folder, name))
