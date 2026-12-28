#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""协议自检：严格检查评测系统关心的 stdout / JSON / trace 三件事。

用法：
  python check_protocol.py --question "题目"            # 用本地 key 真调
  python check_protocol.py --offline --question "题目"  # 不联网、不用 key
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
TAG_RE = re.compile(r"<hb_result>(.*?)</hb_result>", re.S)
LIMIT = 4 * 1024 * 1024


def run(args) -> tuple[int, str, str]:
    cmd = [sys.executable, os.path.join(ROOT, "runner.py")]
    if args.offline:
        cmd += ["--baseurl", "http://127.0.0.1:9/v1", "--key", "offline"]
        env = dict(os.environ)
        env["HB_TRACE_PATH"] = os.path.join(ROOT, "traces", f"offline-{int(time.time())}.jsonl")
    else:
        from local_settings import BASE_URL, API_KEY, MODEL
        cmd += ["--baseurl", args.baseurl or BASE_URL, "--key", args.key or API_KEY]
        cmd += ["--model", args.model or MODEL]
        env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("HB_BUDGET_SEC", "90")
    cmd += ["prompt", args.question]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=env, timeout=200)
    return proc.returncode, proc.stdout, proc.stderr


def check(code: int, out: str, err: str) -> list[str]:
    problems = []
    if code != 0:
        problems.append(f"退出码是 {code}，必须是 0")
    tags = TAG_RE.findall(out)
    if len(tags) != 1:
        problems.append(f"stdout 里找到 {len(tags)} 对 <hb_result>，必须且只能有 1 对")
    if out.strip() and not out.strip().startswith("<hb_result>"):
        problems.append("stdout 在 hb_result 之外还有其他内容（日志必须走 stderr）")
    if len(tags) == 1:
        try:
            payload = json.loads(tags[0])
        except json.JSONDecodeError as exc:
            problems.append(f"hb_result 不是合法 JSON：{exc}")
            payload = {}
        for key in ("answer", "outputs", "trace"):
            if key not in payload:
                problems.append(f"JSON 缺少字段 {key}")
        answer = payload.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            problems.append("answer 必须是非空字符串")
        if not isinstance(payload.get("outputs"), list):
            problems.append("outputs 必须是数组")
        trace = payload.get("trace") or ""
        if not trace.startswith("/"):
            problems.append(f"trace 必须是绝对路径，当前 {trace!r}")
        elif not os.path.exists(trace):
            problems.append(f"trace 不存在：{trace}")
        else:
            size = os.path.getsize(trace)
            if size == 0:
                problems.append("trace 是空文件")
            elif size > LIMIT:
                problems.append(f"trace 超过 4MiB：{size}")
            else:
                bad = lines = 0
                with open(trace, encoding="utf-8") as fh:
                    for line in fh:
                        if not line.strip():
                            continue
                        lines += 1
                        try:
                            json.loads(line)
                        except json.JSONDecodeError:
                            bad += 1
                if lines == 0:
                    problems.append("trace 里没有任何记录")
                if bad:
                    problems.append(f"trace 有 {bad} 行非法 JSON")
                print(f"  · trace：{size} 字节 / {lines} 行 / 非法 {bad}")
        print(f"  · 答案：{str(payload.get('answer'))[:160]}")
    if err.strip():
        print("  · stderr 末尾：")
        for line in err.strip().splitlines()[-3:]:
            print(f"      {line[:130]}")
    return problems


def main() -> int:
    p = argparse.ArgumentParser(description="检查 runner.py 是否满足评测协议")
    p.add_argument("--baseurl", default="")
    p.add_argument("--key", default="")
    p.add_argument("--model", default="")
    p.add_argument("--question", default="2024年8月1日至9月30日某学院发布多少条本科生通知？")
    p.add_argument("--offline", action="store_true")
    args = p.parse_args()
    print(f"题目：{args.question}")
    code, out, err = run(args)
    problems = check(code, out, err)
    if problems:
        print("\n❌ 不合格：")
        for item in problems:
            print(f"  - {item}")
        return 1
    print("\n✅ 协议检查全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
