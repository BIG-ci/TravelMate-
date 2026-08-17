"""复合问题 supervisor：并行跑多个子 agent，再汇总成一篇回复。"""

from concurrent.futures import ThreadPoolExecutor

from backend.agents import SCENARIOS, tool_schema_for
from backend.llm import iter_stream_retry, run_agent_to_text

SYNTHESIS_SYSTEM = (
    "你是旅行规划主管(supervisor)。下面给出了若干场景子 agent 的回复，"
    "请把它们整合成一篇结构清晰、连贯、无遗漏的最终中文回复，"
    "可用小标题分节、emoji 点缀，语气友好。"
)


def handle_compound(scenarios, messages, memory=""):
    """产出事件 dict：agent / supervisor / text。"""
    # 1. 发子 agent 启动事件
    for sc in scenarios:
        yield {"type": "agent", "name": sc}

    # 2. 并行执行各子 agent（各自完成工具调用）
    def run_one(sc):
        agent = SCENARIOS[sc]
        sys_prompt = (memory + "\n\n" + agent["system_prompt"]) if memory else agent["system_prompt"]
        text, trips = run_agent_to_text(sys_prompt, tool_schema_for(sc), messages)
        return sc, text, trips

    with ThreadPoolExecutor(max_workers=min(len(scenarios), 4)) as ex:
        results = list(ex.map(run_one, scenarios))

    # 2.5 下发子 agent 产出的结构化行程（供前端写入 trips / itinerary_items）
    for _sc, _txt, trips in results:
        for data in trips:
            yield {"type": "trip", "data": data}

    # 3. supervisor 汇总（流式）
    yield {"type": "supervisor", "count": len(results)}

    question = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
    parts = "\n\n".join(f"【{SCENARIOS[sc]['label']}】\n{txt}" for sc, txt, _trips in results)
    synth_messages = [
        {"role": "user", "content": f"用户问题：{question}\n\n各子 agent 回复：\n{parts}"},
    ]

    synth_sys = (memory + "\n\n" + SYNTHESIS_SYSTEM) if memory else SYNTHESIS_SYSTEM
    for ev in iter_stream_retry([{"role": "system", "content": synth_sys}] + synth_messages):
        if ev["type"] == "thinking":
            yield ev
            continue
        chunk = ev["chunk"]
        if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
            yield {"type": "text", "text": chunk.choices[0].delta.content}
