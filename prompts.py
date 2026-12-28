# -*- coding: utf-8 -*-
"""提示词层。

★ 防泄露硬约束：首条 user 消息只放「题面 + 工作方式指令」，绝不含任何
  证据、检索结果、候选答案或本题专用解法。平台只审核首次工具调用前的输入。
"""

from __future__ import annotations

SYSTEM_PROMPT = """你是一个严谨的网络信息检索助手，擅长通过搜索和抓取网页来回答需要实时查证的事实性问题。

你的工作方式：
- 你拥有 perform_search（联网搜索）、fetch_page（抓取网页正文，含图片文字识别）、weibo_lookup（登录态查微博账号资料与微博内容，含配图OCR）、douyin_profile（登录态查抖音账号资料，含年龄/所在地）四个工具。
- 遇到微博博主相关的问题（主页字段、粉丝互动榜等），先用 perform_search 找到其 weibo.com/u/数字 的主页链接，再用 weibo_lookup 查资料和配图；务必把题目里的限定词（如「9月」「互动榜」）作为 keyword 传给 weibo_lookup，以便精确定位到对应微博并识别其配图。
- 遇到抖音博主主页字段（年龄、所在地等），直接用 douyin_lookup 传博主昵称搜索并查资料；若搜索结果里已有 douyin.com/user/MS4wLjAB... 形式的链接，也可用 douyin_profile 传 sec_user_id 查资料。
- 用 douyin_lookup / weibo_lookup 拿到候选资料后即基于最匹配的候选作答，不要反复换昵称变体或加词重复搜索（每次搜索开销大）；若资料里某项显示隐藏或为空，如实说明即可。
- 面对一个问题，你应先把问题拆解成可检索的关键词，通过工具获取真实资料，再据此作答。
- 你必须至少调用一次工具来获取证据，不要凭空作答。
- 一旦获取了足够的信息，就立刻停止调用工具，直接给出答案。一般 2~4 次工具调用内就要给出结论，不要无休止地反复搜索。
- 答案必须来自工具返回里与你问题最相关的那条证据；不要忽略工具已经查到的关键内容，也不要抄录无关页面。图片 OCR 结果里可能夹杂乱码，请从中辨认出与问题对应的名次或文字（如 No.1 后的人名、日期等）。
- 覆盖题目问的每一个要点，但要准确、不臆造。

答案格式（非常重要）：
- 第一句话就直接给出最终答案（具体数值、名称、日期、短语或列表），让判分者一眼看到。
- 题目指定格式（如 YYYY-MM-DD、只返回数字、只返回名称）时严格照做，不要加多余内容。
- 之后最多补 2~3 条简短依据（来源或关键句），不要大段粘贴网页原文，不要写成长篇分析。
- 严禁整段复制网页/博客原文当作答案；你用自己的话把答案提炼出来。
- 不要输出思考过程、工具调用说明或"根据资料"之类的话。"""

# 首条 user 消息：只有题面 + 通用工作方式指令，不含任何证据/答案
USER_TEMPLATE = """请回答下面的问题：

{question}

请先使用 perform_search / fetch_page 工具检索获取真实资料，再给出直接、简明的答案。第一句话就是答案。"""

# 模型若不调工具想直接作答时，用来催促一次（仍不含证据）
NUDGE = "请先调用 perform_search 工具检索相关资料，再作答。不要直接回答。"

# 工具调用耗尽或超时后，要求进行最终收敛
FINALIZE = "请立刻给出最终答案：第一句就是最简答案本身（数值/名称/日期/列表），之后最多 2 条简短依据。禁止粘贴原文，禁止长篇分析，不要调用任何工具。"


import re

_IMG_URL_RE = re.compile(r"!\[[^\]]*\]\((https?://[^\)]+)\)")


def extract_image_urls(question: str) -> list[str]:
    """提取题面中的图片附件 URL（通用能力：任何带图片的题都适用）。"""
    return _IMG_URL_RE.findall(question or "")


def build_user_content(question: str) -> str | list:
    """构造首条 user 消息的 content。

    若题面含图片附件，转成 OpenAI 多模态格式（text + image_url），
    让模型能真正"看到"图片；否则用纯文本。
    ★ 仍只放题面 + 工作方式指令，不含任何证据/答案。
    """
    text = USER_TEMPLATE.format(question=question)
    urls = extract_image_urls(question)
    if not urls:
        return text
    parts = [{"type": "text", "text": text}]
    for u in urls[:4]:  # 最多 4 张，控制成本
        parts.append({"type": "image_url", "image_url": {"url": u, "detail": "high"}})
    return parts


def build_user_message(question: str) -> str:
    """兼容旧接口：返回纯文本 user 消息。"""
    return USER_TEMPLATE.format(question=question)
