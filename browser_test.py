"""Drives the real page in Chromium and checks the saved carts and orders behind it."""

import os
import re
import secrets
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

SHOTS = os.getenv("SHOTS")


def check(browser, w, h):
    page = browser.new_page(viewport=dict(width=w, height=h))
    page.set_default_timeout(15_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def fits(name):
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), name
        if SHOTS:
            page.screenshot(path=Path(SHOTS) / f"{name}-{w}.png")

    def say(text):
        page.fill("#text", text)
        page.click("#send")
        expect(page.locator("#activity")).to_have_text("")

    def saved(path):
        return page.evaluate(
            """async (path) => (await fetch("/api/" + path, {
                headers: { Authorization: "Bearer " + sessionStorage.token },
            })).json()""",
            path,
        )

    def lines():
        return {
            c["number"]: [(i["name"], i["quantity"]) for i in c["items"]]
            for c in saved("carts")["carts"]
            if c["items"]
        }

    def cart():
        """On a phone the cart is a sheet that opens from the button above the message box."""
        if w <= 800 and not page.locator("#cart-sheet").is_visible():
            page.click("#dock-cart")

    page.goto(os.environ["BASE_URL"])
    # A new visitor lands on the login page and creates an account.
    expect(page.locator("#title")).to_have_text("Welcome back")
    email, password = f"{secrets.token_hex(6)}@test.local", secrets.token_urlsafe(12)
    page.click("#tab-signup")
    page.fill("#email", email)
    page.fill("#password", password)
    page.fill("#address", "12 MG Road")
    page.check("#allergens [value=peanut]")
    fits("signup")
    page.click("#submit")
    expect(page.locator("#who")).to_have_text(email)
    expect(page.locator("#summary")).to_contain_text("No peanut")
    page.click("#account")
    # A wrong password is refused, then the right one works.
    page.fill("#email", email)
    page.fill("#password", "wrong-password")
    page.click("#submit")
    expect(page.locator("#warning")).to_contain_text("Invalid")
    page.fill("#password", password)
    page.click("#submit")
    expect(page.locator("#who")).to_have_text(email)
    page.click("#prefs-link")
    expect(page.locator("#mine [value=peanut]")).to_be_checked()
    page.fill("#budget", "1200")
    page.click("#save")
    expect(page.locator("#summary")).to_contain_text("1,200")

    # The location sits at the right end of the header and can be changed there.
    box = page.locator("#loc").bounding_box()
    assert box["x"] + box["width"] > page.locator("#account").bounding_box()["x"]
    page.click("#loc")
    page.select_option("#area", "Indiranagar")
    page.click("#deliver")
    expect(page.locator("#loc-name")).to_contain_text("Indiranagar")
    assert saved("profile")["lat"] is not None
    expect(page.locator("#near .card").first).to_be_visible()
    fits("home")

    # Asking shows restaurants side by side and adds nothing.
    say("show me something spicy")
    shown = page.locator("#feed > .shelf").last.locator(".card")
    tops = {round(shown.nth(n).bounding_box()["y"]) for n in range(3)}
    assert len(tops) == 1, tops
    assert lines() == {}
    fits("cards")
    # A card opens its menu. Dishes are added there.
    shown.first.locator(".card-main").click()
    expect(page.locator("#menu")).to_be_visible()
    name = page.locator("#menu-list .dish-name").last.text_content()
    page.fill("#menu-filter", name)
    page.locator("#menu-list .add").first.click()
    expect(page.locator("#menu-list .stepper").first).to_be_visible()
    page.locator("#menu-list .stepper").first.get_by_text("+").click()
    expect(page.locator("#menu-done")).to_contain_text("2 items")
    fits("menu")
    page.click("#menu-done")
    expect(page.locator("#count")).to_have_text("2")
    first = lines()[1]
    assert first[0][1] == 2, first

    if w <= 800:  # "View cart" opened the sheet.
        page.locator("#cart-sheet [data-close]").click()

    # Food for someone else goes to its own cart after asking about them.
    say("order gulab jamun for my mom")
    page.get_by_text("Vegetarian, no allergies", exact=True).click()
    expect(page.locator(".cart-tab", has_text="Cart 2 · Mom")).to_have_attribute(
        "aria-pressed", "true"
    )
    assert lines()[1] == first and len(lines()[2]) == 1
    assert saved("orders")["orders"] == []
    cart()
    page.locator(".cart-tab", has_text="Cart 1").click()
    expect(page.locator("#cart-title")).to_have_text("Cart 1")

    if w <= 800:
        page.locator("#cart-sheet [data-close]").click()

    # Checkout shows items, time, total and payment. Only the button places it.
    say("place the order for cart 1")
    pay = page.locator(".pay").last
    expect(pay).to_contain_text(first[0][0])
    expect(pay).to_contain_text("min")
    pay.get_by_text("Cash on delivery").click()
    fits("checkout")
    assert saved("orders")["orders"] == []
    pay.locator(".primary").click()
    expect(page.locator("#tracking")).to_contain_text("Placed")
    (order,) = saved("orders")["orders"]
    assert order["payment_method"] == "cod" and order["cart"] == 1, order
    assert list(lines()) == [2]
    fits("placed")

    # A move is understood in chat, and a cart from the old city waits.
    say("change my location to Koramangala")
    expect(page.locator("#loc-name")).to_contain_text("Koramangala")
    say("I moved to Mumbai")
    expect(page.locator("#loc-name")).to_contain_text("Mumbai")
    expect(page.locator("#checkout")).to_be_disabled()

    # People are listed, and forgotten only on request.
    page.click("#prefs-link")
    expect(page.locator("#people")).to_contain_text("Mom")
    # Short text only: the choice is saved, and the next answer has no cards.
    page.check("#plain")
    page.select_option("#spice", "mild")
    fits("memory")
    page.locator("#modal [data-close]").first.click()
    page.wait_for_timeout(300)
    assert saved("memory")["wishes"] == {"plain": True, "spice": "mild"}, saved("memory")
    shelves = page.locator("#feed > .shelf").count()
    say("show me dosa")
    assert page.locator("#feed > .shelf").count() == shelves
    expect(page.locator("#feed .bubble").last).to_contain_text("₹")

    say("take me back to Bengaluru")
    page.reload()  # A past order is offered again.
    page.get_by_text("My usual from").click()
    expect(page.locator("#items")).to_contain_text(first[0][0])
    page.click("#account")
    page.click("#guest")
    expect(page.locator("#who")).to_have_text("Guest")
    # A guest starts at the message box. The first request asks for an area, then goes on by itself.
    expect(page.locator("#location")).to_be_hidden()
    say("something under 300")
    expect(page.locator("#location")).to_be_visible()
    expect(page.locator("#text")).to_have_value("something under 300")
    fits("location")
    page.click("#deliver")
    expect(page.locator("#feed .dish-card").first).to_be_visible()
    expect(page.locator("#feed .bubble.me")).to_have_text("something under 300")
    assert not errors, errors
    page.close()
    print("Browser passed", w, h)


