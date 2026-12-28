# -*- coding: utf-8 -*-
"""DSML 工具调用解析器。

deepseek-v4.1-flash 系列有时不返回标准 tool_calls 字段，而是在 content 里
用 <｜DSML｜ calls> 文本语法模拟工具调用。本模块把它解析成标准结构，
让 agent 能像处理 tool_calls 一样执行它们，避免把工具调用标记误当最终答案。

格式示例：
<｜DSML｜ calls>
<｜DSML｜ invoke name="perform_search">
<｜DSML｜ parameter name="query" string="true">关键词</｜DSML｜ parameter>
</｜DSML｜ invoke>
</｜DSML｜ calls>
"""
from __future__ import annotations

import html
import re

# 平台下发模型可能输出 <｜DSML｜> 或 <｜｜DSML｜｜>（竖线重复 1~2 次），均兼容
_BAR = "｜{1,2}"
_CALL_MARK = re.compile(r"<" + _BAR + r"DSML" + _BAR + r" calls>")
_INVOKE_RE = re.compile(
    r"<" + _BAR + r"DSML" + _BAR + r" invoke\s+name=[\"']([^\"']+)[\"']\s*>(.*?)</" + _BAR + r"DSML" + _BAR + r" invoke>",
    re.S,
)
_PARAM_RE = re.compile(
    r"<" + _BAR + r"DSML" + _BAR + r" parameter\s+name=[\"']([^\"']+)[\"'][^>]*>(.*?)</" + _BAR + r"DSML" + _BAR + r" parameter>",
    re.S,
)


def parse_dsml(content: str) -> list[dict]:
    """把 content 里的 DSML 调用解析成 [{id, function:{name,arguments}}, ...]。
    没有 DSML 调用则返回空列表。"""
    if not content or not _CALL_MARK.search(content) and "<｜DSML｜ invoke" not in content and "<｜｜DSML｜｜ invoke" not in content:
        return []
    calls = []
    for idx, m in enumerate(_INVOKE_RE.finditer(content)):
        name = m.group(1).strip()
        body = m.group(2)
        args = {}
        for pm in _PARAM_RE.finditer(body):
            key = pm.group(1).strip()
            val = pm.group(2).strip()
            # 处理 string="true" 时值外层的引号
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            args[key] = html.unescape(val)
        calls.append({
            "id": f"dsml_call_{idx}",
            "type": "function",
            "function": {"name": name, "arguments": args},
        })
    return calls


def strip_dsml(content: str) -> str:
    """从 content 里剥离 DSML 标记块，返回剩余文本。"""
    if not content:
        return ""
    text = re.sub(r"<" + _BAR + r"DSML" + _BAR + r" calls>.*?</" + _BAR + r"DSML" + _BAR + r" calls>", "", content, flags=re.S)
    text = re.sub(r"<" + _BAR + r"DSML" + _BAR + r" invoke.*?</" + _BAR + r"DSML" + _BAR + r" invoke>", "", text, flags=re.S)
    return text.strip()


def has_dsml(content: str) -> bool:
    return bool(content and re.search(r"<" + _BAR + r"DSML" + _BAR, content))
