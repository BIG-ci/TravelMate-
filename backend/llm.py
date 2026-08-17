"""LLM 调用与工具循环（DeepSeek / OpenAI 兼容）。"""

import json
import time

import httpx
from openai import APIConnectionError

from backend.config import MAX_TOKENS, MODEL, client
from backend.tools.travel_tools import TOOL_FUNCTIONS

# 网络/传输层可重试异常：远端断连（RemoteProtocolError）、超时、连接错误等。
# OpenAI SDK 只对「请求头」阶段做重试并包装成 APIConnectionError；
# 流式「响应体」读取阶段的异常会以原始 httpx 异常直接抛出，这里统一兜底重试。
_RETRYABLE_STREAM_ERRORS = (httpx.RequestError, APIConnectionError)

# 工具结果归一化：剥离照片/链接等大字段，截断超长列表与字符串，避免回灌 token 爆炸
_PHOTO_KEYS = {"photo", "photos", "image", "images", "icon", "logo", "cover",
               "thumbnail", "pic", "pics", "url", "link", "avatar"}
_MAX_LIST = 8
_MAX_STR = 200
_MAX_DEPTH = 5


def _is_url(s):
    return isinstance(s, str) and s.startswith(("http://", "https://", "data:"))


def _normalize_tool_result(name, result):
    """只保留关键字段：剥离照片/链接、截断超长列表与字符串、限制嵌套深度。"""

    def walk(v, depth=0):
        if depth > _MAX_DEPTH:
            return None
        if isinstance(v, str):
            return v if len(v) <= _MAX_STR else v[:_MAX_STR] + "…"
        if isinstance(v, list):
            return [x for x in (walk(item, depth + 1) for item in v[:_MAX_LIST]) if x is not None]
        if isinstance(v, dict):
            out = {}
            for k, val in v.items():
                if k in _PHOTO_KEYS or _is_url(val):
                    continue
                nv = walk(val, depth + 1)
                if nv is not None:
                    out[k] = nv
            return out
        return v

    return walk(result)


def iter_stream_retry(messages, tools=None, retries=2, thinking_text="进入深度思考中🤔"):
    """带重试的流式补全生成器，产出事件 dict。

    事件类型：
    - {"type": "chunk", "chunk": <chunk>}：原始 completion chunk
    - {"type": "thinking", "text": "…"}：读取响应体中途被远端断开，正在整段重试

    只有完整拿到一条流后才开始产出 chunk，避免半截文本 / 半截 tool_calls 上屏；
    重试期间不产出任何 chunk，故不会出现重复文字。
    """
    for attempt in range(retries + 1):
        try:
            stream = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                tools=tools,
                stream=True,
                max_tokens=MAX_TOKENS,
            )
            chunks = list(stream)  # 完整读完；中途异常会抛出、list 不会返回
            for chunk in chunks:
                yield {"type": "chunk", "chunk": chunk}
            return
        except _RETRYABLE_STREAM_ERRORS as e:  # noqa: BLE001 —— 网络抖动整段重试
            if attempt >= retries:
                raise
            yield {"type": "thinking", "text": thinking_text}
            time.sleep(0.8 * (attempt + 1))


def friendly_error(exc):
    """把底层网络/传输异常映射成对用户友好的中文提示，避免暴露原始报错（如「Connection error.」）。"""
    if isinstance(exc, _RETRYABLE_STREAM_ERRORS):
        return "😅 网络有点不稳，我重试了几次还是连不上。请稍等一下再点发送试试～"
    return str(exc)


def stream_agent_tool_loop(system_prompt, tools, messages, max_steps=6):
    """流式跑单个 agent 的工具循环，产出事件 dict：{"type":"text"|"tool"}。

    关键：回填 assistant 消息时保留 reasoning_content（DeepSeek 思考模式要求，
    否则多轮工具调用会 400）。max_steps 限制工具循环最大轮数，避免无限增长。
    """
    local = [dict(m) for m in messages]
    steps = 0

    while steps < max_steps:
        steps += 1
        content_parts = []
        reasoning_parts = []
        tool_calls = {}  # index -> {id, name, arguments}

        for ev in iter_stream_retry([{"role": "system", "content": system_prompt}] + local, tools):
            if ev["type"] == "thinking":
                yield ev
                continue
            chunk = ev["chunk"]
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta is None:
                continue
            if delta.content:
                content_parts.append(delta.content)
                yield {"type": "text", "text": delta.content}
            rc = getattr(delta, "reasoning_content", None)
            if rc:
                reasoning_parts.append(rc)
            if delta.tool_calls:
                for tc in delta.tool_calls:
                    entry = tool_calls.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
                    if tc.id:
                        entry["id"] = tc.id
                    if tc.function:
                        if tc.function.name:
                            entry["name"] = tc.function.name
                        if tc.function.arguments:
                            entry["arguments"] += tc.function.arguments

        assistant_msg = {"role": "assistant", "content": "".join(content_parts) or None}
        if reasoning_parts:
            assistant_msg["reasoning_content"] = "".join(reasoning_parts)
        if tool_calls:
            assistant_msg["tool_calls"] = [
                {
                    "id": e["id"],
                    "type": "function",
                    "function": {"name": e["name"], "arguments": e["arguments"]},
                }
                for e in tool_calls.values()
            ]
        local.append(assistant_msg)

        if not tool_calls:
            break

        tool_msgs = []
        for e in tool_calls.values():
            name = e["name"]
            yield {"type": "tool", "name": name}
            func = TOOL_FUNCTIONS.get(name)
            try:
                args = json.loads(e["arguments"]) if e["arguments"].strip() else {}
                result = func(**args) if func else {"error": f"未知工具 {name}"}
            except Exception as exc:  # noqa: BLE001 —— 工具异常回传给模型自行处理
                result = {"error": str(exc)}
            # 结构化行程：额外下发 trip 事件，供前端写入 trips / itinerary_items
            if name == "plan_itinerary" and isinstance(result, dict) and result.get("itinerary"):
                yield {"type": "trip", "data": result}
            tool_msgs.append({
                "role": "tool",
                "tool_call_id": e["id"],
                "content": json.dumps(_normalize_tool_result(name, result), ensure_ascii=False),
            })
        local.extend(tool_msgs)


def run_agent_to_text(system_prompt, tools, messages):
    """非流式收集：跑完工具循环，返回 (最终正文, 结构化行程列表)（供 supervisor 子 agent 使用）。"""
    parts = []
    trips = []
    for ev in stream_agent_tool_loop(system_prompt, tools, messages):
        if ev["type"] == "text":
            parts.append(ev["text"])
        elif ev["type"] == "trip":
            trips.append(ev["data"])
    return "".join(parts), trips


def stream_plain(system_prompt, messages):
    """无工具的纯流式补全，产出 text 事件。"""
    for ev in iter_stream_retry([{"role": "system", "content": system_prompt}] + [dict(m) for m in messages]):
        if ev["type"] == "thinking":
            yield ev
            continue
        chunk = ev["chunk"]
        if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
            yield {"type": "text", "text": chunk.choices[0].delta.content}
