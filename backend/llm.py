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


def iter_stream_retry(messages, tools=None, retries=2, thinking_text="进入深度思考中🤔"):
    """带重试的流式补全生成器，产出事件 dict。

    事件类型：
    - {"type": "chunk", "chunk": <chunk>}：原始 completion chunk
    - {"type": "thinking", "text": "…"}：读取响应体中途被远端断开，正在整段重试

    边收边吐实现真正的流式输出；中途断连则发 thinking 事件并整段重试。
    重试会从头重发，调用方需在收到 thinking 时清空已累积内容以避免重复。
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
            for chunk in stream:  # 边收边吐，实现真正的流式；中途异常则整段重试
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


def stream_agent_tool_loop(system_prompt, tools, messages):
    """流式跑单个 agent 的工具循环，产出事件 dict：{"type":"text"|"tool"}。

    关键：回填 assistant 消息时保留 reasoning_content（DeepSeek 思考模式要求，
    否则多轮工具调用会 400）。
    """
    local = [dict(m) for m in messages]

    while True:
        content_parts = []
        reasoning_parts = []
        tool_calls = {}  # index -> {id, name, arguments}

        for ev in iter_stream_retry([{"role": "system", "content": system_prompt}] + local, tools):
            if ev["type"] == "thinking":
                # 整段重试会从头重发：清空本轮累积，避免与重试内容重复
                content_parts = []
                reasoning_parts = []
                tool_calls = {}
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
                "content": json.dumps(result, ensure_ascii=False),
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
