"""MCP server 全局配置：从项目根目录 .env 读取 API key，提供公共 HTTP 请求。"""

import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

# 项目根目录（mcp_server 的上一级），.env 就在那里
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

AMAP_KEY = os.environ.get("AMAP_KEY", "")
SERPAPI_KEY = os.environ.get("SERPAPI_KEY", "")

AMAP_BASE = "https://restapi.amap.com"
SERPAPI_BASE = "https://serpapi.com"

# 默认请求头：Wikimedia 会拦截默认 python 客户端 UA（返回 403），故统一带一个描述性 UA
DEFAULT_HEADERS = {"User-Agent": "travel-mcp/1.0 (https://github.com/; dev@example.com)"}


def get_json(url: str, params: dict, timeout: float = 15.0, headers: dict | None = None) -> dict:
    """GET 请求并解析 JSON；网络/HTTP 错误会抛异常，由上层工具处理。"""
    r = httpx.get(url, params=params, timeout=timeout, follow_redirects=True,
                  headers=headers or DEFAULT_HEADERS)
    r.raise_for_status()
    return r.json()
