# 仓库规则测试：把编码规范与 AGENTS.md 里能机器检查的约定写成测试（原先只是文字，代码已悄悄违背过）
# 以静态检查为主（AST / 文件扫描 / git 查询），不联网、不跑业务流程；前后端字段契约几条导入
# scripts.case_eval.scoring、complaint_renderer 与 feedback_records，只读其中的常量。失败信息说明规则与理由，改代码而不是改白名单。
from __future__ import annotations

import ast
import json
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
APP = BACKEND / "app"
FRONTEND_SRC = REPO / "frontend" / "src"
# 遍历目录时一律跳过：依赖、构建产物、缓存，以及 Claude Code 在 .claude/worktrees 下建的整份仓库副本
_SKIP_DIRS = frozenset({".git", "node_modules", "dist", "__pycache__", "worktrees"})


def _source_files(root: Path, pattern: str) -> Iterator[Path]:
    for path in sorted(root.rglob(pattern)):
        if not _SKIP_DIRS & set(path.relative_to(root).parts):
            yield path


def _py_files(*roots: Path) -> Iterator[Path]:
    for root in roots:
        yield from _source_files(root, "*.py")


def _git(command: str, *args: str, stdin: list[str] | None = None) -> list[str]:
    """跑 git 子命令，返回路径列表。一律 -z：路径原样进出，中文文件名不会被加引号转义。"""
    out = subprocess.run(
        ["git", command, "-z", *args], cwd=REPO, capture_output=True, text=True, check=False,
        input=None if stdin is None else "\0".join(stdin),
    )
    assert out.returncode in (0, 1), f"git {command} 失败：{out.stderr}"  # check-ignore 无命中时返回 1
    return [p for p in out.stdout.split("\0") if p]


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _rel(path: Path) -> str:
    return path.relative_to(BACKEND).as_posix()


def _imported_modules(tree: ast.Module) -> set[str]:
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module)
            mods.update(f"{node.module}.{a.name}" for a in node.names)
    return mods


def _call_name(node: ast.Call) -> str:
    fn = node.func
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        return fn.attr
    return ""


# ── 文件头 ─────────────────────────────────────────────────────────────────────


def test_every_python_module_starts_with_a_purpose_comment():
    """每个文件顶部一行注释（# 或 docstring）说明职责；空的 __init__.py 除外。"""
    missing = []
    for path in _py_files(APP, BACKEND / "scripts", BACKEND / "tests"):
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            continue
        first = text.lstrip("﻿").splitlines()[0]
        if not (first.startswith(("#", '"""', "'''", 'r"""'))):
            missing.append(_rel(path))
    assert not missing, f"文件顶部缺少说明职责的注释：{missing}"


# ── 依赖与分层 ──────────────────────────────────────────────────────────────────


def test_no_import_fallbacks():
    """依赖缺失就让导入失败：不用 try/except ImportError 静默降级或轮流尝试替代库。"""
    offenders = []
    for path in _py_files(APP, BACKEND / "scripts"):
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.ExceptHandler) and node.type is not None:
                names = {
                    n.id for n in ast.walk(node.type) if isinstance(n, ast.Name)
                }
                if names & {"ImportError", "ModuleNotFoundError"}:
                    offenders.append(f"{_rel(path)}:{node.lineno}")
    assert not offenders, f"不要用 except ImportError 做导入降级：{offenders}"


def test_langchain_is_not_a_dependency():
    reqs = (BACKEND / "requirements.txt").read_text(encoding="utf-8").lower()
    assert not re.search(r"^langchain(?![-_]?graph)", reqs, re.MULTILINE), "只用 LangGraph，不引入 LangChain 本体"


def test_services_do_not_depend_on_the_orchestrator():
    """工具逻辑放 services/（纯函数，可单测），编排放 agent/：services 不导入 langgraph 或 app.agent。"""
    offenders = []
    for path in _py_files(APP / "services"):
        bad = {m for m in _imported_modules(_tree(path)) if m.startswith(("langgraph", "app.agent"))}
        if bad:
            offenders.append(f"{_rel(path)}: {sorted(bad)}")
    assert not offenders, f"services 依赖了编排层：{offenders}"


