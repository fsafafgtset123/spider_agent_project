import requests
from bs4 import BeautifulSoup
from urllib.parse import quote
import concurrent.futures

# ⚠️ 你的博查 API Key (去 bochaai.com 注册，每个月有免费额度)
# 推送到 GitHub 前记得替换成假的，防止泄露！
BOCHA_API_KEY = "sk-62fad1cfc1684cec9ff47e67302d4a4c" 

def search_bing(query):
    """Bing 搜索"""
    url = f"https://www.bing.com/search?q={quote(query)}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    try:
        response = requests.get(url, headers=headers, timeout=5)
        soup = BeautifulSoup(response.text, 'html.parser')
        results = soup.find_all('li', class_='b_algo')
        output = ""
        for res in results[:2]: 
            title_tag = res.find('h2')
            title = title_tag.text.strip() if title_tag else ""
            snippet_tag = res.find('p')
            snippet = snippet_tag.text.strip() if snippet_tag else ""
            if title:
                output += f"标题: {title}\n摘要: {snippet}\n"
        return output
    except Exception:
        return ""

def search_baidu(query):
    """百度搜索 (反爬极严，大概率抓不到，作为备用)"""
    url = f"https://www.baidu.com/s?wd={quote(query)}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    try:
        response = requests.get(url, headers=headers, timeout=5)
        soup = BeautifulSoup(response.text, 'html.parser')
        results = soup.find_all('div', class_='result') 
        output = ""
        for res in results[:2]:
            title_tag = res.find('h3')
            title = title_tag.text.strip() if title_tag else ""
            snippet = res.text.strip().replace('\n', ' ')[:100] 
            if title:
                output += f"标题: {title}\n摘要: {snippet}...\n"
        return output
    except Exception:
        return ""

def search_so360(query):
    """360 搜索 (极其稳定，爬虫友好，经常能搜到贴吧和论坛的深层内容)"""
    url = f"https://www.so.com/s?q={quote(query)}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    try:
        response = requests.get(url, headers=headers, timeout=5)
        soup = BeautifulSoup(response.text, 'html.parser')
        results = soup.find_all('li', class_='res-list') 
        output = ""
        for res in results[:2]:
            title_tag = res.find('h3')
            title = title_tag.text.strip() if title_tag else ""
            # 360的摘要通常在 class 'res-desc' 里
            snippet_tag = res.find('p', class_='res-desc')
            snippet = snippet_tag.text.strip() if snippet_tag else res.text.strip()[:100]
            if title:
                output += f"标题: {title}\n摘要: {snippet}\n"
        return output
    except Exception:
        return ""

def search_bocha(query):
    """博查 (Bocha) API 搜索"""
    if "xxxxx" in BOCHA_API_KEY or not BOCHA_API_KEY:
        return ""
    
    url = "https://api.bochaai.com/v1/web-search"
    headers = {
        "Authorization": f"Bearer {BOCHA_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {"query": query, "summary": True, "count": 3}
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=10)
        response.raise_for_status()
        results = response.json().get("data", {}).get("webPages", {}).get("value", [])
        output = ""
        for r in results:
            output += f"标题: {r.get('name')}\n摘要: {r.get('snippet')}\n\n"
        return output
    except Exception:
        return ""

def perform_search(query):
    """并发执行四路搜索并聚合结果"""
    print(f"  [Search Engine] 正在启动四路并发全网搜索: {query} ...")
    
    # 启用线程池并发执行四个任务
    with concurrent.futures.ThreadPoolExecutor() as executor:
        future_bocha = executor.submit(search_bocha, query)
        future_bing = executor.submit(search_bing, query)
        future_so360 = executor.submit(search_so360, query)
        future_baidu = executor.submit(search_baidu, query)
        
        res_bocha = future_bocha.result()
        res_bing = future_bing.result()
        res_so360 = future_so360.result()
        res_baidu = future_baidu.result()

    final_output = f"🔍 关于 '{query}' 的全平台综合搜索结果：\n\n"
    
    # 按结果质量优先级拼装
    if res_bocha:
        final_output += f"【博查高质量 API 结果】\n{res_bocha}\n"
    if res_bing:
        final_output += f"【Bing 网页爬虫结果】\n{res_bing}\n"
    if res_so360:
        final_output += f"【360 网页爬虫结果】\n{res_so360}\n"
    if res_baidu:
        final_output += f"【百度网页爬虫结果】\n{res_baidu}\n"

    # 如果全都没抓到
    if final_output == f"🔍 关于 '{query}' 的全平台综合搜索结果：\n\n":
        return "未找到任何相关信息，请尝试更换关键词。"
        
    return final_output