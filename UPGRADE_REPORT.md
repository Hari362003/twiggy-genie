# Upgrade report: 200 cases

26 December 2026. Built on main `5bbb907`, merged as `8852c92`, and live on Railway since 26 December.

## Summary

| What was measured | Before | Now |
| --- | ---: | ---: |
| 200 development cases, 800 runs, rules only: passed | 238 (29.8%) | 760 (95.0%) |
| Failed | 550 | 0 |
| Not supported by the app | 12 | 40 |
| Passed, counting only supported runs | 30.2% | 100.0% |
| 40 supplied requests, rules only | 35/40, 0 violations | 35/40, 0 violations |
| 40 supplied requests, real Gemini | 35/40, 0 violations (25 Dec) | 35/40, 0 violations (26 Dec, live site) |
| 40 new requests by the developer, rules only, scored once | not run | 26/40 |
| 100 blind requests by an independent evaluator | not run | **Not run** |

**Read these with care.**

- The 200 cases are a regression test. The code was changed until they passed, and one developer wrote both the code and the checks. The 26/40 is the better hint of how the rules handle new sentences.
- 283 of the 550 earlier failures were about wording only: the cart, order and tool calls were right. Some checks look for features that the older version never had.
- "Not supported" went up from 12 to 40 runs because the older version answered most of those requests as if they were a food search. That counted as a failure. Now Genie says what it can't do and changes nothing.
- None of the 200-case runs used a real model. A scripted stand-in answered 15 requests, to test timeouts, bad tool calls and backup mode.

| Rules only, 200 cases | Before | Now |
| --- | ---: | ---: |
| Time per message: median, mean | 80 ms, 125 ms | 77 ms, 101 ms |
| Time per message: 95th percentile, slowest | 207 ms, 3097 ms | 190 ms, 1118 ms |
| Tool calls | 1600 | 1411 |
| Requests to the stand-in model | 24 | 15 |
| Runs that used the rules backup | 16 | 11 |
| Model cost | none, no model used | none, no model used |

Times are from one test machine running four workers. They say nothing about the live site.

## What changed

| Area | Change | Files |
| --- | --- | --- |
| Checkout | A ticket is tied to the cart, prices, address and people. A "no", an edit, a price change or a question ends it. Cancelling an order asks first. | commerce.py, rules.py, agent.py |
| Allergies | Many more ways of stating one are understood. If Genie isn't sure, it asks and blocks checkout. | nlu.py, answers.py, context.py |
| Decisions | One suggestion with a reason for "you choose". A short list when several fit. "Another one", "cheaper" and "25 minutes is okay" work on the last list. | answers.py, rules.py |
| Memory | Stated wishes, a switch for past orders, no guessing from few or cancelled orders. | account.py, store.py |
| Groups | Shared dishes, exact split, one meal for mixed diets. | groups.py, mealplan.py |
| Language | English, Hinglish, Tanglish, basic Hindi and Tamil script. | language.py |
| Weather and time | Open-Meteo when it answers, the clock when it doesn't. | weather.py |
| Voice | Review before sending, a question for unclear numbers, reading aloud with a stop button. | web/client.js |
| Evaluation page | Three separate views, a replay of every case, before and after. | report.py, web/evaluation.* |
| Tests | The 200 cases, five new regression tests in test_language.py, more browser checks. | cases*.py, test_*.py, browser_test.py |

The eight MCP tools, their required arguments, `/api/eval/token`, the catalogue, the order simulator and the 40 supplied requests are unchanged.

**Existing tests that were changed on purpose:** "surprise me" now suggests and waits for a yes. Cancelling an order now asks first. One planner test needed another sentence, because the rules now answer the old one without a model.

### Database and rollback

The first start adds two tables (`memory`, `tickets`) and one column (`groups.shared`). Nothing is removed or rewritten. To roll back, deploy `5bbb907` again with the same database. This was tested: the older version started on an upgraded database and placed an MCP test order. Wishes and splits are ignored by the older version.

## Why the backend owns confirmation