# 认材料类型、校验、可信度、派生规则与起诉状渲染是确定性代码：不调 LLM / OCR（AGENTS.md 核心原则 ①②③④）
_DETERMINISTIC = (
    "validators", "confidence", "derived_fields", "complaint_renderer", "complaint_readiness",
    "payment_nodes", "clause_no", "clause_location", "anchoring", "materials", "conflict_options", "review_checks",
    "material_type", "contract_choice", "order_totals",
)


@pytest.mark.parametrize("module", _DETERMINISTIC)
def test_deterministic_services_do_not_call_models(module: str):
    mods = _imported_modules(_tree(APP / "services" / f"{module}.py"))
    bad = {m for m in mods if re.search(r"(llm_client|ocr_engine|openai|dashscope)", m)}
    assert not bad, f"{module}.py 应是确定性代码，不能导入 {sorted(bad)}"


def _dashscope_uses(tree: ast.Module) -> set[str]:
    """导入 dashscope SDK、导入或读取 DASHSCOPE_* 配置（key / 接口地址）：要发 DashScope 请求才会这么写。"""
    uses = {m for m in _imported_modules(tree) if m.split(".")[0] == "dashscope" or ".DASHSCOPE_" in m}
    uses |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr.startswith("DASHSCOPE_")}
    return uses


def test_model_vendors_are_only_called_from_the_engines():
    """
    LLM 一律经 llm_client，OCR 一律经 ocr_engine：别的模块不直接拼 DashScope 请求。
    与上一条一样看代码（import / 属性），不搜全文：注释、日志文字、事件名里提到 DashScope 不算。
    （openai SDK 的导入由 ruff TID251 管，见 backend/ruff.toml。）
    """
    allowed = {
        "app/services/llm_client.py", "app/services/ocr_engine.py", "app/config.py",
        "app/main.py",  # 启动自检：只看 key 配了没有
        "app/services/daily_summary.py",  # 每日 key 巡检：请求一次免费的模型列表
    }
    offenders = [
        f"{_rel(p)}: {sorted(uses)}" for p in _py_files(APP)
        if _rel(p) not in allowed and (uses := _dashscope_uses(_tree(p)))
    ]
    assert not offenders, f"不要绕过 llm_client / ocr_engine 直接调用 DashScope：{offenders}"


# ── 线程池 ─────────────────────────────────────────────────────────────────────


def _executor_arg(call: ast.Call) -> ast.expr | None:
    """loop.run_in_executor 的 executor 参数：第一个位置参数，或写成关键字 executor=…。"""
    if call.args:
        return call.args[0]
    return next((k.value for k in call.keywords if k.arg == "executor"), None)


def _is_none(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def test_services_never_use_the_default_thread_pool():
    """
    同步阻塞的活放模块自己的 ThreadPoolExecutor（参照 ocr_engine._OCR_POOL、file_parser._PARSE_POOL）。
    默认线程池（asyncio.to_thread / run_in_executor(None, …)）留给登录校验等短请求：
    2 核服务器默认池只有 6 个线程，被 OCR / 解析占满后所有请求都会卡住。
    """
    offenders = []
    for path in _py_files(APP):
        in_services = path.is_relative_to(APP / "services")
        for node in ast.walk(_tree(path)):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            if name == "run_in_executor" and _is_none(_executor_arg(node)):
                offenders.append(f"{_rel(path)}:{node.lineno} run_in_executor(None, …)")
            elif name == "to_thread" and in_services:
                offenders.append(f"{_rel(path)}:{node.lineno} asyncio.to_thread")
    assert not offenders, f"阻塞调用请放专用线程池：{offenders}"


# ── agent 断点 ─────────────────────────────────────────────────────────────────


def test_interrupt_nodes_do_no_expensive_work_before_the_interrupt():
    """
    resume 时 LangGraph 会从头重跑被打断的节点：interrupt() 之前不能有 await（OCR / LLM / IO），
    否则每次律师答复都重复计费。贵的活放断点前的独立节点（contract_scan 与 qty_check 分开即为此）。
    """
    offenders = []
    for path in _py_files(APP / "agent"):
        for fn in ast.walk(_tree(path)):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            stops = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Call) and _call_name(n) == "interrupt"]
            if not stops:
                continue
            last = max(stops)
            early = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Await) and n.lineno < last]
            if early:
                offenders.append(f"{_rel(path)}:{fn.name} await 于第 {early} 行，早于 interrupt（第 {last} 行）")
    assert not offenders, f"断点节点在 interrupt 之前做了异步调用：{offenders}"


