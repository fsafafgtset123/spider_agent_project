# core/agent.py
from core.harness import AgentHarness
from core.prompts import SYSTEM_PROMPT
from rich.console import Console

console = Console()

API_KEY = "sk-ws-xxxxxxxxxxxxxxxxxxxxxxxx" # 记得换成你的真实 API Key！
BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
MODEL_NAME = "qwen-max"

# 初始化 Harness（不再传入 tools 列表，Harness 内部会去读取 config.yaml）
harness = AgentHarness(
    model_name=MODEL_NAME,
    api_key=API_KEY,
    base_url=BASE_URL,
    system_prompt=SYSTEM_PROMPT
)

# 供 main.py 调用的接口
def process_user_input(user_input):
    try:
        # 这里加一个炫酷的转圈
        with console.status(f"[bold cyan]Harness 引擎正在运转...[/bold cyan]", spinner="dots"):
            result = harness.run(user_input)
        return result
    except Exception as e:
        return f"❌ 运行失败: {str(e)}"