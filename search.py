# -*- coding: utf-8 -*-
"""搜索层：360 / Bing / 百度 多后端融合，失败自动切换。

不写死任何题目。查询词来自模型，本模块只做通用检索。
"""
from __future__ import annotations

import json
import re
import ssl
import urllib.parse
import urllib.error
import urllib.request

import config

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def _get(url: str, timeout: float) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
        return r.read().decode("utf-8", "replace")


def _clean_q(q: str) -> str:
    q = re.sub(r"[\"\'\n\r\t]", " ", q)
    q = re.sub(r"\s+", " ", q).strip()
    return q[:120]


def _parse_360(html: str, limit: int) -> list[dict]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    out = []
    for li in soup.select("li.res-list"):
        a = li.select_one("h3 a")
        if not a:
            a = li.select_one("a.res-title")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        url = a.get("data-url") or a.get("href") or ""
        snippet = ""
        desc = li.select_one(".res-desc") or li.select_one("p")
        if desc:
            snippet = desc.get_text(" ", strip=True)
        if title and url.startswith("http"):
            out.append({"title": title, "url": url, "snippet": snippet})
        if len(out) >= limit:
            break
    return out


def _parse_bing(html: str, limit: int) -> list[dict]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    out = []
    for li in soup.select("li.b_algo"):
        a = li.select_one("h2 a")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        url = a.get("href") or ""
        snippet = ""
        cap = li.select_one(".b_caption p") or li.select_one("p")
        if cap:
            snippet = cap.get_text(" ", strip=True)
        if title and url.startswith("http"):
            out.append({"title": title, "url": url, "snippet": snippet})
        if len(out) >= limit:
            break
    return out


def _parse_baidu(html: str, limit: int) -> list[dict]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    out = []
    for div in soup.select(".result.c-container, .c-container"):
        a = div.select_one("h3 a")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        url = a.get("href") or ""
        snippet = ""
        abstract = div.select_one(".c-abstract") or div.select_one(".content-right_8Zs40")
        if abstract:
            snippet = abstract.get_text(" ", strip=True)
        if title and url.startswith("http"):
            out.append({"title": title, "url": url, "snippet": snippet})
        if len(out) >= limit:
            break
    return out


def _post_json(url: str, payload: dict, headers: dict, timeout: float) -> str:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
        return r.read().decode("utf-8", "replace")


def _get_keys() -> dict:
    """从 local_settings 读取付费搜索 key（不入库）。"""
    try:
        from local_settings import TAVILY_API_KEY, BOCHA_API_KEY
        return {"tavily": TAVILY_API_KEY, "bocha": BOCHA_API_KEY}
    except Exception:
        return {}


def _search_tavily(q: str, key: str, limit: int, timeout: float) -> list[dict]:
    """Tavily Search API：专为 AI agent 优化，返回 title/url/content。"""
    body = _post_json(
        "https://api.tavily.com/search",
        {"api_key": key, "query": q, "search_depth": "basic", "max_results": limit},
        {"Content-Type": "application/json"},
        timeout,
    )
    d = json.loads(body)
    out = []
    for r in d.get("results", []):
        url = r.get("url") or ""
        title = r.get("title") or ""
        snippet = r.get("content") or ""
        if title and url.startswith("http"):
            out.append({"title": title, "url": url, "snippet": snippet})
    return out[:limit]


def _search_bocha(q: str, key: str, limit: int, timeout: float) -> list[dict]:
    """博查 Web Search API：国内直连，中文结果好。"""
    body = _post_json(
        "https://api.bochaai.com/v1/web-search",
        {"query": q, "count": limit},
        {"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        timeout,
    )
    d = json.loads(body)
    pages = d.get("data", {}).get("webPages", {}).get("value", [])
    out = []
    for r in pages:
        url = r.get("url") or ""
        title = r.get("name") or ""
        snippet = r.get("snippet") or ""
        if title and url.startswith("http"):
            out.append({"title": title, "url": url, "snippet": snippet})
    return out[:limit]


def search_one(query: str, limit: int | None = None,
               timeout: float | None = None) -> list[dict]:
    """单次搜索，返回 [{title,url,snippet}, ...]。

    优先用付费搜索 API（Tavily → 博查），失败再降级到 360/Bing/百度。
    付费 API 结果质量远高于免费引擎，是解决"搜同名词条被污染"的关键。
    """
    limit = limit or config.RESULT_LIMIT
    timeout = timeout or config.SEARCH_TIMEOUT
    q = _clean_q(query)
    if not q:
        return []

    keys = _get_keys()
    # 付费 API 优先：Tavily 质量最好，博查国内直连兜底
    api_timeout = max(timeout, 25.0)
    if keys.get("tavily"):
        try:
            items = _search_tavily(q, keys["tavily"], limit, api_timeout)
            if items:
                return items
        except Exception:
            pass
    if keys.get("bocha"):
        try:
            items = _search_bocha(q, keys["bocha"], limit, api_timeout)
            if items:
                return items
        except Exception:
            pass

    # 免费引擎兜底
    encoded = urllib.parse.quote(q)
    backends = [
        ("360", "https://www.so.com/s?q=" + encoded, _parse_360),
        ("bing", "https://www.bing.com/search?q=" + encoded, _parse_bing),
        ("baidu", "https://www.baidu.com/s?wd=" + encoded, _parse_baidu),
    ]
    for name, url, parser in backends:
        try:
            html = _get(url, timeout)
            items = parser(html, limit)
            if items:
                return items[:limit]
        except Exception:
            continue
    return []


def search_many(queries: list[str], limit: int | None = None,
                timeout: float | None = None) -> dict:
    """多条查询，返回 {query: [items]} 与去重后的 urls。"""
    results = {}
    for q in queries:
        try:
            results[q] = search_one(q, limit=limit, timeout=timeout)
        except Exception:
            results[q] = []
    return results


def format_results(results: dict) -> str:
    """把搜索结果格式化成给模型读的文本。"""
    lines = []
    for q, items in results.items():
        lines.append(f"搜索「{q}」：")
        if not items:
            lines.append("  （无结果）")
            continue
        for it in items:
            lines.append(f"  - {it['title']} | {it['url']}")
            if it.get("snippet"):
                lines.append(f"    {it['snippet'][:200]}")
    return "\n".join(lines)
