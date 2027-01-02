# 派生字段：按律师确认的填写规则，由已抽取字段确定性推出起诉状里的若干取值与措辞。
#
# 规则来源：律师诉状模板的红字注释 + 两份《起诉状规则确认单》的答复（题号见各函数，「补」=补充单）。
#   - 原告：买卖合同 = 总公司全称，合同盖章页乙方像原告（总公司的分公司，或原告信息表里查得到）且与
#     总公司不一致时才以乙方为准（补 1）；安装合同一律以合同盖章页乙方为准，乙方读不到或不像原告时才按
#     审批表「合同分公司」推出（第 6 题；确认单（五）第 1 题）；
#     总公司写「法定代表人」（补 7）
#   - 原告电话固定；信用代码 / 负责人 / 住址取原告信息表（第 7 题）
#   - 被告名称：以合同盖章页甲方为准，审批表「合同买方名称」只在甲方读不到时用（律师反馈）；甲方是项目部时
#     起诉所属公司（确认单（六）第 3 题）；被告是分公司时只起诉分公司（首份确认单第 16 题）
#   - 买卖合同措辞：「安装」→「供货」，「安装价格」→「产品价格」（第 18 题）
#   - 台数：约定台数取合同（补 2；读不到暂取审批表、标待核实，待确认单（十一）第 10 题），验收台数取验收报告（第 3 题）；合同含 VGE 家用电梯时
#     核对差额（补 2）；没有验收台数时不拿签约台数代替（#168 评审，宁缺勿造）
#   - 逾期利息：合同有甲方逾期付款利率则用合同约定，否则用 LPR 常规话术（第 14 题、补 3）
#   - 管辖：按争议条款约定的地点写管辖句与致送法院（第 13 题；未约定地点依据民诉法第二十四条，补 6）；
#     约定仲裁则整篇改为仲裁申请书（补 6）
#   - 「已全部移交物业并办理结算」：合同付款条件有「结算」才写「并办理结算」（补 5）
#   - 付款比例：合同有质保金时按律师选择写「支付至 X% 合同款」（第 9 题、补 4）
#   - 第三轮确认单：违约条款写「违约金」则诉状写违约金并引用条款（第 4 题）；已付 / 欠款二者之和
#     不等于总价时写算式（第 6 题；占合同款比例后改为默认不写，确认单（五）第 4 题）；交货地管辖（第 9 题）；独立工程公司
#     做原告写自己的全称和「法定代表人」（第 12 题）；只有总公司写职务（第 13 题）；
#     管辖依据写法律全称（第 16 题）
# 律师改过的值（src 以「律师」开头）一律保留，不覆盖：AI 只提议，律师拍板。
from __future__ import annotations

import calendar
import functools
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal, get_args

from app.config import PLAINTIFF_HQ_NAME, PLAINTIFF_HQ_REP_TITLE, PLAINTIFF_PHONE
from app.services.branch_registry import lookup_plaintiff, resolve_plaintiff_name
from app.services.branch_table import normalize_name
from app.services.clause_no import (
    finest_clause_no,
    single_article_no,
    strip_repeated_clause_no,
)
from app.services.cn_numerals import CN_UPPER, cn_number
from app.services.cn_numerals import cn_int as _cn_int

# 争议条款选项识别在 dispute_choice（#184 拆出）
from app.services.dispute_choice import (
    DisputeChoice,
    choice_note,
    classify_choice,
    compact,
)
from app.services.doc_search import refers_to_strategic
from app.services.extraction import (
    PARTY_UNCONFIRMED_NOTE,
    RATE_MARK_RE,
    SELLER_RATE_DROPPED_NOTE,
    UNANCHORED_NOTE,
)
from app.services.lawyer_source import is_lawyer_confirmed, without_old_location
from app.services.ocr_source import has_ocr_mark, is_ocr_src
from app.services.page_reads import page_failures
from app.services.payment_nodes import (
    PaymentStage,
    case_payment_section,
    item_numbers,
    match_cumulative,
    owed_stages,
    parse_payment_stages,
    split_payment_sections,
)
from app.services.register_match import strip_invisible
from app.services.validators import (
    MAIN_CONTRACT_HINT,
    parse_amount,
    parse_date,
    parse_qty,
)

# 逾期付款利息的常规话术（诉状中"按照……计至实际付清之日止"）
# 补充确认单第 3 题：以「全国银行间同业拆借中心公布的一年期贷款市场报价利率」为准
LPR_INTEREST_BASIS = "全国银行间同业拆借中心公布的一年期贷款市场报价利率"
# 未约定管辖地点时的依据（补充确认单第 6 题：第24条，不引条文原文；第三轮第 16 题：写法律全称）
_GENERAL_JURISDICTION_BASIS = "依据《中华人民共和国民事诉讼法》第二十四条"
_MISSING = "【待补充】"

_CJK = "\\u4e00-\\u9fa5"  # 常用汉字区间（正则转义形式）
# 地址前常见的方位词（「位于南京市…」），不去掉会被误当成市名的一部分
_LEADING_WORDS_RE = re.compile(r"^(?:项目|工程)?(?:位于|坐落于|地处|地址为|地址：|在)")
_PROVINCE_RE = re.compile(f"^[{_CJK}]{{2,7}}?(?:省|自治区)")
# 省名本身不当市名（「山东市中区」「江苏吴江区」只写了省和区），只有吉林省另有同名的吉林市
_NOT_CITY = (
    "河北|山西|辽宁|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南|广东|海南|四川|贵州|云南|陕西|甘肃|青海|"
    "内蒙古|广西|西藏|宁夏|新疆"
)
# 省名漏写「省」字（「江苏南京市……」）、开头多了「于」（「于上海市……」）：后面紧接着写明「某某市」才去掉。没写「市」字的
# 分不清边界（「江苏睢宁县城区」会拆成「睢宁市县城区」），于洪区、于田县、于都县本身以「于」开头，都不去。地级市去掉
# 「市」字是两三个字，四个字的只在黑龙江、内蒙古、新疆；别的省放宽到四个字，会把「苏州太仓市」当成一个市
_LEAD = (
    f"(?:于?(?:(?:吉林|{_NOT_CITY})(?=[^市]{{2,3}}市)|(?:黑龙江|内蒙古|新疆)(?=[^市]{{4}}市))?"
    "(?=[^市县区旗]{2,4}市))?"
)
# 市 + 区/县/县级市/旗；从串首匹配，匹配不上宁可不推定（不猜）
_CITY_DISTRICT_RE = re.compile(
    f"^(?!于?(?:{_NOT_CITY})市){_LEAD}([{_CJK}]{{2,6}}?市)([{_CJK}]{{1,6}}?(?:新区|区|县|市|旗))"
)
# 合同常把地级市的「市」字省掉（「苏州吴江区某某路以北……」）：两字城市名 + 市辖区。
# 只认以「区」结尾的市辖区，不认开发区 / 园区等功能区（它们未必设法院）；结果照常标待核实
# 只认「两字城市 + 两字区名 + 区」（「苏州吴江区」）：三四字城市（乌鲁木齐、呼和浩特、石家庄）
# 和三字区名分不清边界，宁可不推、交律师填（#43 复审：不能凭长度拆分拼造辖区）
# 按「两字 + 两字 + 区」拆会拆错的：省名（吉林市只有这三个两字区和 _IRREGULAR_DISTRICTS 里的船营区）、三字的市和地区、
# 四字的区名。只对正式区县名核对过；三字的市后面跟「城区」「地区」等（「连云港城区」）仍会拆错。县名也不拆（「睢宁县城区」）
_NOT_CITY_NO_SHI = _NOT_CITY + (
    "|吉林(?!昌邑|龙潭|丰满)|佳木斯|攀枝花|阿克苏|阿勒泰|扎赉诺尔|富拉尔基|加格达奇|管城回族|顺河回族|瀍河回族|"
    "神农架林|堆龙德庆|沙依巴克|克拉玛依"
)
_CITY_NO_SHI_RE = re.compile(f"^(?!{_NOT_CITY_NO_SHI})([{_CJK}]{{2}})(?<![县区旗])(?![县区旗])([{_CJK}]{{2}}区)")
# 功能区不是行政区，未必设法院：写没写「市」字都不推，交律师确定。只收常见的几类，没有收全：
# 「经开」是经济技术开发区的简称；「新」兼管「高新区」「XX新区」；「度假」「示范」取自「旅游度假区」「自主创新示范区」；
# 「管理」取自湖南等地由派出机构管理的「XX管理区」；「集中」「集聚」「试验」「加工」「商务」「合作」取自「工业集中区」
# 「产业集聚区」「自贸试验区」「出口加工区」「商务区」「特别合作区」；「实验」「航空港」取自「航空港经济综合实验区」，
# 「新站」是合肥的新站高新区。补词前先对照正式市辖区名单：「站区」「港区」有正式的市辖区（焦作市中站区、秦皇岛市海港区），
# 只能连前面的字一起收
_FUNCTION_ZONE_RE = re.compile(
    r"(?:开发|经开|园|新|保税|工业|度假|示范|管理|集中|集聚|试验|实验|加工|商务|合作|航空港|新站)区$"
)
# 按上下两条正则会推错或推不出的正式区县，先逐个认。2026-12-23 用全国区县名单（npm 包 cn-division 2026.0.1，整理自
# 民政部国家地名信息库）逐个拼地址比对得出。自治州、地区、盟下面的县市，省直辖县级市，以及名称太长的（如达茂旗、
# 梅里斯达斡尔族区）仍推不出，留给律师填；区划调整后按民政部门最新公布更新
_IRREGULAR_DISTRICTS = (
    # 名称像功能区
    "上海市浦东新区", "天津市滨海新区", "沈阳市沈北新区", "清远市清新区", "长春市绿园区", "商丘市梁园区",
    "张家口市下花园区", "重庆市两江新区",
    # 名称像营区、街区
    "东营市东营区", "吉林市船营区", "郑州市上街区",
    # 名称像泛称（「市区」结尾的沙市区、新市区、西市区见下一类）
    "洛阳市老城区",
    # 名称里另含「市 / 县 / 旗」字（津市市见 _county_city）
    "荆州市沙市区", "乌鲁木齐市新市区", "营口市西市区", "三明市沙县区", "赣州市赣县区", "梅州市梅县区",
    "新乡市红旗区", "新乡市辉县市", "南阳市社旗县",
    # 名称以「市」开头，常省掉一个「市」字（「青岛市南区」）
    "青岛市市南区", "青岛市市北区", "济南市市中区", "枣庄市市中区", "内江市市中区", "乐山市市中区",
)
# 「两字市名 + 两字区名」的可省「市」字，与 _CITY_NO_SHI_RE 口径一致；第几个分组对应上面第几个
_IRREGULAR_DISTRICT_RE = re.compile(
    f"^{_LEAD}(?:"
    + "|".join(f"({d.replace('市', '市?', 1) if re.fullmatch('..市..区', d) else d})" for d in _IRREGULAR_DISTRICTS)
    + ")"
)
# 以「区」结尾却不是行政区的地名：「XX市某某小区工地」不能推成「XX市某某小区」法院
# （律师校准时 LLM 裁判发现：管辖句写成「XX市某某小区人民法院」）
# 只收确知不是行政区的后缀；「矿区」「林区」有真实的市辖区 / 县级区（石家庄市井陉矿区、邯郸市峰峰矿区，#167 评审），不收
# 「市区」「老城区」「主城区」「中心城区」是泛称（「无锡市市区」）；「城区」有正式的市辖区（晋城市城区、苏州市相城区），不能直接加；
# 其他泛称（「城区」「新城区」「中心区」等）暂照写的推（#391）
_NON_ADMIN_AREA_RE = re.compile(r"(?:小|社|校|厂|景|片|街|营|市|老城|主城|中心城)区$")
# 县级市法院不分区，地点只写「昆山」「常熟……项目」也能直接推定「昆山市」（确认单（六）B）。
# 名单只收江苏、湖南、山东（本所案件所在省份）的县级市，别省的仍需连地级市写全（「金华市义乌市」）；新增省份时补进来。
# 2026-12-22 按搜索到的官网内容逐省核对（官网原表没能直接打开）：江苏 21 个（省政府网站，截至 2025-12-31）、
# 湖南 19 个（省民政厅行政区划统计表，截至 2026-06-30）、山东 26 个（省政府网站，截至 2026-07）；章丘、即墨、蓬莱已撤市
# 设区，不在其列。区划调整后按民政部门最新公布更新。按省 → 上级地级市（自治州）分组，供核对县级市名前面写的城市
_COUNTY_CITIES_BY_PARENT = {
    "江苏": {
        "无锡": "江阴 宜兴", "徐州": "新沂 邳州", "常州": "溧阳", "苏州": "常熟 张家港 昆山 太仓",
        "南通": "启东 如皋 海安", "盐城": "东台", "扬州": "仪征 高邮", "镇江": "丹阳 扬中 句容",
        "泰州": "兴化 靖江 泰兴",
    },
    "湖南": {
        "长沙": "浏阳 宁乡", "株洲": "醴陵", "湘潭": "湘乡 韶山", "衡阳": "耒阳 常宁", "邵阳": "武冈 邵东",
        "岳阳": "汨罗 临湘", "常德": "津市", "益阳": "沅江", "郴州": "资兴", "永州": "祁阳", "怀化": "洪江",
        "娄底": "冷水江 涟源", "湘西": "吉首",
    },
    "山东": {
        "青岛": "胶州 平度 莱西", "枣庄": "滕州", "烟台": "龙口 莱阳 莱州 招远 栖霞 海阳",
        "潍坊": "青州 诸城 寿光 安丘 高密 昌邑", "济宁": "曲阜 邹城", "泰安": "新泰 肥城", "威海": "荣成 乳山",
        "德州": "乐陵 禹城", "聊城": "临清", "滨州": "邹平",
    },
}
# 县级市 → （上级地级市，所在省）
_COUNTY_CITY_PARENTS = {
    name: (city, province)
    for province, cities in _COUNTY_CITIES_BY_PARENT.items()
    for city, names in cities.items()
    for name in names.split()
}
# 前面可带省名、上级地级市（自治州）（「江苏苏州昆山市」「苏州昆山」「江苏昆山」「湘西州吉首」），写得对不对由 _county_city 核对。
# 开头多了「于」，或漏写「省」字又连写地级市的，县级市须写「市」字：「湖南长沙市浏阳河畔」「于栖霞迈皋桥」不是县级市（#386 评审）。
# 名字后紧跟「区 / 县」是同名的区县（「怀化市洪江区」），不当县级市（#65 评审）；「怀化市洪江管理区」也不是洪江市
_COUNTY_CITY_RE = re.compile(
    f"^(于)?({'|'.join(_COUNTY_CITIES_BY_PARENT)})?(?:([{_CJK}]{{2}})(?:市|(?:土家族苗族自治|自治)?州)?)??"
    f"({'|'.join(sorted(_COUNTY_CITY_PARENTS, key=len, reverse=True))})"
    r"(市)?(?![区县]|管理区)"
)
# 县级市名后面到第一个路名字之前，须出现区 / 镇 / 项目等地名单位，才算地址以县级市开头；否则多半是路名
# （上海「常熟路」、长沙「浏阳河大道」，#65 评审）。名字后写了「市」的不受此限
_ROAD_CHAR_RE = re.compile(r"[路街道巷弄]")
_PLACE_UNIT_RE = re.compile(r"区|镇|乡|村|项目|地块|工地|园|苑|小区")
# 争议条款里点名的具体法院（不是「所在地 / 当地」法院）
_NAMED_COURT_RE = re.compile(r"(?:[市区县]|中级)人民法院")
_PLAINTIFF_SIDE = "原告|乙方|承包方|承包人|卖方|供方|出卖人"
_DEFENDANT_SIDE = "被告|甲方|发包方|发包人|买方|需方"
_PLAINTIFF_SEAT_RE = re.compile(f"(?:{_PLAINTIFF_SIDE})(?:所在地|住所地)")
_DEFENDANT_SEAT_RE = re.compile(f"(?:{_DEFENDANT_SIDE})(?:所在地|住所地)")
# 「合同施工安装地人民法院」也是工程所在地（律师新案例：一件山东安装案）
_SITE_RE = re.compile(r"工程所在地|项目所在地|合同履行地|履行地|交货地|施工安装地|安装地|施工地")
# 点名的基层法院：「提交肥城市人民法院诉讼」→ 肥城市。前面须有提交 / 向 / 由等动词，防止把前文吞进法院名；
# 「中级人民法院」不匹配（不考虑中级法院，仍交律师）
_NAMED_BASIC_COURT_RE = re.compile(f"(?:提交|提请|向|由|至|在)([{_CJK}]{{2,12}}?[市区县])人民法院")
# 仲裁机构名前常见的动词 / 介词：从条款截机构名时按它们切开取最后一段（_BODY_LEAD_RE），分会名里也不能出现它们
# （_ARB_BRANCH_NAME），两处共用这一份。「申请人 / 被申请人 / 申请方所在地仲裁委员会」里的「申请」不是动词（#183 评审）
_BODY_LEAD = r"提交|提请|交由|申请(?![人方])|向|由|至|到|报|给"
# 分会名（「……仲裁委员会上海分会」「……仲裁委员会（上海分会）」）里不出现的字词：上面的动词介词、「仲裁」「申请」、
# 「按 / 依 / 在 / 的」、连词与叙述用词（「申请仲裁并由其分会审理」「……规定的分会」），以及「任一 / 所属 / 下设 / 各 /
# 其 / 该 / 指定 / 有关」等泛称——「任一分会」「所属分会」不是具体的分会，并进机构名就成了不存在的机构（宁缺勿造）
_ARB_BRANCH_EXCLUDED = (
    rf"{_BODY_LEAD}|申请|仲裁|争议|纠纷|解决|选择|审理|受理|管辖|约定|规定|"
    r"任一|任何|所属|下设|指定|有关|相关|当地|[按依在其各该的或及和与并]"
)
_ARB_BRANCH_CORE = f"(?:(?!{_ARB_BRANCH_EXCLUDED})[{_CJK}]){{1,12}}?分会"
# 分会后紧跟「或 / 及 / 和 / 与 / 、」再接一个分会（「上海分会或北京分会」）：条款列了几个分会，不替律师选
_MULTI_BRANCH_TAIL = r"[或及和与、/][^，。；,;]{0,20}?分会"
_MULTI_BRANCH_RE = re.compile(rf"分会[）)]?{_MULTI_BRANCH_TAIL}")
# 仲裁委员会 / 仲裁院 / 仲裁中心之后的分会名；括号写法照原文保留
_ARB_BRANCH_NAME = f"(?:{_ARB_BRANCH_CORE}|[（(]{_ARB_BRANCH_CORE}[）)])(?!{_MULTI_BRANCH_TAIL})"
_ARB_BRANCH_NAME_RE = re.compile(_ARB_BRANCH_NAME)
_ARB_BODY_SUFFIX = "(?:仲裁委员会|仲裁院|仲裁中心)"
_ARB_BODY_SUFFIX_RE = re.compile(f"{_ARB_BODY_SUFFIX}$")
# 仲裁机构名（合同附录里写「仲裁机构：上海国际经济贸易仲裁委员会」，正文争议条款只写「按附录」）；
# 分会只认挂在仲裁委员会 / 仲裁院 / 仲裁中心之后的，「××协会分会」「××仲裁协会分会」不算
_ARBITRATION_BODY_NAME_RE = re.compile(f"{_ARB_BODY_SUFFIX}(?:{_ARB_BRANCH_NAME})?$")
# 争议条款写了走法院的字样（「由工程所在地管辖」也是，「公司法定代表人」不是），才能说「约定诉讼」（#311）；
# 「诉讼期间」「诉讼费用」是套话，不算约定诉讼
_LITIGATION_RE = re.compile(r"法院|诉讼(?!期间|费)|起诉|诉诸|(?<!公)司法|地管辖")
# 分句提到主合同、附录等别处的约定（_dispute_elsewhere 用）；「因主合同产生的纠纷」「附件为合同组成部分」不算。
# 「按……约定」这一支有意从宽，可能把别的约定也留给律师。「见附件……」是明确转引，后面写什么都算；括号里的「（见附件一）」除外
_ELSEWHERE_RE = re.compile(
    r"^[^（(]*见[^及]*(?:附录|附件)"
    r"|(?:主合同|(?:业主|总承?包)[^商]*(?:合同|方式|约定)|附录|附件|[专通]用条|招标文件|[按照].*(?<!本合同)约定)"
    r"(?![^决理]*(?:产生|引起|发生|有关的)|[^决理管（(]*组成)"
)
# 写明按 / 见附录、主合同（document_kind_field 用）；「因本合同及其附件引起的争议」「附件与本合同具有同等效力」不算
_REFERS_RE = re.compile(r"(?:[按照依据见]|适用|执行)[^及，,；;。！!？?]*(?:附录|附件|主合同)")
_DISPUTE_CONTEXT_RE = re.compile(r"(?:争议|纠纷|争端|协商)(?!期间)")
_CLAUSE_SPLIT_RE = re.compile(r"[，,；;。！!？?]")
# 金额里的千分位逗号（「10,000元」「10，000元」）：前面 1–3 位数字、后面恰好三位一组，不是分句边界
_THOUSANDS_COMMA_RE = re.compile(r"(?<=\d)(?<!\d{4})[，,](?=\d{3}(?!\d))")
_PART_RE = re.compile(rf"(?:[^，,]|{_THOUSANDS_COMMA_RE.pattern})+")  # 逗号隔开的一个分句
_DELIVERY_RE = re.compile(r"交货地")
_SIGN_PLACE_RE = re.compile(r"合同签订地|签订地")
_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
# 争议条款里的仲裁机构名（LLM 未抽出时的兜底）；去掉前面的动词
# 仲裁委员会 / 仲裁院 / 仲裁中心（及其分会）都截
_ARBITRATION_BODY_RE = re.compile(f"([{_CJK}]{{2,20}}?{_ARB_BODY_SUFFIX}(?:{_ARB_BRANCH_NAME})?)")
# 争议条款写明选项时，从选中项截机构；截到的串按这些介词 / 动词切开取最后一段
_PICKED_BODY_RE = re.compile(f"([{_CJK}]{{2,30}}?{_ARB_BODY_SUFFIX}(?:{_ARB_BRANCH_NAME})?)")
_BODY_LEAD_RE = re.compile(f"(?:{_BODY_LEAD})")


def _node(fields: dict, key: str) -> dict:
    node = fields.get(key)
    return node if isinstance(node, dict) else {"value": node}


def _str_value(fields: dict, key: str) -> str | None:
    val = _node(fields, key).get("value")
    if val is None:
        return None
    s = str(val).strip()
    return s or None


def _has_words(value: object) -> bool:
    """至少有一个文字（汉字或字母）。条款只剩标点、编号或看不见的字符时等于没读到，不能照抄进起诉状。"""
    return bool(re.search(r"[^\W\d_]", str(value or "")))


def _address_body(address: str) -> str:
    """去掉空白、开头的方位词和省名，从市名开始看。"""
    s = re.sub(r"\s+", "", address)
    s = _LEADING_WORDS_RE.sub("", s, count=1)
    return _PROVINCE_RE.sub("", s, count=1)


def _county_city(s: str) -> str | None:
    """
    地址以县级市名开头（「昆山……项目」「苏州昆山开发区……」）→「昆山市」；路名等推不出返回 None。
    名字前写了省名、城市的，须是它所在的省、上级地级市：「南京市栖霞……」不是烟台的栖霞市，
    「于天津市……」「长沙津市小区」里的「津市」不是津市市（#370 评审）。
    """
    m = _COUNTY_CITY_RE.match(s)
    if not m:
        return None
    yu, province, city, name, shi = m.groups()
    parent_city, parent_province = _COUNTY_CITY_PARENTS[name]
    if (city or parent_city) != parent_city or (province or parent_province) != parent_province:
        return None
    # 「于栖霞市政工程」「于栖霞市场」「于栖霞市民广场」的「市」不算写了「市」字；「市中心」「市郊」说的就是该市，照推
    if (yu or (province and city)) and (not shi or s.startswith(("政", "场", "民"), m.end())):
        return None
    if not shi:
        rest = s[m.end() :]
        road = _ROAD_CHAR_RE.search(rest)
        if road and not _PLACE_UNIT_RE.search(rest[: road.start()]):
            return None
    return f"{name}市"


def _court_name(city: str, name: str) -> str:
    """市、区县名 → 法院名里的写法：县级市、县只写自己（「辉县市」），市辖区连市名写。"""
    return name if name.endswith(("市", "县")) else city + name


def derive_court_district(address: str | None) -> str | None:
    """
    由地址推定法院辖区，如「江苏省南京市雨花台区某某二期项目」→「南京市雨花台区」。
    县级市、县只写县级市 / 县：「江苏省苏州市昆山市花桥镇」→「昆山市」（律师确认单（四）
    第 3 题）、「江苏省徐州市沛县某镇」→「沛县」（补充答复 Q5）；市辖区写「市 + 区」。
    地址省了「市」字的「苏州吴江区……」按「苏州市吴江区」推定；只写县级市名的「昆山某某项目」
    按「昆山市」推定（县级市法院不分区，确认单（六）B）。
    推不出返回 None。省「市」字只认两字城市 + 两字区名（#43 复审）；同名区县与路名不当县级市（#65 评审）；
    省名漏写「省」字、但地级市写了「市」字的（「江苏南京市……」）与写了一样推；只写省和区（「江苏吴江区」）、
    「省」「市」都没写的市辖区（「江苏苏州吴江区」）、连写地级市而没写「市」字的县级市（「江苏苏州市昆山开发区」）
    不推（#371、#386 评审）。
    小区、校区等不是行政区（律师校准时 LLM 裁判发现），「市区」「老城区」等泛称也不推（#371）、「矿区」照常推（#167 评审）；开发区、园区等功能区
    写没写「市」字都不推，挂在县级市名下的按县级市（「苏州市昆山开发区」→ 昆山市）（#364）——见上方各常量注释。
    """
    if not address:
        return None
    s = _address_body(address)
    m = _IRREGULAR_DISTRICT_RE.match(s)
    if m:
        return _court_name(*re.split("(?<=市)", _IRREGULAR_DISTRICTS[m.lastindex - 1], maxsplit=1))
    m = _CITY_DISTRICT_RE.match(s)
    if (
        m
        and not re.fullmatch(".市", m.group(2))  # 「津市市」「新市区」只拆到「津市」「新市」，不是完整的市名
        and not _NON_ADMIN_AREA_RE.search(m.group(2))
        and not _FUNCTION_ZONE_RE.search(m.group(2))
    ):
        return _court_name(m.group(1), m.group(2))
    # 没写到区县，或写的是小区、开发区等：看是不是以县级市名开头（「苏州市昆山开发区」→ 昆山市）
    county = _county_city(s)
    if county or m:
        return county
    m = _CITY_NO_SHI_RE.match(s)
    if not m or _NON_ADMIN_AREA_RE.search(m.group(2)) or _FUNCTION_ZONE_RE.search(m.group(2)):
        return None
    return f"{m.group(1)}市{m.group(2)}"


def _in_function_zone(address: str) -> bool:
    """
    推不出辖区的地址是不是写在功能区里（只用于出处措辞）：看第一个「区」。没写城市、省了「市」字或与城市隔开的
    正式市辖区（「广东清新区」「上海浦东新区」）推不出，但不能说成功能区；「滨海新区」各地都有，只有天津的是市辖区。
    """
    m = re.match(r"[^区]+区", _address_body(address))
    if not m or not _FUNCTION_ZONE_RE.search(m.group(0)):
        return False
    formal = tuple(d.partition("市")[2] for d in _IRREGULAR_DISTRICTS if d != "天津市滨海新区")
    return not (m.group(0).endswith(formal) or re.search("^于?滨海新区$|天津.*滨海新区$", m.group(0)))


def _no_district_note(label: str, address: str) -> str:
    """地址推不出辖区时的出处文字（工程所在地、交货地点、签订地、原告 / 被告住址共用），后面接请律师确定或推断依据。"""
    zone = "在开发区、园区等功能区，" if _in_function_zone(address) else ""
    return f"{label}「{address}」{zone}未能认出所属区县"


# ── 合同类型与原告 ────────────────────────────────────────────────────────────
def contract_kind(fields: dict) -> str:
    """审批表「合同类型」→ '买卖' / '安装'。识别不出按安装合同处理（本系统的主场景）。"""
    raw = _str_value(fields, "contract_type") or ""
    if any(w in raw for w in ("买卖", "设备", "供货", "采购")):
        return "买卖"
    return "安装"


def _is_branch(name: str) -> bool:
    return name.endswith("分公司")


def derive_plaintiff_name(kind: str, branch_raw: str | None) -> tuple[str, bool] | None:
    """
    原告全称。返回 (名称, 是否需核实)；推不出返回 None。
    安装合同取「合同分公司」路径中第一个以「分公司」结尾的层级（如「集团/营销网络/江苏分公司」
    → 江苏分公司），前面拼总公司全称；路径里有多个分公司时仍取第一个，但标待核实。
    路径里是独立的工程 / 营销公司（以「有限公司」结尾、不是总公司本身，如「无锡日立电梯工程
    有限公司」）时，原告就是该公司，不拼总公司（第三轮确认单第 12 题）；写的是简称时按原告信息表
    补成全称。
    """
    if kind == "买卖":
        return PLAINTIFF_HQ_NAME, False
    if not branch_raw:
        return None
    hq = normalize_name(PLAINTIFF_HQ_NAME)
    segments = [normalize_name(s) for s in re.split(r"[/／\\\\>]", branch_raw)]
    candidates = [
        s for s in segments if _is_branch(s) or (s.endswith("有限公司") and s != hq)
    ]
    if not candidates:
        return None
    name = candidates[0]
    if _is_branch(name):
        full = name if name.startswith(hq) else hq + name
        return full, sum(_is_branch(s) for s in segments) > 1
    # 独立公司：信息表里有就用表中全称；查不到照抄并标待核实（可能是简称）
    resolved = resolve_plaintiff_name(name)
    return (resolved, False) if resolved else (name, True)


def _compact(text: str | None) -> str | None:
    return re.sub(r"\s+", "", text) if text else None


def _plausible_plaintiff(name: str) -> bool:
    """
    合同乙方像原告：总公司或其分公司（去空白、统一括号后名称含总公司全称），或原告信息表里查得到
    （独立工程公司；全称精确匹配，或表中有且只有一个全称以它结尾，见 resolve_plaintiff_name）。
    施工单位、监检机构等别的公司不能当原告（律师反馈：系统曾把验收报告上的「施工单位」
    当成合同乙方）。
    """
    return normalize_name(PLAINTIFF_HQ_NAME) in normalize_name(name) or (
        resolve_plaintiff_name(name) is not None
    )


def _same_name(a: str, b: str) -> bool:
    """同一公司名：去空白、统一括号后相同（合同里常写半角括号，系统拼出的名称用全角括号）。"""
    return normalize_name(a) == normalize_name(b)


def _source_risk_note(fields: dict, key: str, label: str) -> str:
    """
    把上游字段的风险标记带到派生值上：原文未找到 / OCR 识别 / 其他待核实。
    派生的原告、被告名称直接写进起诉状，不能因为换了一个 src 就丢掉这些提示（宁缺勿造）。
    """
    src = str(_node(fields, key).get("src") or "")
    notes = []
    if "原文未找到" in src:
        notes.append(f"{label}原文未找到，待核实")
    if is_ocr_src(src):
        notes.append("合同为扫描件，OCR识别，请核实")
    if not notes and "待核实" in src:
        notes.append(f"{label}待核实")
    return f"（{'；'.join(notes)}）" if notes else ""


def _party_unconfirmed(fields: dict, key: str) -> bool:
    """合同甲方 / 乙方抽到过名称，但没能从合同里证实（可能随后被清空）。本来就没读到的不算。"""
    src = str(_node(fields, key).get("src") or "")
    return PARTY_UNCONFIRMED_NOTE in src or UNANCHORED_NOTE in src


# 上游字段出处里的「《文件名》」及紧随的「第N页」
_CITE_RE = re.compile(r"《[^》]+》(?:第\s*\d+\s*页)?")


def _cite(fields: dict, key: str) -> dict:
    """
    派生值沿用上游字段的出处：src 开头写「《合同.pdf》第5页；」，并带上页码。
    「以合同为准」的值直接写进起诉状，律师要能看到出自哪份合同哪一页；回原文核对来源时
    也按 src 里的文件名优先查找，不写文件名就会先命中材料顺序里第一个含该名称的审批表（#113）。
    """
    node = _node(fields, key)
    m = _CITE_RE.search(str(node.get("src") or ""))
    out: dict = {"prefix": f"{m.group()}；" if m else ""}
    if isinstance(node.get("page"), int):
        out["page"] = node["page"]
    return out


# 派生节点上记沿用了哪个上游字段的出处（#354）：上游值同等命中几份材料时，材料面板按上游列出全部候选，
# 不跳到出处前缀里写的那一份（material_location.locate_noted_fields）
CITE_FIELD = "cite_field"


def _with_cite(result: dict, fields: dict, key: str) -> dict:
    """
    把上游字段 key 的「《文件名》第N页；」前缀与页码补到派生结果上（见 `_cite`）：被告 / 原告名称等「以合同为准」
    的派生值据此在审核页显示出自哪份合同哪一页，回原文核对来源时也优先查该合同（#113，出处可追溯）。
    加了前缀时另记上游字段 key（`CITE_FIELD`）。上游出处没写文件名时不加前缀、不带页码、不记 key。
    """
    cite = _cite(fields, key)
    result["src"] = cite["prefix"] + result["src"]
    if cite["prefix"]:
        result[CITE_FIELD] = key
    if "page" in cite:
        result["page"] = cite["page"]
    return result


def plaintiff_name_field(fields: dict) -> dict | None:
    """
    原告全称。
    安装合同：以合同盖章页乙方 / 安装方 / 安装单位（`contract_party_b`）为准，审批表「合同分公司」
    只作参考（确认单（五）第 1 题：有的地区诉讼由二级、三级分公司提起，合同却是一级分公司签的）。
    合同乙方读不到或不像原告（`_plausible_plaintiff`）时，才按审批表推出（`derive_plaintiff_name`），
    一律标待核实。
    买卖合同：总公司（`PLAINTIFF_HQ_NAME`）；合同盖章页乙方像原告（总公司的分公司、或原告信息表里
    查得到）且与总公司不一致时以合同乙方为准并标待核实（补充确认单第 1 题）；不像原告的忽略，照写总公司；
    抽取到的乙方没能从合同里证实时，照写的总公司也标待核实。
    """
    kind = contract_kind(fields)
    branch_raw = _str_value(fields, "plaintiff_branch_raw")
    derived = derive_plaintiff_name(kind, branch_raw)
    party_b = _compact(_str_value(fields, "contract_party_b"))
    if party_b and not _plausible_plaintiff(party_b):
        party_b_rejected = party_b
        party_b = None
    else:
        party_b_rejected = None

    if kind == "安装" and party_b:
        src = "按律师规则：以合同盖章页乙方为准"
        # 只差括号全角 / 半角的视为同一家公司：写规范全称（全角括号），不提示两者不同（#203 复审）
        value = next(
            (n for n in (derived and derived[0], PLAINTIFF_HQ_NAME) if n and _same_name(n, party_b)), party_b
        )
        if derived and not _same_name(derived[0], party_b):
            src += f"（审批表「合同分公司」推出「{derived[0]}」，仅作参考）"
        return _with_cite({
            "value": value,
            "src": src + _source_risk_note(fields, "contract_party_b", "合同乙方"),
            "channel": "text",
        }, fields, "contract_party_b")

    if derived is None:
        if not party_b:
            return None
        # 审批表「合同分公司」未填（独立工程公司签约时常见）：以合同盖章页乙方为准（第三轮第 12 题）
        return _with_cite({
            "value": party_b,
            "src": "按律师规则：审批表「合同分公司」未识别，取自合同盖章页乙方 / 安装方名称"
            + _source_risk_note(fields, "contract_party_b", "合同乙方"),
            "channel": "text",
        }, fields, "contract_party_b")
    name, uncertain = derived
    if kind == "买卖":
        src = "按律师规则：买卖合同原告为总公司"
    elif _is_branch(name):
        src = f"按律师规则：{_not_taken(fields, 'contract_party_b', '合同乙方')}，暂按审批表「合同分公司」（{branch_raw}）推出，待核实"
    else:
        absent = _not_taken(fields, "contract_party_b", "合同乙方")
        src = f"按律师规则：{absent}，审批表「合同分公司」（{branch_raw}）为独立公司，写该公司全称，待核实"
    if kind == "安装" and uncertain:
        src += "；路径中有多个分公司 / 信息表中未找到"
    if party_b_rejected:
        # 安装合同走到这里已标待核实；买卖合同乙方被忽略时原告照写总公司，
        # 是否标待核实待确认（待确认单（十一）第 9 题），暂不标
        src += f"；合同乙方识别为「{party_b_rejected}」，不像原告，已忽略"
    if party_b and not _same_name(party_b, name):
        # 安装合同乙方像原告时已在上面返回，走到这里的只有买卖合同（补充确认单第 1 题）：
        # 总公司来自固定规则、没读审批表，出处不提审批表，免得律师去审批表里找依据
        return _with_cite({
            "value": party_b,
            "src": f"按律师规则：以合同盖章页乙方名称为准；与买卖合同默认原告（总公司）「{name}」不一致，待核实"
            + _source_risk_note(fields, "contract_party_b", "合同乙方"),
            "channel": "text",
        }, fields, "contract_party_b")
    if kind == "买卖" and _party_unconfirmed(fields, "contract_party_b"):
        # 合同乙方可能是分公司（以乙方为准）：不能从合同里证实时，不能悄悄写总公司。安装合同走到这里已标待核实
        src += "；抽取到的合同乙方在合同里没核对到，待核实"
    elif party_b:
        src += "；与合同盖章页乙方一致"
    return {"value": name, "src": src, "channel": "text"}


