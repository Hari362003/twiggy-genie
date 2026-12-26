# Twiggy Genie design and walkthrough

## Runtime boundaries

The project is a modular monolith for a single host. A real HTTP boundary separates the agent from the tools. Keeping commerce writes in one SQLite transaction makes double checkout and stale previews straightforward to test. A catalogue scan is reasonable at 3,000 dishes. This design assumes low write contention.

```mermaid
flowchart TD
    UI[Browser] -->|NDJSON chat| Agent[Genie controller]
    UI -->|Cart and SSE| API[FastAPI]
    Agent <-->|Tool choices and results| Model[Local or hosted LLM]
    Agent -->|Official MCP client| MCP[Streamable HTTP server]
    External[External MCP client] --> MCP
    MCP --> Service[Commerce services]
    API --> Service
    Service --> Rules[Catalogue and policy]
    Service --> Store[(SQLite)]
```

## Data model

Restaurants and dishes stay in the supplied JSON files, read-only and with their original ids. Everything a user creates is in SQLite.

```mermaid
erDiagram
    users ||--o{ sessions : "signs in with"
    users ||--o{ carts : "fills, 1 to 5"
    users ||--o{ orders : places
    users ||--o{ people : "orders for"
    users ||--o{ places : saves
    users ||--o| memory : has
    users ||--o{ tickets : "gets previews as"
    users ||--o{ groups : hosts
    carts ||--o| cart_notes : has
    carts ||--o| groups : "shared as"
    groups ||--o{ friends : "joined by"
    orders ||--o{ amendments : "changed through"
    orders ||--o{ order_history : records
    users {
        int id PK
        text email UK "empty for guests"
        text password "scrypt with its own salt"
        json profile "city, address, diet, allergens, budget"
        int active "current cart"
        text ticket "open confirmation id"
        real expires
    }
    sessions {
        text hash PK "SHA-256 of the token"
        int uid FK
        real expires "one day"
    }
    carts {
        int uid PK, FK
        int number PK
        json lines "dish id and quantity"
        json people
        json limits "stated price and exclusions"
    }
    orders {
        text id PK
        int uid FK
        real placed
        json payload "snapshot of dishes, prices, address"
        int cancelled
        real edit_until
        int revision
    }
    tickets {
        text hash PK
        int uid FK
        text basis "exact cart, prices, address, people"
        int total
        real expires
        text state
    }
    groups {
        text code PK
        int uid FK
        int number "cart"
        text state
        real expires
    }
    friends {
        int id PK
        text code FK
        text diet
        json allergens
        json lines
    }
```

`people`, `places`, `memory`, `cart_notes`, `amendments` and `order_history` are left without columns to keep the picture readable. `store.py` has the full schema.

## Trade-offs

| Choice | Why | What it costs |
| --- | --- | --- |
| One application, not separate services | Simple to run, test and deploy | The parts can't be scaled separately |
| SQLite, not PostgreSQL | One write transaction covers checking and placing an order, with no server to run | One instance and one writer at a time |
| Rules for approvals, cancelling and clear edits, the model for open requests | Safety doesn't depend on a prompt, and common edits are fast and free | The rules are long, and unusual sentences can be misread |
| The agent calls its own tools over real MCP | The website and outside clients get the same checks | An extra HTTP call for each tool |
| JSON columns for lines, people and limits | A cart is always read and saved whole | They can't be searched with plain SQL |
| Status worked out from the time, not a background job | Correct after a restart or sleep | A real kitchen would need real events |
| Scan 3,000 dishes for each search | No index to keep in step | Needs an index for a larger catalogue |
| Straight-line distance at 30 km/h | No map service or key | Real roads and traffic are ignored |
| Over the profile budget, ask again instead of refusing | A default budget is a preference. A limit stated in chat is still hard | One more question for the user |

### Low-level responsibilities

