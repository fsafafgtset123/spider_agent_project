# -*- coding: utf-8 -*-
"""全局配置：全部来自环境变量，带合理默认值。"""
import os


def _int(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _float(name, default):
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


# 单题总预算（平台硬限 180s）
BUDGET_SEC = _float("HB_BUDGET_SEC", 150.0)
# 单题预检索最多抓几个页面（降为 2，给工具调用留足时间）
PAGE_LIMIT = _int("HB_PAGE_LIMIT", 2)
# 每次搜索取几条结果
RESULT_LIMIT = _int("HB_RESULT_LIMIT", 10)
# 单题最多工具调用次数（控制上下文与 Token 用量，按剩余时间动态收敛兜底）
MAX_TOOL_CALLS = _int("HB_MAX_TOOL_CALLS", 8)
# 收敛预留时间：剩余时间低于此值即强制收敛，保证答案有时间输出且不过度累积上下文
FINALIZE_RESERVE = _float("HB_FINALIZE_RESERVE", 55.0)
# 收敛阶段单次模型超时（短，且禁止重试，避免烧穿预算）
FINALIZE_TIMEOUT = _float("HB_FINALIZE_TIMEOUT", 20.0)
# 搜索 / 抓取 / 模型单次超时
SEARCH_TIMEOUT = _float("HB_SEARCH_TIMEOUT", 12.0)
FETCH_TIMEOUT = _float("HB_FETCH_TIMEOUT", 15.0)
LLM_TIMEOUT = _float("HB_LLM_TIMEOUT", 60.0)
# 采样次数（默认 1；调到 2 可多采样取一致性）
SAMPLES = _int("HB_SAMPLES", 1)
# 平台跑分默认模型（本地调试用 local_settings.MODEL 覆盖）
DEFAULT_MODEL = os.getenv("HB_MODEL", "deepseek-v4.1-flash-1017")
