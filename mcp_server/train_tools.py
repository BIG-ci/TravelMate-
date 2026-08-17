"""12306 火车票/高铁查询工具（第三方 mcp-server-12306 核心逻辑的同步封装）。

底层复用 vendored 包 ``mcp_12306``（MIT License，直连 12306 官方公开接口），
其查询函数为 async；这里用 ``asyncio.run`` 做同步封装，并做懒加载车站数据，
供后端工具循环与 FastMCP 两种调用方使用。
"""

import asyncio
import json
import threading

from mcp_12306.services.ticket_service import (
    query_ticket_price_validated,
    query_tickets_validated,
    search_stations_validated,
    station_service,
)

_loaded = False
_lock = threading.Lock()


def _ensure_stations() -> None:
    """首次使用时加载车站数据（从 mcp_12306/resources/station_name.js）。"""
    global _loaded
    if _loaded:
        return
    with _lock:
        if _loaded:
            return
        try:
            asyncio.run(station_service.load_stations())
        except Exception:  # noqa: BLE001 —— 加载失败时查询会返回「车站无效」提示，不阻断
            pass
        _loaded = True


def _run(coro):
    _ensure_stations()
    return asyncio.run(coro)


def _unwrap(result):
    """把 mcp_12306 的 [{'type':'text','text': json}] 还原成 dict。"""
    if isinstance(result, list) and result and isinstance(result[0], dict):
        text = result[0].get("text", "{}")
        try:
            return json.loads(text)
        except Exception:  # noqa: BLE001
            return {"raw": text}
    return {"raw": str(result)}


def query_trains(from_station: str, to_station: str, train_date: str) -> dict:
    """查询 12306 余票/车次/座席/时刻（含高铁 G/D/C 等）。日期格式 YYYY-MM-DD。"""
    return _unwrap(_run(query_tickets_validated({
        "from_station": from_station,
        "to_station": to_station,
        "train_date": train_date,
    })))


def query_train_price(from_station: str, to_station: str, train_date: str, train_code: str = "") -> dict:
    """查询 12306 各车次票价；train_code 可选（如 G123，指定则只返回该车次）。"""
    args = {
        "from_station": from_station,
        "to_station": to_station,
        "train_date": train_date,
    }
    if train_code:
        args["train_code"] = train_code
    return _unwrap(_run(query_ticket_price_validated(args)))


def search_train_stations(query: str) -> dict:
    """模糊搜索火车站（支持中文名、拼音、简拼、三字码）。"""
    return _unwrap(_run(search_stations_validated({"query": query, "limit": 10})))
