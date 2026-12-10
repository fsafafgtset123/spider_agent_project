import json
import importlib
import yaml
from openai import OpenAI

class AgentHarness:
    def __init__(self, model_name, api_key, base_url, system_prompt, config_path="core/config.yaml"):
        self.client = OpenAI(api_key=api_key, base_url=base_url)
        self.model_name = model_name
        self.system_prompt = system_prompt
        
        # 读取配置，动态加载工具
        self.tools_schema, self.tool_functions = self._load_tools(config_path)

    def _load_tools(self, config_path):
        with open(config_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
            
        tool_functions = {}
        tools_schema = []
        
        for t in config['tools']:
            # 动态导入模块 (例如 tools.web_search)
            module = importlib.import_module(t['module'])
            # 动态获取函数 (例如 perform_search)
            func = getattr(module, t['function'])
            tool_functions[t['name']] = func
            
            # 构造给大模型看的 Schema
            if t['name'] == 'perform_search':
                tools_schema.append({
                    "type": "function",
                    "function": {
                        "name": "perform_search",
                        "description": "当需要搜索最新信息时调用",
                        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}
                    }
                })
            elif t['name'] == 'fetch_page':
                tools_schema.append({
                    "type": "function",
                    "function": {
                        "name": "fetch_page",
                        "description": "当需要获取特定网页的详细内容时调用",
                        "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}
                    }
                })
                
        return tools_schema, tool_functions

    def run(self, user_input, max_steps=3):
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": user_input}
        ]
        
        for step in range(max_steps):
            response = self.client.chat.completions.create(
                model=self.model_name,
                messages=messages,
                tools=self.tools_schema,
                tool_choice="auto"
            )
            response_message = response.choices[0].message
            
            if response_message.tool_calls:
                messages.append(response_message.model_dump())
                
                for tool_call in response_message.tool_calls:
                    function_name = tool_call.function.name
                    function_args = json.loads(tool_call.function.arguments)
                    
                    print(f"  [Harness] 执行工具: {function_name}({function_args})")
                    
                    # 从字典中获取动态加载的函数并执行
                    if function_name in self.tool_functions:
                        tool_output = self.tool_functions[function_name](**function_args)
                    else:
                        tool_output = "未知工具"
                        
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "name": function_name,
                        "content": str(tool_output)
                    })
            else:
                return response_message.content
                
        # 超过最大步数，强制收手
        final_response = self.client.chat.completions.create(
            model=self.model_name,
            messages=messages,
            tools=self.tools_schema,
            tool_choice="none"
        )
        return final_response.choices[0].message.content