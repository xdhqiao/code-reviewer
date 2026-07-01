# call_ollama_safe.py
import requests
import json
from typing import List, Dict, Any

OLLAMA_URL = "http://localhost:11434/api/chat"
MODEL = "deepseek-coder"
TIMEOUT = 300

def call_ollama_plus(messages: List[Dict[str, Any]]) -> str:
    """
    兼容 Ollama 的 streaming (ndjson) 或 非 streaming JSON 输出，
    返回拼接后的完整 assistant 内容字符串。
    """
    payload = {"model": MODEL, "messages": messages}
    # 使用 stream=True 以兼容逐行返回的情况
    resp = requests.post(OLLAMA_URL, json=payload, stream=True, timeout=TIMEOUT)
    resp.raise_for_status()

    content_parts = []
    try:
        # 逐行解析可能的 ndjson 流
        for raw in resp.iter_lines(decode_unicode=True):
            if not raw:
                continue
            # 有些实现会在最后返回一个完整 JSON（非 ndjson），尝试解析
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                # 如果不是单行 JSON（例如整个 response 是 JSON），跳出并处理后面
                continue
            # 支持不同字段位置： message.content / text
            msg = obj.get("message") or {}
            chunk = msg.get("content") or obj.get("text") or ""
            if chunk:
                content_parts.append(chunk)
            # 如果该块标记 done=true -> 可停止
            if obj.get("done") is True:
                break
    except requests.RequestException:
        pass

    # 如果没有通过流拼出内容，尝试一次性解析整个响应体（某些配置返回完整 JSON）
    if not content_parts:
        try:
            resp2 = requests.post(OLLAMA_URL, json=payload, timeout=TIMEOUT)
            resp2.raise_for_status()
            j = resp2.json()
            choice = (j.get("choices") or [{}])[0]
            content = (choice.get("message") or {}).get("content") or choice.get("text") or ""
            return content
        except Exception:
            return ""

    return "".join(content_parts)

if __name__ == "__main__":


    msgs = [{"role":"user","content":"请帮我审查下面函数：def add(a,b): return a+b"}]
    text = call_ollama(msgs)
    print(text)

    msgs = [{"role":"user","content":"Hello from test"}]
    text = call_ollama(msgs)
    print("Full assistant text:")
    print(text)
