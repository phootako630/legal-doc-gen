# 管辖判断修复（新案卷核对 + 律师校准时 LLM 裁判发现）：
# 1. 争议条款写明选哪一种方式时，仲裁机构以选中项为准（条款写法 → 选中 / 未选等情况的测试在 test_dispute_choice.py，#184）；
# 2. 「XX市某某小区」里的「小区」不是行政区，不推成「XX市某某小区人民法院」；
# 3. 合同没有争议条款按未约定、没读到交律师；
# 4. 仲裁机构只写在合同附录里、争议条款没写法院，也算约定仲裁（含仲裁委员会的分会）；条款指向附录而附录没读到的，
#    暂按民事起诉状并交律师核实（只认把争议解决本身交给附录的写法）；
# 5. 从条款截分会名：泛称（任一 / 所属分会）、列了几个分会的不并进机构名，抽取值只有总会名时带上条款里的分会；
# 6. 开发区、园区等功能区不拼成法院名，名称本身含「市」字的区市不拆错（#364）；
# 7. 名称里另含「市 / 县 / 旗」字、像营区街区的正式区县照常推，省名漏写「省」字等开头清理干净（#371）。
# 8. 律师把「管辖法院（辖区）」填成法院全称时，管辖句、「法院辖区」半句、致送都不重复写「人民法院」（#426）。
# 全部虚构数据。
import pytest

from app.services.derived_fields import apply_derived_fields, derive_court_district


@pytest.mark.parametrize(
    ("address", "court"),
    [
        ("山东省肥城市某某名园小区工地", "肥城市"),  # 小区不是区；肥城是县级市
        ("泰安市肥城市某某镇", "肥城市"),
        ("济南市历下区某某小区", "济南市历下区"),  # 真正的市辖区照常
        ("青岛市黄岛区某某社区", "青岛市黄岛区"),
        ("某某市某某花园小区", None),  # 推不出就不推，交律师填
        ("某某市某某校区", None),
        ("某某市校区", None),
        ("某某市某某厂区", None),
        ("某某市某某景区", None),
        ("某某市某某片区", None),
        ("某某市某某街区", None),
        ("某某市某某营区", None),
        # 「矿区」有真实的市辖区，照常推定（#167 评审）
        ("河北省石家庄市井陉矿区某某路", "石家庄市井陉矿区"),
        ("邯郸市峰峰矿区某某镇", "邯郸市峰峰矿区"),
    ],
)
def test_residential_compound_is_not_district(address, court):
    assert derive_court_district(address) == court


# 只写县级市名也能推定的名单（确认单（六）B）：收江苏、湖南、山东，2026-12-22 逐省核对（来源见 _COUNTY_CITIES_BY_PARENT 注释）；
# 章丘、即墨、蓬莱已撤市设区，不在其列；别省的县级市须连地级市写全。期望值在这里另写一份，不从代码的常量读
_COUNTY_CITIES = {
    "江苏": {
        "无锡市": "江阴 宜兴", "徐州市": "新沂 邳州", "常州市": "溧阳", "苏州市": "常熟 张家港 昆山 太仓",
        "南通市": "启东 如皋 海安", "盐城市": "东台", "扬州市": "仪征 高邮", "镇江市": "丹阳 扬中 句容",
        "泰州市": "兴化 靖江 泰兴",
    },
    "湖南": {
        "长沙市": "浏阳 宁乡", "株洲市": "醴陵", "湘潭市": "湘乡 韶山", "衡阳市": "耒阳 常宁", "邵阳市": "武冈 邵东",
        "岳阳市": "汨罗 临湘", "常德市": "津市", "益阳市": "沅江", "郴州市": "资兴", "永州市": "祁阳", "怀化市": "洪江",
        "娄底市": "冷水江 涟源", "湘西州": "吉首",
    },
    "山东": {
        "青岛市": "胶州 平度 莱西", "枣庄市": "滕州", "烟台市": "龙口 莱阳 莱州 招远 栖霞 海阳",
        "潍坊市": "青州 诸城 寿光 安丘 高密 昌邑", "济宁市": "曲阜 邹城", "泰安市": "新泰 肥城", "威海市": "荣成 乳山",
        "德州市": "乐陵 禹城", "聊城市": "临清", "滨州市": "邹平",
    },
}
_COUNTY_CITY_ROWS = [
    (province, city, name)
    for province, cities in _COUNTY_CITIES.items()
    for city, names in cities.items()
    for name in names.split()
]


@pytest.mark.parametrize(("province", "count"), [("江苏", 21), ("湖南", 19), ("山东", 26)])
def test_county_level_cities_by_bare_name(province, count):
    names = {name for p, _, name in _COUNTY_CITY_ROWS if p == province}
    assert len(names) == count
    for name in names:
        assert derive_court_district(f"{name}某某项目") == f"{name}市", name


@pytest.mark.parametrize(("province", "city", "name"), _COUNTY_CITY_ROWS)
def test_county_city_under_its_parent_city(province, city, name):
    """
    县级市名前写了上级地级市（自治州）、所在省，省不省「市 / 州 / 省」字都推得出；写了别的省、市的不推（#370 评审）。
    漏写「省」字又连写地级市的，县级市须写「市」字（「湖南长沙市浏阳河畔」不是浏阳市，#386 评审）。
    """
    for prefix in (province + city, province + city[:2]):
        assert derive_court_district(f"{prefix}{name}虚构项目") is None, prefix
        assert derive_court_district(f"{prefix}{name}市虚构路1号") == f"{name}市", prefix
    for prefix in (city, city[:2], province, f"{province}省{city}"):
        assert derive_court_district(f"{prefix}{name}虚构项目") == f"{name}市", prefix
        assert derive_court_district(f"{prefix}{name}市虚构路1号") == f"{name}市", prefix
    other_province = "山东" if province != "山东" else "江苏"
    assert derive_court_district(f"南京{name}虚构项目") is None
    assert derive_court_district(f"{other_province}{name}虚构项目") is None


@pytest.mark.parametrize(
    "address",
    [
        "章丘某某项目", "即墨某某项目", "蓬莱某某项目",  # 已撤市设区
        "义乌某某项目",  # 名单外省份的县级市，没写「市」不推
    ],
)
def test_bare_name_outside_county_city_list_not_inferred(address):
    assert derive_court_district(address) is None


# ── 开发区、园区等功能区与名称含「市」字的区市（#364）────────────────────────────────────────────
@pytest.mark.parametrize(
    "address",
    [
        # 写没写「市」字结果一致
        "江苏省苏州市工业园区虚构路1号", "苏州工业园区虚构路1号",
        "哈尔滨市经济技术开发区虚构路1号",
        "合肥市高新区虚构路1号", "合肥高新区虚构路1号", "合肥市高新技术产业开发区虚构路1号",
        "南京经开区虚构路1号", "合肥经开区虚构路1号", "合肥市经开区虚构路1号",
        "南京市江北新区虚构路1号", "无锡市新区虚构路1号",
        # 度假区、示范区、管理区；「怀化市洪江管理区」不是洪江市
        "苏州市虚构旅游度假区虚构路1号", "湘潭市虚构示范区虚构路1号", "岳阳市虚构管理区虚构路1号",
        "湖南省怀化市洪江管理区虚构路1号",
        # 别的市的「滨海新区」是功能区
        "温州市滨海新区虚构路1号",
        # 其他常见的功能区通称
        "苏州市工业集中区虚构路1号", "周口市产业集聚区虚构路1号", "苏州市自贸试验区虚构路1号",
        "青岛市出口加工区虚构路1号", "苏州市虚构商务区虚构路1号", "深圳市深汕特别合作区虚构路1号",
        "苏州市综合保税区虚构路1号", "苏州市虚构工业区虚构路1号",
    ],
)
def test_function_zone_is_not_inferred(address):
    assert derive_court_district(address) is None


