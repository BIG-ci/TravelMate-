"""高德地图 Web 服务 API：天气、地理编码、路线规划、景点/美食 POI。"""

import re

from .config import AMAP_BASE, AMAP_KEY, get_json

# 经纬度坐标格式："经度,纬度"（如 116.397755,39.903182）
_COORD_RE = re.compile(r"^\d+(\.\d+)?,\d+(\.\d+)?$")


def _amap(path: str, params: dict) -> dict:
    if not AMAP_KEY:
        raise RuntimeError("未配置 AMAP_KEY，请在 .env 中填写高德地图 key")
    return get_json(f"{AMAP_BASE}{path}", {"key": AMAP_KEY, **params})


def get_weather(city: str, extensions: str = "all") -> dict:
    """查询城市天气。extensions：base=仅实时天气，all=实时+预报（默认）。"""
    data = _amap("/v3/weather/weatherInfo", {"city": city, "extensions": extensions})
    if data.get("status") != "1":
        return {"error": data.get("info", "天气查询失败")}
    return {"city": city, "live": data.get("lives", []), "forecast": data.get("forecasts", [])}


def geocode(address: str, city: str = "") -> dict:
    """地理编码：把地址/地名转换为经纬度坐标与标准化地址。city 可选，用于限定城市。"""
    params = {"address": address}
    if city:
        params["city"] = city
    data = _amap("/v3/geocode/geo", params)
    if data.get("status") != "1":
        return {"error": data.get("info", "地理编码失败")}
    return {"address": address, "geocodes": data.get("geocodes", [])}


def _resolve(place: str, city: str) -> tuple[str, str]:
    """把地点解析为 (经纬度, 城市名)；已是坐标则原样返回。"""
    if _COORD_RE.match(place.strip()):
        return place.strip(), city
    params = {"address": place}
    if city:
        params["city"] = city
    data = _amap("/v3/geocode/geo", params)
    if data.get("status") != "1" or not data.get("geocodes"):
        raise RuntimeError(f"无法定位「{place}」：{data.get('info', '未知原因')}")
    g = data["geocodes"][0]
    return g["location"], city or g.get("city") or g.get("province") or ""


def plan_route(origin: str, destination: str, mode: str = "transit", city: str = "") -> dict:
    """路线规划。mode：transit=公交/地铁、driving=驾车、walking=步行。origin/destination 为地点名或经纬度。"""
    if mode == "transit":
        # 同城公交：先解析目的地锁定城市，再反推出发地，避免「前门」这类同名地点误配到外省
        d, dc = _resolve(destination, city)
        if not city:
            city = dc
        o, _oc = _resolve(origin, city)
    else:
        o, oc = _resolve(origin, city)
        d, _dc = _resolve(destination, city)
        if not city:
            city = oc

    if mode == "driving":
        data = _amap("/v3/direction/driving", {"origin": o, "destination": d})
    elif mode == "walking":
        data = _amap("/v4/direction/walking", {"origin": o, "destination": d})
    else:
        params = {"origin": o, "destination": d}
        if city:
            params["city"] = city
        data = _amap("/v3/direction/transit/integrated", params)

    if data.get("status") != "1":
        return {"error": data.get("info", "路线规划失败")}
    return _summarize_route(data.get("route") or {}, mode)


def _fmt_time(t) -> str | None:
    """高德时刻字段如 '0503' → '05:03'；空/异常值返回 None。"""
    if isinstance(t, str) and len(t) >= 4:
        return f"{t[:2]}:{t[2:]}"
    return None


