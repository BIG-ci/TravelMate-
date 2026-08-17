"""写入库前的纯函数过滤规则（无副作用，便于 pytest 单独校验与校准）。"""

from .schema import CATEGORIES

MIN_CONFIDENCE = 0.7
VALUE_MIN = 3
VALUE_MAX = 30

# 单值类别：同类别出现新值视为冲突，旧记忆标记失效；其余为多值类别（累积，只去重）
SINGLE_SLOT = {"预算", "节奏"}


def normalize_value(value):
    """归一化 value：去首尾空白、压缩内部连续空白。"""
    return " ".join((value or "").split())


def validate(pref):
    """校验单条偏好，返回 (是否通过, 未通过原因)。

    规则：类别合法；置信度 >= 0.7；source 含「我」；value 长度 3-30。
    """
    if not isinstance(pref, dict):
        return False, "非对象"
    category = pref.get("category")
    if category not in CATEGORIES:
        return False, "类别不合法"
    try:
        confidence = float(pref.get("confidence"))
    except (TypeError, ValueError):
        return False, "置信度非数值"
    if confidence < MIN_CONFIDENCE:
        return False, "置信度过低"
    if "我" not in (pref.get("source") or ""):
        return False, "来源不含「我」"
    value = normalize_value(pref.get("value"))
    if not (VALUE_MIN <= len(value) <= VALUE_MAX):
        return False, "value 长度不在 3-30"
    return True, ""


def apply_filters(prefs):
    """对一批抽取结果做过滤 + 批内去重，返回通过且已规范化的偏好列表。"""
    out = []
    seen = set()
    for p in prefs or []:
        ok, _reason = validate(p)
        if not ok:
            continue
        value = normalize_value(p["value"])
        key = (p["category"], value)
        if key in seen:
            continue  # 批内同一爱好去重
        seen.add(key)
        out.append({
            "category": p["category"],
            "value": value,
            "confidence": float(p["confidence"]),
            "source": (p.get("source") or "").strip(),
        })
    return out