# 括号里的备注（审批表「合同买方名称」有时写成「XX公司（某某项目）」）
_TRAILING_NOTE_RE = re.compile(r"[（(][^（）()]*[）)]$")
# 「某某有限公司某某项目经理部」：公司名（最后一个「公司 / 集团」为止）+ 项目部分（确认单（六）第 3 题）
_PROJECT_DEPT_RE = re.compile(r"项目(?:经理|管理|指挥)?部$")
_PROJECT_OWNER_RE = re.compile(r"^(.+(?:公司|集团))((?:(?!公司|集团).)*项目(?:(?!公司|集团).)*)$")
# 公司名里的企业边界：「集团有限公司」算一处，「分公司」随前面的公司，不另算
_ENTITY_END_RE = re.compile(r"(?<!分)公司|集团(?!有限|股份|公司)")


def _project_dept_owner(name: str, label: str = "合同甲方") -> tuple[str | None, str]:
    """
    名称是项目部时返回 (所属公司, 出处说明)；切不清公司名时所属公司为 None；不是项目部返回 (name, "")。
    项目部 = 以「项目部 / 项目经理部 / 项目管理部 / 项目指挥部」结尾（确认单（六）第 3 题选 A：起诉所属公司，#139）；
    所属公司切到最后一个「公司 / 集团」为止（「集团有限公司」算一处，「某某公司某某分公司」切到分公司）。
    截出的公司名里有两处以上企业边界（如「某某有限公司某某公司总部项目部」，项目名称里也有「公司」）
    时，分不清哪段是所属公司，也算切不清（#144 评审）。切不清时调用方照原名写、标待核实：律师未明确，
    待确认单（十一）第 16 题，答复不同时改这里。说明一律带「请办案律师核实，待核实」。
    label 是名称来源（合同甲方 / 审批表买方名称）。
    """
    if not _PROJECT_DEPT_RE.search(name):
        return name, ""
    m = _PROJECT_OWNER_RE.match(name)
    if not m or len(_ENTITY_END_RE.findall(m.group(1))) != 1:
        return None, f"；{label}「{name}」是项目部，所属公司名称切不清，照原名写，请办案律师核实，待核实"
    return m.group(1), f"；{label}为「{name}」（项目部），按律师规则起诉所属公司，请办案律师核实，待核实"


def defendant_name_field(fields: dict) -> dict | None:
    """
    被告名称：以合同盖章页甲方 / 买方 / 需方 / 发包方（`contract_party_a`）为准（律师反馈：审批表「合同买方名称」
    有时多写了括号备注）。审批表名称去掉末尾括号备注后与甲方相同的，出处注明「括号内为备注」、不标待核实；
    其余不一致标待核实。合同甲方读不到时沿用抽取到的审批表名称（不另标待核实）；出处指向验收报告 / 审批表的
    `contract_party_a` 已由 `extraction.apply_rule_guards` 清空，同样走这条退回路径；其中出处原写合同、合同里却没找到的
    （`PARTY_UNCONFIRMED_NOTE`），被告名称标待核实。
    甲方（或退回的审批表名称）是项目部时起诉所属公司，标待核实（见 `_project_dept_owner`）；`contract_party_a` 原文不改。
    被告是分公司时照写分公司名、不补总公司、不暂停（首份《起诉状规则确认单》第 16 题，见 tests/test_company_lookup.py）。
    """
    node = _node(fields, "defendant_name")
    approval = node.get("approval_value") if node.get("derived") else node.get("value")
    approval_src = node.get("approval_src") if node.get("derived") else node.get("src")
    party_a = _compact(_str_value(fields, "contract_party_a"))
    if not party_a:
        if not approval:
            return None
        owner, note = _project_dept_owner(_compact(str(approval)), "审批表买方名称")
        if _party_unconfirmed(fields, "contract_party_a"):
            note += "（合同甲方抽取到的名称在合同里没找到，暂按审批表买方名称写，待核实）"
        if not note and not node.get("derived"):
            return None  # 保留抽取值
        return {"value": owner or approval, "src": (approval_src or "") + note, "approval_value": approval,
                "approval_src": approval_src}
    src = "按律师规则：以合同盖章页甲方 / 买方名称为准"
    approval_c = _compact(str(approval)) if approval else None
    if approval_c and approval_c != party_a:
        stripped = _TRAILING_NOTE_RE.sub("", approval_c)
        if stripped == party_a:
            src += f"（审批表写作「{approval_c}」，括号内为备注）"
        else:
            src += f"；与审批表「{approval_c}」不一致，待核实"
    owner, note = _project_dept_owner(party_a)
    return _with_cite({
        "value": owner or party_a,
        "src": src + note + _source_risk_note(fields, "contract_party_a", "合同甲方"),
        "channel": "text",
        "approval_value": approval,
        "approval_src": approval_src,
    }, fields, "contract_party_a")


def plaintiff_rep_label_field(fields: dict) -> dict:
    """
    原告第三行标签：分公司写「负责人」，总公司和独立公司写「法定代表人」
    （补充确认单第 7 题、第三轮第 12 题）。原告名称未定时按合同类型判断。
    """
    name = _str_value(fields, "plaintiff_name_final")
    if name:
        is_branch = _is_branch(normalize_name(name))
        src = "原告名称为分公司" if is_branch else "原告名称为公司（非分公司）"
    else:
        is_branch = contract_kind(fields) != "买卖"
        src = "合同类型"
    return {"value": "负责人" if is_branch else "法定代表人", "src": src}


def plaintiff_phone_field(_fields: dict) -> dict:
    return {
        "value": PLAINTIFF_PHONE,
        "src": "按律师规则：原告电话统一",
        "channel": "text",
    }


def _registry_field(attr: str) -> Callable[[dict], dict | None]:
    """
    从原告信息表取原告的某一项，来源注明表的版本日期。表里没有时：抽取模型从材料里读到的值保留（返回 None）；
    此前没有值、或是从表里推出的旧原告的值（律师把原告从甲改成乙，不能写成「乙名称 + 甲信息」），
    留空并写明为什么没有，请律师填写（#422）。
    """

    def derive(fields: dict) -> dict | None:
        name = _str_value(fields, "plaintiff_name_final")
        info = lookup_plaintiff(name)
        value = getattr(info, attr, None) if info else None
        if not value:
            node = _node(fields, f"plaintiff_{attr}")
            if not _is_empty(node) and not node.get("derived"):
                return None
            if not name:
                src = "原告名称未定，查不了《原告信息表》，请律师先填写「原告名称」"
            elif info is None:
                src = f"《原告信息表》里没有查到「{name}」，请律师填写"
            else:
                src = f"《原告信息表》里「{name}」的这一项是空的，请律师填写"
            return {"value": None, "src": src}
        src = f"《原告信息表》{info.version} 版" if info.version else "《原告信息表》"
        return {"value": value, "src": src, "channel": "text"}

    return derive


# 信息表「法定代表人 / 负责人」一栏的写法：
#   只有姓名（不含空白、标点、括号）→ 可加默认职务；
#   「姓名，职务」「姓名、职务」「姓名（职务）」「姓名 常见职务名」→ 已写职务；
#   其余（如「網谷 憲晴」「张三 监事」「张三/董事长」）分不清是带空格的姓名还是职务，
#   保守处理：保留原文、不追加，提醒律师核对（#31 复审）
_NAME_ONLY_RE = re.compile(r"[\w·•]+")
_TITLE_FORMS = (
    re.compile(r"^(.+?)\s*[，,、]\s*(\S.*?)\s*$"),
    re.compile(r"^(.+?)\s*[（(]\s*([^（）()]+?)\s*[)）]\s*$"),
    re.compile(
        r"^(.+?)\s+(\S*(?:董事长|董事|总经理|经理|总裁|负责人|厂长|主任|主席|行长))\s*$"
    ),
)


def _existing_title(person: str) -> str | None:
    """已写职务时返回职务原文；只有姓名返回 None；分不清返回空串。"""
    if _NAME_ONLY_RE.fullmatch(person):
        return None
    for form in _TITLE_FORMS:
        m = form.match(person)
        if m:
            return m.group(2)
    return ""


def plaintiff_rep_field(fields: dict) -> dict | None:
    """
    原告法定代表人 / 负责人：取原告信息表；总公司只有姓名时加默认职务（`PLAINTIFF_HQ_REP_TITLE`，
    「张三，董事长」），分公司和独立公司不写职务（第三轮确认单第 13 题）。
    信息表已写了职务的保留原写法、不再追加；职务按全称与默认职务比较（「副董事长」≠「董事长」），
    不同的标待核实（#31）。分不清是否已写职务的（如「網谷 憲晴」「张三 监事」）保留原文、不追加、
    标待核实（#31 复审）。各种写法的认法见 _TITLE_FORMS 上方注释。
    """
    node = _registry_field("person_in_charge")(fields)
    if node is None or node["value"] is None:
        return node
    name = normalize_name(_str_value(fields, "plaintiff_name_final") or "")
    if name != normalize_name(PLAINTIFF_HQ_NAME) or not PLAINTIFF_HQ_REP_TITLE:
        return node
    person = str(node["value"]).strip()
    title = _existing_title(person)
    if title is None:
        node["value"] = f"{person}，{PLAINTIFF_HQ_REP_TITLE}"
        node["src"] += f"；按律师规则：总公司加职务「{PLAINTIFF_HQ_REP_TITLE}」"
    elif title == "":
        node["src"] += (
            f"；无法判断信息表写法「{person}」是否已含职务，保留原文、未追加"
            f"「{PLAINTIFF_HQ_REP_TITLE}」，待核实"
        )
    elif title != PLAINTIFF_HQ_REP_TITLE:  # 比较完整职务：「副董事长」≠「董事长」
        node["src"] += (
            f"；信息表已写职务「{title}」，与默认「{PLAINTIFF_HQ_REP_TITLE}」不同，"
            "保留原写法，待核实"
        )
    return node


def contract_action_field(fields: dict) -> dict:
    """「约定原告负责__N台电梯」：安装 / 供货。"""
    return {
        "value": "供货" if contract_kind(fields) == "买卖" else "安装",
        "src": "合同类型",
    }


def price_term_field(fields: dict) -> dict:
    """「双方对__、付款方式、违约责任等条款进行了约定」：安装价格 / 产品价格。"""
    value = "产品价格" if contract_kind(fields) == "买卖" else "安装价格"
    return {"value": value, "src": "合同类型"}


# ── 台数 ──────────────────────────────────────────────────────────────────────
def elevator_qty_contract_field(fields: dict) -> dict | None:
    """
    「约定原告负责安装 N 台」：取合同约定台数（补 2）；合同没识别到时退回审批表签约台数、标待核实（律师未明确，待确认单（十一）第 10 题）。
    沿用合同台数的出处（页码、锚点、通道）；通道是 OCR 而出处没写 OCR 时补上「OCR识别，请核实」。
    """
    contract = parse_qty(_str_value(fields, "elevator_qty_by_contract"))
    if contract is not None:
        # 沿用合同台数的出处（页码、命中原文、通道）：扫描合同 OCR 出来的台数必须保留
        # 「OCR识别，请核实」，否则审核页显示正常、起诉状也不标待核实
        base = fields.get("elevator_qty_by_contract")
        node: dict = {"value": contract, "src": "合同约定台数", "channel": "text"}
        if isinstance(base, dict):
            base_src = str(base.get("src") or "")
            if base_src:
                node["src"] = f"合同约定台数（{base_src}）"
            for k in ("page", "anchor", "anchor_literal", "channel", "confidence"):
                if base.get(k) is not None:
                    node[k] = base[k]
            if node["channel"] == "ocr" and not has_ocr_mark(node["src"]):
                node["src"] += "（OCR识别，请核实）"
        return node
    # 合同台数读不到时暂取审批表签约台数、标待核实：律师未明确（待确认单（十一）第 10 题），答复不同时改这里
    approval = parse_qty(_str_value(fields, "elevator_qty_by_approval"))
    if approval is not None:
        absent = _not_taken(fields, "elevator_qty_by_contract", "合同台数")
        return {"value": approval, "src": f"{absent}，暂取审批表签约台数，待核实"}
    return None


def elevator_qty_field(fields: dict) -> dict | None:
    """
    「N 台电梯均于……验收合格」：取验收报告台数（确认单第 3 题）。验收台数怎么数见
    extraction.count_acceptance_units（只看带文字的报告）与 nodes._count_acceptance（文字版、扫描报告一起汇总）。
    没有验收报告台数时清空（宁缺勿造，#168 复审）：抽取模型预填的值多是签约台数，不能证明已验收。
    出处只写为什么留空，不写「待律师确认」「待补充」（#581）：律师在审核页自己填了台数后，来源一栏显示的仍是这一句
    （review_checks.recheck_edited）；填没填看「状态」一栏。审批表 / 合同写了台数时，出处另写明签约台数不能代替，
    分析时由 qty_check 断点请律师确认；三处都没有台数时不问（见 nodes._qty_without_acceptance_pending）。
    律师确认过的值不经过这里（apply_derived_fields 跳过律师修改）。
    合同台数与报告不一致时一律标待核实：差额正好是 VGE 家用电梯（无需验收报告）→ 继续并提醒
    存在家用电梯；其余情况由 qty_check 断点问律师（补充确认单第 2 题）。合同与报告一致、只有审批表
    不同时只在出处注明审批表台数，不标待核实（确认单第 3 题：以验收报告为准）。
    合同台数没读到（约定台数暂取审批表）而审批表与报告不一致时，同样只附审批表台数：不暂停、不核对
    VGE、验收台数不标待核实（nodes._qty_mismatch 要求有合同台数）。律师未明确，待确认单（十一）第 11 题，
    答复不同时改这里、nodes._qty_mismatch 与 validators.check_elevator_qty。
    验收台数来自扫描报告 OCR 计数时沿用 OCR 通道与「请核实」，扫描报告没读全、有报告没认出设备代码或编号、
    或文字版报告数不出台数时沿用「可能不全」，可能多算时沿用「可能偏多」。
    """
    acceptance = parse_qty(_str_value(fields, "elevator_qty_by_acceptance"))
    approval = parse_qty(_str_value(fields, "elevator_qty_by_approval"))
    contract = parse_qty(_str_value(fields, "elevator_qty_by_contract"))
    if acceptance is None:
        if approval is None and contract is None:
            return {"value": None, "src": "未数出验收报告台数"}
        return {"value": None, "src": "未数出验收报告台数，签约台数不能代替验收台数"}
    vge = parse_qty(_str_value(fields, "elevator_qty_vge")) or 0
    src = "按验收报告台数"
    if contract is not None and contract != acceptance:
        if vge and acceptance == contract - vge:
            src += (
                f"；合同 {contract} 台中含 VGE 家用电梯 {vge} 台（无需验收报告），"
                "存在家用电梯，待核实"
            )
        else:
            src += f"；与合同 {contract} 台不一致，待核实"
    elif approval is not None and approval != acceptance:
        # 合同与报告一致（确认单第 3 题），或合同台数没读到（律师未明确，待确认单（十一）第 11 题）：
        # 只附审批表台数，不标待核实
        src += f"（审批表 {approval} 台）"
    node = {"value": acceptance, "src": src, "channel": "text"}
    # 验收台数来自扫描报告 OCR 计数时，沿用 OCR 通道并提示核实（审核页与起诉状都标待核实）
    base = fields.get("elevator_qty_by_acceptance")
    if isinstance(base, dict) and (
        base.get("channel") == "ocr" or has_ocr_mark(base.get("src"))
    ):
        node["channel"] = "ocr"
        node["src"] = f"{src}（{base.get('src') or '扫描验收报告'}；OCR识别，请核实）"
    elif isinstance(base, dict) and re.search("可能不全|可能偏多", str(base.get("src") or "")):
        # 扫描报告没读到、台数只来自文字版报告（#85 评审），文字版报告有的没认出设备代码或编号（#209、#611），
        # 或文字版报告数不出台数、保留了抽取的台数：沿用「可能不全，待核实」；可能多算的沿用「可能偏多，待核实」（#611）
        node["src"] = f"{src}（{base.get('src')}）"
    return node


# 移交 / 交付的接收方是物业：「移交甲方指定的物业单位」「交付给物业公司」。接收方须在同一分句内
# 紧跟动词（不跨逗号），「移交甲方后，由物业负责保养」的接收方是甲方；「不 / 无需移交物业」不算
_HANDOVER_TO_PROPERTY_RE = re.compile(r"(?:移交|交付|交接)(?:给|予|至|于)?[^，,。；;、]{0,8}物业")
# 同一分句里接收方前出现否定 / 禁止（「不得移交物业」「无需交付物业」「严禁移交物业」）不算约定移交物业
_NEGATION_RE = re.compile(r"不|无|未|禁止|严禁|勿|非")


def _handover_to_property(text: str) -> bool:
    for clause in re.split(r"[，,。；;]", text):
        for m in _HANDOVER_TO_PROPERTY_RE.finditer(clause):
            if not _NEGATION_RE.search(clause[: m.start()]):
                return True
    return False


def _unverified_note(fields: dict, key: str, label: str) -> str:
    """
    上游条款有值、出处写了「待核实」（取自审批表引述、另有类型不明的材料、原文未找到等）时带到派生值上（#366）。
    与 `_source_risk_note` 不同，只是扫描识别（OCR）的不带：扫描合同很多，移交句件件标黄会盖过真正要核对的。
    """
    src = str(_node(fields, key).get("src") or "")
    return f"（{label}待核实）" if _str_value(fields, key) and "待核实" in src else ""


def is_arbitration_application(fields: dict) -> bool:
    """文书类型是仲裁申请书（含律师在审核页改的）；留空、认不出时按民事起诉状。模板措辞与下面的称谓共用。"""
    return _str_value(fields, "document_kind") == "仲裁申请书"


def _party_terms(fields: dict) -> tuple[str, str]:
    """系统写出的句子里对方、我方的称谓，与文书模板一致：被告 / 原告，仲裁申请书写被申请人 / 申请人（#412）。"""
    return ("被申请人", "申请人") if is_arbitration_application(fields) else ("被告", "原告")


def handover_text_field(fields: dict) -> dict:
    """
    「案涉电梯___，被告应按合同约定支付至…」：
    合同约定移交给（甲方指定的）物业 / 物业单位的写「已全部移交物业」，否则写「已全部移交被告」（称谓见 _party_terms）
    （确认单（五）第 6 题；移交条款、付款条款都没读到时按移交被告写，标待核实）；合同付款条件提到「结算」
    才加「并办理结算」（补充确认单第 5 题；付款条款没读到时不加，标待核实）。「结算」只看字面，
    不区分是否为本次欠款对应节点的付款条件。
    """
    clause = _str_value(fields, "payment_clause_text") or ""
    handover = _str_value(fields, "handover_clause_text") or ""
    to_property = any(_handover_to_property(t) for t in (handover, clause))
    target = "物业" if to_property else _party_terms(fields)[0]
    read = (handover or clause) and not _empty_with(fields, CONTRACT_UNCLEAR_HINT, "handover_clause_text")
    absent = _not_taken(fields, "handover_clause_text", "移交条款", "未识别到移交条款")
    basis = "合同约定移交物业" if to_property else (
        "合同未约定移交物业" if read else f"{absent}，按移交{target}写，待核实"
    )
    basis += _unverified_note(fields, "handover_clause_text", "移交条款")
    basis += _unverified_note(fields, "payment_clause_text", "付款条款")
    if not clause:
        absent = _not_taken(fields, "payment_clause_text", "付款条款", "未识别到付款条款")
        if CONTRACT_UNCLEAR_HINT in basis and CONTRACT_UNCLEAR_HINT in absent:
            absent = "付款条款也未取"  # 原因前面已写，不重复
        return {
            "value": f"已全部移交{target}",
            "src": f"{basis}；{absent}，是否写「并办理结算」待核实",
        }
    if "结算" in clause:
        return {"value": f"已全部移交{target}并办理结算", "src": f"{basis}；合同付款条件含「结算」"}
    return {"value": f"已全部移交{target}", "src": f"{basis}；合同付款条件未约定结算"}


# 按需 OCR 页数用完仍没读到的字段，出处里带这句（agent/nodes.py 写入）：派生规则据此不下
# 「合同未约定」的结论，起诉状【待补充】后写明原因（#71）
OCR_BUDGET_HINT = "扫描识别页数已达上限"


def _empty_with(fields: dict, mark: str, *keys: str) -> bool:
    """这些字段都没有值，且至少一个的出处带这个标记。"""
    nodes = [_node(fields, k) for k in keys]
    if any(n.get("value") not in (None, "") for n in nodes):
        return False
    return any(mark in str(n.get("src") or "") for n in nodes)


def unread_by_budget(fields: dict, *keys: str) -> bool:
    """这些字段都没有值，且至少一个是因扫描识别页数用完才没读到的（不等于合同没约定）。"""
    return _empty_with(fields, OCR_BUDGET_HINT, *keys)


def unread_by_failure(fields: dict, *keys: str) -> str:
    """这些字段都没有值，且是因识别失败、上传材料取不到才没读到的：返回哪几页没有读到（页数也用完的一并写上）；不是这种情况返回空串。"""
    if any(_node(fields, k).get("value") not in (None, "") for k in keys):
        return ""
    failed = next(filter(None, (page_failures(_node(fields, k).get("src")) for k in keys)), "")
    return f"{failed}（{OCR_BUDGET_HINT}）" if failed and unread_by_budget(fields, *keys) else failed


def _contract_unclear(fields: dict, *keys: str) -> str:
    """这些字段因分不清本案合同而没取时的原因，页数也用完了的一并写上；不是这种情况返回空串。"""
    if not _empty_with(fields, CONTRACT_UNCLEAR_HINT, *keys):
        return ""
    return f"{CONTRACT_UNCLEAR_HINT}（{OCR_BUDGET_HINT}）" if unread_by_budget(fields, *keys) else CONTRACT_UNCLEAR_HINT


def _not_taken(fields: dict, key: str, label: str, unread: str = "") -> str:
    """
    派生字段的出处里，合同字段（key）没有值怎么写：分不清本案合同的写明原因和「未取」，主合同写了但不是本案订单的写「没有采用」，
    其余写 unread（缺省「……未识别」）。
    """
    if _empty_with(fields, MAIN_CONTRACT_HINT, key):
        return f"{label}取自主合同，{MAIN_CONTRACT_HINT}，没有采用"
    why = _contract_unclear(fields, key)
    return f"{why}，{label}未取" if why else unread or f"{label}未识别"


_BREACH_UNREAD_SRC = f"{OCR_BUDGET_HINT}，合同违约条款未读到，不能认定合同未约定，请查看合同材料"

# 审批表等材料只引述了合同条款、没取得合同原文时，条款字段出处里带这句（services/clause_source.py 写入）：同样不下
# 「合同未约定」的结论，起诉状【待补充】后写明原因（#366）
CLAUSE_QUOTED_HINT = "合同条款只取合同原文，引述未采用"

# 材料里有多份合同、按编号认不准本案那一份时，没取的合同字段出处里带这句（services/clause_source.py 写入，#369）：
# 条款可能就在没取的那份里，不下「合同未约定」的结论，起诉状【待补充】后写明原因
CONTRACT_UNCLEAR_HINT = "材料里有多份合同，分不清哪一份是本案合同"
# 「另有类型不明的材料」提醒的开头（clause_source.mark_unknown_materials 追加在出处末尾），读出处里的条款说明时去掉
UNKNOWN_MATERIAL_LEAD = "（另有类型不明的材料"


def _breach_unread(fields: dict) -> dict | None:
    """违约条款没读到（页数用完、识别失败、只有审批表引述，或分不清本案合同）≠ 没约定：不套用 LPR，留给律师；不是这种情况返回 None。"""
    keys = ("breach_interest_rate_text", "breach_clause_text")
    if _breach_contract_unread(fields):
        return {"value": None, "src": _breach_contract_unread(fields)}
    if unread_by_budget(fields, *_unread_breach_keys(fields)):
        return {"value": None, "src": _BREACH_UNREAD_SRC}
    if _empty_with(fields, CLAUSE_QUOTED_HINT, *keys):
        src = f"审批表等材料引述了违约条款，未取得该条款的合同原文（{CLAUSE_QUOTED_HINT}），请查看合同材料"
        return {"value": None, "src": src}
    return None


def _breach_contract_unread(fields: dict) -> str:
    """分不清本案合同而没取违约条款（#369），或合同有页识别失败、没读到违约条款（#406）时的出处说明；都不是返回空串。
    页数用完、只有审批表引述的在 `_breach_unread` 里判断。"""
    keys = ("breach_interest_rate_text", "breach_clause_text")
    if unclear := _contract_unclear(fields, *keys):
        return f"{unclear}，违约条款未取，不能认定合同未约定，请查看本案合同"
    if failed := unread_by_failure(fields, *_unread_breach_keys(fields)):
        got = "抽到的条款没写甲方逾期付款要付什么，" if _str_value(fields, "breach_clause_text") else ""
        return f"{failed}，{got}违约条款未读到，不能认定合同未约定，请查看合同材料"
    return ""


def _unread_breach_keys(fields: dict) -> tuple[str, ...]:
    """
    判断违约条款因页数用完、识别失败没读到时看哪几个字段：抽到的「违约条款」没写甲方逾期付款要付什么
    （`_states_defendant_penalty`，如「甲方逾期付款的，交货期顺延」）时不看它——违约责任那一条还在没读到的页上。
    """
    clause = _str_value(fields, "breach_clause_text")
    if clause and not is_lawyer_confirmed(fields.get("breach_clause_text")) and not _states_defendant_penalty(clause):
        return ("breach_interest_rate_text",)
    return ("breach_interest_rate_text", "breach_clause_text")


def _clause_beside_unread(fields: dict) -> bool:
    """
    合同有页没读到（识别失败、页数用完），抽到的「违约条款」又没写甲方逾期付款要付什么（只说顺延，或是乙方的违约责任）：
    不拿它定叫法、算违约金或引用，按没读到违约条款处理（`_breach_unread`）。
    """
    keys = _unread_breach_keys(fields)
    return len(keys) == 1 and bool(unread_by_failure(fields, *keys) or unread_by_budget(fields, *keys))


# 合同全文读完、仍没有争议解决条款时，写入争议条款出处的标记（`clause_absence.mark_dispute_absent`，validate_node 调用）。
# 只有带这个标记才按「未约定」处理；出处为空不能证明合同读完了（#176 评审）
DISPUTE_ABSENT_NOTE = "合同已全文读完，未见争议解决条款"

# 违约条款原文里的具体计付标准（#175 评审第四轮）：分数（「万分之三」「十分之一」「百分之十」）、百分比
# （「5%」「0.5‰」），或按期计付的金额（「每日支付100元」「每逾期一日壹佰元」「逐日支付100元」「每季度支付1000元」）。
# 只出现「利率」二字、欠款本金「100万元」、条款号、天数都不算
_CN_NUM = "零一二两三四五六七八九十百千点壹贰叁肆伍陆柒捌玖拾佰仟"
_CLAUSE_STANDARD_RE = re.compile(
    rf"[万千百十]分之[{_CN_NUM}\d.]+"
    r"|\d+(?:\.\d+)?\s*[%％‰]"
    r"|(?:每日|每天|每逾期一?[日天]|按日|逐[日天]|每周|每月|每星期|每礼拜|每季度?|每旬)"
    rf"[^。；;]{{0,12}}?(?:\d+(?:\.\d+)?|[{_CN_NUM}万]+)\s*元"
)

# 长扫描合同按目录把条款部分（合同书 / 专用条件 / 通用条件等）都读完了、仍没有甲方逾期付款违约条款，只是技术
# 规范等其余页没读完（agent/nodes.py 写入违约字段出处）：按合同未约定处理（逾期付款利息 + LPR），标待核实
# （开发口径，律师未明确，用户选定 2026-11-16，待律师确认；docs/agents/complaint-rules.md「逾期利息」）。
# 没有目录可依的长合同仍按 OCR_BUDGET_HINT 留给律师
TOC_CLAUSES_READ_NOTE = "按合同目录已读完条款部分（合同书 / 专用条件 / 通用条件等）"


def _breach_toc_note(fields: dict) -> str:
    """违约条款按目录读完条款部分仍没读到时，派生值出处里带的待核实说明；不是这种情况返回空串。"""
    src = str(_node(fields, "breach_interest_rate_text").get("src") or "")
    if TOC_CLAUSES_READ_NOTE not in src or any(
        _str_value(fields, k) for k in ("breach_interest_rate_text", "breach_clause_text")
    ):
        return ""
    return f"（{TOC_CLAUSES_READ_NOTE}，未见甲方逾期付款违约条款；合同其余页未全部识别，待核实）"


# ── 逾期利息 / 违约金 ─────────────────────────────────────────────────────────
# 合同按「同期（同档次）贷款利率」「贷款市场报价利率 / LPR」计付（确认单（七）第 1 题选 A）：
# 不论条款叫违约金还是利息，诉请写「逾期付款利息」、利率统一写一年期 LPR、不引用违约条款。
# 有上浮 / 倍数 / 另加比率的不能直接套 LPR（「按同期贷款利率的1.5倍」），交律师填写
_LOAN_RATE_RE = re.compile(r"贷款(?:基[准础]|市场报价)?利率|贷款市场报价|LPR|同期同档次贷款|同期贷款")
_LOAN_RATE_ADJUST_RE = re.compile(
    r"倍|[上下]浮|上调|加收|加计|加成|[%％‰]|万分之|千分之|百分之|(?:百分|基本?|个|加)点|[BbＢ][PpＰ]"
    # 没有百分号的只看利率后面几个字：「利率加三成」「利率的一半」「LPR+50」；前面的「逾期支付一半货款的」不算
    rf"|(?:利率|LPR)[^。；;]{{0,6}}(?:[{_CN_NUM}\d][成折分]|[一减]半|翻.?番|[+＋]\d)"
)
LOAN_RATE_PLAIN = "plain"
LOAN_RATE_ADJUSTED = "adjusted"


# 上限说法（「最高不超过合同总价10%」「违约金总额以拖延金额的2%为限」「封顶」）先去掉，再找加成：
# 这些百分比限定的是违约金总额，不是贷款利率本身的加成。不靠标点切分（「按同期贷款利率，
# 上浮30%」是同一个计算标准，#169 复审）。「金额不超过10,000元的按……1.5倍」是分档条件，不是上限：后面紧跟着
# 「的 / 部分 + 按 / 以」，或「元」后面不是标点、括号就停，倍数留着。「以贷款利率的1.5倍支付……为限」也不当上限
_CAP_PHRASE_RE = re.compile(
    r"(?:最高|最多|总额|累计)?(?:不得?超过|不应超过|不高于|最高为|最多为|上限为?|封顶)"
    rf"(?:(?!(?:的|部分)[按以]|元(?!整?(?:[，。；;,）)】（(]|$)))[^，。；;,）)】]|{_THOUSANDS_COMMA_RE.pattern})*"
    rf"|以(?:(?!{_LOAN_RATE_RE.pattern})[^以，。；;,）)】](?:{_THOUSANDS_COMMA_RE.pattern})?){{0,30}}?为限"
)


def _loan_rate_hits(fields: dict) -> tuple[str | None, list[str]]:
    """
    抽出的利率原文与条款原文都看（摘录可能省掉了「的1.5倍」，#169 评审）：提到贷款利率时，
    去掉上限说法后两处任一处还有上浮 / 倍数 / 比率 → LOAN_RATE_ADJUSTED（判断不了一律交律师，
    不自动套 LPR）；都没有 → LOAN_RATE_PLAIN；没提到贷款利率，或律师把违约利率改成了别的标准 → None。
    同时返回提到贷款利率的字段出处（文件 + 位置）。
    """
    texts = {
        key: re.sub(r"\s+", "", _str_value(fields, key) or "")
        for key in ("breach_interest_rate_text", "breach_clause_text")
    }
    mentioned = [key for key, text in texts.items() if _LOAN_RATE_RE.search(text)]
    if not mentioned:
        return None, []
    # 律师把违约利率改成别的标准：以律师填的为准。填的仍是贷款利率，或只填了加成（「1.5倍」）时，照样看条款
    rate_key = "breach_interest_rate_text"
    edited = texts[rate_key] and rate_key not in mentioned and is_lawyer_confirmed(fields.get(rate_key))
    if edited and not re.search("[倍浮]", texts[rate_key]):
        return None, []
    srcs: list[str] = []
    for key in mentioned:
        src = str(_node(fields, key).get("src") or "").strip()
        if src and src not in srcs:
            srcs.append(src)
    adjusted = any(_LOAN_RATE_ADJUST_RE.search(_CAP_PHRASE_RE.sub("", text)) for text in texts.values())
    return (LOAN_RATE_ADJUSTED if adjusted else LOAN_RATE_PLAIN), srcs


def loan_rate_reference(fields: dict) -> str | None:
    """
    甲方逾期付款条款按贷款利率计付时返回 LOAN_RATE_PLAIN（直接按贷款利率）或
    LOAN_RATE_ADJUSTED（另有上浮 / 倍数 / 比率）；没有提到贷款利率，或律师把违约利率改成了别的标准，返回 None。
    确认单（七）第 1 题选 A：PLAIN 写逾期付款利息、按一年期 LPR；ADJUSTED 交律师填写。
    """
    fields = _usable_breach(fields)
    return None if _clause_beside_unread(fields) else _loan_rate_hits(fields)[0]


def _loan_adjust_unsure(fields: dict) -> bool:
    """算作加成、但抽出的利率没有同时写着贷款利率和加成：条款里的比率也可能是甲方自己的费率或乙方违约的标准（#457）。"""
    rate_only = {"breach_interest_rate_text": fields.get("breach_interest_rate_text")}
    return loan_rate_reference(fields) == LOAN_RATE_ADJUSTED != loan_rate_reference(rate_only)


def _loan_rate_src(fields: dict) -> str:
    """规则说明 + 实际采用的条款出处（出处可追溯）。"""
    srcs = _loan_rate_hits(fields)[1]
    src = f"{_LOAN_RATE_SRC}（依据：{'；'.join(srcs)}）" if srcs else _LOAN_RATE_SRC
    return _not_penalty_src(fields, _rate_term(fields), src) or src


def _breach_is_penalty(fields: dict, term: RateTerm | None = None) -> bool:
    """
    合同的甲方逾期付款条款写的是「违约金」（而非利息）。直接按贷款利率计的「违约金」实质是利息，
    按逾期付款利息处理（确认单（七）第 1 题）。
    按合同对计付标准本身的叫法（确认单（八）第 4 题）：同一条里「按每日万分之三支付逾期付款利息，逾期超过
    90 日另付合同总价 10% 的违约金」，费率那部分合同叫「利息」，写逾期付款利息（#183 评审），见 _rate_term。
    """
    if loan_rate_reference(fields) == LOAN_RATE_PLAIN or _clause_beside_unread(fields):
        return False
    return (term or _rate_term(fields)).is_penalty


TermName = Literal["违约金", "利息"]
Ambiguous = Literal["判断不了"]
_AMBIGUOUS: Ambiguous = get_args(Ambiguous)[0]
_TERM_NAME_RE = re.compile(r"违约金|利息")
# 叫法作主语 / 宾语：「违约金按……」「违约金为……」「支付违约金」「承担……违约金」；「按……的利息计算」只是描述计算方式
_TERM_ROLE_RE = re.compile(
    r"(违约金|利息)(?:按|为|以|应|由)|(?:支付|偿付|承担|计付|赔付|给付)"
    rf"(?:[^，,；;。](?:{_THOUSANDS_COMMA_RE.pattern})?){{0,12}}?(违约金|利息)"
)
_TERM_PAIR_RE = re.compile(r"(?:违约金|利息)(?:及|和|与|、|或|以及)(?:违约金|利息)")
_RATE_CORE_RE = re.compile(r"(?:万分之|千分之|百分之)[零〇一二两三四五六七八九十点.．\d]+|\d+(?:\.\d+)?\s*[%％‰]")


@dataclass(frozen=True)
class _RatePart:
    sentence: str  # 费率所在句（；。隔开）
    part: str  # 费率所在分句（，隔开）


@dataclass(frozen=True)
class RateTerm:
    """违约条款给计付费率起的叫法（确认单（八）第 4 题）。"""

    ambiguous: bool  # 两种叫法都有、系统判断不了（叫法标待核实）
    is_penalty: bool  # 诉请写「违约金」：有叫法按叫法；没有或判断不了时看整条有没有「违约金」
    rate_parts: tuple[_RatePart, ...]  # 定位到的费率分句


def _name_in(text: str) -> TermName | Ambiguous | None:
    """一段文字里计付标准的叫法：只有一种叫法就是它；两种都有时看哪个作主语 / 宾语，分不出返回「判断不了」；都没有返回 None。"""
    kinds = {m.group(0) for m in _TERM_NAME_RE.finditer(text)}
    if len(kinds) < 2:
        return next(iter(kinds), None)
    if _TERM_PAIR_RE.search(text):
        return _AMBIGUOUS  # 「违约金及利息按……」：两种叫法并列，分不出
    roles = {g for m in _TERM_ROLE_RE.finditer(text) for g in m.groups() if g}
    return roles.pop() if len(roles) == 1 else _AMBIGUOUS


def _rate_parts(clause: str, rate: str) -> list[_RatePart]:
    """
    费率所在分句：先用抽出的费率（「万分之三」「1%」）在原文里定位；没抽出或原文里找不到时，
    取既有费率又有计算周期的分句，没有再取所在句有计算周期的费率分句。
    句按分号 / 句号切、分句按逗号切（确认单（八）第 4 题按计付费率那部分的叫法；#183 第二、三轮评审）。
    """
    parts = [
        _RatePart(sentence, m.group(0))
        for sentence in re.split(r"[；;。]", clause)
        for m in _PART_RE.finditer(sentence)
    ]
    core = _RATE_CORE_RE.search(rate)
    tiers = [
        [p for p in parts if core and core.group(0) in p.part],
        [p for p in parts if RATE_MARK_RE.search(p.part) and _PERIOD_RE.search(p.part)],
        [p for p in parts if RATE_MARK_RE.search(p.part) and _PERIOD_RE.search(p.sentence)],
    ]
    return next((t for t in tiers if t), [])