@pytest.mark.parametrize(
    ("address", "court"),
    [
        # 名称恰好像功能区的正式市辖区
        ("上海市浦东新区虚构路1号", "上海市浦东新区"),
        ("天津市滨海新区虚构路1号", "天津市滨海新区"),
        ("沈阳市沈北新区虚构路1号", "沈阳市沈北新区"),
        ("重庆市两江新区虚构路1号", "重庆市两江新区"),
        ("广东省清远市清新区虚构路1号", "清远市清新区"),
        ("长春市绿园区虚构路1号", "长春市绿园区"),
        ("长春绿园区虚构路1号", "长春市绿园区"),
        ("商丘市梁园区虚构路1号", "商丘市梁园区"),
        ("张家口市下花园区虚构路1号", "张家口市下花园区"),
        ("天津市南开区虚构路1号", "天津市南开区"),
        # 挂在县级市名下的功能区按县级市
        ("苏州市昆山开发区虚构路1号", "昆山市"),
        ("昆山市经开区虚构路1号", "昆山市"),
        ("昆山市花桥国际商务区虚构路1号", "昆山市"),
        ("常德市津市高新区虚构路1号", "津市市"),
        # 省「市」字的特例只认地址开头
        ("苏州市姑苏区青岛市南区虚构办事处", "苏州市姑苏区"),
        # 区名以「市」开头，省了一个「市」字的补回；写全的不变
        ("青岛市南区虚构路1号", "青岛市市南区"),
        ("山东省青岛市北区虚构路1号", "青岛市市北区"),
        ("青岛市市南区虚构路1号", "青岛市市南区"),
        ("济南市中区虚构路1号", "济南市市中区"),
        ("枣庄市中区虚构路1号", "枣庄市市中区"),
        ("内江市中区虚构路1号", "内江市市中区"),
        ("乐山市中区虚构路1号", "乐山市市中区"),
        # 「津市市」不取成「津市」；带不带地级市、省不省「市」字都一样
        ("湖南省常德市津市市虚构路1号", "津市市"),
        ("湖南省津市市虚构路1号", "津市市"),
        ("常德津市市虚构路1号", "津市市"),
        ("湖南省祁阳市虚构路1号", "祁阳市"),
        ("湖南省永州市祁阳市虚构路1号", "祁阳市"),
    ],
)
def test_zone_like_and_shi_named_districts(address, court):
    assert derive_court_district(address) == court


@pytest.mark.parametrize(
    "address",
    [
        # 「津市」不是津市市：「于天津市」「于河津市」拆出来的，或别的城市的小区、路名
        "于天津市虚构科技园项目部", "现天津市虚构花园项目", "于河津市虚构项目",
        "长沙津市小区", "长沙市津市小区", "常德市津市东路1号",
        # 县级市名前写的是别的城市
        "湖南省长沙市祁阳小区虚构路1号", "长沙祁阳大厦项目", "长沙市韶山小区",
        "南京市栖霞经济技术开发区虚构路1号", "南京市栖霞虚构花园项目",
    ],
)
def test_county_city_name_under_another_city_is_not_inferred(address):
    """县级市名前写了别的城市：是同名的小区、街道、开发区等，不当县级市（#370 评审）。"""
    assert derive_court_district(address) is None


@pytest.mark.parametrize(
    ("address", "court"),
    [
        ("江苏昆山虚构项目", "昆山市"),
        ("湖南津市市虚构路1号", "津市市"),
        ("湘西吉首虚构项目", "吉首市"),
        ("永州祁阳虚构项目", "祁阳市"),
        ("烟台栖霞虚构项目", "栖霞市"),
        ("南京市栖霞区虚构路1号", "南京市栖霞区"),
    ],
)
def test_county_city_under_its_own_parent_is_inferred(address, court):
    assert derive_court_district(address) == court


# ── 名称里另含「市 / 县 / 旗」字等的正式区县，地址开头没清理干净的（#371）──────────────────────────────
@pytest.mark.parametrize(
    ("address", "court"),
    [
        # 名称里另含「市 / 县 / 旗」字，原来从中间截断
        ("荆州市沙市区虚构路1号", "荆州市沙市区"),
        ("乌鲁木齐市新市区虚构路1号", "乌鲁木齐市新市区"),
        ("营口市西市区虚构路1号", "营口市西市区"),
        ("三明市沙县区虚构路1号", "三明市沙县区"),
        ("赣州市赣县区虚构路1号", "赣州市赣县区"),
        ("梅州市梅县区虚构路1号", "梅州市梅县区"),
        ("新乡市红旗区虚构路1号", "新乡市红旗区"),
        ("新乡市辉县市虚构路1号", "辉县市"),
        ("南阳市社旗县虚构路1号", "社旗县"),
        # 名称以「营区」「街区」结尾
        ("东营市东营区虚构路1号", "东营市东营区"),
        ("郑州市上街区虚构路1号", "郑州市上街区"),
        ("吉林市船营区虚构路1号", "吉林市船营区"),
        # 省名漏写「省」字、开头多了「于」
        ("江苏南京市雨花台区虚构路1号", "南京市雨花台区"),
        ("山东青岛市南区虚构路1号", "青岛市市南区"),
        ("于上海市浦东新区虚构路1号", "上海市浦东新区"),
        ("湘西州吉首市虚构路1号", "吉首市"),
        # 省了「市」字、后面跟着小区或开发区
        ("荆州沙市区虚构小区", "荆州市沙市区"),
        ("营口西市区虚构小区", "营口市西市区"),
        ("荆州沙市区虚构经济开发区", "荆州市沙市区"),
        # 区县后面跟着开发区、小区，照常取到区县
        ("江苏省徐州市沛县虚构经济开发区", "沛县"),
        ("江苏徐州市沛县虚构经济开发区", "沛县"),
        ("江苏苏州市吴江区虚构小区", "苏州市吴江区"),
        ("新乡市红旗区虚构小区", "新乡市红旗区"),
    ],
)
def test_irregular_district_names(address, court):
    assert derive_court_district(address) == court


@pytest.mark.parametrize(
    ("address", "court"),
    [
        # 省名漏写「省」字，与写了一样推；市辖区须写了地级市的「市」字；县级市连写地级市的，也须写「市」字
        ("江苏苏州吴江区虚构路1号", None),
        ("江苏苏州昆山开发区虚构路1号", None),
        ("江苏苏州市昆山开发区虚构路1号", None),
        ("江苏苏州昆山市虚构路1号", "昆山市"),
        ("江苏昆山开发区虚构路1号", "昆山市"),
        ("江苏苏州市昆山市虚构镇", "昆山市"),
        ("湖南常德市津市市虚构路1号", "津市市"),
        ("湖南省湘西土家族苗族自治州吉首市虚构路1号", "吉首市"),
        ("位于山东济南市中区虚构路1号", "济南市市中区"),
        ("内蒙古呼和浩特市赛罕区虚构路1号", "呼和浩特市赛罕区"),
        ("江苏苏州市工业园区虚构路1号", None),
        ("江苏苏州工业园区虚构路1号", None),
        # 省「市」字仍只认两字市名 + 两字区名
        ("江苏南京雨花台区虚构路1号", None),
        ("黑龙江哈尔滨南岗区虚构路1号", None),
        ("新乡辉县市虚构路1号", None),
        # 只写了省和区：不把省名当市名
        ("江苏吴江区虚构路1号", None),
        ("山东市中区虚构路1号", None),
        ("吉林朝阳区虚构路1号", None),
        # 吉林市与吉林省同名，乌海市有「海南区」、天津市有「河北区」
        ("吉林吉林市船营区虚构路1号", "吉林市船营区"),
        ("吉林船营区虚构路1号", "吉林市船营区"),
        ("吉林市昌邑区都市花园虚构小区", "吉林市昌邑区"),
        ("吉林长春市绿园区虚构路1号", "长春市绿园区"),
        ("海南区虚构小区", None),
        ("乌海市海南区虚构路1号", "乌海市海南区"),
        # 按「两字 + 两字」会拆错的三字市、地区和四字区名
        ("黑龙江省佳木斯郊区虚构路1号", None),
        ("四川省攀枝花东区虚构路1号", None),
        ("阿克苏地区虚构县", None),
        ("阿勒泰地区虚构县", None),
        *(
            (f"{name}区虚构路1号", None)
            for name in "扎赉诺尔 富拉尔基 加格达奇 管城回族 顺河回族 瀍河回族 神农架林 堆龙德庆 沙依巴克 克拉玛依".split()
        ),
    ],
)
def test_province_without_sheng_and_split_boundaries(address, court):
    assert derive_court_district(address) == court


