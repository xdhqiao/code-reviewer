import requests
print(requests.post("http://localhost:11434/api/chat",
    json={"model":"deepseek-coder","messages":[{"role":"user","content":"Hello"}]}).text)

print(requests.post("http://127.0.0.1:9000/review/diff", json={"base":"origin/main"}).text)
