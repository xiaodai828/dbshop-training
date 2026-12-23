"""可选的大模型调用层：兼容 OpenAI Chat Completions 协议。

配置 LLM_API_KEY（以及 LLM_BASE_URL / LLM_MODEL）后启用；未配置时上层自动退回本地规则评审。
"""
import json
import urllib.error
import urllib.request

from ..config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_TIMEOUT


def is_enabled() -> bool:
    return bool(LLM_API_KEY and LLM_BASE_URL and LLM_MODEL)


def _extract_json(text: str):
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


def chat_json(system: str, user: str, max_tokens: int = 900):
    """调用大模型并解析 JSON；失败返回 None，不向调用方抛出异常。"""
    if not is_enabled():
        return None
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    last_error = None
    for use_json_mode in (True, False):
        payload = {
            "model": LLM_MODEL,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": max_tokens,
        }
        if use_json_mode:
            payload["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(
            f"{LLM_BASE_URL}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {LLM_API_KEY}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            return _extract_json(content)
        except urllib.error.HTTPError as exc:
            last_error = f"HTTP {exc.code}"
            if exc.code in (400, 404, 422):
                continue
            break
        except Exception as exc:  # 网络异常、解析失败等
            last_error = str(exc)
            break
    print(f"[llm] 调用失败，已回退本地评审：{last_error}", flush=True)
    return None
