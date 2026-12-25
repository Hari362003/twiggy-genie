"""Provider-specific translation. Credentials stay on the server."""

import json
from urllib.parse import urlsplit

import gemini_api

ANTHROPIC = "https://api.anthropic.com/v1/messages"
ENDPOINTS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "anthropic": ANTHROPIC,
    "deepseek": "https://api.deepseek.com/chat/completions",
    "mistral": "https://api.mistral.ai/v1/chat/completions",
    "ollama": "http://127.0.0.1:11434/v1/chat/completions",
    "local": "http://127.0.0.1:8089/v1/chat/completions",
}


def checked_url(url, local=False):
    parts = urlsplit(url)
    loop = parts.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not parts.hostname
        or parts.username
        or parts.password
        or parts.fragment
        or parts.query
    ):
        raise ValueError("Provide an endpoint without credentials, query or fragment.")
    if local and not loop:
        raise ValueError("Use a loopback endpoint for local inference.")
    if parts.scheme != "https" and not (loop and parts.scheme == "http"):
        raise ValueError("Use HTTPS for remote APIs.")
    return url


def first_call(parts, is_call):
    """Drop later parallel calls. Every replayed call needs a result, and we run one."""
    kept, found = [], False
    for part in parts:
        if is_call(part):
            if found:
                continue
            found = True
        kept.append(part)
    return kept


def encode(url, key, body):
    if url.startswith(gemini_api.BASE):
        return {"x-goog-api-key": key}, gemini_api.request(body)
    if url == ANTHROPIC:
        data = {
            "model": body["model"],
            "messages": [],
            "max_tokens": body.get("max_completion_tokens", 512),
        }
        for m in body["messages"]:
            if m["role"] == "system":
                data["system"] = m["content"]
            elif m["role"] == "tool":
                data["messages"].append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": m["tool_call_id"],
                                "content": m["content"],
                            }
                        ],
                    }
                )
            elif m.get("tool_calls"):
                data["messages"].append(
                    {
                        "role": "assistant",
                        "content": m["tool_calls"][0]["original_blocks"],
                    }
                )
            else:
                data["messages"].append(m)
        if body.get("tools"):
            data["tools"] = [
                {
                    "name": f["name"],
                    "description": f["description"],
                    "input_schema": f["parameters"],
                }
                for f in (t["function"] for t in body["tools"])
            ]
            data["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}, data
    if url != ENDPOINTS["openai"] and url != ENDPOINTS["local"]:
        body = dict(body)
        body.pop("parallel_tool_calls", None)
        body["max_tokens"] = body.pop("max_completion_tokens", 512)
    return ({"Authorization": "Bearer " + key} if key else {}), body


def decode(url, data):
    if url.startswith(gemini_api.BASE):
        return gemini_api.response(data)
    if url != ANTHROPIC:
        return data
    blocks = first_call(data["content"], lambda b: b["type"] == "tool_use")
    calls = [
        {
            "id": b["id"],
            "type": "function",
            "function": {"name": b["name"], "arguments": json.dumps(b["input"])},
            "original_blocks": blocks,
        }
        for b in blocks
        if b["type"] == "tool_use"
    ][:1]
    text = "".join(b["text"] for b in blocks if b["type"] == "text")
    counts = data.get("usage", {})
    usage = {
        k: counts[v]
        for k, v in [
            ("prompt_tokens", "input_tokens"),
            ("completion_tokens", "output_tokens"),
        ]
        if v in counts
    }
    return {
        "choices": [
            {
                "message": {"content": text, "tool_calls": calls},
                "finish_reason": "length"
                if data.get("stop_reason") == "max_tokens"
                else "stop",
            }
        ],
        "usage": usage,
    }
