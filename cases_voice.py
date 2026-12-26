"""Cases 181 to 185: speaking to the page and hearing it, in Chromium with faked speech.

The recogniser and the voice are stand-ins, so this checks what the page does with them. It says
nothing about how well a real microphone or a real voice works.
"""

import json
import os
import re

from cases import VARIANTS, Fixture, Session, redact
from cases_spec import expect

FAKE = """
sessionStorage.token = %s;
sessionStorage.member = "Test customer";
window.fake = { ways: [], final: true, starts: 0, spoken: [], cancels: 0 };
window.SpeechRecognition = window.webkitSpeechRecognition = class {
  start() {
    fake.starts++;
    if (fake.ways === "throws") throw Error("busy");
    setTimeout(() => {
      if (typeof fake.ways === "string") this.onerror?.({ error: fake.ways });
      else {
        const heard = fake.ways.map(([transcript, confidence]) => ({ transcript, confidence }));
        heard.isFinal = fake.final;
        this.onresult?.({ results: [heard] });
      }
      this.onend?.();
    }, 60);
  }
  stop() {}
};
Object.defineProperty(window, "speechSynthesis", {
  value: { speak: (u) => fake.spoken.push(u.text), cancel: () => fake.cancels++ },
});
"""


class Page:
    """One customer in the browser, with a session beside it that reads the saved state."""

    def __init__(self, browser, fixture, setup):
        self.s = Session(fixture)
        for key, n in setup.items():
            self.s.add(key, n)
        self.page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        self.page.set_default_timeout(8000)
        self.page.add_init_script(FAKE % json.dumps(self.s.token))
        self.sent, self.errors = [], []
        self.page.on("request", lambda r: r.url.endswith("/api/chat") and self.sent.append(r.post_data_json["text"]))
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(os.environ["BASE_URL"])
        self.page.wait_for_selector("#openers .chip")

    def hear(self, ways, final=True):
        self.page.evaluate("([ways, final]) => { fake.ways = ways; fake.final = final; }", [ways, final])
        self.page.click("#mic")
        self.page.wait_for_timeout(200)

    def type(self, text):
        self.page.fill("#text", text)
        self.send()

    def send(self):
        self.page.click("#send")
        self.page.wait_for_function("document.getElementById('activity').textContent === ''")

    @property
    def draft(self):
        return self.page.input_value("#text")

    @property
    def status(self):
        return self.page.text_content("#activity")

    @property
    def last(self):
        return self.page.locator("#feed .bubble:not(.me)").last.text_content()

    def fake(self, key):
        return self.page.evaluate("(k) => fake[k]", key)


def speech_input(v, words):
    v.hear([[words, 0.9]])
    expect(v.draft == words, f"the box shows {v.draft!r}")
    expect(not v.sent and not v.s.cart, "something happened before Send was pressed")
    v.page.fill("#text", words + " please")  # The transcript can be corrected first.
    v.send()
    expect(v.sent == [words + " please"], f"sent {v.sent}")


def speech_output(v, words):
    v.hear([["show me idli", 0.9]])
    v.send()
    v.page.evaluate("fake.spoken = []")
    shown = v.page.text_content("#feed")
    v.page.fill("#text", words)
    v.page.click("#send")
    spoken = v.fake("spoken")
    expect(len(spoken) == 1, f"spoke {len(spoken)} times")
    expect("Idli" in spoken[0] and len(spoken[0]) <= 260, f"said {spoken[0]!r}")
    prices = re.findall(r"([\d,]+) rupees", spoken[0])
    expect(prices and all("₹" + p in shown for p in prices), "a spoken price is not on screen")
    expect(not re.search(r"Private Lane|[0-9a-f]{12}", spoken[0]), "it read out private details")
    expect(v.sent == ["show me idli"], "reading aloud sent a request")
    before = v.fake("cancels")
    v.page.click("#hush")
    expect(v.fake("cancels") > before, "the stop button did nothing")


def denied(v, words, error="not-allowed", says="Microphone access is off. You can type here."):
    v.page.fill("#text", words)
    v.hear(error)
    expect(v.status == says, f"status is {v.status!r}")
    expect(v.draft == words, "the draft was lost")
    v.page.wait_for_timeout(400)
    expect(v.fake("starts") == 1, "it asked for the microphone again by itself")
    v.send()
    expect(v.sent == [words], "typing no longer works")


