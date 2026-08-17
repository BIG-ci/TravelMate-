"""RAG 偏好抽取的 pydantic 模型与工具 schema。

pydantic 是唯一权威 schema 来源：既用于校验 LLM 返回的固定结构，
也据此定义给 LLM 的 tool schema（展开成无 $defs 的扁平 JSON，兼容 DeepSeek）。
"""

from typing import List, Literal

from pydantic import BaseModel, Field

# 允许写入的偏好类别（只这四类，其余一律丢弃）
CATEGORIES = ("预算", "节奏", "兴趣", "美食")


class Preference(BaseModel):
    """单条用户偏好。"""

    category: Literal["预算", "节奏", "兴趣", "美食"] = Field(description="偏好类别，只能是预算/节奏/兴趣/美食")
    value: str = Field(description="偏好内容，3-30 字，简洁概括")
    confidence: float = Field(ge=0.0, le=1.0, description="置信度 0-1")
    source: str = Field(description="用户原话摘录，必须包含「我」字")


class PreferenceExtraction(BaseModel):
    """一次抽取的结果，preferences 为空表示没有可写入的偏好。"""

    preferences: List[Preference] = Field(default_factory=list, description="抽取到的偏好列表")


# 与 pydantic 模型一致的扁平 tool schema（DeepSeek 不支持 $defs，故手写展开）
PREFERENCE_TOOL = {
    "type": "function",
    "function": {
        "name": "extract_preferences",
        "description": "从用户消息中抽取对后续旅行规划有影响的个人偏好（预算/节奏/兴趣/美食），没有则返回空数组",
        "parameters": {
            "type": "object",
            "properties": {
                "preferences": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "category": {"type": "string", "enum": list(CATEGORIES)},
                            "value": {"type": "string"},
                            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                            "source": {"type": "string"},
                        },
                        "required": ["category", "value", "confidence", "source"],
                    },
                },
            },
            "required": ["preferences"],
        },
    },
}
