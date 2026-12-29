#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""评测协议入口。

平台调用：./runner.py --baseurl <地址> --key <凭据> prompt "<完整题面>"
硬约束：
  1. stdout 只允许出现一对 <hb_result>...</hb_result>，内部是唯一 UTF-8 JSON；
  2. 调试日志全部走 stderr；
  3. 退出码必须为 0；
  4. trace 必须是可读、非空、UTF-8、<4MiB 的 .jsonl 绝对路径；
  5. 不写死任何题目答案，题目来自随机题库。
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
import traceback

_START_MS = int(time.time() * 1000)
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

os.environ.setdefault("NO_COLOR", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

REAL_STDOUT = sys.stdout

import answer as answer_util
import agent


def parse_args(argv: list[str]) -> dict:
    """手写解析：平台 prompt 可能含空格/引号/URL/换行，不能用严格 argparse。"""
    parsed = {"baseurl": "", "key": "", "model": "", "budget": 0.0, "question": ""}
    i = 0
    tail: list[str] = []
    with_value = {
        "--baseurl": "baseurl", "--base-url": "baseurl", "--base_url": "baseurl",
        "-b": "baseurl", "--url": "baseurl",
        "--key": "key", "--api-key": "key", "--apikey": "key", "--token": "key", "-k": "key",
        "--model": "model", "-m": "model",
    }
    while i < len(argv):
        arg = argv[i]
        if arg in with_value:
            if i + 1 < len(argv):
                parsed[with_value[arg]] = argv[i + 1]
            i += 2
            continue
        if arg == "--budget":
            try:
                parsed["budget"] = float(argv[i + 1])
            except (IndexError, ValueError):
                pass
            i += 2
            continue
        matched = False
        for prefix, field in (
            ("--baseurl=", "baseurl"), ("--base-url=", "baseurl"), ("--base_url=", "baseurl"),
            ("--key=", "key"), ("--api-key=", "key"), ("--apikey=", "key"), ("--token=", "key"),
            ("--model=", "model"), ("--budget=", "budget"),
        ):
            if arg.startswith(prefix):
                value = arg.split("=", 1)[1]
                parsed[field] = float(value or 0) if field == "budget" else value
                matched = True
                break
        if matched:
            i += 1
            continue
        if arg in ("prompt", "--prompt", "-p"):
            i += 1
            continue
        if arg.startswith("prompt="):
            tail.append(arg.split("=", 1)[1])
            i += 1
            continue
        tail.append(arg)
        i += 1

    question = " ".join(tail).strip()
    if not question and not sys.stdin.isatty():
        try:
            question = sys.stdin.read().strip()
        except Exception:
            question = ""
    parsed["question"] = question.strip('"').strip("'").strip()
    return parsed


def ensure_trace(path: str, question: str, answer: str) -> str:
    """保证 trace 存在、非空、绝对路径、<4MiB。"""
    absolute = os.path.abspath(path)
    os.makedirs(os.path.dirname(absolute) or ".", exist_ok=True)
    try:
        if not os.path.exists(absolute) or os.path.getsize(absolute) == 0:
            with io.open(absolute, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "role": "system",
                    "content": f"未产生完整轨迹。题目：{question[:200]}；答案：{answer[:200]}",
                }, ensure_ascii=False) + "\n")
        elif os.path.getsize(absolute) > 3_900_000:
            with open(absolute, "rb") as fh:
                fh.seek(-3_400_000, os.SEEK_END)
                tail = fh.read()
            with open(absolute, "wb") as fh:
                fh.write(tail)
    except Exception as exc:
        print(f"[runner] trace 兜底失败：{exc}", file=sys.stderr)
    return absolute


def build_payload(answer: str, trace_path: str) -> str:
    payload = {
        "answer": answer,
        "outputs": [],
        "trace": os.path.abspath(trace_path),
    }
    text = json.dumps(payload, ensure_ascii=False)
    return "<hb_result>" + text.replace("</hb_result>", "<\\/hb_result>") + "</hb_result>"


def main() -> int:
    args = parse_args(sys.argv[1:])
    question = args["question"]
    print(f"[runner] baseurl={args['baseurl']} key={'***' if args['key'] else '(空)'}", file=sys.stderr)
    print(f"[runner] 题目：{question[:200]}", file=sys.stderr)

    trace_path = os.environ.get("HB_TRACE_PATH") or os.path.join(
        PROJECT_DIR, "traces", f"trace-{int(time.time() * 1000)}-{os.getpid()}.jsonl"
    )
    os.makedirs(os.path.dirname(trace_path), exist_ok=True)

    # 从这里起，所有 print 落到 stderr，stdout 只留最终结果
    buffered = sys.stdout
    sys.stdout = sys.stderr
    answer = ""
    try:
        if not question:
            answer = "未收到题目内容，无法作答。"
        else:
            answer = agent.process(
                question, args["key"], args["baseurl"],
                model_name=args["model"], trace_path=trace_path, budget=args["budget"],
            )
    except Exception as exc:
        print("[runner] 运行异常：\n" + traceback.format_exc(), file=sys.stderr)
        answer = ""
    finally:
        sys.stdout = buffered

    answer = answer_util.finalize(answer or "", question or "") if answer else ""
    if not answer:
        answer = answer_util.fallback(question or "题目", "")
    # 按完整表格行安全截断，避免大表被 2000 字符砍成半截
    answer = answer_util._truncate_table_safe(answer_util.clean(answer), 6000) or "暂无结论"

    trace_path = ensure_trace(trace_path, question, answer)

    try:
        with io.open(os.path.join(PROJECT_DIR, "runs_log.jsonl"), "a", encoding="utf-8") as log:
            log.write(json.dumps({
                "ts": int(time.time()),
                "question": question,
                "answer": answer,
                "trace": trace_path,
                "elapsed_ms": int(time.time() * 1000) - _START_MS,
            }, ensure_ascii=False) + "\n")
    except Exception:
        pass

    output = build_payload(answer, trace_path)
    sys.stdout = REAL_STDOUT
    REAL_STDOUT.write(output + "\n")
    REAL_STDOUT.flush()
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except SystemExit:
        raise
    except BaseException:
        print("[runner] 顶层异常：\n" + traceback.format_exc(), file=sys.stderr)
        code = 0
    sys.exit(0 if code == 0 else 0)