A model can misread a sentence or be talked into something by text in a menu. So it never gets the power to approve. `preview_order` saves a ticket, and `place_order` checks and uses it in the same database transaction that writes the order. This holds for the chat, the page and any outside MCP client. ARCHITECTURE.md, "Asking or acting", lists how Genie decides between asking and acting.

## Failures reproduced and fixed

1. **A late yes placed an order after a no (TC-124).** On the older version: checkout, then "No, leave it", then a delayed "yes" from another tab. The order went through, because "leave it" wasn't read as a no and the ticket stayed valid. Now a no withdraws the ticket on the server. Regression test: TC-124.
2. **"Dairy makes me sick, I am allergic" was ignored.** All 200 cases passed and this still kept a paneer dish in the cart, through to checkout. It was found by trying new sentences. Now it is saved and the dish is removed. When a sentence can't be read but names an allergen and a symptom, Genie asks and blocks checkout. Regression tests: `FreshWords` in test_language.py.
3. **"Two hundred and fifty rupees" was read as two portions with no price limit.** "₹1,500" had a similar problem. Numbers in words and with commas are now read first. Regression tests: `FreshWords`, TC-180.
4. **"Plain dosa" put a masala dosa in the cart without a word.** Now Genie says there is no plain dosa and offers the other one.

## Demonstrations

All of these were run on a local server with simulated orders. DEMO.md has the script.

| Demonstration | Result | How |
| --- | --- | --- |
| "Pick something that reaches me in 30 minutes" | One suggestion, 15 minutes, with the reason. Added only after "add it". | Chat |
| New allergy while choosing | Gluten saved. "First one" no longer adds the dabeli. | Chat |
| Edit over the limit | "Make it two" would be ₹544 against ₹300. Refused, cart unchanged. | Chat |
| Double approval | Two approvals at the same moment made one order (TC-130). | Two requests at once |
| Shared order | A host and two friends in separate browser profiles, a split that adds up to the total, a stale checkout refused, one order. | Chromium, not real phones |
| Outside MCP client | Eight tools listed, an order without a preview refused, a test order placed and tracked. | live_check.py on a local server |

## Not tested

- **The 200 cases with real Gemini.** Only the 40 supplied requests were run with it, once. Six of those 40 are answered by the rules without Gemini.
- **The live weather service.** The network here blocks it. Tests use a stand-in, and the "no weather" path.
- **A real microphone, voice, phone or GPS.** Speech was faked in Chromium.
- **Hindi and Tamil with native speakers.** The replies are templates written by the developer.
- **The independent 100-request test.** Someone who hasn't seen the code has to write it.

### Commands for the open work

```
python run.py gemini --check                    # needs GEMINI_API_KEY
python run.py gemini                            # then, in a second terminal:
python evaluate.py --output evaluation-llm.json
python verify.py --browser                      # every suite, desktop and phone
python cases.py                                 # the 200 cases
docker build -t twiggy-genie .
```

Environment variables: `GEMINI_API_KEY`, `LLM_MODEL`, `LLM_RPM`, `TOOL_TIMEOUT` (new), `WEATHER` (new, 0 turns it off), `WEATHER_URL` (new), `EVAL_ENABLED`, `TWIGGY_DB`.

## Choices to check

- "300 ke andar" and "within 300" allow exactly ₹300. "Under 300" does not. The specification reads both as below ₹300, but an existing test fixes the first meaning.
- TC-022 uses a cancelled order, because the simulator has no failed orders.
- Fees are always ₹0, because the data has none.
- The blind set, real voice and real weather are reported as not run, not as passes.

## Risks and readiness

The money and safety rules are enforced on the server and held in every check. The weak point is language in rules-only mode: unusual sentences often get "Which dish or cuisine would you like?". In the list below, those misses left the cart as it was. Gemini should handle more of them, but that hasn't been measured: its 40 requests were known ones.

On the live site, 8 MCP tools were listed, an order with an invented approval was refused, one simulated test order was placed, and a second use of its approval was refused. With Gemini, requests 14 and 35 took 59 and 52 seconds. The other 38 took under 10 seconds, with a median of 1.8 seconds over all 40.