# ── 提示词 ─────────────────────────────────────────────────────────────────────


def test_every_prompt_file_is_loaded_by_code():
    """prompts/ 下只放运行时真正加载的提示词；不加载的遗留文件删掉，免得改它以为生效。"""
    code = "\n".join(p.read_text(encoding="utf-8") for p in _py_files(APP))
    orphans = [p.name for p in sorted((REPO / "prompts").glob("*.md")) if f'"{p.name}"' not in code]
    assert not orphans, f"这些提示词没有代码加载（load_prompt(\"文件名\")）：{orphans}"


def test_prompts_are_read_only_through_the_loader():
    offenders = []
    for path in _py_files(APP):
        if path.name in {"prompt_loader.py", "case_snapshot.py"}:  # case_snapshot 只算模板哈希
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"""["']prompts["']|/\s*["']prompts""", text):
            offenders.append(_rel(path))
    assert not offenders, f"提示词一律经 services/prompt_loader.load_prompt 读取：{offenders}"


# ── 密钥与日志 ─────────────────────────────────────────────────────────────────


def test_environment_is_read_only_in_config():
    """API Key 等配置只在 config.py 读取（其他模块 from app.config import）。"""
    offenders = [
        _rel(p) for p in _py_files(APP)
        if p.name != "config.py" and re.search(r"os\.(getenv|environ)", p.read_text(encoding="utf-8"))
    ]
    assert not offenders, f"环境变量只在 app/config.py 读取：{offenders}"


def test_frontend_never_references_backend_secrets():
    """config.py 里读的密钥类环境变量（*_KEY / *_TOKEN 等），名字和取值都不能出现在前端代码里。"""
    config = (APP / "config.py").read_text(encoding="utf-8")
    names = re.findall(r'getenv\(\s*"(\w*(?:KEY|TOKEN|SECRET|PASSWORD)\w*)"', config)
    assert names, "没从 config.py 读到任何密钥类环境变量，检查正则"
    pattern = re.compile("|".join(map(re.escape, names)) + r"|sk-[A-Za-z0-9]{16,}")
    offenders = [
        p.relative_to(REPO).as_posix()
        for p in sorted(FRONTEND_SRC.rglob("*.ts*"))
        if pattern.search(p.read_text(encoding="utf-8"))
    ]
    assert not offenders, f"前端代码不能出现后端密钥名或密钥：{offenders}"


def test_nginx_serves_mjs_as_javascript():
    """
    材料面板的 PDF.js worker 打包成 .mjs，nginx 自带的 mime.types 没有 .mjs：不单独配，就按 application/octet-stream
    返回，加上 nosniff，浏览器拒绝执行，材料面板一律「上传材料加载失败：网络问题」（生产环境出过）。
    """
    worker = (FRONTEND_SRC / "lib" / "pdf-document.ts").read_text(encoding="utf-8")
    assert "pdf.worker.min.mjs" in worker, "PDF.js worker 不再是 .mjs 时，连同 deploy/nginx/app.conf 那段一起删掉本测试"
    conf = (REPO / "deploy" / "nginx" / "app.conf").read_text(encoding="utf-8")
    mjs_types = re.compile(r"types\s*\{\s*application/javascript\s+mjs;\s*\}")
    # location 里的 types 会替换整张类型表：只能写在单给 .mjs 的那段 location 里，写进 /assets/ 前缀块会让同目录
    # 的 .js、.wasm 等都失去正确类型
    holders = [matcher for matcher, body in _nginx_locations(conf) if mjs_types.search(body)]
    assert holders, "deploy/nginx/app.conf 要把 .mjs 配成 application/javascript"
    assert all("\\.mjs" in m for m in holders), f".mjs 的 types 只能写在匹配 \\.mjs 的 location 里：{holders}"


