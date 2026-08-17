"""FastAPI 后端：静态托管 + /api/chat SSE 接口 + 单/复合分发。"""

import json
import pathlib
from typing import List

from fastapi import FastAPI
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.agents import SCENARIOS, tool_schema_for
from backend.config import API_KEY, SUPABASE_ANON_KEY, SUPABASE_URL
from backend.llm import friendly_error, stream_agent_tool_loop, stream_plain
from backend.planner import PLANS, stream_plan_gather, stream_plan_start, stream_plan_turn
from backend.rag import get_user_memory_context, start_background_extract
from backend.router import parse_plan_intent, route_intent
from backend.supervisor import handle_compound
from backend.tracing import trace

BASE_DIR = pathlib.Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"

app = FastAPI(title="AI 旅行规划助手")
app.mount("/frontend", StaticFiles(directory=str(FRONTEND_DIR)), name="frontend")


@app.middleware("http")
async def no_cache_frontend(request, call_next):
    """开发期：静态资源与页面不发强缓存，普通刷新即可拿到最新改动。"""
    response = await call_next(request)
    if request.url.path.startswith("/frontend/") or request.url.path in ("/", "/auth/reset"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/")
def index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/auth/reset")
def auth_reset():
    """密码重置回跳页：渲染 SPA，前端据 URL hash 里的 type=recovery 显示设置新密码表单。"""
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/api/supabase-config")
def supabase_config():
    """把 Supabase 连接信息下发给前端（anon key 为公开值，可安全暴露）。"""
    return {"url": SUPABASE_URL, "anonKey": SUPABASE_ANON_KEY}


class ChatRequest(BaseModel):
    messages: List[dict]
    session_id: str = "default"
    user_id: str = ""


def sse(obj: dict) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


@trace(name="chat")
def stream_chat(messages, session_id, user_id=""):
    if not API_KEY:
        yield sse({"type": "error", "message": "请先设置环境变量 DEEPSEEK_API_KEY 后重启服务。"})
        yield sse({"type": "done"})
        return

    # RAG 偏好记忆：后台抽取最新用户消息写入 ChromaDB；召回 top-k 注入 system prompt
    latest_text = next((m.get("content") or "" for m in reversed(messages) if m.get("role") == "user"), "")
    start_background_extract(user_id, latest_text)
    memory = get_user_memory_context(user_id, latest_text)

    try:
        # 已有行程规划状态：按 Plan-and-Execute 状态机推进
        plan = PLANS.get(session_id)
        if plan and (plan.finished or plan.index >= len(plan.tasks)):
            # 已完成/异常残留的状态：清理后按新请求处理
            del PLANS[session_id]
            plan = None
        if plan:
            if plan.gathering:
                yield sse({"type": "route", "scenarios": ["plan_itinerary"]})
                for ev in stream_plan_gather(plan, messages, memory):
                    yield sse(ev)
                yield sse({"type": "done"})
                return

            current_label = SCENARIOS[plan.tasks[plan.index]]["label"]
            action = parse_plan_intent(messages, current_label, plan.destination)
            if action == "abandon":
                # 用户脱离当前逐项规划、提出全新需求：清空状态，走正常路由
                del PLANS[session_id]
            else:
                yield sse({"type": "route", "scenarios": ["plan_itinerary"]})
                for ev in stream_plan_turn(plan, action, messages, memory):
                    yield sse(ev)
                if plan.finished:
                    del PLANS[session_id]
                yield sse({"type": "done"})
                return

        route = route_intent(messages)
        scenarios = route["scenarios"]
        compound = route["compound"] or len(scenarios) > 1

        yield sse({"type": "route", "scenarios": scenarios})

        if not compound and len(scenarios) == 1 and scenarios[0] == "plan_itinerary":
            # 新行程规划：进入 Plan-and-Execute 状态机（一问一答）
            for ev in stream_plan_start(messages, session_id, memory):
                yield sse(ev)
        elif not compound and len(scenarios) == 1:
            # 单场景：直接跑该场景 agent 的工具循环（流式）
            sc = scenarios[0]
            agent = SCENARIOS[sc]
            sys_prompt = (memory + "\n\n" + agent["system_prompt"]) if memory else agent["system_prompt"]
            for ev in stream_agent_tool_loop(sys_prompt, tool_schema_for(sc), messages):
                yield sse(ev)
        elif scenarios:
            # 复合：supervisor + subagents
            for ev in handle_compound(scenarios, messages, memory):
                yield sse(ev)
        else:
            # 无命中场景：普通回答
            plain_sys = "你是友好的旅行规划助手，回答用户的旅行相关问题。"
            if memory:
                plain_sys = memory + "\n\n" + plain_sys
            for ev in stream_plain(plain_sys, messages):
                yield sse(ev)

        yield sse({"type": "done"})
    except Exception as exc:  # noqa: BLE001 —— 兜底，避免流中断
        yield sse({"type": "error", "message": friendly_error(exc)})
        yield sse({"type": "done"})


@app.post("/api/chat")
def chat(req: ChatRequest):
    return StreamingResponse(stream_chat(req.messages, req.session_id, req.user_id), media_type="text/event-stream")
