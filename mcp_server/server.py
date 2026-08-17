"""统一旅行数据 MCP server（FastMCP，HTTP 传输）。

数据源：
- 高德地图：天气、地理编码、路线规划、景点、美食
- SerpAPI：航班、酒店价格（酒店列表来自高德）
- Wikivoyage：景点攻略文字（中文优先、英文回退）

启动：python -m mcp_server.server
MCP HTTP 端点：http://localhost:8001/mcp
"""

from fastmcp import FastMCP

from . import amap_tools, serpapi_tools, wikivoyage, time_tools, train_tools

mcp = FastMCP("travel-mcp")

# 高德
mcp.add_tool(amap_tools.get_weather)
mcp.add_tool(amap_tools.geocode)
mcp.add_tool(amap_tools.plan_route)
mcp.add_tool(amap_tools.search_attractions)
mcp.add_tool(amap_tools.search_food)

# SerpAPI
mcp.add_tool(serpapi_tools.search_flights)
mcp.add_tool(serpapi_tools.search_hotels)
mcp.add_tool(serpapi_tools.search_hotel_prices)

# Wikivoyage
mcp.add_tool(wikivoyage.get_attraction_guide)

# 当前时间
mcp.add_tool(time_tools.get_current_time)

# 12306 火车票（第三方 mcp-server-12306 核心逻辑封装）
mcp.add_tool(train_tools.query_trains)
mcp.add_tool(train_tools.query_train_price)
mcp.add_tool(train_tools.search_train_stations)


def main() -> None:
    mcp.run(transport="http", host="0.0.0.0", port=8001)


if __name__ == "__main__":
    main()
