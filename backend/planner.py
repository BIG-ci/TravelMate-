"""Plan-and-Execute 行程编排状态机。

替代原「管家一次性输出」与 handoff 的交互模式。用户提出「规划 N 天行程」后：
1. Plan：提取目的地与天数，生成任务队列（住宿→交通→景点→美食）。
2. Execute：按队列逐项执行对应场景 agent；每轮用户消息经 Router 解析为
   接受 / 追问 / 修改 / 放弃，据此推进下一项或停留当前环节。
3. 全部环节完成后，汇总输出完整行程。
"""

import json

from backend.agents import SCENARIOS, tool_schema_for
from backend.config import MODEL, client
from backend.llm import iter_stream_retry, stream_agent_tool_loop

# 任务队列：按顺序推进的环节（场景 key + 中文名）
PLAN_TASK_ORDER = [
    ("arrange_accommodation", "住宿"),
    ("plan_transport", "交通"),
    ("recommend_attractions", "景点"),
    ("recommend_food", "美食"),
]

# 提取行程信息（目的地/天数）用的 tool schema
TRIP_INFO_TOOL = {
    "type": "function",
    "function": {
        "name": "extract_trip_info",
        "description": "从用户消息中提取行程目的地与游玩天数",
        "parameters": {
            "type": "object",
            "properties": {
                "destination": {"type": "string", "description": "目的地城市/地区，未提及则为空字符串"},
                "days": {"type": "integer", "description": "游玩天数，未提及则为 0"},
            },
            "required": ["destination", "days"],
        },
    },
}

SYNTHESIS_SYSTEM = (
    "你是旅行规划主管。下面给出了行程规划各环节（住宿、交通、景点、美食）已确认的结果，"
    "请把它们整合成一篇结构清晰、连贯、无遗漏的完整行程方案，按天组织，可用小标题分节、"
    "emoji 点缀，语气友好。"
)


class PlanState:
    def __init__(self, destination="", days=0, memory=""):
        self.destination = destination
        self.days = days
        self.memory = memory   # RAG 召回的用户偏好片段（可为空）
        self.tasks = [k for k, _ in PLAN_TASK_ORDER]
        self.index = 0
        self.attraction_day = 0    # 景点环节按天推进的当前天（0 起）
        self.attraction_parts = []  # 景点按天累积的正文（一天一条）
        self.results = {}          # scenario -> 该环节的最终正文
        self.gathering = not destination or not days
        self.finished = False      # 全部环节已汇总完成


PLANS = {}   # session_id -> PlanState


def _extract_trip_info(messages):
    """从对话提取目的地与天数。失败返回 ("", 0)。"""
    sys = "你是行程信息提取器。从用户消息中提取目的地城市与游玩天数，必须调用 extract_trip_info 工具。"
    msgs = [{"role": "system", "content": sys}] + [dict(m) for m in messages[-8:]]
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=msgs,
            tools=[TRIP_INFO_TOOL],
            tool_choice={"type": "function", "function": {"name": "extract_trip_info"}},
            extra_body={"thinking": {"type": "disabled"}},
            max_tokens=256,
            temperature=0,
        )
        msg = resp.choices[0].message
        if msg.tool_calls:
            args = json.loads(msg.tool_calls[0].function.arguments)
            return (args.get("destination") or "").strip(), int(args.get("days") or 0)
    except Exception:
        pass
    return "", 0


def _latest_user(messages):
    for m in reversed(messages):
        if m.get("role") == "user":
            return (m.get("content") or "").strip()
    return ""


def _compact_context(plan, messages):
    """精简上下文：只注入前序环节摘要 + 当前用户意图，不注入完整对话历史。"""
    parts = []
    if plan.results:
        prior = "\n".join(
            f"【{SCENARIOS[sc]['label']}】{txt[:200]}"
            for sc, txt in plan.results.items()
        )
        parts.append(f"前序环节已确认（摘要）：\n{prior}")
    parts.append(f"用户本轮：{_latest_user(messages)}")
    return "\n".join(parts)


def _task_system_prompt(scenario, plan):
    """为某环节构造带「当前第几步」上下文的 system prompt。"""
    base = SCENARIOS[scenario]["system_prompt"]
    if plan.memory:
        base = plan.memory + "\n\n" + base
    step = plan.index + 1
    total = len(plan.tasks)
    label = SCENARIOS[scenario]["label"]
    directive = (
        f"\n\n你当前正作为「行程规划」的第 {step}/{total} 步执行：{label}"
        f"（目的地：{plan.destination}，共 {plan.days} 天）。"
        f"只完成本步并给出结果，不要提前展开后续环节；"
        f"结尾用一句简短的话让用户确认或提出调整。"
    )
    if scenario == "recommend_attractions" and plan.days > 1:
        day = plan.attraction_day + 1
        directive += (
            f" 本轮只安排「第 {day} 天」的景点（按一天可游玩的合理数量，约 2-4 个），"
            f"不要一次性把全部景点排完，也不要与前几天的景点重复；等用户确认后再继续下一天。"
        )
    return base + directive


