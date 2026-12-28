# clause_no 单测：两种「只写最细一级」的差别、单一条款号、条款位置拆条号。
# 回原文核对见 test_anchoring，去掉引文开头条号见 test_derived_fields，违约句的取法见 test_round5_rules。
import pytest

from app.services.clause_no import (
    clause_parts,
    finest_clause_no,
    finest_segments,
    single_article_no,
)


@pytest.mark.parametrize(
    ("location", "breach", "dispute"),
    [
        ("第十四条第14.1条", "第14.1条", "第14.1条"),
        # 以下是两种口径现有的差别（待统一，#292）：改口径时这里要跟着改
        ("第十四条第13.1条", "第13.1条", "第十四条第13.1条"),
        ("第十四条第14.1款", "第14.1条", "第十四条第14.1款"),
        ("第十四条14.1条", "第14.1条", "第十四条14.1条"),
        ("第十四条第14.1条及第六条第6.3条", "第十四条第14.1条及第六条第6.3条", "第14.1条及第6.3条"),
        ("第十四条第14.1条和第六条第6.3条", "第6.3条", "第14.1条和第6.3条"),
        ("第十条第10．2条", "第十条第10．2条", "第10.2条"),
        ("专用条款第十条第10.2条第3款", "第10.2条", "专用条款第10.2条第3款"),
    ],
)
def test_finest_level_differs_between_breach_and_dispute(location, breach, dispute):
    assert (finest_clause_no(location), finest_segments(location)) == (breach, dispute)


@pytest.mark.parametrize(
    ("location", "no"),
    [("第9.2条", "9.2"), (" 第 9．2 条 ", "9．2"), ("第一百二十条", "一百二十"), ("第9.2款", None), ("第9条第2款", None), ("第9条及第2条", None), ("", None)],
)
def test_single_article_no(location, no):
    assert single_article_no(location) == no


@pytest.mark.parametrize(
    ("location", "parts"),
    [
        ("第四条第4.1条", [([(4,), (4, 1)], "")]),  # 中文条号与最细一级都要找到
        ("第4条第4.1条", [([(4, 1)], "")]),  # 阿拉伯数字的上级不单独找
        (" 第 10．2 条", [([(10, 2)], "")]),  # 全角点、空白自己归一
        ("第五条5.1及第一条总则", [([(5,), (5, 1)], ""), ([(1,)], "总则")]),
        ("第2条及战略合同第10条", None),
        ("第十九章第2条", None),
        ("关于争议的解决", None),
    ],
)
def test_clause_parts(location, parts):
    assert clause_parts(location) == parts