def _rate_term(fields: dict) -> RateTerm:
    """
    叫法先看抽出的利率字段本身；再看费率所在分句，分句里没有叫法看所在句；几处费率叫法对不上、或同一处
    两种叫法分不出主次时判断不了：按整条（有违约金写违约金），叫法另标待核实（确认单（八）第 4 题；#183 评审）。
    费率定位到几处的，去掉说乙方违约的句子里的那几处；都在这样的句子里就一处不去（#443）。
    """
    rate = _str_value(fields, "breach_interest_rate_text") or ""
    clause = _str_value(fields, "breach_clause_text") or ""
    # own：去掉说乙方违约的句子（按分号、句号切，写完违约金 / 利息的逗号处也切）后剩下的
    pieces = re.findall(r"(?s).*?(?:(?:违约金|利息)[^，,；;。]*[，,]|[；;。]|$)", clause)
    own = "".join(
        p for p in pieces
        if not (m := _PLAINTIFF_BREACH_RE.search(p))
        or _RIGHT_HOLDER_RE.search(m.group())  # 乙方是权利人：「乙方有权按逾期天数……收取」；只看到「逾期」为止，后面的「甲方有权」不算
        # 前面说的是甲方，或乙方是收款方：「甲方逾期付款导致乙方延误工期的」「应付乙方款项逾期的」
        or re.search(rf"{_DEFENDANT_SIDE}|[{_PAYEE_MARKS}付欠]$", p[: m.start()])
        or _LATE_PAYMENT_RE.search(p)  # 「逾期付款，经乙方催告后未按期付清的」
    )
    hits = _rate_parts(clause, rate)
    hits = tuple([h for h in hits if h.part in own] or hits)
    for name in get_args(TermName):
        if name in rate:
            return RateTerm(False, name == "违约金", hits)
    names = set()
    for hit in hits:
        name = _name_in(hit.part) or _name_in(hit.sentence)
        if name:
            names.add(name)
    # 律师改过的费率在条款里找不到、条款又写有利息的，也判断不了：上面取到的是别处费率的叫法，取值不变、标待核实
    core = _RATE_CORE_RE.search(rate)
    found = core and core.group(0) in clause
    unsure = "利息" in clause and is_lawyer_confirmed(fields.get("breach_interest_rate_text")) and not found
    if len(names) == 1 and _AMBIGUOUS not in names:
        return RateTerm(unsure, names.pop() == "违约金", hits)
    return RateTerm(unsure or bool(names), "违约金" in clause + rate, hits)


_TERM_AMBIGUOUS_NOTE = "；违约条款里违约金、利息两种叫法都有，系统判断不了计付费率用的是哪个，请按条款原文核对叫法，待核实"
# 不是另约定一项违约金：否定（「乙方不再另行主张违约金」）、同位（「……利息作为违约金」「利息（即违约金）」）
_NOT_EXTRA_PENALTY_RE = re.compile(r"不再|不另|不适用|无需|免除|不承担|不予|作为违约金|即违约金|视为违约金")
_PARTY_RE = re.compile(f"({_PLAINTIFF_SIDE})|({_DEFENDANT_SIDE})")
# 与下文付款节点用的 _PAY_VERB_RE 不同名：同名模块级变量会被后一个定义覆盖（#183 评审）
_PENALTY_PAY_VERB_RE = re.compile(r"支付|承担|赔偿|赔付|偿付|给付|缴纳")
# 一方后面跟着这些词是权利人（「乙方有权另行收取」「乙方可要求其支付」），不是支付方
_RIGHT_HOLDER_RE = re.compile(r"有权|可以?|要求|主张|收取")
# 「乙方逾期交货的，……」：条件分句说的是乙方违约，后面的违约金不是甲方的
_CONDITION_RE = re.compile(r"的$")
_PAYEE_MARKS = "向给予对"  # 「向乙方支付」「给乙方」：后面的一方是收款方


def _penalty_payer(sentence: str, part_start: int, part: str) -> Literal["plaintiff", "defendant"] | None:
    """
    违约金由哪一方（原告侧 / 被告侧称谓，见 _PLAINTIFF_SIDE / _DEFENDANT_SIDE）支付：
    分句前面最近的条件分句只提到原告侧的（「乙方逾期交货的」）→ 原告侧；「拖欠乙方货款的」也算：与「拖欠乙方工人工资的」
    分不清，宁可不提示。否则取付款动词（支付 / 承担 / 赔偿……）之前、同一句里最近的一方，跳过「向 / 给 / 予 / 对」后面的
    收款方——「乙方有权要求甲方支付」→ 被告侧，「甲方另应向乙方支付」→ 被告侧；这一方后面跟着「有权 / 可 / 要求 / 主张 /
    收取」的是权利人，判断不了。找不到返回 None。
    """
    for cond in reversed(_PART_RE.findall(sentence[:part_start])):
        if _CONDITION_RE.search(cond):
            if re.search(_PLAINTIFF_SIDE, cond) and not re.search(_DEFENDANT_SIDE, cond):
                return "plaintiff"
            break
    verb = _PENALTY_PAY_VERB_RE.search(part)
    end = part_start + (verb.start() if verb else len(part))
    for m in reversed(list(_PARTY_RE.finditer(sentence, 0, end))):
        if m.start() > 0 and sentence[m.start() - 1] in _PAYEE_MARKS:
            continue
        if _RIGHT_HOLDER_RE.search(sentence[m.end() : end]):
            return None
        return "plaintiff" if m.group(1) else "defendant"
    return None


def _extra_penalty_note(fields: dict, term: RateTerm) -> str:
    """
    叫法按利息写、条款另约定了违约金（「逾期超过90日的，另应按合同总价的5%支付违约金」）：系统不把这项写进诉请，
    出处如实说明、标待核实，由律师决定是否主张（#183 评审：不能说「未约定违约金」）。
    看整条违约条款里费率分句以外、写着违约金的分句：甲方（被告侧）支付的 →「合同另约定了违约金」；分不出谁支付 →
    中性说明；乙方（原告侧）承担的、否定或同位写法不算；按贷款利率计付的，只提示写了金额的。没有返回空串
    （调用方仍不得写「未约定违约金」，见 _not_penalty_src）。
    """
    clause = _str_value(fields, "breach_clause_text") or ""
    rate_parts = {hit.part for hit in term.rate_parts}
    unknown = ""
    for sentence in re.split(r"[；;。]", clause):
        for m in _PART_RE.finditer(sentence):
            part = m.group(0)
            if "违约金" not in part or part in rate_parts or _NOT_EXTRA_PENALTY_RE.search(part):
                continue
            # 「按同期贷款利率支付违约金」就是要写的利息，上限也不是另约定：另写了金额的才提示
            if loan_rate_reference(fields) == LOAN_RATE_PLAIN and not re.search(_LIMIT_NUM, _CAP_PHRASE_RE.sub("", part)):
                continue
            payer = _penalty_payer(sentence, m.start(), part)
            if payer == "defendant":
                return f"合同另约定了违约金（「{part.strip()}」），系统未写入诉请，请律师决定是否主张，待核实"
            if payer is None and not unknown:
                unknown = f"条款里另有违约金的写法（「{part.strip()}」），请律师核对是否另行主张，待核实"
    return unknown


def _not_penalty_src(fields: dict, term: RateTerm, lead: str) -> str:
    """
    叫法写利息时的出处：违约条款里写着「违约金」的，不论系统认不认得出另约定，都不写「未约定违约金」（与原文不符，
    #183 评审），写 lead，有另约定 / 中性说明时接在后面；条款里没有「违约金」返回空串，由调用方写「未约定」。
    """
    if "违约金" not in (_str_value(fields, "breach_clause_text") or ""):
        return ""
    extra = _extra_penalty_note(fields, term)
    return f"{lead}；{extra}" if extra else lead


_LOAN_RATE_SRC = "合同约定按同期贷款利率计付，按律师规则（确认单（七）第 1 题）写逾期付款利息、按一年期 LPR 计算"


def _noting_plaintiff_only(derive: Callable[[dict], dict | None]) -> Callable[[dict], dict | None]:
    """
    按违约条款派生的字段统一经这里取条款（`_usable_breach`）：抽到的条款只写了乙方违约责任的，不论 derive 走到哪个分支，出处都写明
    原因、标待核实，带所依据的文件页码（照用别处费率的写费率的，其余写条款的）。
    """

    @functools.wraps(derive)
    def run(fields: dict) -> dict | None:
        fields = _usable_breach(fields)
        result = derive(fields)
        if result is None or not _clause_dropped(fields):
            return result
        kept_rate = bool(_str_value(fields, "breach_interest_rate_text"))
        result = {**result, "src": f"{result['src']}（{_OTHER_RATE_NOTE if kept_rate else _PLAINTIFF_ONLY_NOTE}）"}
        if CITE_FIELD in result:
            return result
        return _with_cite(result, fields, "breach_interest_rate_text" if kept_rate else "breach_clause_text")

    return run


@_noting_plaintiff_only
def interest_term_field(fields: dict) -> dict:
    """
    诉请第 2 项与事实理由的措辞：合同违约条款约定的是「违约金」就写违约金，
    否则写「逾期付款利息」（第三轮确认单第 4 题，安装 / 买卖合同一样）。
    """
    term = _rate_term(fields)
    if _breach_is_penalty(fields, term):
        notes = _TERM_AMBIGUOUS_NOTE if term.ambiguous else ""
        if _loan_adjust_unsure(fields):
            notes += (
                "；若甲方是直接按贷款利率计付、条款里的上浮 / 下浮 / 倍数 / 比率不是它的加成，应写逾期付款利息，请律师核对，待核实"
            )
        return {"value": "违约金", "src": f"合同甲方逾期付款条款约定为违约金{notes}"}
    if loan_rate_reference(fields) == LOAN_RATE_PLAIN:
        return {"value": "逾期付款利息", "src": _loan_rate_src(fields)}
    if unread := _breach_unread(fields):
        return unread
    named = "合同甲方逾期付款条款计付费率的叫法为利息（确认单（八）第 4 题）"
    src = _not_penalty_src(fields, term, named)
    rate = _str_value(fields, "breach_interest_rate_text")
    if rate and _clause_dropped(fields):
        # 费率不是乙方那一条的、照用：不能说合同未约定
        src = named if "利息" in rate else "采用的费率没写叫法，请律师核对是违约金还是利息"
    return {"value": "逾期付款利息", "src": src or f"合同未约定甲方逾期付款违约金{_breach_toc_note(fields)}"}


@_noting_plaintiff_only
def breach_clause_sentence_field(fields: dict) -> dict:
    """
    约定违约金时在违约段落前引用违约条款：「依据合同第11.4条约定，……。」（第三轮第 4 题）；
    原文的甲方 / 乙方换成文书里的称谓（确认单（五）第 13 题，见 _party_terms）。
    没有违约金约定时为空串：模板中这一句整句不出现，不算待补充。
    """
    if loan_rate_reference(fields) == LOAN_RATE_PLAIN:
        return {"value": "", "src": f"不引用违约条款：{_loan_rate_src(fields)}"}
    term = _rate_term(fields)
    if not _breach_is_penalty(fields, term):
        src = _not_penalty_src(fields, term, "计付费率按条款叫法写逾期付款利息，不引用违约条款")
        unread = (_breach_unread(fields) or {}).get("src")
        if _clause_dropped(fields) and _str_value(fields, "breach_interest_rate_text"):
            src = "采用的费率没写明是违约金，不引用违约条款"  # 与叫法的出处一致，不说合同未约定
        return {"value": "", "src": unread or src or "合同未约定违约金，不引用违约条款"}
    location = finest_clause_no(_str_value(fields, "breach_interest_clause_location")) or _MISSING
    clause = _str_value(fields, "breach_clause_text")
    raw = clause.rstrip("。；;，, ") if clause and _has_words(clause) else _MISSING
    text, dropped = strip_repeated_clause_no(raw, location)
    defendant, plaintiff = _party_terms(fields)
    src = f"按律师规则：合同约定违约金，引用违约条款原文（甲方 / 乙方换成{defendant} / {plaintiff}），待核实"
    if dropped:
        # 引用的原文与条款原文不完全一致：出处写明去掉了什么（归一化与原文区分开）
        src += f"（原文开头「{dropped}」与引用条款号重复，未重复写）"
    parts = (("「违约利率条款位置」", location), ("「违约条款原文」", raw))
    lacking = "、".join(label for label, part in parts if part == _MISSING)
    if lacking:
        got = "采用" if _clause_dropped(fields) else "取到"
        src += f"；{lacking}没有{got}，请律师填写"
    return {
        "value": f"依据合同{location}约定，{text.replace('甲方', defendant).replace('乙方', plaintiff)}。",
        "src": src,
        "channel": "text",
    }


# 能按时间持续计算的标准：既有比率（万分之 / ‰ / % 等）或金额，又有计算周期，而且两者在同一分句（见 _tied_periods）
# （「日万分之五」「年利率6%」「每日按……0.05%」「每逾期一日」「按日」「每延误一（1）周」）。
# 只表示触发期限的「逾期超过30日」不算周期；写明「一次性」的一律不算（#30 复审）
_RATE_RE = re.compile(r"万分之|千分之|百分之|‰|%|％|厘")
# 计算周期：「每日」「每逾期一日」「每逾期1天」「每个月」「按日」「日万分之五」「年利率」，
# 以及后缀写法「100元/日」「0.05%/天」「100元每日」。按周计的与按日 / 月 / 年计的一样算按期计付
# （确认单（七）第 2 题选 C：「每延误一（1）周……延误部分合同金额的万分之二」仍按合同费率写），
# 合同常把数字括注在中文数字后（「一（1）周」）
# 「周期」「周年」「周转」「周末」不是按周计；「周五」「星期五」是星期几（「按周五对账」「每周五对账」），
# 但「每周五百元」的「五百」是金额，仍算按周
_WEEKDAY_AHEAD = r"[一二三四五六日天](?![十百千万元])"
# 按周计的单位（与周期迹象 _PERIOD_HINT_RE 共用）；「礼拜」同「星期」，「礼拜五 / 礼拜天」是星期几（#319）
_WEEK_UNIT = rf"周(?!期|年|转|末|{_WEEKDAY_AHEAD})|(?:星期|礼拜)(?!{_WEEKDAY_AHEAD})"
# 「日期」「年度」「月度」「月份」也不是计算周期（「按日期付款」「按年度结算」「按月度结算」「按月份结算」，#293）。
# 季度、旬也是计算单位（「每逾期一个季度」「每逾期一旬」，#319）；「季节」不是，「上旬 / 中旬 / 下旬」是一个月里的时段
_PERIOD_UNIT = rf"(?:日(?!期)|天|月(?![度份])|年(?!度)|季(?!节)度?|(?<![上中下])旬|{_WEEK_UNIT})"
# 「每」后面可接的动词、宾语与任意数量（#293）：「每逾期两周」「每逾期十日」「每满一周」「每拖欠一周」「每超过30日」
# 「每逾期满一个月」「每逾期十五（15）日」「每逾期一个工作日」；动词后常带宾语，动词与宾语可交替出现
# （「每逾期付款一周」「每迟延支付一个月」「每超过付款期限一个月」「每逾期支付工程款一日」「每拖欠款项一周」，PR #316 评审）
_DELAY_WORDS = r"逾期|延误|延期|迟延|延迟|拖延|拖欠"
_DELAY_VERB = rf"(?:{_DELAY_WORDS}|满|超过)"
_DELAY_OBJ = r"(?:付款|支付|付清|给付|交付|还款|缴纳|款项|货款|工程款|价款|进度款|尾款|质保金|期限)"
_PER_PREFIX = rf"每(?:{_DELAY_VERB}|{_DELAY_OBJ}){{0,4}}"
_PERIOD_QTY = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千壹贰叁肆伍陆柒捌玖拾佰仟半]+)"
# 数字括注（「一（1）」「1（壹）」「2（贰）」「一【1】」）：括注里的写法与数量相同
_QTY_NOTE = rf"(?:[（(【\[]{_PERIOD_QTY}[)）】\]])"
_PER_UNIT = rf"(?:{_PERIOD_QTY}{_QTY_NOTE}?)?个?(?:自然|日历|工作)?"


def _accrual_forms(unit: str) -> str:
    """
    不带「每」的按期写法（#317、#319），unit 是计算单位的正则：「逐日计付」「逐月」，「按逾期天数」「按实际逾期周数」
    「乘以逾期周数」「×逾期天数」「逾期天数×」，「以日为单位计算」「以月为周期」「以一个月为计算周期」，「一月一计」。
    只用于认计算周期（_PERIOD_RE），不用于按日计的固定金额（_DAILY_RE）：「以日为单位计算付款期限」「逐日对账后支付
    违约金5000元」这类写法里的单位未必管着金额，按日累计会把一次性 5000 元算成每日 5000 元（PR #321 评审）。
    """
    count = rf"(?:实际)?(?:{_DELAY_WORDS})?(?:付款|支付)?的?{unit}数"
    return (
        rf"逐{unit}"
        rf"|(?:按|乘以?|[×xX*＊]){count}|(?:{_DELAY_WORDS})(?:付款|支付)?的?{unit}数\s*[×xX*＊乘]"
        rf"|以(?:[一1]个?)?{unit}为(?:一个)?(?:计算|计息|计费)?(?:单位|周期)"
        rf"|[一1]个?{unit}[一1]计"
    )


# 比率后写「/ 单位」：「万分之五/日」「千分之一/天」「百分之一/日」（#318），「0.05%/天」「0.5‰/天」「0.1%/d」（#319）
_RATE_SLASH = rf"(?:[元%％‰]|分之[{_CN_NUM}\d.]+)\s*[/／]\s*"
_PLAIN_PERIOD = (
    rf"按{_PERIOD_UNIT}|[日月年周](?:利率|息|万分之|千分之|百分之)"
    rf"|{_RATE_SLASH}(?:{_PERIOD_UNIT}|[dD](?![a-zA-Z]))|元\s*每\s*{_PERIOD_UNIT}"
)
_PERIOD_RE = re.compile(rf"{_PER_PREFIX}{_PER_UNIT}{_PERIOD_UNIT}|{_accrual_forms(_PERIOD_UNIT)}|{_PLAIN_PERIOD}")
# 不算不带「每」的新写法（_accrual_forms）的计算周期：只有这些新写法与费率对上时，周期未必管着费率（「应逐日对账后
# 一次性支付合同总价5%的违约金」「……，以日为单位计算付款期限」），见 _penalty_period（PR #321 评审）
_BASIC_PERIOD_RE = re.compile(rf"{_PER_PREFIX}{_PER_UNIT}{_PERIOD_UNIT}|{_PLAIN_PERIOD}")
# 「每……日 / 周 / 月 / 年」的周期迹象（#293 期望 2）：「每」与单位之间任意几个汉字，可夹顿号、括号、引号
# （「每逾期、迟延付款一日」「每逾期（迟延）付款一日」「每逾期付款“一”日」），不跨逗号、句号和数字，再接数量与单位；
# 上面认不出的写法（「每迟付一日」「每延后支付款项一个星期」「每年度」）都算。开发口径（宁缺勿造）：只要条款里出现
# 「每 + 单位」字样就交律师，「每月25日前付款」「每月对账」这类与违约金无关的也会命中、留【待补充】。不算的只有：
# 星期几、「周期 / 周末」等（同 _PERIOD_UNIT）、「日期」，「每次」（按次），「……之日」（起算点），「日内 / 日前」（期限）。
# 只用来判断「条款看起来按期计算、系统却认不出」，不用来认周期
# 不带「每」的同类迹象也交律师（#317、#319 期望 2）：「逐期 / 逐年度」，「按逾期时间 / 期间」「按迟付天数」「乘以逾期月份数」，
# 「以30日为周期」「以工作日为单位」，「一期一计」「两日一计」「半个月一计」（「一并统一计算」不算）；比率后接「/」的，
# 除「/次」（按次）外一律交律师（「/期」「/day」这类认不出的单位）
# 按笔触发的期限也不算迹象（_PER_ITEM_TRIGGER，PR #304）：「每笔款项逾期超过30日的」「每逾期一期款项逾30日的」
# 「每拖欠一期进度款满30日的」说的是每笔款项逾期多久才触发违约金，不是计算周期，仍按一次性违约金处理（按笔计算
# 几次见 #306）；后面没有「超过 / 满 / 达 / 逾」门槛的（「每逾期一期付款一日」「每逾期一期付款逾一日」）仍算迹象
_PER_ITEM_TRIGGER = (
    rf"(?:{_DELAY_WORDS}|未付|未支付|有)?(?:[一1]|任何一|任一)?个?[笔次期批项台宗]"
    r"[^，,；;。]{0,8}?(?:超过|满|达到?|逾(?!期|[一1][日天]))"
)
_PERIOD_HINT_RE = re.compile(
    rf"每(?!次)(?!{_PER_ITEM_TRIGGER})[\u4e00-\u9fff、（）()【】\[\]“”‘’]{{0,16}}?{_PER_UNIT}"
    rf"(?:(?<!之)日(?!期)|天|[月年旬]|季(?!节)|{_WEEK_UNIT})(?![内前])"
    rf"|逐(?:[日天周月年季旬期]|星期|礼拜)"
    rf"|(?:按|乘以?|[×xX*＊])(?:实际)?(?:{_DELAY_WORDS}|迟付|延付|欠付)[\u4e00-\u9fff]{{0,4}}?(?:时间|期间|时长|数(?!额|量|目))"
    rf"|以(?:{_PERIOD_QTY}个?)?(?:自然|日历|工作)?(?:[日天周月年季旬期]|星期|礼拜)[\u4e00-\u9fff]{{0,2}}?为"
    rf"(?:一个)?(?:计算|计息|计费)?(?:单位|周期)"
    rf"|{_PERIOD_QTY}个?(?:自然|日历|工作)?(?:[日天周月年旬期]|季度?|星期|礼拜)[一1]计"
    rf"|(?:[%％‰]|分之[{_CN_NUM}\d.]+)\s*[/／](?!\s*次)"
)
# 分句写的是违约金 / 利息怎么算（「违约金按日计算」「逾期付款按月计息」），可以领起相邻分句里的费率；
# 「每 + 动词」的周期（「每满一周」，宾语在前的「每付款满一周」也算）同样可以。至少要有一个动词：
# 没有动词的「每日对账」「每付款一日」不算领起
_PERIOD_LEAD_RE = re.compile(rf"{_DELAY_WORDS}|违约|利息|滞纳|罚息|计(?!量|价|划)")
_PER_DELAY_RE = re.compile(rf"每{_DELAY_OBJ}*{_DELAY_VERB}")
# 没和费率 / 金额对上的不带「每」的周期，默认交律师（宁缺勿造，PR #316 第 2 轮评审）；只有严格的结算 / 付款安排写法
# 豁免、仍按一次性处理：「按 + 单位」紧接结算 / 对账 / 计量 / 计价 / 开票 / 付款 /（向某方）支付·拨付·给付（进度 / 工程 /
# 货 / 安装 / 合同）款（「双方按月结算」「甲方按月向乙方支付进度款」「按月计量」「按月开票」），同一分句里没有写违约怎么算或
# 算到什么时候的字样（_NOT_SETTLEMENT_RE：「按日累加至付款之日」「按月收取至结算完成」「按日结算至付清为止」都交律师），
# 不紧挨在费率 / 金额分句之前（「按月结算，违约金为欠款的1%」交律师），并且写在违约内容之前：条款里它前面（含前面各句）
# 没有违约字样、费率或金额（「……违约金，按日结算，至实际付清之日止，标准为欠款的1%」「违约金为欠款的1%，……，按日结算」
# 交律师），整条条款也没有写违约金算到何时、怎么累计（_ACCRUAL_RE：「按日结算，至实际付清之日止，甲方逾期付款的……」
# 交律师，PR #316 第 3 轮评审）。领起周期（_lead_periods）一律交律师、不受豁免
_SETTLEMENT_RE = re.compile(
    rf"按{_PERIOD_UNIT}(?:结算|对账|计量|计价|开票|付款"
    rf"|(?:向[^，,至]{{1,6}}?)?(?:支付|拨付|给付)(?:进度|工程|货|安装|合同)?款)"
)
_NOT_SETTLEMENT_RE = re.compile(r"违约|逾期|滞纳|罚|利息|累|叠加|递增|加收|收取|计(?!量|价|划)|至|直到|止")
_ACCRUAL_RE = re.compile(
    rf"直至|直到|至[^，,]{{0,20}}?(?:之日|日止|为止|止|付清|结清|完毕)|累|逐(?:{_PERIOD_UNIT}|期)|叠加|递增"
)
_BRACKET_OPEN, _BRACKET_CLOSE = "（(【[", "）)】]"


_YUAN_RE = re.compile(r"\d[\d,，]*(?:\.\d+)?\s*万?\s*元")


def _sentence_parts(text: str) -> list[list[str]]:
    """
    条款按句（句号、分号、问号、叹号）切开，每句再按逗号切成分句；括号里的逗号（「（不足一周的，按一周计）」）
    与金额千分位逗号（「10,000元」）不切。先去掉空白：PDF 抽出的文字常在词中间断行。
    """
    sentences = []
    for sentence in re.split(r"[。；;！!？?]", re.sub(r"\s+", "", text)):
        parts, start, depth = [], 0, 0
        for i, ch in enumerate(sentence):
            if ch in _BRACKET_OPEN:
                depth += 1
            elif ch in _BRACKET_CLOSE:
                depth = max(depth - 1, 0)
            elif ch in ",，" and depth == 0 and not _THOUSANDS_COMMA_RE.match(sentence, i):
                parts.append(sentence[start:i])
                start = i + 1
        parts.append(sentence[start:])
        sentences.append([p for p in parts if p])
    return sentences


def _has_mark(part: str) -> bool:
    """分句里有费率或金额。"""
    return bool(_RATE_RE.search(part) or _YUAN_RE.search(part))


# 甲方违约金以外的周期（PR #304，#307）：乙方违约或由乙方支付的违约金、乙方的催告 / 顺延等权利、合同的通用期限，
# 这些分句里的周期既不领起甲方的费率 / 金额，也不算「认不出」的迹象，见 _own_sentence_parts
_PENALTY_WORD_RE = re.compile(r"违约金|利息|滞纳金|罚息")
_PLAINTIFF_BREACH_RE = re.compile(rf"(?:{_PLAINTIFF_SIDE})[^，,]{{0,8}}?(?:{_DELAY_WORDS}|未能?按|超过)")
# 只写计算周期的分句收尾时可跟的字：「按日计算」「按日累计计算」「乙方有权按日计收」「按日计算至实际付清之日止」
_PERIOD_TAIL_RE = re.compile(
    r"(?:累计)?(?:计算|计付|计收|计取|收取|计息|计)?(?:一次)?(?:直?至[^，,；;。]*)?(?:的|时)?"
)


def _names_plaintiff(text: str) -> bool:
    """文字里有原告侧称谓作主体：「向 / 给 / 予 / 对乙方」的收款方不算。"""
    return any(
        not (m.start() and text[m.start() - 1] in _PAYEE_MARKS) for m in re.finditer(_PLAINTIFF_SIDE, text)
    )


def _plaintiff_side_part(sentence: str, start: int, part: str) -> bool:
    """
    分句说的是原告侧（乙方）违约或由乙方支付：乙方后面紧跟延误 / 逾期 / 超过等违约用语（「乙方每延误一日」「乙方延误工期的」
    「乙方每逾期完工一日」「乙方超过约定工期」；「向 / 给 / 予 / 对乙方」的收款方不算，写着「有权 / 可 / 收取……」的权利人
    也除外：「乙方每逾期一日可向甲方收取违约金」），或付款动词前面是乙方（_penalty_payer，「乙方……应向甲方支付违约金」）。
    「乙方按日计收违约金」没有付款动词、也不是乙方违约，不算。
    """
    for m in _PLAINTIFF_BREACH_RE.finditer(part):
        if not (m.start() and part[m.start() - 1] in _PAYEE_MARKS) and not _RIGHT_HOLDER_RE.search(part):
            return True
    return bool(_PENALTY_PAY_VERB_RE.search(part)) and _penalty_payer(sentence, start, part) == "plaintiff"


def _foreign_period_part(part: str, rest: str) -> bool:
    """
    没有费率 / 金额、也没写违约金 / 利息的分句，其中的周期说的不是甲方违约金怎么算（rest 是同句其后各分句）。
    「每……」的周期：前面是原告侧主体或后面写着权利、且周期后面不只是「计算 / 计收」这类收尾（「乙方每逾期一日可书面
    催告一次」；「乙方有权按日计收」说的仍是违约金的计算周期，不算），或同句其后各分句不提费率、金额和违约金，只写乙方的
    权利（「甲方每延迟一日付款，乙方有权顺延工期」「每逾期两周，乙方有权催告」）。不带「每」的写法不这样放过（「逾期天数
    ×2超过60日的，乙方有权解除合同」仍交律师，宁缺勿造）。另有合同的通用期限：「按日」这类写法前面是「期限」、分句里
    没有逾期类字样（「本合同中的期限均按日计算」）；不带「每」的新写法不算（「付款期限以日为单位计算」仍交律师）。
    """
    if _has_mark(part) or _PENALTY_WORD_RE.search(part):
        return False
    m = _PERIOD_RE.search(part) or _PERIOD_HINT_RE.search(part)
    if not m:
        return False
    before, after = part[: m.start()], part[m.end() :]
    if m.group(0).startswith("每"):
        if not _PERIOD_TAIL_RE.fullmatch(after) and (_names_plaintiff(before) or _RIGHT_HOLDER_RE.search(after)):
            return True
        if rest and not (_has_mark(rest) or _PENALTY_WORD_RE.search(rest)) and (
            _names_plaintiff(rest) and _RIGHT_HOLDER_RE.search(rest)
        ):
            return True
    return "期限" in before and bool(_BASIC_PERIOD_RE.fullmatch(m.group(0))) and not re.search(_DELAY_VERB, part)


def _own_sentence_parts(text: str) -> list[list[str]]:
    """
    同 _sentence_parts，但不带费率 / 金额、说的又不是甲方违约金的分句换成空串（保留位置：领起周期仍只看紧邻的分句）：
    由乙方违约或支付的分句（_plaintiff_side_part；整句没有费率 / 金额时整句换掉：「乙方延误工期的，违约金按日计算」），
    以及周期说的是催告 / 顺延 / 通用期限的分句（_foreign_period_part）。带费率 / 金额的分句一律保留（同一分句里的周期
    照旧算按期，同句里乙方的写法见 #307）。周期与费率 / 金额的对应（_tied_periods）和认不出的迹象（_untied_period_hint）
    都只看剩下的分句：「乙方每逾期两周，应按合同总价1%向甲方支付违约金」的「每逾期两周」不领起甲方的费率。
    """
    result = []
    for parts in _sentence_parts(text):
        sentence = "，".join(parts)
        starts, pos = [], 0
        for part in parts:
            starts.append(pos)
            pos += len(part) + 1
        plaintiff = [not _has_mark(p) and _plaintiff_side_part(sentence, s, p) for s, p in zip(starts, parts)]
        if any(plaintiff) and not any(_has_mark(p) for p in parts):
            result.append([""] * len(parts))
            continue
        result.append(
            [
                "" if pl or _foreign_period_part(part, "，".join(parts[i + 1 :])) else part
                for i, (part, pl) in enumerate(zip(parts, plaintiff))
            ]
        )
    return result


# 违约条款写了付什么的字样：违约金、利息、赔偿、违约责任，或按贷款利率计付（另有费率、金额的看 _has_mark）
_CONSEQUENCE_RE = re.compile(rf"{_PENALTY_WORD_RE.pattern}|违约责任|赔偿|损失|罚|利率|LPR|计付|计收|加付|加收")


def _states_defendant_penalty(clause: str) -> bool:
    """
    违约条款里有没有写逾期付款要付什么；乙方违约或由乙方支付的分句不算，只说工期 / 交货期顺延、停工、解除合同的不算。
    合同全部读完时认作只写了乙方违约责任的（`_only_plaintiff_penalty`），这里也不算，两种读取情况判断一致（#593）。
    """
    if _only_plaintiff_penalty(clause):
        return False
    for sentence in re.split(r"[；;。]", clause):
        for m in _PART_RE.finditer(sentence):
            part = m.group(0)
            if (_has_mark(part) or _CONSEQUENCE_RE.search(part)) and not _plaintiff_side_part(sentence, m.start(), part):
                return True
    return False


# 两方都管的说法与别的称谓、没结算的写法：条款其余部分（_MAYBE_DEFENDANT_PAYS_RE）与甲方要求违约金的条件（_CLAIM_COND_UNSURE_RE）共用
_EITHER_PARTY = r"一方|[双各对]方|违约方|守约方|责任方|业主|定作|采购方|建设单位|反之"
_UNSETTLED = r"(?:未|不|逾期)[^，,]{0,4}?(?:结算|结清)"
# 只写了乙方违约责任（#569）的认法。从严：条款里任何地方出现下面这些字样，就可能写到甲方要付什么，认不准、照旧处理——
# 两方都管的说法与别的称谓（「任何一方」「违约方」「业主」）、「反之亦然」，没付钱 / 没收到钱（另看 _LATE_PAYMENT_RE），
# 乙方是收款方或权利人（「向乙方支付」「乙方有权收取」）
_MAYBE_DEFENDANT_PAYS_RE = re.compile(
    rf"{_EITHER_PARTY}|{_UNSETTLED}|欠|未付|未支付|逾期(?:付款)?[金款]|收到[^，,]{{0,6}}?[款费]|收款"
    rf"|[向给付偿予](?:{_PLAINTIFF_SIDE})|(?:{_PLAINTIFF_SIDE})[^，,不]{{0,4}}?(?:有权|可|要求|主张|收取)"
)
# 甲方在句里不付钱：收款方 / 受损方（「向甲方支付」「造成甲方损失」「经甲方催告」）……
_DEFENDANT_NOT_PAYING_BEFORE_RE = re.compile(rf"(?:[{_PAYEE_MARKS}付偿经按]|造成|致使)$")
# ……或权利人（「甲方有权解除合同」；「甲方可……但每日按万分之五支付违约金」不是）、「甲方因此遭受的一切损失」
_DEFENDANT_NOT_PAYING_AFTER_RE = re.compile(
    rf"(?:还|亦|也|均|则|并|另)?(?:(?:有权|可)(?!(?:(?!{_PLAINTIFF_SIDE}|要求|主张|扣|从)[^，,])*?付[^，,]*?(?:违约金|利息|滞纳金))|要求)"
    r"|(?:因此)?(?:遭受|受到|产生)?的?(?:一切|全部|经济|直接|实际)*损失"
)
# 分句开头的条款号、标题（「4.2」「（1）」「第八条违约责任：」）；标题里写着逾期、违约等条件的不去掉
_CLAUSE_HEAD_RE = re.compile(
    rf"^(?:第?[\d.零一二三四五六七八九十百]+[条款项章节]|[（(]?[零一二三四五六七八九十]+[)）、.．]|[（(]?[\d.]+[)）、．]?|违约责任"
    rf"|(?:(?!{_DELAY_WORDS}|未|不|违约(?!责任))[^，,：:]){{0,12}}[：:])*"
)
# 分句以乙方开头：前面只许有「如 / 因 / 由于」，「非因乙方」「除乙方……外」「经乙方催告」都不算
_PLAINTIFF_HEAD = rf"^(?:如果?|若|倘若|凡|但|因|由于)*(?:{_PLAINTIFF_SIDE})"
# 乙方自己的活：「乙方安装质量不合格的」「乙方所供设备逾期交付的」
_PLAINTIFF_WORK = r"所供|所|的|安装|施工|交货|交付|供货|供应|提供|产品|设备|货物|电梯|工程|质量|工期|竣工|完工|维修|保养"
_FAULT = rf"(?:(?:{_DELAY_WORDS})?仍?(?:未|不能|不按|不合格|不符|不履行)|{_DELAY_WORDS}|违约(?!责任|金)|违反|拒绝|擅自)"
_OWN_FAULT_RE = re.compile(rf"(?:{_PLAINTIFF_SIDE})?(?:{_PLAINTIFF_WORK})*每?{_FAULT}")  # 「或……」后面接着写的违约
_PLAINTIFF_BREACH_COND_RE = re.compile(
    rf"{_PLAINTIFF_HEAD}如?(?:的?(?:自身)?原因(?:导致|造成|致使))?(?:{_PLAINTIFF_WORK})*每?{_FAULT}(?P<rest>.*)"
)
# 违约那段里有这些就不当成乙方违约：钱（「未收到工程款」「安装费逾期未到账」，「验收」「交付」除外）、等甲方验收、另有原因、不担责
_NOT_OWN_BREACH_RE = re.compile(
    r"款|费|价|(?<!验)收|获|得|账|到位|拿|(?<!交)付|(?<!通过)(?<!经)验收|原因|所致|不承担|无需|免"
)
# 条件后面不隔逗号就写怎么付的，从这里起是计付标准：「乙方逾期竣工的每逾期一日按……」「乙方逾期竣工按合同总价……」
_STANDARD_START_RE = re.compile(
    rf"(?<=的)(?=每|按|应|向|须|需)|(?=每(?:{_DELAY_WORDS}|[日天周月]|{_PERIOD_QTY}))|(?<!供)(?=应|须|支付|承担|赔偿)"
    r"|(?=按照?(?:(?:合同|工程|安装|设备)?(?:总价|总额|价款|金额)|每|日|同期|[万千百]分|\d))"
)
# 写明由乙方付：「乙方应向甲方一次性支付」
_PLAINTIFF_PAYS_RE = re.compile(
    rf"{_PLAINTIFF_HEAD}(?=应|须|需|必须|负责|向|按)(?:(?!后|不|要求|主张|请求|收取)[^，,])*?(?:{_PENALTY_PAY_VERB_RE.pattern})"
)
# 接着乙方那个条件往下说、不算另起条件的：「每逾期一日」「逾期超过30日的」「造成甲方损失的」
_DAYS = rf"{_PERIOD_QTY}{_QTY_NOTE}?个?(?:自然|日历|工作)?(?:[日天周月]|星期)"
_SAME_BREACH_RE = re.compile(
    r"^(?:但|且|并|如|若)?(?:"
    rf"每?(?:{_DELAY_WORDS})(?:竣工|完工|交货|交付|供货)?(?:超过|满|达到?)?{_DAYS}(?:以上)?(?:竣工|完工|交货|交付|供货)?"
    rf"|(?:因此|由此)?(?:给|造成|致使)(?:{_DEFENDANT_SIDE})[^，,逾延迟拖未]{{0,6}}损失)(?:的|时)?"
)
# 又起了一个条件（「付款逾期的」「工程款未按时拨付的」「经验收合格后」）
_NEW_CONDITION_RE = re.compile(rf"{_DELAY_WORDS}|未|不能|不按|不合格|不符|违约(?!责任|金)|违反|拒绝|(?:的|时|者|后)$")
# 「应按逾期天数每日……」只是计付方法，不是另起条件；「付款逾期天数」不算
_DELAY_COUNT_RE = re.compile(rf"(?<![款付费账])(?:{_DELAY_WORDS})(?:竣工|完工|交货|交付|供货)?的?[天日]数")


