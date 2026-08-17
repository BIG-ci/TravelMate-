"""SerpAPI：航班查询与酒店价格（酒店列表来自高德，见 search_hotels）。"""

import datetime

from .amap_tools import search_poi
from .config import SERPAPI_BASE, SERPAPI_KEY, get_json


def _default_dates(check_in: str, check_out: str):
    """google_hotels 强制要求入住/退房日期；缺省时取「一周后住一晚」。"""
    today = datetime.date.today()
    if not check_in:
        check_in = (today + datetime.timedelta(days=7)).isoformat()
    if not check_out:
        check_out = (datetime.date.fromisoformat(check_in) + datetime.timedelta(days=1)).isoformat()
    return check_in, check_out


def _serpapi(params: dict) -> dict:
    if not SERPAPI_KEY:
        raise RuntimeError("未配置 SERPAPI_KEY，请在 .env 中填写 SerpApi key")
    return get_json(f"{SERPAPI_BASE}/search", {"api_key": SERPAPI_KEY, **params}, timeout=30.0)


def search_flights(departure: str, arrival: str, outbound_date: str, return_date: str = "") -> dict:
    """查询航班。departure/arrival 可填机场三字码（如 PEK/PVG）或城市名；日期格式 YYYY-MM-DD。"""
    params = {
        "engine": "google_flights",
        "departure_id": departure,
        "arrival_id": arrival,
        "outbound_date": outbound_date,
        "hl": "zh-cn",
        "currency": "CNY",
    }
    if return_date:
        # 往返：不设 type（默认即往返）
        params["return_date"] = return_date
    else:
        # 单程
        params["type"] = "2"

    data = _serpapi(params)
    if data.get("error"):
        return {"error": data["error"]}

    flights = []
    for key in ("best_flights", "other_flights"):
        for f in data.get(key) or []:
            flights.append(_parse_flight(f))

    return {"departure": departure, "arrival": arrival, "outbound_date": outbound_date, "flights": flights[:20]}


def _parse_flight(f: dict) -> dict:
    legs = []
    for s in f.get("flights") or []:
        dep = s.get("departure_airport") or {}
        arr = s.get("arrival_airport") or {}
        legs.append({
            "airline": s.get("airline"),
            "flight_number": s.get("flight_number"),
            "from": dep.get("name"),
            "to": arr.get("name"),
            "depart_time": dep.get("time"),
            "arrive_time": arr.get("time"),
        })
    return {
        "price": f.get("price"),
        "total_duration": f.get("total_duration"),
        "layovers": f.get("layovers"),
        "legs": legs,
    }


def search_hotel_prices(city: str, check_in: str = "", check_out: str = "") -> dict:
    """查询城市酒店价格（SerpAPI google_hotels）。check_in/check_out 格式 YYYY-MM-DD，缺省自动取「一周后住一晚」。"""
    check_in, check_out = _default_dates(check_in, check_out)
    params = {
        "engine": "google_hotels",
        "q": f"{city} 酒店",
        "hl": "zh-cn",
        "currency": "CNY",
        "check_in_date": check_in,
        "check_out_date": check_out,
    }

    data = _serpapi(params)
    if data.get("error"):
        return {"error": data["error"]}

    hotels = []
    for p in (data.get("properties") or [])[:20]:
        price = p.get("rate_per_night") or p.get("total_rate")
        if isinstance(price, dict):
            # google_hotels 的价格是嵌套结构，取数值最低价
            price = price.get("extracted_lowest") or price.get("lowest")
        images = p.get("images") or []
        img_urls = []
        for im in images[:3]:
            if isinstance(im, dict):
                im = im.get("thumbnail") or im.get("original_image")
            if isinstance(im, str) and im:
                img_urls.append(im)
        hotels.append({
            "name": p.get("name"),
            "price": price,
            "rating": p.get("overall_rating"),
            "reviews": p.get("reviews"),
            "stars": p.get("hotel_class"),
            "images": img_urls,
            "link": p.get("link"),
        })
    return {"city": city, "check_in": check_in, "check_out": check_out, "hotels": hotels}


def search_hotels(city: str, area: str = "", check_in: str = "", check_out: str = "") -> dict:
    """查询酒店：列表来自高德（名称/地址/坐标），价格参考来自 SerpAPI（google_hotels）。"""
    keywords = ("酒店" + (area if area else "")).strip()
    try:
        amap_hotels = search_poi(keywords, city)
    except Exception as e:  # noqa: BLE001
        amap_hotels = {"error": str(e)}
    try:
        prices = search_hotel_prices(city, check_in, check_out)
    except Exception as e:  # noqa: BLE001
        prices = {"error": str(e)}
    return {"city": city, "area": area, "amap_hotels": amap_hotels, "serpapi_hotels": prices}
