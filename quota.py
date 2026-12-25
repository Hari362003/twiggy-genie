"""Pace provider inference only. Never retry checkout or MCP calls."""

import asyncio
import os
import re
import time
from collections import deque
from email.utils import parsedate_to_datetime


def guidance(response):
    delay = 0.0
    value = response.headers.get("retry-after", "")
    if value:
        try:
            delay = max(0, float(value))
        except ValueError:
            try:
                delay = max(0, parsedate_to_datetime(value).timestamp() - time.time())
            except (TypeError, ValueError, OverflowError):
                pass
    try:
        error = response.json().get("error", {})
    except (ValueError, AttributeError):
        error = {}
    if not isinstance(error, dict):
        error = {}
    for detail in error.get("details") or []:
        if not isinstance(detail, dict):
            continue
        duration = str(detail.get("retryDelay", ""))
        if re.fullmatch(r"\d+(?:\.\d+)?s", duration):
            delay = max(delay, float(duration[:-1]))
    text = re.sub("[^a-z]", "", str(error).lower())
    kind = "unknown"
    if "perday" in text or "daily" in text:
        kind = "daily"
    elif "perminute" in text:
        kind = "minute"
    return kind, delay


class Busy(Exception):
    """A person is waiting, and the provider would keep them longer than is reasonable."""


class Gate:
    """At most LLM_RPM request starts in any 60 seconds. Bursts are fine until then.

    A live chat gives up after LLM_MAX_WAIT seconds so that the rules backup can answer.
    The evaluator is patient: it waits for quota, so its score is the model's own.
    """

    def __init__(self):
        self.lock = asyncio.Lock()
        self.blocked_until = 0.0
        self.starts = deque()

    def wait(self, now, rpm):
        while self.starts and now - self.starts[0] >= 60:
            self.starts.popleft()
        window = 60.1 - (now - self.starts[-rpm]) if rpm and len(self.starts) >= rpm else 0  # fmt: skip
        return max(0, window, self.blocked_until - now)

    async def post(self, http, url, body, headers, usage):
        patient = usage.get("patient", False)
        longest = 75 if patient else float(os.getenv("LLM_MAX_WAIT", "6"))
        rpm = int(os.getenv("LLM_RPM", "0"))
        for attempt in range(2):
            async with self.lock:  # Reserve a start, then wait outside the lock.
                delay = self.wait(time.monotonic(), rpm)
                if delay > longest and not patient:
                    raise Busy("Model request limit reached. Try again in a minute.")
                self.starts.append(time.monotonic() + delay)
            if delay:
                await asyncio.sleep(delay)
            usage["requests"] = usage.get("requests", 0) + 1
            response = await http.post(url, json=body, headers=headers)
            code = response.status_code
            if code not in (429, 500, 502, 503, 504):
                return response
            kind, delay = guidance(response)
            if code != 429:
                delay = max(delay, 3)
            elif kind == "minute" and not delay:
                delay = 61
            usage.setdefault("provider_events", []).append(
                {"http": code, "scope": kind, "retry_after_s": delay}
            )
            if kind != "daily":
                self.blocked_until = max(self.blocked_until, time.monotonic() + delay)
            if attempt or kind == "daily" or not delay or delay > longest:
                return response


gate = Gate()
