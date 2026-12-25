"""Start Genie with one explicit provider. Never store API keys in project files."""

import argparse
import asyncio
import os
from getpass import getpass

import httpx
import uvicorn

import connection
import gemini_api
import providers
from planner import DEFAULTS


async def check(url, model, key):
    if url.startswith(gemini_api.BASE):
        return await connection.check(model, key)
    headers, body = providers.encode(
        url,
        key,
        {
            "model": model,
            "messages": [{"role": "user", "content": "Reply only OK."}],
            "max_completion_tokens": 128,
        },
    )
    try:
        async with connection.client(url) as http:
            response = await http.post(url, headers=headers, json=body)
            response.raise_for_status()
            result = providers.decode(url, response.json())
            if result["choices"][0]["message"].get("content"):
                print("Generation succeeded. Use smoke.py to check tool calls.")
                return True
            print("No generated text returned.")
    except httpx.HTTPError as exc:
        print(connection.explain(exc))
    except (ValueError, ImportError, OSError, KeyError, IndexError, TypeError):
        print("Invalid response or client configuration.")
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=["baseline", "gemini", *providers.ENDPOINTS, "custom"]
    )
    parser.add_argument("--model")
    parser.add_argument(
        "--endpoint", help="Full Chat Completions URL for custom or local"
    )
    parser.add_argument(
        "--rpm",
        type=int,
        help="Requests per minute. Gemini defaults to 4 as a precaution.",
    )
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--guided", action="store_true")
    parser.add_argument(
        "--check", action="store_true", help="Run a short real generation and exit"
    )
    args = parser.parse_args()
    mode = args.mode
    if args.endpoint and mode not in {"custom", "local", "ollama"}:
        parser.error("Use custom for your own endpoint.")
    if args.rpm is not None and args.rpm < 1:
        parser.error("--rpm must be positive")
    if mode == "anthropic" and args.guided:
        parser.error("Use native tool calling without --guided for Anthropic.")
    os.environ.update(
        LLM_PROVIDER=mode,
        LLM_COMPACT=str(int(args.compact)),
        LLM_GUIDED=str(int(args.guided)),
        MCP_URL="http://127.0.0.1:8000/mcp",
        LLM_RPM=str(args.rpm or (4 if mode == "gemini" else 0)),
    )
    if mode == "baseline":
        if args.check:
            parser.error("Baseline has no model to check.")
        keys = [name.upper() + "_API_KEY" for name in DEFAULTS]
        for name in ("LLM_KEY", "LLM_MODEL", "LLM_URL", *keys):
            os.environ.pop(name, None)
    else:
        model = args.model or {**DEFAULTS, "local": "qwen-local"}.get(mode)
        if not model:
            parser.error("Supply --model using your provider's exact model ID.")
        local = mode in {"local", "ollama"}
        try:
            url = (
                gemini_api.endpoint(model)
                if mode == "gemini"
                else providers.checked_url(
                    args.endpoint or providers.ENDPOINTS.get(mode, ""), local
                )
            )
        except ValueError as e:
            parser.error(str(e))
        key = ""
        if not local:
            env = mode.upper() + "_API_KEY"
            print("Provider endpoint:", url)
            key = (os.getenv(env) or getpass(f"{env} (hidden): ")).strip()
            if not key:
                parser.error("No API key supplied.")
        if args.check:
            raise SystemExit(0 if asyncio.run(check(url, model, key)) else 1)
        os.environ.update(LLM_MODEL=model, LLM_URL=url, LLM_KEY=key)
    print("Genie mode:", mode, os.getenv("LLM_MODEL", ""))
    uvicorn.run("app:app", host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
