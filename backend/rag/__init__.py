"""RAG 偏好记忆：从用户对话抽取偏好写入 ChromaDB，并在规划时召回 top-k 注入 prompt。

对外接口：
- extract_and_store(user_id, text)：抽取 + 过滤 + 写入（含去重/冲突失效）。
- get_user_memory_context(user_id, query, k=2)：召回并格式化成注入 system prompt 的片段。
- start_background_extract(user_id, text)：后台线程抽取写入，避免拖慢流式响应。
"""

import threading

from .extract import extract_preferences
from .filter import apply_filters
from .store import add, recall

# 过短的消息（多为「可以/继续/行」等确认语）不做抽取，省一次 LLM 调用
MIN_TEXT_LEN = 3


def extract_and_store(user_id, text):
    """抽取最新用户消息中的偏好并写入库（含过滤/去重/冲突）。安全静默，失败不影响主流程。"""
    if not user_id or not (text or "").strip():
        return []
    prefs = apply_filters(extract_preferences(text))
    for p in prefs:
        try:
            add(user_id, p["category"], p["value"], p["confidence"], p["source"])
        except Exception:
            pass
    return prefs


def get_user_memory_context(user_id, query, k=2):
    """召回 top-k 偏好并格式化成注入 system prompt 的片段；无记忆返回空串。"""
    if not user_id:
        return ""
    try:
        metas = recall(user_id, query, k=k)
    except Exception:
        return ""
    if not metas:
        return ""
    lines = [f"- {m.get('category')}：{m.get('value')}" for m in metas]
    return "【用户偏好记忆（来自历史对话）】\n" + "\n".join(lines) + "\n请在规划时优先考虑上述偏好。"


def start_background_extract(user_id, text):
    """后台线程抽取并写入，避免给流式响应增加延迟。"""
    if not user_id or not (text or "").strip():
        return
    if len(text.strip()) < MIN_TEXT_LEN:
        return
    threading.Thread(target=extract_and_store, args=(user_id, text), daemon=True).start()