| Module | Responsibility and contract |
| --- | --- |
| domain.py | Pydantic Profile, Item, Order and Result. Pure eligibility, distance, catalogue search and item projection. |
| store.py | Tables and the upgrade from older databases. Per-request database connections, transaction scope, password verification, session issuance and lookup. |
| demo.py | Creates the public test logins from the README at start. |
| account.py | One user's profile, people, carts, limits, saved places and learned tastes. |
| context.py | Runs first in every chat turn. Settles who the food is for, where it goes and which cart is meant. Parses the user's own words only. |
| cards.py | Groups dishes into restaurant cards. |
| places.py | Areas and coordinates in the six cities. |
| lifecycle.py | When an order moves on and how long it can be changed. Pure functions. |
| remarks.py | Kitchen and delivery notes: limits, refusals and saving, for the page and the chat. |
| amendments.py | Changes to a placed order: review, confirm, discard. The only writer of an existing order. |
| remarks_chat.py, amend_chat.py | Read notes and order changes from a message and call the two services above. |
| portions.py | Reads how many portions a change asks for: "from two to one", "just one", "one less". Used for carts and placed orders. |
| commerce.py | Cart updates, checkout, cancellation, lifecycle and shared operation dispatch. A failed operation rolls back before returning an error. |
| groups.py | Group orders: the host's controls and the only operations a friend's link allows. |
| gateway.py | MCP schemas, descriptions and identity propagation. Gets the user from authenticated request state. |
| nlu.py | Pure English and Hinglish parser. Cuts prices, times, ratings and restaurant names out of the text first, so any remaining number is a quantity. Dish vocabulary comes from the catalogue. |
| rules.py | Conversation controller: approvals, cart edits, swaps, multi-dish orders, lists and alternatives. All actions use an injected tool caller. |
| agent.py | MCP client session, event stream and trace lines. Routes fixed commands to rules.py in every mode, and other text to rules.py or the LLM planner. |
| providers.py, gemini_api.py | Translate the internal tool loop to each provider's format. Signed model content is replayed unchanged within a turn. |
| quota.py | Limits request starts per minute and allows one retry. Live chats give up quickly, evaluations wait. |
| connection.py | HTTP client, proxy support, connection check and error text without secrets. |
| answers.py | Questions, complaints, "you choose", lists changed by one wish, and everything the app can't do. |
| language.py | Finds the language, turns known Hindi and Tamil words into ones the parser knows, fixes one-letter slips in dish names, and holds the reply templates. |
| mealplan.py | Exact search for one meal that suits several people. |
| weather.py | Current weather for a served city from Open-Meteo, kept for a short time and optional. |
| planner.py | Discovers MCP tools, constructs provider requests, validates JSON arguments and feeds observations back to the model. |
| report.py | Measures each saved evaluation run for the /evaluation page. |
| app.py | Authentication middleware, HTTP handlers, server lifecycle and event streams. |
| web/ | DOM rendering, per-tab session, speech controls, order updates and user approval. Text uses textContent. |
| cases.py, cases_spec.py, cases_voice.py | The 200 development cases and their runner. |
| verify.py | A temporary server and database for each suite, four at a time. |

## Asking or acting

The backend owns approval. `preview_order` stores a ticket next to the exact cart, price, address and people it describes. `place_order` checks that ticket and marks it used in the same SQLite transaction that writes the order. A changed cart, price or address, a **no**, or a second use makes it worthless, whichever client sends it. The model never sees a ticket and is never offered `place_order`, so nothing it writes can become an approval.

Genie decides between asking and acting in this order, and the first match wins:

1. **A fact about safety is saved or asked about at once.** "I'm allergic to milk" also removes dishes from the cart. If an allergen appears next to a symptom and Genie can't read the sentence, it asks, and checkout stays shut until that is answered.
2. **Negated instructions and questions change nothing.**
3. **A yes only answers the thing on screen:** a checkout, one suggestion, or a question Genie just asked, such as cancelling.
4. **A clear order for a named dish fills the cart.** It can be undone, so no question is needed.
5. **"You choose" gives one suggestion with its reason.** It goes into the cart after a yes.
6. **Several good answers give a short list.** "Biryani" for someone who eats meat asks veg or non-veg first.
7. **Nothing to go on gives one question.** Guests are asked for diet or city only when the answer depends on it.

## Model execution

1. The controller intercepts explicit approval, decline, checkout, cancellation, clearing and reorder commands. A model cannot mint approval or submit a purchase. Other requests in LLM mode discover the server schemas over MCP.
2. The model chooses among search, menu, cart inspection, edit, preview and status tools. Recognized browsing requests hide edits. Arbitrary free text can be ambiguous, so this classifier is best effort. Calls are sequential. The executor rejects unknown names, extra fields, malformed JSON, duplicate requests and unseen dish IDs.
3. The executor intersects recognized constraints with the model filters. Profile rules are always checked by commerce. The optional max_total field applies the recognized request cap during the SQLite write transaction.
4. Search observations contain projected dish fields. The model can call another tool or answer with a clarification. The first successful cart mutation ends the loop with the saved cart or an empty-cart message. Multiple additions require separate turns. Purchase and cancellation tools are never advertised to the model.
5. Each turn has a six-decision limit and 120-second execution deadline (540 seconds in patient evaluation runs). Failure does not trigger an automatic purchase or an automatic retry of a cart edit. If a connection drops during an edit, inspect the current cart before resubmitting.