def _maybe_defendant_pays(text: str) -> bool:
    """文字（已去空白）里有没有可能写到甲方要付什么：逾期付款、两方都管的说法，或甲方不是以收款方、权利人的身份出现。"""
    if _LATE_PAYMENT_RE.search(text) or _MAYBE_DEFENDANT_PAYS_RE.search(text):
        return True
    return any(
        not _DEFENDANT_NOT_PAYING_BEFORE_RE.search(text[: m.start()])
        and not _DEFENDANT_NOT_PAYING_AFTER_RE.match(text, m.end())
        for m in re.finditer(_DEFENDANT_SIDE, text)
    )


def _after_plaintiff_breach(part: str) -> str | None:
    """
    分句以乙方自己违约起头（「乙方未按约定期限竣工的」）时返回条件后面的字，不隔逗号的计付标准在里面，没有为空串；
    不是、或认不准的返回 None。「或 / 、」连着写了几种违约的，每一种都得是乙方的。
    """
    m = _PLAINTIFF_BREACH_COND_RE.match(part)
    if not m:
        return None
    cond, after = m["rest"], ""
    if (_has_mark(part) or _CONSEQUENCE_RE.search(part)) and (start := _STANDARD_START_RE.search(cond)):
        cond, after = cond[: start.start()], cond[start.start() :]
    first, *others = re.split(r"或者?|且|以及|、", cond)
    if _NOT_OWN_BREACH_RE.search(cond) or _NEW_CONDITION_RE.search(first.rstrip("的时")):
        return None
    for other in others:
        if _NEW_CONDITION_RE.search(_OWN_FAULT_RE.sub("", other, count=1).rstrip("的时")) or (
            re.search(_FAULT, other) and not _OWN_FAULT_RE.match(other)
        ):
            return None
    return after


_STANDARD_VALUE_RE = re.compile(
    rf"([万千百])分之([{_CN_NUM}\d.]+)|(\d+(?:\.\d+)?)([%‰])|([{_CN_NUM}万\d.]+)元"
)
# 限额连同它的数：「最高不超过合同总价的5%」「上限为5万元」（不跨分句、不跨「每日」），以及写在数后面的「5%为限」「5%封顶」
_CAP_BEFORE_VALUE_RE = re.compile(
    rf"(?:最高|最多|上限|封顶|不[得应]?(?:超过|高于|超出|多于))(?:(?![日天])[^，,；;。])*?(?:{_STANDARD_VALUE_RE.pattern})"
)
_CAP_AFTER_VALUE_RE = re.compile(rf"(?:{_STANDARD_VALUE_RE.pattern})(?:为限|为上限|封顶|以内)")


def _normalized(text: str) -> str:
    """去空白和千分位逗号，全角、大写数字和「圆」换成普通写法，用于比较计付标准。"""
    text = re.sub(r"\s+|(?<=\d),(?=\d{3})", "", unicodedata.normalize("NFKC", text))
    return text.translate(CN_UPPER).replace("圆", "元")


def _without_cap(text: str) -> str:
    """去掉上限和紧跟着重写一遍的括注（「百分之五（5%）」），只留计付标准；「不超过30日」是期限，不当上限。返回归一后的文字。"""
    text = re.sub(rf"([\d{_CN_NUM}%‰元])[(【\[][^()】\]]*[)】\]]", r"\1", _normalized(text))
    return _CAP_AFTER_VALUE_RE.sub("", _CAP_BEFORE_VALUE_RE.sub("", _WITHIN_PERIOD_RE.sub("", text)))


def _standard_count(part: str) -> int:
    """分句写了几个计付标准（比率、金额、按贷款利率），上限和重复的括注不算。"""
    text = _without_cap(part)
    return len(_STANDARD_VALUE_RE.findall(text)) or int(bool(_LOAN_RATE_RE.search(text)))


def _states_plaintiff_paying(clause: str) -> bool:
    """
    违约条款能认出只写了乙方违约时付什么（「乙方未按约定期限竣工的，每逾期一日，按合同总价的万分之三向甲方支付违约金」，#569）。
    由 `_only_plaintiff_penalty` 调用。认全了才算，认不准的返回 False、保持现状。

    整条没有一处可能写到甲方要付什么（`_maybe_defendant_pays`），而且每句（句号、分号切）都要：
    - 写了付什么的分句，同一句前面已有以乙方开头的违约条件（`_after_plaintiff_breach`），或写明由乙方付（_PLAINTIFF_PAYS_RE）；
    - 没有再起第二个条件，不论写的是谁，只放行「每逾期一日」「逾期超过N日的」「造成甲方损失的」（_SAME_BREACH_RE）；
    - 同一个乙方条件下最多一个计付标准，上限不算。
    取舍：逗号连着写的第二种违约没再写「乙方」的（「……违约金，安装质量不合格的，按……」）、分档的、省略主语另起一句的
    （「每逾期一日按万分之三支付违约金」），多半也是乙方的，但与甲方逾期付款的写法分不开，都不认。单独成句的上限
    （「违约金总额不超过合同总价的5%」）跟着前面走，不另要求写明是谁。
    """
    if _maybe_defendant_pays(re.sub(r"\s+", "", clause)):
        return False
    found = False
    for parts in _sentence_parts(clause):
        if len(parts) == 1 and _WHOLE_LIMIT_RE.fullmatch(parts[0]):
            continue
        liable, standards = False, 0
        for i, part in enumerate(parts):
            part = part if i else _CLAUSE_HEAD_RE.sub("", part)
            rest = _after_plaintiff_breach(part)
            if rest is not None:
                liable, standards = True, 0
            elif _PLAINTIFF_PAYS_RE.match(part):
                liable, rest = True, _DELAY_COUNT_RE.sub("", part)
            else:
                rest = part
            if _NEW_CONDITION_RE.search(_SAME_BREACH_RE.sub("", rest)):
                return False
            if _has_mark(part) or _CONSEQUENCE_RE.search(part):
                standards += _standard_count(part)
                if not liable or standards > 1:
                    return False
                found = True
    return found


# 以下认「甲方是要求 / 扣除违约金的一方」（#593），见 `_defendant_claims_penalty`
_TO_PLAINTIFF = rf"(?:向(?:{_PLAINTIFF_SIDE}))?"
# 怎么付 / 怎么扣：几个固定说法，再加至多一段「按…… / 从……中 / 在……时」。后一段本身能跨过前面那些说法，不重复，免得反复回溯
_CLAIM_BASIS = (
    r"(?:另行?|再|一并|相应|直接|一次性|立即|同时|向甲方|(?:承担违约责任|赔偿损失|继续履行)并)*"
    rf"(?:[按以从自在每](?:(?!违约金|应(?!付)|须|后|的?(?:{_PENALTY_PAY_VERB_RE.pattern})(?!款|的))[^，,])*)?"
)
# 甲方作主语，后面是「要求（乙方）支付」或「扣除 / 收取」，宾语是违约金。「要求」与「支付」之间只许写怎么付：
# 「甲方要求乙方停工的应承担违约金」「要求解除合同并支付违约金」付钱的可能是甲方；「要求扣除违约金」也可能是要求少付
_DEFENDANT_CLAIM_RE = re.compile(
    rf"(?:{_DEFENDANT_SIDE})(?:还|亦|也|均|则|并|另|同时)*(?:有权|可以?|应当?|须|将)?"
    rf"{_TO_PLAINTIFF}{_CLAIM_BASIS}{_TO_PLAINTIFF}"
    rf"(?:(?:要求|请求|主张)(?:{_PLAINTIFF_SIDE}|其)?{_CLAIM_BASIS}(?:{_PENALTY_PAY_VERB_RE.pattern})"
    r"|主张|扣除|扣减|扣收|扣留|扣罚|收取|计收|计取|索要|追究|追索)"
    rf"(?P<object>(?:(?!违约金|并|后|(?:{_PENALTY_PAY_VERB_RE.pattern})(?!的))[^，,])*?)违约金.*(?<![的时后者])"
)
# 要求 / 扣除的是别的东西，不是违约金本身：「扣留货款的违约金」是甲方扣着货款不付该付的违约金。「扣除合同价款5%的违约金」
# 「扣除履约保证金作为违约金」不是；「扣除逾期交付设备的违约金」说的是乙方的违约，也不是
_CLAIM_OTHER_OBJECT_RE = re.compile(
    rf"[款金费](?!(?:总?额)?的?(?:[万千百]分之[{_CN_NUM}\d.]+|[\d.]+[%％‰])的?$)(?:.*的)?$"
    rf"|^(?!.*(?:{_FAULT}|{_PLAINTIFF_SIDE})).*(?:货物|设备|电梯|材料).*的$"
)
# 按没付的钱算：「按迟付货款的日万分之五」，那是甲方逾期付款的算法
_UNPAID_BASIS = r"(?:(?<!交)付|欠|逾期金额)"
# 带这些字样就认不准：要求少付、缓付、退回，否定，转折，按欠款计，又写到甲方或乙方的权利（「从欠付工程款中扣除」不算）
_CLAIM_UNSURE_RE = re.compile(
    r"减(?!速)|免|调整|调低|降低|酌|无需|被|但|退|返还|已[支扣]?付|多[付扣收支]|暂[缓停]|缓|分期|(?:延期|推迟|延迟|迟延|逾期)(?:支付|给付|缴纳)"
    r"|不(?!足|合格|符|良|[得应]?(?:超过|高于|低于|少于))|过高|给(?:乙方|原告)|(?<!从)(?<!在)(?:未付|欠)"
    rf"|[按以](?:(?!从|违约金|{_PENALTY_PAY_VERB_RE.pattern})[^，,])*?{_UNPAID_BASIS}"
    rf"|(?<![向成])(?:{_DEFENDANT_SIDE})(?!(?:的|因此)?[^，,]{{0,6}}损失)|(?<!向)(?:{_PLAINTIFF_SIDE})(?:有权|可|要求|主张|收取)"
)
# 引出甲方要求 / 扣除违约金的条件里出现这些，就与「甲方是要求的一方」矛盾或管着两方，认不准：甲方自己违约、两方都管的说法、
# 乙方没收到钱。条件另写了什么违约、写没写乙方都不看
_CLAIM_COND_UNSURE_RE = re.compile(
    rf"{_EITHER_PARTY}|{_UNSETTLED}|有权"
    rf"|(?<![按经向对致])(?<!造成)(?<!导致)(?<!符合)(?:{_DEFENDANT_SIDE})(?:(?!后)[^，,]){{0,6}}?(?:{_FAULT}|原因|责任|欠|不)"
    r"|未[^，,]{0,4}?(?:收到|收取|取得|获得|得到)[^，,]{0,8}?[款费价]"
    rf"|[款费价](?:(?!后)[^，,]){{0,6}}?(?:{_DELAY_WORDS}|未|不)"
)
_OWED_TO_PLAINTIFF_RE = re.compile(rf"欠付?(?:{_PLAINTIFF_SIDE})的?[^，,]{{0,6}}?[款费价]")
# 欠的是别人的钱：「拖欠乙方分包单位工程款」。只有没按时付款的条件才看这个，不是在列举违约条件
_OTHER_CREDITOR_RE = re.compile(r"工人|民工|员工|分包|劳务|供应商|第三[人方]")
_COND_END_RE = re.compile(r"(?:的|时|后|者)$|^每")
_DEFENDANT_LOSS_RE = re.compile(rf"(?:给|造成|致使)(?:{_DEFENDANT_SIDE})[^，,]*损失")
# 接着写那笔违约金是多少：「违约金按每日合同总价的万分之三计算」。按货款、应付款算的不算，合同价款和「从货款中扣除」除外
_CLAIMED_AMOUNT_RE = re.compile(
    rf"(?:该|此|上述)?违约金(?!(?:(?![从在][^，,]*?中)[^，,])*?(?:{_PENALTY_PAY_VERB_RE.pattern}|{_UNPAID_BASIS}|(?<!合同价)(?<!合同总价)款))"
)
# 赔甲方的损失：「还应赔偿全部损失」
_LOSS_PAYMENT_RE = re.compile(rf"(?:{_PLAINTIFF_SIDE}|其)?(?:还|另|并|且|则|仍|均|也)*(?:应当?|须|需)?(?:另行|一并|负责|全额)?(?:承担)?赔偿")
# 扣完自己还要付：「甲方扣除违约金并支付利息」。写着「要求」的，后面连着的也是要求乙方付（「要求支付违约金并赔偿损失」），写了「应」的除外
_CLAIMANT_ALSO_PAYS_RE = re.compile(
    rf"^(?:(?!要求|请求|主张)[^，,])*?违约金(?:(?!要求|请求|主张)[^，,])*?(?:{_PENALTY_PAY_VERB_RE.pattern})[^，,]*?(?:{_PENALTY_WORD_RE.pattern}|责任|损失)"
    rf"|违约金[^，,]*?[应须][^，,]*?(?:{_PENALTY_PAY_VERB_RE.pattern})"
)


# 「甲方有权解除合同，并要求乙方支付违约金」：甲方还有别的什么权利都不看，写到付什么、应当做什么的除外
_OTHER_RIGHT_RE = re.compile(
    rf"((?:{_DEFENDANT_SIDE})(?:有权|可以?))(?:(?!{_CONSEQUENCE_RE.pattern}|{_RATE_RE.pattern}|元|补偿|应(?!付)|须|但)[^，,])+(?<!的)，?"
    r"(?:并|且|同时)+(?:有权|可以?)?(?=要求|请求)"
)
# 「违约金10000元由甲方从货款中扣除」
_PENALTY_TAKEN_RE = re.compile(rf"((?:该|此|上述)?违约金[^，,由]*)由((?:{_DEFENDANT_SIDE})[^，,]*(?:扣除|扣减|扣收|收取))")


def _claim_parts(parts: list[str]) -> list[str]:
    """把一句的分句换成「甲方……要求 / 扣除……违约金」的语序，省得下面逐种写法去认；去掉开头的条款号。"""
    parts = [p for ps in _sentence_parts(_OTHER_RIGHT_RE.sub(r"\1", "，".join(parts))) for p in ps]
    parts[:1] = [_CLAUSE_HEAD_RE.sub("", p) for p in parts[:1]]
    return [m[2] + m[1] if (m := _PENALTY_TAKEN_RE.fullmatch(p)) else p for p in parts]


def _claim_condition(part: str) -> str | None:
    """
    分句写明由甲方要求 / 扣除违约金时，返回同一分句里写在甲方前面的条件（「乙方逾期交货的甲方有权要求支付违约金」），没有为空串；
    不是、或认不准的返回 None。
    """
    for m in re.finditer(_DEFENDANT_SIDE, part):
        cond = re.sub(r"(?:则|应?由)+$", "", part[: m.start()])
        if cond and not re.search(r"(?:的|时|后|[:：])$", cond):
            continue
        if matched := _DEFENDANT_CLAIM_RE.fullmatch(part, m.start()):
            if _CLAIM_OTHER_OBJECT_RE.search(matched["object"]):
                return None
            claim = part[m.end() :]
            unsure = (_CLAIM_UNSURE_RE, _CLAIMANT_ALSO_PAYS_RE, _LATE_PAYMENT_RE)
            return None if any(p.search(claim) for p in unsure) else cond
    return None


def _only_pays_loss(part: str) -> bool:
    """分句只写了造成甲方损失，或赔偿损失：带费率、金额、违约金、利息的不算，那可能是甲方付款的计付标准。"""
    if _has_mark(part) or _PENALTY_WORD_RE.search(part) or _LOAN_RATE_RE.search(part):
        return False
    return bool(_DEFENDANT_LOSS_RE.search(part) or _LOSS_PAYMENT_RE.match(part))


def _claim_condition_unsure(cond: str) -> bool:
    """引出甲方要求 / 扣除违约金的条件里，有没有写到甲方自己违约、没付款，或两方都管。"""
    late = (_LATE_PAYMENT_RE.search(cond) or _OWED_TO_PLAINTIFF_RE.search(cond)) and not _OTHER_CREDITOR_RE.search(cond)
    return bool(late or _CLAIM_COND_UNSURE_RE.search(cond) or _PENALTY_WORD_RE.search(cond))


def _defendant_claims_penalty(clause: str) -> bool:
    """
    违约条款写的是甲方要求或扣除违约金（「……的，甲方有权要求支付违约金」「……的，甲方应扣除违约金」）：甲方是收钱的一方，
    说的只能是乙方的违约责任（#593，维护者 2027-01-02 决定）。从谁要求 / 扣除出发，不列举乙方有哪些违约，所以没写
    「乙方」的条件（「拖欠乙方工人工资达到10000元的」）、条件里的金额都不影响。

    误当成乙方的会丢掉被告应付的违约金，比保持现状更糟，所以其余的字逐句看，有一处认不准就返回 False：
    - 引出它的条件（紧挨着的前一个分句，以及再往前连着以「的 / 时 / 后」收尾的）不能是甲方自己违约（`_claim_condition_unsure`）；
    - 同一句里其余分句不能写到甲方付钱（`_maybe_defendant_pays`）、另起条件或写付什么；只放行接着写这笔违约金多少、上限，
      以及造成甲方损失的赔偿；
    - 没写甲方要求 / 扣除的句子，要么自己就认得出只写乙方付（`_states_plaintiff_paying`），要么什么都没写付。
    """
    found = False
    for parts in _sentence_parts(clause):
        sentence = "，".join(parts)
        parts = _claim_parts(parts)
        conds = [_claim_condition(p) for p in parts]
        if all(c is None for c in conds):
            if _states_plaintiff_paying(sentence) or (len(parts) == 1 and _WHOLE_LIMIT_RE.fullmatch(parts[0])):
                continue
            if _maybe_defendant_pays(sentence) or any(
                _has_mark(p) or _CONSEQUENCE_RE.search(p) or _NEW_CONDITION_RE.search(_SAME_BREACH_RE.sub("", p)) for p in parts
            ):
                return False
            continue
        found = True
        others = set(range(len(parts)))
        for i, cond in enumerate(conds):
            if cond is None:
                continue
            others.discard(i)
            governing, j = [cond], i - 1
            while not cond and j in others and (j == i - 1 or _COND_END_RE.search(parts[j])):
                if not _COND_END_RE.search(parts[j]) and re.search(r"有权|应(?!付)|须|必须|可|同$", parts[j]):
                    break  # 不是条件，是另一项约定：留给下面看
                governing.append(parts[j])
                others.discard(j)
                j -= 1
            if any(_claim_condition_unsure(c) for c in governing):
                return False
        rest = [parts[i] for i in sorted(others)]
        if _maybe_defendant_pays("，".join(rest)):
            return False
        loss = False
        for part in rest:
            loss = loss or bool(_DEFENDANT_LOSS_RE.search(part))
            if _NEW_CONDITION_RE.search(_SAME_BREACH_RE.sub("", part)):
                return False
            if (_has_mark(part) or _CONSEQUENCE_RE.search(part)) and not (
                (loss and _only_pays_loss(part)) or _CLAIMED_AMOUNT_RE.match(part) or _WHOLE_LIMIT_RE.fullmatch(part)
            ):
                return False
    return found


def _only_plaintiff_penalty(clause: str) -> bool:
    """
    违约条款能认出只写了乙方的违约责任：写明乙方违约时付什么（`_states_plaintiff_paying`，#569），或写明由甲方要求 / 扣除违约金
    （`_defendant_claims_penalty`，#593）。合同全部读完（`_usable_breach`）和有页没读到（`_states_defendant_penalty`）都用它；
    后者为假还包括只说顺延、没写谁付什么的。
    """
    return _states_plaintiff_paying(clause) or _defendant_claims_penalty(clause)


# 在贷款利率上调整的幅度（「1.5倍」「加50个基点」），上浮、下浮的百分比由 _STANDARD_VALUE_RE 认
_LOAN_ADJUST_VALUE_RE = re.compile(rf"([{_CN_NUM}]+|\d+(?:\.\d+)?)个?(倍|基点|BP|百分点)", re.IGNORECASE)
_LOAN_RATE_VALUE = ("贷款利率", "")


def _standard_values(text: str) -> set[tuple[str, float | str | None]]:
    """
    文字里的计付标准和上限，换算成可比较的数：「万分之三」与「0.03%」「0.3‰」相同，换算不出的记 None。按贷款利率计的也算
    一个，连同倍数、基点，以及没法换算的加成写法（「利率上浮三成」「LPR+50」，认法同 `_loan_rate_hits`）的原字。
    """
    text = _normalized(text)
    values: set[tuple[str, float | str | None]] = set()
    if _LOAN_RATE_RE.search(text):
        values.add(_LOAN_RATE_VALUE)
        # 先去掉比率（下面另认），免得条款另一句的「5%」被当成贷款利率也有加成
        words = _STANDARD_VALUE_RE.sub("", _CAP_PHRASE_RE.sub("", text))
        values |= {("加成", w) for w in _LOAN_RATE_ADJUST_RE.findall(words)}
    found = [
        ("元" if yuan else "比率", ratio or num or yuan,
         {"万": 1e-4, "千": 1e-3, "百": 1e-2, "%": 1e-2, "‰": 1e-3}.get(base or sign, 1))
        for base, ratio, num, sign, yuan in _STANDARD_VALUE_RE.findall(text)
    ]
    found += [(unit.upper(), raw, 1) for raw, unit in _LOAN_ADJUST_VALUE_RE.findall(text)]
    for unit, raw, scale in found:
        number = cn_number(raw)
        values.add((unit, None if number is None else round(number * scale, 8)))
    return values


def _rate_beyond_clause(rate: str, clause: str) -> bool:
    """
    抽出的费率不是条款里乙方那句的（条款抽的是乙方那句，费率却取自别处）：费率自己写到甲方付款（「甲方逾期付款的，每日万分之三」
    「按欠款的……」），或写了条款里没有的计付标准（比率、金额、按贷款利率）。没写到甲方的，下面几种都不算：
    - 只能算出一笔固定金额（「合同总价5%的违约金」「5000元」）：可能只是乙方那句的上限换了写法，不据此算金额；
    - 只有上限是条款里没有的：单独成句的上限可能没随条款抽出来。条款里的上限仍参与比较，费率可能漏写「不超过」；
    - 费率或条款里有同一类的数换算不出，判断不了是不是同一个：不冒把乙方的约定写成被告的风险。
    """
    if _maybe_defendant_pays(re.sub(r"\s+", "", rate)):
        return True
    own, in_clause = _standard_values(_without_cap(rate)), _standard_values(clause)
    alone = {"breach_interest_rate_text": {"value": rate}}
    has_amount = any(unit == "元" for unit, _ in own) and _LOAN_RATE_VALUE not in own
    if is_lump_sum_penalty(alone) or (has_amount and _penalty_period(alone) == "无"):
        return False
    unclear = {unit for unit, number in own | in_clause if number is None}
    return any(unit not in unclear for unit, _ in own - in_clause)


def plaintiff_rate_extracted(fields: dict) -> bool:
    """
    抽到的条款只写了乙方违约责任时，抽出的费率不能当成甲方逾期付款的费率：是条款里乙方那句的，或没写明是甲方的固定金额、
    换算不出而无法判断的（见 `_rate_beyond_clause`），后两种未必是乙方的。没抽出费率、律师改过的不算。
    """
    clause, rate = _str_value(fields, "breach_clause_text"), _str_value(fields, "breach_interest_rate_text")
    if not clause or not rate or any(
        is_lawyer_confirmed(fields.get(k)) for k in ("breach_clause_text", "breach_interest_rate_text")
    ):
        return False
    return _only_plaintiff_penalty(clause) and not _rate_beyond_clause(rate, clause)


# 出处里的说明：抽到的违约条款只写了乙方的违约责任、没有采用（_usable_breach）；照用费率的另写一句
_PLAINTIFF_ONLY_NOTE = "抽到的违约条款只写了乙方的违约责任，没有采用，请律师核对合同有没有甲方逾期付款的约定，待核实"
_OTHER_RATE_NOTE = "抽到的违约条款只写了乙方的违约责任，费率不是取自这一条，请律师核对是不是甲方逾期付款的约定，待核实"


def _usable_breach(fields: dict) -> dict:
    """
    按违约条款派生前先过这一道：抽到的条款能认出只写了乙方违约责任时（`_only_plaintiff_penalty`），把条款、条款位置和不能当成
    甲方的费率（`plaintiff_rate_extracted`）当作没有，叫法、费率、违约金金额、上限、引用都不会用到乙方的约定，按合同没约定甲方逾期付款利率处理（开发口径，律师未明确，
    用户选定 2026-12-29，#569）。返回改过的浅拷贝，审核页上抽到的原文不动；出处留着，页数用完、识别失败、只有审批表引述等原因照旧
    交给 `_breach_unread`。律师改过的条款不动，律师改过的费率照用；费率取自别处的（`_rate_beyond_clause`）也照用、只是不引用这一条。
    认不准写的是哪一方的原样返回；有页没读到的由 `_clause_beside_unread` 处理，也原样返回。
    """
    clause = _str_value(fields, "breach_clause_text")
    if (
        not clause
        or is_lawyer_confirmed(fields.get("breach_clause_text"))
        or not _only_plaintiff_penalty(clause)
        or _clause_beside_unread(fields)
    ):
        return fields
    usable = {**fields, "breach_clause_text": {**_node(fields, "breach_clause_text"), "value": None, "plaintiff_only": True}}
    if not is_lawyer_confirmed(fields.get("breach_interest_clause_location")):
        usable["breach_interest_clause_location"] = {"value": None}
    if plaintiff_rate_extracted(fields):
        usable["breach_interest_rate_text"] = {**_node(fields, "breach_interest_rate_text"), "value": None}
    return usable


def _clause_dropped(usable: dict) -> bool:
    """抽到的违约条款因只写了乙方违约责任而没有采用（usable 是 `_usable_breach` 的结果）。"""
    return bool(_node(usable, "breach_clause_text").get("plaintiff_only"))


def only_plaintiff_breach(fields: dict) -> bool:
    """抽到的违约条款只写了乙方的违约责任，又没有别处来的费率可用：起诉状按合同没约定甲方逾期付款利率写。"""
    usable = _usable_breach(fields)
    return _clause_dropped(usable) and not _str_value(usable, "breach_interest_rate_text")


def _lead_periods(part: str) -> list[str]:
    """
    能领起相邻分句费率 / 金额的计算周期：分句本身没有费率、金额，有计算周期，而且写的是违约怎么算
    （「每逾期一日」「每满一周」「违约金按日计算」，见 _PERIOD_LEAD_RE）。不是返回空列表。
    """
    if _has_mark(part):
        return []
    periods = [m.group(0) for m in _PERIOD_RE.finditer(part)]
    if periods and (_PERIOD_LEAD_RE.search(part) or any(_PER_DELAY_RE.match(p) for p in periods)):
        return periods
    return []


def _tied_periods(text: str | None, mark_re: re.Pattern[str]) -> list[str]:
    """
    与费率 / 金额（mark_re）在同一分句的计算周期原文（#293 期望 3：费率与周期须在同一分句才算按期计付）。

    分句边界取逗号，不取句号 / 分号：「双方按月结算，甲方逾期付款的，应支付合同总价5%的违约金」里「按月」管的是结算，
    与违约金隔着逗号，不能算按月计付；只按句号 / 分号切就会误判。但合同最常见的写法是周期领起、费率在下一分句
    （「每逾期一日，按欠款的万分之五支付违约金」「每延误一（1）周（不足一周的按一周计），违约金为……万分之二」），
    所以紧挨着费率分句的前后一个分句是「领起周期」（_lead_periods）时也算同一分句。隔得更远的
    （「每逾期一日，甲方应支付违约金，违约金按欠款的1%计算」）不算，由 _untied_period_hint 交律师。
    费率分句自带的周期只有不带「每」的新写法（_accrual_forms：「逐日」「乘以逾期天数」「以日为单位」）时，相邻的领起周期
    也照收（「每逾期一日，按欠款的万分之五逐日支付违约金」），否则 _penalty_period 会只看到新写法、误判「认不出」（PR #321 评审）。
    说的是乙方违约、催告 / 顺延、通用期限的分句不领起（见 _own_sentence_parts，PR #304）。
    """
    if not text:
        return []
    found: list[str] = []
    for parts in _own_sentence_parts(text):
        for i, part in enumerate(parts):
            if not mark_re.search(part):
                continue
            own = [m.group(0) for m in _PERIOD_RE.finditer(part)]
            found += own
            # 分句自带「每 + 单位」「按日」这类周期就不再看相邻分句；只带不带「每」的写法（「逐日」「乘以逾期天数」
            # 「以日为单位」）时仍收相邻的领起周期：「每逾期一日，按欠款的万分之五逐日支付违约金」的「每逾期一日」不能丢
            if any(_BASIC_PERIOD_RE.search(p) for p in own):
                continue
            for j in (i - 1, i + 1):
                if 0 <= j < len(parts):
                    found += _lead_periods(parts[j])
    return found


def _untied_period_hint(text: str | None) -> bool:
    """
    条款看起来按期计算、系统却没能把周期和费率 / 金额对上（#293 期望 2）：有「每……日 / 周 / 月 / 年」的字样
    （_PERIOD_HINT_RE，含认不出的写法），或有计算周期的分句不能豁免为结算 / 付款安排（「违约金按日计算；标准：欠款的1%」
    「……违约金，按日累加至付款之日」「……应支付违约金，按日结算，至实际付清之日止」，豁免条件见 _SETTLEMENT_RE 上方说明：
    分句本身是严格的结算写法、不紧挨在费率 / 金额之前、写在违约内容之前、整条条款没有算到何时 / 累计的字样）。
    说的是乙方违约、催告 / 顺延、通用期限的分句里的周期不算（见 _own_sentence_parts，PR #304）；按笔触发的期限也不算
    （_PER_ITEM_TRIGGER）。
    """
    if not text:
        return False
    own = _own_sentence_parts(text)
    if any(_PERIOD_HINT_RE.search(part) for parts in own for part in parts):
        return True
    accrual = bool(_ACCRUAL_RE.search(re.sub(r"\s+", "", text)))
    breach_before = False  # 条款前文（含前面各句）已写违约字样、费率或金额
    for parts, own_parts in zip(_sentence_parts(text), own):
        for i, (part, mine) in enumerate(zip(parts, own_parts)):
            # 先看领起周期：「逾期付款按月计息」含「付款」，但写的是违约怎么算，不能被结算豁免
            if _lead_periods(mine):
                return True
            if _PERIOD_RE.search(mine) and (
                breach_before
                or accrual
                or (i + 1 < len(parts) and _has_mark(parts[i + 1]))
                or not _SETTLEMENT_RE.search(part)
                or _NOT_SETTLEMENT_RE.search(part)
            ):
                return True
            breach_before = breach_before or _has_mark(part) or bool(_NOT_SETTLEMENT_RE.search(part))
    return False


# 有计算周期就按「按期计付」处理，即使另有「一次性」字样：「按每日100元计算，付款时一次性
# 结清」里的「一次性」说的是付款方式，不是只计一次（#36 复审）。只有没有任何计算周期、
# 写「一次性支付 / 逾期超过30日支付5000元」的，才算一次性金额
def _is_periodic_rate(text: str | None) -> bool:
    return bool(_tied_periods(text, _RATE_RE))


# 计算周期紧挨着比率的简写（「年化6%」「年6%」「日利万分之五」「年利息6%」「季度利率1.5%」），_PERIOD_RE 认不出。只用于利息：
# 写成违约金的这类写法现在按没有计算周期处理，要不要改与违约金周期判断一并定（#334）。单位前面是数字、「个」「之」的不算
# （「逾期30日5%」「自逾期之日利息按5%」）
_SHORT_RATE_PERIOD_RE = re.compile(rf"(?<![{_CN_NUM}\d个之])[日月年周季]度?(?:化|利|率|费率|罚息|\d)")
# 百分数是在参照利率上调整（「银行同期存款基准利率上浮30%」「银行同期存款利率的150%」），不是漏了周期的费率
_REFERENCE_RATE_RE = re.compile(r"[上下]浮|基准利率|存款利率|利率的[\d百]")


def _ratio_without_period(rate: str) -> bool:
    """
    约定逾期利息的费率是比率、却看不出按日还是按年计：漏了计算周期（「欠款的万分之五」），或周期认不出
    （「每迟付一日按欠款的1%」）。周期认法同违约金（_is_periodic_rate），另认开头就写着周期的（「每日，按欠款的万分之五」，
    照抄不会丢周期）与 _SHORT_RATE_PERIOD_RE 的简写。先去掉上限说法：「5000元，最高不超过合同总价的5%」的 5% 不是费率，
    「欠款的万分之五，最高不超过年利率24%」的「年利率」不是费率的周期。在参照利率上调整的（_REFERENCE_RATE_RE）不算。
    """
    text = _CAP_PHRASE_RE.sub("", re.sub(r"\s+", "", rate))
    has_period = _is_periodic_rate(text) or _PERIOD_RE.match(text) or _SHORT_RATE_PERIOD_RE.search(text)
    return bool(_RATE_RE.search(text)) and not has_period and not _REFERENCE_RATE_RE.search(text)


def _is_periodic_amount(text: str | None) -> bool:
    """按期计付的固定金额（「每逾期一日支付违约金100元」「100元/日」），不是一次性总额。"""
    return bool(_tied_periods(text, _YUAN_RE))


def _is_periodic(text: str | None) -> bool:
    return _is_periodic_rate(text) or _is_periodic_amount(text)


PenaltyPeriod = Literal["按期", "认不出", "无"]
_STANDARD_RE = re.compile(rf"{_RATE_CORE_RE.pattern}|{_YUAN_RE.pattern}")  # 计付标准：比率或金额
# 「逾期一日按欠款的1%」漏写「每」（#400）：「逾期（付款）+ 恰好一日 / 一天」，同一分句前面没有「每」，同一句里往后先遇到的数字
# 就是标准（「一次性」也含数字「一」，不命中）。可能是按日计，也可能只是触发条件，分不清不算金额。只用于归一（NFKC）后的文字
_OVERDUE_ONE_DAY_RE = re.compile(
    rf"(?:^|[,;。])[^,;。每]*?(?:{_DELAY_WORDS}){_DELAY_OBJ}*[一壹1]{_QTY_NOTE}?[日天][^{_CN_NUM}\d;。]*?({_STANDARD_RE.pattern})"
)


def _penalty_period(fields: dict) -> PenaltyPeriod:
    """
    甲方逾期付款违约条款（抽出的费率与条款原文）的计算周期：费率 / 金额与周期在同一分句 →「按期」；没对上、
    但写着「每……日 / 周 / 月 / 年」「逾期一日按……」或违约按期计算的字样 →「认不出」（不按一次性违约金算，交律师，#293）；
    都没有 →「无」。

    条款原文里与费率 / 金额对上的周期只有不带「每」的新写法（「逐日」「以日为单位」「按逾期天数」「一月一计」，
    _accrual_forms）、抽出的费率自身又不带周期时，也判「认不出」：这些写法可能说的是对账、付款期限或解除条件
    （「应逐日对账后一次性支付合同总价5%的违约金」），不能按一次性违约金算（PR #321 评审）。判「认不出」后怎么写见
    interest_basis_field：写的是比率的先按一年期 LPR 写、标待核实（#330），只有固定金额的留【待补充】。抽出的费率带着周期（「应付未付款项的0.05%逐日」），或费率分句另有
    「每 + 单位」「按日」这类周期领起（「每逾期一日，按欠款的万分之五逐日支付违约金」，见 _tied_periods）的，照旧按期。
    """
    rate, clause = _str_value(fields, "breach_interest_rate_text"), _str_value(fields, "breach_clause_text")
    if _is_periodic(rate):
        return "按期"
    tied = _tied_periods(clause, _RATE_RE) + _tied_periods(clause, _YUAN_RE)
    if any(_BASIC_PERIOD_RE.search(p) for p in tied):
        return "按期"
    if tied or any(_untied_period_hint(t) for t in (rate, clause)):
        return "认不出"
    # 律师改过违约金金额的不改判，免得填的金额不写进诉请。抽出了标准时，「逾期一日」后面的要与它相同，否则是乙方等别处的；
    # 抽出的费率不一定逐字照抄，先归一全角 / 半角、空白和千分位逗号再比
    own, text = (re.sub(r"\s+|(?<=\d),(?=\d{3})", "", unicodedata.normalize("NFKC", t or "")) for t in (rate, clause))
    standards = _STANDARD_RE.findall(own)
    if not is_lawyer_confirmed(fields.get("penalty_amount")) and any(
        not standards or m.group(1) in standards for m in _OVERDUE_ONE_DAY_RE.finditer(f"{own};{text}")
    ):
        return "认不出"
    return "无"


def is_lump_sum_penalty(fields: dict) -> bool:
    """
    合同约定的违约金没有按日 / 周 / 月 / 年计算的标准（固定金额、一次性比例或未识别到），
    诉请改写为「支付违约金¥X元」、不写「以……为基数……计至实际付清之日止」
    （律师确认单（四）第 1 题）。律师改过计算标准时以律师为准，不切换。
    写着「每……日 / 周 / 月 / 年」却认不出周期或费率的不算一次性（#293），见 interest_basis_field。
    """
    fields = _usable_breach(fields)
    if is_lawyer_confirmed(fields.get("interest_rate_basis")):
        return False
    # 按日 / 周 / 月 / 年持续计付的（比率或每期固定金额），以及条款原文按期计算、只是费率没抽出来的，
    # 都不算一次性金额（见 interest_basis_field）
    return (
        _breach_is_penalty(fields)
        and loan_rate_reference(fields) is None  # 按贷款利率（含加成）计的是按期计付，不是一次性金额
        and _penalty_period(fields) == "无"
        and not _per_item_penalty(fields)  # 按笔 / 按次触发的不按一次性算（#306），见 interest_basis_field
    )


