"""Translate the internal tool loop to Gemini generateContent requests."""

import json
import re

BASE = "https://generativelanguage.googleapis.com/v1beta/models/"
DEFAULT = "gemini-3.8-flash"


def endpoint(model):
    if not re.fullmatch(r"gemini-[a-zA-Z0-9.-]+", model):
        raise ValueError("Use a Gemini model ID without the models/ prefix")
    return BASE + model + ":generateContent"


def parameters(schema):
    if "anyOf" in schema:
        schema = next(s for s in schema["anyOf"] if s.get("type") != "null")
    out = {
        k: schema[k]
        for k in ("type", "description", "required", "enum", "minimum", "maximum")
        if k in schema
    }
    if "items" in schema:
        out["items"] = parameters(schema["items"])
    if "properties" in schema:
        out["properties"] = {k: parameters(v) for k, v in schema["properties"].items()}
    return out


def request(body):
    data = {"contents": []}
    for m in body["messages"]:
        if m["role"] == "system":
            data["systemInstruction"] = {"parts": [{"text": m["content"]}]}
        elif m.get("tool_calls"):
            # Replay the original model content with opaque signatures unchanged.
            original = m["tool_calls"][0]["gemini_content"]
            data["contents"].append(original)
        elif m["role"] == "tool":
            fn = next(
                p["functionCall"] for p in original["parts"] if "functionCall" in p
            )
            result = {"name": fn["name"], "response": json.loads(m["content"])}
            if fn.get("id"):
                result["id"] = fn["id"]
            data["contents"].append(
                {"role": "user", "parts": [{"functionResponse": result}]}
            )
        else:
            data["contents"].append(
                {
                    "role": "model" if m["role"] == "assistant" else "user",
                    "parts": [{"text": m["content"]}],
                }
            )
    if body.get("tools"):
        declarations = []
        for tool in body["tools"]:
            f = tool["function"]
            decl = {"name": f["name"], "description": f["description"]}
            if f["parameters"].get("properties"):
                decl["parameters"] = parameters(f["parameters"])
            declarations.append(decl)
        data["tools"] = [{"functionDeclarations": declarations}]
    if "response_format" in body:
        data["generationConfig"] = {
            "responseMimeType": "application/json",
            "responseJsonSchema": body["response_format"]["json_schema"]["schema"],
        }
    return data


def response(data):
    candidate = data["candidates"][0]
    content = dict(candidate.get("content", {}))
    # The controller runs one call per step, so later parallel calls are not replayed.
    parts, found = [], False
    for part in content.get("parts", []):
        if "functionCall" in part:
            if found:
                continue
            found = True
        parts.append(part)
    if parts:
        content["parts"] = parts
    calls = []
    texts = []
    for part in parts:
        if "functionCall" in part:
            fn = part["functionCall"]
            calls.append(
                {
                    "id": fn.get("id") or "gemini_call",
                    "type": "function",
                    "function": {
                        "name": fn["name"],
                        "arguments": json.dumps(fn.get("args", {})),
                    },
                    "gemini_content": content,
                }
            )
        elif not part.get("thought") and part.get("text"):
            texts.append(part["text"])
    usage = data.get("usageMetadata", {})
    counts = {}
    if "promptTokenCount" in usage and "totalTokenCount" in usage:
        counts = {
            "prompt_tokens": usage["promptTokenCount"],
            "completion_tokens": max(
                0, usage["totalTokenCount"] - usage["promptTokenCount"]
            ),
        }
    return {
        "usage": counts,
        "choices": [
            {
                "finish_reason": "stop"
                if candidate.get("finishReason", "STOP") == "STOP"
                else "length",
                "message": {"content": "".join(texts), "tool_calls": calls},
            }
        ],
    }
