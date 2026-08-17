"""LangSmith 追踪接入（可选）。

未配置 LANGSMITH_API_KEY / LANGSMITH_TRACING 时零开销、行为完全透明；
配置后所有 LLM 调用与工具调用自动上报 trace，可在 LangSmith 控制台查看完整链路。
"""

import os
import warnings

from dotenv import load_dotenv

load_dotenv()

LANGSMITH_TRACING = (os.environ.get("LANGSMITH_TRACING") or "").strip().lower() in ("1", "true", "yes", "on")
LANGSMITH_API_KEY = (os.environ.get("LANGSMITH_API_KEY") or "").strip()
LANGSMITH_PROJECT = (os.environ.get("LANGSMITH_PROJECT") or "travel-assistant").strip()

_traceable = None


def _get_traceable():
    global _traceable
    if _traceable is None:
        try:
            from langsmith import traceable
            _traceable = traceable
        except Exception:  # langsmith 未安装
            _traceable = False
    return _traceable or None


def trace(name=None, run_type=None):
    """返回 @traceable 装饰器；langsmith 不可用时原样透传。"""
    fn = _get_traceable()
    if fn is None:
        return lambda f: f
    kwargs = {}
    if name:
        kwargs["name"] = name
    if run_type:
        kwargs["run_type"] = run_type
    return fn(**kwargs)


def wrap_client(client):
    """包装 OpenAI 客户端以自动上报 LLM trace；未启用则原样返回。"""
    if not (LANGSMITH_TRACING and LANGSMITH_API_KEY):
        return client
    try:
        with warnings.catch_warnings():
            # langsmith 的 wrappers/__init__ 仍引用已废弃的 _openai_agents 模块，
            # 导入时会触发一条无害的 DeprecationWarning；这里仅在导入期屏蔽该条。
            warnings.filterwarnings("ignore", message=r"langsmith\.wrappers\._openai_agents is deprecated")
            from langsmith.wrappers import wrap_openai
        return wrap_openai(client)
    except Exception:
        return client