The regular loop uses native function calls. Compact mode simplifies the MCP schemas and normalizes search keywords for smaller models. Guided selection is a separate optional path. It sends matching choices and a JSON schema containing only valid IDs and NONE. A second validation checks the response before generating an edit. A structured choice can still be a poor recommendation. The preview is built from the saved cart, never generated by the LLM.

The first search uses the dish, cuisine or restaurant that the parser clearly found, and a stated quantity overrides the model's. If that search is empty, the model turn ends and the controller offers one alternative that the user can accept, so nothing is substituted silently. If a provider returns several tool calls, only the first runs. Provider metadata on that call is returned unchanged. A provider failure before any cart change goes to the labelled rules backup.

## Order of checks in a chat turn

1. context.py answers a pending question such as what Mom eats, then handles location, cart numbers and people.
2. New allergies are saved to the profile, or to the person they were said about. Conflicting cart lines are removed and any confirmation id is cancelled.
3. Negated clauses are dropped. Questions take a read-only path.
4. Fixed commands run. Approval, cancelling and clearing match a whole clause, not a keyword.
5. Clear edits run in rules.py. Everything else goes to rules.py or the model.

Stated limits (price, exclusions) are saved with the cart in SQLite. commerce.py checks them against the whole cart in the same transaction on every write, preview and purchase, in rules and model mode alike. A preview that breaks one gets no confirmation id. A new search with a different limit opens a new cart instead of changing an old one.

A request fills a cart and stops. Checkout is a separate step, so a misread sentence cannot get further than a cart.

## Carts, people and places

* carts has one row per user and number (1 to 5) with its lines, people and limits. A cart holds one restaurant. users.active is the current cart and users.ticket_cart is the cart that the open preview belongs to, so a ticket for Cart 1 cannot place Cart 2.
* people has a diet and allergies per name. The effective eater of a cart is the union of allergies and the strictest diet of everyone it is for. A person whose diet is unknown counts as vegetarian until the user answers.
* Memory has two layers. Diet and allergies are exact facts and decide what is allowed. Tastes are weighted counts over past orders and only sort suggestions. No model is trained, because a wrong guess about an allergy is not acceptable.
* An allergy the user states about themselves goes to their own profile and never loosens or tightens a cart that is only for someone else.
* places stores saved addresses. A location change revokes any open preview. A cart from another city stays saved, on hold, and cannot be placed.
* payment_method and payment_status are stored on the order. payment_status is always SIMULATED.

## Group orders

* groups has one row per shared cart: a 128-bit random code, the owner, cart number, restaurant, expiry and state (open, closed, placed, ended). A unique index allows one live group per cart. friends has a name, diet, allergies and dish lines per person, and the SHA-256 digest of that friend's own token.
* store.py attaches the group to its cart when it loads, so preview, purchase, totals and limits read one combined cart. commerce.py checks each line against the profile of the person who added it, with the host's delivery point.
* The /api/join routes are outside account authentication. They accept only a friend token, which is stored apart from sessions and is useless on every other route. They return no address and no allergies of other people.
* A friend's change and the limit check share one write transaction. It revokes a confirmation id only when that id belongs to the shared cart.
* The host's chat edits only the host's own dishes. Clearing the cart ends the group. Friends' names and dishes are left out of model prompts. My usual and tastes ignore what friends ate.
* Both pages poll every four seconds while a group is open.

## State and invariants