def group(browser):
    """A host on a laptop and two friends on phones, each in a separate browser profile."""
    base, errors = os.environ["BASE_URL"], []

    def visitor(w, h):
        page = browser.new_context(viewport=dict(width=w, height=h)).new_page()
        page.set_default_timeout(15_000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        return page

    def fits(page, name):
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), name
        if SHOTS:
            page.screenshot(path=Path(SHOTS) / f"group-{name}.png")

    host = visitor(1440, 900)
    host.goto(base)
    host.click("#guest")
    host.click("#loc")
    host.click("#deliver")
    host.locator("#near .card-main").first.click()
    host.locator("#menu-list .add").first.click()
    expect(host.locator("#menu-list .stepper").first).to_be_visible()
    host.click("#menu-group")
    host.fill("#host", "Hari")
    host.click("#group-start")
    expect(host.locator("#link")).to_have_value(re.compile("/join/"))
    fits(host, "link")
    link = host.input_value("#link")
    host.locator("#group-dialog [data-close]").click()

    def join(name, diet, allergy=""):
        page = visitor(390, 844)
        page.goto(link)
        expect(page.locator("#invite-title")).to_have_text("Order with Hari")
        page.fill("#name", name)
        page.select_option("#diet", diet)
        if allergy:
            page.check(f"#allergies [value={allergy}]")
        fits(page, "join")
        page.click("#enter")
        expect(page.locator("#who")).to_have_text(name)
        return page

    asha, ravi = join("Asha", "nonveg"), join("Ravi", "veg", "dairy")
    listed = ravi.locator("#menu-list").inner_text()
    assert "Non-veg" not in listed and "dairy" not in listed, listed
    dish = asha.locator("#menu-list .dish-name").first.text_content()
    asha.locator("#menu-list .add").first.click()
    expect(asha.locator("#mine")).to_contain_text(dish)
    asha.locator("#mine .step").last.click()
    expect(asha.locator("#mine")).to_contain_text("2 × " + dish)
    fits(asha, "friend")
    # Everyone sees it without reloading.
    expect(host.locator("#group")).to_contain_text("2 × " + dish)
    expect(ravi.locator("#others")).to_contain_text("Asha: 2 × " + dish)
    # The host shares their dish. Everyone's part adds up to the total.
    host.locator("#items").get_by_label("with everyone").click()
    expect(host.locator("#items [aria-pressed=true]")).to_be_visible()
    expect(host.locator("#group")).to_contain_text("Who owes what")
    expect(ravi.locator("#split")).to_contain_text("split between everyone")
    cart = host.evaluate("""async () => (await (await fetch("/api/carts", {
        headers: { Authorization: "Bearer " + sessionStorage.token },
    })).json()).carts.find((c) => c.group)""")
    owed = [cart["group"]["you_owe"], *[f["owes"] for f in cart["group"]["friends"]]]
    assert round(sum(owed), 2) == cart["total"] and min(owed) > 0, (owed, cart["total"])
    fits(host, "split")
    asha.reload()
    expect(asha.locator("#mine")).to_contain_text("2 × " + dish)

    # A friend's change closes an open checkout on the host's screen.
    host.click("#checkout")
    expect(host.locator(".pay").last).to_contain_text(dish + " for Asha")
    fits(host, "checkout")
    ravi.locator("#menu-list .add").first.click()
    expect(host.locator(".pay.old")).to_have_count(1)
    expect(host.locator("#feed")).to_contain_text("Check the order again")
    expect(host.locator("#tracking")).to_be_hidden()
    fits(host, "host")
    host.click("#checkout")
    pay = host.locator(".pay:not(.old)")
    expect(pay).to_contain_text("for Ravi")
    pay.locator(".primary").click()
    expect(host.locator("#activity")).to_have_text("")
    again = host.locator(".pay:not(.old) .primary")
    if again.count():  # Above the guest budget, so a second yes is asked for.
        expect(host.locator("#tracking")).to_be_hidden()
        again.click()
    expect(host.locator("#tracking")).to_contain_text("Placed")
    expect(asha.locator("#banner")).to_contain_text("Hari placed the order")
    expect(asha.locator("#menu-list .add")).to_have_count(0)
    fits(asha, "placed")
    late = visitor(390, 844)
    late.goto(link)
    expect(late.locator("#invite-title")).to_have_text("This order has been placed")
    assert not errors, errors
    print("Browser passed group")