def _run_task(plan, messages):
    """执行当前环节，产出事件 dict。"""
    scenario = plan.tasks[plan.index]
    step = plan.index + 1
    total = len(plan.tasks)
    label = SCENARIOS[scenario]["label"]
    if scenario == "recommend_attractions" and plan.days > 1:
        label = f"{label} · 第{plan.attraction_day + 1}天"

    yield {"type": "plan_step", "step": step, "total": total, "label": label, "task": scenario}

    parts = []
    compact = [{"role": "user", "content": _compact_context(plan, messages)}]
    for ev in stream_agent_tool_loop(_task_system_prompt(scenario, plan), tool_schema_for(scenario), compact):
        if ev["type"] == "text":
            parts.append(ev["text"])
        yield ev

    text = "".join(parts)
    if scenario == "recommend_attractions" and plan.days > 1:
        n = plan.attraction_day
        if n < len(plan.attraction_parts):
            plan.attraction_parts[n] = text          # 同一天重跑（修改/追问）：覆盖
        else:
            plan.attraction_parts.append(text)        # 推进到新的一天：追加
        plan.results[scenario] = "\n\n".join(plan.attraction_parts)
    else:
        plan.results[scenario] = text


def _synthesize(plan, messages):
    """所有环节完成后，汇总成完整行程。"""
    yield {"type": "plan_done"}

    parts = "\n\n".join(f"【{SCENARIOS[sc]['label']}】\n{txt}" for sc, txt in plan.results.items())
    synth_messages = [{
        "role": "user",
        "content": (
            f"目的地：{plan.destination}（{plan.days} 天）。\n\n"
            f"各环节已确认结果：\n{parts}\n\n请汇总成一篇完整行程。"
        ),
    }]
    synth_sys = (plan.memory + "\n\n" + SYNTHESIS_SYSTEM) if plan.memory else SYNTHESIS_SYSTEM
    for ev in iter_stream_retry([{"role": "system", "content": synth_sys}] + synth_messages):
        if ev["type"] == "thinking":
            yield ev
            continue
        chunk = ev["chunk"]
        if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
            yield {"type": "text", "text": chunk.choices[0].delta.content}


def _advance(plan, messages):
    """进入下一项；景点按天推进；全部完成则汇总。"""
    cur = plan.tasks[plan.index]
    if cur == "recommend_attractions" and plan.days > 1 and plan.attraction_day < plan.days - 1:
        # 景点环节：一天一天安排，未到最后一天则继续下一天
        plan.attraction_day += 1
        yield from _run_task(plan, messages)
        return
    plan.attraction_day = 0
    plan.index += 1
    if plan.index >= len(plan.tasks):
        plan.finished = True
        yield from _synthesize(plan, messages)
    else:
        yield from _run_task(plan, messages)


def _refresh_plan_info(plan, messages):
    """modify 时重新提取目的地/天数并更新；目的地变化则清空结果、从头开始。"""
    destination, days = _extract_trip_info(messages)
    if destination and destination != plan.destination:
        plan.destination = destination
        plan.results = {}
        plan.index = 0
        plan.attraction_day = 0
        plan.attraction_parts = []
        plan.finished = False
    if days:
        plan.days = days


def stream_plan_start(messages, session_id, memory=""):
    """新行程规划请求：提取信息并启动第一个环节（或追问缺失信息）。"""
    destination, days = _extract_trip_info(messages)
    plan = PlanState(destination, days, memory)
    PLANS[session_id] = plan

    if plan.gathering:
        yield {"type": "text", "text": _missing_prompt(plan)}
        return

    yield {"type": "plan_start", "destination": destination, "days": days, "total": len(plan.tasks)}
    yield from _run_task(plan, messages)


def stream_plan_gather(plan, messages, memory=""):
    """gathering 状态：继续补全目的地/天数。"""
    if memory:
        plan.memory = memory
    destination, days = _extract_trip_info(messages)
    if destination:
        plan.destination = destination
    if days:
        plan.days = days

    if plan.destination and plan.days:
        plan.gathering = False
        yield {"type": "plan_start", "destination": plan.destination, "days": plan.days, "total": len(plan.tasks)}
        yield from _run_task(plan, messages)
    else:
        yield {"type": "text", "text": _missing_prompt(plan)}


def stream_plan_turn(plan, action, messages, memory=""):
    """执行阶段：据意图推进（accept）或停留当前环节重跑（followup / modify）。"""
    if memory:
        plan.memory = memory
    if action == "modify":
        _refresh_plan_info(plan, messages)
        yield from _run_task(plan, messages)
    elif action == "followup":
        yield from _run_task(plan, messages)
    else:  # accept
        yield from _advance(plan, messages)


def _missing_prompt(plan):
    missing = []
    if not plan.destination:
        missing.append("目的地")
    if not plan.days:
        missing.append("游玩天数")
    return f"好的，我来帮你规划行程。请先告诉我{'和'.join(missing)}，例如「北京 3 天」。\n"
