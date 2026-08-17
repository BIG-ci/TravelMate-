# AI 旅行规划助手 —— 记忆功能设计（PostgreSQL + LangGraph Checkpoints + ChromaDB）

- 日期：2026-08-13
- 状态：设计已确认，待实现

## 1. 目标

为现有「AI 旅行规划助手」新增记忆与多用户能力：

1. **多用户 + 登录认证**（用户名密码 + JWT）。
2. **PostgreSQL + LangGraph checkpointer** 持久化「对话 + 执行状态」。
3. **ChromaDB** 存储用户画像（旅行方式、预算、出行节奏、常去城市），由用户**显式填写**。
4. **中间件**在每次 LLM 调用前加载历史与画像，注入 system prompt。

## 2. 现状（背景）

- 后端：FastAPI + DeepSeek（OpenAI 兼容），**无状态**。
- LLM 调用共 4 处：`router.py::_call_route`、`llm.py::stream_agent_tool_loop`、`llm.py::stream_plain`、`supervisor.py::handle_compound`。
- 前端：原生 HTML/CSS/JS，用 localStorage 存会话，随机 `session_id`。
- 依赖：fastapi、uvicorn、openai、python-dotenv。
- 无用户身份；`router.py` 用内存 dict `SESSION_ACTIVE` 记 handoff 状态。

## 3. 已确认选型

| 维度 | 决策 |
|---|---|
| 身份 | 多用户 + 登录认证 |
| 认证 | 用户名密码 + JWT（bcrypt 哈希） |
| 持久化 | LangGraph checkpointer（`langgraph-checkpoint-postgres`），**全面迁移编排到 LangGraph StateGraph** |
| 画像存储 | ChromaDB，用户显式填写 |
| 历史注入范围 | 当前会话最近 N 条 + 画像块（默认，不做跨会话滚动摘要） |
| 流式 | 保留原始 OpenAI 流式 + `reasoning_content` 处理；token 经线程安全队列侧通道输出 |
| Chroma 部署 | 默认嵌入式 `PersistentClient`，可切远程 server |

## 4. 架构

```
前端(原生JS) ──JWT──▶ FastAPI ──▶ LangGraph StateGraph ──▶ DeepSeek
                              │
                              ├─▶ PostgreSQL (users / conversations + checkpoints)
                              └─▶ ChromaDB (user_profiles)
```

## 5. 数据模型

### PostgreSQL（app 自建表）

- `users(id BIGSERIAL PK, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, is_admin BOOL NOT NULL DEFAULT false, created_at TIMESTAMPTZ DEFAULT now())`
- `conversations(thread_id TEXT PK, user_id BIGINT REFERENCES users(id), title TEXT, created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ)`
  - 会话索引表，供侧栏列表使用（checkpointer 本身不提供「按用户列会话」）。

### LangGraph checkpointer（由 `langgraph-checkpoint-postgres` 自动建表）

- `checkpoints` / `checkpoint_blobs` / `checkpoint_writes`，按 `thread_id` 存状态快照。
- 每个会话 = 一个 `thread_id`；每个节点执行后写一次 checkpoint（含 `messages`、`scenarios`、`sub_results`、`final_text` 等），实现「对话 + 执行状态」持久化与可恢复。

### ChromaDB

- collection `user_profiles`：每个用户一条 doc，`id = user_id`；`document` = 画像文本；`metadata = {user_id, travel_style, budget, pace, cities, updated_at}`（`cities` 存逗号分隔字符串，Chroma metadata 只支持标量）。

## 6. LangGraph 图结构

State（`TypedDict`）：`thread_id, user_id, messages, profile, history_ctx, scenarios, compound, handoff, sub_results, final_text`

节点：
1. `load_memory` — 读 Chroma 画像 + checkpointer 历史 → 写入 `profile` / `history_ctx`
2. `route` — 意图路由（沿用现有 router 逻辑，LLM）
3. `single_agent` — 单场景工具循环，流式输出（LLM）
4. `sub_agents` — 复合问题并行派发子 agent（沿用现有 supervisor fan-out）
5. `synthesize` — supervisor 汇总（LLM）
6. `answer_plain` — 无场景命中的普通回答（LLM）