def evaluation(browser):
    """The results page shows each run's own numbers and fits a phone."""
    for w, h in [(1440, 900), (390, 844)]:
        page = browser.new_page(viewport=dict(width=w, height=h))
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        with page.expect_response("**/eval-results") as reply:
            page.goto(os.environ["BASE_URL"] + "/evaluation")
        runs = reply.value.json()
        assert set(runs) == {"gemini", "rules"}, set(runs)
        for name, run in runs.items():
            box = page.locator("#run-" + name)
            expect(box.locator(".score strong")).to_have_text(
                f"{run['success']}/{run['evaluated']}"
            )
            expect(box.locator("dd").first).to_have_text(str(run["violations"]))
        expect(page.locator("#run-gemini")).to_contain_text("without calling Gemini")
        expect(page.locator("#run-rules")).not_to_contain_text("without calling Gemini")
        for name, title in {"rules": "Rules only", "gemini": "Real Gemini"}.items():
            page.locator("#pick button", has_text=title).click()
            expect(page.locator("#rows tr")).to_have_count(runs[name]["evaluated"])

        def fits(name):
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), f"{name} {w}"
            if SHOTS:
                page.screenshot(path=Path(SHOTS) / f"{name}-{w}.png", full_page=name == "evaluation")

        fits("evaluation")
        # The 200 development cases have their own view, and their numbers are never merged.
        with page.expect_response("**/eval-cases") as reply:
            page.click("#views [value=development]")
        cases = reply.value.json()
        now = page.locator("#dev-runs .score strong").first
        expect(now).to_have_text(f"{cases['summary']['pass']}/{cases['summary']['planned']}")
        expect(page.locator("#dev-cases .case")).to_have_count(200)
        expect(page.locator("#view-supplied")).to_be_hidden()
        page.fill("#dev-find", "TC-071")
        page.locator("#dev-cases summary").click()
        expect(page.locator(".replay")).to_have_count(4)
        fits("development")
        page.click("#views [value=independent]")
        expect(page.locator("#view-independent")).to_contain_text("not run")
        fits("independent")
        assert not errors, errors
        page.close()
    print("Browser passed evaluation")


with sync_playwright() as pw:
    chrome = pw.chromium.launch(
        executable_path=os.getenv("CHROMIUM"), args=["--no-sandbox", "--disable-gpu"]
    )
    for name, size in {"desktop": (1440, 900), "phone": (390, 844)}.items():
        if name in (sys.argv[1:] or [name]):
            check(chrome, *size)
    if "group" in (sys.argv[1:] or ["group"]):
        group(chrome)
    if "evaluation" in (sys.argv[1:] or ["evaluation"]):
        evaluation(chrome)
    chrome.close()
