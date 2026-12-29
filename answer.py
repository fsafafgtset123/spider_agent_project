# -*- coding: utf-8 -*-
"""答案层：形态清理、粘贴原文识别、推脱识别、兜底、表格安全截断。"""
from __future__ import annotations

import re

# 推脱/无结论的特征
_EVASIVE_RE = re.compile(
    r"暂无结论|没有找到|无法确认|无法确定|不知道|抱歉|未能|"
    r"无法回答|不确定|没有相关信息|根据现有资料|仅供参考|"
    r"我无法|作为一个AI|作为一种语言模型",
    re.I,
)

# 网页噪声特征（粘贴原文/页脚/导航）
_PASTE_NOISE_RE = re.compile(
    r"(Note from|Copyright|All rights reserved|Read more|阅读更多|Log in to|"
    r"Sign in|Subscribe|Cookie|隐私政策|站点地图|编辑词条|百科知识)",
    re.I,
)

# 表格行
_TABLE_LINE_RE = re.compile(r"^\s*\|.*\|\s*$")


def clean(text: str) -> str:
    """清理答案文本：去首尾空白、去常见前缀、压缩空行。"""
    if not text:
        return ""
    text = text.strip()
    text = re.sub(r"^(答案[:：]?|最终答案[:：]?|回答[:：]?)\s*", "", text)
    # 去掉 markdown 代码围栏（保留内部表格）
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
    # 表格答案不算粘贴原文
    if "|" in t and "---" in t:
        return False
    if len(t) < 220:
        return False
    ascii_letters = sum(1 for c in t if c.isascii() and c.isalpha())
    han = len(re.findall(r"[\u4e00-\u9fff]", t))
    if ascii_letters > 320 and han < ascii_letters * 0.15:
        return True
    if _PASTE_NOISE_RE.search(t):
        return True
    # 中文长叙述且无第一句直接答案特征（无冒号/句号前列举）也视为疑似粘贴
    if han > 260 and t.count("\n") <= 1 and not re.search(r"[：:]", t[:120]):
        return True
    return False


def _truncate_table_safe(text: str, limit: int) -> str:
    """按完整表格行截断：宁可少几行，也不留半截行或未闭合的代码围栏。"""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # 若处于代码块内，找到最后一个完整表格行
    lines = cut.split("\n")
    while lines and not _TABLE_LINE_RE.match(lines[-1]):
        lines.pop()
    if lines:
        out = "\n".join(lines)
        # 若原文以 ```markdown 开头，补上闭合围栏
        if text.lstrip().startswith("```"):
            out += "\n```"
        return out
    # 非表格内容：退回到最后一个句末/换行
    for sep in ("\n", "。", ". ", "；", "; "):
        pos = cut.rfind(sep)
        if pos > limit * 0.5:
            return cut[:pos + len(sep)].rstrip()
    return cut.rstrip()


def finalize(answer: str, question: str = "") -> str:
    """最终收口：清理 + 按完整表格行安全截断。"""
    return _truncate_table_safe(clean(answer), 6000)


def fallback(question: str, evidence: str = "") -> str:
    """兜底答案（通用，不写死任何题目）。

    关键改进：不再取「最长的一行正文」当答案——网页原文往往最长却与问题无关。
    改为按与问题关键词的重合度 + 信息密度打分，挑最相关的一句；
    证据质量过低时宁可保守说明，也不贴一大段无关原文。
    """
    if not evidence:
        return "暂无结论"

    # 从问题提取检索词（通用：中英文连续词，去停用词）
    stop = {"的", "了", "是", "在", "和", "与", "为", "the", "a", "an", "of",
            "in", "on", "for", "to", "and", "or", "is", "was", "what", "which",
            "who", "how", "请", "问", "什么", "如何", "哪些", "find", "name"}
    q_words = set()
    for w in re.findall(r"[a-zA-Z]{3,}|[\u4e00-\u9fff]{2,}", question.lower()):
        if w not in stop:
            q_words.add(w)
    # 中文按二字切分补充
    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", question):
        for k in range(len(seg) - 1):
            q_words.add(seg[k:k + 2])

    candidates = []
    for line in evidence.split("\n"):
        s = line.strip()
        if len(s) < 12 or len(s) > 400:
            continue
        if "URL:" in s or "http://" in s or "https://" in s or s.startswith("搜索"):
            continue
        if _PASTE_NOISE_RE.search(s):
            continue
        s = s.lstrip("【-• ").strip()
        if not s:
            continue
        low = s.lower()
        overlap = sum(1 for w in q_words if w in low)
        # 适度长度加分，过长（疑似整段原文）扣分
        length_score = 1.0 if 20 <= len(s) <= 220 else 0.4
        score = overlap * length_score
        candidates.append((score, s))

    if not candidates:
        return "暂无结论"
    candidates.sort(key=lambda x: x[0], reverse=True)
    best_score, best = candidates[0]
    # 与问题几乎无重合：宁可保守，避免输出答非所问的原文
    if best_score < 1:
        return "未找到与问题直接相关的可靠答案"
    return best[:400]
