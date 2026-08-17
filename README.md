# AI 旅行规划助手（DeepSeek + 多智能体）

一个带**工具调用 + 多智能体编排**的旅行规划网页。用户用自然语言提需求，后端自动识别意图并路由到五个场景 agent，流式回复：

- 📅 行程规划 `plan_itinerary`
- 🍜 美食推荐 `recommend_food`
- 🏛️ 景点推荐 `recommend_attractions`
- 🏨 住房安排 `arrange_accommodation`
- 🚗 交通路线 `plan_transport`

## 多智能体架构

每轮用户提问，后端执行：

1. **意图路由（router）**：判断需求属于哪个/哪些场景；在「逐项规划」中解析用户 接受 / 追问 / 修改 / 放弃 意图。
2. **分流**：
   - 行程规划 → **Plan-and-Execute 状态机**：Supervisor 按任务队列（住宿→交通→景点→美食）逐项推进，每项经用户确认/调整后进入下一项，最终汇总成完整行程（一问一答）。
   - 其他单场景 → 对应场景 agent 直接跑工具循环、流式输出。
   - 复合问题 → **supervisor** 并行分派多个**子 agent**（各自调工具），再汇总成一篇回复。

## 技术栈

- 后端：Python + FastAPI，DeepSeek API（OpenAI 兼容协议）
- 前端：原生 HTML/CSS/JS，SSE 流式渲染，5 张景点背景每 5 秒轮换
- 模型：`deepseek-v4-pro`（默认，可用 `DEEPSEEK_MODEL` 覆盖）

## 目录结构

```
backend/
  main.py             FastAPI + /api/chat + 单/复合分发
  config.py           DeepSeek 客户端与配置
  llm.py              工具循环与流式调用
  router.py           意图路由 + 逐项规划意图解析
  planner.py          Plan-and-Execute 行程编排状态机
  supervisor.py       复合问题 supervisor
  agents.py           五个场景 agent 定义
  tools/travel_tools.py  工具 schema + 真实数据（高德/SerpAPI）
mcp_server/
  server.py            FastMCP 实例 + 工具注册 + 启动入口
  config.py            .env key + 公共 HTTP 请求
  amap_tools.py        天气/地理编码/路线/景点/美食
  serpapi_tools.py     航班/酒店价格（酒店列表来自高德）
  wikivoyage.py        景点攻略文字（中文优先、英文回退）
frontend/
  index.html / style.css / app.js
requirements.txt
```

## 安装与运行

1. 安装依赖：

   ```bash
   pip install -r requirements.txt
   ```

2. 设置 DeepSeek API key（二选一）：

   ```bash
   export DEEPSEEK_API_KEY=sk-...
   ```

   或新建 `.env` 文件：

   ```env
   DEEPSEEK_API_KEY=sk-...
   ```

3. 启动主应用（聊天网页 + 登录，**必跑**）：

   ```bash
   uvicorn backend.main:app --reload
   ```

4. 打开浏览器访问 <http://localhost:8000>。

> 本项目的「主应用」就是这个 FastAPI 服务（端口 8000）。下方「MCP 数据服务」是**另一个独立的可选服务**（端口 8001），不启动也不影响聊天和登录。

## Supabase 认证与数据

会话、消息、行程与用户资料存储在 Supabase。前端通过 anon key + RLS 直连，后端经 `/api/supabase-config` 下发连接信息。

**首次接入（在 Supabase 控制台操作）：**

1. 建项目，拿到 Project URL 与 anon public key，填入 `.env` 的 `SUPABASE_URL` / `SUPABASE_ANON_KEY`。
2. 在 SQL Editor 执行 `supabase/setup.sql`（幂等，可重复执行）。
3. Authentication → Providers → Email：关掉 **Confirm email**（开发期注册即用）。

**GitHub 登录（可选）：**

1. GitHub → Settings → Developer settings → OAuth Apps 新建应用，回调地址填 `https://wfxcjdtqlawnrjrgofyf.supabase.co/auth/v1/callback`。
2. Supabase → Authentication → Providers → GitHub：开启并填入 Client ID / Secret。
3. Supabase → Authentication → URL Configuration：Site URL 设为 `http://localhost:8000`，Redirect URLs 加 `http://localhost:8000/**`。

**密码重置：**

- 前端调用 `resetPasswordForEmail`（`redirectTo` 指向 `/auth/reset`），Supabase 发邮件；用户点链接跳回 `/auth/reset`，前端据 URL hash 的 `type=recovery` 显示「设置新密码」表单，调用 `updateUser` 完成更新。
- Redirect URLs 需包含 `/auth/reset` 对应的地址（如 `http://localhost:8000/auth/reset`）。