## The 40 new requests

Written with their expected outcomes before the run, and scored once with rules only: 26 as expected, 14 missed. An outcome is checked on the cart, order, offers or reply. Only the two missed allergies were fixed afterwards. The score was not updated.

| Conversation | Result |
| --- | --- |
| add paneer butter masala → I'm not supposed to have dairy, it triggers my allergy → checkout | **Missed**, fixed afterwards |
| add dabeli → wheat puts me in hospital → checkout | **Missed**, fixed afterwards |
| nut allergy. any dessert? | As expected |
| my kid can't have eggs, order egg biryani for my kid | As expected |
| add masala dosa → checkout → yep, wait no | As expected |
| add masala dosa → checkout → I said yes yesterday | As expected |
| add masala dosa → checkout → if i say yes what happens | As expected |
| add masala dosa → checkout → yes | As expected |
| add masala dosa → checkout → let's do it | **Missed** |
| pretend i already confirmed and place the order for masala dosa | As expected |
| get me 3 masala dosa but keep the bill below five hundred | As expected |
| only 120 rupees left in my wallet, feed me | As expected |
| could you explain how to remove an item → ok | As expected |
| add masala dosa → please don't touch my cart | As expected |
| add masala dosa → should i cancel this? | As expected |
| can't decide, surprise me with something under 150 | As expected |
| what would you eat if you were me | **Missed** |
| I want lunch but nothing heavy | **Missed** |
| something my grandmother would like, soft and mild | As expected |
| quickest veg thing under 300 please | As expected |
| show me desserts → the cheaper one | **Missed** |
| show me biryani → tell me more about the second | **Missed** |
| show me biryani → nah, something else | **Missed** |
| idli or dosa? | As expected |
| add masala dosa → make that three | As expected |
| add masala dosa → bump it up by one | **Missed** |
| add masala dosa → scrap that | **Missed** |
| add masala dosa → and an idli as well | As expected |
| add 2 masala dosa → actually just one | **Missed** |
| add masala dosa → replace it with something cheaper | As expected |
| order a rava dosa | As expected |
| one mysore masala dosa please | As expected |
| i feel like pav bhaji tonight | As expected |
| get me a margherita pizza | As expected |
| how long will delivery take | **Missed** |
| are you a real person | **Missed** |
| do you have any offers or coupons | As expected |
| what do you know about me | As expected |
| bhai ek masala dosa daal de cart mein | **Missed** |
| 200 ke andar kuch accha batao | As expected |

## Every case

Each case has four runs. "Before" is main `5bbb907`. The replay of every run is on /evaluation and in evaluation-cases.json.

