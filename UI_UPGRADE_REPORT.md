# Upgrade report: interface and order editing

26 December 2026. Built on main `e75755c`. Merged as `85b13e2` and live on Railway since 26 December.

## Summary

| What was checked, rules only | Before | Now |
| --- | ---: | ---: |
| UX-01 to UX-32, acceptance tests of this upgrade | not written | 32/32, with two gaps in the data (UX-06 and UX-18, below) |
| Existing test suites (170 tests) | pass | pass |
| Browser checks: desktop, phone, group, results page | pass | pass, with the changes listed below |
| 200 development cases, 800 runs | 760 pass, 0 fail, 40 unsupported | 760 pass, 0 fail, 40 unsupported |
| 40 supplied requests | 35/40, 0 violations | 35/40, 0 violations |
| 40 supplied requests, real Gemini | 35/40, 0 violations (live, 26 Dec) | 35/40, 0 violations (live, 26 Dec) |

The same developer wrote the code and the 32 tests, so they show that the specification is covered, not how well it works for new people.

## Gap analysis

Before this upgrade, against the specification:

| Requirement | Was | Evidence | Now |
| --- | --- | --- | --- |
| First message before an address | Missing: the location form opened by itself | web/client.js, start-up | The message is kept while a city and area are chosen, then sent |
| Compact welcome with the message box | Partial: a large panel pushed the box down | web/index.html | Small Genie, question, message box, three starters |
| Defaults shown as defaults | Missing | "What Genie remembers" for a new guest | "Current preferences", with "(default)" until confirmed |
| Confirmed area everywhere | Partial: the header said "Set your location" | web/client.js | Header, review and order show area and city |
| Price in its own place | Missing: one small line for everything | web/ui.js | Right-aligned, bold, never wraps |
| Rating counts | Missing, and the data has none | data/*.json: averages only | Shown when the data has one, never invented |
| Same dish name at several prices | Missing | Menu list | Grouped, lowest first, the others can be opened |
| Editable limits above results | Missing | | Price, time and spice can be changed. Diet and allergies open preferences |
| One main action at checkout | Missing: "Checkout" and "Pay" at once | web/client.js | Review order, then Place demo order. The cart offers only Edit cart |
| Natural button messages | Missing: "Checkout cart 1" | rules.py | "Review my order" |
| Readable steps | Partial: raw tool lines | | "How Genie checked", in words, with the tool call below |
| Notes for the kitchen and the delivery | Missing | | Chat and buttons, one service |
| Change a placed order | Missing: only cancel | commerce.py | Five minutes, enforced by the server |
| Phone cart | Partial: below the chat | | Pinned button and a sheet |
| MCP, Gemini, guardrails, memory, groups | Working | Existing suites | Unchanged and rerun |

## What changed

| Area | Change | Files |
| --- | --- | --- |
| Time to change an order | A fixed deadline is stored with the order. Status, deadline and estimates come from one place. | lifecycle.py |
| Changing an order | Review, then confirm. The deadline, revision, prices, stock, diet, allergies and limits are checked again inside the write. The same order is updated once. | amendments.py, amend_chat.py |
| Notes | One dish, some portions of it, the whole order or the delivery. At most 200 characters, never cut silently. A saved note ends an open review. | remarks.py, remarks_chat.py |
| Chat | "Extra spicy", "don't ring the bell", "add an idli to my order", "why this dish?", "compare two", "any price". | answers.py, rules.py, agent.py |
| Page | Cards, comparison table, menu, cart, review, note editor, order editor, tracking, phone sheet. | web/ui.js, client.js, notes.js, orders.js, index.html, *.css |
| Tests | The 32 checks with a clock that can be moved. | test_ux.py, verify.py |

The colours, fonts, logo and the eight MCP tools with their inputs are unchanged. Tool answers have extra fields.

**Existing checks changed on purpose**

- browser_test.py: a guest is no longer met by the location form, so the check now sends a message first. On a phone the cart opens as a sheet.
- cases_voice.py: on a phone a placed order shows on the pinned button first.
- cases.py and cases_spec.py: minutes in a case are what the customer is told, now with the five minutes included. Orders "accepted" or "delivered" in a case are five minutes older.
- test_features.py: one check reads the new estimate field.

## The 32 acceptance tests

`python -m unittest -v test_ux` runs them. The app runs with a synthetic menu. The order and cart in the database decide, then the page.

| ID | What was seen | Result |
| --- | --- | --- |
| UX-01 | Message kept, sent once after "Indiranagar", shown in header and review | Pass |
| UX-02 | "Vegetarian (default) · ₹500 budget (default)". Peanut kept after saving | Pass |
| UX-03 | One pick, then a table with price and time in line, cart empty | Pass |
| UX-04 | "Within 20 min" kept the price limit and the dairy allergy. "The second one" added the second card | Pass |
| UX-05 | ₹92, ₹1,999 and ₹12,345.50 end at the same edge at 320 and 1366 px. The paise were put into the page's data, because the catalogue has whole rupees | Pass |
| UX-06 | "(1 rating)", "(128 ratings)", "No ratings yet", and nothing for a missing rating | Pass, test data only |
| UX-07 | Three "Special Thali" in one group. ₹250 chosen, that dish and price in the cart | Pass |
| UX-08 | Pictures blocked: same layout. Unknown allergens are named as unknown, and blocked for someone with an allergy | Pass |
| UX-09 | Three quick taps added one. Totals agree. A failed change kept the saved number | Pass |
| UX-10 | A ₹300 dish fits "up to" and not "under". The wording is kept | Pass |
| UX-11 | One main button. The old review is refused by the server, also after Edit cart | Pass |
| UX-12 | Buttons and chat agree. No IDs or tokens in the steps | Pass |
| UX-13 | "Extra spicy" is there after a reload and in the review | Pass |
| UX-14 | Asked once which dish, only that one changed | Pass |
| UX-15 | Two lines, two notes, one edited alone | Pass |
| UX-16 | Cancel saves nothing. Save and remove work from chat, cart and review, and end the open review | Pass |
| UX-17 | Bell to delivery, packing to kitchen, no phone call invented | Pass |
| UX-18 | Allergy note refused, extra cheese explained as not available | Pass for conflict and unavailable. **Paid extras: not possible, the menu has none** |
| UX-19 | Tamil, emoji and HTML shown as text. 201 characters refused | Pass |
| UX-20 | 03:47 on two devices after 73 seconds, and still right after a reload | Pass |
| UX-21 | 04:59 saved. 05:00 and 05:01 refused. The deadline never moved | Pass |
| UX-22 | Editor open past the deadline: refused, confirmed order shown | Pass |
| UX-23 | +₹90, ₹0 and −₹120 on the same order, one entry each | Pass |
| UX-24 | ₹1,950 to ₹2,001 needed two separate confirmations | Pass |
| UX-25 | Two at the same moment: one saved, one refused. Repeating changed nothing | Pass |
| UX-26 | Cancelled and preparing orders refused with the reason | Pass |
| UX-27 | Other users and friends refused. With two orders Genie asks which | Pass |
| UX-28 | 28 + 5 = 33 minutes is not offered for 30. 25 + 5 = 30 is | Pass |
| UX-29 | Request lost: "not saved". Answer lost: the saved change was found and not sent again | Pass |
| UX-30 | 320, 360 and 390 px, nothing too wide, buttons at least 44 px. The keyboard was imitated by a shorter window | Pass |
| UX-31 | 1366×768, 1440×900 and 200% zoom, imitated by a half-size window. A whole order by keyboard | Pass |
| UX-32 | The same order by chat alone and by taps alone | Pass |

## Found by Hari on 26 December, fixed here

| Problem | Cause | Now |
| --- | --- | --- |
| "Menu" gave three dishes and no restaurants | Without a restaurant's name it was read as a dish search. Even "show all restaurants" stopped at 8 of the 18 open ones | Every open restaurant is listed, and a press opens its menu |
| "More dishes" gave the same three | Only "show more" and "another one" were known. Other wordings started again or went to the model, which searched again | Every wording brings dishes that were not shown yet, until Genie says there are no more. The rules answer it, also with a model |

"Anything else?" could also put a dish in the cart. Now it only shows dishes. Regression tests: 33 to 36 in test_ux.py. The model was a scripted stand-in.

### Changing a placed order from chat

| Hari's message, with two mild masala dosas ordered | Before | Now |
| --- | --- | --- |
| "Change my placed order to just one dosa." | Offered 2 × Masala Dosa (Large), without the note, at the same total | Offers to remove one. The other keeps its size and note, and the total halves |
| "Change the quantity of my placed order from two to one." | "How many portions should it be?" | The same offer |

The cause: "change X to Y" was always read as a swap to another dish, and only the first number of a message was used. The same check with 50 more wordings showed worse: some, such as "I only want one dosa in my order", put a dosa in a new cart. Now a message with "my order" and a dish or number is always about that order. If a dish is named that is already there, only its number changes. If the order has more dishes, Genie asks whether they stay. An answer such as "one" or "the mild one" finishes the change. Two changes in one message work too. Carts had the same fault and use the same reading now.

Tests 37 to 40 in test_ux.py cover this. It was also run on the supplied menus: 108 changes in all open Bengaluru restaurants, all correct. Changes are read by the rules, so they need no model. The fix is live since 26 December. Both messages were repeated on the live site with two mild dosas for ₹544: the offer was ₹272. The 40 requests with real Gemini gave 35/40 with 0 violations again.

## Found and fixed while testing

1. **The first message could be lost.** After choosing an area, the draft was sometimes not sent, depending on timing. It showed up once, under load. The page no longer depends on that order of events.
2. **Changing the language broke the next answer.** The new limit chips failed when Genie only repeated a list in Hindi. Case TC-147 caught it.
3. **"Under ₹300" was shown as "up to ₹299" in the cart.** The wording is now kept.
4. **The order editor was too wide at 320 px.** Fixed, and UX-30 now checks inside dialogs too.

## Migration and rollback

Nothing has to be run by hand. The first start adds:

- tables `cart_notes`, `amendments` and `order_history`
- columns `orders.edit_until`, `orders.revision` and `orders.terms`

Orders placed before the upgrade have no deadline. They keep their old progress and can't be changed. No existing row is rewritten.

Before deploying, copy the database file. To go back, deploy `e75755c` with the same database. This was tried on one database: old, new, old, new, with an order placed each time. Two things to know after going back: notes are not shown, and an order still waiting in its five minutes moves on at once.

`EDIT_SECONDS=0` turns the window off without another deploy of code. `EDIT_SECONDS` defaults to 300.

**Effect to know before merging:** a new order now stays "Placed" for five minutes, and every estimate is five minutes longer. Someone who waits for "Delivered" needs six and a half minutes instead of two. With `EDIT_SECONDS=0` it is the old timing.

## Not tested, and limits

- **Real Gemini beyond the 40 supplied requests.** Those were run once on the live site. Six of them are answered by the rules without Gemini.
- **On the live site** only this was checked: the restaurant list, more dishes, one simulated order and one change to it, the 8 MCP tools, and that an invented or reused approval is refused.
- **Real phones, real on-screen keyboards and screen readers** were not tried. Labels, focus and live regions are in place, but nobody listened to them.
- **Colour contrast** was calculated for the text colours in use: at least 5.4:1. Borders of controls are 4.0:1.
- **Ratings.** The catalogue has averages only, so customers see no counts yet.
- **Paid extras** don't exist in the catalogue. Genie says so.
- **Pictures** are the existing drawings. There are no dish photos.
- **The address of a placed order** can't be changed, because price and time were checked for it. Genie explains this.
- **Friends in a group order** can't add their own kitchen notes. The host can.
- **Payment, refunds, kitchen and rider are simulated.** A note is saved with the order and nobody reads it.
- A change goes to the same restaurant only. Another restaurant is a new order.
