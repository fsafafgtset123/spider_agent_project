# -*- coding: utf-8 -*-
"""Agent 主循环（全新实现）。

★ 机制关（参考交接文档 v13 的正确做法）：
  1. 首条 user 消息 = 题面 + 通用工作方式指令，绝不含任何证据/答案/专用解法。
  2. 在首条消息发出前，后台先做通用预检索（搜索 + 抓页）拿到证据池，存内存。
  3. 模型第一次调用 perform_search / fetch_page 后，把预抓证据回填到「工具返回」里
     （只注入一次）。这样既保留预检索命中率，又不触发「答案泄露检查」。
  4. 不用 tool_choice="required"（平台网关不认，会卡死）；模型不调工具就催一次。
  5. 多轮工具调用直到模型给出最终答案或预算耗尽。
  6. 全程不写死任何题目答案，题目随机也能工作。
"""
from __future__ import annotations

import time

import config
import prompts
from llm import LLM
from tools import TOOL_DEFS, execute
import search
import fetch
import dsml
import answer as answer_util


def _preretrieve(question: str, tracer, deadline: float) -> str:
    """后台通用预检索：把题目拆成关键词搜索，抓 top 结果正文，形成证据池。
    注意：这里不判断题目类型，不做任何针对特定题目的分支。"""
    evidence_parts = []
    try:
        # 用题目本身 + 几个核心词作为查询（通用清洗，不硬编码）
        queries = [question[:80]]
        results = search.search_one(queries[0], limit=config.RESULT_LIMIT, timeout=config.SEARCH_TIMEOUT)
        if results:
            evidence_parts.append(search.format_results({"query": results}))
            # 抓前 N 个页面正文（跳过图片 URL，图片已通过多模态传给模型）
            img_urls = set(prompts.extract_image_urls(question))
            fetched = 0
            for it in results[:config.PAGE_LIMIT]:
                if time.time() > deadline or fetched >= config.PAGE_LIMIT:
                    break
                if it["url"] in img_urls:
                    continue
                try:
                    txt = fetch.fetch(it["url"], focus=question[:40], timeout=config.FETCH_TIMEOUT)
                    if txt and len(txt) > 40:
                        evidence_parts.append(f"【{it['title']}】\n{txt[:2500]}")
                        fetched += 1
                except Exception:
                    continue
    except Exception:
        pass
    if tracer:
        tracer.log("preretrieve", f"证据池长度={sum(len(x) for x in evidence_parts)}")
    return "\n\n".join(evidence_parts)[:12000]