def _nginx_locations(conf: str) -> list[tuple[str, str]]:
    """
    nginx 配置里每个 location 块的（匹配串, 块自己的文字）：按花括号配对，types { … } 这类块算在块内；嵌套的
    location 块不算在外层块里（嵌套写法下 types 属于内层的 \\.mjs 块）。
    """
    conf = re.sub(r"#.*", "", conf)  # 注释里的「location」「types { … }」不算
    # (匹配串, 块头起点, 块体起点, 块体终点)
    spans: list[tuple[str, int, int, int]] = []
    for m in re.finditer(r"^\s*location\s+([^{]+)\{", conf, re.MULTILINE):
        depth, i = 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(conf[i], 0)
            i += 1
        spans.append((m.group(1).strip(), m.start(), m.end(), i - 1))
    blocks: list[tuple[str, str]] = []
    for matcher, _, start, end in spans:
        own, pos = "", start
        for _, inner_head, _, inner_end in spans:
            if start < inner_head and inner_end < end and inner_head >= pos:
                own += conf[pos:inner_head]
                pos = inner_end + 1
        blocks.append((matcher, own + conf[pos:end]))
    return blocks


# ── 真实案卷不进仓库 ───────────────────────────────────────────────────────────


def test_eval_fixture_cases_are_fictional():
    """进仓库的案卷只能是虚构的（目录名「虚构…」）；真实案卷放服务器 /srv/eval-cases 或会话临时目录。"""
    cases = [p.name for p in (BACKEND / "eval_fixtures").iterdir() if p.is_dir() and not p.name.startswith("_")]
    assert cases, "虚构案卷集不应为空"
    real = [c for c in cases if not c.startswith("虚构")]
    assert not real, f"eval_fixtures 里只能放虚构案卷（目录名以「虚构」开头）：{real}"


_CASE_FILE_RE = re.compile(r"\.(pdf|docx?|xlsx?|jpe?g|png|tiff?|zip|rar|7z)$", re.IGNORECASE)
_CASE_FILE_ALLOWED = (
    "backend/eval_fixtures/",   # 虚构案卷
    "frontend/public/",         # 站点静态资源
    "frontend/src/assets/",
)


def test_no_case_documents_outside_fixtures():
    """仓库里的 PDF / Word / 图片 / 压缩包只能在虚构案卷集或前端静态资源里。"""
    # 已跟踪的文件 + 未跟踪也未被 .gitignore 忽略的（下次 git add 就会进仓库）；依赖、运行数据等已忽略的不看
    committable = _git("ls-files", "--cached", "--others", "--exclude-standard")
    offenders = [
        f for f in committable if _CASE_FILE_RE.search(f) and not f.startswith(_CASE_FILE_ALLOWED)
    ]
    assert not offenders, f"案卷类文件不能放在这些位置（真实案卷绝不进仓库）：{offenders}"


def test_exported_final_drafts_are_gitignored():
    """导出的定稿、系统全文、差异（.txt、.md 不在上面的扩展名里）含当事人信息，放在仓库哪里都不能提交。"""
    from scripts.case_eval.draft_export import FILES

    paths = [f"{folder}{name}" for folder in ("", "backend/", "20991231-0a1b2c3d/") for name in (*FILES, f"{FILES[0]}.1.2.tmp")]
    assert set(_git("check-ignore", "--no-index", "--stdin", stdin=paths)) == set(paths)


# ── 前后端字段契约 ─────────────────────────────────────────────────────────────


def _ts_string_array(source: str, name: str) -> list[str]:
    m = re.search(rf"export const {name}[^=]*=\s*\[(.*?)\];", source, re.DOTALL)
    assert m, f"找不到 {name}"
    return re.findall(r"'(\w+)'", m.group(1))


def _ts_object_keys(source: str, name: str) -> set[str]:
    m = re.search(rf"export const {name}[^=]*=\s*\{{(.*?)\n\}};", source, re.DOTALL)
    assert m, f"找不到 {name}"
    return set(re.findall(r"^\s+(\w+):", m.group(1), re.MULTILINE))


def _ts_interface_keys(source: str, name: str) -> set[str]:
    m = re.search(rf"export interface {name}\s*\{{(.*?)\n\}}", source, re.DOTALL)
    assert m, f"找不到 interface {name}"
    return set(re.findall(r"^\s+(\w+)\??:", m.group(1), re.MULTILINE))


