# -*- coding: utf-8 -*-
"""微博登录态通道（通用能力，不针对任何具体题目）。

利用 local_settings.COOKIES['weibo.com'] 的登录态，调用微博桌面端 ajax 接口：
  - 按 uid 查用户资料（昵称、简介、所在地、粉丝数等）
  - 翻用户微博列表（正文 + 配图原图 URL）
  - 对配图下载并 OCR（榜单/互动榜等以图片形式发布的内容）

Cookie 为空时自动返回提示，不影响其他通道。
"""
from __future__ import annotations

import json
import re
import ssl
import urllib.parse
import urllib.request

import fetch

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0")


def _cookie() -> str:
    try:
        from local_settings import COOKIES
        return COOKIES.get("weibo.com", "")
    except Exception:
        return ""


def _get_json(url: str, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Cookie": _cookie(),
            "Referer": "https://weibo.com/",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
        return json.loads(r.read(600000).decode("utf-8", "replace"))


def extract_uid(text: str) -> str:
    """从文本/URL 里提取微博 uid（weibo.com/u/123456 或 uid=123456）。"""
    m = re.search(r"weibo\.com/u/(\d+)", text or "")
    if m:
        return m.group(1)
    m = re.search(r"[?&]uid=(\d+)", text or "")
    if m:
        return m.group(1)
    m = re.search(r"weibo\.com/(\d{7,})", text or "")
    return m.group(1) if m else ""


def profile(uid: str) -> str:
    """查用户资料。"""
    if not _cookie():
        return "微博登录态未配置"
    try:
        d = _get_json(f"https://weibo.com/ajax/profile/info?uid={urllib.parse.quote(uid)}")
        u = d.get("data", {}).get("user", {})
        if not u:
            return "未查到该微博用户"
        fields = {
            "昵称": "screen_name", "简介": "description", "所在地": "location",
            "粉丝数": "followers_count", "关注数": "follow_count",
            "微博数": "statuses_count", "认证": "verified_reason",
        }
        lines = [f"微博用户资料（uid={uid}）："]
        for label, key in fields.items():
            if u.get(key):
                lines.append(f"- {label}：{u[key]}")
        return "\n".join(lines)
    except Exception as e:
        return f"微博资料查询失败：{type(e).__name__}"


def _pic_urls(status: dict, max_pics: int = 4) -> list[str]:
    """从一条微博里提取原图 URL。"""
    out = []
    for info in (status.get("pic_infos") or {}).values():
        for key in ("original", "largest", "large", "mw2000"):
            u = (info.get(key) or {}).get("url")
            if u:
                out.append(u)
                break
        if len(out) >= max_pics:
            break
    return out


# 按 uid 缓存已抓取的微博数据（含 OCR 结果），避免模型换关键词时重复抓取
_POSTS_CACHE: dict[str, list[tuple[str, list[str]]]] = {}
# 按图片 URL 缓存 OCR 文本，避免同一张图重复跑 tesseract
_OCR_CACHE: dict[str, str] = {}


def _ocr_key_lines(text: str) -> list[str]:
    """从 OCR 结果里挑出含名次/中文名的关键行，含名次的行优先置顶。"""
    rank_lines, name_lines = [], []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s:
            continue
        han = len(re.findall(r"[\u4e00-\u9fff]", s))
        if re.search(r"No\.?|第[一二三四五1-5]名|TOP\s*\d", s, re.I):
            rank_lines.append(s)
        elif han >= 3:
            name_lines.append(s)
    return (rank_lines + name_lines)[:30]


def _fetch_posts(uid: str, pages: int = 14) -> list[tuple[str, list[str]]]:
    """翻页收集所有微博正文与配图URL，按 uid 缓存（只抓一次）。"""
    if uid in _POSTS_CACHE:
        return _POSTS_CACHE[uid]
    all_posts = []
    for page in range(1, pages + 1):
        d = {}
        for attempt in range(3):
            try:
                d = _get_json(
                    f"https://weibo.com/ajax/statuses/mymblog?uid={urllib.parse.quote(uid)}"
                    f"&page={page}&feature=0"
                )
                break
            except Exception:
                continue
        lst = d.get("data", {}).get("list", [])
        if not lst:
            continue  # 单页失败不中断，继续翻后面的页
        for st in lst:
            text = (st.get("text_raw") or st.get("text") or "").strip()
            all_posts.append((text, _pic_urls(st)))
    _POSTS_CACHE[uid] = all_posts
    return all_posts


def _kw_tokens(keyword: str) -> list[str]:
    """把关键词拆成模糊匹配片段：'9月互动榜单' -> ['9月','互动','榜单']。"""
    if not keyword:
        return []
    toks = []
    # 抽出月份（如 9月、2026年9月）
    months = re.findall(r"\d{1,2}月", keyword)
    toks.extend(months)
    # 其余按常见词切分
    rest = re.sub(r"\d{1,2}月|\d{4}年", " ", keyword)
    for part in re.split(r"[\s|，,、]+", rest):
        part = part.strip()
        if not part:
            continue
        # 长词再切成 2 字片段，容忍"互动互动榜"这类重复
        if len(part) > 3:
            toks.extend(part[i:i+2] for i in range(len(part) - 1))
        else:
            toks.append(part)
    return list(dict.fromkeys(toks))


def posts(uid: str, keyword: str = "", pages: int = 14, ocr: bool = True,
          max_ocr_imgs: int = 2) -> str:
    """按关键词匹配度排序，只对最相关的 1~2 条微博做 OCR。

    翻页结果按 uid 缓存，模型换关键词时不再重复抓取，只重新排序+过滤。
    关键词用模糊片段匹配，容忍正文里的重复字（如"互动互动榜"）。
    """
    if not _cookie():
        return "微博登录态未配置"
    all_posts = _fetch_posts(uid, pages)
    toks = _kw_tokens(keyword) if keyword else ["榜", "互动", "名单", "前五", "排名"]
    months = set(re.findall(r"\d{1,2}月", keyword or ""))

    # 计算匹配度：命中片段越多分越高；月份一致额外加权（精确定位到具体月份）
    scored = []
    for text, pics in all_posts:
        score = sum(1 for t in toks if t in text)
        if months and any(m in text for m in months):
            score += 10
        if score:
            scored.append((score, text, pics))
    if not scored:
        return "未找到匹配的微博（可尝试放宽关键词或只查用户资料）"
    scored.sort(key=lambda x: -x[0])

    # 只取匹配度最高的 1 条做 OCR（集中预算，避免多条榜单全 OCR 耗光时间）
    lines, ocr_count = [], 0
    for score, text, pics in scored[:1]:
        lines.append(f"【微博】{text[:400]}")
        if ocr:
            for pu in pics[:2]:
                if ocr_count >= max_ocr_imgs:
                    break
                otxt = _OCR_CACHE.get(pu)
                if otxt is None:
                    try:
                        data, _ = fetch._download(pu, 8, referer="https://weibo.com/")
                        otxt = fetch._ocr_image(data)
                    except Exception:
                        otxt = ""
                    _OCR_CACHE[pu] = otxt
                ocr_count += 1
                if otxt:
                    key_lines = _ocr_key_lines(otxt)
                    shown = "\n".join(key_lines) if key_lines else otxt[:400]
                    lines.append(f"  [配图OCR关键行] {shown[:500]}")
    # 其余命中微博只列正文，不 OCR
    for score, text, pics in scored[2:6]:
        lines.append(f"【微博(未OCR)】{text[:200]}")
    return "\n".join(lines)


def lookup(uid_or_url: str, keyword: str = "") -> str:
    """一步到位：资料 + 相关微博（含配图 OCR）。"""
    uid = extract_uid(uid_or_url) or uid_or_url.strip()
    if not uid.isdigit():
        return "需要微博 uid 或主页 URL（形如 weibo.com/u/数字）"
    parts = [profile(uid), posts(uid, keyword=keyword)]
    return "\n\n".join(parts)
