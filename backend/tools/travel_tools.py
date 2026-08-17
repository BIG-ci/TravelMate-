"""五个旅行场景工具：OpenAI 格式 schema + 真实数据实现。

工具名（与场景一一对应）：
  plan_itinerary        行程规划（暂用内置示例数据）
  recommend_food        美食推荐（高德 POI）
  recommend_attractions 景点推荐（高德 POI）
  arrange_accommodation 住房安排（高德酒店列表 + SerpAPI 价格）
  plan_transport        交通路线（高德公交/驾车 + SerpAPI 航班）

真实数据来自 mcp_server 包（同一仓库），无需单独起 MCP HTTP 服务。
"""

import json
import re

from backend.tracing import trace
from mcp_server.amap_tools import plan_route, search_poi
from mcp_server.serpapi_tools import search_flights, search_hotels
from mcp_server.time_tools import get_current_time
from mcp_server.train_tools import query_trains, query_train_price, search_train_stations

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _parse_dates(dates: str):
    """从「2026-09-01 至 2026-09-03」提取入住/退房日期。"""
    m = _DATE_RE.findall(dates or "")
    if not m:
        return "", ""
    return m[0], (m[1] if len(m) > 1 else "")


def _parse_date(date: str):
    m = _DATE_RE.search(date or "")
    return m.group(0) if m else ""


# ---------------------------------------------------------------------------
# 行程规划（暂用内置示例数据；真实版待接入景点 + 路线串联）
# ---------------------------------------------------------------------------

CITY_ATTRACTIONS = {
    "北京": [
        {"name": "故宫博物院", "intro": "明清两代皇宫，世界文化遗产", "ticket": "60 元", "duration": "约 3 小时"},
        {"name": "八达岭长城", "intro": "明长城精华段，气势恢宏", "ticket": "40 元", "duration": "约 4 小时"},
        {"name": "颐和园", "intro": "皇家园林，湖光山色", "ticket": "30 元", "duration": "约 3 小时"},
        {"name": "天坛公园", "intro": "明清皇帝祭天场所", "ticket": "15 元", "duration": "约 2 小时"},
    ],
    "上海": [
        {"name": "外滩", "intro": "万国建筑博览群与陆家嘴天际线", "ticket": "免费", "duration": "约 2 小时"},
        {"name": "上海迪士尼乐园", "intro": "主题乐园，适合亲子与情侣", "ticket": "475 元起", "duration": "1 天"},
        {"name": "豫园", "intro": "江南古典园林与城隍庙商圈", "ticket": "40 元", "duration": "约 2 小时"},
        {"name": "上海博物馆", "intro": "馆藏丰富，免费参观", "ticket": "免费", "duration": "约 2 小时"},
    ],
    "成都": [
        {"name": "成都大熊猫繁育研究基地", "intro": "近距离观察大熊猫", "ticket": "55 元", "duration": "约 3 小时"},
        {"name": "宽窄巷子", "intro": "老成都街巷与茶馆文化", "ticket": "免费", "duration": "约 2 小时"},
        {"name": "武侯祠", "intro": "三国文化圣地", "ticket": "50 元", "duration": "约 2 小时"},
        {"name": "都江堰", "intro": "世界文化遗产水利工程", "ticket": "80 元", "duration": "约半天"},
    ],
}

DEFAULT_ATTRACTIONS = [
    {"name": "城市地标", "intro": "当地最具代表性的景点", "ticket": "以现场为准", "duration": "约 2 小时"},
    {"name": "历史文化街区", "intro": "感受当地人文风貌", "ticket": "免费", "duration": "约 2 小时"},
    {"name": "自然风光景区", "intro": "亲近自然，适合拍照", "ticket": "以现场为准", "duration": "约半天"},
]

