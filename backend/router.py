"""意图路由与逐项规划意图解析。

- route_intent：判断新需求属于哪个/哪些场景（非行程规划请求用）。
- parse_plan_intent：在「逐项确认」的行程规划（Plan-and-Execute）中，解析用户每轮的
  接受 / 追问 / 修改 / 放弃 意图，驱动状态机推进或停留。
"""

import json
import re

from backend.agents import SCENARIOS
from backend.config import MODEL, client

SCENARIO_KEYS = list(SCENARIOS.keys())

ROUTE_TOOL = {
    "type": "function",
    "function": {
        "name": "route_intent",
        "description": "判断用户当前需求属于哪个旅行场景（可多个，表示复合问题）",
        "parameters": {
            "type": "object",
            "properties": {
                "scenarios": {
                    "type": "array",
                    "items": {"type": "string", "enum": SCENARIO_KEYS},
                    "description": "命中的场景，1 个为单场景，多个为复合",
                },
                "compound": {
                    "type": "boolean",
                    "description": "是否为需要同时处理多个场景的复合问题",
                },
            },
            "required": ["scenarios", "compound"],
        },
    },
}

# 关键词兜底（LLM 路由失败时）
KEYWORDS = {
    "plan_itinerary": ["行程", "规划", "攻略", "几天", "安排", "游玩路线"],
    "recommend_food": ["美食", "吃", "餐厅", "小吃", "口味", "菜", "火锅"],
    "recommend_attractions": ["景点", "玩", "游玩", "观光", "名胜", "打卡", "风景"],
    "arrange_accommodation": ["住宿", "酒店", "住", "民宿", "订房", "宾馆"],
    "plan_transport": ["交通", "怎么去", "高铁", "飞机", "火车", "自驾", "坐", "机场"],
}

# 逐项规划意图解析 tool
PLAN_INTENT_TOOL = {
    "type": "function",
    "function": {
        "name": "parse_plan_intent",
        "description": "解析用户对当前行程规划环节的意图",
        "parameters": {
            "type": "object",
            "properties": {
                "intent": {
                    "type": "string",
                    "enum": ["accept", "followup", "modify", "abandon", "skip"],
                    "description": (
                        "accept=认可当前环节/要求继续下一步；"
                        "followup=对当前环节的内容追问；"
                        "modify=要求修改当前环节的条件；"
                        "abandon=提出与当前逐项规划无关的全新需求；"
                        "skip=要求跳过当前环节、直接进入下一步"
                    ),
                },
            },
            "required": ["intent"],
        },
    },
}

# 意图关键词兜底
_ACCEPT_WORDS = ["可以", "行", "好", "继续", "下一", "ok", "嗯", "对", "是的", "同意", "接着", "没问题", "就这样", "收到", "搞定"]
_FOLLOWUP_WORDS = ["吗", "呢", "？", "?", "多少", "几点", "为什么", "哪", "远不", "近不", "方便", "附近", "有没有"]
_MODIFY_WORDS = ["换", "改", "调整", "便宜", "贵", "不要", "重新", "另外", "别的", "其他", "预算", "价格", "离", "想住", "想要"]
_SKIP_WORDS = ["下一步", "跳过", "不用了", "略过", "算了", "不需要"]


def _latest_user(messages):
    for m in reversed(messages):
        if m.get("role") == "user":
            return m.get("content") or ""
    return ""


def _keyword_fallback(text: str):
    hits = [k for k, kws in KEYWORDS.items() if any(w in text for w in kws)]
    return hits or ["plan_itinerary"]