@pytest.mark.parametrize(
    ("address", "court"),
    [
        ("河北石家庄市长安区", "石家庄市长安区"),
        ("山西太原市小店区", "太原市小店区"),
        ("内蒙古呼和浩特市新城区", "呼和浩特市新城区"),
        ("内蒙古包头市青山区", "包头市青山区"),
        ("辽宁沈阳市铁西区", "沈阳市铁西区"),
        ("吉林长春市南关区", "长春市南关区"),
        ("黑龙江哈尔滨市南岗区", "哈尔滨市南岗区"),
        ("黑龙江齐齐哈尔市龙沙区", "齐齐哈尔市龙沙区"),
        ("江苏连云港市海州区", "连云港市海州区"),
        ("浙江杭州市西湖区", "杭州市西湖区"),
        ("安徽合肥市蜀山区", "合肥市蜀山区"),
        ("福建福州市鼓楼区", "福州市鼓楼区"),
        ("江西南昌市东湖区", "南昌市东湖区"),
        ("山东济南市历下区", "济南市历下区"),
        ("河南郑州市金水区", "郑州市金水区"),
        ("湖北武汉市江岸区", "武汉市江岸区"),
        ("湖南长沙市岳麓区", "长沙市岳麓区"),
        ("广东广州市天河区", "广州市天河区"),
        ("广西南宁市青秀区", "南宁市青秀区"),
        ("海南海口市秀英区", "海口市秀英区"),
        ("四川成都市锦江区", "成都市锦江区"),
        ("贵州贵阳市南明区", "贵阳市南明区"),
        ("云南昆明市盘龙区", "昆明市盘龙区"),
        ("西藏拉萨市城关区", "拉萨市城关区"),
        ("陕西西安市雁塔区", "西安市雁塔区"),
        ("甘肃兰州市城关区", "兰州市城关区"),
        ("青海西宁市城东区", "西宁市城东区"),
        ("宁夏银川市兴庆区", "银川市兴庆区"),
        ("新疆乌鲁木齐市天山区", "乌鲁木齐市天山区"),
        ("新疆吐鲁番市高昌区", "吐鲁番市高昌区"),
        # 只写省和区：省名不当市名
        *((f"{name}虚构区", None) for name in (
            "河北 山西 辽宁 吉林 黑龙江 江苏 浙江 安徽 福建 江西 山东 河南 湖北 湖南 广东 海南 四川 贵州 云南 陕西 甘肃 青海 "
            "内蒙古 广西 西藏 宁夏 新疆"
        ).split()),
    ],
)
def test_every_province_without_sheng(address, court):
    """各省、自治区名漏写「省 / 自治区」：去掉省名再推，前面多了「于」也一样；没写地级市的不推。"""
    assert derive_court_district(f"{address}虚构路1号") == court
    assert derive_court_district(f"于{address}虚构路1号") == court


@pytest.mark.parametrize(
    ("address", "court"),
    [
        # 「省」「市」都没写：县名、三字的市、单位名分不清边界，留空（#386 评审）
        ("江苏睢宁县城区虚构路1号", None),
        ("江苏沛县新城区虚构路1号", None),
        ("湖南长沙县城区虚构路1号", None),
        ("江苏连云港城区虚构路1号", None),
        ("江苏连云港地区虚构项目", None),
        ("江苏虚构服务区改造项目", None),
        ("江苏苏州新城区虚构路1号", None),
        ("福建三明沙县区虚构路1号", None),
        # 省名后面的「市」字隔着区县，或是「市场」「城市」里的
        ("江苏南京玄武区城市花园南区", None),
        ("江苏徐州丰县虚构市场南区", None),
        ("内蒙古虚构旗城市花园南区", None),
        ("内蒙古虚构区城市花园南区", None),
        ("于黑龙江虚县城市花园南区", None),
        # 地级市（没写「市」）+ 县级市，不当成一个市名
        ("江苏苏州张家港市城区虚构路1号", "张家港市"),
        ("江苏苏州张家港市虚构花园南区", "张家港市"),
        ("江苏苏州张家港市虚构市政工程项目", "张家港市"),
        ("江苏张家港虚构市场南区", "张家港市"),
        ("湖南娄底冷水江市城区虚构路1号", "冷水江市"),
        ("于江苏苏州太仓市南区虚构路1号", "太仓市"),
        ("河北石家庄辛集市城区虚构路1号", None),
        # 开头的「于」：后面写了「市」字才去掉，地名本身以「于」开头的不去
        ("于江苏南京市雨花台区虚构路1号", "南京市雨花台区"),
        ("于昆山市虚构路1号", "昆山市"),
        ("于昆山虚构项目", None),
        ("于昆山虚构超市项目", None),  # 后面的「市」字不是县级市的
        ("于栖霞迈皋桥城市广场", None),  # 南京市栖霞区
        ("于湖南浏阳河虚构城市广场", None),
        # 「市政」「市场」「市民」的「市」不算写了县级市的「市」字；没有「于」、没连写地级市的照推
        ("于丹阳市政工程虚构项目", None),
        ("于栖霞市政工程虚构项目", None),
        ("于栖霞市场虚构项目", None),
        ("于栖霞市民广场虚构项目", None),
        ("江苏苏州昆山市政工程虚构项目", None),
        ("于昆山市虚构路1号", "昆山市"),
        ("于昆山市中心虚构路1号", "昆山市"),
        ("丹阳市政工程虚构项目", "丹阳市"),
        ("江苏昆山市政工程虚构项目", "昆山市"),
        ("昆山市政路1号", "昆山市"),
        ("湖南长沙市浏阳市政工程虚构项目", "浏阳市"),
        # 漏写「省」字又连写地级市、县级市没写「市」字的：可能是同名的河、湖、海湾
        ("湖南长沙市浏阳河畔虚构项目", None),
        ("湖南长沙市浏阳河小区", None),
        ("湖南长沙浏阳河虚构项目", None),
        ("湖南岳阳市汨罗江畔虚构项目", None),
        ("湖南怀化市洪江古商城虚构项目", None),
        ("山东青岛市胶州湾虚构项目", None),
        ("江苏扬州市高邮湖虚构项目", None),
        ("于南京新城区虚构路1号", None),
        ("于田县新城区虚构路1号", None),
        ("于洪区新城区虚构路1号", None),
        ("于山东市中区虚构路1号", None),
        # 别的引导语不去掉，市名仍可带着它往下认
        ("签订于扬州市高邮市虚构路1号", "高邮市"),
        ("签订于徐州市沛县虚构路1号", "沛县"),
        # 县名后面跟「城区」，写没写「省」字都不拆
        ("江苏省睢宁县城区虚构路1号", None),
        ("睢宁县城区虚构路1号", None),
        ("沛县新城区虚构路1号", None),
        ("津市市虚构县", "虚构县"),  # 市名里有两个「市」字，不从第一个截
        # 吉林市的两字区，省「市」字照常推
        ("吉林昌邑区虚构路1号", "吉林市昌邑区"),
        ("吉林昌邑区东区虚构小区", "吉林市昌邑区"),
        ("吉林龙潭区虚构路1号", "吉林市龙潭区"),
        ("吉林丰满区虚构路1号", "吉林市丰满区"),
    ],
)
def test_ambiguous_boundary_is_left_blank(address, court):
    assert derive_court_district(address) == court


@pytest.mark.parametrize(
    "address",
    [
        "无锡市市区虚构路1号", "江苏无锡市市区虚构路1号", "江苏省无锡市市区虚构路1号", "无锡市区虚构路1号", "哈尔滨市区虚构路1号",
        "苏州市老城区虚构路1号", "苏州老城区虚构路1号", "江苏苏州市老城区虚构路1号", "江苏苏州老城区虚构路1号",
        "苏州市主城区虚构路1号", "苏州主城区虚构路1号", "江苏苏州主城区虚构路1号",
        "苏州市中心城区虚构路1号", "江苏苏州市中心城区虚构路1号", "苏州中心城区虚构路1号",
        "苏州新市区虚构路1号", "江苏苏州老市区虚构路1号",
    ],
)
def test_generic_urban_area_is_not_inferred(address):
    """「市区」「老城区」等泛称不是行政区：留空，出处也不说成功能区。"""
    node = _court_note("向工程所在地人民法院起诉。", project_site=address)
    assert node["value"] is None
    assert node["src"] == f"工程所在地「{address}」未能认出所属区县，请律师确定管辖法院"


@pytest.mark.parametrize(
    ("address", "court"),
    [
        # 名称与泛称相同的正式市辖区照常推
        ("洛阳市老城区虚构路1号", "洛阳市老城区"),
        ("洛阳老城区虚构路1号", "洛阳市老城区"),
        ("河南洛阳市老城区虚构路1号", "洛阳市老城区"),
        ("河南省洛阳老城区虚构路1号", "洛阳市老城区"),
        ("河南洛阳老城区虚构路1号", None),  # 「省」「市」都没写
        ("湖北荆州市沙市区虚构路1号", "荆州市沙市区"),
        ("湖北荆州沙市区虚构路1号", "荆州市沙市区"),
        ("新疆乌鲁木齐市新市区虚构路1号", "乌鲁木齐市新市区"),
        ("辽宁营口市西市区虚构路1号", "营口市西市区"),
        ("营口西市区虚构路1号", "营口市西市区"),
        ("山西晋城市城区虚构路1号", "晋城市城区"),
        ("苏州相城区虚构路1号", "苏州市相城区"),
        ("西安市新城区虚构路1号", "西安市新城区"),
        # 泛称前写了县级市、县、市辖区的，按写了的推
        ("昆山市市区虚构路1号", "昆山市"),
        ("江苏昆山市市区虚构路1号", "昆山市"),
        ("昆山老城区虚构路1号", "昆山市"),
        ("苏州市昆山老城区虚构路1号", "昆山市"),
        ("苏州市昆山市区虚构路1号", "昆山市"),
        ("江苏昆山老城区虚构路1号", "昆山市"),
        ("江苏苏州昆山老城区虚构路1号", None),
        ("金华市义乌市区虚构路1号", "义乌市"),
        ("徐州市沛县老城区虚构路1号", "沛县"),
        ("苏州市吴江区老城区虚构路1号", "苏州市吴江区"),
    ],
)
def test_urban_area_like_districts(address, court):
    assert derive_court_district(address) == court


