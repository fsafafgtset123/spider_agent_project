# -*- coding: utf-8 -*-
"""逐步 trace 落盘：每行一条 JSON，绝对路径、UTF-8、<4MiB。"""
from __future__ import annotations

import json
import os
import time


class Tracer:
    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        self.t0 = time.time()
        self._seq = -1  # 平台要求 seq 从 0 开始，首次 log 时 +1 得 0
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self._fh = open(self.path, "w", encoding="utf-8")

    # 平台对 trace 不同 role 用不同字段白名单：
    #   - user/system/assistant 行：seq, turn, time, role, content
    #   - tool 行：seq, turn, time, role, name, arguments, result, end_time
    _VALID_ROLES = {"system", "user", "assistant", "tool"}

    def log(self, role: str, content, **extra):
        self._seq += 1
        prefix = ""
        if role not in self._VALID_ROLES:
            prefix = f"[{role}] "
            role = "system"
        now = int((time.time() - self.t0) * 1000)
        if role == "tool":
            # tool 行专用字段集
            name = str(extra.get("name", "tool"))
            arguments = extra.get("arguments", {})
            # 平台要求 tool 行的 arguments 必须是 JSON 对象（dict），不是字符串
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments or "{}")
                except Exception:
                    arguments = {"raw": arguments[:500]}
            if not isinstance(arguments, dict):
                arguments = {"value": str(arguments)[:500]}
            rec = {
                "seq": self._seq,
                "turn": 0,
                "time": now,
                "role": "tool",
                "name": name,
                "arguments": arguments,
                "result": (prefix + str(content))[:6000],
                "end_time": now,
            }
        else:
            rec = {
                "seq": self._seq,
                "turn": 0,
                "time": now,
                "role": role,
                "content": (prefix + str(content))[:6000],
            }
        try:
            self._fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._fh.flush()
        except Exception:
            pass

    def close(self):
        try:
            self._fh.close()
        except Exception:
            pass