# 按笔 / 按次触发的违约金（「每笔款项逾期超过30日的」「甲方每次逾期付款超过30日的」「每期款项逾期超过15日的」）：
# 触发期限不是计算周期（_PER_ITEM_TRIGGER），但违约金可能每笔都要计一次，只算一笔会少算。律师确认前（#306）
# 不按一次性违约金算金额，也不套 LPR，计付标准留【待补充】交律师（开发口径，律师未明确）
# 没写天数门槛、按每一次 / 每一笔 / 每一期逾期计的同样归入（维护者决定）：「每逾期付款一次」「每逾期一笔」「每次逾期付款」
# 「每笔款项逾期的」「每期款项逾期的」「每逾期一期付款」。「自每笔 / 每期款项逾期之日起」只是起算点，不算；「每台设备
# 验收合格后30日内付款」「每期应付款为合同总价的20%」「每期付款前乙方开具发票」等没有逾期字样的付款安排、「每逾期付款的」
# （没有次 / 笔 / 期）也不算。带周期的「每逾期一期付款一日」按期计算的迹象处理（认不出），不走这里
_PER_TIME_PAY = r"(?:付款|支付|款项|货款|工程款|进度款)"
_PER_ITEM_PENALTY_RE = re.compile(
    rf"每{_PER_ITEM_TRIGGER}"
    rf"|(?<![自从起])每(?:{_DELAY_WORDS}|未付|未支付){_PER_TIME_PAY}?(?:[一1]|任何一|任一)?个?(?:次(?!性)|笔|期(?!限))"
    rf"|(?<![自从起])每(?:次(?!性)|笔|期(?!限))[^，,；;。]{{0,8}}?(?:{_DELAY_WORDS}|未付|未支付|未按)(?!之日|日起)"
)
_PER_ITEM_SRC = (
    "合同违约金按笔 / 按次触发（每一笔 / 每一次逾期即计违约金），系统不按一次性违约金计算金额，"
    "请律师按条款原文填写计付标准，待核实"
)


def _per_item_penalty(fields: dict) -> bool:
    """甲方违约条款（抽出的费率与条款原文里甲方违约金的分句，见 _own_sentence_parts）写着按笔 / 按次触发的期限。"""
    texts = [re.sub(r"\s+", "", _str_value(fields, "breach_interest_rate_text") or "")] + [
        part for parts in _own_sentence_parts(_str_value(fields, "breach_clause_text") or "") for part in parts
    ]
    return any(_PER_ITEM_PENALTY_RE.search(t) for t in texts)


def _unrecognized_standard_lpr(fields: dict, reason: str) -> dict:
    """
    违约条款写了具体计付标准、系统却没识别出费率或认不出计算周期：先按一年期 LPR 写，标待核实，出处带条款原文所在
    文件页码，提醒律师按原文核对（确认单（九）第 4 题选 C：「优先按照 LPR 输出，提示办案律师核实」）。
    """
    result = {
        "value": LPR_INTEREST_BASIS,
        "src": f"{reason}，按律师规则（确认单（九）第 4 题）先按一年期 LPR 写，待核实：请按条款原文核对计付标准",
        "channel": "text",
        # 合同确有约定标准：条款里的上限仍照合同写进诉请（确认单（八）第 3 题，#183 评审），见 penalty_cap_field
        "unrecognized_standard": True,
    }
    # 出处带条款所在文件与页码：src 里没写页码时用节点上的 page（#183 评审）；没有条款原文时用费率的出处
    key = "breach_clause_text" if _str_value(fields, "breach_clause_text") else "breach_interest_rate_text"
    return _with_cite(result, fields, key)


def _unrecognized_amount_only(fields: dict) -> bool:
    """
    计算周期认不出的违约条款写的是固定金额、不是比率：抽出的费率与条款原文（只看甲方违约金的分句，见
    _own_sentence_parts）都没有比率，至少一处有金额（「每迟付一个月支付违约金5000元」）。
    """
    texts = [_str_value(fields, "breach_interest_rate_text") or ""] + [
        part for parts in _own_sentence_parts(_str_value(fields, "breach_clause_text") or "") for part in parts
    ]
    return not any(_RATE_RE.search(t) for t in texts) and any(_YUAN_RE.search(t) for t in texts)


@_noting_plaintiff_only
def interest_basis_field(fields: dict) -> dict:
    """
    合同有甲方逾期付款的利率约定就用约定（待核实措辞），否则 LPR 常规话术。约定的比率看不出计算周期的，违约金、利息都
    先按一年期 LPR 写、标待核实，不照抄（确认单（九）第 4 题）。
    违约金为固定金额 / 一次性比例时不按利率计算（诉请直接写金额，见 penalty_amount_field）。
    """
    breach = _str_value(fields, "breach_interest_rate_text")
    is_penalty = _breach_is_penalty(fields)
    loan = loan_rate_reference(fields)
    if loan == LOAN_RATE_PLAIN:
        texts = (_str_value(fields, k) or "" for k in ("breach_interest_rate_text", "breach_clause_text"))
        if any(re.search(r"贷款基[准础]利率", re.sub(r"\s+", "", t)) for t in texts):
            # 基准 / 基础利率比照贷款利率写，律师没明确：标待核实，约定的上限照写
            return _unrecognized_standard_lpr(fields, "合同违约条款写的是贷款基准利率 / 基础利率，比照贷款利率处理（确认单（七）第 1 题未明确基准利率）")
        return {"value": LPR_INTEREST_BASIS, "src": _loan_rate_src(fields), "channel": "text"}
    if loan == LOAN_RATE_ADJUSTED:
        # 「同期贷款利率的1.5倍」「上浮30%」：律师规则只说直接按贷款利率的写 LPR，加成的写法交律师
        src = "合同约定在贷款利率上另有调整（上浮 / 下浮 / 倍数 / 另加比率），请律师按条款填写，不直接套用 LPR"
        if _loan_adjust_unsure(fields):
            src = (
                "合同违约条款提到贷款利率，又写有上浮 / 下浮 / 倍数 / 比率，系统判断不了后者是贷款利率的加成、甲方自己的费率，"
                "还是乙方违约的标准，请律师核对条款后填写，不直接套用 LPR"
            )
        return {"value": None, "src": src}
    if is_lump_sum_penalty(fields):
        return {
            "value": "不适用（违约金为固定金额或一次性比例，诉请直接写金额）",
            "src": "按律师规则：合同约定固定金额 / 一次性比例违约金，不按利率计算",
        }
    if is_daily_amount_penalty(fields):
        return {
            "value": "不适用（违约金按每日固定金额计算，诉请写金额与起算日）",
            "src": "按律师规则：合同约定按日计付的固定金额违约金，不按利率计算",
        }
    if is_penalty and _penalty_period(fields) == "无" and _per_item_penalty(fields):
        # 按笔 / 按次触发的违约金（#306 待律师确认）：不算一次性金额、不套 LPR，计付标准留【待补充】
        result = {"value": None, "src": _PER_ITEM_SRC}
        return _with_cite(result, fields, "breach_clause_text") if _str_value(fields, "breach_clause_text") else result
    if is_penalty and _penalty_period(fields) == "认不出":
        # 写着「每……日 / 周 / 月 / 年」或违约按期计算，系统却认不出确切周期或费率（#293）：不当一次性违约金算金额。
        # 每期固定金额（没有比率、只有金额）同下面按周 / 月 / 年计的固定金额，写法待律师确认，留【待补充】（补充答复 Q6）
        if _unrecognized_amount_only(fields):
            result = {
                "value": None,
                "src": "合同违约条款约定了固定金额，可能是按期计付（写有「每……日 / 周 / 月 / 年」「逾期一日……」等字样），"
                "但系统识别不出确切的计算周期，"
                "不自动填写，不按一次性违约金计算金额，不套用 LPR",
            }
            return _with_cite(result, fields, "breach_clause_text") if _str_value(fields, "breach_clause_text") else result
        # 写的是比率：先按一年期 LPR 写、标待核实，条款里的上限照写（确认单（九）第 4 题、（八）第 3 题，#330）
        return _unrecognized_standard_lpr(
            fields,
            "合同违约条款写有可能是按期计算的字样（如「每……日 / 周 / 月 / 年」「逾期一日……」），但系统识别不出确切的计算周期或费率",
        )
    # 下面按 _is_periodic_rate / _is_periodic_amount 判断，要靠上面「认不出」分支先返回：只有不带「每」的新写法对上费率 /
    # 金额的条款（_penalty_period 判「认不出」）在这里也会算作按期，出处会误写成「按日 / 周 / 月 / 年计」
    if is_penalty and not _is_periodic_rate(breach):
        clause = _str_value(fields, "breach_clause_text")
        if _is_periodic_amount(breach) or _is_periodic_amount(clause):
            # 按周 / 月 / 年计的每期固定金额（按日的已由 is_daily_amount_penalty 处理）：写法待律师确认（补充答复 Q6）
            return {"value": None, "src": "合同约定按期计付的固定金额违约金（如每月若干元），不自动填写，不套用 LPR"}
        # 条款按日 / 周 / 月 / 年计违约金，但费率没抽出来：先按 LPR 写、标待核实（确认单（九）第 4 题）
        return _unrecognized_standard_lpr(fields, "合同按日 / 周 / 月 / 年计违约金，但未识别出约定费率")
    rate_edited = is_lawyer_confirmed(fields.get("breach_interest_rate_text"))  # 律师填的违约利率照用
    if breach and not is_penalty and not rate_edited and _ratio_without_period(breach):
        return _unrecognized_standard_lpr(
            fields,
            f"合同约定了甲方逾期付款的计付标准（「{breach}」），但没带计算周期，或系统识别不出确切的计算周期（按日 / 周 / 月 / 年计）",
        )
    if breach:
        return {
            "value": breach,
            "src": "按律师规则：合同约定了甲方逾期付款利率，采用合同约定，待核实",
            "channel": "text",
        }
    if unread := _breach_unread(fields):
        return unread
    if SELLER_RATE_DROPPED_NOTE in str(_node(fields, "breach_interest_rate_text").get("src") or "") and (
        RATE_MARK_RE.search(_str_value(fields, "breach_clause_text") or "")
    ):
        # 抽出的利率出自乙方延迟交货、已去掉，而甲方逾期付款的句子另写了利率（#130 评审）：先按 LPR 写、标待核实
        return _unrecognized_standard_lpr(fields, "合同甲方逾期付款条款另有利率约定，但未识别出费率")
    clause = _str_value(fields, "breach_clause_text") or ""
    if clause:
        # 违约条款原文已抽到、利率字段却是空的（#175 评审）。出处带原文所在文件页码，律师能直接找到条款；
        # 有页识别失败时一并写明：条款跨页，计付标准可能就在那一页（#406 评审）
        failed = page_failures(_node(fields, "breach_interest_rate_text").get("src"))
        tail = f"；{failed}，计付标准可能写在没读到的页" if failed else ""
        if _CLAUSE_STANDARD_RE.search(clause):
            # 原文写了具体计付标准（「十分之一」「万分之三」「5%」「每日100元」），只是没抽成利率：
            # 先按 LPR 写、标待核实（确认单（九）第 4 题）
            return _unrecognized_standard_lpr(fields, "合同甲方逾期付款条款写有具体计付标准，但未识别出费率" + tail)
        # 原文没写具体标准（「应支付逾期付款利息」「利率由双方另行协商」）：按常规话术写 LPR（#130），标待核实
        return _with_cite(
            {
                "value": LPR_INTEREST_BASIS,
                "src": f"常规话术（合同甲方逾期付款条款未写具体计付标准，按一年期 LPR，待核实）{tail}",
                "channel": "text",
            },
            fields,
            "breach_clause_text",
        )
    return {
        "value": LPR_INTEREST_BASIS,
        "src": f"常规话术（合同未约定甲方逾期付款利率）{_breach_toc_note(fields)}",
        "channel": "text",
    }


# 「不超过30日」「不超过30（三十）日」「不超过一年」是期限，不是限额
_WITHIN_PERIOD_RE = re.compile(rf"不得?超过{_PERIOD_QTY}{_QTY_NOTE}?个?(?:自然|日历|工作)?{_PERIOD_UNIT}")
# 提到上限的说法，比 _CAP_PHRASE_RE 宽（「最高限额为」「不得高于」「以LPR的4倍为限」）：认出来但取不了的留给律师，不悄悄漏
_LIMIT_HINT_RE = re.compile(rf"{_CAP_PHRASE_RE.pattern}|为限|最高|不[得应]?(?:高于|超出)|以内")
# 限额里的数：一个比率或金额（可用中文大写）+ [为限 / 整] + [只有数字的括注：「（5%）」「（大写：伍万元整）」]
_LIMIT_NUM = rf"(?:{_STANDARD_RE.pattern}|[{_CN_NUM}万]+元)(?:为限|整)?(?:[（(][\d,，.%％‰¥￥:：即大写人民币分之{_CN_NUM}万元圆整]+[）)])?"
# 一个限额：[每日 / 累计 / 总额] + 最高不超过 / 以 + 「合同总价的」等 + 数，原样照写
_LIMIT = rf"(?:每[日天])?(?:累[计积]|总额)*(?:(?:最高)?不得?超过|最高为|上限为|以)(?:[^\d元按（(]|（含税）)*?{_LIMIT_NUM}"
# 限额前面丢掉也不改变意思的字：「甲方逾期付款违约金总额不超过……」；「当期违约金」「每日违约金」「工期延误违约金」不在其中
_LIMIT_LEAD = rf"[\d.、]*(?:[但是并且该此的按]|[上前]述|{_DEFENDANT_SIDE}|逾期付款|违约金|利息|金额)*"
_WHOLE_LIMIT_RE = re.compile(rf"{_LIMIT_LEAD}({_LIMIT})[）)】\]]?(?:的?(?:标准|利息|违约金))*(?:(?:支付|计)\D*)?")  # 整个分句就是一个限额
_PAYING = r"付款|付清|货款|款项|支付(?![^，]*(?:违约金|工资|(?<!安装)费))"  # 付合同款；支付违约金、工资、仓储费等不算
# 说的是逾期付款：没有按时付合同款（「逾期付款」「未按约定的时间支付」「拖欠」），或每逾期一日按欠付的钱计（「按应付未付款项」）。
# 「逾期提货应支付仓储费」「逾期退还预付款」「逾期交货的违约金从货款中扣除」不算
_LATE_PAYMENT_RE = re.compile(
    rf"(?<![按付从])(?:{_DELAY_WORDS}|未能?按?|不能?按)[^，应每按从退返]*?(?:{_PAYING})"
    rf"|拖欠(?![^，]*工资)|每(?:{_DELAY_WORDS}).*?按[^，]*?(?:欠|未付|逾期金额)|一方(?:{_DELAY_WORDS})履行"
)


def _limits_in(text: str) -> str | None:
    """
    一段文字写的限额，原样取出（「每日最高不超过1000元」），几个用逗号连起来，写在括号里的去掉括号。有限额说法却不能整个分句
    取干净的（与费率连写、金额分档的门槛、「1,5万元」）返回 None，不猜；没有限额说法返回空串。
    """
    text = _WITHIN_PERIOD_RE.sub("", text)
    # 含限额的括号按逗号切开，右括号由 _WHOLE_LIMIT_RE 去掉
    text = re.sub(rf"[（(【\[](?=[^（(）)]*?(?:{_LIMIT_HINT_RE.pattern}))", "，", text)
    parts = [p for ps in _sentence_parts(text) for p in ps if _LIMIT_HINT_RE.search(p)]
    limits = [_WHOLE_LIMIT_RE.fullmatch(p) for p in parts]
    return "，".join(m.group(1) for m in limits if m) if all(limits) else None


def _limits_in_clause(clause: str) -> str | None:
    """
    条款原文里甲方逾期付款违约金的限额，返回同 _limits_in。按整句（分号、句号切开）看：说逾期付款、没说乙方的，取；没写谁违约、前面也
    都只说逾期付款的，取；只说乙方的，不取；其余（两方都有、甲方其他违约、没写谁的交货等）和不止一句的，分不清，返回 None。
    """
    own, other_before = [], False
    for parts in _sentence_parts(_WITHIN_PERIOD_RE.sub("", clause)):
        # 没提到钱的是数量（「日均不超过3台」），不是限额
        limits = [p for p in parts if _LIMIT_HINT_RE.search(p) and re.search("最高|累计|欠款|分之|[元价金额%％‰]", p)]
        # 只看到最后一个限额为止：后面写的（「逾期超过30日的，乙方有权解除合同」）不影响它归谁
        sentence = "，".join(parts[: parts.index(limits[-1]) + 1] if limits else parts)
        # 收款方（「向乙方支付」「拖欠乙方」）、权利人（「乙方有权收取」）不算说到这一方
        party = rf"(?<![{_PAYEE_MARKS}付欠])(?:%s)(?!有权|可)"
        plaintiff, defendant = (re.search(party % side, sentence) for side in (_PLAINTIFF_SIDE, _DEFENDANT_SIDE))
        # 一句里连写几种违约的，限额跟最后一种走：后面另有「……的，」，或前一种的费率写完又写「每……」「逾期……」「未……」（「每日不低于……」是限额，不算）
        last = re.sub(rf"^.*(?:，(?=[^，]*的，)|(?:{_STANDARD_RE.pattern})[^，]*，(?=.*(?:每|未|{_DELAY_WORDS})[^，超限低]*，))", "", sentence)
        if not plaintiff and (_LATE_PAYMENT_RE.search(last) or not other_before and re.match(rf"{_LIMIT_LEAD}(?:{_LIMIT}|每[日天])", sentence)):
            own += ["，".join(limits)] if limits else []
        elif limits and (not plaintiff or defendant or _LATE_PAYMENT_RE.search(sentence)):
            return None
        else:
            other_before = True
    return _limits_in("，".join(own)) if len(own) < 2 else None


@_noting_plaintiff_only
def penalty_cap_field(fields: dict) -> dict:
    """
    诉请括号「……计至实际付清之日止」后补写合同约定的上限（律师诉状写「……止，最高不超过安装费总额的10%」）。
    按合同约定费率计付，或写了计付标准、先按 LPR 写的（确认单（九）第 4 题）才写；照写比例，不换算成金额（（八）第 3 题）。
    先看条款原文，没有才看抽出的费率自带的限额；有上限却取不干净、分不清归谁的留给律师。
    """
    absent = "诉请没有另写上限" if _clause_dropped(fields) else "合同违约条款未识别到上限，或不按合同费率计算"
    none = {"value": "", "src": _breach_contract_unread(fields) or absent}
    unrecognized_standard = bool(_node(fields, "interest_rate_basis").get("unrecognized_standard"))
    keys = ("interest_rate_basis", "breach_interest_rate_text", "breach_clause_text")
    basis, rate, clause = (re.sub(r"\s+", "", _str_value(fields, k) or "") for k in keys)
    plain_lpr = basis == LPR_INTEREST_BASIS and not unrecognized_standard
    if not basis or plain_lpr or is_lump_sum_penalty(fields) or is_daily_amount_penalty(fields):
        return none
    written = basis if _limits_in(basis) is None else _limits_in(basis)  # 计算标准里已写着的限额不重复，只看条款里还有没有别的
    limits = _limits_in_clause(clause.replace(written, ""))
    if limits != "" and written not in clause:  # 与原文对不上，分不清是不是同一个；律师改的以律师为准
        limits = "" if is_lawyer_confirmed(fields.get("interest_rate_basis")) else None
    elif limits == "" and not written:
        limits = _limits_in(rate)
    if limits is None:
        return {"value": None, "src": "合同约定了上限，但写法无法完整识别，请律师填写整句（如「最高不超过……」）"}
    if not limits:
        return none
    note = "（计付标准先按一年期 LPR 写），待核实：请按条款原文核对" if unrecognized_standard else "，待核实"
    return {"value": f"，{limits}", "src": f"按合同违约条款约定的上限{note}", "channel": "text"}


# 违约金金额：「人民币5000元」「5,000.00元」「1.5万元」；比例：「合同总价的10%」「欠款的5%」
_PENALTY_YUAN_RE = re.compile(r"([0-9][0-9,，]*(?:\.\d+)?)\s*(万)?\s*元")
_PENALTY_RATIO_RE = re.compile(
    r"(合同总价款?|合同总额|合同价款|合同金额|总价款?|欠款|未付款项?|逾期付款金额|逾期款项?|"
    r"应付未付(?:款项|金额)?)(?:金额)?的?\s*(\d+(?:\.\d+)?)\s*[%％]"
)
_UNPAID_BASES = ("欠款", "未付款", "逾期", "应付未付")
_ANY_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[%％]")
# 上下限 / 封顶等附加条件：只按单一标准算会出错，交律师（#36 复审）。
# 分档（「30日内5%，超过30日10%」）会出现多个比例 / 金额，由下面的计数拦下；
# 「逾期超过30日」单独出现只是触发期限，不算分档
_PENALTY_LIMIT_RE = re.compile(
    r"最高|最低|不超过|不高于|不低于|不少于|上限|下限|封顶|为限|累计|分别"
)


def _ratio_base_key(base_word: str) -> str:
    """比例的计算基数归为两类：未付金额 / 合同总价（「合同总价」「合同总价款」是同一基数）。"""
    return "unpaid_amount" if base_word.startswith(_UNPAID_BASES) else "total_amount"


def _penalty_ambiguity(text: str) -> str | None:
    """
    违约金条款不是单一可确定标准时返回原因；单一固定金额或单一比例返回 None。
    确认单（四）第 1 题只覆盖单一金额 / 单一比例，其余交律师（#36 复审：按「基数 + 比例」比较是否分档）。
    """
    if _PENALTY_LIMIT_RE.search(text):
        return "条款含上限 / 下限或分档等附加条件"
    # 按「基数 + 比例」比较完整标准：「欠款的5%」与「合同总价的5%」是两档，不能只按 5 去重；
    # 利率摘录与条款原文重复写同一标准时，归一后是同一项，不算分档
    standards = {
        (_ratio_base_key(m.group(1)), float(m.group(2)))
        for m in _PENALTY_RATIO_RE.finditer(text)
    }
    if len(standards) > 1:
        return "条款出现多个计算标准（可能分档）"
    pcts = {float(p) for p in _ANY_PERCENT_RE.findall(text)}
    yuans = {
        float(num.replace(",", "").replace("，", "")) * (10000 if wan else 1)
        for num, wan in _PENALTY_YUAN_RE.findall(text)
    }
    if len(pcts) > 1 or len(yuans) > 1:
        return "条款出现多个比例或金额（可能分档）"
    if pcts and yuans:
        return "条款同时出现比例与金额"
    if pcts and not _PENALTY_RATIO_RE.search(text):
        return "条款写了比例，但计算基数无法识别"
    return None


def _penalty_from_ratio(fields: dict, text: str) -> tuple[float, str] | None:
    m = _PENALTY_RATIO_RE.search(text)
    if not m:
        return None
    base_word, pct = m.group(1), float(m.group(2))
    base_key = _ratio_base_key(base_word)
    # 「欠款的X%」按本次诉请的欠款算（质保金未到期时只含已到期部分，#138）
    base = claim_amount_value(fields)[0] if base_key == "unpaid_amount" else parse_amount(
        _node(fields, base_key).get("value")
    )
    if base is None:
        return None
    label = "未付金额" if base_key == "unpaid_amount" else "合同总价"
    note = f"按条款「{base_word}的{pct:g}%」计算：{label} {_plain_number(base)} × {pct:g}%"
    return round(base * pct / 100, 2), note


def _penalty_fixed(text: str) -> float | None:
    """条款里只出现一个金额时取它；出现多个（如分档违约金）分不清，不猜。"""
    hits = {
        float(num.replace(",", "").replace("，", "")) * (10000 if wan else 1)
        for num, wan in _PENALTY_YUAN_RE.findall(text)
    }
    return hits.pop() if len(hits) == 1 else None


@_noting_plaintiff_only
def penalty_amount_field(fields: dict) -> dict | None:
    """
    固定金额 / 一次性比例违约金的金额（律师确认单（四）第 1 题）：条款写明金额的照抄，
    写比例的按审批表合同总额或本次诉请金额（「欠款的X%」，未到期质保金不算）算出；一律标待核实，提醒办案律师核对。算不出时留【待补充】。
    不是这类违约金时不派生。
    """
    if is_daily_amount_penalty(fields):
        return _daily_penalty_amount(fields)
    if not is_lump_sum_penalty(fields):
        return None
    text = "；".join(
        t
        for t in (
            _str_value(fields, "breach_interest_rate_text"),
            _str_value(fields, "breach_clause_text"),
        )
        if t
    )
    reason = _penalty_ambiguity(text)
    if reason:
        return {
            "value": None,
            "src": f"合同约定一次性违约金，但{reason}，系统不自动计算，请律师填写",
        }
    ratio = _penalty_from_ratio(fields, text)
    if ratio:
        amount, note = ratio
        return {
            "value": amount,
            "src": f"按律师规则：一次性比例违约金，{note}，待核实",
            "channel": "text",
        }
    fixed = _penalty_fixed(text)
    if fixed is not None:
        return {
            "value": fixed,
            "src": "按律师规则：合同约定固定金额违约金，照抄约定金额，待核实",
            "channel": "text",
        }
    return {
        "value": None,
        "src": "合同约定固定金额 / 一次性比例违约金，但未能确定金额，请律师填写",
    }


# ── 按日计付的固定金额违约金（补充答复 Q6）───────────────────────────────────
# 诉请写「支付违约金¥X元（自A起，按照每日N元计至实际付清之日止，暂计至B）」：
#   A = 按付款条件推定的起算日（付款期限届满的次日）；B = 生成起诉状当日；
#   X = 每日金额 × A 至 B 的天数（头尾都算）。A、X 一律标待核实。
# 只处理按「日 / 天」计的固定金额；按月 / 年计的仍留【待补充】。
# 与计算周期共用「每 + 动词 / 宾语」的写法（「每延误一日」「每逾期付款一日」「每逾期一（1）日」，PR #316 评审）；
# 用来核对与金额同一分句的周期（_tied_periods）是不是按一日计。按日只认「一日」，所以数量与括注都只取「一 / 1 / 壹」，
# 不复用 _PERIOD_QTY / _QTY_NOTE（「每逾期两日」不是按日）
_ONE = r"(?:一|1|壹)"
# 不带「每」的按期写法只认「100元/d」为按日（#319）；「逐日」「按逾期天数」「以日为单位」「一日一计」+ 固定金额
# 不按日累计（未必是金额的计算周期，见 _accrual_forms），按期计付的固定金额留【待补充】（PR #321 评审）
_DAILY_RE = re.compile(
    rf"{_PER_PREFIX}{_ONE}?(?:[（(]{_ONE}[)）])?[日天]|按[日天]"
    rf"|元\s*[/／]\s*(?:[日天]|[dD](?![a-zA-Z]))|元\s*每\s*[日天]"
)
_CN_TZ = timezone(timedelta(hours=8))
# 付款期限：「验收合格后30日内」「验收合格之日起两个月内」「验收合格后30个工作日内」
_DUE_AFTER_ACCEPTANCE_RE = re.compile(
    r"验收合格(?:之日)?(?:后|起)的?\s*([0-9]+|[零一二两三四五六七八九十百]+)\s*个?\s*"
    r"(工作日|日历日|自然日|日|天|月)内?"
)
# 条款里任何「N 日 / N 天 / N 个月 / N 个工作日」期限（不论写在哪个付款节点）
_DEADLINE_RE = re.compile(
    r"(?:[0-9]+|[零一二两三四五六七八九十百]+)\s*个?\s*(?:工作日|日历日|自然日|日|天|月)"
)
# 质保期：「二年」「2年」「24个月」「贰年」；数字中间有空白时整段取出，能不能接成一个数由 _period_months 判断；
# 大写数字先用 CN_UPPER 换成普通中文数字。字符集要全：认不出的数（「廿四」）也整段取出、按读不出处理，不只读后半截
_CN_DIGIT = "[〇零一二两三四五六七八九十百千廿卅]"
_CN_PERIOD = f"{_CN_DIGIT}+"
_PERIOD_NUM = rf"(?:\d+|{_CN_PERIOD})"  # 期限里的数，阿拉伯数字或中文数字
_PERIOD_TEXT_RE = re.compile(
    rf"([第.．]\s*)?(\d+(?:\s+\d+)*|{_CN_PERIOD}(?:\s+{_CN_PERIOD})*)\s*个?\s*(年|月)"
)
# 不是单写几年或几个月的（#432）：有年有月、两段相加、带「半」（含「一个年度半」）、带小数（含「1. 5年」），或后面还接着零头（「1年零15天」「1年6个」）
_PERIOD_REMAINDER = rf"度?[零又加另]?{_PERIOD_NUM}(?:[天日周个]|$)"
_COMBINED_PERIOD_RE = re.compile(
    rf"年.*月|月.*年|[\d年月].*[加再延+＋].*[年月]|[年月]度?半|半个?[年月]|\d[.．]\d+个?[年月]"
    rf"|(?<![\d.．])\d+\s*[.．]\s*[5５]年|点{_CN_PERIOD}年|[年月]{_PERIOD_REMAINDER}", re.DOTALL
)
# 其中认得的写法：「一年六个月」「一年零六个月」「一年半」「1.5年」「半年」，以及重复写一遍用的「一年」「两个年度」「12个月」
_PERIOD_FORM_RE = re.compile(
    rf"(\d+|{_CN_PERIOD})个?(?:(年半(?![个年月数价])|[.．][5５]年)|年(?:([零又加另]?)(\d+|{_CN_PERIOD})个?月)?)"
    rf"|(\d+|{_CN_PERIOD})个?月|半年"
)
# 紧挨在期限前面的「质保期为」「质保月数：」「质保期自电梯验收合格之日起」
_PERIOD_TITLE = r"(?:质保|保修)(?:期限?|年限|[年月]数)?[为是共:：]*"
# 「自」与「验收」之间除日期外不能有数字和年、月：「自移交后二年验收后一整年」的 12 个月不是质保期
_ACCEPTED_FROM = (
    rf"(?:(?:自(?:\d{{4}}年\d+月\d+日)?(?:(?!{_CN_DIGIT})[^\d年月保期，,。；;#]){{0,20}})?验收(?:合格)?(?:之日)?[后起])?"
)
# 数字与「年 / 月」之间带修饰词的期限：「两质保年度」「24个自然月」（#456），去掉修饰词再读。只在整个字段就是这一段期限时才认，
# 后面最多带一个括注、一句返还期限：「质保期为自验收合格之日起24个自然月（两年）」「24个自然月，期满后1个月内返还」。
# 还写了别的（试运行期、保养、另一段期限）就不认，免得把顺带提到的当成质保期。「自然年」可能指日历年，不认
_PERIOD_WORDS = r"(?:完整的?|整|质保|保修|(?:自然|日历)(?=月))+"
_WORDED_PERIOD_RE = re.compile(
    rf"(?:{_PERIOD_TITLE})?{_ACCEPTED_FROM}"  # 质保期为自验收合格之日起
    rf"({_PERIOD_NUM}个?){_PERIOD_WORDS}"  # 24个自然
    rf"([年月]度?(?:[（(]即?{_PERIOD_NUM}个?[年月]度?[）)])?)"  # 月（两年）
    r"((?:[，,；;]?(?:(?:质保|保修)期?)?[期届]满(?:之日)?[后起]的?"  # ，期满后；返还期限只认几天、一个数字的月（含「十个月」，不含「10个月」）
    rf"(?:(?:{_PERIOD_NUM}[日天]|(?:\d|{_CN_DIGIT})个?月)内?)?(?:无息)?(?:返还|退还|支付|付清|结清)(?:质保金)?)?)。?"
)
# 「1·5年」「1,5年」：小数点认错，还是「1、5年」，分不清（#456）；「1、5年」「2，24个月」的数字是序号，照读
_ODD_POINT = r"(?:\d\s*[·•・‧]\s*\d+\s*个?\s*[年月]|(?<![\d.．])\d+\s*[,，]\s*[5５]\s*年)"
_ODD_POINT_RE = re.compile(_ODD_POINT)
# 认得的第一处期限（#）前面还有没认出来的期限，或这一处不是期限（#456）：不能只读它，按读不出处理。
# 没认出来的：「两周年度」「一个质保年度内」（数字在前）、「质保年度两个」（数字在后）、「至次年同期」；
# 「每两个自然月」是频率，「2 质保年限」「2质保年度：」是带序号的标题，「两质保年度（24个月）」是同一期限写两遍，照常放过
_UNREAD_PERIOD = (
    rf"(?<!每)(?:(?<!\d)\d+|(?<!{_CN_DIGIT}){_CN_PERIOD})(?:个[^，,。；;：:#日次当每按]{{0,6}}|个?(?:周|自然|{_PERIOD_WORDS}))"
    r"[年月](?!度?数?[为是:：]+#|度?[（(]即?#度?[）)]|[限份费]|期(?!满))"
    rf"|(?<![次当每])[年月]度?[为是:：]?{_PERIOD_NUM}个|[至到]次年|次年同"
)
# 这一处前面直接写着「质保 / 质保期 / 质保年限 / 质保期自验收合格之日起」的（「前两个质保年度免费，质保期三年」），前面没认出来的只是顺带提到，照读；
# 没直接写着、后面却写着「质保两质保年度」的（「半年内免费，质保两质保年度」），不读这一处。
# 「第一年」是第几年；「2个月起24个月」的 2 个月是起算点，「二年起算，每一年……」不是
_UNREAD_LEAD_RE = re.compile(
    rf"^(?![^#]*{_PERIOD_TITLE}{_ACCEPTED_FROM}#(?![内后]))[^#]*?(?:{_UNREAD_PERIOD}|#.*{_PERIOD_TITLE}{_PERIOD_NUM}个?{_PERIOD_WORDS}[年月])|^[^#]*?(?:第#|#起(?!算).*#)"
)
# 「2025年8月1日」「2025年8月」「次年7月31日」
_DATE = r"(?:\d{4}|[次当每])\s*年\s*\d+\s*月(?:\s*\d+\s*日)?"


def _today() -> date:
    """起诉状生成当日（北京时间）；单独成函数便于测试固定日期。"""
    return datetime.now(_CN_TZ).date()


def _add_months(d: date, months: int) -> date:
    year, month = divmod(d.month - 1 + months, 12)
    year += d.year
    day = min(d.day, calendar.monthrange(year, month + 1)[1])
    return date(year, month + 1, day)


def _is_daily_amount(text: str | None) -> bool:
    """按日计的固定金额：与金额同一分句的计算周期是按日（#293：「双方每日对账，……支付违约金5000元」不算）。"""
    return bool(
        text
        and not _RATE_RE.search(text)
        and any(_DAILY_RE.fullmatch(p) for p in _tied_periods(text, _YUAN_RE))
    )


def is_daily_amount_penalty(fields: dict) -> bool:
    """违约金按「每日 N 元」计付（不是比率），律师没改过计算标准。"""
    fields = _usable_breach(fields)
    if is_lawyer_confirmed(fields.get("interest_rate_basis")) or not _breach_is_penalty(fields):
        return False
    breach = _str_value(fields, "breach_interest_rate_text")
    clause = _str_value(fields, "breach_clause_text")
    if _is_periodic_rate(breach) or _is_periodic_rate(clause):
        return False
    return _is_daily_amount(breach) or _is_daily_amount(clause)


def _debt_is_retention(fields: dict) -> bool:
    """诉请的欠款就是审批表的未付质保金。"""
    unpaid = parse_amount(_node(fields, "unpaid_amount").get("value"))
    retention = parse_amount(_node(fields, "retention_unpaid_amount").get("value"))
    return bool(unpaid and retention and abs(unpaid - retention) <= 0.01)


def needs_warranty_period(fields: dict) -> bool:
    """
    按需 OCR 是否还要找质保期：欠款是质保金、质保期没从合同读到（缺失，或取自审批表引述，#366），且违约金可能按每日
    固定金额计（违约条款还没读到，或已确认按日计）——这时起算日要用验收日 + 质保期推算（补充答复 Q6）。
    其他情形不为取自引述的质保期多识别页：读到就换成合同的，没读到保留引述、标待核实。
    为真时 `nodes.ocr_augment_node` 把质保期列为扫描合同的 OCR 目标、找到才停（`nodes._ocr_targets`）；
    页数用完、识别失败仍没读到时质保期出处写明原因（`nodes._mark_clauses_unread`）。
    """
    has_period = _str_value(fields, "warranty_period") and not _node(fields, "warranty_period").get("quoted")
    if has_period or not _debt_is_retention(fields):
        return False
    no_breach = not (
        _str_value(fields, "breach_interest_rate_text")
        or _str_value(fields, "breach_clause_text")
    )
    return no_breach or is_daily_amount_penalty(fields)


def _daily_rate(fields: dict) -> float | None:
    """每日金额：条款只写了一个金额、没有上限 / 分档等附加条件时才取。"""
    fields = _usable_breach(fields)
    text = "；".join(
        t
        for t in (
            _str_value(fields, "breach_interest_rate_text"),
            _str_value(fields, "breach_clause_text"),
        )
        if t
    )
    if _penalty_ambiguity(text):
        return None
    return _penalty_fixed(text)


