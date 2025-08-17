# reviewer.py
import os
import re
import json
import requests
import lizard
import ast
from pathlib import Path
from typing import List, Dict, Any, Set
from concurrent.futures import ThreadPoolExecutor, as_completed
from call_ollama_safe import call_ollama

DEEPSEEK_API_URL = os.getenv("DEEPSEEK_API_URL", "http://localhost:11434/api/chat")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-coder")
PROMPT_CHAR_LIMIT = int(os.getenv("PROMPT_CHAR_LIMIT", "14000"))
MAX_WORKERS = int(os.getenv("MAX_WORKERS", "4"))
SYSTEM_INSTRUCTION = os.getenv("SYSTEM_INSTRUCTION", (
    "你是一个专业、严格的代码审查助手。对传入的函数/模块级代码给出："
    "1) 潜在 bug 或逻辑错误；2) 性能问题；3) 安全隐患；4) 可读性/风格改进；"
    "5) 测试建议。请尽量以 JSON 输出：{file, function, issues:[{description,severity}], suggestions:[]}"
))

_hunk_re = re.compile(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")

def git_changed_files(base: str = "origin/main") -> List[str]:
    try:
        import subprocess
        out = subprocess.check_output(["git", "diff", "--name-only", f"{base}...HEAD"])
        return [p.strip() for p in out.decode().splitlines() if p.strip()]
    except Exception:
        return []

def parse_changed_lines_from_diff(file_path: str, base: str = "origin/main") -> Set[int]:
    import subprocess
    try:
        out = subprocess.check_output(["git", "diff", f"{base}...HEAD", "--", file_path])
    except subprocess.CalledProcessError as e:
        out = e.output
    text = out.decode(errors="ignore")
    lines = set()
    for m in _hunk_re.finditer(text):
        start = int(m.group(1))
        cnt = int(m.group(2) or "1")
        for ln in range(start, start + cnt):
            lines.add(ln)
    return lines

def extract_funcs_with_lizard(path: Path) -> List[Dict[str, Any]]:
    res = []
    ana = lizard.analyze_file(str(path))
    for f in ana.function_list:
        res.append({
            "name": f.name,
            "long_name": getattr(f, "long_name", f.name),
            "start_line": f.start_line,
            "end_line": f.end_line,
            "nloc": f.length,
            "cyclomatic_complexity": f.cyclomatic_complexity,
            "source": read_snippet(path, f.start_line, f.end_line),
            "path": str(path),
            "language": getattr(f, "language", path.suffix.lstrip("."))
        })
    return res

def extract_python_funcs_ast(path: Path) -> Dict[int, Dict[str, Any]]:
    src = path.read_text(encoding="utf-8", errors="ignore")
    tree = ast.parse(src)
    mapping = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = getattr(node, "lineno", None)
            end = getattr(node, "end_lineno", start)
            name = getattr(node, "name", "<class>")
            srcseg = ast.get_source_segment(src, node) or read_snippet(path, start, end)
            mapping[start] = {"name": name, "start_line": start, "end_line": end, "source": srcseg}
    return mapping

def read_snippet(path: Path, s: int, e: int) -> str:
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    if s <= 0:
        s = 1
    return "\n".join(lines[s-1:e])

def functions_covering_changed_lines(funcs: List[Dict[str, Any]], changed_lines: Set[int]) -> List[Dict[str, Any]]:
    out = []
    for f in funcs:
        rng = set(range(f["start_line"], f["end_line"] + 1))
        if rng & changed_lines:
            out.append(f)
    return out

def build_prompt(file_meta: Dict[str, Any], funcs: List[Dict[str, Any]]) -> str:
    header = f"File: {file_meta['path']}\nFunctions: {len(funcs)}\n"
    body = ""
    for f in funcs:
        body += f"\n---\nFunction: {f.get('name')}\nSignature lines: {f.get('start_line')}-{f.get('end_line')}\n"
        if f.get("cyclomatic_complexity") is not None:
            body += f"Cyclomatic Complexity: {f['cyclomatic_complexity']}\n"
        if f.get("nloc") is not None:
            body += f"Lines of Code: {f['nloc']}\n"
        body += "Source:\n```" + (f.get("language") or "") + "\n"
        body += (f.get("source") or "") + "\n```\n"
    return header + body

def chunk_by_limit(items: List[Dict[str, Any]], limit: int = PROMPT_CHAR_LIMIT) -> List[List[Dict[str, Any]]]:
    chunks = []
    cur, cur_len = [], 0
    for it in items:
        l = len(it.get("source", "")) + 200
        if cur and cur_len + l > limit:
            chunks.append(cur)
            cur, cur_len = [], 0
        cur.append(it)
        cur_len += l
    if cur:
        chunks.append(cur)
    return chunks

# def call_ollama_chat(prompt: str, timeout: int = 300) -> Dict[str, Any]:
#     payload = {
#         "model": DEEPSEEK_MODEL,
#         "messages": [
#             {"role": "system", "content": SYSTEM_INSTRUCTION},
#             {"role": "user", "content": prompt}
#         ],
#         "temperature": 0.1
#     }
#     resp = requests.post(DEEPSEEK_API_URL, json=payload, timeout=timeout)
#     resp.raise_for_status()
#     data = resp.json()
#     choice = (data.get("choices") or [{}])[0]
#     content = (choice.get("message") or {}).get("content") or choice.get("text") or ""
#     return {"raw": data, "text": content}


def call_ollama_chat(prompt: str, timeout: int = 300) -> dict:
    messages = [
        {"role": "system", "content": SYSTEM_INSTRUCTION},
        {"role": "user", "content": prompt}
    ]
    text = call_ollama(messages)  # call_ollama 返回完整拼接后的字符串
    return {"raw": None, "text": text}

def review_file_changed_funcs(path: Path, base: str = "origin/main") -> Dict[str, Any]:
    changed = parse_changed_lines_from_diff(str(path), base=base)
    funcs = extract_funcs_with_lizard(path)
    targeted = functions_covering_changed_lines(funcs, changed)
    # enrich python signatures
    if path.suffix == ".py":
        py_map = extract_python_funcs_ast(path)
        for f in targeted:
            m = py_map.get(f["start_line"])
            if m:
                f["source"] = m["source"]
    chunks = chunk_by_limit(targeted)
    reports = []
    for ch in chunks:
        prompt = build_prompt({"path": str(path)}, ch)
        resp = call_ollama_chat(prompt)
        reports.append({"chunk_size": len(ch), "response": resp["text"], "raw": resp["raw"]})
    md = assemble_markdown(str(path), targeted, reports)
    return {"file": str(path), "functions_count": len(targeted), "chunks": len(chunks), "reports": reports, "markdown": md}

def assemble_markdown(path: str, funcs: List[Dict[str, Any]], reports: List[Dict[str, Any]]) -> str:
    md = [f"# AI Review {path}\nTotal functions: {len(funcs)}\n"]
    for i, r in enumerate(reports):
        md.append(f"## Chunk {i+1} (functions: {r['chunk_size']})\n")
        md.append("```\n")
        md.append(r["response"].strip() + "\n")
        md.append("```\n")
    return "\n".join(md)

def review_files(file_paths: List[str], base: str = "origin/main") -> Dict[str, Any]:
    results = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as exe:
        futures = {exe.submit(review_file_changed_funcs, Path(fp), base): fp for fp in file_paths if Path(fp).exists()}
        for fut in as_completed(futures):
            key = futures[fut]
            try:
                results[key] = fut.result()
            except Exception as e:
                results[key] = {"error": str(e)}
    return results

if __name__ == "__main__":
    import sys
    files = sys.argv[1:] or []
    out = review_files(files)
    print(json.dumps(out, indent=2, ensure_ascii=False))