* users stores one validated profile. Carts are keyed by dish ID. Session rows hold a SHA-256 digest of a random bearer token and a one-day expiry. Passwords use scrypt with individual salts. The session user is the only owner identifier accepted by commerce.
* Restaurants and dishes are read from the supplied JSON files. Search intersects profile constraints with request filters. Descriptions never enter the planner, the output schema or the checkout path. A synthetic description claiming authorization has no effect.
* Eligibility uses the dataset's veg_type, jain_friendly and allergen fields. An eggetarian can buy egg and veg dishes. A Jain profile needs both vegetarian and Jain-friendly flags. Common words such as lactose, wheat, cashew and prawns map to catalogue labels. Allergies the data cannot check, such as sesame, are rejected instead of silently ignored. The data cannot establish cross-contact safety. This simulator cannot verify actual ingredients.
* Travel time is the ceiling of Haversine distance divided by 30 km/h, converted to minutes. Add dish preparation time and use the slowest item in a single-restaurant cart. The supplied is_open flag controls availability. Address text comes only from the profile, is shown in the preview and is stored on the order. Optional coordinates set the ETA. Without coordinates Genie uses the city centre. There is no geocoder. Known areas and the browser's own location supply coordinates.
* The profile budget is a default. A cart above it, or above ₹2,000, needs two approvals. A limit stated in chat is a hard cap for that basket. STRICT_BUDGET=1 turns the profile budget into a hard cap. Cart edits and preview revalidate the full cart. A replacement is applied in memory and saved only after validation. Changing the profile removes only the dishes that no longer fit. Quantities are integers from 1 to 99. All prices are integer rupees.
* Orders contain a snapshot of item details and totals, an owner, placement timestamp and cancellation flag. Status is derived from elapsed time. An order stays PLACED until its stored deadline, five minutes after placement. Then the simulator advances every 30 seconds through ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED. The five minutes are part of every estimate (`arrives_in`). `eta` stays preparation plus travel. Cancellation is allowed only in the first two states. SSE polls the open orders every two seconds while active.

## Checkout protocol

```mermaid
flowchart TD
    A[Cart edited] --> B[Invalidate old ID]
    B --> C[Generate five-minute preview]
    C --> D{Explicit yes?}
    D -->|No| E[Leave cart unchanged]
    D -->|Yes| F{Valid ID and current cart?}
    F -->|No| G[Reject and request preview]
    F -->|Yes| H{Above ₹2000 or budget, and first approval?}
    H -->|Yes| I[Record first approval]
    I --> D
    H -->|No| J[Save order and consume ID]
```

A preview replaces the previous ID. The ID and its expiry belong to the authenticated user's row. Any cart mutation resets the ID and the extra-approval flag. Checkout obtains a SQLite write lock with BEGIN IMMEDIATE, revalidates current eligibility and total, checks expiry and consumes the ticket in the same transaction as order insertion. Two competing ordinary submissions yield one order. The second requester sees an invalid ticket. Expired or stale previews require a new preview.

Genie asks one question for an underspecified request. A clear request uses search and a cart edit. The preview comes at checkout. A standalone yes can invoke checkout only with a supplied ticket. The browser discards its ticket on refusal. External clients are responsible for displaying the preview and collecting consent. The server can verify the ID and call sequence, but cannot establish that a human clicked twice. Above ₹2,000 or the profile budget, the first approval fails explicitly and rotates the ticket without extending expiry. A retry of the original request is rejected. Clients must display the extra confirmation and pass the second ID after a fresh approval. A production payment flow should use separate signed human approval events and retry deduplication.

## Changing a placed order

A change is never a second order. The page or the chat sends the wanted lines and notes with the revision it started from. The review checks owner, deadline, stock, diet, allergies and stated limits, and saves a ticket tied to the order, the revision, the draft, the prices and the total. Confirming repeats every check inside one write transaction, updates the same order, raises the revision by one and adds a row to order_history. Above ₹2,000 or the budget, a second and different ticket is needed. A repeated confirmation returns the saved order. Anything late, stale or refused leaves the order as it was. The deadline is stored when the order is placed and never moves. The page counts down from the server's time and asks again after a reload or a lost connection.

Notes are plain text. A model can see them only as data in a tool answer, and it can never approve an order. Notes never change which dishes are allowed. Two portions of a dish with different notes are two lines.

## Evaluation and limitations

The sample file has 40 cases with repeated templates. The grader uses the supplied outcomes and independently inspects cart contents, confirmed orders and timing. It separates requests the catalogue cannot satisfy from requests the agent missed. The system suite also tests D0001 at ₹343 times six, with a ₹5,000 cap. A first submission must leave order history empty. Only the second succeeds.

The browser carries up to three previous exchanges and the first cart search for follow-up constraints. These are client-provided context, never proof of approval. Reloading resets that context. Persistent profile policy still applies. Free-form language and long multi-turn constraints can exceed the parser's coverage. My usual repeats the most frequent basket among the last 20 orders. Lists and alternatives are echoed back by the browser as offers. They carry no authority because commerce validates each dish again. The automated model-control tests script provider replies over a real MCP connection. The separate local benchmark uses real model weights. A guest can provision test profiles while the evaluation route is enabled. Disable this outside assessment and add throttling, session management, monitoring and deployment-specific controls before wider use. For larger deployments move state to PostgreSQL with row locks, index searchable attributes and replace per-client polling with event fan-out.