def _parse_json_tolerant(content: str):
    if not content:
        return None
    try:
        return json.loads(content)
    except Exception:
        pass
    m = re.search(r"\{.*\}", content, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return None


def _call_route(messages):
    """优先用强制 tool_choice 结构化路由；失败则退化为纯 JSON 输出解析。"""
    sys = (
        "你是意图路由器。阅读对话与用户最新一条消息，判断其需求属于哪些旅行场景。"
        "场景共五种：行程规划(plan_itinerary)、美食推荐(recommend_food)、"
        "景点推荐(recommend_attractions)、住房安排(arrange_accommodation)、"
        "交通路线(plan_transport)。必须调用 route_intent 工具。"
    )
    msgs = [{"role": "system", "content": sys}] + [dict(m) for m in messages[-6:]]

    # 路径一：强制调用 route_intent（关思考以避免与强制 tool_choice 冲突）
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=msgs,
            tools=[ROUTE_TOOL],
            tool_choice={"type": "function", "function": {"name": "route_intent"}},
            extra_body={"thinking": {"type": "disabled"}},
            max_tokens=512,
            temperature=0,
        )
        msg = resp.choices[0].message
        if msg.tool_calls:
            return json.loads(msg.tool_calls[0].function.arguments)
    except Exception:
        pass

    # 路径二：无工具，要求只输出 JSON，容错解析
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=msgs + [{"role": "user", "content": '请只输出一个 JSON 对象，形如 {"scenarios": ["..."], "compound": true}。'}],
            max_tokens=512,
            temperature=0,
        )
        parsed = _parse_json_tolerant(resp.choices[0].message.content)
        if parsed and isinstance(parsed.get("scenarios"), list):
            return parsed
    except Exception:
        pass

    return None


def route_intent(messages):
    """返回 {scenarios, compound}（新需求路由，不含 handoff）。"""
    latest = _latest_user(messages)

    result = _call_route(messages)
    scenarios, compound = [], False
    if result and isinstance(result.get("scenarios"), list):
        scenarios = [s for s in result["scenarios"] if s in SCENARIO_KEYS]
        compound = bool(result.get("compound"))
    if not scenarios:
        scenarios = _keyword_fallback(latest)[:1]
        compound = False
    if len(scenarios) > 1:
        compound = True

    return {"scenarios": scenarios, "compound": compound}


def _keyword_plan_intent(text: str):
    """LLM 意图解析失败时的关键词兜底。"""
    t = (text or "").strip().lower()
    if not t:
        return "accept"
    if any(w in t for w in _FOLLOWUP_WORDS):
        return "followup"
    if any(w in t for w in _MODIFY_WORDS):
        return "modify"
    if any(w in t for w in _SKIP_WORDS):
        return "skip"
    if any(w in t for w in _ACCEPT_WORDS):
        return "accept"
    # 默认：短消息视为接受（「可以/继续」类），较长消息视为脱离规划的新需求
    return "accept" if len(t) <= 8 else "abandon"


def parse_plan_intent(messages, current_label="", destination=""):
    """解析用户在「逐项确认」行程规划中的意图：accept / followup / modify / abandon。"""
    latest = _latest_user(messages)
    ctx = "当前环节：" + (current_label or "行程规划")
    if destination:
        ctx = f"当前正在逐项规划「{destination}」行程，" + ctx

    sys = (
        "你是行程规划对话的意图解析器。用户与助手正在「逐项确认」行程"
        "（住宿→交通→景点→美食→汇总）。" + ctx + "。"
        "阅读用户最新一条消息，判断其意图："
        "accept（认可/同意当前环节或要求继续下一步，如「可以」「行」「继续」「好的」「OK」）；"
        "followup（对当前环节的内容提出追问，如「这家酒店离地铁近吗」）；"
        "modify（要求修改当前环节的条件，如「换一家便宜的」「改成3天」「预算2000」）；"
        "abandon（提出一个与当前逐项规划无关的全新需求，如「帮我规划上海3天行程」「推荐杭州的酒店」）；"
        "skip（要求跳过当前环节、直接进入下一步，如「下一步」「跳过」「不用了」）。"
        "必须调用 parse_plan_intent 工具。"
    )
    msgs = [{"role": "system", "content": sys}] + [dict(m) for m in messages[-8:]]

    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=msgs,
            tools=[PLAN_INTENT_TOOL],
            tool_choice={"type": "function", "function": {"name": "parse_plan_intent"}},
            extra_body={"thinking": {"type": "disabled"}},
            max_tokens=128,
            temperature=0,
        )
        msg = resp.choices[0].message
        if msg.tool_calls:
            intent = json.loads(msg.tool_calls[0].function.arguments).get("intent")
            if intent in ("accept", "followup", "modify", "abandon", "skip"):
                return intent
    except Exception:
        pass

    return _keyword_plan_intent(latest)