CITY_TRANSIT = {
    "北京": {"地铁": "北京地铁 1/2/4/8 号线", "公交": "北京公交", "到达": "高铁(G 字头)至北京南站 / 飞机至首都·大兴机场"},
    "上海": {"地铁": "上海地铁 1/2/10/11 号线", "公交": "上海公交", "到达": "高铁(G 字头)至虹桥站 / 飞机至虹桥·浦东机场"},
    "成都": {"地铁": "成都地铁 1/2/3 号线", "公交": "成都公交·熊猫直通车", "到达": "高铁(G 字头)至成都东站 / 飞机至双流·天府机场"},
}

DEFAULT_TRANSIT = {"地铁": "当地地铁/轻轨", "公交": "当地公交", "到达": "高铁或飞机抵达市中心"}


def plan_itinerary(destination, days, travelers="两人", preferences="美食与自然风光"):
    """生成按天、按时段拆分的行程规划（含每段公共交通方式）。"""
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 3
    days = max(1, min(days, 7))
    spots = CITY_ATTRACTIONS.get(destination, DEFAULT_ATTRACTIONS)
    transit = CITY_TRANSIT.get(destination, DEFAULT_TRANSIT)

    itinerary = []
    for i in range(days):
        a = spots[i % len(spots)]
        b = spots[(i + 1) % len(spots)]
        itinerary.append({
            "day": f"第 {i + 1} 天",
            "arrive": transit["到达"] if i == 0 else None,
            "schedule": [
                {"time": "08:30-11:00", "place": a["name"],
                 "activity": f"游览「{a['name']}」（{a['duration']}），{a['intro']}",
                 "transport": f"{transit['地铁']} 前往"},
                {"time": "11:00-11:30", "place": "途中",
                 "activity": "乘公共交通换乘前往午餐点",
                 "transport": f"{transit['公交']}"},
                {"time": "12:00-13:30", "place": "附近餐厅",
                 "activity": "午餐，品尝当地特色美食",
                 "transport": "步行"},
                {"time": "13:30-16:00", "place": b["name"],
                 "activity": f"游览「{b['name']}」（{b['duration']}）",
                 "transport": f"{transit['地铁']} 前往"},
                {"time": "16:00-16:30", "place": "返回酒店",
                 "activity": "乘公共交通回酒店稍作休整",
                 "transport": f"{transit['地铁']} / {transit['公交']}"},
                {"time": "18:00-20:00", "place": "晚餐地点",
                 "activity": "晚餐，品尝当地美食",
                 "transport": "步行 / 打车"},
            ],
        })

    return {
        "destination": destination,
        "days": days,
        "travelers": travelers,
        "preferences": preferences,
        "itinerary": itinerary,
    }


# ---------------------------------------------------------------------------
# 真实数据工具（高德 + SerpAPI）
# ---------------------------------------------------------------------------

def recommend_food(destination, cuisine="当地特色", budget="人均 100 元左右"):
    """根据目的地与口味预算推荐当地美食（高德 POI：餐厅/评分/照片）。"""
    keywords = cuisine if cuisine and cuisine != "当地特色" else "美食"
    foods = search_poi(keywords, destination)
    if isinstance(foods, dict):  # 出错时为 {"error": ...}
        return {"destination": destination, "cuisine": cuisine, "budget": budget,
                "recommendations": [], "error": foods.get("error")}
    return {"destination": destination, "cuisine": cuisine, "budget": budget,
            "recommendations": foods}


def recommend_attractions(destination, interests="综合", duration="2 天"):
    """根据目的地与兴趣推荐景点（高德 POI：名称/地址/评分/照片）。"""
    keywords = interests if interests and interests != "综合" else "景点"
    spots = search_poi(keywords, destination)
    if isinstance(spots, dict):
        return {"destination": destination, "interests": interests, "duration": duration,
                "attractions": [], "error": spots.get("error")}
    return {"destination": destination, "interests": interests, "duration": duration,
            "attractions": spots}