def _penalty_start(fields: dict) -> tuple[date | None, str]:
    """
    违约金起算日 = 欠款付款期限届满的次日：
      欠款是质保金 → 最晚验收合格日 + 质保期 + 质保金返还期限，再加一天（律师例：2023-11-19 验收、
      保修二年、质保期满后无息返还 → 2025-11-20 起算）；返还条件读不清时不推算，见 _retention_due；
      否则按付款条款「验收合格后 N 日 / N 个月内」→ 最晚验收合格日 + N，再加一天。
    按工作日计、条款里有多个不同期限、缺验收日期等推不出时返回 None 和原因。
    （补充答复 Q6；多节点、前置条件的判断见 #37 复审。）
    """
    acc = parse_date(_str_value(fields, "acceptance_latest_date"))
    if acc is None:
        return None, "缺最晚验收合格日期，无法推定起算日"
    accepted = date(*acc)
    if _debt_is_retention(fields):
        return _retention_due(fields, accepted)
    clause = _str_value(fields, "payment_clause_text") or ""
    # 只处理「整个付款条款只有一个付款节点，且就是验收合格后 N 日 / 月内」的情况：
    # 按整条条款数付款动作、期限和比例（逗号连接的多期付款也算多个节点），多于一个就不推算；
    # 移交 / 结算 / 发票等前置条件写在条款任何位置（包括单独成句）也不推算（#37 复审）
    if _PREREQUISITE_RE.search(clause):
        return None, "付款条件还含移交 / 结算等前置条件，系统不推算，请律师填写起算日"
    if (
        len(_PAY_VERB_RE.findall(clause)) != 1
        or len(_DEADLINE_RE.findall(clause)) != 1
        or len(set(_ANY_PERCENT_RE.findall(clause))) > 1
    ):
        return None, "付款条款有多个付款节点或未找到付款节点，无法确定本次欠款的期限，请律师填写起算日"
    terms = {(_cn_int(n), unit) for n, unit in _DUE_AFTER_ACCEPTANCE_RE.findall(clause)}
    if any(unit == "工作日" for _, unit in terms):
        return None, "付款期限按工作日计，系统不推算，请律师填写起算日"
    if len(terms) != 1:
        return None, "付款条款中未找到唯一的「验收合格后 N 日 / 月内」期限，请律师填写起算日"
    (n, unit), = terms
    if not n:
        return None, "付款期限的天数无法识别，请律师填写起算日"
    due = _add_months(accepted, n) if unit == "月" else accepted + timedelta(days=n)
    label = f"{n}个月" if unit == "月" else f"{n}日"
    return due + timedelta(days=1), (
        f"最晚验收合格日 {accepted.isoformat()} + 付款期限「验收合格后{label}内」的次日"
    )


_PAY_VERB_RE = re.compile(r"支付|付清|付款|付至|付\s*\d|付剩余|付余款|返还|结清")
_PREREQUISITE_RE = re.compile(r"移交|结算|审计|发票|竣工|准运|备案")
# 质保期的起算点不是验收合格时（「自交付使用之日起」等），按验收日算会错
_NON_ACCEPTANCE_START_RE = re.compile(r"交付|使用|移交|竣工|安装完成|签收|开具|备案")
# 质保金返还期限：「质保期满后30日内返还」「质保期届满之日起两个月内」
_RETENTION_GRACE_RE = re.compile(
    r"质保期(?:满|届满|结束)(?:之日)?(?:后|起)的?\s*([0-9]+|[零一二两三四五六七八九十百]+)\s*个?\s*"
    r"(工作日|日历日|自然日|日|天|月)内?"
)
_RETENTION_DUE_RE = re.compile(r"质保期(?:满|届满|结束)")
# 返还动作：条款里根本没写返还 / 支付，读不出返还条件
_RETENTION_PAY_RE = re.compile(r"返还|退还|支付|付清|结清|付")
# 质保期起算点的写法（「自工程竣工验收合格之日起」）：说的是质保期从哪天算，不是返还条件
_START_POINT_RE = re.compile(r"[自从][^，,。；;]{0,30}?之日起(?:计算|计)?")
# 起算点不是验收合格（交付使用、移交等）时按验收日算会错
_NON_ACCEPTANCE_POINT_RE = re.compile(r"交付|使用|移交|安装完成|签收|开具|备案")
# 质保期本身（「质保期24个月」「质保期为二年」）不是返还期限
_PERIOD_STATEMENT_RE = re.compile(
    r"(?:质保|保修)期限?(?:为|是)?\s*(?:[0-9]+|[零一二两三四五六七八九十贰叁]+)\s*个?\s*(?:年|月)"
)
# 已解析的返还期限：须紧跟「质保期满」（「质保期满，经甲方确认后十五日内」不算）
_RETENTION_GRACE_AT_DUE_RE = re.compile(
    r"质保期(?:满|届满|结束)(?:之日)?(?:后|起)的?\s*(?:[0-9]+|[零一二两三四五六七八九十百]+)\s*个?\s*"
    r"(?:工作日|日历日|自然日|日|天|月)内?"
)
_TIME_UNIT_RE = re.compile(r"[年月日天周季]|星期")
# 质保金返还特有的前置条件（付款条款共用的移交 / 结算 / 发票之外）
_RETENTION_PREREQ_RE = re.compile(r"确认|审核|审批|申请|考核|无质量问题|无遗留问题")


def _retention_condition_text(clause: str) -> str:
    """去掉质保期起算点写法后的条款：前置条件、未解析期限都在整条条款上检查（#37 复审）。"""
    return _START_POINT_RE.sub("", clause)


def _retention_unparsed_deadline(clause: str) -> bool:
    """
    整条质保金条款里，除质保期本身和紧跟「质保期满」的已解析期限外还有时间字样
    （「一年内」「返还应在30日内完成」「经甲方确认后十五日内」）时返回 True：
    不能因为正则没认出就当作期满即返还（#37 复审）。
    """
    rest = _PERIOD_STATEMENT_RE.sub("", _retention_condition_text(clause))
    rest = _RETENTION_GRACE_AT_DUE_RE.sub("质保期满", rest).replace("之日", "")
    return bool(_TIME_UNIT_RE.search(rest))


def _warranty_src(fields: dict) -> str:
    """质保期的出处（抽取时在里面注明起算点），去掉末尾的提醒：其中的文件名（如《移交单》）不是起算点。"""
    return str(_node(fields, "warranty_period").get("src") or "").split(UNKNOWN_MATERIAL_LEAD)[0]


def _combined_months(text: str) -> int | None:
    """
    「一年六个月」「一年半」「1.5年」「半年」折成月数（#432）；同一期限写两遍的（「一年（12个月）」）不相加。只认
    _PERIOD_FORM_RE 的几种写法，各处折出来相同才采用，其余返回 None。
    """
    compact = re.sub(r"\s", "", text)
    rest = _PERIOD_FORM_RE.sub("#", compact)
    # 还剩别的年、月、「半」；「次月」「当年」「每个月」「年限」「年检」「年度」不是期限，「两个年检周期」是
    counted = rf"(?:\d|{_CN_PERIOD})[个整][^，。；;,#日次当每按]{{0,5}}年"
    other = re.search(rf"(?<![次当每按])(?<!每个)[年月](?![限检度])|半|{counted}", rest)
    # 期限只是一段话的后半截（「第一年」「每半年」「次年8月」「1+1年」），后面还有零头，或几处相加
    partial = re.search(rf"[第点.．上下个大每前加+＋]#|年度?#|#{_PERIOD_REMAINDER}|#.*(?:加(?!装)|[再延+＋]).*#", rest)
    spaced = re.search(rf"[\d.．]\s+[\d.．]|{_CN_PERIOD}(?<!零)\s+{_CN_PERIOD}", text)  # 数字中间有空白
    if _UNREAD_LEAD_RE.search(rest) or other or partial or spaced:
        return None
    # 有连接字的是相加，「一年零12个月」这类 12 个月以上的分不清；没有连接字的「一年12个月」当成写了两遍，两个数须相同
    found: set[int] = set()
    for years, half, joint, extra, months in _PERIOD_FORM_RE.findall(compact):
        whole = _cn_int(years or "零")
        part = 6 if half or not (years or months) else _cn_int(extra or months or "零")
        if whole is None or whole > 99 or part is None or (joint and part >= 12):  # 「2025年6月」是日期
            return None
        found |= {whole * 12, part} if whole and part >= 12 else {whole * 12 + part}
    return found.pop() or None if len(found) == 1 else None


def _period_months(text: str) -> tuple[int | None, str]:
    """
    期限折成月数（二年 = 24），返回 (月数, 说明)；读不出时月数为 None，分不清的另有说明。
    不是单写几年或几个月的见 _combined_months，认不出就按读不出处理、由律师核对，不取其中一段。
    数字中间断行或夹空格（#407）：去掉空白是一个两位的月数就接上（「2\\n4个月」是 24 个月）；其余（年数、接出来不是两位数、
    前面是「第」或小数点）分不清是断开的一个数还是两个数，按读不出处理、由律师核对，不取后一段。
    认得的期限前面还有没认出来的期限（「两周年度，期满后一个月内返还」），或「年」前面是年份的（#456），同样不取。
    带修饰词的（「24个自然月」）只在整个字段就是这一段期限时才读，见 _WORDED_PERIOD_RE。
    """
    unclear = None, "质保期里有几段期限、小数或日期，分不清一共多久"
    text = text.translate(CN_UPPER)
    plain = _PERIOD_TEXT_RE.search(text)
    lead_text = text[: plain.end()] if plain else text  # 到第一处「数字 + 年 / 月」为止
    if _ODD_POINT_RE.search(lead_text):
        return unclear
    if worded := _WORDED_PERIOD_RE.fullmatch(re.sub(rf"(?<!\d)(?<!{_CN_DIGIT})\s|\s(?!\d|{_CN_DIGIT})", "", text)):
        if not _combined_months(worded[1] + worded[2]):  # 括注与前面不一致：「24个自然月（12个月）」
            return unclear
        text = "".join(worded.groups())
    dated = re.search(_DATE, text)  # 「二年（自2025年8月1日至……止）」：期限后面的日期不看
    if dated and _PERIOD_FORM_RE.search(re.sub(r"\s", "", text[: dated.start()])):
        text = re.sub(_DATE, "，", text)
    if _COMBINED_PERIOD_RE.search(re.sub(r"(?<![\d.．])\s|\s(?![\d.．])", "", text)):
        months = _combined_months(text)
        return (months, "") if months else unclear
    m = _PERIOD_TEXT_RE.search(text)
    if not m:
        return None, ""
    prefix, number, unit = m.groups()
    whole = re.sub(r"\s", "", number)
    n = _cn_int(whole)
    if whole != number and (prefix or unit == "年" or not 10 <= (n or 0) <= 99):
        return None, "质保期数字中间有空白，分不清是几"
    lead = _PERIOD_FORM_RE.sub("#", re.sub(r"\s", "", text))
    if _UNREAD_LEAD_RE.search(lead) or (unit == "年" and (n or 0) > 99):  # 「2025年起二年」的 2025 是年份
        return unclear
    return ((n * 12 if unit == "年" else n) if n else None), ""


def _warranty_months(fields: dict) -> tuple[int | None, str]:
    """质保期的月数与读不出的说明；推算质保金起算日与质保期到期日共用。"""
    return _period_months(_str_value(fields, "warranty_period") or "")


def _retention_due(fields: dict, accepted: date) -> tuple[date | None, str]:
    """
    欠款为质保金：到期日 = 质保期满日 + 质保金返还期限（条款写「质保期满后无息返还」时为 0）。
    质保期须自验收合格之日起算；返还条件读不清（没写质保期满、分期返还、有结算等前置条件、
    按工作日计）时不推算（#37 复审：律师的例子不能推广到所有返还条件）。
    """
    period_text = _str_value(fields, "warranty_period") or ""
    months, why = _warranty_months(fields)
    if not months:
        return None, f"欠款为质保金，但{why or '未识别出质保期'}，无法推定起算日"
    period_src = _warranty_src(fields)
    if _NON_ACCEPTANCE_START_RE.search(period_src + period_text):
        return None, "质保期不是自验收合格之日起算，系统不推算，请律师填写起算日"
    clause = _str_value(fields, "retention_clause_text") or ""
    if not _RETENTION_DUE_RE.search(clause) or not _RETENTION_PAY_RE.search(clause):
        return None, "未识别出「质保期满后返还」的质保金返还条件，请律师填写起算日"
    if any(_NON_ACCEPTANCE_POINT_RE.search(p) for p in _START_POINT_RE.findall(clause)):
        return None, "质保期不是自验收合格之日起算，系统不推算，请律师填写起算日"
    # 前置条件在整条条款上检查（写在「质保期满」前面的「须经结算确认后」也算），只剔除
    # 「自竣工验收合格之日起」这类质保期起算写法（#37 复审）
    conditions = _retention_condition_text(clause)
    if (
        len(retention_stages(fields)) > 1
        or _PREREQUISITE_RE.search(conditions)
        or _RETENTION_PREREQ_RE.search(conditions)
    ):
        return None, "质保金分期返还或带结算等前置条件，系统不推算，请律师填写起算日"
    grace = {(_cn_int(g), unit) for g, unit in _RETENTION_GRACE_RE.findall(clause)}
    if any(unit == "工作日" for _, unit in grace) or len(grace) > 1:
        return None, "质保金返还期限按工作日计或有多个期限，系统不推算，请律师填写起算日"
    if _retention_unparsed_deadline(clause):
        return None, "质保金返还条款写了期限但系统无法确定，请律师填写起算日"
    due = _add_months(accepted, months)
    grace_note = ""
    if grace:
        (g, unit), = grace
        if not g:
            return None, "质保金返还期限无法识别，请律师填写起算日"
        due = _add_months(due, g) if unit == "月" else due + timedelta(days=g)
        grace_note = f" + 返还期限「{g}{'个月' if unit == '月' else '日'}」"
    return due + timedelta(days=1), (
        f"欠款为质保金：最晚验收合格日 {accepted.isoformat()} + 质保期「{period_text}」"
        f"{grace_note}的次日"
    )


@_noting_plaintiff_only
def penalty_daily_text_field(fields: dict) -> dict | None:
    """诉请括号里的「按照每日N元」。"""
    if not is_daily_amount_penalty(fields):
        return None
    rate = _daily_rate(fields)
    if rate is None:
        return {"value": None, "src": "未能确定每日违约金金额（可能有上限或分档），请律师填写"}
    return {
        "value": f"每日{_plain_number(rate)}元",
        "src": "合同约定的每日违约金金额，待核实",
        "channel": "text",
    }


def penalty_start_date_field(fields: dict) -> dict | None:
    if not is_daily_amount_penalty(fields):
        return None
    start, note = _penalty_start(fields)
    if start is None:
        return {"value": None, "src": note}
    return {
        "value": start.isoformat(),
        "src": f"按律师规则：{note}，待核实",
        "channel": "text",
    }


def penalty_until_date_field(fields: dict) -> dict | None:
    """「暂计至」= 生成起诉状当日。每次生成都按当天刷新。"""
    if not is_daily_amount_penalty(fields):
        return None
    return {"value": _today().isoformat(), "src": "按律师规则：暂计至起诉状生成当日"}


def _final_date(fields: dict, key: str) -> date | None:
    parsed = parse_date(_str_value(fields, key))
    return date(*parsed) if parsed else None


def _daily_penalty_amount(fields: dict) -> dict:
    """
    违约金暂计金额 = 每日金额 × 起算日至暂计日的天数（头尾都算）。
    三项都取最终生效的审核字段（penalty_daily_text / penalty_start_date / penalty_until_date）：
    律师改了其中任何一项，金额按律师的值重算，不沿用规则推出的旧条件（#37 复审）。
    """
    rate_text = _str_value(fields, "penalty_daily_text")
    rates = {
        float(num.replace(",", "").replace("，", "")) * (10000 if wan else 1)
        for num, wan in _PENALTY_YUAN_RE.findall(rate_text or "")
    }
    if rate_text and not rates:
        bare = parse_amount(rate_text)  # 律师只填了数字「200」
        rates = {bare} if bare is not None else set()
    start = _final_date(fields, "penalty_start_date")
    until = _final_date(fields, "penalty_until_date")
    if len(rates) != 1:
        return {"value": None, "src": "未能确定每日违约金金额，请律师填写或核对「按日违约金标准」"}
    if start is None:
        note = str(_node(fields, "penalty_start_date").get("src") or "起算日未确定")
        return {"value": None, "src": note}
    if until is None:
        return {"value": None, "src": "「暂计至」日期无法识别，请律师核对"}
    rate = rates.pop()
    days = (until - start).days + 1
    if days <= 0:
        return {
            "value": None,
            "src": f"违约金起算日 {start.isoformat()} 晚于暂计日 {until.isoformat()}，"
            "尚未产生违约金，请律师核对",
        }
    return {
        "value": round(rate * days, 2),
        "src": (
            f"按律师规则：每日{_plain_number(rate)}元 × {days}天"
            f"（{start.isoformat()} 至 {until.isoformat()}，头尾都算），待核实"
        ),
        "channel": "text",
    }


# ── 已付 / 欠款的写法 ────────────────────────────────────────────────────────
def _amount_parts(fields: dict) -> tuple[float | None, float | None, float | None]:
    return (
        parse_amount(_node(fields, "total_amount").get("value")),
        parse_amount(_node(fields, "paid_amount").get("value")),
        parse_amount(_node(fields, "unpaid_amount").get("value")),
    )


def _basis(fields: dict, keys: tuple[tuple[str, str], ...]) -> str:
    """派生金额的依据：参与计算的各字段出处（#138 评审：律师能从算出的金额追到材料）。"""
    parts = [f"{label}：{src}" for label, key in keys if (src := _node(fields, key).get("src"))]
    return f"（依据：{'；'.join(parts)}）" if parts else ""


_RATIO_BASIS = (
    ("合同总价", "total_amount"), ("已付", "paid_amount"), ("支付至比例", "payable_ratio"), ("未付款", "unpaid_amount"),
)
_WARRANTY_BASIS = (("最晚验收合格日", "acceptance_latest_date"), ("质保期", "warranty_period"))


def claim_amount_value(fields: dict) -> tuple[float | None, str | None]:
    """
    诉请金额（确认单（六）第 1 题选 A，#138）：质保期未届满时只诉已到期部分。返回 (金额, 说明)：
    - 律师改过诉请金额 → 以律师为准；律师在质保金断点选定支付至 100% → 审批表未付款全额；
    - 推算的质保期（最晚验收合格日 + 质保期）晚于今天：支付至比例 < 100% 时 = 合同总价 × 比例 − 已付，
      比例没定时 = 未付款 − 未付质保金；少于审批表未付款才采用，标待核实。算出来没有到期欠款时
      金额为 None（不自动写正额诉请），说明请律师确认；
    - 质保期已届满、读不到或不自验收起算 → 审批表未付款；欠款含质保金时说明为什么没扣。已届满时即使律师
      在质保金断点选了低于 100% 的比例也按全额（#143 评审：质保金已到期），应付金额因与比例不符标待核实；
    - 质保期读不到或不自验收起算，未付质保金也没读到（或为 0），但按律师选定的比例算出来少于未付款 → 仍是
      审批表未付款，说明原因、标待核实（PR #430 评审）。
    其余情况就是审批表未付款，说明为 None。
    """
    node = fields.get("claim_amount")
    if is_lawyer_confirmed(node):
        return parse_amount(node.get("value")), None
    total, paid, unpaid = _amount_parts(fields)
    if unpaid is None:
        return None, None
    ratio = parse_percent(_str_value(fields, "payable_ratio"))
    if ratio is not None and ratio >= 100 and is_lawyer_confirmed(fields.get("payable_ratio")):
        return unpaid, None  # 律师选定支付至 100%：全额诉请
    retention = parse_amount(_str_value(fields, "retention_unpaid_amount")) or 0
    by_ratio, by_ratio_text = None, ""  # 按支付至比例算出的到期欠款与算式
    if total and paid is not None and ratio is not None:
        by_ratio = round(total * ratio / 100 - paid, 2)
        by_ratio_text = f"合同总价 × {ratio:g}% − 已付 = {_plain_number(by_ratio)}"
    expiry, why = _warranty_expiry(fields)
    if expiry is None or expiry <= _today():
        if retention <= 0.005:
            # 只看律师选的比例：按付款节点匹配出的比例本来就由「已付 + 未付」算出，差的只是四舍五入
            picked = is_lawyer_confirmed(fields.get("payable_ratio")) and by_ratio is not None
            if expiry is None and picked and by_ratio < unpaid - 0.01:
                # 不能以「律师」开头：会被 is_lawyer_src 当成律师填的诉请金额，律师再改质保期、未付款时不重推
                return unpaid, (
                    f"按律师规则：律师选定支付至 {ratio:g}%，{by_ratio_text}，"
                    f"少于审批表未付款 {_plain_number(unpaid)}，差额可能是未到期的质保金；但{why}，"
                    f"推不出质保期是否届满，按未付款金额全额起诉，请律师核对"
                    f"{_basis(fields, _RATIO_BASIS + _WARRANTY_BASIS)}，待核实"
                )
            return unpaid, None
        if expiry is None:
            return unpaid, (
                f"审批表未付款含未付质保金 {_plain_number(retention)}，但{why}，推不出质保期是否届满，"
                f"按未付款金额全额起诉，请律师核对{_basis(fields, _WARRANTY_BASIS)}，待核实"
            )
        return unpaid, (
            f"按律师规则：推算质保期已于 {_cn_date(expiry)} 届满{why}，质保金已到期，按未付款金额全额起诉"
            f"{_basis(fields, _WARRANTY_BASIS)}"
        )
    until = f"质保期至 {_cn_date(expiry)} 才届满{why}"
    if by_ratio is not None and ratio < 100:
        due, formula, keys = by_ratio, by_ratio_text, _RATIO_BASIS
    elif retention > 0.005:
        due = round(unpaid - retention, 2)
        formula = f"审批表未付款 {_plain_number(unpaid)} − 未付质保金 {_plain_number(retention)} = {_plain_number(due)}"
        keys = (("未付款", "unpaid_amount"), ("未付质保金", "retention_unpaid_amount"))
    else:
        return unpaid, None
    if due >= unpaid - 0.01:
        return unpaid, None
    basis = _basis(fields, keys + _WARRANTY_BASIS)
    if due <= 0.005:
        return None, (
            f"按律师规则：质保期未届满只诉已到期部分，{formula}，本次没有到期欠款（{until}），"
            f"请律师确认是否起诉及诉请金额{basis}"
        )
    return due, (
        f"按律师规则：质保期未届满只诉已到期部分，{formula}；审批表未付款 {_plain_number(unpaid)}，"
        f"其中 {_plain_number(unpaid - due)} 未到期不诉（{until}）{basis}，待核实"
    )


def claim_amount_field(fields: dict) -> dict | None:
    """诉请第 1 项、利息基数与「尚欠…¥X元」写的金额（#138）：默认就是审批表未付款。"""
    amount, note = claim_amount_value(fields)
    if note is None:
        if amount is None:
            return None
        node = _node(fields, "unpaid_amount")
        return {k: v for k, v in node.items() if k != "derived"}
    return {"value": None if amount is None else _plain_number(amount), "src": note}


def _plain_number(num: float) -> str:
    """金额 / 比例的数字写法：到分，去掉多余尾零（256266.80 → 256266.8）。"""
    return f"{num:.2f}".rstrip("0").rstrip(".")


def _ratio_mode(fields: dict) -> bool | None:
    """
    已付 + 欠款（欠款按诉请金额）是否等于合同总价：等于 → True（不写括注；第三轮确认单第 6 题原定写「占合同款的 X%」，
    确认单（五）第 4 题改为默认不写）；不等（如尚有未到期的质保金）→ False，写算式「（到期金额-已付）」。
    已付或欠款缺失 → None。
    """
    total, paid, _ = _amount_parts(fields)
    unpaid = claim_amount_value(fields)[0]
    if paid is None or unpaid is None:
        return None
    return total is not None and total > 0 and abs(total - paid - unpaid) <= 0.01


def paid_note_field(fields: dict) -> dict:
    """「仅支付了¥X元」后的括注：比例默认不写（确认单（五）第 4 题）。"""
    # 确认单（五）第 4 题：比例默认不写，需要时由办案律师自行添加
    return {"value": "", "src": "按律师规则：默认不写占合同款比例，需要时律师自行添加"}


def unpaid_note_field(fields: dict) -> dict:
    """「尚欠…¥Y元」后的括注：已付 + 欠款 ≠ 总价时写算式「（到期金额-已付）」，否则不写比例。"""
    mode = _ratio_mode(fields)
    total, paid, _ = _amount_parts(fields)
    unpaid = claim_amount_value(fields)[0]
    if mode is None or paid is None or unpaid is None:
        return {"value": "", "src": "已付或欠款金额缺失，不写比例 / 算式"}
    if mode and total:
        # 确认单（五）第 4 题：比例默认不写，需要时由办案律师自行添加
        return {"value": "", "src": "按律师规则：默认不写占合同款比例，需要时律师自行添加"}
    return {
        "value": f"（{_plain_number(paid + unpaid)}-{_plain_number(paid)}）",
        "src": "按律师规则：已付 + 欠款 ≠ 合同总价，写算式（到期金额-已付款），待核实",
    }


def payable_amount_field(fields: dict) -> dict | None:
    """
    「被告应按合同约定支付至100%合同款¥X元」的金额（确认单（五）第 5 题）：
    X = 已付 + 欠款（本次起诉已到期的合同款；欠款按诉请金额，#138）。支付至 100% 时应等于合同总价，不等标待核实。
    """
    total, paid, _ = _amount_parts(fields)
    unpaid = claim_amount_value(fields)[0]
    if paid is None or unpaid is None:
        return None
    due = paid + unpaid
    src = "按律师规则：已付 + 欠款"
    ratio = parse_percent(_str_value(fields, "payable_ratio"))
    if total and ratio is not None and abs(total * ratio / 100 - due) > 0.01:
        src += f"；与合同总价 × {ratio:g}% 不一致，待核实"
    return {"value": _plain_number(due), "src": src}


def debt_term_field(fields: dict) -> dict:
    """
    诉请第 1 项「判令被告向原告支付___¥X元」（确认单（五）第 9 题）：
    已付 + 欠款 = 合同总价 →「剩余合同款」；否则「到期合同款」。
    已付 + 欠款大于合同总价（可能调过价 / 结算价不同）时写「到期合同款」、金额缺失时写「剩余合同款」，
    都标待核实交律师判断。
    欠款按诉请金额（质保金未到期只诉到期部分时为「到期合同款」，#138）。
    """
    total, paid, _ = _amount_parts(fields)
    unpaid = claim_amount_value(fields)[0]
    if total is None or paid is None or unpaid is None:
        return {"value": "剩余合同款", "src": "合同总价、已付或欠款金额缺失，按「剩余合同款」写，待核实"}
    diff = paid + unpaid - total
    if abs(diff) <= 0.01:
        return {"value": "剩余合同款", "src": "按律师规则：已付 + 欠款 = 合同总价"}
    if diff < 0:
        return {"value": "到期合同款", "src": "按律师规则：已付 + 欠款 < 合同总价"}
    return {
        "value": "到期合同款",
        "src": "已付 + 欠款大于合同总价（可能调过价或结算价与原价不同），请律师判断，待核实",
    }


def _retention_in_debt(fields: dict) -> bool:
    """审批表「未付款项构成」里质保金大于 0：本次欠款含质保金。"""
    amount = parse_amount(_str_value(fields, "retention_unpaid_amount"))
    return amount is not None and amount > 0.005


def _retention_unread(fields: dict) -> bool:
    """审批表「未付款项构成」里的质保金读不到（缺失或读不出金额；明确写 0 的不算）。"""
    return parse_amount(_str_value(fields, "retention_unpaid_amount")) is None


def _contract_without_retention(fields: dict) -> str | None:
    """
    合同明确没有从合同款里扣留质保金时返回说明，否则 None：质保金比例抽为「无」/ 0（prompt 约定合同明确
    没有质保金填「无」，找不到填 null——null 不算），或条款只是乙方另开银行质保保函（retention_is_guarantee）。
    """
    if parse_percent(_str_value(fields, "retention_ratio")) == 0:
        return "合同无质保金"
    if retention_is_guarantee(fields):
        return "合同约定的质保金为乙方开具的银行质保保函，未扣留合同款，待核实"
    return None


# 审批表未付质保金读不到时质保期句按「定不下来」处理的原因（用户决定 2026-12-09）
_RETENTION_UNREAD_WHY = "审批表未付质保金没读到，无法判断欠款是否含质保金"


def _warranty_expiry(fields: dict) -> tuple[date | None, str]:
    """
    质保期到期日 = 最晚验收合格日 + 质保期（确认单（五）第 7 题），诉请金额（#138）与到期句共用。
    返回 (到期日, 说明)：推不出时到期日为 None、说明写原因；起算点除验收外还含移交等条件时
    照样按验收日推算（律师认可，标黄核实），说明写「（合同起算点还含移交等条件，按验收日推算）」。
    """
    accepted = parse_date(_str_value(fields, "acceptance_latest_date"))
    period_text = _str_value(fields, "warranty_period") or ""
    months, why = _warranty_months(fields)
    if not accepted or not months:
        return None, why or "验收日期或质保期未识别"
    start = _warranty_src(fields) + period_text
    note = ""
    if _NON_ACCEPTANCE_START_RE.search(start):
        # 起算点也提到验收 / 合格证（如「获得检验合格证并正式移交甲方之日起」）：按最晚验收日推算；
        # 完全与验收无关的（如交付使用之日）才不推算
        if not _ACCEPTANCE_START_RE.search(start):
            return None, "质保期不是自验收合格之日起算"
        note = "（合同起算点还含移交等条件，按验收日推算）"
    return _add_months(date(*accepted), months), note


def _cn_date(d: date) -> str:
    return f"{d.year}年{d.month}月{d.day}日"


# 质保期条款位置：抽取时写在 warranty_period 的出处里（「《安装合同.pdf》第13.1条（OCR识别）」
# 「第2条第（6）项」），后面可紧跟没写「第」的分级编号（「第六条6.1款」）；「第8页」不是条款号
_CLAUSE_LOC_RE = re.compile(r"(?:第[^《》，。；;,\s页]{1,12}?[条款项章])+(?:\d+(?:\.\d+)+\s*[条款项]?)?")
# 分期返还的期限：「满1年」「满二年」「期满2年后」「2年期满后」
# 「2年免费维修保养期期满后」：期限与「期满」之间可隔几个字（不跨标点、不跨百分比）
# 「满一年六个月」「满一年半」「满1.5年」整段取出（#432）；「满一年六个月内」分不清是满一年后六个月内还是满一年半，连「内」取出
_STAGE_NUM = rf"(?:[0-9][0-9.．]*|{_CN_PERIOD})"
# 年后面的零头：「零六个月」「6月后」「半个月」「半年」「六个半月」，连同后面的「内」「以内」「的期限内」
_STAGE_TAIL = rf"[\s零又加另]*{_STAGE_NUM}?\s*(?:个\s*半?\s*月|半\s*个?\s*[年月]|月(?=后|时|内|期满|之日))(?:[^，。；;,后起\d]{{0,3}}内)?"
# 开头的「零」不算在数里：「零十二个月期满后」取「十二个月」
_STAGE_PERIOD = rf"(?![〇零]){_STAGE_NUM}\s*(?:个月|年(?:{_STAGE_TAIL}|\s*半(?![数价]))?)"
_STAGE_PERIOD_RE = re.compile(rf"满\s*({_STAGE_PERIOD})|({_STAGE_PERIOD})[^，。；;,%％\d]{{0,10}}?期满")
_ODD_STAGE_RE = re.compile(rf"满\s*{_ODD_POINT}|{_ODD_POINT}[^，。；;,%％\d]{{0,10}}?期满")  # 「1·5年期满后」
_INT_TO_CN = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八", 9: "九", 10: "十"}


def _warranty_clause_location(fields: dict) -> str | None:
    """质保期条款号，只写最细一级：「第六条6.1款」→「第6.1条」，「第1页第二条第(6)款」→「第二条第(6)款」。"""
    src = re.sub(r"《[^》]*》", "", str(_node(fields, "warranty_period").get("src") or ""))
    # 去掉起算点说明、OCR 提示等较长的括注（其中的「满6个月」等不是条款号）；「(6)」这类编号保留
    src = re.sub(r"[（(][^（()）]{4,}[）)]", "", src)
    m = _CLAUSE_LOC_RE.search(src)
    return finest_clause_no(m.group(0)) if m else None


def _stage_period_labels(fields: dict) -> list[str]:
    """
    质保金条款里各期返还的期限，按出现顺序：「满1年…满2年」→ ["满一年", "满二年"]。
    大写数字（「壹年六个月期满后」，#456）换成普通数字再找，写进标签的取原文同一位置。
    """
    clause = _str_value(fields, "retention_clause_text") or ""
    if _ODD_STAGE_RE.search(clause):  # 「1·5年期满后」：与下面的「2.5年期满后」一样分不清
        return []
    labels = []
    for m in _STAGE_PERIOD_RE.finditer(clause.translate(CN_UPPER)):
        if re.search(r"[.．]", m[2] or ""):  # 「2.5年期满后」：两年半，还是第 2 项的 5 年？分不清，各期都不取，交律师
            return []
        period = re.sub(r"\s", "", clause[slice(*m.span(1 if m[1] else 2))])
        if single := re.fullmatch(r"([^年]+)(年|个月)", period):  # 几年几个月的照条款原文写
            period = _INT_TO_CN.get(_cn_int(single[1]) or 0, single[1]) + single[2]
        labels.append(f"满{period}")
    return labels


def _stage_months(label: str) -> int | None:
    """「满一年」→ 12，「满6个月」→ 6，「满一年六个月」→ 18；「满一年六个月内」分不清 → None。"""
    return None if label.endswith("内") else _period_months(label.removeprefix("满"))[0]


def _target_stage(fields: dict) -> tuple[str | None, str | None]:
    """
    本次诉请对应的质保期状态：一次性返还或诉全部质保金 →「届满」；分期返还只诉前几期 → 该期期限
    （如「满一年」）；支付至比例不高于「100% − 质保金比例合计」（扣掉了全部质保金，不诉质保金）→ 空串。
    返回 (状态, 说明)，对不上时状态为 None。
    """
    stages = retention_stages(fields)
    payable = parse_percent(_str_value(fields, "payable_ratio"))
    if payable is None:
        return None, "支付至比例未定，不知本次诉请含哪部分质保金"
    if stages:
        base = 100 - sum(stages)
        if abs(payable - base) < 1e-6:
            return "", f"本次诉请不含质保金（支付至 {payable:g}%）"
        if payable < base:
            # 只诉到质保金之前的节点（如进度款）：同样不含质保金（#199 评审）
            return "", f"本次诉请不含质保金（支付至 {payable:g}%，低于扣除全部质保金后的 {base:g}%）"
    if abs(payable - 100) < 1e-6:
        return "届满", None
    if len(stages) <= 1:
        # 一次性返还：支付至比例既不是全诉也不是不诉（#170 复审）
        return None, f"支付至 {payable:g}% 与质保金比例对不上（既不是全部质保金，也不是不含质保金）"
    labels = _stage_period_labels(fields)
    base = 100 - sum(stages)
    for k in range(1, len(stages)):
        if abs(payable - (base + sum(stages[:k]))) < 1e-6:
            if len(labels) != len(stages):
                break  # 各期期限读不全：写不出「满几年」，交律师
            return labels[k - 1], None
    return None, f"质保金分期返还，支付至 {payable:g}% 对不上各期返还比例或期限"


def _earliest_retention_due(fields: dict, accepted: tuple | None, expiry: date | None) -> date | None:
    """
    质保金最早可能到期的日子：一次性返还为质保期满日；分期返还取各期期限与质保期中最早的。
    验收日期、质保期或各期期限读不全时 None（判断不了，不能据此认定未到期）。
    """
    if expiry is None or not accepted:
        return None
    stages = retention_stages(fields)
    if len(stages) <= 1:
        return expiry
    months = [_stage_months(label) for label in _stage_period_labels(fields)]
    if len(months) != len(stages) or not all(months):
        return None
    return min([expiry] + [_add_months(date(*accepted), m) for m in months if m])


