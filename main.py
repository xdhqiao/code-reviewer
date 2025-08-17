# main.py
import os
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import List, Optional
from pathlib import Path
from reviewer import review_files, git_changed_files

app = FastAPI(title="LLM Review Agent (Ollama DeepSeek)")

class FilesRequest(BaseModel):
    files: List[str]
    base: Optional[str] = "origin/main"

class RepoRequest(BaseModel):
    repo_path: str
    base: Optional[str] = "origin/main"

class DiffRequest(BaseModel):
    base: Optional[str] = "origin/main"

@app.post("/review/files")
def review_files_endpoint(req: FilesRequest):
    missing = [f for f in req.files if not Path(f).exists()]
    if missing:
        raise HTTPException(status_code=400, detail={"missing": missing})
    res = review_files(req.files, base=req.base)
    return res

@app.post("/review/repo")
def review_repo(req: RepoRequest):
    p = Path(req.repo_path)
    if not p.exists():
        raise HTTPException(status_code=400, detail="repo_path not found")
    exts = {".py", ".c", ".cpp", ".cc", ".h", ".hpp"}
    files = [str(f) for f in p.rglob("*") if f.suffix in exts]
    if not files:
        raise HTTPException(status_code=400, detail="no source files found")
    res = review_files(files, base=req.base)
    return res

@app.post("/review/diff")
def review_diff(req: DiffRequest):
    files = git_changed_files(base=req.base)
    if not files:
        return {"message": "no changed files"}
    # filter source files
    exts = (".py", ".c", ".cpp", ".cc", ".h", ".hpp")
    srcs = [f for f in files if f.lower().endswith(exts)]
    if not srcs:
        return {"message": "no source file changes"}
    res = review_files(srcs, base=req.base)
    return res