@pytest.mark.parametrize(
    "address",
    [
        "郑州市航空港区虚构路1号", "合肥市新站区虚构路1号", "福州市虚构综合实验区虚构路1号",
        "无锡市新市区虚构路1号",  # 泛称的「新市区」不是乌鲁木齐市新市区，也不能截成「新市」
    ],
)
def test_more_function_zones_are_not_inferred(address):
    assert derive_court_district(address) is None


_ZONE_SITE = "江苏省苏州市工业园区虚构路1号"
_ZONE_REASON = f"「{_ZONE_SITE}」在开发区、园区等功能区，未能认出所属区县"


@pytest.mark.parametrize(
    ("clause", "place_key", "label", "sentence"),
    [
        ("协商不成的，向工程所在地人民法院起诉。", "project_site", "工程所在地",
         f"因工程所在地为{_ZONE_SITE}，属【待补充】法院辖区，故原告向【待补充】人民法院提起诉讼。"),
        ("协商不成的，向合同签订地人民法院起诉。", "contract_sign_place", "合同签订地",
         f"合同签订地为{_ZONE_SITE}，故原告向【待补充】人民法院提起诉讼。"),
    ],
)
def test_place_in_function_zone_leaves_court_to_lawyer(clause, place_key, label, sentence):
    """约定的地点在功能区：管辖法院、管辖句、致送都留【待补充】，不改用被告住址等别的地点推出法院。"""
    f = apply_derived_fields({
        "dispute_clause_text": {"value": clause, "src": "《合同.pdf》第17条"},
        "defendant_address": {"value": _DEFENDANT_ADDRESS, "src": "企查查"},
        place_key: {"value": _ZONE_SITE, "src": "《合同.pdf》第1条"},
    })
    note = f"{label}{_ZONE_REASON}，请律师确定管辖法院"
    assert (f["court_district"]["value"], f["court_district"]["src"]) == (None, note)
    assert f["jurisdiction_text"]["value"] == sentence
    assert f["jurisdiction_text"]["src"].startswith(note)
    assert (f["addressee"]["value"], f["addressee"]["src"]) == ("【待补充】人民法院", note)


@pytest.mark.parametrize(
    ("address", "reason"),
    [(_ZONE_SITE, f"原告住址{_ZONE_REASON}"), (None, "《原告信息表》里没有查到原告住址")],
)
def test_plaintiff_seat_without_district_says_why_blank(address, reason):
    """约定原告所在地法院而原告住址推不出：出处写明原因、请律师确定，不写成「按原告住址推定」。"""
    fields = {"dispute_clause_text": {"value": "向原告所在地人民法院起诉。", "src": "《合同.pdf》第17条"}}
    if address:
        fields["plaintiff_address"] = {"value": address, "src": "原告信息表"}
    f = apply_derived_fields(fields)
    assert f["court_district"]["value"] is None
    assert f["court_district"]["src"] == f"约定原告所在地法院，{reason}，请律师确定管辖法院"
    assert f["addressee"]["value"] == "【待补充】人民法院"


def _court_note(clause, **places):
    """按争议条款与给定地点跑一遍，返回管辖法院字段。"""
    fields = {k: {"value": v, "src": "《合同.pdf》第1条"} for k, v in places.items()}
    return apply_derived_fields(
        {"dispute_clause_text": {"value": clause, "src": "《合同.pdf》第17条"}, **fields}
    )["court_district"]


@pytest.mark.parametrize(
    ("clause", "place_key", "label"),
    [
        ("向原告所在地人民法院起诉。", "plaintiff_address", "原告住址"),
        ("向被告所在地人民法院起诉。", "defendant_address", "被告住址"),
        ("向合同签订地人民法院起诉。", "contract_sign_place", "合同签订地"),
        ("向工程所在地人民法院起诉。", "project_site", "工程所在地"),
        ("向交货地人民法院起诉。", "delivery_place", "交货地点"),
    ],
)
@pytest.mark.parametrize(
    "address",
    [
        # 写了区、系统认不出：不说「未写明区县」，也不说成功能区
        "江苏省南京雨花台区虚构路1号", "上海浦东新区虚构路1号", "浦东新区虚构路1号",
        "虚构二期项目",
        # 没写城市、城市与区名隔开的正式市辖区，先写了正式区再写园区（#370 评审）
        "广东清新区虚构路1号", "广东省清新区虚构路1号", "辽宁沈北新区虚构路1号", "河北下花园区虚构路1号",
        "上海市虚构路1号（浦东新区）", "辽宁沈阳沈北新区虚构路1号", "哈尔滨南岗区虚构园区", "滨海新区虚构路1号",
        "天津滨海新区虚构路1号", "天津市虚构路1号（滨海新区）", "于滨海新区虚构路1号", "江苏吴江区虚构路1号",
    ],
)
def test_unrecognized_place_note_is_accurate(clause, place_key, label, address):
    node = _court_note(clause, **{place_key: address})
    assert node["value"] is None
    assert node["src"].endswith(f"{label}「{address}」未能认出所属区县，请律师确定管辖法院")
    assert "未写明区县" not in node["src"] and "功能区" not in node["src"]


@pytest.mark.parametrize(
    ("clause", "place_key", "label", "basis"),
    [
        ("向原告所在地人民法院起诉。", "plaintiff_address", "原告住址", "约定原告所在地法院，按原告住址推定，待核实"),
        ("向被告所在地人民法院起诉。", "defendant_address", "被告住址", "约定被告所在地法院，按被告住址推定，待核实"),
        ("向合同签订地人民法院起诉。", "contract_sign_place", "合同签订地", "按合同签订地「{}」推定，待核实管辖"),
        ("向工程所在地人民法院起诉。", "project_site", "工程所在地", "按工程所在地「{}」推定，待核实管辖"),
    ],
)
def test_irregular_district_and_zone_in_every_seat(clause, place_key, label, basis):
    """签订地、工程所在地、原告 / 被告住址：正式区县照常推，功能区留空并写明原因。"""
    district = "江苏南京市雨花台区虚构路1号"
    node = _court_note(clause, **{place_key: district})
    assert (node["value"], node["src"]) == ("南京市雨花台区", basis.format(district))
    for zone in ("郑州市航空港区虚构路1号", "合肥市新站区虚构路1号", "温州滨海新区虚构路1号"):
        node = _court_note(clause, **{place_key: zone})
        assert node["value"] is None
        assert node["src"].endswith(f"{label}「{zone}」在开发区、园区等功能区，未能认出所属区县，请律师确定管辖法院")


@pytest.mark.parametrize(
    ("site", "install", "court"),
    [
        ("湖南长沙市浏阳河畔虚构项目", "湖南省长沙市开福区虚构路1号", "长沙市开福区"),
        ("山东青岛市胶州湾虚构项目", "山东省青岛市黄岛区虚构路1号", "青岛市黄岛区"),
        ("湖南岳阳市汨罗江畔虚构项目", "湖南省岳阳市平江县虚构路1号", "平江县"),
    ],
)
def test_river_or_bay_name_does_not_block_install_address(site, install, court):
    """工程所在地写的是与县级市同名的江河、海湾：不推成县级市，照常按验收报告安装地点推断。"""
    node = _court_note("向工程所在地人民法院起诉。", project_site=site, install_address=install)
    assert node["value"] == court
    assert node["src"] == f"工程所在地「{site}」未能认出所属区县，系统按验收报告安装地点「{install}」推断，待核实管辖"


def test_site_in_function_zone_inferred_from_install_address_says_so():
    install = "苏州市虎丘区虚构路1号"
    node = _court_note("向工程所在地人民法院起诉。", project_site=_ZONE_SITE, install_address=install)
    assert node["value"] == "苏州市虎丘区"
    assert node["src"] == f"工程所在地{_ZONE_REASON}，系统按验收报告安装地点「{install}」推断，待核实管辖"


def test_ambiguous_site_does_not_block_install_address():
    """工程所在地认不出区县：不硬拆成「虚构市服务区」，改按验收报告安装地点推断。"""
    site, install = "江苏虚构服务区改造项目", "江苏省南京市雨花台区虚构路1号"
    f = apply_derived_fields({
        "dispute_clause_text": {"value": "向工程所在地人民法院起诉。", "src": "《合同.pdf》第17条"},
        "project_site": {"value": site, "src": "《合同.pdf》第1条"},
        "install_address": {"value": install, "src": "《验收报告.pdf》第1页"},
    })
    assert f["court_district"]["value"] == "南京市雨花台区"
    assert f["court_district"]["src"] == (
        f"工程所在地「{site}」未能认出所属区县，系统按验收报告安装地点「{install}」推断，待核实管辖"
    )
    assert f["addressee"]["value"] == "南京市雨花台区人民法院"
    assert "向南京市雨花台区人民法院提起诉讼" in f["jurisdiction_text"]["value"]


