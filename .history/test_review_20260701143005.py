# 用法示例 3 — 在脚本里调用 Review Agent（本地函数层面）
# test_review.py
import json
from reviewer import review_files

files = ["./main.py"]                     # 要审查的文件路径列表
out = review_files(files, base="origin/main")
print(json.dumps(out, indent=2, ensure_ascii=False))

# 运行
# python test_review.py




StackM_info.Core0UserStack_usage = 10.0 %
StackM_info.Core1UserStack_usage = 10.0 %
StackM_info.Core2UserStack_usage = 10.0 %
StackM_info.Core3UserStack_usage = 26.0 %