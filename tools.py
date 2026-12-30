# -*- coding: utf-8 -*-
"""工具层：模型可调用的 perform_search / fetch_page 定义与执行。"""
from __future__ import annotations

import json

import search
import fetch
import weibo_api
import douyin_api

# 进程级缓存：同一题内重复调用相同工具参数时直接返回，避免反复抓取耗光预算
_TOOL_CACHE: dict = {}

# 给模型的工具定义（OpenAI function calling 格式）
TOOL_DEFS = [
    {
        "type": "function",
        "function": {
            "name": "perform_search",
            "description": "联网搜索。输入关键词，返回相关网页的标题、链接和摘要。用于查找需要实时查证的事实。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "搜索关键词，尽量简洁、包含核心实体"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_page",
            "description": "抓取指定网页的正文内容（含表格与图片文字识别）。用于读取搜索结果中某个链接的详细内容。",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "要抓取的网页完整URL"},
                    "focus": {"type": "string", "description": "可选：关注词，命中时优先返回该词附近的正文"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "weibo_lookup",
            "description": "用登录态查询微博账号资料及其微博内容（含配图内文字识别）。用于查微博博主的主页字段、粉丝互动榜等在图片里发布的内容。参数填微博主页URL或uid，可选关键词筛选相关微博。",
            "parameters": {
                "type": "object",
                "properties": {
                    "uid_or_url": {"type": "string", "description": "微博主页URL（形如 https://weibo.com/u/数字）或数字uid"},
                    "keyword": {"type": "string", "description": "可选：筛选微博正文包含的关键词，如『互动榜』"},
                },
                "required": ["uid_or_url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "douyin_profile",
            "description": "用登录态查询抖音账号资料（昵称、年龄、所在地、简介、粉丝数等）。参数填 douyin.com/user/MS4wLjAB... 形式的个人主页URL或 sec_user_id。",
            "parameters": {
                "type": "object",
                "properties": {
                    "sec_user_id": {"type": "string", "description": "抖音个人主页URL（含 MS4wLjAB...）或 sec_user_id"},
                },
                "required": ["sec_user_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "douyin_lookup",
            "description": "按昵称在抖音站内搜索用户并查资料（昵称、年龄、所在地、简介、粉丝数等）。用于查抖音博主主页公开标注的年龄、所在地等字段。参数填博主昵称。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "要查询的抖音博主昵称"},
                },
                "required": ["name"],
            },
        },
    },
]


def execute(name: str, arguments: str | dict, tracer=None) -> str:
    """执行工具调用，返回给模型的文本结果。"""
    if isinstance(arguments, str):
        try:
            args = json.loads(arguments or "{}")
        except Exception:
            args = {}
    else:
        args = arguments or {}
    try:
        if name == "perform_search":
            q = str(args.get("query", "")).strip()
            if not q:
                return "搜索关键词为空"
            results = search.search_one(q)
            if not results:
                return f"搜索「{q}」未返回结果"
            lines = [f"搜索「{q}」结果："]
            for it in results:
                lines.append(f"- {it['title']}\n  URL: {it['url']}\n  摘要: {it.get('snippet','')[:220]}")
            out = "\n".join(lines)
        elif name == "fetch_page":
            url = str(args.get("url", "")).strip()
            focus = str(args.get("focus", "")).strip()
            out = fetch.fetch(url, focus)
        elif name == "weibo_lookup":
            uid_or_url = str(args.get("uid_or_url", "")).strip()
            keyword = str(args.get("keyword", "")).strip()
            uid = weibo_api.extract_uid(uid_or_url) or uid_or_url
            # weibo_api 内部已按 uid 缓存翻页、按图片URL缓存OCR，
            # 所以每次都用新 keyword 重新排序/过滤，秒回且能响应不同关键词
            out = weibo_api.lookup(uid_or_url, keyword)
        elif name == "douyin_profile":
            sec = str(args.get("sec_user_id", "")).strip()
            out = douyin_api.profile(sec)
        elif name == "douyin_lookup":
            dname = str(args.get("name", "")).strip()
            cache_key = ("douyin_lookup", dname)
            if cache_key in _TOOL_CACHE:
                out = _TOOL_CACHE[cache_key]
            else:
                out = douyin_api.lookup_by_name(dname)
                _TOOL_CACHE[cache_key] = out
        else:
            out = f"未知工具：{name}"
    except Exception as e:
        out = f"工具执行出错：{type(e).__name__}: {str(e)[:150]}"
    if tracer:
        tracer.log("tool", out[:2600], name=name, arguments=args)
    return out[:2600]
