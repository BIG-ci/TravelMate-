"""全局配置与 DeepSeek 客户端。"""

import os

from dotenv import load_dotenv
from openai import OpenAI

from backend.tracing import wrap_client

load_dotenv()

BASE_URL = "https://api.deepseek.com"
MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-v4-pro")
API_KEY = os.environ.get("DEEPSEEK_API_KEY")

# Supabase 配置：只经后端 /api/supabase-config 下发给前端，前端据此直连
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY")

# API key 缺失时用占位符构造，避免导入期报错；真正的调用由上层拦截并给出友好提示
# 配置 LangSmith 后，client 会被包装以自动上报 LLM trace
client = wrap_client(OpenAI(api_key=API_KEY or "sk-missing", base_url=BASE_URL))

MAX_TOKENS = 8192
