# 线上案件快照（#157）：律师处理的每个案件留一份快照，导出成 eval 案卷后可严格回放、记到 Langfuse 分析。
# 律师导出起诉状时提交的最终字段就是这个案件的标准答案；律师改过的字段就是系统出错的地方。
#
# 布局（SNAPSHOT_DIR/）：
#   materials/<sha256>          上传的原件（按内容去重：同一份文件只存一次）；上传时写
#   branch/<sha256>.json        导出起诉状时的原告信息表（同样按内容去重）
#   cases/<run_id>/case.json    案件快照：
#       分析开始时  files（文件名、律师确认的类型、系统识别的类型、原件 source_id …）、internet_allowed、
#                   code_version（部署的提交号）、prompts（提示词模板的哈希：模板变了，旧快照回放会缓存未命中）、模型
#       断点作答时  恢复成功后才追加这一轮回答与当时的断点（问题、候选项）（恢复失败、律师重试不会留下没被接受的回答）
#       导出起诉状时 delivered（交给律师审核的字段）、delivered_review（交付时的校验结论与就绪度）、
#                   final（律师确认后的字段）、branch_table；定稿功能开着时另有 system_text（当时生成的全文，
#                   带 ⟦⟧ 填空标记）
#       同一目录里还有律师交的定稿，见 final_draft.py
#   cases/<run_id>/case_supplement.json  生成过起诉状的案件补充材料（#598）或改选本案合同（#640）后，新一次分析的材料、
#       运行条件与断点答案先放这里，重新生成时才整份换进 case.json：case.json 里的材料、答案、字段始终属于同一次分析，换之前仍能按上次生成的
#       内容交定稿。没生成过的案件，直接换掉 case.json。没有分析成功的，快照不留痕迹。
#   LLM / OCR 调用的返回另由 call_recorder 录在 calls/。
#
# - 开关 SNAPSHOT_ENABLED；保留 SNAPSHOT_RETENTION_DAYS（默认 180 天，律所同意），超期由定时清理循环删除。
#   导出起诉状时会刷新这个案件引用的原件与原告信息表的修改时间，不会先于案件快照被清掉。
#   没有任何案件引用的上传材料（拆开后的合并文件、重新拆分换下的旧各份、上传后没分析的）过 1 天就删，不等保留期。
# - 内容是案卷原文：各级目录 0700、文件 0600。运行日志「不记原文」的规则不变，快照是另一份存储。
# - 写快照失败只记一条不含内容的警告，绝不影响律师在用的流程。
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from app import config
from app.services.snapshot_store import write_bytes, write_text

logger = logging.getLogger(__name__)
SOURCE_ID_RE = re.compile(r"^[0-9a-f]{64}$")
_RUN_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_CASE = "case.json"
_SUPPLEMENT = "case_supplement.json"
# 快照里每个材料记录的项：与回放有关的（文件名、律师确认的类型、是不是拆出来的）和溯源用的
_FILE_KEYS = (
    "filename", "identified_type", "detected_type", "is_scanned", "page_count", "source_id", "origin",
)
# 没有案件引用的上传材料留多久：律师上传后可能隔一阵才点开始分析，案件快照到那时才写
_UNUSED_MATERIAL_DAYS = 1
# 清理到期案件与存、删定稿（final_draft.py）互斥。只在线程池里拿，不在事件循环里等
CASES_LOCK = threading.Lock()
_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"


def _root(*parts: str) -> str:
    return os.path.join(config.SNAPSHOT_DIR, *parts)


def case_dir(run_id: str) -> str:
    """案件的快照目录；run_id 须是 load() 认过的。"""
    return _root("cases", run_id)


def _case_path(run_id: str) -> str | None:
    return os.path.join(case_dir(run_id), _CASE) if _RUN_ID_RE.match(run_id or "") else None


def _supplement_path(run_id: str) -> str | None:
    return os.path.join(case_dir(run_id), _SUPPLEMENT) if _RUN_ID_RE.match(run_id or "") else None


def _warn(step: str, exc: Exception) -> None:
    logger.warning("案件快照失败（%s）：%s", step, type(exc).__name__)


def prompts_digest() -> str | None:
    """提示词模板目录的哈希：判断旧快照能不能用当前代码回放。"""
    try:
        h = hashlib.sha256()
        for path in sorted(_PROMPTS_DIR.rglob("*")):
            if path.is_file():
                h.update(str(path.relative_to(_PROMPTS_DIR)).encode("utf-8"))
                h.update(path.read_bytes())
        return h.hexdigest()[:16]
    except OSError:
        return None


_git_version: str | None = None