def _transit_segment(seg: dict) -> dict:
    """解析公交/地铁/步行/打车段，返回类型、线路名、起终点、时刻与途经站。

    高德 transit/integrated 接口把地铁和公交都放在 bus.buslines 里（靠 type 字段区分），
    纯步行段 buslines 为空、走 walking 字段。时刻字段含义：
    - start_time / end_time：整条线路首末班车
    - station_start_time / station_end_time：上车那一站的首末班车
    """
    lines = ((seg.get("bus") or {}).get("buslines")) or []
    if lines:
        line = lines[0]
        via = [s.get("name") for s in (line.get("via_stops") or []) if s.get("name")]
        return {
            "type": line.get("type") or "公交",
            "line": line.get("name"),
            "start": (line.get("departure_stop") or {}).get("name"),
            "end": (line.get("arrival_stop") or {}).get("name"),
            "start_time": _fmt_time(line.get("start_time")),
            "end_time": _fmt_time(line.get("end_time")),
            "station_start_time": _fmt_time(line.get("station_start_time")),
            "station_end_time": _fmt_time(line.get("station_end_time")),
            "via_stops": via,
        }
    walking = seg.get("walking") or {}
    if walking:
        return {"type": "步行", "line": None, "start": None, "end": None,
                "distance": walking.get("distance"), "duration": walking.get("duration")}
    if seg.get("taxi"):
        return {"type": "打车", "line": None, "start": None, "end": None}
    return {"type": "其他", "line": None, "start": None, "end": None}


def _summarize_route(route: dict, mode: str) -> dict:
    if mode == "transit":
        t = (route.get("transits") or [{}])[0]
        segments = [_transit_segment(seg) for seg in (t.get("segments") or [])[:20]]
        return {"mode": "transit", "distance": t.get("distance"), "duration": t.get("duration"), "segments": segments}

    p = (route.get("paths") or [{}])[0]
    steps = [{"instruction": s.get("instruction")} for s in (p.get("steps") or [])[:20]]
    return {"mode": mode, "distance": p.get("distance"), "duration": p.get("duration"), "steps": steps}


def _same_place(a: str, b: str) -> bool:
    """判断两个地名是否指向同一城市（忽略「市/地区/特别行政区」等后缀差异）。"""
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return False
    for suffix in ("特别行政区", "地区", "市"):
        if a.endswith(suffix):
            a = a[:-len(suffix)]
        if b.endswith(suffix):
            b = b[:-len(suffix)]
    return a == b


def _resolve_search_scope(place: str) -> tuple[str, str]:
    """把搜索地点解析成 (高德 city 参数, 附加关键词)。

    高德 POI 文本搜索的 city 只认「城市名/adcode」；「虎门」「莞城」这类乡镇/片区
    直接当 city 传会被高德误判（甚至退回北京）。先用地理编码锁定真实城市，并把原
    地点并入关键词，这样既能搜到正确城市、又能锁定到具体片区。
    """
    if not place or _COORD_RE.match(place.strip()):
        return place, ""
    try:
        geo = geocode(place)
        geos = geo.get("geocodes") or []
        if geos:
            city = (geos[0].get("city") or "").strip()
            if city and not _same_place(city, place):
                return city, place
    except Exception:
        pass
    return place, ""


def search_poi(keywords: str, city: str, offset: int = 15) -> dict:
    """按关键词搜索城市 POI，返回名称/地址/坐标/类型/评分/照片列表。"""
    search_city, extra = _resolve_search_scope(city)
    kw = f"{extra} {keywords}".strip() if extra else keywords
    data = _amap("/v3/place/text", {
        "keywords": kw, "city": search_city, "citylimit": "true",
        "offset": str(offset), "page": "1", "extensions": "all",
    })
    if data.get("status") != "1":
        return {"error": data.get("info", "POI 搜索失败")}
    result = []
    for p in data.get("pois") or []:
        biz = p.get("biz_ext") or {}
        photos = [
            (ph.get("url") or "").replace("http://", "https://")
            for ph in (p.get("photos") or [])[:6]
            if ph.get("url")
        ]
        result.append({
            "name": p.get("name"),
            "address": p.get("address"),
            "location": p.get("location"),
            "type": p.get("type"),
            "district": p.get("adname"),
            "rating": biz.get("rating"),
            "tel": p.get("tel"),
            "photos": photos,
        })
    return result


def search_attractions(city: str, keywords: str = "景点") -> dict:
    """搜索城市景点 POI（名称/地址/坐标）。keywords 可自定义，如「博物馆」「古镇」。"""
    return {"city": city, "attractions": search_poi(keywords, city)}


def search_food(city: str, keywords: str = "美食") -> dict:
    """搜索城市美食 POI（餐厅/小吃）。keywords 可自定义，如「火锅」「粤菜」。"""
    return {"city": city, "food": search_poi(keywords, city)}
