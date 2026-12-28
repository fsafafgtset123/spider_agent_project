# -*- coding: utf-8 -*-
"""答案层：形态清理、推脱答案识别、兜底。"""
from __future__ import annotations

import re

# 推脱/无结论的特征
_EVASIVE_RE = re.compile(
    r"暂无结论|没有找到|无法确认|无法确定|不知道|抱歉|未能|"
    r"无法回答|不确定|没有相关信息|根据现有资料|仅供参考|"
    r"我无法|作为一个AI|作为一种语言模型",
    re.I,
)


def clean(text: str) -> str:
    """清理答案文本：去首尾空白、去常见前缀、压缩空行。"""
    if not text:
        return ""
    text = text.strip()
    # 去掉模型常见的答案前缀
    text = re.sub(r"^(答案[:：]?|最终答案[:：]?|回答[:：]?)\s*", "", text)
    # 去掉 markdown 代码围栏
    text = re.sub(r"^```[a-zA-Z]*\s*\n?", "", text)
    text = re.sub(r"\n?```\s*$", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def is_evasive(text: str) -> bool:
    """判断是否为推脱答案（长度较短且命中推脱特征）。"""
    if not text or len(text) < 12:
        return True
    return bool(_EVASIVE_RE.search(text))


def looks_like_paste(text: str) -> bool:
    """判断答案是否像直接粘贴网页原文（而非提炼后的答案）。"""
    if not text:
        return False
    t = text.strip()
    if len(t) < 260:
        return False
    ascii_letters = sum(1 for c in t if c.isascii() and c.isalpha())
    han = len(re.findall(r"[\u4e00-\u9fff]", t))
    if ascii_letters > 400 and han < ascii_letters * 0.15:
        return True
    if re.search(r"(Note from|Copyright|All rights reserved|Read more|阅读更多|Log in to)", t, re.I):
        return True
    return False


def finalize(answer: str, question: str = "") -> str:
    """最终收口：清理 + 长度截断。"""
    return clean(answer)[:2000]


def fallback(question: str, evidence: str = "") -> str:
    """兜底答案：证据为空时的最后手段。过滤掉搜索链接行，只保留有信息量的正文句子。"""
    if evidence:
        candidates = []
        for line in evidence.split("\n"):
            s = line.strip()
            if len(s) < 15:
                continue
            # 跳过搜索结果行、URL 行、标题残留
            if "URL:" in s or "http://" in s or "https://" in s or s.startswith("搜索"):
                continue
            if s.startswith("【") or s.startswith("- "):
                s = s.lstrip("【-").strip()
            candidates.append(s)
        if candidates:
            # 优先取最长的有信息量句子
            best = max(candidates, key=len)
            return best[:500]
    return "暂无结论"