def code_version() -> str | None:
    """
    案件当时运行的代码版本：部署镜像里的 APP_VERSION（提交号）；本地开发没有时现取 git 提交号。
    规则、解析、渲染代码变了而提示词没变时，靠它解释严格回放的差异（#159 评审）。
    """
    global _git_version
    if config.APP_VERSION and config.APP_VERSION != "unknown":
        return config.APP_VERSION
    if _git_version is None:
        try:
            out = subprocess.run(["git", "-C", str(_PROMPTS_DIR.parent), "rev-parse", "HEAD"],
                                 capture_output=True, text=True, timeout=2, check=True)
            _git_version = out.stdout.strip() or "unknown"
        except (OSError, subprocess.SubprocessError):
            _git_version = "unknown"
    return _git_version


def put_material(content: bytes) -> str | None:
    """上传时存一份原件，返回 source_id（内容的 sha256）；未开启或失败时返回 None。"""
    if not config.SNAPSHOT_ENABLED:
        return None
    try:
        source_id = hashlib.sha256(content).hexdigest()
        path = _root("materials", source_id)
        if os.path.exists(path):
            os.utime(path)  # 再次上传刷新修改时间，按最近一次使用计保留期
        else:
            write_bytes(path, content)
        return source_id
    except Exception as exc:  # noqa: BLE001
        _warn("存原件", exc)
        return None


def material_path(source_id: str) -> str | None:
    return _root("materials", source_id) if SOURCE_ID_RE.match(source_id or "") else None


def _touch_materials(files: list[dict]) -> None:
    """案件引用的上传材料跟着案件快照续期；分析开始时也刷新，免得正好赶上清理、被当成没人用的删掉。"""
    for f in files:
        path = material_path(f.get("source_id") or "")
        if path and os.path.exists(path):
            os.utime(path)


def load(run_id: str) -> dict[str, Any] | None:
    """没有这个案件的快照时为 None。读不出、内容损坏照常抛出：先问在不在的话，磁盘出错时也会答不在。"""
    return _read(_case_path(run_id))


def _read(path: str | None) -> dict[str, Any] | None:
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return None


def load_current(run_id: str) -> dict[str, Any] | None:
    """当前这次分析的快照：补充材料（或改选本案合同）后还没重新生成的，是等着换进来的那一份。"""
    return _read(_supplement_path(run_id)) or load(run_id)


def _save(run_id: str, case: dict[str, Any]) -> None:
    _write(_case_path(run_id), case)


def _write(path: str | None, case: dict[str, Any]) -> None:
    if path:
        write_text(path, json.dumps(case, ensure_ascii=False, indent=1))


def start(run_id: str, files: list[dict], internet_allowed: bool, owner: str | None) -> None:
    """分析开始：记下这个案件的材料与运行条件。"""
    if not config.SNAPSHOT_ENABLED:
        return
    try:
        _touch_materials(files)
        _save(run_id, _new_case(run_id, owner, time.time(), files, internet_allowed, []))
    except Exception as exc:  # noqa: BLE001
        _warn("开始", exc)


def _new_case(
    run_id: str, owner: str | None, started_at: float, files: list[dict], internet_allowed: bool, decisions: list[dict]
) -> dict[str, Any]:
    """一次分析的快照，还没生成起诉状。"""
    return {
        "run_id": run_id,
        "owner": owner,
        "started_at": started_at,
        "internet_allowed": internet_allowed,
        "code_version": code_version(),
        "prompts": prompts_digest(),
        "models": {"llm": config.DEEPSEEK_MODEL, "ocr": config.QWEN_OCR_MODEL},
        "files": [{k: f.get(k) for k in _FILE_KEYS} for f in files],
        "decisions": decisions,
        "delivered": None,
        "delivered_review": None,
        "final": None,
        "branch_table": None,
        "generated_at": None,
    }


def supplement(run_id: str, files: list[dict], applied: list[dict]) -> bool:
    """
    补充材料的分析成功：记下新一次分析的材料与它沿用的断点答案（applied，按先后）。案件编号、发起账号、开始时间不变。
    生成过起诉状的另存一份，重新生成时再换（finish）。
    没写成返回 False，由调用方再试；没开快照、这个案件没有快照的不用写，算完成。写成之后不能再调：会冲掉之后记进去的作答。
    """
    if not config.SNAPSHOT_ENABLED:
        return True
    try:
        old = load(run_id)
        if old is None:
            return True
        _touch_materials(files)
        now = time.time()
        decisions = [{"at": now, "answers": a["answers"], "pending": a["pending"]} for a in applied]
        case = _new_case(run_id, old.get("owner"), old["started_at"], files, old["internet_allowed"], decisions)
        _write(_supplement_path(run_id) if old.get("generated_at") else _case_path(run_id), case)
        return True
    except Exception as exc:  # noqa: BLE001
        _warn("补充材料", exc)
        return False