边（条件路由）：`route` → `single_agent` / `sub_agents` / `answer_plain`；`sub_agents` → `synthesize`

所有 LLM 调用节点都先经中间件注入画像 + 历史。

## 7. 认证

- `POST /api/auth/register {username, password}`：bcrypt 哈希后建用户。
- `POST /api/auth/login {username, password}`：校验 → 签发 JWT（`sub=user_id`、`exp`，默认 7 天，可配）。
- `get_current_user` 依赖解析 Bearer token；除 register/login 外所有接口均需鉴权。
- `users.is_admin` 预留管理员角色。

## 8. 画像 + 中间件注入

- 画像显式填写：`GET /api/profile`、`PUT /api/profile`，upsert 进 Chroma。
- 中间件 `PromptAugmenter`：每次 LLM 调用前把「画像块 + 历史块」注入 system prompt。历史块取当前会话最近 N 条（默认 N=8，可配）。
- 画像/历史在每个请求开头（`load_memory` 节点）加载一次，经 contextvar 复用，避免重复查库。

## 9. API 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/auth/register` | 注册 |
| POST | `/api/auth/login` | 登录，返回 `{token}` |
| GET/PUT | `/api/profile` | 读/写画像 |
| GET | `/api/conversations` | 当前用户会话列表 |
| POST | `/api/conversations` | 新建会话 |
| DELETE | `/api/conversations/{thread_id}` | 删除会话 |
| POST | `/api/chat` | `{thread_id, text}` → SSE |

聊天 SSE 事件类型保持不变：`route / handoff / agent / supervisor / tool / text / error / done`。

## 10. 流式输出

- 保留现有原始 OpenAI 流式 + `reasoning_content` 处理（DeepSeek 多轮工具调用 400 的坑），**不引入** LangChain LLM 包装器。
- 节点内跑 LLM 流式，token 经线程安全队列（`queue.Queue`）推给 HTTP 层 generator → SSE。
- checkpoint 在节点边界写，token 流不影响 checkpoint 语义。

## 11. 前端改造（纳入范围）

1. 登录 / 注册界面。
2. 画像设置界面（旅行方式、预算、节奏、常去城市）。
3. 会话列表从 localStorage 迁到服务端（`/api/conversations`），聊天只传 `thread_id + text`。
4. 携带 JWT（存 localStorage，请求头 `Authorization: Bearer`）。

## 12. 部署

- `docker-compose.yml`：`postgres:16`；Chroma 默认嵌入式 `PersistentClient`（可切远程 server）。
- `.env`：`DATABASE_URL`、`JWT_SECRET`、`ADMIN_USERNAME`、`ADMIN_PASSWORD`、`CHROMA_*`。

## 13. 管理员账号

- 启动时若不存在 `is_admin=true` 的用户，则自动创建：`username=admin`，密码取 `ADMIN_PASSWORD`（默认 `admin123456`），`is_admin=true`。
- 管理员专属端点暂不在范围（`is_admin` 字段已记录，便于后续扩展用户管理等）。

## 14. 错误处理与测试

- 认证失败 / 令牌过期 → 401；无画像时注入空块，不报错。
- 单元测试：认证、JWT、画像 upsert/读、注入后的 system prompt、图路由分支（单场景 / 复合 / 无命中）。
- 集成测试：docker-compose 起 Postgres + Chroma，跑 register → login → 聊天 → 校验 checkpoint 与画像。

## 15. 迁移顺序

1. 依赖 + docker-compose + 配置
2. 认证模块（users 表 + register/login + JWT + 管理员种入）
3. Chroma 画像 + API + 前端设置页
4. LangGraph 图 + checkpointer + 中间件注入
5. 会话 API + 前端改造（登录/会话/设置）
6. 测试