_ZONE_NOTE = "在开发区、园区等功能区，未能认出所属区县"


@pytest.mark.parametrize(
    ("stamp", "cover", "stamp_note", "cover_note"),
    [
        ("苏州市工业园区虚构路1号", "合肥市高新区虚构路2号", _ZONE_NOTE, _ZONE_NOTE),
        ("苏州市工业园区虚构路1号", "虚构大厦", _ZONE_NOTE, "未能认出所属区县"),
        ("上海浦东新区虚构路1号", "虚构大厦", "未能认出所属区县", "未能认出所属区县"),
    ],
)
def test_two_sign_places_both_unrecognized_are_both_shown(stamp, cover, stamp_note, cover_note):
    """盖章页与封面写了不同的签订地、都推不出：两处都告诉律师并各写原因，法院、致送留【待补充】。"""
    f = apply_derived_fields({
        "dispute_clause_text": {"value": "向合同签订地人民法院起诉。", "src": "《合同.pdf》第17条"},
        "contract_sign_place": {"value": stamp, "src": "《合同.pdf》盖章页"},
        "contract_sign_place_cover": {"value": cover, "src": "《合同.pdf》封面"},
    })
    assert f["court_district"]["value"] is None
    assert f["court_district"]["src"] == (
        f"合同盖章页签订地「{stamp}」{stamp_note}；封面订立地点「{cover}」{cover_note}，请律师确定管辖法院"
    )
    assert f["addressee"]["value"] == "【待补充】人民法院"


def _with_institution(clause, extracted, defendant_address=None):
    fields = {
        "dispute_clause_text": {"value": clause, "src": "《合同.pdf》第17条"},
        "arbitration_institution": {"value": extracted, "src": "《合同.pdf》第17条" if extracted else ""},
        "project_site": {"value": "上海市杨浦区某某路1号", "src": "《合同.pdf》第1条"},
    }
    if defendant_address:
        fields["defendant_address"] = {"value": defendant_address, "src": "企查查"}
    return apply_derived_fields(fields)


_DEFENDANT_ADDRESS = "广州市海珠区虚构中路1号"


def test_picked_litigation_ignores_institution_from_unpicked_option():
    """选中的是诉讼（条款没写「法院」二字），抽取的仲裁机构来自没选的一项：不能兜底改成仲裁（#167 评审）。"""
    f = _with_institution("任何一方可以按以下方式1解决：(1)依法提起诉讼；(2)向甲仲裁委员会申请仲裁。", "甲仲裁委员会")
    assert f["document_kind"]["value"] == "民事起诉状"
    assert "仲裁" not in (f["jurisdiction_text"]["value"] or "")


def test_picked_option_names_its_own_institution():
    """选中第 2 项乙仲裁委员会，抽取值却是没选的甲：以选中项为准（#167 评审）。"""
    f = _with_institution(
        "任何一方可以按以下方式2解决：(1)向甲仲裁委员会申请仲裁；(2)向乙仲裁委员会申请仲裁。", "甲仲裁委员会"
    )
    assert f["document_kind"]["value"] == "仲裁申请书"
    assert "乙仲裁委员会" in f["jurisdiction_text"]["value"] and "甲仲裁委员会" not in f["jurisdiction_text"]["value"]
    assert f["addressee"]["value"] == "乙仲裁委员会"


def test_picked_arbitration_without_name_does_not_borrow_unpicked():
    """选中项只写「申请仲裁」、没写机构：抽取值不在选中项里就不用，交律师补（宁缺勿造）。"""
    f = _with_institution(
        "任何一方可以按以下方式2解决：(1)向甲仲裁委员会申请仲裁；(2)向工程所在地有管辖权的机构申请仲裁。",
        "甲仲裁委员会",
    )
    assert f["document_kind"]["value"] == "仲裁申请书"
    assert "甲仲裁委员会" not in f["jurisdiction_text"]["value"]
    assert f["addressee"]["value"] == "【待补充】"


@pytest.mark.parametrize("body", ["乙仲裁院", "乙国际仲裁中心"])
def test_picked_option_institution_other_suffixes(body):
    """选中项写的是仲裁院 / 仲裁中心，也能截出来，不借用没选的那一项（#167 复审）。"""
    f = _with_institution(f"按以下方式2解决：(1)向甲仲裁院申请仲裁；(2)向{body}申请仲裁。", "甲仲裁院")
    assert f["addressee"]["value"] == body
    assert body in f["jurisdiction_text"]["value"]


@pytest.mark.parametrize("extracted", ["北京某某仲裁委员会", None])
def test_picked_institution_not_swallow_leading_words(extracted):
    """抽取值在选中项里就用它；没有抽取值时截取不把「争议应由」吞进机构名（#167 复审）。"""
    f = _with_institution(
        "按以下方式1解决：(1)争议应由北京某某仲裁委员会仲裁；(2)向工程所在地法院起诉。", extracted
    )
    assert f["addressee"]["value"] == "北京某某仲裁委员会"


# ── 仲裁机构只写在合同附录里、争议条款没写法院也没出现「仲裁」：也算约定仲裁，整篇改为仲裁申请书 ──────────
# （补充确认单第 6 题；律师新案例：一件安装案，专用条件第 19 条 + 附录一）
_APPENDIX_CLAUSE = "如果在雇主和承包商之间产生任何争端，应按附录一所列机构解决。"


@pytest.mark.parametrize(
    "body",
    [
        "虚构国际经济贸易仲裁委员会", "虚构仲裁院", "虚构国际仲裁中心",
        # 仲裁委员会的分会（形如「……仲裁委员会上海分会」）同样是仲裁机构
        "虚构国际经济贸易仲裁委员会上海分会", "虚构海事仲裁委员会某某分会",
    ],
)
def test_institution_only_in_appendix_is_arbitration(body):
    f = _with_institution(_APPENDIX_CLAUSE, body)
    kind = f["document_kind"]
    assert (kind["value"], kind["src"]) == ("仲裁申请书", "争议条款约定仲裁，待核实")
    assert f["court_district"]["src"] == f"合同约定仲裁机构「{body}」，改为仲裁申请书，待核实"
    assert f["addressee"]["value"] == body
    assert f"故申请人向{body}提请仲裁" in f["jurisdiction_text"]["value"]


def _assert_left_to_lawyer(f):
    """条款指向附录或别的合同、却没拿到仲裁机构：暂按民事起诉状并待核实，不说「约定诉讼」，也不推法院。"""
    kind = f["document_kind"]
    assert kind["value"] == "民事起诉状"
    assert "未读到" in kind["src"] or "未能确认" in kind["src"]
    assert "暂按民事起诉状" in kind["src"] and "待核实" in kind["src"]
    assert "约定诉讼" not in kind["src"]
    assert f["court_district"]["value"] is None
    assert f["court_district"]["src"] == kind["src"]
    assert f["jurisdiction_text"]["value"] == "故原告向【待补充】人民法院提起诉讼。"
    assert f["addressee"]["value"] == "【待补充】人民法院"


# 名称不含「仲裁」的「××分会」、或「仲裁协会」这类不受理仲裁的组织，不当仲裁机构
@pytest.mark.parametrize("body", ["虚构行业协会分会", "虚构仲裁协会分会", "虚构工程分会"])
def test_non_arbitration_branch_in_appendix_not_arbitration(body):
    _assert_left_to_lawyer(_with_institution(_APPENDIX_CLAUSE, body))