def arrange_accommodation(destination, budget="经济型", area="市中心", dates="待定"):
    """推荐住宿：酒店列表来自高德（名称/地址/评分/照片），价格来自 SerpAPI。"""
    check_in, check_out = _parse_dates(dates)
    area_kw = "" if area in ("", "市中心") else area
    try:
        result = search_hotels(destination, area_kw, check_in, check_out)
    except Exception as exc:  # noqa: BLE001
        return {"destination": destination, "budget": budget, "area": area, "dates": dates,
                "hotels": [], "prices": [], "error": str(exc)}

    amap = result.get("amap_hotels") or []
    serp = result.get("serpapi_hotels") or {}
    prices = serp.get("hotels", []) if isinstance(serp, dict) else []
    return {
        "destination": destination, "budget": budget, "area": area, "dates": dates,
        "hotels": amap if isinstance(amap, list) else [],      # 高德酒店（含照片/评分）
        "prices": prices,                                       # SerpAPI 价格（含照片/链接）
        "error": None,
    }


def plan_transport(origin, destination, mode="公共交通", date="待定"):
    """规划交通路线：地铁/公交/自驾走真实路线（含具体首末班时间），飞机走航班。"""
    m = (mode or "").strip()

    if any(k in m for k in ("飞机", "航班", "机票")):
        outbound = _parse_date(date)
        if not outbound:
            return {"origin": origin, "destination": destination, "mode": mode, "date": date,
                    "options": {}, "error": "查询航班需要具体出发日期（YYYY-MM-DD）"}
        flights = search_flights(origin, destination, outbound)
        return {"origin": origin, "destination": destination, "mode": mode, "date": date,
                "options": flights, "error": None}

    route_mode = "transit"
    if any(k in m for k in ("自驾", "开车", "驾车")):
        route_mode = "driving"
    elif any(k in m for k in ("步行", "走路")):
        route_mode = "walking"

    route = plan_route(origin, destination, route_mode)
    return {"origin": origin, "destination": destination, "mode": mode, "date": date,
            "options": route, "error": None}


TOOL_FUNCTIONS = {
    "plan_itinerary": plan_itinerary,
    "recommend_food": recommend_food,
    "recommend_attractions": recommend_attractions,
    "arrange_accommodation": arrange_accommodation,
    "plan_transport": plan_transport,
    "get_current_time": get_current_time,
    "query_trains": query_trains,
    "query_train_price": query_train_price,
    "search_train_stations": search_train_stations,
}

# LangSmith 追踪：工具调用作为子 span（未配置时零开销透传）
TOOL_FUNCTIONS = {
    name: trace(name=name, run_type="tool")(fn)
    for name, fn in TOOL_FUNCTIONS.items()
}


# ---------------------------------------------------------------------------
# 工具 JSON Schema（OpenAI / DeepSeek 兼容格式）
# ---------------------------------------------------------------------------

def _tool(name, description, params):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": params,
        },
    }


