# Spider Agent —— WebSearch Bench 参赛 Agent

全新实现的搜索问答 Agent，提交到 Harness Bench `websearch-bench@v2`。

## 目录结构

```
spider/
├── dsh                # 平台入口脚本
├── runner.py          # 评测协议入口（参数解析 + hb_result 输出 + trace 兜底）
├── agent.py           # 主循环（防泄露机制核心）
├── llm.py             # LLM 客户端（OpenAI 兼容，支持 tools）
├── prompts.py         # 提示词（首条消息只放题目，不含证据）
├── search.py          # 搜索层（360/Bing/百度）
├── fetch.py           # 抓取层（正文/表格/图片 OCR）
├── tools.py           # 工具定义与执行
├── answer.py          # 答案清理/推脱识别/兜底
├── trace.py           # trace 落盘
├── config.py          # 全局配置（环境变量）
├── local_settings.py  # 本地调试 key（gitignore，不入库）
├── check_protocol.py  # 协议自检脚本
└── runs_log.jsonl     # 每题答案日志
```

## 防泄露机制（关键）

1. 首条 user 消息 = 题面 + 通用工作方式指令，**不含任何证据/答案/专用解法**。
2. 首条消息发出前，后台先做通用预检索（搜索 + 抓页）拿证据池，存内存。
3. 模型**第一次调用工具后**，把预检索证据回填到工具返回里（只注入一次）。
4. 不用 `tool_choice="required"`；模型不调工具就催一次。
5. 全程不写死任何题目答案，题目随机也能工作。

## 本地调试

```bash
# 协议自检（用 local_settings.py 的 key 真调）
python check_protocol.py --question "某问题的题面"

# 不联网自检
python check_protocol.py --offline --question "某问题的题面"

# 直接调用
./dsh --baseurl https://dashscope.aliyuncs.com/compatible-mode/v1 --key <key> prompt "题面"
```

## 环境变量

| 变量 | 默认 | 作用 |
|---|---|---|
| `HB_BUDGET_SEC` | 150 | 单题总预算 |
| `HB_PAGE_LIMIT` | 4 | 最多抓几个页面 |
| `HB_RESULT_LIMIT` | 10 | 每次搜索取几条 |
| `HB_MAX_TOOL_CALLS` | 12 | 单题最多工具调用次数 |
| `HB_SAMPLES` | 1 | 采样次数 |
| `HB_MODEL` | deepseek-v4.1-flash-1017 | 平台下发模型的兜底 |

## 平台跑分

```bash
cd ~/spider && setsid nohup env HARNESS_BENCH_ALLOW_INSPECTION=1 \
  ./dsh_wrapper.sh run --data-id websearch-bench@v2 --rerun -- ./dsh \
  > /tmp/run_spider.log 2>&1 < /dev/null &
```

（用虚拟机上已有的 harness-bench CLI；跑分消耗额度，需用户确认后再执行。）