def _ts_label_pairs(source: str, name: str, key: str) -> dict[str, str]:
    """
    对象数组常量 [{ <key>: '…', label: '…' }, …] → {分类值: 显示文字}。只认单引号、<key> 在前的写法：
    取走认得的条目后还剩别的内容（双引号、调换属性顺序、展开别的数组等）就报错，不悄悄漏掉条目。
    """
    source = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.DOTALL)  # 注释掉的条目不算
    m = re.search(rf"\bconst {name}\b[^=]*=\s*\[(.*?)\];", source, re.DOTALL)
    assert m, f"找不到 {name}（改名、移走或改了写法时，一并改这里的解析）"
    entry = rf"\{{\s*{key}:\s*'([^'\\]*)',\s*label:\s*'([^'\\]*)',?\s*\}}"
    pairs = re.findall(entry, m.group(1))
    rest = re.sub(entry, "", m.group(1)).replace(",", "").strip()
    assert pairs and not rest, f"{name} 有解析不了的内容，请改回原写法或改这里的解析：{rest or '（空数组）'}"
    assert len(dict(pairs)) == len(pairs), f"{name} 有重复的 {key}：{[k for k, _ in pairs]}"
    return dict(pairs)


def _field_contract() -> tuple[list[str], set[str], set[str]]:
    field_map = (FRONTEND_SRC / "lib" / "field-map.ts").read_text(encoding="utf-8")
    types = (FRONTEND_SRC / "lib" / "types.ts").read_text(encoding="utf-8")
    return (
        _ts_string_array(field_map, "reviewFieldKeys"),
        _ts_object_keys(field_map, "fieldNameMap"),
        _ts_interface_keys(types, "ExtractedFields"),
    )


def test_review_fields_match_between_backend_and_frontend():
    """审核页字段（前端 reviewFieldKeys）与快照统计 / eval 用的 REVIEW_FIELD_KEYS 同一份、同一顺序。"""
    from scripts.case_eval.scoring import REVIEW_FIELD_KEYS

    review, _, _ = _field_contract()
    assert list(REVIEW_FIELD_KEYS) == review


def test_optional_sentence_keys_match_between_backend_and_frontend():
    """可选句字段（为空时起诉状整句不写）前后端同一份：字段表据此不把规则判定「不写」的空串标缺失（#216）。"""
    from app.services import complaint_renderer as r

    field_map = (FRONTEND_SRC / "lib" / "field-map.ts").read_text(encoding="utf-8")
    assert set(_ts_string_array(field_map, "optionalSentenceKeys")) == set(r._OPTIONAL_KEYS)


def test_every_review_field_has_a_chinese_label_and_a_type():
    review, labels, typed = _field_contract()
    assert not [k for k in review if k not in labels], "审核页字段缺中文名（field-map.ts fieldNameMap）"
    assert not [k for k in review if k not in typed], "审核页字段缺类型（types.ts ExtractedFields）"


def test_every_template_placeholder_is_reviewable_or_wording():
    """
    起诉状模板的每个填空，律师都要能在审核页看到并改（reviewFieldKeys），
    或是由规则切换的措辞 / 可选句（complaint_renderer._WORDING_KEYS / _OPTIONAL_KEYS）。
    加新占位符时一并改前端字段表，否则律师看不到也改不了。
    """
    from app.services import complaint_renderer as r

    review, labels, _ = _field_contract()
    template = (REPO / "prompts" / "complaint-template.md").read_text(encoding="utf-8")
    placeholders = set(re.findall(r"\{\{(\w+)\}\}", template))
    assert not placeholders - labels, "模板占位符缺中文名（field-map.ts fieldNameMap），预览页列【待补充】时要用"
    unknown = placeholders - set(review) - r._WORDING_KEYS - set(r._OPTIONAL_KEYS)
    assert not unknown, f"模板占位符既不在审核页也不是措辞 / 可选句：{sorted(unknown)}"