_APPENDIX_REFS = [
    _APPENDIX_CLAUSE,
    "争议解决方式见附件3。",
    "双方发生争议的，按专用条件附录约定的争议解决方式处理。",
    "争议解决机构：详见附录一。",
    "因本合同引起的争议，依照合同附件二确定的机构解决。",
    # 「按附件……约定解决」前一分句在讲争议；「争议的解决方式」中间带「的」
    "发生争议，按附件二中约定解决。",
    "本合同争议的解决方式详见附件二。",
    "因本合同发生的争议，双方应友好协商解决；协商不成的，按附录一所列机构解决。",
    "解决争议的方式见附件二。",
    "按附录一所列机构解决因本合同产生的争议。",
    "如经协商后仍不能达成协议时，按附录一处理。",
    # 同时写了诉讼：两种都可能，仍交律师；诉讼写在前、写在后都一样
    "争议的解决方式见附件二，也可依法起诉。",
    "协商不成的，按附件二约定解决或依法起诉。",
    "争议双方协商解决，协商不成需要诉讼的，争议解决机构见附录一。",
    "诉讼及争议解决方式见附件二。",
    "任何一方提起诉讼前，争议应按附录一所列机构解决。",
    "本合同争议不直接诉讼，按附录一所列机构解决。",
    "争议不直接诉讼，按附录一所列机构处理。",
    "争议由工程所在地管辖，按附录一所列机构管辖。",
    "争议提起诉讼的，按附录一约定管辖。",
    "协商不成可提起诉讼，按附件二约定管辖。",
    "争议解决方式见附件二（该附件为合同组成部分），也可依法起诉。",
    # 「见附件……」后面的「引起」「有关的」是附件名、约定内容，不是争议起因
    "争议解决方式详见附件一有关的规定。",
    "争议解决方式见附录一《因本合同引起的争议处理办法》。",
    "争议解决方式见附件二《争议发生后的处理办法》，也可依法起诉。",
    "争议由工程所在地管辖，争议解决机构见附录一。",
    # 「公司法定代表人」不是「司法」
    "争议由双方公司法定代表人协商解决；协商不成的，按附录一所列机构解决。",
]
_OTHER_REFS = [
    "无论是工程施工期间或竣工之后，雇主和分包商之间产生的任何争端，均应采用相类于主合同解决争议方式处理。",
    "因本合同发生的争议，双方协商解决；协商不成的，按主合同约定。",
    "因本合同发生的争议，双方协商解决；协商30日内未解决的，同总包合同。",
    "争议的解决同甲方与业主签订的合同。",
    "双方友好协商解决，若经协商仍无法解决，按本合同其他约定处理。",
    "争议按专用条款第37条执行。本合同适用中华人民共和国法律。协商期间双方应继续履行合同。",
    "双方协商解决；仍有争议的，按主合同执行。",
    "依照主合同及相关法律规定解决。",
    "争议由双方公司法定代表人协商解决；协商不成的，按主合同约定处理。",
    # 「诉讼期间」「诉讼费用」是套话，不是约定诉讼
    "均应采用相类于主合同解决争议方式处理。诉讼期间双方应继续履行合同。",
    "争议解决方式同主合同，诉讼费用由败诉方承担。",
]


@pytest.mark.parametrize(
    ("clause", "where"),
    [(c, "附录 / 附件") for c in _APPENDIX_REFS] + [(c, "其他合同或条款") for c in _OTHER_REFS],
)
def test_dispute_moved_elsewhere_is_left_to_lawyer(clause, where):
    """
    争议条款指向附录、主合同等别处而没读到（#311）：不凭空认定仲裁，也不说约定诉讼、不推被告住所地法院；
    抽到的机构认不出的照写原值，认得出的改为仲裁申请书。
    """
    f = _with_institution(clause, None, _DEFENDANT_ADDRESS)
    _assert_left_to_lawyer(f)
    assert f["document_kind"]["src"].startswith(f"争议条款按{where}约定，{where}未读到，")
    unknown = _with_institution(clause, "虚构工程分会", _DEFENDANT_ADDRESS)
    _assert_left_to_lawyer(unknown)
    assert f"未能确认{where}所列机构「虚构工程分会」" in unknown["court_district"]["src"]
    found = _with_institution(clause, "虚构仲裁委员会", _DEFENDANT_ADDRESS)
    assert (found["document_kind"]["value"], found["addressee"]["value"]) == ("仲裁申请书", "虚构仲裁委员会")


@pytest.mark.parametrize(
    "clause",
    [
        "因本合同发生的争议，双方应友好协商。",
        "凡与本合同及附件有关的争议，双方应本着友好合作的精神协商解决。",
        "因本合同发生的争议，业主与分包商应协商解决。协商期间双方不得停止履行本合同。",
        "双方协商一致解决分歧。本合同未尽事宜，双方另行约定。",
        "因本合同发生的争议，双方协商解决；协商不成的，依法解决。",
        "协商不成的，提请上级主管部门调解。",
        "因本合同发生的争议，双方协商不成的，",
        "因本合同发生的争议，由双方公司法定代表人协商解决。",
        "争议双方协商解决，诉讼费用由败诉方承担。",
        # 别的事项按附件、主合同办，不是争议解决
        "本合同附件为合同组成部分。因本合同发生的争议，双方协商解决。",
        "付款按附件一约定的方式办理，争议协商解决。",
        "付款按主合同约定办理。因本合同发生的争议，双方协商解决。",
    ],
)
def test_forum_unsaid_but_not_moved_elsewhere(clause):
    """没写诉讼还是仲裁、也没转到别处：文书类型待核实、不说约定诉讼（#311）；法院照旧按未约定，依第二十四条推被告住所地。"""
    f = _with_institution(clause, None, _DEFENDANT_ADDRESS)
    kind = f["document_kind"]
    assert kind["value"] == "民事起诉状"
    assert kind["src"].startswith("争议条款没写诉讼还是仲裁，") and "待核实" in kind["src"]
    assert f["court_district"]["value"] == "广州市海珠区"
    assert "第二十四条" in f["jurisdiction_text"]["value"]
    assert f["addressee"]["value"] == "广州市海珠区人民法院"


@pytest.mark.parametrize(
    "clause",
    [
        "按附录一所列机构管辖因本合同产生的争议；协商不成的，可依法起诉。",
        "因本合同发生的争议，需要诉讼的，按附录一处理。",
        "争议按主合同约定处理，也可依法起诉。",
        # 按附件办的其实是别的事项，写在同一句里分不清，也提示
        "质量问题按附件三约定的办法处理，双方协商不成的，可依法起诉。",
        "协商不成的，可依法起诉，费用按附件一约定承担。",
    ],
)
def test_litigation_with_reference_elsewhere_is_flagged(clause):
    """写了诉讼，同一句里又写明按附录 / 附件、主合同办、定不了是否转到别处（#311）：文书类型待核实，法院照旧。"""
    f = _with_institution(clause, None, _DEFENDANT_ADDRESS)
    kind = f["document_kind"]
    assert kind["value"] == "民事起诉状"
    assert kind["src"].startswith("争议条款写了诉讼，又提到附录 / 附件或主合同，") and "待核实" in kind["src"]
    assert f["court_district"]["value"] == "广州市海珠区"


@pytest.mark.parametrize(
    ("clause", "kind_src", "court"),
    [
        # 只是提到合同附件，没有把争议解决交给附件：照原规则
        ("因履行本合同及其附件发生的争议，双方协商解决；协商不成的，可依法起诉。", "争议条款约定诉讼", "广州市海珠区"),
        (
            "因本合同及其附件（以下统称本合同）引起的争议，双方协商解决；协商不成的，可依法起诉。",
            "争议条款约定诉讼", "广州市海珠区",
        ),
        ("按附件供货清单发生的争议，向工程所在地人民法院起诉。", "争议条款约定诉讼", "上海市杨浦区"),
        # 指向了附件、但条款自己写了法院：照原规则按法院约定
        ("争议解决方式见附件3；协商不成的，向工程所在地人民法院起诉。", "争议条款约定诉讼", "上海市杨浦区"),
        # 别的事项（付款、验收、质量问题）按附件约定的方式办，不是把争议解决交给附件：照原规则（被告住所地）
        (
            "验收按附件二规定的方式处理。因本合同发生的争议，双方协商解决，协商不成的，依法起诉。",
            "争议条款约定诉讼", "广州市海珠区",
        ),
        # 「按附件……约定解决」所在分句与前一分句都没讲争议
        (
            "质量问题按附件三约定解决。因本合同发生的争议，双方协商解决，协商不成的，依法起诉。",
            "争议条款约定诉讼", "广州市海珠区",
        ),
        # 写了诉讼、没写「法院」二字：仍是约定诉讼、未约定地点；同时提到主合同的也不改
        ("双方协商不成的，可依法提起诉讼。", "争议条款约定诉讼", "广州市海珠区"),
        ("因本合同及主合同发生的争议，通过诉讼解决。", "争议条款约定诉讼", "广州市海珠区"),
        ("协商不成的，依法起诉。", "争议条款约定诉讼", "广州市海珠区"),
        ("协商不成的，依法起诉。付款按附件一执行。", "争议条款约定诉讼", "广州市海珠区"),
        ("协商不成的，可依法起诉。本合同附件与本合同具有同等法律效力。", "争议条款约定诉讼", "广州市海珠区"),
        ("因本合同发生的争议，可依法起诉。付款按附件一执行。", "争议条款约定诉讼", "广州市海珠区"),
        ("付款方式见附件一。因本合同发生的争议，可依法起诉。", "争议条款约定诉讼", "广州市海珠区"),
        ("协商不成的，通过司法途径解决。", "争议条款约定诉讼", "广州市海珠区"),
        ("协商不成的，通过诉讼解决，诉讼费用由败诉方承担。", "争议条款约定诉讼", "广州市海珠区"),
        ("协商不成的，可依法起诉。诉讼期间双方应继续履行合同。", "争议条款约定诉讼", "广州市海珠区"),
        # 写了地点的照旧按地点
        ("协商不成的，由工程所在地管辖。", "争议条款约定诉讼", "上海市杨浦区"),
        ("争议按主合同约定在工程所在地解决。", "争议条款没写诉讼还是仲裁", "上海市杨浦区"),
        ("协商不成的，向甲方住所地人民法院起诉。", "争议条款约定诉讼", "广州市海珠区"),
        ("按主合同约定，提交肥城市人民法院诉讼。", "争议条款约定诉讼", "肥城市"),
        ("协商不成的，向合同签订地人民法院起诉。", "争议条款约定诉讼", None),
    ],
)
def test_stated_litigation_or_place_is_followed(clause, kind_src, court):
    f = _with_institution(clause, None, _DEFENDANT_ADDRESS)
    assert f["document_kind"]["value"] == "民事起诉状"
    assert f["document_kind"]["src"].split("，")[0] == kind_src
    assert f["court_district"]["value"] == court


