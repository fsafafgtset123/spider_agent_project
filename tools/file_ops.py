import os

def read_file(filepath):
    """读取本地文件内容"""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return f.read()
    except Exception as e:
        return f"读取失败: {str(e)}"

def write_file(filepath, content):
    """写入内容到本地文件"""
    try:
        # 确保目录存在
        os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)
        return f"✅ 成功写入文件: {filepath}"
    except Exception as e:
        return f"写入失败: {str(e)}"