@pytest.mark.parametrize(
    ("ts_file", "ts_name", "ts_key", "py_name", "backend_only"),
    [
        ("components/review/FeedbackDialog.tsx", "CATEGORIES", "value", "FIELD_CATEGORY_LABELS", set()),
        ("lib/general-feedback.ts", "GENERAL_FEEDBACK_CATEGORIES", "value", "GENERAL_CATEGORY_LABELS", set()),
        # other：不在流程页（如原告信息表页）时提交的反馈，步骤条里没有这一步
        ("components/layout/Stepper.tsx", "STEPS", "key", "STEP_LABELS", {"other"}),
    ],
    ids=["字段反馈分类", "意见反馈分类", "步骤名"],
)
def test_feedback_labels_match_between_backend_and_frontend(
    ts_file: str, ts_name: str, ts_key: str, py_name: str, backend_only: set[str]
):
    """律师看到的分类 / 步骤名（前端）与每日反馈汇总、list_feedback.py 用的（后端）逐项相同（#347）。"""
    from app.services import feedback_records

    frontend = _ts_label_pairs((FRONTEND_SRC / ts_file).read_text(encoding="utf-8"), ts_name, ts_key)
    backend = {k: v for k, v in getattr(feedback_records, py_name).items() if k not in backend_only}
    diff = [
        f"{k}：前端「{frontend.get(k, '没有这一项')}」，后端「{backend.get(k, '没有这一项')}」"
        for k in sorted(frontend.keys() | backend.keys())
        if frontend.get(k) != backend.get(k)
    ]
    assert not diff, (
        f"显示文字前后端不一致，请两处一起改：frontend/src/{ts_file} 的 {ts_name} 与 "
        f"backend/app/services/feedback_records.py 的 {py_name}\n" + "\n".join(diff)
    )


@pytest.mark.parametrize(
    "body",
    [
        """{ value: 'a', label: '甲' }, { value: "b", label: "乙" }""",
        "{ value: 'a', label: '甲' }, { label: '乙', value: 'b' }",
        "{ value: 'a', label: '甲' }, ...MORE",
        "{ value: 'a', label: '甲' }, { value: 'a', label: '乙' }",
        "",
    ],
    ids=["双引号", "调换属性顺序", "展开别的数组", "重复的值", "空数组"],
)
def test_label_parser_reports_what_it_cannot_read(body: str):
    """解析不了的写法要报错：漏读一项，上面的对照就可能查不出不一致。"""
    with pytest.raises(AssertionError, match="ITEMS 有"):
        _ts_label_pairs(f"const ITEMS: Item[] = [{body}];", "ITEMS", "value")


# ── 文档里的引用不能失效 ───────────────────────────────────────────────────────

# 留下的说明文字只要还引用路径 / 模块，就必须指向真实存在的东西：文档与代码不一致时以代码为准，这里尽早报出
_SKILLS_DIR = REPO / ".claude" / "skills"


def _locked_skills() -> set[str]:
    """skills-lock.json 记录的、从外部仓库安装的通用 skill。"""
    return set(json.loads((REPO / "skills-lock.json").read_text(encoding="utf-8"))["skills"])


def _project_skills() -> list[Path]:
    """
    本项目自己写的 skill：.claude/skills/*/SKILL.md 里不在 skills-lock.json 的。锁定的是从外部仓库装的
    通用 skill，文中的路径（词汇表、NOTES.md、ADR 编号文件、示例项目的 src/…）指使用它的项目里该有的
    文件或举例，不是本仓库的，按本仓库核对只会大量误报；它们随上游更新，不在这里改。
    """
    return [p.parent for p in sorted(_SKILLS_DIR.glob("*/SKILL.md")) if p.parent.name not in _locked_skills()]


_DOC_FILES = [
    *sorted(REPO.glob("*.md")),  # AGENTS / CLAUDE / CODING_STANDARDS / README*
    *_source_files(REPO / "docs", "*.md"),
    *_source_files(REPO / "deploy", "*.md"),
    *sorted((BACKEND / "eval_fixtures").glob("*.md")),
    *(p for skill in _project_skills() for p in _source_files(skill, "*.md")),
]

_PATH_BASES = [REPO, BACKEND, APP, REPO / "frontend", FRONTEND_SRC]
_PATH_RE = re.compile(r"`([\w./-]+\.(?:py|ts|tsx|md|json|sh|yml|toml|txt))`")
_LINK_RE = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
_SYMBOL_RE = re.compile(r"`((?:\w+/)*)(\w+)\.(\w+)`")
_EXTENSIONS = {"py", "md", "json", "txt", "ts", "tsx", "sh", "yml", "toml", "png", "xlsx", "docx", "pdf"}


def _module_names(path: Path) -> set[str]:
    names: set[str] = set()
    for node in _tree(path).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, (ast.AnnAssign,)) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
    return names


def _python_modules(*roots: Path) -> dict[str, Path]:
    """后端模块按相对路径建表（app/services/daily_summary、scripts/daily_summary）：同名模块不互相覆盖。"""
    roots = roots or (APP, BACKEND / "scripts")
    return {
        p.relative_to(root.parent).with_suffix("").as_posix(): p
        for root in roots for p in _py_files(root) if p.stem != "__init__"
    }