# 致送机构（「此致」下一行）与管辖句：没有抽取值、从条款原文截机构名时，带出完整的分会名
@pytest.mark.parametrize(
    ("clause", "body"),
    [
        ("争议提交虚构国际经济贸易仲裁委员会上海分会仲裁。", "虚构国际经济贸易仲裁委员会上海分会"),
        (
            "按以下方式2解决：(1)向工程所在地人民法院起诉；(2)向虚构国际经济贸易仲裁委员会华南分会申请仲裁。",
            "虚构国际经济贸易仲裁委员会华南分会",
        ),
        # 「分会」前面是「申请仲裁并由其」这类叙述，不是分会名：只取仲裁委员会
        ("争议向甲仲裁委员会申请仲裁并由其分会审理。", "甲仲裁委员会"),
        # 分会名较长、带括号（照原文写）、仲裁院 / 仲裁中心之后的分会
        ("争议提交虚构仲裁委员会海峡两岸经济合作示范区分会仲裁。", "虚构仲裁委员会海峡两岸经济合作示范区分会"),
        ("争议提交虚构仲裁委员会（上海分会）仲裁。", "虚构仲裁委员会（上海分会）"),
        ("争议提交虚构仲裁院深圳分会仲裁。", "虚构仲裁院深圳分会"),
        ("争议提交虚构国际仲裁中心华南分会仲裁。", "虚构国际仲裁中心华南分会"),
        ("争议提交虚构仲裁院仲裁。", "虚构仲裁院"),
        # 泛称不是分会名，致送总会名（宁缺勿造）
        ("争议提交虚构仲裁委员会任一分会仲裁。", "虚构仲裁委员会"),
        ("争议提交虚构仲裁委员会所属分会仲裁。", "虚构仲裁委员会"),
        ("争议提交虚构仲裁委员会下设分会仲裁。", "虚构仲裁委员会"),
        ("争议提交虚构仲裁委员会各分会仲裁。", "虚构仲裁委员会"),
        ("争议提交虚构仲裁委员会其分会仲裁。", "虚构仲裁委员会"),
        ("争议提交虚构仲裁委员会该分会仲裁。", "虚构仲裁委员会"),
        ("争议提交虚构仲裁委员会指定分会仲裁。", "虚构仲裁委员会"),
        ("争议提交虚构仲裁委员会有关分会仲裁。", "虚构仲裁委员会"),
    ],
)
def test_branch_name_cut_from_clause(clause, body):
    f = _with_institution(clause, None)
    assert f["document_kind"]["value"] == "仲裁申请书"
    assert f["addressee"]["value"] == body
    assert f"故申请人向{body}提请仲裁。" == f["jurisdiction_text"]["value"]
    assert "多个分会" not in f["court_district"]["src"]


@pytest.mark.parametrize(
    "clause",
    [
        "争议提交虚构仲裁委员会上海分会或北京分会仲裁。",
        "争议提交虚构仲裁委员会上海分会、北京分会仲裁。",
        "争议提交虚构仲裁委员会上海分会及北京分会仲裁。",
        "争议提交虚构仲裁委员会上海分会和北京分会仲裁。",
        "争议提交虚构仲裁委员会上海分会与北京分会仲裁。",
        "争议提交虚构仲裁委员会（上海分会或北京分会）仲裁。",
    ],
)
@pytest.mark.parametrize("extracted", [None, "虚构仲裁委员会"])
def test_several_branches_not_picked_for_lawyer(clause, extracted):
    """条款列了几个分会：不替律师选一个，致送总会名，管辖说明提示律师确定。"""
    f = _with_institution(clause, extracted)
    assert f["addressee"]["value"] == "虚构仲裁委员会"
    assert f["jurisdiction_text"]["value"] == "故申请人向虚构仲裁委员会提请仲裁。"
    assert "条款列了多个分会，请律师确定" in f["court_district"]["src"]
    assert "条款列了多个分会，请律师确定" in f["jurisdiction_text"]["src"]


@pytest.mark.parametrize(
    ("clause", "body"),
    [
        # 抽取值在条款里、后面紧跟具体分会名：致送带分会的全称
        ("争议提交虚构仲裁委员会上海分会仲裁。", "虚构仲裁委员会上海分会"),
        ("争议提交虚构仲裁委员会（上海分会）仲裁。", "虚构仲裁委员会（上海分会）"),
        # 抽取值后是泛称或叙述，或抽取值不在条款里：照用抽取值
        ("争议提交虚构仲裁委员会任一分会仲裁。", "虚构仲裁委员会"),
        ("争议向虚构仲裁委员会申请仲裁并由其分会审理。", "虚构仲裁委员会"),
        ("争议提交仲裁。", "虚构仲裁委员会"),
    ],
)
def test_extracted_head_office_takes_branch_from_clause(clause, body):
    f = _with_institution(clause, "虚构仲裁委员会")
    assert f["addressee"]["value"] == body
    assert f["jurisdiction_text"]["value"] == f"故申请人向{body}提请仲裁。"


def test_picked_option_extracted_head_office_takes_branch():
    """写明选项时，抽取值在选中项里、后接分会名，同样带上分会。"""
    f = _with_institution(
        "按以下方式2解决：(1)向工程所在地人民法院起诉；(2)向虚构仲裁委员会华南分会申请仲裁。", "虚构仲裁委员会"
    )
    assert f["addressee"]["value"] == "虚构仲裁委员会华南分会"


# ── 合同没有争议条款：按未约定，依民诉法第二十四条向被告住所地法院起诉（新案件核对）─────────────────
def test_no_dispute_clause_goes_to_defendant_seat_not_site():
    from app.services.complaint_renderer import render_complaint
    from app.services.derived_fields import apply_derived_fields

    from app.services.derived_fields import DISPUTE_ABSENT_NOTE

    fields = apply_derived_fields({
        "project_site": {"value": "上海市杨浦区虚构路1号", "src": "《合同.pdf》"},
        "defendant_address": {"value": "广州市海珠区虚构中路1号", "src": "企查查"},
        "dispute_clause_text": {"value": None, "src": f"《合同.pdf》{DISPUTE_ABSENT_NOTE}"},
    })
    assert fields["court_district"]["value"] == "广州市海珠区"
    assert "未约定争议解决方式" in fields["court_district"]["src"]
    assert "第二十四条" in fields["jurisdiction_text"]["value"]
    text = render_complaint(fields)
    assert "依据案涉合同【待补充】约定" not in text
    assert "第二十四条" in text and "广州市海珠区人民法院提起诉讼" in text


def test_unread_dispute_clause_is_left_to_lawyer():
    from app.services.derived_fields import OCR_BUDGET_HINT, apply_derived_fields

    # 出处为空（OCR 不可用、字节丢失、没有合同文件时也可能这样）同样证明不了合同读完了（#176 评审）
    for src in (f"{OCR_BUDGET_HINT}，合同可能未读完，未读到此条款，请查看合同材料", "《合同.pdf》扫描件暂未识别", ""):
        fields = apply_derived_fields({
            "project_site": {"value": "上海市杨浦区虚构路1号", "src": "《合同.pdf》"},
            "defendant_address": {"value": "广州市海珠区虚构中路1号", "src": "企查查"},
            "dispute_clause_text": {"value": None, "src": src},
        })
        node = fields["court_district"]
        assert node["value"] is None and "不能认定未约定" in node["src"], src


def test_dispute_absent_marked_only_when_every_main_contract_fully_read():
    # 只有每份主合同都全文读到（文字版；扫描件每页都有文字）时才写「已全文读完」标记（#176 评审）
    from app.services.clause_absence import mark_dispute_absent
    from app.services.derived_fields import DISPUTE_ABSENT_NOTE

    def run(files):
        fields = {"dispute_clause_text": {"value": None, "src": ""}}
        mark_dispute_absent(fields, files)
        return DISPUTE_ABSENT_NOTE in fields["dispute_clause_text"]["src"]

    text_contract = {"filename": "合同.pdf", "identified_type": "合同", "is_scanned": False, "text": "第一条 总则……"}
    scanned_full = {"filename": "扫描合同.pdf", "identified_type": "合同", "is_scanned": True, "page_count": 2,
                    "pages": [{"page": 1, "text": "第一条 工程概况：虚构项目电梯设备的供货与安装"},
                              {"page": 2, "text": "第九条 其他：本合同一式四份。（以下无正文）"}]}
    scanned_part = dict(scanned_full, pages=scanned_full["pages"][:1])
    scanned_none = dict(scanned_full, pages=[])
    approval = {"filename": "审批表.pdf", "identified_type": "审批表", "is_scanned": False, "text": "合同号"}
    assert run([approval, text_contract]) and run([scanned_full])
    assert not run([scanned_part]) and not run([scanned_none])  # 有页没读到、OCR 不可用
    assert not run([approval])  # 没有合同文件
    assert not run([text_contract, scanned_part])  # 有一份没读完
    # 已有页数上限提示的不改
    fields = {"dispute_clause_text": {"value": None, "src": "扫描识别页数已达上限，合同可能未读完"}}
    mark_dispute_absent(fields, [scanned_full])
    assert DISPUTE_ABSENT_NOTE not in fields["dispute_clause_text"]["src"]


