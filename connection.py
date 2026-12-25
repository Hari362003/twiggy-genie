"""Provider transport and display-safe errors. Never log headers or response bodies."""

import os
import socket
import ssl

import httpx

import gemini_api


def client(url):
    remote = httpx.URL(url).host not in {"localhost", "127.0.0.1", "::1"}
    return httpx.AsyncClient(
        timeout=httpx.Timeout(60, connect=15),
        trust_env=remote and os.getenv("TWIGGY_DIRECT") != "1",
        verify=ssl.create_default_context() if remote else True,
    )


def explain(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        hint = {
            400: "Check the API key and request format.",
            401: "Check the API key.",
            403: "Check API permissions and network access.",
            404: "Check the model ID and endpoint.",
            429: "Check rate limits and available quota.",
        }.get(status, "Check provider availability.")
        return f"HTTP {status}. {hint}"
    if isinstance(exc, httpx.ConnectTimeout):
        return "Connection timed out. Check network and proxy access to the provider."
    if isinstance(exc, httpx.ReadTimeout):
        return "The model did not respond within 60 seconds. Try a shorter request."
    if isinstance(exc, httpx.ProxyError):
        return "Proxy connection failed. Check your proxy settings."
    if isinstance(exc, httpx.TimeoutException):
        return "Model request timed out."
    if isinstance(exc, httpx.LocalProtocolError):
        return "Invalid request header. Re-enter the API key without quotes or line breaks."
    if isinstance(exc, httpx.RemoteProtocolError):
        return "The remote connection closed unexpectedly. Check the network or proxy."
    if "CERTIFICATE_VERIFY_FAILED" in str(exc):
        return "TLS certificate verification failed. Check system time and trusted certificates."
    cause = exc
    while cause:
        if isinstance(cause, socket.gaierror):
            return "DNS lookup failed. Check name resolution for the model host."
        if isinstance(cause, ssl.SSLError):
            return "TLS handshake failed. Check system time and trusted certificates."
        cause = cause.__cause__
    return f"{type(exc).__name__}. Check provider connectivity and proxy configuration."


async def check(model, key):
    url = gemini_api.endpoint(model)
    print("Testing Gemini", model, "with a short generation request.")
    try:
        async with client(url) as http:
            r = await http.post(
                url,
                headers={"x-goog-api-key": key},
                json={
                    "contents": [
                        {"role": "user", "parts": [{"text": "Reply only OK."}]}
                    ]
                },
            )
            if r.status_code == 404:
                print(
                    explain(
                        httpx.HTTPStatusError("model", request=r.request, response=r)
                    )
                )
                listing = await http.get(
                    gemini_api.BASE.rstrip("/"),
                    params={"pageSize": 100},
                    headers={"x-goog-api-key": key},
                )
                listing.raise_for_status()
                names = [
                    m["name"].removeprefix("models/")
                    for m in listing.json().get("models", [])
                    if "generateContent" in m.get("supportedGenerationMethods", [])
                    and "flash" in m["name"]
                ]
                if names:
                    print("Listed Flash models:", ", ".join(names[:10]))
                return False
            r.raise_for_status()
            if not r.json().get("candidates"):
                print("Google responded without a generated candidate.")
                return False
            print("Gemini generation succeeded.")
            return True
    except httpx.HTTPError as exc:
        print(explain(exc))
    except (OSError, ValueError, ImportError, UnicodeError):
        print(
            "Check proxy configuration, certificates, dependencies and key formatting."
        )
    return False