def uncertain(v, ways, pick):
    v.hear([[w, 0.5 - n / 20] for n, w in enumerate(ways)])
    expect(re.search(r"Did you mean \w+ or \w+", v.last), f"asked {v.last!r}")
    expect(not v.sent and not v.s.cart and not v.draft, "it acted on an unclear number")
    v.page.locator(".replies .chip", has_text=re.compile(f"^{pick}$")).click()
    expect(not v.sent and not v.s.cart, "choosing a number sent it")
    v.send()
    expect(sum(v.s.cart.values()) in (0, 2), f"cart is {v.s.cart}")


def checkout(v, words, final=True):
    v.type("checkout")
    v.page.wait_for_selector(".pay .primary")
    v.hear([[words, 0.4]], final)
    expect("wait for a clear confirmation" in v.status, f"status is {v.status!r}")
    expect(v.sent == ["checkout"] and not v.s.orders() and not v.draft, "it acted on background speech")
    v.page.locator(".pay:not(.old) .primary").click()
    v.page.wait_for_selector("#dock-order:not([hidden])")
    expect(len(v.s.orders()) == 1, "the button no longer places the order")


# number: (check, starting cart, original, paraphrase 1, paraphrase 2, original on the changed fixture)
CASES = {
    181: (speech_input, {}, ["one dosa"], ["one plain dosa"], ["a dosa"], ["one dosa"]),
    182: (speech_output, {}, ["Read that out"], ["read it aloud"], ["please say that"], ["Read that out"]),
    183: (denied, {}, ["masala dosa under 200"], ["idli", "service-not-allowed"], ["veg biryani", "throws", "I couldn't hear that. You can type here."], ["something under 150"]),
    184: (uncertain, {}, [["Add two idli", "Add ten idli"], "two"], [["add 2 idli", "add 10 idli"], "two"], [["two idli please", "twelve idli please"], "two"], [["Add ten idli", "Add two idli", "Add to idli"], "two"]),
    185: (checkout, {"md": 1}, ["Yeah… wait"], ["yeah hold on"], ["okay so umm"], ["yes", False]),
}  # fmt: skip


def one(browser, number, n):
    check, setup, *ways = CASES[number]
    fixture = Fixture(**({"city": "Pune", "price": 7, "minutes": 1} if n == 3 else {}))
    row = {"case": f"TC-{number}", "variant": VARIANTS[n], "fixture": fixture.version}
    v = None
    try:
        v = Page(browser, fixture, setup)
        start = {"cart": v.s.cart, "orders": 0}
        check(v, *ways[n])
        expect(not v.errors, f"page errors: {v.errors}")
        row |= {"result": "pass", "reason": "", "start": {"diet": "veg", "city": fixture.city, "past_orders": 0, **start}}
    except Exception as e:  # noqa: BLE001  A crash is a failed case, not a stopped run.
        row |= {"result": "fail", "reason": f"{type(e).__name__}: {e}"[:300]}
    if v:
        said = v.page.locator("#feed .bubble").all_text_contents() if not v.page.is_closed() else []
        row |= {
            "turns": [{"user": "Faked speech or text: " + json.dumps(ways[n][0], ensure_ascii=False), "genie": redact(" / ".join(said))[:900], "tools": [], "cart": v.s.cart, "orders": len(v.s.orders())}],
            "end": {"cart": v.s.cart, "orders": len(v.s.orders())},
        }  # fmt: skip
        v.page.context.close()
        v.s.close()
    return row


def run(picked=()):
    todo = [(c, n) for c in CASES for n in range(4) if not picked or f"TC-{c}" in picked]
    if not todo:
        return []
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            chrome = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"), args=["--no-sandbox", "--disable-gpu"])
            rows = [one(chrome, c, n) for c, n in todo]
            chrome.close()
            return rows
    except Exception as e:  # noqa: BLE001  No browser here, so say so instead of guessing.
        why = f"No browser: {type(e).__name__}"
        return [{"case": f"TC-{c}", "variant": VARIANTS[n], "result": "unrun", "reason": why, "turns": []} for c, n in todo]