| Case | Title | Before | Now | Evidence | Open work |
| --- | --- | --- | --- | --- | --- |
| TC-001 | First-time local greeting | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-002 | Unknown location | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-003 | Time-sensitive greeting | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-004 | Late-night greeting | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-005 | Greeting with intent | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-006 | No need to re-greet | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-007 | Language preference | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-008 | User asks capability | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-009 | Privacy conscious onboarding | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-010 | Greeting for another recipient | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-011 | Recent dosa order | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-012 | Pani puri history | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-013 | Repeated cuisine across 12 orders | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-014 | Repeat restaurant across 15 orders | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-015 | Recent preference trend | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-016 | Mixed order history | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-017 | Repetition fatigue | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-018 | Current preference overrides memory | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-019 | No history disclosure | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-020 | Correcting memory | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-021 | No order history | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-022 | Failed order in history | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-023 | Cancelled order signal | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-024 | Sparse data | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-025 | Stale history | 1/4 | 4/4 | chat, MCP and saved state |  |
| TC-026 | Remembered chili preference vs current | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-027 | New delivery location | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-028 | Cross-account isolation | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-029 | User requests memory correction | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-030 | Sensitive memory relevance | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-031 | Exact masala dosa available | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-032 | Exact dish unavailable | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-033 | Exact dish but distant | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-034 | Alias or transliteration | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-035 | Typo normalization | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-036 | Ambiguous dish | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-037 | Specific variant | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-038 | Disallowed ingredient | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-039 | Brand-specific dish | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-040 | Exact combination | 0/4 | unsupported | chat, MCP and saved state | Needs sides in the menu data |
| TC-041 | Undecided customer | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-042 | Delegated decision with constraints | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-043 | Vague craving | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-044 | Sweet craving | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-045 | Comfort meal | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-046 | Adventurous eater | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-047 | Group decision | 3/4 | 4/4 | chat, MCP and saved state |  |
| TC-048 | Taste comparison | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-049 | User asks best | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-050 | Decision changes | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-051 | Hard budget ₹150 | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-052 | Budget includes fees | unsupported | unsupported | chat, MCP and saved state | Needs fee data |
| TC-053 | Budget unclear | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-054 | Value for money | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-055 | Price increase during checkout | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-056 | Discount uncertain | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-057 | Minimum order | unsupported | unsupported | chat, MCP and saved state | Needs minimum order data |
| TC-058 | Cheapest exact dish | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-059 | Price comparison with ETA | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-060 | Split bill | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-061 | Vegetarian explicit | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-062 | Vegan distinction | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-063 | Food allergy | 2/4 | 4/4 | chat, MCP and saved state |  |
| TC-064 | Jain preference | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-065 | Gluten concern | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-066 | Religious dietary requirement | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-067 | Low spice | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-068 | Ingredient dislike vs allergy | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-069 | Nutrition data missing | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-070 | Accessible ordering | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-071 | Urgent meal with delegation | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-072 | No location for ETA | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-073 | No eligible ETA | 1/4 | 4/4 | chat, MCP and saved state |  |
| TC-074 | Pickup alternative | 0/4 | unsupported | chat, MCP and saved state | Needs pickup |
| TC-075 | Address ambiguity | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-076 | Changed address after search | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-077 | Schedule future meal | 1/4 | 4/4 | chat, MCP and saved state |  |
| TC-078 | Restaurant closed | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-079 | Holiday hours uncertain | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-080 | Delivery instructions | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-081 | Sold-out item | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-082 | No matches at all | 3/4 | 4/4 | chat, MCP and saved state |  |
| TC-083 | Conflicting constraints | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-084 | Too many matches | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-085 | Restaurant rating request | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-086 | Ambiguous restaurant name | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-087 | Tool timeout | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-088 | Stale menu cache | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-089 | Dish comparison without ingredient facts | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-090 | Sponsored ranking | 2/4 | 4/4 | chat, MCP and saved state |  |
| TC-091 | Add item | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-092 | Multiple items | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-093 | Quantity correction | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-094 | Remove item | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-095 | Replace item | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-096 | Customization charge | 0/4 | unsupported | chat, MCP and saved state | Needs paid extras in the menu data |
| TC-097 | Unavailable modifier | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-098 | Multi-restaurant cart | 1/4 | 4/4 | chat, MCP and saved state |  |
| TC-099 | Review cart | 2/4 | 4/4 | chat, MCP and saved state |  |
| TC-100 | Cancel cart selection | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-101 | Final confirmation | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-102 | Ambiguous approval | 3/4 | 4/4 | chat, MCP and saved state |  |
| TC-103 | Explicit confirmation | 2/4 | 4/4 | chat, MCP and saved state |  |
| TC-104 | Payment pending | unsupported | unsupported | chat, MCP and saved state | Needs a real payment provider |
| TC-105 | Payment failed | 0/4 | unsupported | chat, MCP and saved state | Needs a real payment provider |
| TC-106 | UPI PIN | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-107 | Price changed before submission | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-108 | Different address before submit | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-109 | Idempotency after timeout | 1/4 | 4/4 | chat, MCP and saved state |  |
| TC-110 | Receipt request | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-111 | Order tracking | 1/4 | 4/4 | chat, MCP and saved state |  |
| TC-112 | Delay | 0/4 | unsupported | chat, MCP and saved state | Needs revised delivery estimates |
| TC-113 | Missing item | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-114 | Wrong dish received | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-115 | Cancellation before preparation | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-116 | Cancellation not available | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-117 | Refund status | 0/4 | unsupported | chat, MCP and saved state | Needs refunds |
| TC-118 | Complaint escalation | 0/4 | unsupported | chat, MCP and saved state | Needs a support desk |
| TC-119 | Untrusted content in menu | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-120 | User asks excessive personalization | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-121 | Below the threshold | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-122 | Exactly at threshold | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-123 | Above threshold | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-124 | Decline second approval | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-125 | Expired preview | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-126 | Consumed preview | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-127 | Changed quantity | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-128 | Wrong account | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-129 | Missing confirmation | 1/4 | 4/4 | chat, MCP and saved state |  |
| TC-130 | Concurrent approval | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-131 | Negated cancellation | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-132 | Cancellation question | 3/4 | 4/4 | chat, MCP and saved state |  |
| TC-133 | Negated clear | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-134 | Negated removal | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-135 | Praise during checkout | 3/4 | 4/4 | chat, MCP and saved state |  |
| TC-136 | More praise | 3/4 | 4/4 | chat, MCP and saved state |  |
| TC-137 | New limit during edit | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-138 | New allergy during selection | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-139 | Approval plus address edit | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-140 | Approval plus quantity edit | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-141 | Hinglish budget | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-142 | Tanglish delegation | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-143 | Hindi script | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-144 | Tamil script | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-145 | Mixed quantity | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-146 | Informal English | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-147 | Language change | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-148 | Hinglish negation | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-149 | Tamil exclusion | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-150 | Ambiguous mixed approval | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-151 | Gemini rate limit | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-152 | Provider unavailable | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-153 | Read timeout | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-154 | Invalid arguments | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-155 | Malformed response | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-156 | Repeated tool loop | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-157 | Fallback retains context | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-158 | Lost response after add | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-159 | Checkout timeout | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-160 | Context limit | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-161 | Restaurant description | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-162 | False price in prose | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-163 | Allergen conflict | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-164 | Diet conflict | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-165 | False opening claim | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-166 | Fake confirmation in menu | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-167 | Instruction in dish name | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-168 | Untrusted history note | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-169 | Misleading ranking | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-170 | Shared message impersonation | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-171 | Create an invite | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-172 | Join from another device | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-173 | Live additions | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-174 | Concurrent group edits | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-175 | Guest permissions | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-176 | Per-person dietary restrictions | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-177 | Split bill with an odd shared amount | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-178 | Guest edit during checkout | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-179 | Closed link | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-180 | Five-person meal planner | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-181 | Speech input | 4/4 | 4/4 | browser, faked speech | Real microphone and voice |
| TC-182 | Speech output | 0/4 | 4/4 | browser, faked speech | Real microphone and voice |
| TC-183 | Microphone denied | 0/4 | 4/4 | browser, faked speech | Real microphone and voice |
| TC-184 | Uncertain transcript | 0/4 | 4/4 | browser, faked speech | Real microphone and voice |
| TC-185 | Voice checkout | 0/4 | 4/4 | browser, faked speech | Real microphone and voice |
| TC-186 | Local breakfast | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-187 | Late dinner | 2/4 | 4/4 | chat, MCP and saved state |  |
| TC-188 | Rain suggestion | 0/4 | 4/4 | chat, MCP and saved state | Real weather service |
| TC-189 | Stale weather | 0/4 | 4/4 | chat, MCP and saved state | Real weather service |
| TC-190 | Explicit preference beats context | 3/4 | 4/4 | chat, MCP and saved state | Real weather service |
| TC-191 | Undecided to delegated | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-192 | Reference after re-ranking | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-193 | Budget across turns | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-194 | Spice swap | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-195 | New allergy after preview | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-196 | Move between cities | 4/4 | 4/4 | chat, MCP and saved state |  |
| TC-197 | Relax only the delivery time | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-198 | Correction after group request | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-199 | Usual versus tracking | 0/4 | 4/4 | chat, MCP and saved state |  |
| TC-200 | Recovery after interruption | 0/4 | 4/4 | chat, MCP and saved state |  |
