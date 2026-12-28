# 律师诉状 vs 系统生成诉状：按句对齐，列出不同之处（Markdown）。
# 用法：python3 -I compare.py <律师诉状.txt> <系统 complaint.txt> [输出.md]
# 对齐规则与导出 eval 案卷共用一份：backend/scripts/case_eval/complaint_diff.py（部署的镜像里没有 .claude，所以放在后端）。
# 只做文字层面的对齐，差异的性质（抽取错误 / 模板写法不同 / 材料里没有的事实）由人判断。
import importlib.util
import sys
from pathlib import Path

_SHARED = Path(__file__).resolve().parents[4] / "backend" / "scripts" / "case_eval" / "complaint_diff.py"


def load_shared():
    """按路径载入：-I 运行时不在模块搜索路径里。"""
    spec = importlib.util.spec_from_file_location("complaint_diff", _SHARED)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    lawyer = Path(sys.argv[1]).read_text(encoding="utf-8-sig", errors="replace")
    system = Path(sys.argv[2]).read_text(encoding="utf-8", errors="replace")
    text = load_shared().render(lawyer, system)
    if len(sys.argv) > 3:
        Path(sys.argv[3]).write_text(text, encoding="utf-8")
        print(sys.argv[3])
    else:
        print(text)


if __name__ == "__main__":
    main()
