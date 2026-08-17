"""调用 LLM 从用户消息抽取偏好（pydantic 校验固定输出格式）。"""

from backend.config import API_KEY, MODEL, client
from backend.tracing import trace

from .prompt import EXTRACTION_SYSTEM
from .schema import PREFERENCE_TOOL, PreferenceExtraction


@trace(name="rag.extract_preferences")
def extract_preferences(text):
    """从单条用户消息抽取偏好，返回 Preference 字典列表（未过滤）。失败返回 []。"""
    if not API_KEY or not (text or "").strip():
        return []

    msgs = [
        {"role": "system", "content": EXTRACTION_SYSTEM},
        {"role": "user", "content": text},
    ]
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=msgs,
            tools=[PREFERENCE_TOOL],
            tool_choice={"type": "function", "function": {"name": "extract_preferences"}},
            extra_body={"thinking": {"type": "disabled"}},
            max_tokens=1024,
            temperature=0,
        )
        msg = resp.choices[0].message
        raw = None
        if msg.tool_calls:
            raw = msg.tool_calls[0].function.arguments
        elif msg.content:
            raw = msg.content
        if not raw:
            return []
        parsed = PreferenceExtraction.model_validate_json(raw)
        return [p.model_dump() for p in parsed.preferences]
    except Exception:
        # 抽取失败不阻断主流程：返回空，由上层静默跳过
        return []
