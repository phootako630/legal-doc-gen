"""线上案件快照 → eval 案卷（#157）：律师导出过起诉状的案件，变成和真实案卷集同样的目录，可严格回放、记 Langfuse。

快照含案卷原文：导出的案卷与真实案卷同样只放服务器私有目录或开发者电脑，绝不进仓库。

用法（在服务器上，用当前部署的代码；导出目录在容器里，再拷出来）：
    docker compose exec backend python scripts/export_snapshots.py /srv/backend/data/snapshots /tmp/exported
    docker compose exec backend python scripts/export_snapshots.py … --run <run_id>   # 只导出某个案件（可重复）
    docker compose cp backend:/tmp/exported ./exported-cases

导出后严格回放（不调用接口、零费用）：
    python scripts/eval_cases.py <导出目录> --strict [--langfuse]
已导出过的案件（目录已存在）跳过；律师还没导出起诉状的案件没有标准答案，不导出。

定稿（#454）：律师交过定稿的案件，目录里另有 final_draft* 几个文件（定稿原文件与文字、系统全文、字段提示与逐句差异），
snapshot.json 的 final_draft.status 是核对状态：没有定稿 / 未修改 / 待核对 / 已核对。提示不会改标准答案：
    1. 看 final_draft_diff.md，回材料核对，改 expected.json 里记错的取值；
    2. 把 snapshot.json 里的「待核对」改成「已核对」。没改之前，eval 报告把这个案件列在「定稿待核对」一节。
标准答案改过之后才收到定稿的，只补定稿，不碰 expected.json（目录改过名也认得）：
    docker compose run --rm -v /srv/eval-cases:/srv/eval-cases backend \\
        python scripts/export_snapshots.py /srv/backend/data/snapshots /srv/eval-cases --drafts-only
可以反复跑：同一份定稿不重写，「已核对」保留；律师换了一份的，文件替换、状态回到「待核对」；撤回了的，删掉之前导出的定稿文件。
差异文件会被替换，备注不要只写在里面。写到一半中断的，状态是「待核对」，再跑一次就会写全。
案卷在自己电脑上的：把 materials/、cache/、_runs/ 以外的文件整个打包放到服务器上，补完再整个拿回来，
命令见 deploy/README.md 6.1 节（docker 命令没有在真实服务器上试过）。只放 snapshot.json 不够：
要对照 expected.json 才知道标准答案与交上定稿时的字段是否一致。
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.case_eval.draft_export import SkipCase  # noqa: E402
from scripts.case_eval.snapshot_export import add_final_draft, completed_runs, export_case  # noqa: E402


def _draft_line(draft: dict) -> str:
    """定稿核对状态与字段提示：只有字段名，不含取值。"""
    parts = [f"定稿：{draft['status']}"]
    for label, name in (("可能在 Word 里改过", "maybe_edited"), ("可能已补填", "maybe_filled")):
        if draft.get(name):
            parts.append(f"{label} {len(draft[name])} 个：{'、'.join(draft[name])}")
    return "；".join(parts)


def _export(args: argparse.Namespace, run_id: str) -> tuple[str, list[str]]:
    info = export_case(args.snapshots, run_id, args.out)
    edited = f"，律师改过 {len(info['edited'])} 个：{'、'.join(info['edited'])}" if info["edited"] else ""
    draft = info["final_draft"]
    return (
        f"[导出] {info['case']}：{info['fields']} 个字段{edited}。{_draft_line(draft)}",
        info["warnings"] + draft.get("warnings", []),
    )


def _add_draft(args: argparse.Namespace, run_id: str) -> tuple[str, list[str]]:
    info = add_final_draft(args.snapshots, run_id, args.out)
    draft = info["final_draft"]
    if not info["changed"]:
        return f"[补定稿] {info['case']}：没有变化。定稿：{draft.get('status')}", []
    return f"[补定稿] {info['case']}。{_draft_line(draft)}", draft.get("warnings", [])


def main() -> None:
    parser = argparse.ArgumentParser(description="线上案件快照导出成 eval 案卷")
    parser.add_argument("snapshots", help="快照目录（服务器容器里是 /srv/backend/data/snapshots）")
    parser.add_argument("out", help="导出到这个目录（每个案件一个子目录）")
    parser.add_argument("--run", action="append", default=[], help="只导出这个 run_id（可重复）")
    parser.add_argument("--drafts-only", action="store_true",
                        help="不导出新案件，只给 out 里已导出的案卷补上定稿文件和核对状态，不碰标准答案")
    args = parser.parse_args()

    runs = args.run or completed_runs(args.snapshots)
    if not runs:
        raise SystemExit("没有可导出的案件（律师导出过起诉状的案件才有标准答案）")
    if not os.path.isdir(args.out):
        os.makedirs(args.out, mode=0o700)
        os.chmod(args.out, 0o700)
    handle = _add_draft if args.drafts_only else _export
    done = skipped = 0
    for run_id in runs:
        try:
            line, warnings = handle(args, run_id)
        except SkipCase as exc:
            print(f"[跳过] {exc}")
            skipped += 1
            continue
        except Exception as exc:  # noqa: BLE001 — 一个案件出错不影响其余案件；异常原文可能带材料文件名、取值，不打印
            # 只补定稿的不能叫人删目录：标准答案可能已人工改过，再跑一次就会写全
            advice = "再补一次即可重试" if args.drafts_only else "如这次新建出了目录，请删掉再导"
            print(f"[跳过] {run_id}：出错（{type(exc).__name__}）。{advice}")
            skipped += 1
            continue
        done += 1
        print(line)
        for w in warnings:
            print(f"    ⚠️ {w}")
    print(f"共{'处理' if args.drafts_only else '导出'} {done} 个案件，跳过 {skipped} 个 → {args.out}")


if __name__ == "__main__":
    main()