def _broken_symbols(
    text: str, modules: dict[str, Path], skip: frozenset[str] | set[str] = frozenset()
) -> list[str]:
    """
    文档里 `模块.名字` 形式的引用（可带目录前缀，如 `services/daily_summary.deliver`）：带前缀的只核对
    路径以该前缀结尾的模块；只写模块名的，同名模块里任一有这个名字即可（文档没说是哪个）。
    """
    broken = []
    for prefix, mod, attr in _SYMBOL_RE.findall(text):
        if attr in _EXTENSIONS or f"{prefix}{mod}.{attr}" in skip:
            continue
        candidates = [p for key, p in modules.items() if f"/{key}".endswith(f"/{prefix}{mod}")]
        if candidates and not any(attr in _module_names(p) for p in candidates):
            broken.append(f"{prefix}{mod}.{attr}")
    return broken


def _path_exists(doc: Path, ref: str) -> bool:
    if "/" in ref:
        bases = [doc.parent, *_PATH_BASES, BACKEND / "scripts", REPO / ".claude"]
        return any((base / ref).exists() for base in bases)
    # 只写文件名的（`derived_fields.py`、`start.sh`）：在仓库源码与该文档所在目录里找同名文件
    roots = [doc.parent, BACKEND, FRONTEND_SRC, REPO / "prompts", REPO / ".claude", REPO / "deploy"]
    return (REPO / ref).exists() or any(True for root in roots for _ in _source_files(root, ref))


# 文档里提到的运行产物（脚本输出、会话临时目录、backend/data/ 运行数据），不是仓库文件
_OUTPUT_SUFFIXES = (".json", ".txt")
_RUNTIME_OUTPUTS = {"summary.md", "final_draft_diff.md"}


def _runtime_data_names() -> set[str]:
    """config.py 落在 _DATA_DIR（部署时是数据卷）下的文件 / 目录名：部署文档写「数据卷里的 `auth.sqlite`」指的是它们。"""
    return {rel for _, rel in _data_dir_settings()}


@pytest.mark.parametrize("doc", _DOC_FILES, ids=lambda p: p.relative_to(REPO).as_posix())
def test_doc_references_resolve(doc: Path):
    text = doc.read_text(encoding="utf-8")
    runtime_data = _runtime_data_names()
    broken = []
    for ref in _PATH_RE.findall(text):
        if "*" in ref or ref.startswith(("http", ".env")):
            continue
        if ref.endswith(_OUTPUT_SUFFIXES) and not ref.startswith(("backend/", "frontend/")) \
                or ref.startswith("backend/data/") or ref in _RUNTIME_OUTPUTS \
                or ref.split("/")[0] in runtime_data:
            continue
        if not _path_exists(doc, ref):
            broken.append(ref)
    for link in _LINK_RE.findall(text):
        if link.startswith(("http", "mailto:")):
            continue
        if not (doc.parent / link).exists():
            broken.append(link)
    # `auth.sqlite`、`run_log.jsonl` 这类运行时数据文件名不是「模块.名字」
    broken += _broken_symbols(text, _python_modules(), skip=runtime_data)
    assert not broken, f"{doc.relative_to(REPO)} 引用了不存在的路径 / 符号：{sorted(set(broken))}"


def test_symbol_check_tells_same_named_modules_apart(tmp_path: Path):
    """app 与 scripts 下有同名模块（daily_summary、runner…）：带目录前缀的引用只拿对应那个模块核对。"""
    (tmp_path / "app" / "services").mkdir(parents=True)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "app" / "services" / "daily_summary.py").write_text("def deliver(): ...\n", encoding="utf-8")
    (tmp_path / "scripts" / "daily_summary.py").write_text("def main(): ...\n", encoding="utf-8")
    modules = _python_modules(tmp_path / "app", tmp_path / "scripts")
    assert set(modules) == {"app/services/daily_summary", "scripts/daily_summary"}

    def broken(ref: str) -> list[str]:
        return _broken_symbols(f"见 `{ref}`。", modules)

    assert broken("services/daily_summary.deliver") == []
    assert broken("scripts/daily_summary.main") == []
    # 名字只在另一个同名模块里：按前缀核对就是失效引用（按文件名建表时会被另一个模块放过或误报）
    assert broken("services/daily_summary.main") == ["services/daily_summary.main"]
    assert broken("scripts/daily_summary.deliver") == ["scripts/daily_summary.deliver"]
    # 不带前缀、文档没说是哪个：任一同名模块里有就算
    assert broken("daily_summary.main") == []
    assert broken("daily_summary.gone") == ["daily_summary.gone"]