def warranty_expiry_field(fields: dict) -> dict:
    """
    质保期句（核对表 Q42 / Q43 律师说明；取代确认单（五）第 7 题「质保期已于X年X月X日到期」，句中不写到期日）：
    欠款含质保金时在移交句后写「，根据合同第X条约定，案涉电梯质保期已经届满」，标待核实。律师定的结论见
    docs/agents/complaint-rules.md「质保期句」，下面是判断方法。

    - 第 X 条：取 warranty_period 出处里的条款号，只写最细一级（_warranty_clause_location）；读不到写【待补充】，
      出处提示律师补写。
    - 本次诉请对应哪一期（_target_stage，按支付至比例）：一次性返还、或分期返还诉全部质保金 →「届满」；分期返还
      只诉前几期 → 该期期限（「满一年」等，取质保金条款所写）；支付至比例不高于「100% − 质保金比例合计」→ 不诉
      质保金（含只诉到质保金之前的进度款节点，#199 评审）。对不上：一次性返还时支付至比例既非 100% 也非扣掉全部
      质保金（#170 复审）；分期返还时对不上任何一期的累计比例，或对上了但各期期限读不全、写不出「满几年」。
    - 是否届满：按最晚验收合格日推算（_warranty_expiry，与诉请金额共用：起算点除验收外还含移交等条件的仍按验收日
      推算、出处注明；与验收无关的如「交付使用之日」不推算）。该期届满日 = 最晚验收合格日 + 该期期限 / 质保期，
      不晚于今天（_today）即算届满；全诉分期质保金时取质保期与末期返还期限中较晚者（#170 复审）。到期日只写进出处。
    - 出处列明质保期条款、质保金条款、验收日期各自的文件与位置（#170 复审）。

    整句不写（值为空串）：
    - 欠款不含质保金：审批表未付质保金为 0；或读不到，但合同明确没有扣留质保金——质保金比例抽为「无」/ 0
      （prompt 约定找不到填 null，null 不算），或条款只是乙方另开银行质保保函（_contract_without_retention）；
    - 本次诉请不含质保金（见上「对应哪一期」）；
    - 核对后未届满，出处提醒律师核对诉请。比例未定或对不上时，质保金最早一期都还没到也算（_earliest_retention_due：
      分期取各期期限与质保期中最早的；期限读不全时判断不了，不据此认定未到期）。审批表未付质保金读不到时也标待核实。

    应写但定不下来（#170 评审）：正文照写这句，届满处写【待补充】——「，根据合同第X条约定，案涉电梯质保期【待补充】」，
    不断言已届满，标待核实，出处写明原因（宁缺勿造；用户决定 2026-12-09：律师在正文里看得见、去补）。原因有：
    审批表未付质保金读不到（缺失或读不出金额；无法判断欠款是否含质保金，即使推算已届满也不断言，出处写推算的届满日）、
    支付至比例未定、对不上任何一期（见上）、全诉分期质保金时末期返还期限读不出、分期期限换算不出月数，以及验收日期、
    质保期读不出或起算点与验收无关而推不出到期日（比例未定时起算点的问题一并写明，#199 评审）。
    """
    unread = _retention_unread(fields)
    if not unread and not _retention_in_debt(fields):
        return {"value": "", "src": "欠款不含质保金，不写质保期句"}
    if unread and (no_retention := _contract_without_retention(fields)):
        return {"value": "", "src": f"审批表未付质保金没读到；{no_retention}，欠款不含质保金，不写质保期句"}
    # 未付质保金读不到：下面各分支的出处都先写明这条原因，且不断言「已经届满」（用户决定 2026-12-09）
    lead = f"{_RETENTION_UNREAD_WHY}；" if unread else ""
    location = _warranty_clause_location(fields)
    loc_text = location or _MISSING
    # 出处：质保期条款、质保金（分期）条款、验收日期，各自的文件与位置（#170 复审）
    parts = [f"质保期条款：{_node(fields, 'warranty_period').get('src') or '来源未注明'}"]
    if _str_value(fields, "retention_clause_text"):
        parts.append(f"质保金条款：{_node(fields, 'retention_clause_text').get('src') or '来源未注明'}")
    if _str_value(fields, "acceptance_latest_date"):
        parts.append(f"验收日期：{_node(fields, 'acceptance_latest_date').get('src') or '来源未注明'}")
    basis = "；".join(parts)
    if not location:
        basis += "；质保期条款位置未识别，请律师补写"

    def pending(reason: str) -> dict:
        return {
            "value": f"，根据合同{loc_text}约定，案涉电梯质保期{_MISSING}",
            "src": f"{lead}{reason}，质保期是否届满（或已满几年）请律师核实后补写（{basis}），待核实",
        }

    state, why = _target_stage(fields)
    if state == "":
        return {"value": "", "src": f"{lead}{why}，不写质保期句"}
    expiry, note = _warranty_expiry(fields)
    accepted = parse_date(_str_value(fields, "acceptance_latest_date"))
    if state is None:
        earliest = _earliest_retention_due(fields, accepted, expiry)
        if earliest and earliest > _today():
            return {
                "value": "",
                "src": f"{lead}{why}；按最晚验收合格日推算，质保金最早到 {_cn_date(earliest)} 才到期，"
                f"不写质保期句，请律师核对诉请（{basis}），待核实",
            }
        # 起算点等推不出到期日的原因一并写明（#199 评审）
        return pending(f"{why}；{note}" if expiry is None and note else why)
    if expiry is None or not accepted:
        return pending(
            f"{note or '验收日期或质保期未识别'}，无法判断质保期是否{'届满' if state == '届满' else '已' + state}"
        )
    if state == "届满":
        due = expiry
        if len(retention_stages(fields)) > 1:
            # 全诉分期质保金：末期返还可能晚于质保期（「质保期24个月，满3年返2%」），取两者较晚的（#170 复审）
            labels = _stage_period_labels(fields)
            last = _stage_months(labels[-1]) if len(labels) == len(retention_stages(fields)) else None
            if not last:
                return pending("质保金分期返还，末期返还期限读不出，无法判断是否已全部届满")
            due = max(due, _add_months(date(*accepted), last))
    else:
        months = _stage_months(state)
        if not months:
            return pending(f"质保金分期期限「{state}」无法换算")
        due = _add_months(date(*accepted), months)
    if due > _today():
        return {
            "value": "",
            "src": f"{lead}按最晚验收合格日推算，质保期到 {_cn_date(due)} 才{'届满' if state == '届满' else state}，"
            f"不写质保期句，请律师核对诉请（{basis}）" + ("，待核实" if unread else ""),
        }
    word = "届满" if state == "届满" else state
    if unread:
        return pending(f"若欠款含质保金，按最晚验收合格日推算质保期已于 {_cn_date(due)} {word}{note}")
    return {
        "value": f"，根据合同{loc_text}约定，案涉电梯质保期已经{word}",
        "src": f"按律师规则：本次诉请对应质保期{word}，按最晚验收合格日推算已于 {_cn_date(due)} {word}{note}"
        f"（{basis}），待核实",
    }


_ACCEPTANCE_START_RE = re.compile(r"验收|合格证|检验合格")


def _integrated_parts(fields: dict) -> tuple[float, float] | None:
    equip = parse_amount(_node(fields, "contract_equipment_amount").get("value"))
    install = parse_amount(_node(fields, "contract_install_amount").get("value"))
    return (equip, install) if equip and install else None


def _integrated_total(fields: dict) -> dict | None:
    """
    一体化合同只诉安装款：合同总价写设备款 + 安装款（确认单（六）第 6 题，#140），标待核实；
    安装款与审批表合同总额不一致时出处写明差额。读不到设备款时返回 None。
    """
    parts = _integrated_parts(fields)
    if not parts:
        return None
    equip, install = parts
    total = round(equip + install, 2)
    src = (
        f"按律师规则：一体化合同写全部总价 = 设备款 {_plain_number(equip)} + 安装款 {_plain_number(install)}"
        f"（依据：设备款：{_node(fields, 'contract_equipment_amount').get('src') or ''}；"
        f"安装款：{_node(fields, 'contract_install_amount').get('src') or ''}）"
    )
    approval = parse_amount(_node(fields, "total_amount").get("value"))
    if approval is not None and abs(approval - install) > 0.01:
        src += f"；审批表合同总额 {_plain_number(approval)} 与合同安装款相差 {_plain_number(round(approval - install, 2))}"
    return {"value": _plain_number(total), "src": src + "，待核实"}


def contract_total_breakdown_field(fields: dict) -> dict:
    """「合同总价为¥X元」后的括注「（设备款¥A元 + 安装款¥B元）」：只有一体化合同读到两项金额时才写（#140）。"""
    parts = _integrated_parts(fields)
    if not parts or _str_value(fields, "supplement_agreement"):
        return {"value": "", "src": "不是一体化合同（或设备款未读到），不写括注"}
    equip, install = parts
    return {
        "value": f"（设备款¥{_plain_number(equip)}元 + 安装款¥{_plain_number(install)}元）",
        "src": (
            "按律师规则：一体化合同括注设备款与安装款（确认单（六）第 6 题）"
            f"（依据：设备款：{_node(fields, 'contract_equipment_amount').get('src') or ''}；"
            f"安装款：{_node(fields, 'contract_install_amount').get('src') or ''}），待核实"
        ),
    }


def contract_total_stated_field(fields: dict) -> dict | None:
    """
    「合同总价为¥X元」：一般就是审批表合同总额；有补充协议时写合同正文的原价、标待核实
    （确认单（五）第 8 题：再加一句「双方签订补充协议，确认合同总价变更为…」）。原价没读到时留空请律师填写，
    不拿审批表合同总额顶替（那是补充协议变更后的价）。
    """
    total = _node(fields, "total_amount")
    if not _str_value(fields, "supplement_agreement"):
        integrated = _integrated_total(fields)
        if integrated:
            return integrated
        if total.get("value") in (None, ""):
            return None
        node = {k: v for k, v in total.items() if k != "derived"}
        missing = _node(fields, "contract_equipment_amount")
        if "contract_equipment_amount" in fields and missing.get("value") in (None, ""):
            # 一体化合同却读不到设备款：退回只写安装款，说明原因（#140）
            node["src"] = f"{node.get('src') or ''}；{missing.get('src') or '一体化合同设备款未读到'}，只写安装款，请律师核实，待核实"
        return node
    original = _node(fields, "contract_total_in_contract")
    if parse_amount(original.get("value")) is None:
        absent = _not_taken(fields, "contract_total_in_contract", "合同正文的原合同总价")
        return {"value": None, "src": f"有补充协议：{absent}，请律师填写"}
    return {
        "value": _plain_number(parse_amount(original.get("value"))),
        "src": f"有补充协议：合同正文约定的原合同总价（{original.get('src') or '合同'}），待核实",
    }


def supplement_sentence_field(fields: dict) -> dict:
    """
    有补充协议时：「后双方签订补充协议，确认合同总价变更为¥X元。」X 为审批表合同总额（没读到时写【待补充】）。
    补充协议可能改单价、数量、规格、税率，表述一律标待核实，由律师确认（确认单（五）第 8 题）。
    补充协议本身不读（不当合同按需读取）。
    """
    files = _str_value(fields, "supplement_agreement")
    total = parse_amount(_node(fields, "total_amount").get("value"))
    if not files:
        return {"value": "", "src": "未识别到补充协议"}
    if total is None:
        return {"value": "后双方签订补充协议，确认合同总价变更为¥【待补充】元。",
                "src": f"识别到补充协议 {files}；{_not_taken(fields, 'total_amount', '合同总额')}，请律师核对表述，待核实"}
    return {
        "value": f"后双方签订补充协议，确认合同总价变更为¥{_plain_number(total)}元。",
        "src": f"按律师规则：识别到补充协议 {files}，表述请律师核对（可能调整单价、数量、规格或税率），待核实",
    }


# ── 管辖 ──────────────────────────────────────────────────────────────────────
STRATEGIC_UNRESOLVED_NOTE = (
    "合同约定争议解决按战略 / 框架合同执行，但没有读到战略合同的争议条款（未上传或未识别）："
    "请在「核对信息」一步点「补充材料」加上战略合同，或查看战略合同后确定文书类型与管辖，待核实"
)


def _dispute_raw(fields: dict) -> str:
    return compact(_str_value(fields, "dispute_clause_text") or "")


def _dispute_choice_of(fields: dict) -> tuple[DisputeChoice, tuple[int, int] | None]:
    """争议条款的选项情况与选中项范围（规则在 dispute_choice.classify_choice）。"""
    return classify_choice(_str_value(fields, "dispute_clause_text") or "")


def dispute_choice_note(fields: dict) -> str | None:
    """争议条款选项需要提示律师核对时的说明（先按诉讼 / 定位不到选中项 / 判断不了是否已选），否则 None。"""
    return choice_note(_dispute_choice_of(fields)[0])


def _dispute_selection(fields: dict) -> tuple[str, bool]:
    """
    判管辖与截仲裁机构用的条款文字（去掉空白），以及条款是否写明了选哪一项。
    写明了选项时只返回选中的那一项：前言「双方可诉讼或仲裁」、附文「仲裁裁决为终局」里的「仲裁」
    都不能把选中的诉讼改成仲裁；抽取出来的仲裁机构也可能来自没选的那一项，不能直接采用（#167 评审）。
    列了诉讼、仲裁而明确没选的，判管辖时按诉讼那项（确认单（八）第 1 题）——只用于判断，起诉状引用的
    条款原文仍照抄全文（dispute_clause_text 不改，不替律师删选项）。
    """
    raw = _dispute_raw(fields)
    _, span = _dispute_choice_of(fields)  # 只有 picked / default 带选中项
    if span is None:
        return raw, False
    a, b = span
    return raw[a:b], True


def _jurisdiction(fields: dict) -> tuple[str, str | None, str]:
    """
    按争议条款判定管辖方式，返回 (方式, 法院辖区或法院名, 说明)。
    方式：arbitration / strategic / appendix / named / plaintiff / defendant / sign_place / site / delivery / general /
    unread。
    争议条款列了诉讼、仲裁两种方式却明确没选的，按诉讼那一项判，说明里提示律师核对（确认单（八）第 1 题）；
    写了选择却定位不到选中项、或判断不了是否已选的，按条款全文判断，同样提示核对（见 dispute_choice.classify_choice）。
    律师改过文书类型、与条款推出的不同时以律师为准（_kind_changed_note）：改成仲裁的返回 arbitration；改成诉讼的
    返回 named、法院为空（同「点名了法院却截不出名字」，管辖句只写向哪个法院起诉）。只看合同本身怎么约定的用
    _jurisdiction_core。
    """
    if changed := _kind_changed_note(fields):
        return "arbitration" if is_arbitration_application(fields) else "named", None, changed
    mode, court, note = _jurisdiction_core(fields)
    note_text = dispute_choice_note(fields)
    if note_text and mode != "strategic":
        note = f"{note}（{note_text}）"
    return mode, court, note


def _kind_changed_note(fields: dict) -> str | None:
    """
    律师定的文书类型与争议条款推出的不同时的出处说明，否则 None（#414；战略合同没读到的不算）。法院和仲裁机构不猜，
    只用律师填的。系统抽取的机构被律师更正后，分不清系统原来推的是什么，所以说明里不写「改为」「与系统推出的不同」；
    也不能以「律师」开头，否则推出的值会被当成律师改过的（lawyer_source）、不再随依据刷新。
    """
    if not is_lawyer_confirmed(fields.get("document_kind")):
        return None
    mode = _jurisdiction_core(fields)[0]
    arbitration = is_arbitration_application(fields)
    if mode == "strategic" or arbitration == (mode == "arbitration"):
        return None
    if arbitration:
        kind, label = "定为仲裁申请书", "「仲裁机构」"
        filled = _filled_by_lawyer(fields, "arbitration_institution")
    else:
        kind, label = "确定、不是仲裁申请书", "「管辖法院（辖区）」"
        filled = _filled_by_lawyer(fields, "court_district") and _filled_court(fields)
    todo = f"按律师填写的{label}写" if filled else f"系统不代为推定，请律师填写{label}"
    return f"文书类型由律师{kind}，{todo}，待核实"


def _filled_by_lawyer(fields: dict, key: str) -> bool:
    """律师填了值；律师清空的不算。"""
    return is_lawyer_confirmed(fields.get(key)) and _str_value(fields, key) is not None


def _jurisdiction_core(fields: dict) -> tuple[str, str | None, str]:
    """
    只按合同判，律师改过文书类型的见 _jurisdiction；律师改成仲裁后填的机构也不算合同约定的。
    按顺序取第一个命中的方式：战略合同转引（#126）→ 仲裁（条款含「仲裁」，或仲裁机构只在附录、条款没写法院；
    机构名以仲裁委员会 / 仲裁院 / 仲裁中心或其「××分会」结尾；补充确认单第 6 题）→ 条款指向附录 / 附件却没拿到
    仲裁机构（appendix：法院留空交律师）→ 点名的法院 → 原告所在地 → 被告所在地 → 合同签订地（条款同时写了工程所在地等的
    按工程所在地）→ 没有条款（读完才按未约定，否则交律师；#176 评审）→ 工程所在地 / 交货地点（确认单（三）
    第 9 题）→ 指向主合同等别处的同 appendix（#311）→ 其余按未约定地点（第二十四条）。
    """
    dispute, picked = _dispute_selection(fields)
    # 主合同把争议解决交给战略 / 框架合同，又没读到战略合同的争议条款（没上传或没识别出）：
    # 管辖、文书类型都定不了，不按「未约定」去套被告住所地法院（#126）；先于「仲裁」判断：
    # 「按战略合同关于仲裁的条款执行」不是主合同约定了仲裁（#133 评审）
    node = _node(fields, "dispute_clause_text")
    if refers_to_strategic(dispute) or (not dispute and node.get("strategic_ref")):
        return "strategic", None, STRATEGIC_UNRESOLVED_NOTE
    if "仲裁" in dispute:
        note = "合同约定仲裁，改为仲裁申请书，待核实"
        if _MULTI_BRANCH_RE.search(dispute):
            # 「上海分会或北京分会」：致送写总会名，分会由律师定
            note += "；条款列了多个分会，请律师确定"
        return "arbitration", None, note
    # 仲裁机构只写在合同附录里、争议条款正文没出现「仲裁」二字（律师新案例：一件安装案，
    # 分包合同专用条件第 19 条 + 附录一「仲裁机构」）
    # 条款写明了选哪一项而选中的不是仲裁：抽取的机构来自没选的那一项，不拿来兜底（#167 评审）
    body = _compact(_str_value(fields, "arbitration_institution")) or ""
    by_lawyer = _filled_by_lawyer(fields, "arbitration_institution")
    if by_lawyer and is_arbitration_application(fields) and is_lawyer_confirmed(fields.get("document_kind")):
        body = ""  # 律师改成仲裁后填的机构，不是合同约定的（#414）；只改机构、或改成起诉状的照旧，不猜法院
    if _ARBITRATION_BODY_NAME_RE.search(body) and "法院" not in dispute and not picked:
        basis = "按律师填写的仲裁机构" if by_lawyer else "合同约定仲裁机构"
        return "arbitration", None, f"{basis}「{body}」，改为仲裁申请书，待核实"
    # 条款把争议解决交给附录 / 附件，却没拿到可用的仲裁机构（没读到，或机构名认不出）：看不出约定的是诉讼
    # 还是仲裁，不按「未约定地点」去推被告住所地法院，管辖交律师；文书类型暂按民事起诉状（document_kind_field）
    elsewhere = _dispute_elsewhere(dispute)
    if elsewhere == "附录 / 附件":
        return "appendix", None, _appendix_unresolved_note(body)
    if _NAMED_COURT_RE.search(dispute) and not (
        _PLAINTIFF_SEAT_RE.search(dispute) or _DEFENDANT_SEAT_RE.search(dispute)
    ):
        court = _named_basic_court(dispute)
        if court:
            # 点名的基层法院直接采用（律师新案例：一件山东买卖案「提交肥城市人民法院诉讼」），待核实
            return "named", court, f"争议条款约定由「{court}人民法院」管辖，待核实"
        # 截不出法院名（如点名中级法院）：交律师填写（宁缺勿造）
        return "named", None, "争议条款约定了具体法院，请律师填写"
    if _PLAINTIFF_SEAT_RE.search(dispute):
        addr = _str_value(fields, "plaintiff_address")
        district = derive_court_district(addr)
        if district:
            return "plaintiff", district, "约定原告所在地法院，按原告住址推定，待核实"
        reason = _no_district_note("原告住址", addr) if addr else "《原告信息表》里没有查到原告住址"
        return "plaintiff", None, f"约定原告所在地法院，{reason}，请律师确定管辖法院"
    if _DEFENDANT_SEAT_RE.search(dispute):
        return ("defendant", *_defendant_seat_court(fields, "约定被告所在地法院"))
    if _SIGN_PLACE_RE.search(dispute) and not _SITE_RE.search(dispute):
        # 签订地取合同盖章页「合同签订地」栏（新案卷核对：律师按它写法院），推断结果待核实
        place, conflict = _sign_place(fields)
        if conflict:
            return "sign_place", None, conflict
        district = derive_court_district(place)
        if district:
            return "sign_place", district, f"按合同签订地「{place}」推定，待核实管辖"
        if place:
            return "sign_place", None, f"{_no_district_note('合同签订地', place)}，请律师确定管辖法院"
        return "sign_place", None, "约定合同签订地法院，合同签订地未识别，请律师确定管辖法院"
    if not dispute:
        # 合同全文读完了也没有争议解决条款（clause_absence.mark_dispute_absent 核对每份主合同的阅读覆盖后写入 DISPUTE_ABSENT_NOTE）= 未约定：
        # 依民诉法第二十四条向被告住所地法院起诉（律师规则；新案件核对：系统原来按工程所在地推成了别的法院）
        if DISPUTE_ABSENT_NOTE in str(node.get("src") or ""):
            return ("general", *_defendant_seat_court(fields, "合同未约定争议解决方式"))
        # 其余（页数上限、扫描件未识别、OCR 不可用、没有合同文件、出处为空）都证明不了合同已读完：
        # 没读到 ≠ 没约定，交律师定管辖（#71；#176 评审）
        if unclear := _contract_unclear(fields, "dispute_clause_text"):
            return "unread", None, f"{unclear}，争议解决条款未取，不能认定未约定，请律师查看本案合同确定管辖法院"
        failed = unread_by_failure(fields, "dispute_clause_text")
        why = f"{failed}，" if failed else ""
        return "unread", None, f"{why}合同争议解决条款未读到，不能认定未约定，请律师查看合同材料确定管辖法院"
    if _SITE_RE.search(dispute):
        return _site_jurisdiction(fields, delivery=bool(_DELIVERY_RE.search(dispute)))
    if elsewhere:  # 主合同等别处；条款自己写了地点的，上面已按地点
        return "appendix", None, _appendix_unresolved_note(body, elsewhere)
    return ("general", *_defendant_seat_court(fields, "未约定具体地点"))


def _dispute_elsewhere(dispute: str) -> str | None:
    """
    争议条款把解决方式转到别处时返回转到哪里（写进出处），否则 None。从第一个讲争议、协商的分句看起：前面的「付款按附件一
    约定的方式办理」是别的事项。写了法院的不算；写了诉讼的只认附录 / 附件，写在诉讼之后的还要提到
    「解决」「机构」或「管辖」：「依法起诉，费用按附件一约定承担」和附件效力套话不算。
    """
    before, *after = _LITIGATION_RE.split(dispute, maxsplit=1)
    parts = _CLAUSE_SPLIT_RE.split(before)
    start = next((i for i, part in enumerate(parts) if _DISPUTE_CONTEXT_RE.search(part)), 0)
    parts = parts[start:] + [part for part in _CLAUSE_SPLIT_RE.split("".join(after)) if re.search("解决|机构|管辖", part)]
    moved = "，".join(part for part in parts if _ELSEWHERE_RE.search(part))
    if not moved or "法院" in dispute:
        return None
    if "附录" in moved or "附件" in moved:
        return "附录 / 附件"
    return None if _LITIGATION_RE.search(dispute) else "其他合同或条款"


def _appendix_unresolved_note(body: str, where: str = "附录 / 附件") -> str:
    """
    appendix 方式的说明（管辖法院、文书类型、致送共用）：没有抽取值 = 别处没读到；有值但认不出是仲裁机构的照写原值。
    """
    if not body:
        basis = f"争议条款按{where}约定，{where}未读到"
    else:
        basis = f"争议条款按{where}约定，未能确认{where}所列机构「{body}」是否为约定的仲裁机构"
    return (
        f"{basis}，不能确定是诉讼还是仲裁：文书类型暂按民事起诉状、管辖法院留给律师，请律师查看合同材料确定，待核实"
    )


# 动词后常见的介词 / 修饰语：「提交至」「向有管辖权的」
_COURT_LEAD_RE = re.compile(r"^(?:至|到|给|于|该|由|向|在|有管辖权的|具有管辖权的)+")
# 截出来的名字里还有这些字，说明边界不可靠（「甲方所在地」「当地」等），宁可交律师
_COURT_NAME_BAD_RE = re.compile(r"[的之所在地向由至到]|管辖|当地|本地")


def _named_basic_court(dispute: str) -> str | None:
    """争议条款点名的基层法院辖区（「提交至肥城市人民法院」→ 肥城市）；边界不可靠时返回 None（#80 评审）。"""
    m = _NAMED_BASIC_COURT_RE.search(dispute)
    if not m:
        return None
    name = _COURT_LEAD_RE.sub("", m.group(1))
    if len(name) < 3 or _COURT_NAME_BAD_RE.search(name):
        return None
    return name


def _sign_place(fields: dict) -> tuple[str | None, str | None]:
    """
    合同签订地：盖章页「合同签订地」优先，没有取封面「合同订立地点」。两处都写了、
    却推出不同的法院、或都推不出时返回说明（两处地点都写出来），交律师判断（确认单（五）第 15 题）。
    """
    stamp = _str_value(fields, "contract_sign_place")
    cover = _str_value(fields, "contract_sign_place_cover")
    if stamp and cover and _compact(stamp) != _compact(cover):
        court = derive_court_district(stamp)
        if court != derive_court_district(cover):
            return stamp, f"合同盖章页签订地「{stamp}」与封面订立地点「{cover}」不一致，请律师判断管辖法院"
        if court is None:
            notes = f"{_no_district_note('合同盖章页签订地', stamp)}；{_no_district_note('封面订立地点', cover)}"
            return stamp, f"{notes}，请律师确定管辖法院"
    return stamp or cover, None


def _defendant_seat_court(fields: dict, basis: str) -> tuple[str | None, str]:
    """
    被告住所地法院：只按被告住址（工商登记，律师查询后填写）推定。没填时法院留空，等律师填了再推；
    审批表买方地址 / 合同甲方地址（`defendant_address_ref`）不拿来推断（确认单（九）第 2 题选 C：
    审批表地址常与工商登记不同，曾推出别的法院）。
    """
    addr = _str_value(fields, "defendant_address")
    district = derive_court_district(addr)
    if district:
        return district, f"{basis}，按被告住址推定，待核实"
    if addr:
        return None, f"{basis}，{_no_district_note('被告住址', addr)}，请律师确定管辖法院"
    return None, (
        f"{basis}，被告住址（工商登记）未填：请律师查询工商登记住址填写后，系统再推断管辖法院"
        "（确认单（九）第 2 题）"
    )


def _site_place(fields: dict, delivery: bool) -> tuple[str | None, str]:
    """
    工程所在地 / 交货地点的取值与名称。约定交货地点法院时只取合同约定的交货地点：
    没抽到就是没有，不拿工程地点充当交货地点（#29）。
    """
    if delivery:
        return _str_value(fields, "delivery_place"), "交货地点"
    return _str_value(fields, "project_site"), "工程所在地"


def _site_jurisdiction(fields: dict, delivery: bool) -> tuple[str, str | None, str]:
    """
    按工程所在地 / 交货地点推定法院辖区。地点写到区县的直接采纳；只写了项目名的，
    按验收报告的安装地点推断并提醒律师（第三轮确认单第 9 题）。
    """
    mode = "delivery" if delivery else "site"
    place, label = _site_place(fields, delivery)
    district = derive_court_district(place)
    if district:
        return mode, district, f"按{label}「{place}」推定，待核实管辖"
    install = _str_value(fields, "install_address")
    district = derive_court_district(install)
    if district:
        return (
            mode,
            district,
            (f"{_place_desc(label, place)}，系统按验收报告安装地点「{install}」"
            "推断，待核实管辖"),
        )
    return mode, None, f"{_place_desc(label, place)}，请律师确定管辖法院"


def _place_desc(label: str, place: str | None) -> str:
    return _no_district_note(label, place) if place else f"合同{label}未识别"


def dispute_not_agreed(fields: dict) -> bool:
    """
    合同读完了也没有争议解决条款（按未约定、依民诉法第二十四条处理）：起诉状不写「依据案涉合同……约定」那半句
    （新案件核对：系统原来按工程所在地推成了别的法院；只认 DISPUTE_ABSENT_NOTE 标记，#176 评审）。
    合同约没约定与律师改成什么文书、填什么机构无关（#414）：机构是律师填的，看有没有抽到条款位置，抽到的（如专用条件
    第 19 条，机构写在附录里）保留那半句；其余用 _jurisdiction_core 判断。
    """
    node = _node(fields, "dispute_clause_text")
    if _str_value(fields, "dispute_clause_text") or DISPUTE_ABSENT_NOTE not in str(node.get("src") or ""):
        return False
    if _filled_by_lawyer(fields, "arbitration_institution") and not node.get("strategic_ref"):
        return not _str_value(fields, "dispute_clause_location")
    return _jurisdiction_core(fields)[0] == "general"


def court_district_field(fields: dict) -> dict:
    _mode, district, note = _jurisdiction(fields)
    if district is None:
        return {"value": None, "src": note}
    return {"value": district, "src": note, "channel": "text"}


def arbitration_institution(fields: dict) -> str | None:
    """
    仲裁机构全称：律师填的直接用；否则优先 LLM 抽取值，再从争议条款截取（去掉前面的动词）。
    条款写明了选哪一项时以选中项为准：选中项里写了机构就用它；没写时抽取值须出现在选中项里才用，
    否则不填（抽取值可能来自没选的那一项，#167 评审），交律师补。
    律师改了文书类型才成为仲裁的，只用律师填的，抽取值和条款里的都不用（#414）。
    """
    name = _compact(_str_value(fields, "arbitration_institution"))
    if _filled_by_lawyer(fields, "arbitration_institution"):
        return name
    if _kind_changed_note(fields):
        return None
    dispute, picked = _dispute_selection(fields)
    if picked:
        # 抽取值在选中项里出现，名称边界最可靠；否则从选中项截（仲裁委员会 / 仲裁院 / 仲裁中心），
        # 截到的串里取最后一个「由 / 向 / 提交」等之后的部分，不把「争议应由」吞进机构名（#167 评审）
        if name and name in dispute:
            return _with_clause_branch(name, dispute)
        m = _PICKED_BODY_RE.search(dispute)
        return _BODY_LEAD_RE.split(m.group(1))[-1] if m else None
    if name:
        return _with_clause_branch(name, dispute)
    m = _ARBITRATION_BODY_RE.search(dispute)
    # 按介词 / 动词切开取最后一段：「也可向工程所在地仲裁委员会」不把「也可向」带进机构名（#183 评审）
    return _BODY_LEAD_RE.split(m.group(1))[-1] if m else None


def _with_clause_branch(name: str, dispute: str) -> str:
    """
    抽取值只有总会名（「虚构仲裁委员会」）、条款原文里它后面紧跟一个具体的分会（「虚构仲裁委员会上海分会」）时，
    带上分会名；泛称（「任一分会」）、列了几个分会的不带，仍用抽取值。
    """
    i = dispute.find(name)
    if i < 0 or not _ARB_BODY_SUFFIX_RE.search(name):
        return name
    m = _ARB_BRANCH_NAME_RE.match(dispute, i + len(name))
    return name + m.group(0) if m else name


def document_kind_field(fields: dict) -> dict:
    """
    文书类型：争议条款约定仲裁 → 仲裁申请书，否则民事起诉状（补充确认单第 6 题）。
    条款按附录、主合同等别处约定而没读到（appendix）、或没写诉讼还是仲裁时暂按民事起诉状，出处提示待核实，
    不写「争议条款约定诉讼」；写了诉讼、又提到附录或主合同的，也标待核实（#311）。
    """
    mode, _, note = _jurisdiction(fields)
    note_text = dispute_choice_note(fields)
    if mode == "arbitration":
        return {"value": "仲裁申请书", "src": f"{note_text or '争议条款约定仲裁'}，待核实"}
    if mode == "strategic":
        return {"value": None, "src": note}  # 诉讼还是仲裁要看战略合同（#126）
    if mode == "appendix":
        # 条款按附录、主合同等别处约定、没读到：不凭空认定仲裁（宁缺勿造），也不能说「约定诉讼」
        return {"value": "民事起诉状", "src": note}
    if not _str_value(fields, "dispute_clause_text"):
        # 没读到争议条款时不能说「约定诉讼」（#126）
        if mode == "general":
            return {"value": "民事起诉状", "src": "合同全文读完未见争议解决条款，按未约定，民事起诉状，待核实"}
        # 清空的值照抄在出处里（clause_source.drop_quoted_clauses），提到仲裁的提醒律师，不据此改文书类型（#366）。
        # 仲裁机构的出处也查：争议条款原文没抽到时，它的出处可能只抄了条款位置；机构也可能取自合同、随原文一并清空
        srcs = [str(_node(fields, key).get("src") or "") for key in ("dispute_clause_text", "arbitration_institution")]
        dropped = any(
            CLAUSE_QUOTED_HINT in src and re.search(r"(?:引述|一并清空)：「.*仲裁.*」", src, re.DOTALL) for src in srcs
        )
        hint = "；没有采用的争议条款或仲裁机构提到仲裁，可能应为仲裁申请书，请查看合同" if dropped else ""
        absent = _not_taken(fields, "dispute_clause_text", "争议条款")
        return {"value": "民事起诉状", "src": f"{absent}，暂按民事起诉状{hint}，待核实"}
    if note_text:
        # 列了诉讼、仲裁却没选（先按诉讼，确认单（八）第 1 题）、定位不到选中项、判断不了是否已选：提示律师核对
        return {"value": "民事起诉状", "src": f"{note_text}，待核实"}
    dispute = _dispute_selection(fields)[0]
    if not _LITIGATION_RE.search(dispute):
        doubt = "争议条款没写诉讼还是仲裁，可能写在别的合同或附录里"
    elif "法院" not in dispute and any(
        _DISPUTE_CONTEXT_RE.search(part) and _REFERS_RE.search(part) for part in dispute.split("。")
    ):
        # 同一句里讲争议、又写明按附录等办，_dispute_elsewhere 却没认出来：写法列不全，从宽提示
        doubt = "争议条款写了诉讼，又提到附录 / 附件或主合同"
    else:
        return {"value": "民事起诉状", "src": "争议条款约定诉讼"}
    return {"value": "民事起诉状", "src": f"{doubt}，暂按民事起诉状，请律师查看合同材料确定，待核实"}


def _inferred_court_note(fields: dict, place: str | None) -> str:
    """
    法院辖区是按验收报告安装地点推断的（约定地点没写区县）时，在管辖句里直接写明依据，
    让律师在文书里就看到这是系统推断、不是合同约定（#29 复审）。律师改过法院则不加。
    """
    court = fields.get("court_district")
    if is_lawyer_confirmed(court) or derive_court_district(place):
        return ""
    install = _str_value(fields, "install_address")
    if not (install and derive_court_district(install)):
        return ""
    return f"【系统按验收报告安装地点「{install}」推断，待核实】"


# 市、区、县、旗名后直接写「法院」或「人民法院」；中级法院、「第一人民法院」与铁路运输、海事等专门法院不匹配
_LOCAL_COURT_RE = re.compile(r"(.*[市区县旗])(?:人民)?法院")
# 值里已写明法院：有「法院」「法庭」，或以简称「中院」「高院」结尾。前面混进「法院」、最后仍是地名的
# （从条款截出的「法院或虚构市」）不算，照旧加后缀；「辖区」的「区」不是地名
_HAS_COURT_RE = re.compile(r"法[院庭](?!.*(?<!辖)[市区县旗]$)|[中高]院$")
_COURT_TAIL = "。，、；：．,.;: \u3000"  # 填写值末尾不带进文书的标点；空格防「雨花台区 。」留下尾随空格
# 法院名后的「辖区」「管辖」「（辖区）」「所辖区域」等说明。紧跟法院名、一直到末尾都是才整段去掉，夹着别的字就
# 一个字也不去：只按结尾截，会把「法院管辖区」截成「法院管」。组 1 是法庭括注的右括号，要留下
_AREA_WORD = "[的所管]*辖[的区域范围内]*"
_COURT_AREA_RE = re.compile(
    rf"(?<=[法中高]院|法庭)([）)]?)[{_COURT_TAIL}]*(?:{_AREA_WORD}|[（(]{_AREA_WORD}[）)])$"
)


def _court_in_text(district: str, suffix: str = "人民法院") -> str:
    """
    管辖法院（辖区）的值 → 文书里的法院名，不重复写「人民法院」（#426）。只填地名的加后缀；「雨花台区法院」
    「雨花台区人民法院」与填「雨花台区」写法相同；其他写明了法院的照写，简称不展开（「虚构市中院」：有的市
    不止一个中院，展开会写错）。末尾标点、法院名后的「辖区」「管辖」等说明不带进文书；只剩标点的按没填。
    判断时不计空白与看不见的字符；写明法院的，文书里也去掉，只填地名的保留。
    后缀传「法院」用于「属……法院辖区」半句。
    """
    name = re.sub(r"\s+", "", strip_invisible(district)).rstrip(_COURT_TAIL)
    name = _COURT_AREA_RE.sub(r"\1", name)
    if not _HAS_COURT_RE.search(name):
        return (district.rstrip(_COURT_TAIL) or _MISSING) + suffix
    local = _LOCAL_COURT_RE.fullmatch(name)
    return local[1] + suffix if local else name


def _filled_court(fields: dict) -> str | None:
    """「管辖法院（辖区）」填的值，去掉末尾标点；空的、只剩标点的按没填（None），文书与出处都用这一个判断。"""
    return (_str_value(fields, "court_district") or "").rstrip(_COURT_TAIL) or None


def _no_arbitration_body_note(fields: dict) -> str:
    """arbitration_institution 取不到机构时的出处：抽取到了却没采用的写明，免得与审核页「仲裁机构」一栏显示的值对不上。"""
    name = _str_value(fields, "arbitration_institution")
    if name:
        return f"抽取到的「{name}」不在选定的仲裁方式里，没有采用，请律师核对后填写「仲裁机构」"
    return "没有取到仲裁机构名称，请律师填写「仲裁机构」"


def _court_note(fields: dict, district: str | None, note: str) -> str:
    """
    管辖句、致送的出处：系统推得出辖区（district）而「管辖法院（辖区）」是空的，说明律师清空了，先写缺哪一栏，
    免得推定依据看起来像已经填好（#422）。推不出的，note 里已写明原因；辖区已填的，不再请律师确定管辖法院。
    「填没填」与文书用同一个判断（_filled_court）。
    """
    if _filled_court(fields):
        return note.replace("，请律师确定管辖法院", "")
    if district is None:
        return note
    return f"「管辖法院（辖区）」未填，请律师填写；系统原来的推定依据：{note}"


def jurisdiction_text_field(fields: dict) -> dict:
    """争议条款之后的管辖句（第 13 题、补 6 的各种写法 + 工程所在地的模板原句）。"""
    mode, district, note = _jurisdiction(fields)
    if mode == "strategic":
        return {"value": None, "src": note}
    note = _court_note(fields, district, note)
    filled = _filled_court(fields) or _MISSING
    court = _court_in_text(filled)
    if mode == "arbitration":
        body = arbitration_institution(fields) or _MISSING
        if body == _MISSING and not _kind_changed_note(fields):  # 律师改过文书类型的，note 里已写请填写仲裁机构
            note += f"；{_no_arbitration_body_note(fields)}"
        text = f"故申请人向{body}提请仲裁。"
    elif mode in ("site", "delivery"):
        place, label = _site_place(fields, mode == "delivery")
        if not place:
            note = f"「{'交货地点' if mode == 'delivery' else '工程地点'}」未填，请律师填写；{note}"
        court_in_seat = _court_in_text(filled, "法院")
        text = (
            f"因{label}为{place or _MISSING}，属{court_in_seat}辖区"
            f"{_inferred_court_note(fields, place)}，故原告向{court}提起诉讼。"
        )
    elif mode == "general":
        text = f"{_GENERAL_JURISDICTION_BASIS}，故原告向{court}提起诉讼。"
    elif mode == "sign_place":
        place = _sign_place(fields)[0]
        if not place:
            note = f"「合同签订地（盖章页）」未填，请律师填写；{note}"
        text = f"合同签订地为{place or _MISSING}，故原告向{court}提起诉讼。"
    else:
        text = f"故原告向{court}提起诉讼。"
    return {
        "value": text,
        "src": note + "（管辖句由系统按律师规则生成，待核实）",
        "channel": "text",
    }


