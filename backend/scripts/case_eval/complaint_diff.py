# 两份诉状按句对齐，列出不同之处：律师稿（律师诉状、定稿）对系统稿。只做文字层面的对齐，差异的性质由人判断。
# 导出 eval 案卷（snapshot_export.py）与 case-review skill 共用这一份。skill 按路径载入、用 `python3 -I` 运行，
# 所以这里只能用标准库；下面几个标记的写法与 services/complaint_renderer.py 相同。
from __future__ import annotations

import difflib
import re

_KINDS = {"replace": "不同", "delete": "系统缺", "insert": "系统多"}


def strip_marks(text: str) -> str:
    """去掉系统贴的标注，只留下载到的 Word 里有的文字：填空标记 ⟦⟧、⚠️ 待核实：、【高亮冲突：X】→ X。【待补充】保留。"""
    # 有填空标记的，冲突标注占满整个填空值：值里自带的「】」不是标注的结尾
    # 两条都不越过下一个标注的开头：没有闭合的标注很多时，耗时才不会按长度的平方增长
    text = re.sub(r"⟦【高亮冲突：([^⟦⟧]*)】⟧", r"\1", text)
    text = re.sub(r"[⟦⟧]|⚠️\s*待核实：", "", text)
    return re.sub(r"【高亮冲突：([^【\n]*?)】", r"\1", text)


def sentences(text: str) -> list[str]:
    text = strip_marks(text.replace("\ufeff", ""))
    # 律师稿常有缩进空格（含全角空格），比对时忽略
    text = re.sub(r"[ \t\u3000]+", "", text)
    # 不按冒号切：「依据合同第X条约定：…」应算一句
    parts = re.split(r"(?<=[。；;])|\n+", text)
    return [p for p in (s.strip() for s in parts) if p]


def diffs(lawyer_text: str, system_text: str) -> list[dict]:
    """每处差异 {n, kind, lawyer, system}，从 1 编号；一边没有的为空串。"""
    lawyer, system = sentences(lawyer_text), sentences(system_text)
    out: list[dict] = []
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(a=lawyer, b=system, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        left, right = lawyer[a1:a2], system[b1:b2]
        for i in range(max(len(left), len(right))):
            out.append({
                "n": len(out) + 1,
                "kind": _KINDS[op],
                "lawyer": left[i] if i < len(left) else "",
                "system": right[i] if i < len(right) else "",
            })
    return out


def render(lawyer_text: str, system_text: str) -> str:
    """差异列成 Markdown。"""
    rows = diffs(lawyer_text, system_text)
    n_lawyer, n_system = len(sentences(lawyer_text)), len(sentences(system_text))
    same = n_lawyer - sum(1 for r in rows if r["lawyer"])
    out = [
        "# 律师诉状 vs 系统生成",
        "",
        f"律师稿 {n_lawyer} 句，系统稿 {n_system} 句。",
        f"完全相同 {same} 句，差异 {len(rows)} 处。",
        "",
        "| # | 类型 | 律师稿 | 系统稿 |",
        "|---|---|---|---|",
    ]
    out += [
        f"| {r['n']} | {r['kind']} | {r['lawyer'].replace('|', '｜')} | {r['system'].replace('|', '｜')} |"
        for r in rows
    ]
    return "\n".join(out)
