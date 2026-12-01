import json
import os
import urllib.request

AI_URL = "https://openrouter.ai/api/v1/chat/completions"


def ask_model(prompt: str) -> str:
    body = json.dumps({"model": "some/model", "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(
        AI_URL, data=body, headers={"Authorization": f"Bearer {os.environ['AI_KEY']}", "Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())["choices"][0]["message"]["content"]
