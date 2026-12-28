# -*- coding: utf-8 -*-
"""抓取层：网页正文抽取 + 表格保留 + 图片 OCR（tesseract）。"""
from __future__ import annotations

import io
import os
import re
import ssl
import subprocess
import tempfile
import urllib.parse
import urllib.request

import config

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

_IMG_RE = re.compile(r"\.(jpg|jpeg|png|webp|gif)(\?|$)", re.I)


def _cookie_for(url: str) -> str:
    """按域名匹配 local_settings.COOKIES 中的登录态 cookie。"""
    try:
        from local_settings import COOKIES
    except Exception:
        return ""
    for domain, cookie in COOKIES.items():
        if domain in url and cookie:
            return cookie
    return ""


def _download(url: str, timeout: float, referer: str = "") -> tuple[bytes, str]:
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    cookie = _cookie_for(url)
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
        ctype = r.headers.get("Content-Type", "")
        return r.read(10 * 1024 * 1024), ctype


def _upgrade_sinaimg(url: str) -> str:
    """微博图床缩略图升级到 /large/（middle 图 OCR 全乱码，large 能读清昵称）。"""
    if "sinaimg.cn" not in url:
        return url
    return re.sub(r"/(thumbnail|mw\d+|small|middle|wap\d+)/", "/large/", url)


def _extract_img_urls(html: str, limit: int = 3) -> list[str]:
    """从网页 HTML 提取正文图片链接（含转义的 JSON 字符串里的 URL）。"""
    raw = html.replace("\\/", "/")
    urls = re.findall(r'https?://[^"\'\s<>\\]+?\.(?:jpg|jpeg|png|webp)', raw, re.I)
    out, seen = [], set()
    for u in urls:
        u = _upgrade_sinaimg(u)
        if u in seen:
            continue
        seen.add(u)
        out.append(u)
        if len(out) >= limit:
            break
    return out


def _ocr_image(data: bytes) -> str:
    """用系统 tesseract 识别图片文字（大图先降采样提速）。"""
    try:
        try:
            from PIL import Image
            img = Image.open(io.BytesIO(data))
            if img.width > 1400:
                ratio = 1400 / img.width
                img = img.resize((1400, int(img.height * ratio)))
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            data = buf.getvalue()
        except Exception:
            pass
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(data)
            path = f.name
        try:
            out = subprocess.run(
                ["tesseract", path, "stdout", "-l", "chi_sim+eng", "--psm", "11"],
                capture_output=True, timeout=25,
            )
            text = out.stdout.decode("utf-8", "replace")
            # 过滤明显乱码：至少含一个汉字或两个英文词
            han = len(re.findall(r"[\u4e00-\u9fff]", text))
            words = len(re.findall(r"[A-Za-z]{3,}", text))
            if han >= 2 or words >= 2:
                return text.strip()
            return ""
        finally:
            try:
                os.unlink(path)
            except Exception:
                pass
    except Exception:
        return ""


def _html_to_text(html: str, focus: str = "") -> str:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "svg", "footer", "header", "nav"]):
        tag.decompose()
    # 表格保留结构
    for table in soup.find_all("table"):
        for tr in table.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if cells:
                tr.replace_with(" | ".join(cells) + "\n")
    text = soup.get_text("\n", strip=True)
    # 折叠空行
    text = re.sub(r"\n\s*\n+", "\n", text)
    # 若给了 focus，优先返回命中段落附近
    if focus:
        kw = focus.strip()
        idx = text.find(kw)
        if idx >= 0:
            start = max(0, idx - 600)
            end = min(len(text), idx + 1200)
            return text[start:end]
    return text[:6000]


def _pdf_to_text(data: bytes, focus: str = "") -> str:
    """用系统 pdftotext 解析 PDF，按 focus 取命中段。"""
    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(data)
            path = f.name
        try:
            out = subprocess.run(
                ["pdftotext", "-layout", path, "-"],
                capture_output=True, timeout=25,
            )
            text = out.stdout.decode("utf-8", "replace")
            if focus:
                idx = text.find(focus.strip())
                if idx >= 0:
                    return text[max(0, idx - 600):idx + 2000]
            return text[:6000] or "PDF 无可提取文本"
        finally:
            try:
                os.unlink(path)
            except Exception:
                pass
    except Exception as e:
        return f"PDF 解析失败：{type(e).__name__}"


def fetch(url: str, focus: str = "", timeout: float | None = None) -> str:
    """抓取 URL，返回可读文本。图片则 OCR。失败返回简短错误说明（不抛异常）。"""
    timeout = timeout or config.FETCH_TIMEOUT
    if not url.startswith("http"):
        return "无效的URL"
    try:
        data, ctype = _download(url, timeout)
    except Exception as e:
        # 图片链接被 403 时带 Referer 重试
        if _IMG_RE.search(url):
            try:
                data, ctype = _download(url, timeout, referer="https://weibo.com/")
            except Exception as e2:
                return f"抓取失败：{type(e2).__name__}"
        else:
            return f"抓取失败：{type(e).__name__}"

    if "image" in ctype.lower() or _IMG_RE.search(url):
        text = _ocr_image(data)
        # 首轮 OCR 无内容时，尝试升级微博图床缩略图到 /large/ 再抓
        upgraded = _upgrade_sinaimg(url)
        if not text and upgraded != url:
            try:
                d2, _ = _download(upgraded, timeout, referer="https://weibo.com/")
                text = _ocr_image(d2)
                data = d2
            except Exception:
                pass
        return f"图片（{len(data)//1024}KB，OCR）：\n{text}" if text else "图片无法识别出文字"

    # PDF 用系统 pdftotext 解析（不要用 utf-8 硬解，会产生乱码）
    if "pdf" in ctype.lower() or data[:5] == b"%PDF-":
        return _pdf_to_text(data, focus)

    # 二进制/压缩内容检测：含大量控制字符说明不是文本，避免把乱码回灌给模型
    sample = data[:4096]
    ctrl = sum(1 for b in sample if b < 9 or (13 < b < 32))
    if sample and ctrl / len(sample) > 0.05:
        return "该资源为二进制或压缩文件，无法作为文本正文"

    try:
        html = data.decode("utf-8", "replace")
    except Exception:
        html = data.decode("gbk", "replace")
    text = _html_to_text(html, focus)
    if not text.strip():
        text = "页面无有效正文"
    # 附带正文图片 OCR（如微博榜单配图），让模型能读到图里的文字
    img_urls = _extract_img_urls(html, limit=2)
    ocr_parts = []
    for iu in img_urls:
        try:
            idata, _ = _download(iu, min(timeout, 10), referer="https://weibo.com/")
            itext = _ocr_image(idata)
            if itext:
                ocr_parts.append(f"[图片OCR {iu[:80]}]\n{itext[:800]}")
        except Exception:
            continue
    if ocr_parts:
        text += "\n\n" + "\n".join(ocr_parts)
    return text
