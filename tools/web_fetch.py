import requests

def fetch_page(url):
    try:
        # 这里写真正的 requests 抓取逻辑
        response = requests.get(url, timeout=5)
        response.raise_for_status()  # 如果状态码不是200，抛出异常
        return f"✅ 成功抓取！网页前200个字符：\n{response.text[:200]}..."
    except Exception as e:
        return f"❌ 抓取失败: {str(e)}"