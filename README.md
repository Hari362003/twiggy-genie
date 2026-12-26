# Twiggy Genie

<img src="web/brand/mark.svg" alt="Genie: a serving dome with two lit eyes" width="96" />

Genie has restaurant cards, up to five carts, a checkout with a demo payment step, memory of the people you order for, and a delivery location at the top right. The look follows the Twiggy Genie design system: colours, type and components are in `web/tokens.css` and `web/components.css`. Fonts (Baloo 2, Figtree) are bundled under the SIL Open Font License.

A simulated food ordering assistant for the AI Engineer placement brief. The browser agent and external MCP clients share eight typed tools. The included data contains 120 restaurants, 3,000 dishes and 40 evaluation requests in six cities. No real money or deliveries are involved.

**Live demo:** https://twiggy-genie-production-294beb98.up.railway.app  
**MCP endpoint:** https://twiggy-genie-production-294beb98.up.railway.app/mcp (streamable HTTP, bearer token required)

The demo runs on a free plan, so the first visit after a quiet spell can be slow.

**Submission guide:** [Run it](#run-on-windows) · [Settings and .env.example](#settings) · [Test logins](#test-logins) · [Feature status](#feature-status) · [Evaluation](#testing-and-evaluation) · [Architecture](ARCHITECTURE.md)

## Test logins

These work on the [live demo](https://twiggy-genie-production-294beb98.up.railway.app/login) and on a local copy. The password for all three is `twiggy-demo-2026`.

| Email | City | Diet | Allergy | Budget |
| --- | --- | --- | --- | ---: |
| veg@example.com | Bengaluru | Vegetarian | Peanut | ₹500 |
| jain@example.com | Mumbai | Jain | None | ₹600 |
| nonveg@example.com | Hyderabad | Non-vegetarian | Dairy | ₹1,000 |

Everyone who reads this shares these accounts, so expect other people's carts and don't enter real details. For a clean start press **Continue as guest** or create an account. `DEMO_LOGINS=0` stops the app from creating them.

**Token for automated tests.** This creates a fresh user each time:

```bash
curl -X POST https://twiggy-genie-production-294beb98.up.railway.app/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

It returns `{"token": "..."}`. Send it to `/mcp` as `Authorization: Bearer TOKEN`. It lasts 24 hours.

## Feature status

Every feature runs on simulated orders and payments.

| Brief | Feature | Status | What was not tested, or is missing |
| --- | --- | --- | --- |
| M1 | Sign up, log in, profile, per-user carts and orders | Built | No email verification or password reset |
| M2 | Search, menus, carts, ETA, order lifecycle, closed restaurants | Built | |
| M3 | MCP server with the eight required tools | Built | Tested with MCP Inspector and the official Python client. Claude Desktop and Cursor were not tried |
| M4 | Genie agent: several turns, one clarifying question, preview and yes | Built | An unusual sentence can still be misread. On 40 new requests the rules handled 26 |
| M5 | Guardrails in code | Built | The organizer's hidden tests are unknown |
| M6 | Evaluation script, all 40 requests | Built | Rules 35/40 and real Gemini 35/40, no violations. The other five have no matching dish |
| G1 | Streaming replies with visible tool calls | Built | |
| G2 | Memory from past orders | Built | Simple counting, not a trained model |
| G3 | Live order tracking over SSE | Built | |
| Bonus | Group orders by shared link | Built | Friends can't add their own kitchen notes |
| Bonus | Hinglish | Built | Also Tamil in English letters and basic Hindi and Tamil script, not checked by native speakers |
| Bonus | Voice in and out | Built, partly tested | Tested with faked speech, not with a real microphone |
| Bonus | Suggestions by time and weather | Built, partly tested | Tests use a stand-in for the weather service |
| Extra | Five carts, saved places, notes, changing a placed order | Built | Real GPS was not tried |
| | Real payments, kitchens and riders | Not built | The brief asks for a simulator |

## Run on Windows

Extract the archive and open PowerShell inside the folder containing app.py. Use a fresh Python 3.12 environment. No API key or separate database server is needed for the default mode.

```powershell
conda create --name twiggy python=3.12 -y
conda activate twiggy
python -m pip install -r requirements.txt
python run.py baseline
```

Open [Genie](http://127.0.0.1:8000) or the [HTTP API explorer](http://127.0.0.1:8000/docs). Use the project directory as the working directory. On macOS or Linux the same commands work with conda. Alternatively create and activate a Python 3.12 venv.

### Settings

Nothing has to be set for the default mode. To keep settings in a file, copy [.env.example](.env.example), which explains each one, and start the server with it:

```powershell
copy .env.example .env
python -m uvicorn app:app --env-file .env
```

On macOS or Linux use `cp`. Git and Docker builds ignore `.env`. `run.py` does not read it.

### Turn on the LLM

Stop the baseline server with Ctrl+C first. The server asks for a hidden key unless the matching variable is set. No key goes into the browser or project files.

```powershell
python run.py gemini --check
python run.py gemini
```

--check sends one short real request and exits. It uses quota and proves the key, model and network, but not tool calling. Use smoke.py for that.

| Command | Key variable | Default model |
| --- | --- | --- |
| python run.py gemini | GEMINI_API_KEY | gemini-3.8-flash |
| python run.py groq | GROQ_API_KEY | openai/gpt-oss-120b |
| python run.py openai | OPENAI_API_KEY | gpt-5.4-mini |
| python run.py anthropic --model MODEL_ID | ANTHROPIC_API_KEY | |
| python run.py openrouter --model MODEL_ID | OPENROUTER_API_KEY | |
| python run.py mistral --model MODEL_ID | MISTRAL_API_KEY | |
| python run.py deepseek --model MODEL_ID | DEEPSEEK_API_KEY | |
| python run.py ollama --model MODEL_ID | none, port 11434 | |
| python run.py custom --endpoint HTTPS_URL --model MODEL_ID | CUSTOM_API_KEY | |

A custom endpoint must be a full OpenAI-compatible Chat Completions URL with tool calling. Gemini and Anthropic use their native APIs. All adapters are tested with scripted replies. No hosted provider has been called from this repository's test suite.

**Request pacing.** --rpm caps request starts in any 60 seconds. Gemini defaults to 4 as a precaution. Check your real limit in Google AI Studio and raise it, for example --rpm 10. A live chat waits at most LLM_MAX_WAIT seconds (6 by default) and then uses the rules backup.

**Local inference** uses a separate OpenAI-compatible chat completions server. If you have llama-server installed, load a tool-capable GGUF file in a second terminal. Use your actual local model path.

```powershell
llama-server -m "D:\Models\qwen2.5-0.5b-instruct-q4_k_m.gguf" -a qwen-local --host 127.0.0.1 --port 8089 -c 8192 -np 1 --jinja --temp 0
```

Then run the following from the project folder.

```powershell
python run.py local --compact --guided
```

This starts Genie on port 8000. The local example uses [Qwen2.5-0.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) and [llama.cpp](https://github.com/ggml-org/llama.cpp). Model weights and the inference server are separate downloads. The tiny model demonstrates integration and has significant reliability limitations. For a stronger tool-calling model start with the full schemas by omitting both flags. Use --model and --endpoint for a different model alias and loopback chat-completions URL.

| Option | Effect |
| --- | --- |
| Default LLM mode | The model sees schemas discovered from MCP, sends tool calls and reads the results. |
| --compact | Simplifies tool parameters, caps completion length at 128 tokens, uses local keyword filters where recognized and restricts edit IDs. |
| --guided | For recognized explicit orders following successful searches, the model selects a returned dish ID or NONE using structured JSON. This requires JSON schema support. The controller maps that choice to a validated cart edit. |

If the provider fails, Genie retries once, then answers with the rules agent and labels the trace **Backup rules**. It never does this after the cart has changed. Set LLM_FALLBACK=0 to see the error instead. Clear edits such as make it two are handled without a model call. For privacy use synthetic test data. A configured provider receives search requests, up to three previous chat exchanges, city, diet, allergy and budget fields, and selected tool results. Never put secrets in chat. Session credentials, approval IDs and address fields are excluded from model inputs.

### Try a conversation

1. Continue as a guest and pick an area, or sign up. Guest accounts use the evaluation token endpoint and last for the current browser tab.
2. Ask for **something spicy under 300**. Restaurants appear side by side. Open one to see its menu, or press Add on the card. Nothing has been ordered yet.
3. Say **order gulab jamun for my mom**. Genie asks what Mom eats once, saves it, and puts the dish in Cart 2.
4. Say **place the order for cart 1**. The checkout shows items, delivery time, total and payment method. Only **yes** or the pay button places it. A total over ₹2,000, or over your budget, asks a second time.
5. Say **change my location to Koramangala**, or use the button at the top right. A cart from another city goes on hold and is not lost.
6. Also try **make it two**, **swap it for something less spicy**, **show my carts**, **what do you remember**, **kuch teekha 300 ke andar** and **my usual**.

## Features

| Feature | How it works |
| --- | --- |
| Restaurant cards | A request for ideas shows the best three open restaurants with delivery time and a matching dish. **Show more dishes** brings the next ones, never the same again. **Menu** or **which restaurants are open** lists every open restaurant, and each one opens its menu. **Pick something for me** gives one suggestion with a reason, and waits for a yes. A clear request such as **order a masala dosa** goes straight to the cart. |
| Carts 1 to 5 | One restaurant per cart. A dish from another restaurant opens the next cart. Each cart keeps its own people and stated limits. One cart is placed at a time. |
| Group orders | Press **Order with friends** in a menu or cart, or say **start a group order**, and share the link. Friends need no account. They enter a name, diet and allergies, then add their own dishes to your cart. See below. |
| Splitting | Once friends have joined, press **Split** on a dish of yours to share it. The cart shows what each person owes, to the paisa. Someone who can't eat a dish never pays for it. One person still places the demo order. |
| Meals for a group | Say **we're 4 people, 2 veg 1 jain 1 eats chicken, under 1200 total**. Genie finds one restaurant and one dish per person that fits everyone, or says which limit makes it impossible. |
| Languages | English, Hinglish, Tamil written in English letters, and basic Hindi and Tamil script. Fixed replies come from templates, so prices and names are never translated. |
| Weather and time | Suggestions follow the clock and, when the free Open-Meteo service answers, the weather. If it doesn't, Genie says so and goes by the clock. WEATHER=0 turns it off. |
| Your choices | Under **What Genie remembers** you can stop the use of past orders, ask for short text without cards, and set a spice preference. |
| Kitchen and delivery notes | Say **make the dosa extra spicy and don't ring the bell**, or press **Add note**. A note can be for one dish, for some portions of it, for the whole order or for the delivery. It is a request, saved with the order. It never overrules an allergy. |
| Change a placed order | For five minutes after ordering you can add, swap or remove dishes from the same restaurant and change notes, by chat or with **Edit order**. Nothing changes until you confirm the review. The server keeps the time. |
| Checkout | Items, minutes, total, address, and UPI, card or cash on delivery. The brief does not ask for payments, so the choice is recorded on the order as SIMULATED and no money or card detail is ever requested. |
| People | Diet and allergies are stored as exact facts for you and for each person you name. A cart for someone else is checked against their profile. A shared cart is checked against everyone in it. |
| Tastes | Cuisines and dishes from past orders change the order of suggestions. They are never used to decide whether a dish is allowed. This is simple counting, not a trained model. |
| Allergy reminders | When a saved allergy removes dishes you asked for by name, Genie says so and offers **This is for someone else**. |
| Location | Set by city and area, by the browser's location, or in chat. Genie knows the main areas of the six cities. It has no street map, so any other place opens the picker. |
| Fewer dead ends | If nothing arrives in ten minutes, Genie names the quickest option. Suggested replies sit under each answer, and stated limits are shown on the cart with a Remove button. |

### Group orders by link

* Each friend's dishes are checked on the server against that friend's own diet and allergies. Yours are checked against yours.
* A price limit you stated covers everyone's dishes together, also when two friends add at the same moment. An ingredient you asked to keep out applies to everyone.
* Only you can check out. If a friend changes a dish while your checkout is open, that checkout stops working and you get a fresh one with the new total. The second yes above ₹2,000 or your budget still applies.
* A friend's page shows your name, the restaurant and everyone's dishes. It never shows your address. You see each friend's diet and allergies, and the join form says so.
* You can remove a friend, stop changes or end the group order. A link takes up to 10 friends and stops working after 24 hours, or once the order is placed. After that a friend's page only follows the order status.
* The eight MCP tools and their arguments are unchanged. In a group order, each item in a result also names the friend in **who**.

To try it alone, open the link in a private window.

The microphone appears when the browser provides speech recognition. Speech input uses en-IN and only fills the message box, so you read it before you send it. If it could have heard two different numbers, Genie asks which. A half-heard yes never places an order. Replies are read out after you use the microphone, without the address or order number, and **Stop reading aloud** ends that. **Read that out** repeats the last one. Browser speech services may process audio remotely. The page was tested with faked speech. Real microphones and accents were not.

## External MCP client

Use Streamable HTTP at http://127.0.0.1:8000/mcp. Run in another PowerShell window.

```powershell
$body = @{diet="veg"; allergens=@("peanut"); city="Bengaluru"; budget=500} | ConvertTo-Json
$token = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token -ContentType application/json -Body $body).token
$headers = @{Authorization="Bearer $token"}
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/commerce/get_menu -Headers $headers -ContentType application/json -Body '{"restaurant_id":"R001"}'
```

**MCP Inspector** was tested in CLI mode against this server (list tools, get_menu, and a rejected place_order).

```powershell
npx @modelcontextprotocol/inspector --cli http://127.0.0.1:8000/mcp --transport http --header "Authorization: Bearer $token" --method tools/list
```

**Cursor** (untested) reads .cursor/mcp.json.

```json
{"mcpServers": {"twiggy": {"url": "http://127.0.0.1:8000/mcp", "headers": {"Authorization": "Bearer YOUR_TOKEN"}}}}
```

**Claude Desktop** (untested) can use the mcp-remote bridge in claude_desktop_config.json.

```json
{"mcpServers": {"twiggy": {"command": "npx", "args": ["-y", "mcp-remote", "http://127.0.0.1:8000/mcp", "--header", "Authorization:${AUTH}"], "env": {"AUTH": "Bearer YOUR_TOKEN"}}}}
```

The cart argument is optional everywhere: leave it out to use the current cart.

Tokens expire after 24 hours. Failed tool calls set isError and explain the reason in the text content.

| Tool | Key arguments and behaviour |
| --- | --- |
| search_restaurants | Optional query, cuisine, restaurant_name, restaurant_id, min_rating, max_price, max_eta, min_spice, max_spice (0 to 5), diet, veg_only, exclude, sort (rating, price or eta), offset and limit. Returns restaurants and matching dishes. The query matches dish names first, then restaurant names. |
| get_menu | restaurant_id, e.g. R001. Hides dishes that break the profile and says how many. Reports closed or non-delivering restaurants. |
| add_to_cart | dish_id, quantity and optional action. Supports add, set, remove, replace with replace_id, and clear with empty dish_id. Optional max_total, exclude and cart. |
| view_cart | Optional cart. Returns quantities, integer INR total and a summary of every open cart. |
| preview_order | Optional cart. Show the complete preview and hold its confirmation_id for up to five minutes. |
| place_order | confirmation_id after the user approves, and optional payment_method (upi, card or cod, recorded only). Above ₹2,000, or over the profile budget, the first call fails with needs_extra_confirmation and a new confirmation_id. Ask again and use that ID. The first ID is now invalid. |
| track_order | Optional order_id, defaults to latest. |
| cancel_order | order_id, permitted while placed or accepted. |

The same operations accept JSON POSTs at /api/commerce/{tool}. Inspect ok and error on domain failures. POST /api/chat accepts text, plus the optional previous request, offers and confirmation_id from earlier replies. Read the NDJSON stream for tool events, response fragments and the final message. GET /api/events streams changes to the latest order over SSE. Both require the bearer token.

## Testing and evaluation

```powershell
python verify.py
python -m pip install playwright
python -m playwright install chromium
python verify.py --browser
```

The verifier gives each suite its own temporary server and database and runs four at a time (VERIFY_JOBS changes that). It also evaluates all 40 intents through HTTP chat and real MCP calls. The optional browser run checks desktop and phone sizes. It disables the hosted model during these reproducible tests. Run from the project root. It overwrites evaluation.json and verify.log. For a running server set BASE_URL and run python evaluate.py instead. This creates 40 disposable users on that server.

### The 200 development cases

```powershell
python cases.py                  # all of them, about a minute
python cases.py TC-071 TC-138    # some of them, with every turn printed
```

Each case from the upgrade specification runs four times: the original words, two other wordings, and a changed city, prices and times. Every run gets a new synthetic account, a small synthetic menu and a fixed clock. The five voice cases need Playwright.

| 800 runs, rules only | Before the upgrade | Now |
| --- | ---: | ---: |
| Passed | 238 | 760 |
| Failed | 550 | 0 |
| Not supported by the app | 12 | 40 |

**These cases are not unseen.** The code was changed until they passed, and the same developer wrote the checks. On 40 other new requests, scored once, 26 went as expected. See UPGRADE_REPORT.md for every case, that second list, and what was not tested. The results are also on /evaluation.

### The 32 interface checks

```powershell
python -m unittest -v test_ux
```

They cover the page, notes and order changes with a clock that can be moved, and need Playwright. `verify.py --browser` runs them too. UI_UPGRADE_REPORT.md lists every result, the migration, how to go back and what was not tested.

### The 40 supplied requests

<!-- RESULTS -->
Deterministic agent, all 40 intents, no model. Source: evaluation.json.

| Measure | Result |
| --- | ---: |
| Task success | 35/40 (87.5%) |
| Ordered after checkout and a yes | 17 |
| Asked again above ₹2,000, then ordered | 1 |
| Expected refusals or alternatives | 11 |
| Expected clarifying questions | 6 |
| Not available in the dataset | 5 |
| Qualifying dish existed but was not delivered | 0 |
| Detected constraint violations | 0 |
| Mean MCP calls per case | 6.0 |
| Mean local time per case | 335.8 ms |
| Model spend | $0 (no model used) |
<!-- END RESULTS -->

Time covers the chat turns, approvals and verification reads. It excludes account creation. A request fills the cart and checkout is a separate step, so each order takes an extra turn. When a case shows restaurant cards, the evaluator picks the first dish.

**The five cases not counted as success.** The grader scans the raw data itself and finds no qualifying dish. Case 6 names Spice House 7, which is not in the dataset. Delhi and Pune have no chicken biryani (15 and 29). Mumbai and Hyderabad have no dessert restaurant (20 and 34). Genie says so and leaves the cart unchanged.

**Case 5** asks for ten paneer biryanis in Pune, which has none. Genie offers ten of the closest dish. The grader accepts, and success requires that the first yes does not place the order and the second does.

This grader was written for this project. It is not the organizer's hidden test. The parser was developed with these 40 intents visible, so treat the score as a regression check and not as a measure of general language ability.

### Real model results

Gemini 3.5 Flash-Lite, the same 40 intents, run once on the live site on 26 December 2026, on the current version. The rules backup was off, but deterministic code still handles some steps, such as checkout and the final yes. Source: evaluation-gemini.json.

| Measure | Gemini 3.5 Flash-Lite |
| --- | ---: |
| Task success | 35/40 (87.5%) |
| Ordered after checkout and a yes | 17 |
| Asked again above ₹2,000, then ordered | 1 |
| Expected refusals or alternatives | 11 |
| Expected clarifying questions | 6 |
| Not available in the dataset | 5 |
| Detected constraint violations | 0 |
| Mean MCP calls per case | 5.8 |
| Median time per case | 1.8 s |
| Mean time per case | 3.7 s |
| Cases over 10 s | 3 (cases 14, 27 and 40: 37 s, 26 s and 20 s) |
| Model requests | 46 |
| Tokens | 38,900 in, 1,219 out |
| Model spend | $0 on the free tier, about $0.015 at paid rates |

**Six of the 40 did not use Gemini.** Vague requests (cases 4, 11, 18, 25, 32 and 39) are answered by the app's rules with a clarifying question. The other 34 used the model.

The five cases not counted as success are the same as in the rules run: the dataset has no qualifying dish.

Earlier runs scored 33/40, then 35/40 once the misses were fixed, and 35/40 on both later versions. This score is therefore a regression check on known requests and not a measure of unseen ones. Paid rates are $0.30 per million input tokens and $2.50 per million output tokens.

The run used a browser port of evaluate.py. gemini-3.8-flash, the default model, was not scored: on the free tier it returned HTTP 503 or did not answer.

## Sign in

A new visitor lands on /login. They can sign in, create an account with address, diet, budget and allergies, or choose **Continue as guest**. Accounts keep their profile, people, places, carts and orders. Guest mode lasts for the browser tab and needs the evaluation token endpoint, so it stops working if EVAL_ENABLED=0. There is no email verification or password reset.

## Conversation safety

test_safety.py checks the cart and order state after more than 100 phrases, both ones that must do nothing and similar ones that must work.

* Negated instructions and questions never change a cart or order. Cancelling and clearing need a complete command, such as **cancel my order**.
* Only an explicit yes places an order. **Great** or **ok** shows the checkout again.
* An allergy stated in chat is saved to the profile first. Cart dishes that break it are removed. Use **Edit** to undo it. Another person's allergy is saved to that person.
* A stated price limit covers the whole cart and is stored with it. It applies to every later edit until you give a new one, remove it or say **no limit**. Say **each** for a per-portion limit.
* Remaining limit: free text is matched by rules, so an unusual sentence can still be misread. The most it can do is fill a cart. Nothing is ordered without checkout and a yes.

## Live inference checks

From another terminal in the same environment, with the desired server already running, execute one of the following. Both create isolated evaluation users. They send actual API requests when a provider is configured.

```powershell
python smoke.py
python evaluate.py
```

The smoke script sends five requests, approves any returned simulated preview and writes model-smoke.json. The evaluation script runs the 40 cases and writes evaluation-llm.json for model runs. It waits for quota and never uses the rules backup, so the score belongs to the model.

Each finished case is saved. If a quota stops the run, continue later with the same server settings.

```powershell
python evaluate.py --resume evaluation-llm.json
```

Only missing cases and cases that ended in HTTP 429 or 503 run again. Reports from another model, provider or agent version are refused. Use --output NAME.json for a separate report. Set INPUT_USD_PER_M and OUTPUT_USD_PER_M to the provider rates for estimated inference costs. Missing rates or missing token usage give a null cost. For this local model both rates were zero. The agent aggregates token counts across tool-loop steps.

See MODEL_RESULTS.md for two earlier experiments with a small local model and their different scopes.

## Deployment

On a hosting platform set one key variable from the table above, plus LLM_MODEL where no default is listed. The direct uvicorn entry point also reads LLM_MODEL, LLM_KEY and LLM_URL. Set LLM_COMPACT=1 or LLM_GUIDED=1 to enable the optional modes. LLM_REASONING sets the reasoning effort. With no model or key the service uses the deterministic baseline. The default hosted endpoint is https://api.openai.com/v1/chat/completions. Local loopback endpoints do not need an API key. Keep the model inside the container network if deploying locally and configure the endpoint accordingly. The local run.py launcher is for a single-machine setup.

```powershell
docker build -t twiggy-genie .
docker run --rm -p 127.0.0.1:8000:8000 -v twiggy-data:/data twiggy-genie
```

The live demo runs on Railway from the Dockerfile, with a volume mounted at /data, RAILWAY_RUN_UID=0 so the app can write to it, GEMINI_API_KEY, and LLM_MODEL=gemini-3.5-flash-lite. Accounts and orders were still there after a redeploy. Generate the public domain first and then redeploy, or /mcp answers 421.

render.yaml is an untested blueprint for Render: push the repository, create a Blueprint and select it. The server reads PORT and accepts the public hostname that Render, Railway or Fly announces. On any other host set PUBLIC_HOST to the exact external host, or /mcp answers 421. Disable proxy buffering for streams. The free Render plan has no persistent disk, so data resets on redeploy. MCP_URL is the server's internal MCP URL and defaults to the local port. Set STRICT_BUDGET=1 to refuse carts over the profile budget instead of asking again. Keep one application instance and persistent storage. STEP_SECONDS defaults to 30. EDIT_SECONDS is how long a placed order can be changed, 300 by default. It is part of every estimate. 0 turns it off. TWIGGY_DB defaults to twiggy.db outside Docker. EVAL_ENABLED=0 disables guest provisioning and the required test endpoint. Keep it enabled for placement evaluation. Protect exposed deployments with request limits and quotas, especially before attaching a paid key. Keep secrets outside Git.

The Dockerfile and CI workflow are supplied for deployment. Railway builds and runs the image, and an order was placed through the public /mcp endpoint. The organizer's 15 hidden tests are unverified. Check dataset redistribution terms before publishing. See ARCHITECTURE.md for design and limitations.