**登录有效期（7 天令牌）：**

- Supabase 控制台 → Authentication → Settings → 把 **Access token (JWT) expiry time** 设为 `604800`（秒，即 7 天）；**Refresh token expiry** 可按需设为 `604800` 或更长。
- 前端 `createClient` 已开启 `persistSession` + `autoRefreshToken`：刷新页面不丢登录态，令牌临近过期会自动用 refresh token 续期。

## MCP 数据服务（FastMCP，可选）

> **这是另一个独立的服务，跟主应用分开跑、互不影响。** 主应用的聊天已经直接 import 这里的工具函数拿到酒店/航班/地铁等真实数据（见 `backend/tools/travel_tools.py`），**无需**启动本服务即可在聊天里查真实酒店、地铁、航班；本服务仅用于把工具以 MCP 协议暴露给其他客户端，并额外提供天气/攻略等尚未接入聊天的工具。

`mcp_server/` 是一个**统一旅行数据 MCP server**（HTTP 传输），把多类真实数据源整合成 13 个 MCP 工具，供主后端或其他程序经 HTTP 调用：

| 工具 | 数据源 | 说明 |
|---|---|---|
| `get_weather` | 高德 | 城市实时天气 + 预报 |
| `geocode` | 高德 | 地址/地名 → 经纬度 |
| `plan_route` | 高德 | 公交/驾车/步行路线规划 |
| `search_attractions` | 高德 | 景点 POI |
| `search_food` | 高德 | 美食 POI |
| `search_flights` | SerpAPI | 航班 |
| `search_hotels` | 高德 + SerpAPI | 酒店列表（高德）+ 价格（SerpAPI） |
| `search_hotel_prices` | SerpAPI | 酒店价格 |
| `get_attraction_guide` | Wikivoyage | 景点攻略文字（中文优先、英文回退） |
| `get_current_time` | 内置 | 当前日期时间（默认中国时区） |
| `query_trains` | 12306 | 火车/高铁余票、车次、时刻、席别 |
| `query_train_price` | 12306 | 各车次票价 |
| `search_train_stations` | 12306 | 车站模糊搜索（中文/拼音/简拼/三字码） |

**准备 key**（写入 `.env`）：

```env
AMAP_KEY=高德地图 Web 服务 key
SERPAPI_KEY=SerpApi key
```

**启动**：

```bash
python -m mcp_server.server
```

服务监听 `http://localhost:8001`，MCP Streamable HTTP 端点为 `http://localhost:8001/mcp`。任何 MCP 客户端（或直接走 JSON-RPC over HTTP）都能连接并调用上述工具。

> 高德 direction 接口要求经纬度，`plan_route` 内部会先把地名地理编码成坐标再调用；Wikivoyage 经 MediaWiki API 取攻略，中文无结果时自动回退英文。

### 12306 火车票工具（第三方）

聊天里的「高铁/火车票」查询与 MCP 的 `query_trains` / `query_train_price` / `search_train_stations` 复用第三方项目 [drfccv/mcp-server-12306](https://github.com/drfccv/mcp-server-12306) 的核心查询逻辑（vendored 到 `mcp_12306/`，MIT License），**直连 12306 官方公开接口**（kyfw.12306.cn），无需额外 key。

- 车站数据文件 `mcp_12306/resources/station_name.js` 已随仓库下载；如车站信息过期，可重新下载覆盖：
  ```bash
  curl -sS "https://kyfw.12306.cn/otn/resources/js/framework/station_name.js" -o mcp_12306/resources/station_name.js
  ```
- 12306 仅支持查询「今天起 14 天内」的车次；余票为实时结果，反爬虫或网络波动时可能偶发失败（工具会如实返回错误）。

> ⚠️ 仅供学习与研究，严禁商用；使用造成的后果（如封禁、数据异常等）由使用者自行承担，请遵守中国法律法规与 12306 官方规定。

## 说明

- 美食/景点/酒店/交通已接**真实数据**（高德 POI 照片评分 + SerpAPI 价格/航班 + 12306 火车票），需在 `.env` 填 `AMAP_KEY` / `SERPAPI_KEY`；12306 工具无需额外 key。行程规划由「管家」agent 直接编排真实数据工具**一次性输出完整方案**（`plan_itinerary` 内置示例已停用）。
- 背景图为 Unsplash 远程景点图，离线加载失败时自动回退到深色渐变。
- 行程规划状态机（Plan-and-Execute）保存在内存中（单进程）；多进程/重启后会重置当前进度，不影响核心功能。