TOOLS = [
    _tool(
        "plan_itinerary",
        "根据目的地、天数、出行人数和偏好，生成按天、按时段细分的行程规划（含每段公共交通方式）。当用户要规划旅行行程、安排每天玩什么时调用。",
        {
            "type": "object",
            "properties": {
                "destination": {"type": "string", "description": "目的地城市"},
                "days": {"type": "integer", "description": "游玩天数"},
                "travelers": {"type": "string", "description": "出行人数/类型，如：情侣、家庭、独自"},
                "preferences": {"type": "string", "description": "偏好，如：历史文化、自然风光、美食、购物"},
            },
            "required": ["destination", "days"],
        },
    ),
    _tool(
        "recommend_food",
        "根据目的地、菜系口味和人均预算，推荐真实餐厅/美食（含地址、评分与照片）。当用户问吃什么、有什么好吃的、美食推荐时调用。",
        {
            "type": "object",
            "properties": {
                "destination": {"type": "string", "description": "目的地城市"},
                "cuisine": {"type": "string", "description": "菜系/口味偏好，如：川菜、火锅、小吃、素食"},
                "budget": {"type": "string", "description": "人均预算，如：50 元以下、50-150 元、150 元以上"},
            },
            "required": ["destination"],
        },
    ),
    _tool(
        "recommend_attractions",
        "根据目的地、兴趣类型和游玩时长，推荐真实景点（含地址、评分与照片）。当用户问去哪玩、有什么景点、景点推荐时调用。",
        {
            "type": "object",
            "properties": {
                "destination": {"type": "string", "description": "目的地城市"},
                "interests": {"type": "string", "description": "兴趣类型，如：历史古迹、自然风光、博物馆、网红打卡"},
                "duration": {"type": "string", "description": "可游玩时长，如：半天、一整天、2 天"},
            },
            "required": ["destination"],
        },
    ),
    _tool(
        "arrange_accommodation",
        "根据目的地、预算、区域偏好和入住日期，推荐真实酒店（含地址、评分、照片与价格）。当用户问住哪、订酒店、住宿推荐时调用。",
        {
            "type": "object",
            "properties": {
                "destination": {"type": "string", "description": "目的地城市"},
                "budget": {"type": "string", "description": "预算档位，如：经济型、舒适型、豪华型"},
                "area": {"type": "string", "description": "区域偏好，如：市中心、景区附近、交通枢纽"},
                "dates": {"type": "string", "description": "入住日期，如：2026-09-01 至 2026-09-03"},
            },
            "required": ["destination"],
        },
    ),
    _tool(
        "plan_transport",
        "根据出发地、目的地、交通方式和日期，规划真实路线。地铁/公交会给出具体线路、上下车站点与首末班时间；飞机给出真实航班。当用户问怎么去、交通方式、路线安排、地铁怎么坐时调用。",
        {
            "type": "object",
            "properties": {
                "origin": {"type": "string", "description": "出发地"},
                "destination": {"type": "string", "description": "目的地"},
                "mode": {"type": "string", "description": "交通方式，如：公共交通/地铁、自驾、飞机、步行"},
                "date": {"type": "string", "description": "出发日期，如：2026-09-01"},
            },
            "required": ["origin", "destination"],
        },
    ),
    _tool(
        "get_current_time",
        "获取当前日期与时间（默认中国时区），用于确定「今天/明天/后天」、为订票或行程选正确日期。当需要知道当前时间或推算日期时调用。",
        {
            "type": "object",
            "properties": {
                "timezone": {"type": "string", "description": "时区，如 Asia/Shanghai（默认）"},
            },
        },
    ),
    _tool(
        "query_trains",
        "查询 12306 真实火车票/高铁：出发站到到达站某日期的全部车次、时刻、历时、各席别余票。当用户问高铁/火车/动车票、车次、余票、几点发车、多久到站时调用。出发/到达可填城市名或具体站名（如北京、上海、北京南）。",
        {
            "type": "object",
            "properties": {
                "from_station": {"type": "string", "description": "出发站，如：北京"},
                "to_station": {"type": "string", "description": "到达站，如：上海"},
                "train_date": {"type": "string", "description": "出发日期，格式 YYYY-MM-DD"},
            },
            "required": ["from_station", "to_station", "train_date"],
        },
    ),
    _tool(
        "query_train_price",
        "查询 12306 各车次票价（二等座/一等座/商务座等）。可传 train_code 只查某车次。当用户问票价、多少钱时调用。",
        {
            "type": "object",
            "properties": {
                "from_station": {"type": "string", "description": "出发站，如：北京"},
                "to_station": {"type": "string", "description": "到达站，如：上海"},
                "train_date": {"type": "string", "description": "出发日期，格式 YYYY-MM-DD"},
                "train_code": {"type": "string", "description": "车次号（可选），如：G123"},
            },
            "required": ["from_station", "to_station", "train_date"],
        },
    ),
    _tool(
        "search_train_stations",
        "模糊搜索火车站（中文名/拼音/简拼/三字码）。当不确定站名或需要确认车站代码时调用。",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "车站搜索关键词，如：北京、beijing、bj"},
            },
            "required": ["query"],
        },
    ),
]


def to_json(value) -> str:
    """把工具结果序列化为给模型的字符串。"""
    return json.dumps(value, ensure_ascii=False)