def add_decisions(run_id: str, decisions: dict, pending: dict | None = None) -> None:
    """
    律师在断点处的一轮回答（按顺序追加；回放时依次喂回给断点）。
    pending 是这一轮断点当时的问题与候选项（kind、field_keys、options、field_options），
    统计律师选了第几个候选还是自填（#74）；回放不用它。
    """
    if not config.SNAPSHOT_ENABLED:
        return
    try:
        waiting = _read(_supplement_path(run_id))
        case = waiting or load(run_id)
        if case is None:
            return
        case["decisions"].append({"at": time.time(), "answers": decisions, "pending": pending})
        _write(_supplement_path(run_id) if waiting else _case_path(run_id), case)
    except Exception as exc:  # noqa: BLE001
        _warn("断点作答", exc)


def finish(run_id: str | None, delivered: dict | None, final: dict, user: str | None,
           review: dict | None = None, system_text: str | None = None) -> None:
    """
    律师导出起诉状：记下交付字段、律师最终字段和当时的原告信息表。多次导出以最后一次为准。
    review 是交付时审核页的其余状态：validations（确定性校验结论，审核页据此把字段标为冲突）、
    readiness（就绪度），统计「系统标正常、律师却改了」时按审核页口径还原字段状态（#74）。
    system_text 是这次生成的全文，只在定稿功能开着时传（#452）；没传就把上一次的去掉，免得与这次的字段对不上。
    只更新这个账号自己发起的案件（别人的 run_id 不能改写别人的快照）。补充材料（或改选本案合同）后第一次生成时，整份换成新一次分析的。
    """
    if not config.SNAPSHOT_ENABLED or not run_id:
        return
    try:
        case = load_current(run_id)
        if case is None or case.get("owner") != user:
            return
        case.update(delivered=delivered, final=final, generated_at=time.time(),
                    delivered_review=review, branch_table=_snapshot_branch_table())
        case.pop("system_text", None)
        if system_text is not None:
            case["system_text"] = system_text
        _save(run_id, case)
        waiting = _supplement_path(run_id)
        if waiting and os.path.exists(waiting):
            os.remove(waiting)
        _touch_materials(case.get("files") or [])
    except Exception as exc:  # noqa: BLE001
        _warn("导出", exc)


def _snapshot_branch_table() -> str | None:
    """当时的原告信息表按内容存一份，返回其 sha256；没有表时 None。"""
    try:
        with open(config.BRANCH_INFO_PATH, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    digest = hashlib.sha256(data).hexdigest()
    path = _root("branch", f"{digest}.json")
    if os.path.exists(path):
        os.utime(path)
    else:
        write_bytes(path, data)
    return digest


def _used_materials() -> set[str] | None:
    """
    所有案件快照引用着的上传材料编号，补充材料（或改选本案合同）后等着换进来的也算；有读不了的快照时返回 None（不知道它引用了
    哪些，不能当作没人用）。
    """
    used: set[str] = set()
    try:
        for path in [p for name in (_SUPPLEMENT, _CASE) for p in Path(_root("cases")).glob(f"*/{name}")]:
            files = json.loads(path.read_text(encoding="utf-8")).get("files") or []
            used |= {f["source_id"] for f in files if f.get("source_id")}
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        _warn("查引用的上传材料", exc)
        return None
    return used


def _purge_unused_materials(in_use: frozenset[str] | set[str]) -> int:
    """删除没有任何案件引用、不在 in_use 里、存了超过 _UNUSED_MATERIAL_DAYS 的上传材料，返回删除的个数。"""
    folder = _root("materials")
    used = _used_materials()
    if used is None or not os.path.isdir(folder):
        return 0
    cutoff = time.time() - _UNUSED_MATERIAL_DAYS * 86400
    removed = 0
    for name in set(os.listdir(folder)) - used - in_use:
        path = os.path.join(folder, name)
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed += 1
        except FileNotFoundError:
            continue
    return removed


def purge_old(retention_days: float | None = None, in_use: frozenset[str] | set[str] = frozenset()) -> int:
    """
    删除超过保留期的案件快照、上传材料与原告信息表，以及没有案件引用的上传材料，返回删除的个数。
    in_use 是另外还要用的上传材料：补充没成功的那次加的，还没有案件快照引用（checkpoint.supplement_sources）。
    """
    days = config.SNAPSHOT_RETENTION_DAYS if retention_days is None else retention_days
    cutoff = time.time() - days * 86400
    removed = 0
    cases = _root("cases")
    if os.path.isdir(cases):
        for run_id in os.listdir(cases):
            path = os.path.join(cases, run_id, _CASE)
            if not os.path.exists(path):
                path = os.path.join(cases, run_id)  # 写了一半没有 case.json：按目录时间清
            with CASES_LOCK:
                try:
                    if os.path.getmtime(path) < cutoff:
                        shutil.rmtree(os.path.join(cases, run_id))
                        removed += 1
                except FileNotFoundError:
                    continue
    for kind in ("materials", "branch"):
        folder = _root(kind)
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            try:
                if os.path.getmtime(path) < cutoff:
                    os.remove(path)
                    removed += 1
            except FileNotFoundError:
                continue
    return removed + _purge_unused_materials(in_use)