def test_skills_lock_matches_installed_skills():
    """skills-lock.json 记录的外部 skill 都装在 .claude/skills 下（删 skill 时一并删锁定项）。"""
    installed = {p.parent.name for p in _SKILLS_DIR.glob("*/SKILL.md")}
    missing = _locked_skills() - installed
    assert not missing, f"锁定了但未安装：{sorted(missing)}"


# 代码注释、配置里指向说明文档的引用（「见 docs/…md」「CODING_STANDARDS.md「…」」）：文档删了或改名，引用就成了死链
_CODE_DOC_REF_RE = re.compile(
    r"(?<![\w/{$-])((?:\.claude|docs|deploy|backend|frontend|prompts|tools)/[\w./-]+\.md|[A-Z][A-Z_]+\.md)\b"
)
_CODE_GLOBS = ("*.py", "*.ts", "*.tsx", "*.js", "*.cjs", "*.sh", "*.yml", "*.yaml")
_CODE_ROOTS = [APP, BACKEND / "scripts", BACKEND / "tests", FRONTEND_SRC, REPO / "deploy",
               REPO / ".github", REPO / ".claude", REPO / "docker-compose.yml"]


def _code_files() -> Iterator[Path]:
    for root in _CODE_ROOTS:
        if root.is_file():
            yield root
            continue
        for pattern in _CODE_GLOBS:
            for p in _source_files(root, pattern):
                if p.name != Path(__file__).name:
                    yield p


def _doc_ref_exists(path: Path, ref: str) -> bool:
    if "/" in ref:
        return (REPO / ref).exists()
    # 只写文件名的（脚本注释里的「SKILL.md 第 7 步」）：在引用者所在目录及其上级目录里找，最远到仓库根
    return any((d / ref).exists() for d in path.parents if d == REPO or d.is_relative_to(REPO))


def test_code_comments_reference_existing_docs():
    broken = []
    for path in _code_files():
        for ref in _CODE_DOC_REF_RE.findall(path.read_text(encoding="utf-8", errors="ignore")):
            if not _doc_ref_exists(path, ref):
                broken.append(f"{path.relative_to(REPO).as_posix()} → {ref}")
    assert not broken, f"代码 / 配置引用了不存在的说明文档：{sorted(set(broken))}"


# 运行时数据：config.py 里默认落在 backend/data/ 的路径，本地实测脚本要改到临时目录，仓库要忽略
# （否则实测时案卷产物写进仓库目录，可能被误提交）
_LOCAL_RUN_SCRIPT = REPO / ".claude" / "skills" / "run-app" / "scripts" / "start.sh"


def _data_dir_settings() -> list[tuple[str, str]]:
    src = (APP / "config.py").read_text(encoding="utf-8")
    return re.findall(r'os\.getenv\(\s*"(\w+)",\s*os\.path\.join\(_DATA_DIR,\s*"([^"]+)"\)', src)


def test_local_run_script_isolates_every_data_path():
    start = _LOCAL_RUN_SCRIPT.read_text(encoding="utf-8")
    settings = _data_dir_settings()
    assert settings, "没从 config.py 读到任何 _DATA_DIR 路径，检查正则"
    missing = [name for name, _ in settings if f'{name}="$DATA/' not in start]
    assert not missing, f"{_LOCAL_RUN_SCRIPT.relative_to(REPO)} 没把这些路径改到临时目录：{missing}"


def test_data_paths_are_gitignored():
    # 交给 git 自己判断（取反、通配、只认目录等规则都照 git 的来）；不带扩展名的是目录，加 / 让 git 按目录匹配。
    # --no-index：已被跟踪的文件也按 .gitignore 规则判断
    paths = [f"backend/data/{rel}" + ("" if Path(rel).suffix else "/") for _, rel in _data_dir_settings()]
    ignored = set(_git("check-ignore", "--no-index", "--stdin", stdin=paths))
    missing = [p for p in paths if p not in ignored]
    assert not missing, f".gitignore 没忽略这些运行时数据：{missing}"
