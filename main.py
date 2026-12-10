from core.agent import process_user_input
from rich.console import Console
from rich.panel import Panel

console = Console()

def start_chat():
    # 打印一个非常炫酷的欢迎界面
    welcome_text = """
    [bold green]🤖 智能爬虫 Agent 已启动！[/bold green]
    
    [dim]支持的命令示例：[/dim]
    [cyan]- 帮我搜一下今年国庆节放假安排[/cyan]
    [cyan]- 抓取一下 https://www.baidu.com 的内容[/cyan]
    [dim]输入 'exit' 退出程序[/dim]
    """
    console.print(Panel(welcome_text, title="[bold magenta]System Ready[/bold magenta]", border_style="green"))
    
    while True:
        try:
            # 用户输入
            user_input = console.input("\n[bold blue]你: [/bold blue]")
            
            if user_input.lower() == 'exit':
                console.print("[bold red]Agent: 再见！[/bold red]")
                break
            
            if not user_input.strip():
                continue
                
            # 处理输入并显示回复
            response = process_user_input(user_input)
            console.print(Panel(response, title="[bold green]Agent 回复[/bold green]", border_style="magenta"))
                
        except KeyboardInterrupt:
            console.print("\n[bold red]Agent: 已强制退出。[/bold red]")
            break

if __name__ == "__main__":
    start_chat()