def addressee_field(fields: dict) -> dict:
    """「此致」下一行：XX人民法院 / XX仲裁委员会。"""
    mode, district, note = _jurisdiction(fields)
    if mode == "arbitration":
        body = arbitration_institution(fields)
        by_lawyer = _filled_by_lawyer(fields, "arbitration_institution")
        basis = "按律师填写的「仲裁机构」写" if by_lawyer else "合同约定的仲裁机构"
        if not body:
            basis = _no_arbitration_body_note(fields)
        return {"value": body or _MISSING, "src": _kind_changed_note(fields) or f"{basis}，待核实"}
    if mode == "strategic":
        return {"value": None, "src": note}  # 法院还是仲裁委要看战略合同
    court = _court_in_text(_filled_court(fields) or _MISSING)
    return {"value": court, "src": _court_note(fields, district, note) or "请律师填写受理法院"}


# ── 付款比例（质保金）────────────────────────────────────────────────────────
def parse_percent(raw: str | None) -> float | None:
    """「5%」→5；「无」「0」→0；识别不出返回 None。"""
    if raw is None:
        return None
    s = str(raw).strip()
    if s in ("无", "没有", "不涉及", "0", "0%"):
        return 0.0
    m = _PERCENT_RE.search(s)
    return float(m.group(1)) if m else None


def retention_stages(fields: dict) -> list[float]:
    """
    质保金分期比例：从质保金条款原文里取百分比（如「满一年付2%，满二年付3%」→ [2, 3]）；
    原文取不到或与质保金总比例对不上时，按总比例一期处理（如 [5]）。无质保金返回 []。
    """
    total = parse_percent(_str_value(fields, "retention_ratio"))
    text = _str_value(fields, "retention_clause_text") or ""
    stages = [float(x) for x in _PERCENT_RE.findall(text)]
    stages = [x for x in stages if 0 < x < 100]
    if total is not None and len(stages) > 2 and abs(stages[0] - total) < 1e-6:
        # 「质量保留金5%分二次支付，满1年支付3%，满2年支付2%」：开头的 5% 是总比例，不是一期
        rest = stages[1:]
        if abs(sum(rest) - total) < 1e-6:
            return rest
    if stages and (total is None or abs(sum(stages) - total) < 1e-6):
        return stages
    return [total] if total else []


def payable_ratio_options(fields: dict) -> dict[str, str]:
    """
    律师可选的「支付至 X%」→ 这样选是什么意思，比例大的在前：全部质保金到期 100%，逐期扣除未到期部分
    （如 100% 含全部质保金 / 97% 含第 1 期质保金 / 95% 不含质保金）。
    """
    stages = retention_stages(fields)
    options: dict[str, str] = {}
    for k in range(len(stages), -1, -1):
        if k == len(stages):
            note = "含全部质保金"
        elif k == 0:
            note = "不含质保金"
        else:
            note = "只含第 1 期质保金" if k == 1 else f"只含前 {k} 期质保金"
        options.setdefault(f"{100 - sum(stages[k:]):g}%", note)
    return options


# 「质保金」条款实为乙方另开银行质保保函（不从合同款里扣留）：如「同时乙方向甲方开具安装结算
# 金额5%，有效期至质保期满的银行质保保函」。条款里同时写了预留 / 扣留等字样时仍按质保金处理
# 正向确认：须写明「乙方（向甲方）开具 / 提供 / 出具 / 提交……保函」
_GUARANTEE_ISSUE_RE = re.compile(r"乙方[^。；;]{0,15}?(?:开具|提供|出具|提交)[^。；;]{0,40}?保函")
# 否定保函（「不采用银行保函」「无需提供保函」）
_GUARANTEE_NEGATED_RE = re.compile(r"(?:不采用|不提供|不出具|不需|无需|免于|不以)[^。；;]{0,10}?保函")
# 保函只是付款前提（「待乙方提交银行保函后支付」）：合同款里仍有待付的质保金
_PAY_AFTER_GUARANTEE_RE = re.compile(r"保函[^。；;]{0,8}?(?:后|方可|才)[^。；;]{0,6}?(?:支付|付款|付清|返还)")
# 现金质保金的写法：条款里出现「质保金」字样，或预留 / 扣留 / 返还等
_RETAINED_RE = re.compile(r"质保金|保修金|预留|扣留|留存|暂扣|扣除|扣减|暂留|保留|返还|退还|无息")


def retention_is_guarantee(fields: dict) -> bool:
    """
    合同的「质保金」只是乙方另开的银行质保保函，合同款里没有扣留质保金：须正向写明乙方开具保函，
    且没有否定保函、没有「保函后付款」、没有任何现金质保金写法；拿不准就按质保金问律师
    （#43 复审：不能只凭出现「保函」二字跳过律师确认）。
    """
    clause = re.sub(r"\s+", "", _str_value(fields, "retention_clause_text") or "")
    return (
        bool(_GUARANTEE_ISSUE_RE.search(clause))
        and not _GUARANTEE_NEGATED_RE.search(clause)
        and not _PAY_AFTER_GUARANTEE_RE.search(clause)
        and not _RETAINED_RE.search(clause)
    )


# 「支付至」比例由付款节点匹配得出时的来源前缀：retention 断点据此不再问律师
PAYABLE_FROM_STAGES = "按律师规则：付款节点"


def _payment_progress(fields: dict) -> tuple[list[PaymentStage], float, float] | None:
    """付款节点 + 已付比例 + 「已付 + 欠款」比例（%）；节点解析不出或金额缺失时返回 None。"""
    total, paid, unpaid = _amount_parts(fields)
    stages = parse_payment_stages(_case_payment(fields)[0])
    if not stages or not total or paid is None or unpaid is None:
        return None
    # 未到期的质保金不算本次到期的欠款（确认单（六）第 1 题，#138）：按到期部分匹配付款节点
    due = paid + unpaid - (undue_retention(fields) or 0)
    return stages, paid / total * 100, due / total * 100


def undue_retention(fields: dict) -> float | None:
    """
    审批表未付款里还没到期的质保金（#138）：未付质保金大于 0、不超过未付款，且推算的质保期晚于今天时
    返回质保金额；质保期推不出、已届满或数额不合理时返回 None（照旧，由质保金断点问律师）。
    """
    retention = parse_amount(_str_value(fields, "retention_unpaid_amount"))
    unpaid = parse_amount(_node(fields, "unpaid_amount").get("value"))
    if not retention or retention <= 0.005 or unpaid is None or retention > unpaid + 0.005:
        return None
    expiry = _warranty_expiry(fields)[0]
    return retention if expiry and expiry > _today() else None


def _case_payment(fields: dict) -> tuple[str | None, str | None]:
    """本案对应的付款条款文字与段名（一体化合同分设备 / 安装两段时只取本案那段，核对表 Q18 / Q22）。"""
    return case_payment_section(
        _str_value(fields, "payment_clause_text"),
        _str_value(fields, "contract_type"),
        parse_amount(_node(fields, "total_amount").get("value")),
        parse_amount(_node(fields, "contract_equipment_amount").get("value")),
        parse_amount(_node(fields, "contract_install_amount").get("value")),
    )


# 条款位置末尾的附注括号（「第8条（付款方式）」「（OCR识别）」）去掉；「第六条第（二）款」这类编号括号保留
_LOC_NOTE_RE = re.compile(r"\s*[（(](?![一二三四五六七八九十\d]{1,3}[）)])[^（()）]*[）)]\s*$")


def _payment_location(fields: dict) -> str:
    """付款条款位置，去掉末尾的附注括号。"""
    loc = _str_value(fields, "payment_clause_location") or ""
    while _LOC_NOTE_RE.search(loc):
        loc = _LOC_NOTE_RE.sub("", loc)
    return loc.strip()


def _concatenated_parent(fields: dict) -> str | None:
    """
    「3.1 设备合同付款方式」下各项印成「3.11、3.12、3.13、3.14」（父编号直接接项号，律师新案件核对）：
    付款条款里的分项编号恰好依次是 3.11 … 3.1n（n ≤ 9）时返回父编号「3.1」，起诉状按律师写法引成「第3.1.4条」
    （确认单（五）第 17 题）；否则返回 None，照原文编号写。父编号须有出处：条款位置就是「第3.1条」，或位置是
    「第3条」且条款原文开头保留了父标题「3.1 ……」。位置须是单一条款（去掉末尾附注括号后整串就是「第X条」
    「第X.Y条」）：「第3.1条及第3.2条」「第3.1条第（二）款」不算（#177 评审）。
    """
    loc_no = (single_article_no(_payment_location(fields)) or "").replace("．", ".")
    if not loc_no:
        return None
    nos = item_numbers(_case_payment(fields)[0])
    if loc_no.count(".") == 1:
        parent = loc_no
    elif nos and nos[0].startswith(f"{loc_no}.") and nos[0].count(".") == 1:
        parent = nos[0]  # 条款原文开头的父标题「3.1 设备合同付款方式：」
    else:
        return None
    # 条款原文保留了父标题时，父编号本身不算分项（#177 评审）
    items = [n for n in nos if n != parent]
    if not 2 <= len(items) <= 9 or items != [f"{parent}{i}" for i in range(1, len(items) + 1)]:
        return None
    return parent


def _stage_label(fields: dict, no: str) -> str:
    """
    节点编号 → 起诉状写法：多级编号写「第7.6条」；一级编号挂在条款位置后（「第二十八章第1项」）；
    一体化合同分段时带上段名（「第六条第（二）款安装付款方式第4项」「安装付款方式第6.2条」，与设备段的同号节点区分）；
    父编号直接接项号的（「3.1」下的「3.14」）写成「第3.1.4条」。
    """
    part = _case_payment(fields)[1]
    section = f"{part}付款方式" if part else ""
    if "." in no or "．" in no:
        parent = _concatenated_parent(fields)
        flat = no.replace("．", ".")
        if parent and flat.startswith(parent) and flat != parent:
            return f"{section}第{parent}.{flat[len(parent):]}条"
        return f"{section}第{no}条"
    loc = _payment_location(fields)
    return f"{loc}{section}第{no}项" if loc.startswith("第") else f"{section}第{no}项"


def payable_ratio_unmatched_note(fields: dict) -> str | None:
    """「已付 + 欠款」占比与付款节点都对不上时给律师的提示（「需处理」清单与出处共用）；对得上或无从判断返回 None。"""
    progress = _payment_progress(fields)
    if progress is None:
        return None
    stages, _, due = progress
    if match_cumulative(stages, due):
        return None
    cums = "、".join(f"{s.end:g}%" for s in stages)
    return (
        f"已付 + 欠款占合同总价 {_plain_number(due)}%，与付款条款各节点的累计比例（{cums}）都对不上："
        "可能调过价、实际台数与合同不同或质保金到期时间不统一，请律师手动核对"
    )


def payable_ratio_field(fields: dict) -> dict | None:
    """
    「被告应按合同约定支付至__合同款」（确认单（五）第 3 题、律师反馈）：
    先用「已付 + 欠款」占合同总价的比例匹配付款条款的累计节点，对上即取该比例；
    都对不上交律师核对（留空；合同有质保金时 retention 断点照样请律师选，律师选的值不被覆盖）。
    付款条款解析不出（或金额缺失）时按质保金：无质保金 100%（质保金约定标了待核实、不只是 OCR 的，跟着标），
    没读到质保金比例（含只写了金额）、或只是乙方另开银行质保保函的 100%、待核实，有质保金由 retention 断点问律师。
    只有保函、但付款节点解析得出却对不上的，按「都对不上」处理：留空，也不进断点（retention_node 遇保函直接跳过）。
    律师在断点留空的记为律师已答、值为空（起诉状写【待补充】），这里不再兜底；末尾的 100% 只在没经过断点时出现。
    """
    progress = _payment_progress(fields)
    if progress is not None:
        stages, _, due = progress
        hit = match_cumulative(stages, due)
        if hit:
            label = _stage_label(fields, hit.no) if hit.no else "付款条款"
            return {
                "value": f"{hit.end:g}%",
                "src": f"{PAYABLE_FROM_STAGES}：已付 + 欠款占合同总价 {_plain_number(due)}%，与{label}付至 {hit.end:g}% 相符"
                # 比例依赖付款条款原文：原文未找到 / OCR / 待核实要带到比例上（#54 评审）
                + _source_risk_note(fields, "payment_clause_text", "付款条款"),
            }
        return {"value": None, "src": f"{payable_ratio_unmatched_note(fields)}，待核实"}
    ratio = parse_percent(_str_value(fields, "retention_ratio"))
    if ratio and retention_is_guarantee(fields):
        return {
            "value": "100%",
            "src": f"合同约定的 {ratio:g}% 为乙方开具的银行质保保函，未扣留合同款，待核实",
        }
    if ratio == 0:
        return {"value": "100%", "src": "合同无质保金" + _unverified_note(fields, "retention_ratio", "质保金约定")}
    if ratio is None:
        return {"value": "100%", "src": f"{_not_taken(fields, 'retention_ratio', '质保金约定', '未识别到质保金约定')}，待核实"}
    return {"value": "100%", "src": f"合同质保金 {ratio:g}%，请确认支付比例，待核实"}


def _owed_payment_stages(fields: dict) -> list[PaymentStage] | None:
    """欠款对应的付款节点；「已付 + 欠款」与节点对不上时不引用（返回 None，退回归纳句）。"""
    progress = _payment_progress(fields)
    if progress is None:
        return None
    stages, paid, due = progress
    if not match_cumulative(stages, due):
        return None
    return owed_stages(stages, paid, due) or None


def payment_cite_location_field(fields: dict) -> dict | None:
    """
    「依据合同___约定」：只写欠款对应的付款节点，条款号写到该项（确认单（五）第 3 题，如「第7.6条、第7.8条」）。
    匹配不上付款节点时沿用抽取的付款条款位置。
    """
    owed = _owed_payment_stages(fields)
    labels = list(dict.fromkeys(_stage_label(fields, s.no) for s in owed if s.no)) if owed else []
    # 共用前缀只写一次：「第二十八章第1项、第2项」「安装付款方式第6.2条、第6.3条」
    head = re.match(r"(.*)第[^第]+[项条]$", labels[0]) if labels else None
    prefix = head.group(1) if head else ""
    if prefix:
        labels = [labels[0]] + [lb.removeprefix(prefix) for lb in labels[1:]]
    if not labels:
        # 匹配不上，或付款条款本身没有分项编号：沿用抽取的付款条款位置（付款条款原文出处写得更细时用更细的）
        node = _refined_payment_location(fields)
        if node.get("value"):
            # 节点对不上时写明为何退回条款位置，提醒律师写到具体的项（#132 评审）
            unmatched = payable_ratio_unmatched_note(fields)
            if unmatched:
                node["src"] = f"{node.get('src') or ''}（{unmatched}；引用退回条款位置，请律师核对应写到哪一项，待核实）"
            elif _case_payment(fields)[1] is None and split_payment_sections(_str_value(fields, "payment_clause_text")):
                # 一体化合同分设备 / 安装两段，判断不出本案诉哪一段（如两段金额相等、合同类型不明，#173 评审）
                node["src"] = (
                    f"{node.get('src') or ''}（付款条款分设备、安装两段，判断不出本案诉哪一段，"
                    "引用退回条款位置，请律师核对应写到哪一段哪一项，待核实）"
                )
            return node
        return _payment_unread(fields)
    src = "按律师规则：欠款对应的付款节点"
    parent = _concatenated_parent(fields)
    if parent:
        raw = "、".join(dict.fromkeys(s.no for s in owed if s.no))
        src += f"（合同原文编号为「{raw}」，系第{parent}条下的分项，按律师写法引为第{parent}.X条）"
    return {
        "value": "、".join(labels),
        "src": src + _source_risk_note(fields, "payment_clause_text", "付款条款"),
    }


_TOP_ARTICLE_RE = re.compile(r"第\s*(\d{1,2})\s*条")
_SUB_ARTICLE_RE = re.compile(r"第\s*(\d{1,2}(?:[.．]\d{1,2}){1,3})\s*条")


def _refined_payment_location(fields: dict) -> dict:
    """
    付款条款位置只写到「第4条」、而付款条款原文的出处写的是「第4.2条」时，用更细的「第4.2条」（#127：
    律师写「依据合同第4.2条项下约定」）。只在原文出处的编号以位置的编号开头时替换（4 → 4.2），否则照旧。
    位置去掉末尾附注括号后须整个就是一个「第X条」：「第4条及第6条」「第4条第3款」「第4条（二）」还写着别处或款项，
    换掉就丢了，照旧写抽取的位置（#423）。已知例外：括号里写的是条款内容时（「第4条（第3款）」）仍当附注去掉、照旧细化。
    出处里有不止一个不同的子项编号时（「第四条第4.1条、第4.2条」）也不替换，只取一个会丢掉其余的（#427）。
    """
    node = dict(_node(fields, "payment_clause_location"))
    loc = str(node.get("value") or "")
    while _LOC_NOTE_RE.search(loc):
        loc = _LOC_NOTE_RE.sub("", loc)
    top = _TOP_ARTICLE_RE.fullmatch(loc.strip())
    text_src = re.sub(r"《[^》]*》", "", str(_node(fields, "payment_clause_text").get("src") or ""))
    sub = _SUB_ARTICLE_RE.search(text_src)
    if not top or not sub or re.split(r"[.．]", sub.group(1))[0] != top.group(1):
        return node
    if len({no.replace("．", ".") for no in _SUB_ARTICLE_RE.findall(text_src)}) > 1:
        return node
    refined = f"第{sub.group(1)}条"
    node["value"] = refined
    # 细化的编号取自付款条款原文的出处：原文是 OCR / 待核实的，风险标记一并带上（#132 评审）
    node["src"] = (
        f"{node.get('src') or ''}（付款条款原文出自{refined}，比抽取的位置「{top.group(0)}」更具体）"
        + _source_risk_note(fields, "payment_clause_text", "付款条款")
    )
    node.pop("anchor", None)
    node.pop("anchor_literal", None)
    return node


def _payment_unread(fields: dict) -> dict | None:
    """付款条款没取到的原因：分不清本案合同（#369）、识别失败（#406）、页数用完（#85 评审）、只有审批表引述（#366）；起诉状【待补充】带上。"""
    if unclear := _contract_unclear(fields, "payment_clause_text", "payment_clause_summary"):
        return {"value": None, "src": f"{unclear}，付款条款未取，请查看本案合同"}
    if failed := unread_by_failure(fields, "payment_clause_text", "payment_clause_summary"):
        return {"value": None, "src": f"{failed}，付款条款未读到，请查看合同材料"}
    if unread_by_budget(fields, "payment_clause_text", "payment_clause_summary"):
        return {"value": None, "src": f"{OCR_BUDGET_HINT}，付款条款未读到，请查看合同材料"}
    if _empty_with(fields, CLAUSE_QUOTED_HINT, "payment_clause_text", "payment_clause_summary"):
        src = f"审批表等材料引述了付款条款，未取得该条款的合同原文（{CLAUSE_QUOTED_HINT}），请查看合同材料"
        return {"value": None, "src": src}
    return None


_STAGE_TITLE_RE = re.compile(r"^[^，,。；;：:]{1,12}[：:]")


def payment_cite_text_field(fields: dict) -> dict | None:
    """
    「依据合同第X条约定，___。」：欠款对应的付款节点照抄原文、加引号（确认单（五）第 3 题选 A）；
    匹配不上付款节点时沿用 AI 归纳的付款条款（待核实）。
    """
    owed = _owed_payment_stages(fields)
    if not owed:
        for key in ("payment_clause_summary", "payment_clause_text"):  # 没有归纳时退回原文（确认单第 8 题）
            node = _node(fields, key)
            if _has_words(node.get("value")):
                return dict(node)
        return _payment_unread(fields)
    # 去掉节点开头的小标题（「结算款及质保保函：」「验收款：」），其余照抄
    texts = list(dict.fromkeys(_STAGE_TITLE_RE.sub("", s.text).rstrip("。.") for s in owed))
    return {
        "value": "“" + "；".join(texts) + "”",
        "src": "按律师规则：照抄欠款对应的付款节点原文，待核实"
        + _source_risk_note(fields, "payment_clause_text", "付款条款"),
    }


# ── 统一入口 ──────────────────────────────────────────────────────────────────
# (字段, 派生函数, 是否覆盖抽取值)。覆盖=True：规则比 LLM 抽取更可靠，派生得出就替换；
# 覆盖=False：只在缺失或上次也是派生值时填。顺序有依赖：原告名称在信息表查询之前，
# 管辖辖区在管辖句之前，台数在前。
_DERIVERS: list[tuple[str, Callable[[dict], dict | None], bool]] = [
    ("plaintiff_name_final", plaintiff_name_field, True),
    ("defendant_name", defendant_name_field, True),
    ("plaintiff_rep_label", plaintiff_rep_label_field, True),
    ("plaintiff_phone", plaintiff_phone_field, True),
    ("plaintiff_credit_code", _registry_field("credit_code"), True),
    ("plaintiff_person_in_charge", plaintiff_rep_field, True),
    ("plaintiff_address", _registry_field("address"), True),
    ("contract_action", contract_action_field, True),
    ("price_term", price_term_field, True),
    ("elevator_qty_contract", elevator_qty_contract_field, True),
    ("elevator_qty", elevator_qty_field, True),
    ("document_kind", document_kind_field, False),  # 移交句、违约条款引用按它选称谓，须在两者之前
    ("handover_text", handover_text_field, False),
    # 诉请金额依赖支付至比例；违约金、措辞、算式、应付金额又依赖诉请金额（#138）
    ("payable_ratio", payable_ratio_field, False),
    ("claim_amount", claim_amount_field, True),
    ("interest_term", interest_term_field, True),
    ("breach_clause_sentence", breach_clause_sentence_field, False),
    ("interest_rate_basis", interest_basis_field, False),
    ("penalty_cap", penalty_cap_field, True),
    ("penalty_daily_text", penalty_daily_text_field, True),
    ("penalty_start_date", penalty_start_date_field, True),
    ("penalty_until_date", penalty_until_date_field, True),
    ("penalty_amount", penalty_amount_field, True),
    ("debt_term", debt_term_field, True),
    ("warranty_expiry_sentence", warranty_expiry_field, True),
    ("contract_total_stated", contract_total_stated_field, True),
    ("contract_total_breakdown", contract_total_breakdown_field, True),
    ("supplement_sentence", supplement_sentence_field, True),
    ("paid_note", paid_note_field, True),
    ("unpaid_note", unpaid_note_field, True),
    ("court_district", court_district_field, False),
    ("jurisdiction_text", jurisdiction_text_field, False),
    ("addressee", addressee_field, False),
    ("payment_cite_location", payment_cite_location_field, True),
    ("payment_cite_text", payment_cite_text_field, True),
    # 依赖 payable_ratio（核对 总价 × 比例 是否等于 已付 + 欠款），放在它后面
    ("payable_amount", payable_amount_field, True),
]


# 派生字段的值从哪来（审核工作区材料面板的说明用，PR #314 维护者决定第 1 点）：按上面 _DERIVERS 逐个归类，不靠模型判断。
#   plaintiff_table —— 取自《原告信息表》（全所共用底表，不在案件材料里）：信用代码、负责人、住址（确认单第 7 题，
#                      docs/agents/complaint-rules.md「原告信息表」）；负责人另按规则给总公司加职务，值仍以表为准
#   lawyer_fixed    —— 律师给定的固定值：原告电话（确认单第 7 题「电话一律用律师给定的固定号码」）
#   rule            —— 其余按律师确认的规则由已抽取字段推出（违约金、起算日、管辖法院等）。原告名称、被告名称按规则
#                      取自合同盖章页乙方 / 甲方（原告名称在乙方读不到时会用原告信息表补全称），归 rule，交维护者确认
# 新加派生字段时在这里归类；tests/test_material_field_notes.py 守着两表的字段一一对应
# 按规则推出的单独起名：同等命中列上游候选的只有这一种（agent/state.SameHitLocation、material_location.locate_noted_fields）
RuleSource = Literal["rule"]
RULE_SOURCE: RuleSource = "rule"
DerivedSource = Literal[RuleSource, "plaintiff_table", "lawyer_fixed"]
DERIVED_SOURCES: dict[str, DerivedSource] = {
    "plaintiff_name_final": "rule",
    "defendant_name": "rule",
    "plaintiff_rep_label": "rule",
    "plaintiff_phone": "lawyer_fixed",
    "plaintiff_credit_code": "plaintiff_table",
    "plaintiff_person_in_charge": "plaintiff_table",
    "plaintiff_address": "plaintiff_table",
    "contract_action": "rule",
    "price_term": "rule",
    "elevator_qty_contract": "rule",
    "elevator_qty": "rule",
    "handover_text": "rule",
    "payable_ratio": "rule",
    "claim_amount": "rule",
    "interest_term": "rule",
    "breach_clause_sentence": "rule",
    "interest_rate_basis": "rule",
    "penalty_cap": "rule",
    "penalty_daily_text": "rule",
    "penalty_start_date": "rule",
    "penalty_until_date": "rule",
    "penalty_amount": "rule",
    "debt_term": "rule",
    "warranty_expiry_sentence": "rule",
    "contract_total_stated": "rule",
    "contract_total_breakdown": "rule",
    "supplement_sentence": "rule",
    "paid_note": "rule",
    "unpaid_note": "rule",
    "document_kind": "rule",
    "court_district": "rule",
    "jurisdiction_text": "rule",
    "addressee": "rule",
    "payment_cite_location": "rule",
    "payment_cite_text": "rule",
    "payable_amount": "rule",
}


def derived_source(key: str) -> DerivedSource:
    """派生字段的值从哪来（见 DERIVED_SOURCES）；表里没有的按规则推出算。"""
    return DERIVED_SOURCES.get(key, "rule")


# 派生规则会把上游字段的出处照抄在开头的派生字段 → 抄的是哪一栏（栏目简称），改写出处时用。
# 这些字段都不在冲突断点里问律师（tests/test_copied_lawyer_source.py 守着），_was_copied 据此认旧会话
_COPIED_FROM: dict[str, str] = {
    "claim_amount": "未付金额",
    "contract_total_stated": "合同总价",
    "payment_cite_location": "付款条款位置",
    "payment_cite_text": "付款条款",
    "penalty_amount": "违约金起算日",
}


def _not_lawyer_src(key: str, node: dict) -> dict:
    """
    派生规则给出的值不是律师在这一栏改的（#433）：照抄来的「律师…」出处前面写明依据哪一栏，如「依据「未付金额」：律师确认修改」，
    律师再改上游时照常重推。原出处整段留着，后面接的说明与「待核实」「OCR」等字样照旧起作用；
    旧值的页码、来源文件不留，否则材料面板会拿它配上说明里提到的别的文件去跳页。
    不能只看 derived 标记：律师改派生字段时只换值和出处，标记还在（nodes._apply_decisions、前端 applyEditMap）。
    """
    if not is_lawyer_confirmed(node):
        return node
    return {**without_old_location(node), "src": f"依据「{_COPIED_FROM.get(key, '其他栏目')}」：{node['src']}"}


def _was_copied(key: str, node: object) -> bool:
    """
    #433 之前保存的案件：派生字段上的「律师确认修改」是分析暂停时从上游抄来的，不是律师改的这一栏——暂停时不问这几栏，
    律师在审核页改的写「律师人工确认修改」。认的是已存下的旧字样，写回措辞以后改了这里也不跟着改。
    案件过了保留期（config.CASE_RETENTION_DAYS）就清掉，届时可删。
    """
    return (
        key in _COPIED_FROM
        and isinstance(node, dict)
        and bool(node.get("derived"))
        and str(node.get("src") or "").startswith("律师确认修改")
    )


def _is_empty(node: object) -> bool:
    value = node.get("value") if isinstance(node, dict) else node
    return value is None or str(value).strip() == ""


# 派生字段 → 缺了就推不出它的上游字段（key，审核页上的名称，怎样算有值）：推不出时据此告诉律师缺哪一项（#422）
_Reader = Callable[[object], object]
_REQUIRED_BASIS: dict[str, tuple[tuple[str, str, _Reader], ...]] = {
    "plaintiff_name_final": (("contract_party_b", "合同乙方（盖章页）", str),),
    "defendant_name": (("contract_party_a", "合同甲方（盖章页）", str),),
    "elevator_qty_contract": (("elevator_qty_by_contract", "台数（合同）", parse_qty),),
    "claim_amount": (("unpaid_amount", "未付金额", parse_amount),),
    "contract_total_stated": (("total_amount", "合同总价", parse_amount),),
    "payable_amount": (("paid_amount", "已付金额", parse_amount), ("claim_amount", "诉请金额", parse_amount)),
    "payment_cite_location": (("payment_clause_location", "付款条款位置", str),),
    "payment_cite_text": (("payment_clause_text", "付款条款原文", str),),
}


def lacking_basis_note(fields: dict, key: str) -> str:
    """派生字段推不出的原因：必需的上游字段是空的写缺哪一项，填了但读不出数字的写哪一项写法认不出；都不是为空串。"""
    empty = unreadable = ""
    for basis, label, read in _REQUIRED_BASIS.get(key, ()):
        text = _str_value(fields, basis)
        if text is None:
            empty += f"「{label}」"
        elif read(text) is None:
            unreadable += f"「{label}」"
    reasons = [f"缺{empty}，推不出这一项"] if empty else []
    if unreadable:
        reasons.append(f"{unreadable}的写法认不出，请填阿拉伯数字")
    return "；".join(reasons)


def _lost_basis_note(fields: dict, key: str) -> str:
    """依据没了、推不出的原因：上游字段缺了或认不出的写明是哪一项（lacking_basis_note），其余（如不再适用）只说依据变了。"""
    return lacking_basis_note(fields, key) or "依据的内容已变更"


def apply_derived_fields(fields: dict, edited_key: str | None = None) -> dict:
    """
    就地补齐/刷新派生字段（律师修改过的值不覆盖），返回 fields 以便链式调用。
    edited_key：这次是替律师改过的这一栏看来源（review_checks.recheck_edited），fields 里是它原来的样子。推不出时只写原因，
    不说「值已清除，待补充」——页面上这一栏的值是律师填的，没有清掉。
    """
    for key, derive, override in _DERIVERS:
        node = fields.get(key)
        if _was_copied(key, node):
            node = fields[key] = _not_lawyer_src(key, node)
        if is_lawyer_confirmed(node):
            continue
        was_derived = isinstance(node, dict) and bool(node.get("derived"))
        if not (_is_empty(node) or override or was_derived):
            continue
        result = derive(fields)
        if result is not None:
            fields[key] = {**_not_lawyer_src(key, result), "derived": True}
        elif was_derived:
            # 之前由规则推出、现在依据没了（如律师改了上游字段）：清掉旧推定值，不留过期结论
            note = _lost_basis_note(fields, key)
            if key != edited_key:
                note += "，原自动填写的值已清除，待补充"
            fields[key] = {"value": None, "src": note, "derived": True}
    return fields


# ── 受「分不清本案合同」影响的字段（#586）────────────────────────────────────
# 派生字段此刻靠哪些字段推出：各组分别看，一组里有值的看有值的，都没有值才看为什么没有
_BasisGroups = tuple[tuple[str, ...], ...]
_BREACH_BASIS: _BasisGroups = (("breach_interest_rate_text", "breach_clause_text"),)
# 约定的管辖方式 → 推定法院要看的地点（被告所在地、点名的法院与合同里写的地点无关）
_PLACE_BASIS: dict[str, tuple[str, ...]] = {
    "site": ("project_site",),
    "delivery": ("delivery_place",),
    "sign_place": ("contract_sign_place", "contract_sign_place_cover"),
    "plaintiff": ("plaintiff_address",),
    "appendix": ("arbitration_institution",),
}


def _court_groups(fields: dict) -> _BasisGroups:
    """管辖法院：争议条款与它指向的地点；律师改过文书类型的，系统不再按合同推，等的是律师填写。"""
    if _kind_changed_note(fields):
        return ()
    place = _PLACE_BASIS.get(_jurisdiction_core(fields)[0])
    return (("dispute_clause_text",), place) if place else (("dispute_clause_text",),)


def _addressee_groups(fields: dict) -> _BasisGroups:
    """管辖句、致送：约定仲裁的还要看仲裁机构（机构名是从争议条款里截出来的不看）。"""
    groups = _court_groups(fields)
    if not groups or _jurisdiction_core(fields)[0] != "arbitration":
        return groups
    body, extracted = arbitration_institution(fields), _compact(_str_value(fields, "arbitration_institution"))
    from_clause = body and not (extracted and body.startswith(extracted))
    return groups if from_clause else (*groups, ("arbitration_institution",))


def _registry_groups(fields: dict) -> _BasisGroups:
    """原告信息表三栏：原告名称定了，查不到就是表里没有，与分不清合同无关。"""
    return () if _str_value(fields, "plaintiff_name_final") else (("contract_party_b",),)


def _payable_ratio_groups(fields: dict) -> _BasisGroups:
    """支付至比例：先按付款节点，算不出付款进度的才看质保金。"""
    payment = ("payment_clause_text",)
    return (payment,) if _payment_progress(fields) else (payment, ("retention_ratio",), ("retention_clause_text",))


def _penalty_start_groups(fields: dict) -> _BasisGroups:
    """按日违约金的起算日：欠款是质保金的看质保期与返还条件，其余看付款期限；没有验收日期时推不出，与合同无关。"""
    if not _str_value(fields, "acceptance_latest_date"):
        return _BREACH_BASIS
    due = (("warranty_period",), ("retention_clause_text",)) if _debt_is_retention(fields) else (("payment_clause_text",),)
    return (*_BREACH_BASIS, *due)


def _penalty_amount_groups(fields: dict) -> _BasisGroups:
    """违约金金额：按日计付的由每日金额与起算日算出，其余直接看违约条款。"""
    return (("penalty_daily_text",), ("penalty_start_date",)) if is_daily_amount_penalty(fields) else _BREACH_BASIS


def _payment_location_groups(fields: dict) -> _BasisGroups:
    """引用的条款号：付款节点自带完整编号（「7.6」）的，不看抽取的条款位置。"""
    numbers = [stage.no for stage in _owed_payment_stages(fields) or [] if stage.no]
    whole = bool(numbers) and all(re.search(r"[.．]", no) for no in numbers)
    return (("payment_clause_text",),) if whole else (("payment_clause_text",), ("payment_clause_location",))


def _payment_text_groups(fields: dict) -> _BasisGroups:
    """引用的付款条款：对得上付款节点的照抄原文，否则用归纳，没有归纳才用原文。"""
    if _owed_payment_stages(fields):
        return (("payment_clause_text",),)
    if _str_value(fields, "payment_clause_summary"):
        return (("payment_clause_summary",),)
    return (("payment_clause_summary", "payment_clause_text"),)


# 派生字段 → 推出它的合同字段（或前面的派生字段）。按当前写法看哪几栏会变的用函数取。空的是出处照抄上游的，上游的标记
# 随出处带来，不用另列。新加派生字段时在这里归类；与合同无关的列在 tests/test_several_contracts.py 的名单里
_CONTRACT_BASIS: dict[str, _BasisGroups | Callable[[dict], _BasisGroups]] = {
    "plaintiff_name_final": (("contract_party_b",),),
    "defendant_name": (("contract_party_a",),),
    "plaintiff_credit_code": _registry_groups,
    "plaintiff_person_in_charge": _registry_groups,
    "plaintiff_address": _registry_groups,
    "elevator_qty_contract": (("elevator_qty_by_contract",),),
    "document_kind": (("dispute_clause_text",),),
    "handover_text": (("handover_clause_text",), ("payment_clause_text",)),
    "payable_ratio": _payable_ratio_groups,
    "claim_amount": (),
    "interest_term": _BREACH_BASIS,
    "breach_clause_sentence": (*_BREACH_BASIS, ("breach_interest_clause_location",)),
    "interest_rate_basis": _BREACH_BASIS,
    "penalty_cap": _BREACH_BASIS,
    "penalty_daily_text": _BREACH_BASIS,
    "penalty_start_date": _penalty_start_groups,
    "penalty_amount": _penalty_amount_groups,
    "warranty_expiry_sentence": (),
    "contract_total_stated": lambda fields: (
        (("contract_total_in_contract",),) if _str_value(fields, "supplement_agreement") else ()
    ),
    "contract_total_breakdown": (),
    "court_district": _court_groups,
    "jurisdiction_text": _addressee_groups,
    "addressee": _addressee_groups,
    "payment_cite_location": _payment_location_groups,
    "payment_cite_text": _payment_text_groups,
}


def contract_unclear_fields(fields: dict) -> list[str]:
    """
    受「分不清本案合同」影响的字段，审核页把它们合成一件事（#586）：先是出处带标记的（没取的、要核对是不是取自本案合同的，
    clause_source.mark_contract_unclear 写入，照抄上游出处的派生字段也带着），再按 _CONTRACT_BASIS 往下找由它们推出的派生字段，
    后者的出处不一定写着原因。律师改过的、不是系统推出的值不算。状态正常的也可能在内，页面只列要处理的。
    """
    hit = {
        key for key, node in fields.items()
        if isinstance(node, dict) and CONTRACT_UNCLEAR_HINT in str(node.get("src") or "")
    }

    def affected(group: tuple[str, ...]) -> bool:
        filled = [key for key in group if not _is_empty(fields.get(key))]
        return not hit.isdisjoint(filled or group)

    for key, _derive, _override in _DERIVERS:
        node, basis = fields.get(key), _CONTRACT_BASIS.get(key, ())
        if not isinstance(node, dict) or is_lawyer_confirmed(node) or not (node.get("derived") or _is_empty(node)):
            continue
        if any(affected(group) for group in (basis(fields) if callable(basis) else basis)):
            hit.add(key)
    return [key for key in fields if key in hit]
