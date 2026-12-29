# -*- coding: utf-8 -*-
"""LLM 客户端：OpenAI 兼容 chat/completions，支持 tools 与模型自动降级。

自动降级机制：
  - 当前模型额度耗尽 / 余额不足 / 429 / 403 时，自动按 MODEL_FALLBACK 顺序切换。
  - 失败模型记录到 model_status.json（持久化），下次会话直接跳过，避免重复浪费时间。
  - 会话内切换到可用模型后会保持，不再回退到已耗尽模型。
  - 平台跑分时传入 --baseurl/--key（不同端点），降级链同样生效但用平台模型名。
"""
from __future__ import annotations

import json
import os
import ssl
import time
import urllib.request
import urllib.error

import config

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE

_STATUS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model_status.json")
# 额度/余额类错误特征（命中才切换模型）
_QUOTA_MARKS = (
    "free quota exhausted", "quota", "insufficient", "balance", "exhausted",
    "use free tier only", "rate limit", "429", "402", "额度", "余额不足", "欠费",
)


def _load_status() -> dict:
    try:
        with open(_STATUS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_status(status: dict):
    try:
        with open(_STATUS_FILE, "w", encoding="utf-8") as f:
            json.dump(status, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _mark_exhausted(model: str, reason: str):
    status = _load_status()
    status[model] = {"exhausted": True, "ts": int(time.time()), "reason": reason[:200]}
    _save_status(status)


def _is_quota_error(code: int, detail: str) -> bool:
    if code in (402, 403, 429):
        return True
    low = detail.lower()
    return any(mark in low for mark in _QUOTA_MARKS)


class LLM:
    def __init__(self, baseurl: str, key: str, model: str, tracer=None,
                 fallback: list[str] | None = None):
        self.baseurl = (baseurl or "").rstrip("/")
        self.key = key
        self.model = model or config.DEFAULT_MODEL
        self.tracer = tracer
        self.fallback = fallback or []
        # 当前会话已确认耗尽的模型（内存级，避免本会话重复尝试）
        self._dead = set()

    def _endpoint(self) -> str:
        if not self.baseurl:
            from local_settings import BASE_URL
            self.baseurl = BASE_URL.rstrip("/")
        if self.baseurl.endswith("/chat/completions"):
            return self.baseurl
        return self.baseurl + "/chat/completions"

    def _key(self) -> str:
        if self.key:
            return self.key
        from local_settings import API_KEY
        return API_KEY

    def _model_chain(self) -> list[str]:
        """构造本次会话的模型尝试顺序：当前模型 + 降级链，去重，跳过已耗尽。"""
        chain = [self.model] + [m for m in self.fallback if m != self.model]
        seen = set()
        out = []
        for m in chain:
            if not m or m in seen:
                continue
            seen.add(m)
            # 跳过本会话已判死的、以及持久化记录为耗尽的
            if m in self._dead:
                continue
            st = _load_status().get(m, {})
            if st.get("exhausted"):
                continue
            out.append(m)
        if not out:
            # 全部耗尽时，仍尝试当前模型（不放弃）
            out = [self.model]
        return out

    def _call(self, model: str, payload: dict, timeout: float) -> tuple[dict, int, str]:
        """单次调用，返回 (obj, http_code, error_detail)。"""
        payload = dict(payload)
        payload["model"] = model
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self._endpoint(), data=data,
            headers={
                "Authorization": "Bearer " + self._key(),
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as resp:
                body = resp.read().decode("utf-8", "replace")
            return json.loads(body), 200, ""
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:400]
            return {}, e.code, detail
        except Exception as e:
            return {}, 0, f"{type(e).__name__}: {str(e)[:200]}"

    def chat(self, messages: list, tools: list | None = None,
             temperature: float = 0.3, timeout: float | None = None,
             thinking: bool | None = None, retry: bool = True) -> dict:
        """带自动降级的 chat。返回 message dict（含 content / tool_calls）。失败返回 {}。

        retry=False 用于收敛/提炼等关键收尾调用：网络超时时不重复请求，
        避免一次 60s×2 烧穿整题预算。
        """
        timeout = timeout or config.LLM_TIMEOUT
        payload = {
            "messages": messages,
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = tools
        if thinking is not None:
            payload["enable_thinking"] = thinking

        chain = self._model_chain()
        if self.tracer:
            self.tracer.log("llm_chain", f"尝试顺序={chain}")
        last_detail = ""
        for idx, model in enumerate(chain):
            obj, code, detail = self._call(model, payload, timeout)
            if code == 200 and obj:
                if self.tracer and model != self.model:
                    self.tracer.log("llm_switch", f"已切换到模型 {model}")
                self.model = model  # 会话内保持当前可用模型
                return obj
            last_detail = f"HTTP {code}: {detail}" if code else detail
            if _is_quota_error(code, detail):
                _mark_exhausted(model, last_detail)
                self._dead.add(model)
                if self.tracer:
                    self.tracer.log("llm_quota", f"模型 {model} 额度耗尽，切换下一个：{last_detail[:150]}")
                continue
            # 非额度错误（网络超时等）：允许时短暂重试一次同模型
            if retry and idx == 0:
                time.sleep(0.5)
                obj, code, detail = self._call(model, payload, timeout)
                if code == 200 and obj:
                    return obj
                last_detail = f"HTTP {code}: {detail}" if code else detail
        if self.tracer:
            self.tracer.log("llm_error", f"所有模型失败：{last_detail[:200]}")
        return {}

    @staticmethod
    def first_message(obj: dict) -> dict:
        try:
            return obj["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            return {}