def test_page_with_only_page_number_does_not_count_as_fully_read(monkeypatch):
    # 扫描合同第 3 页 OCR 只回来页码「- 3 -」，其余页都有正常文字：这一页等于没读到，
    # 不能写「合同已全文读完，未见争议解决条款」，管辖不按「未约定」处理（complaint-rules「管辖句」：每份主合同都确认全文读到）
    import asyncio
    from unittest.mock import AsyncMock

    from app.agent import nodes as nodes_mod
    from app.services.clause_absence import mark_dispute_absent
    from app.services import file_store
    from app.services.derived_fields import DISPUTE_ABSENT_NOTE, OCR_BUDGET_HINT

    async def fake(_pdf, n):
        return "- 3 -" if n == 3 else f"第{n}页虚构正文：设备参数与安装要求，与付款、争议条款无关。"

    monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(side_effect=fake))
    monkeypatch.setattr(nodes_mod, "_extract_clauses", AsyncMock(return_value={}))
    contract = {"filename": "安装合同.pdf", "identified_type": "合同", "is_scanned": True, "text": "",
                "pages": [], "page_count": 4, "file_id": file_store.put(b"%PDF-page-number-only")}
    out = asyncio.run(nodes_mod.ocr_augment_node({"files": [contract], "extracted_fields": {}}))
    fields = out["extracted_fields"]
    assert OCR_BUDGET_HINT not in str(fields.get("dispute_clause_text", {}).get("src") or "")  # 没碰上限

    mark_dispute_absent(fields, out["files"])
    assert DISPUTE_ABSENT_NOTE not in str(fields.get("dispute_clause_text", {}).get("src") or "")


_SITE = "南京市雨花台区虚构路88号"
_SIGN = "南京市虚构路1号"
# 争议条款 → 管辖句的写法（{seat} 是「法院辖区」半句里的写法，{court} 是法院名）
_COURT_SENTENCES = [
    ("向工程所在地人民法院提起诉讼。", f"因工程所在地为{_SITE}，属{{seat}}辖区，故原告向{{court}}提起诉讼。"),
    ("向交货地点人民法院提起诉讼。", f"因交货地点为{_SITE}，属{{seat}}辖区，故原告向{{court}}提起诉讼。"),
    ("向合同签订地人民法院提起诉讼。", f"合同签订地为{_SIGN}，故原告向{{court}}提起诉讼。"),
    ("向原告所在地人民法院提起诉讼。", "故原告向{court}提起诉讼。"),
    ("协商解决。", "依据《中华人民共和国民事诉讼法》第二十四条，故原告向{court}提起诉讼。"),
]


@pytest.mark.parametrize(("dispute", "sentence"), _COURT_SENTENCES)
@pytest.mark.parametrize(
    ("filled", "court", "seat"),
    [
        # 只填地名、没填：写法不变，地名里的空格也照旧
        ("南京市雨花台区", "南京市雨花台区人民法院", "南京市雨花台区法院"),
        ("南京市 雨花台区", "南京市 雨花台区人民法院", "南京市 雨花台区法院"),
        ("南京市中级", "南京市中级人民法院", "南京市中级法院"),
        (None, "【待补充】人民法院", "【待补充】法院"),
        # 市、区、县、旗的法院：写不写「人民」都与只填地名相同
        ("南京市雨花台区人民法院", "南京市雨花台区人民法院", "南京市雨花台区法院"),
        ("南京市雨花台区法院", "南京市雨花台区人民法院", "南京市雨花台区法院"),
        ("昆山市法院", "昆山市人民法院", "昆山市法院"),
        ("沛县法院", "沛县人民法院", "沛县法院"),
        ("虚构旗法院", "虚构旗人民法院", "虚构旗法院"),
        # 夹了空白、换行或看不见的字符
        ("南京市雨花台区 人民法院", "南京市雨花台区人民法院", "南京市雨花台区法院"),
        ("南京市雨花台区\n法 院\u200b", "南京市雨花台区人民法院", "南京市雨花台区法院"),
        # 其他法院全称照写
        ("南京市中级人民法院", "南京市中级人民法院", "南京市中级人民法院"),
        ("虚构市第一人民法院", "虚构市第一人民法院", "虚构市第一人民法院"),
        ("上海铁路运输法院", "上海铁路运输法院", "上海铁路运输法院"),
        ("南京海事法院", "南京海事法院", "南京海事法院"),
        ("上海知识产权法院", "上海知识产权法院", "上海知识产权法院"),
        ("杭州互联网法院", "杭州互联网法院", "杭州互联网法院"),
        # 法院名后还有括注、法庭，或写简称：照写，简称不展开
        ("南京市雨花台区人民法院（虚构法庭）",) * 3,
        ("南京市雨花台区人民法院虚构人民法庭",) * 3,
        ("虚构人民法庭",) * 3,
        ("虚构市中院",) * 3,
        ("虚构省高院",) * 3,
        # 末尾的标点、「法院辖区」的「辖区」不带进文书；只剩标点的按没填
        ("南京市雨花台区。", "南京市雨花台区人民法院", "南京市雨花台区法院"),
        ("南京市雨花台区 。", "南京市雨花台区人民法院", "南京市雨花台区法院"),
        ("南京市雨花台区人民法院。", "南京市雨花台区人民法院", "南京市雨花台区法院"),
        ("南京市雨花台区人民法院辖区", "南京市雨花台区人民法院", "南京市雨花台区法院"),
        ("上海铁路运输法院，", "上海铁路运输法院", "上海铁路运输法院"),
        ("上海铁路运输法院辖区", "上海铁路运输法院", "上海铁路运输法院"),
        # 「辖区」「管辖」等说明整段去掉，不截半段；夹着别的字的照写，地名后的不动
        *(
            (f"南京市雨花台区人民法院{tail}", "南京市雨花台区人民法院", "南京市雨花台区法院")
            for tail in ("管辖", "管辖区", "（辖区）", "(管辖)", "。辖区", "所辖区", "的辖区", "管辖范围", "辖区。")
        ),
        ("上海海事法院管辖区", "上海海事法院", "上海海事法院"),
        ("虚构市中院管辖区", "虚构市中院", "虚构市中院"),
        ("虚构市中级人民法院（虚构法庭）辖区",) + ("虚构市中级人民法院（虚构法庭）",) * 2,
        ("虚构自治区高级人民法院虚构分院",) * 3,
        ("南京市雨花台区人民法院（虚构法庭辖区）",) * 3,
        ("南京市雨花台区人民法院一审管辖区",) * 3,
        ("南京市雨花台区辖区", "南京市雨花台区辖区人民法院", "南京市雨花台区辖区法院"),
        ("。", "【待补充】人民法院", "【待补充】法院"),
    ],
)
def test_court_name_not_repeated(dispute, sentence, filled, court, seat):
    fields = {
        "dispute_clause_text": {"value": f"发生争议，{dispute}", "src": "《虚构合同.pdf》第3页"},
        "project_site": {"value": _SITE, "src": "《虚构合同.pdf》第1页"},
        "delivery_place": {"value": _SITE, "src": "《虚构合同.pdf》第1页"},
        "contract_sign_place": {"value": _SIGN, "src": "《虚构合同.pdf》第4页"},
        "court_district": {"value": filled, "src": "律师人工确认修改"},
    }
    out = apply_derived_fields(fields)
    assert out["jurisdiction_text"]["value"] == sentence.format(court=court, seat=seat)
    assert out["addressee"]["value"] == court
    assert out["court_district"]["value"] == filled  # 审核页上律师填的原值不改


def test_place_after_stray_court_word_keeps_suffix():
    # 从争议条款截出的辖区里混进「法院」二字、最后仍是地名的，照旧加后缀
    clause = {"value": "发生争议，提交法院或虚构市人民法院诉讼。", "src": "《虚构合同.pdf》第3页"}
    out = apply_derived_fields({"dispute_clause_text": clause})
    assert out["court_district"]["value"] == "法院或虚构市"
    assert out["addressee"]["value"] == "法院或虚构市人民法院"