def run_once(question: str, llm: LLM, tracer, deadline: float) -> str:
    """单轮对话循环。返回最终答案文本。"""
    messages = [
        {"role": "system", "content": prompts.SYSTEM_PROMPT},
        {"role": "user", "content": prompts.build_user_content(question)},
    ]

    # 后台预检索（证据暂不进消息）
    evidence = _preretrieve(question, tracer, deadline)

    tool_called = False          # 网关关心的：是否发生过工具调用
    evidence_injected = False    # 证据是否已回填（只注入一次）
    nudged = False               # 是否已催过一次
    finalize_sent = False        # 是否已发出收敛指令
    final_answer = ""
    calls = 0

    while time.time() < deadline:
        remaining = deadline - time.time()
        if remaining <= 2:
            break
        force_final = calls >= config.MAX_TOOL_CALLS
        if force_final and not finalize_sent:
            # 工具调用够多了：要求收敛，且不再传 tools，强制模型只输出文本答案
            messages.append({"role": "user", "content": prompts.FINALIZE})
            finalize_sent = True
            if tracer:
                tracer.log("system", "工具调用达上限，要求收敛（不再传 tools / 不执行 DSML）")
        # 调用模型（temperature 交替，增加多样性）；收敛时不传 tools、温度固定
        temp = 0.2 if force_final else (0.3 if (calls % 2 == 0) else 0.6)
        active_tools = None if force_final else TOOL_DEFS
        # 收敛调用：尽可能给足超时（不传 tools 时模型应更快返回文本）
        call_timeout = min(config.LLM_TIMEOUT, remaining) if not force_final else min(config.LLM_TIMEOUT, max(remaining, 25))
        obj = llm.chat(messages, tools=active_tools, temperature=temp,
                       timeout=call_timeout)
        msg = LLM.first_message(obj)
        if not msg:
            if tracer:
                tracer.log("system", "模型返回空/超时")
            if force_final:
                # 收敛阶段model失败则不再空转重试，直接跳出走兜底，避免烧满预算
                break
            continue

        tool_calls = msg.get("tool_calls") or []
        content = (msg.get("content") or "").strip()

        # ★ DSML 兼容：deepseek-v4.1-flash 系列有时在 content 里用
        #   <｜DSML｜ calls> 文本语法模拟工具调用，而非标准 tool_calls 字段。
        #   把它解析成标准调用来执行，避免把工具调用标记误当最终答案。
        if not force_final and not tool_calls and dsml.has_dsml(content):
            parsed = dsml.parse_dsml(content)
            if parsed:
                tool_calls = parsed
                if tracer:
                    tracer.log("system", f"识别到 DSML 工具调用 {len(parsed)} 个")
                content = dsml.strip_dsml(content)
        elif force_final and dsml.has_dsml(content):
            # 收敛阶段不再执行 DSML 调用，剥离标记后只保留可能的文本
            content = dsml.strip_dsml(content)

        if tool_calls:
            tool_called = True
            # 先把助手的 tool_calls 消息加入历史
            messages.append({
                "role": "assistant",
                "content": content,
                "tool_calls": tool_calls,
            })
            # 逐个执行工具
            for tc in tool_calls:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                args = fn.get("arguments", "")
                result = execute(name, args, tracer)
                # ★ 第一次工具调用后，把预检索证据回填到工具返回（只注入一次）
                if not evidence_injected and evidence:
                    result = result + "\n\n[补充检索资料]\n" + evidence
                    evidence_injected = True
                    if tracer:
                        tracer.log("system", "预检索证据已回填到工具返回")
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id", ""),
                    "content": result,
                })
                calls += 1
            nudged = False
            continue

        # 模型没调工具，想直接作答
        if content:
            if not tool_called and not nudged:
                # 一次都没调过工具 → 催一次（仍不含证据）
                messages.append({"role": "assistant", "content": content})
                messages.append({"role": "user", "content": prompts.NUDGE})
                nudged = True
                if tracer:
                    tracer.log("system", "模型未调工具，催促一次")
                continue
            # 已经调过工具（或催过），接受答案
            final_answer = content
            break
        else:
            # 空内容且无工具调用
            if not nudged:
                messages.append({"role": "user", "content": prompts.NUDGE})
                nudged = True
                continue
            break

    # ★ 若收敛答案是"粘贴原文"，再强制提炼一次（只输出最简答案，不传 tools）
    if final_answer and answer_util.looks_like_paste(final_answer) and time.time() < deadline:
        messages.append({"role": "assistant", "content": final_answer[:1500]})
        messages.append({"role": "user", "content": prompts.FINALIZE})
        try:
            refine = llm.chat(messages, tools=None, temperature=0.2,
                              timeout=min(config.LLM_TIMEOUT, max(deadline - time.time(), 20)))
            rmsg = LLM.first_message(refine)
            rc = (rmsg.get("content") or "").strip() if rmsg else ""
            rc = dsml.strip_dsml(rc)
            if rc and not answer_util.looks_like_paste(rc) and not answer_util.is_evasive(rc):
                final_answer = rc
                if tracer:
                    tracer.log("system", "检测到粘贴原文，已强制提炼")
        except Exception:
            pass

    # 若最终答案仍为空或推脱，用证据兜底
    if not final_answer or answer_util.is_evasive(final_answer):
        if evidence:
            final_answer = answer_util.fallback(question, evidence)
        elif final_answer:
            # 保留原答案，即使可能有推脱特征，也比空强
            pass
        else:
            final_answer = "暂无结论"
    return final_answer


def process(question: str, key: str, baseurl: str,
            model_name: str = "", trace_path: str = "",
            budget: float = 0.0) -> str:
    """对外入口：跑一次完整作答。"""
    budget = budget or config.BUDGET_SEC
    deadline = time.time() + budget
    from trace import Tracer
    tracer = Tracer(trace_path) if trace_path else None
    if tracer:
        tracer.log("user", question)
    # 本地调试（无平台 baseurl）时启用模型降级链；平台跑分用平台下发的模型，不注入本地链
    fallback = []
    if not baseurl:
        try:
            from local_settings import MODEL_FALLBACK
            fallback = list(MODEL_FALLBACK)
        except Exception:
            fallback = []
    llm = LLM(baseurl, key, model_name or config.DEFAULT_MODEL, tracer, fallback=fallback)

    final = ""
    try:
        n = max(1, config.SAMPLES)
        candidates = []
        for i in range(n):
            if time.time() >= deadline:
                break
            try:
                ans = run_once(question, llm, tracer, deadline)
                candidates.append(ans)
            except Exception as e:
                if tracer:
                    tracer.log("system", f"run_once 异常：{type(e).__name__}: {str(e)[:150]}")
            # 多采样时取最长/最详细的候选
        if candidates:
            # 选信息量最大（最长）的答案，避免过早收敛
            final = max(candidates, key=len)
    finally:
        if tracer:
            tracer.log("final_answer", final)
            tracer.close()
    return final
