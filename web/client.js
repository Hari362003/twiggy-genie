const initial = {
  city: "Bengaluru",
  diet: "veg",
  budget: 500,
  allergens: [],
  address: "City centre",
  // These two are defaults, not facts, so Genie asks before it relies on them.
  unsure: ["diet", "city"],
};
// First visit: sign in, create an account or choose guest mode on the login page.
const entered = sessionStorage.token || sessionStorage.guest;
if (!entered) location.replace("/login");
const PAY = { upi: "UPI", card: "Card", cod: "Cash on delivery" };
let token = sessionStorage.token,
  profile = initial,
  carts = [],
  ticket = "",
  previous = "",
  context = [],
  offers = [],
  pending = null,
  payment = "upi",
  busy = false,
  aloud = false,
  heard = "",
  areas = {},
  watch;

const people = (names) =>
  names.map((n) => (n === "me" ? "you" : n)).join(" and ");

async function api(path, body, method) {
  const r = await fetch("/api/" + path, {
    method: method || (body ? "POST" : "GET"),
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + (token || ""),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (r.status === 401) {
    sessionStorage.clear();
    location.href = "/login";
    throw Error("Sign in again");
  }
  if (!r.ok) {
    const e = await r.json();
    throw Error(
      typeof e.detail === "string"
        ? e.detail
        : e.detail?.[0]?.msg || "Sign in to continue",
    );
  }
  return r;
}
async function json(...args) {
  return (await api(...args)).json();
}
function message(t, cls = "bubble", tag = "div") {
  $("hero").hidden = $("near").hidden = true;
  const el = node($("feed"), tag, t, cls);
  scrollFeed();
  return el;
}
function scrollFeed() {
  $("feed").scrollTop = $("feed").scrollHeight;
}
function remember(data) {
  token = sessionStorage.token = data.token;
}

// Carts

function current() {
  return carts.find((c) => c.active) || { number: 1, items: [], quantity: 0, total: 0, people: [], limits: {} };
}
const busyCart = (c) => c.quantity > 0 || !!c.group;
async function refresh() {
  const known = profile.lat != null || profile.address !== "City centre";
  $("loc-lead").textContent = known ? "Deliver to" : "Set your location";
  $("loc-name").textContent = known
    ? profile.address + (profile.address.includes(profile.city) ? "" : ", " + profile.city)
    : profile.city;
  $("loc").title = $("loc-name").textContent;
  $("account").textContent = sessionStorage.member ? "Sign out" : "Sign in";
  $("who").textContent = sessionStorage.member || "Guest";
  $("summary").textContent = [
    profile.unsure?.includes("diet") ? "Diet not set" : DIETS[profile.diet] || profile.diet,
    rupees(profile.budget) + " budget",
    ...profile.allergens.map((a) => "No " + words(a)),
  ].join(" · ");
  carts = (await json("carts")).carts;
  drawCarts();
}
function drawCarts() {
  const cart = current();
  const several = carts.length > 1 || cart.number > 1;
  $("cart-title").textContent = several ? "Cart " + cart.number : "Your cart";
  $("count").textContent = cart.quantity;
  $("carts").replaceChildren();
  $("carts").hidden = !several && !busyCart(cart);
  for (const c of carts) {
    const label = "Cart " + c.number + (c.people.length ? " · " + people(c.people) : "") + (c.group ? " · Group" : "");
    const tab = button($("carts"), label, "cart-tab", async () => {
      carts = (await json(`carts/${c.number}/use`, {})).carts;
      stale();
      drawCarts();
    });
    tab.setAttribute("aria-pressed", c.active);
  }
  if (busyCart(cart) && carts.length < 5)
    button($("carts"), "New cart", "cart-tab new", async () => {
      await json("carts", {});
      stale();
      await refresh();
    });
  $("cart-error").textContent = cart.problem ? cart.problem + " This cart is on hold." : "";
  $("total").textContent = rupees(cart.total);
  $("checkout").disabled = !cart.quantity || !!cart.problem;
  $("checkout").textContent = cart.quantity
    ? "Checkout · " + rupees(cart.total)
    : "Checkout";
  $("clear").hidden = !cart.quantity;
  $("items").replaceChildren();
  if (!busyCart(cart)) {
    const e = node($("items"), "div", "Your cart is empty", "empty");
    node(e, "p", "Ask for a dish and it will show up here.");
  } else {
    const who = cart.people.length ? " · for " + people(cart.people) : "";
    node($("items"), "p", [cart.restaurant, cart.eta && cart.eta + " min"].filter(Boolean).join(" · ") + who);
  }
  if (cart.group) node($("items"), "h3", "Your dishes");
  if (cart.group && !cart.items.length) node($("items"), "p", "You haven't added anything yet.");
  for (const i of cart.items) {
    const row = node($("items"), "div", "", "row line");
    node(row, "strong", i.quantity + " × " + i.name);
    node(row, "span", rupees(i.price * i.quantity), "amount");
    const tools = node($("items"), "div", "", "row");
    stepper(tools, i, cart.number);
    if (cart.group?.friends.length) {
      const on = cart.group.shared.includes(i.id);
      const split = button(tools, on ? "Split ✓" : "Split", "btn", groupAct(cart, "/shared", { dish_id: i.id, on: !on }, "PUT"));
      split.ariaLabel = `Split ${i.name} with everyone`;
      split.setAttribute("aria-pressed", on);
    }
  }
  drawGroup(cart);
  const { max_price: cap, exclude = [], avoid = [] } = cart.limits;
  const stated = [
    ...(cap ? ["up to " + rupees(cap)] : []),
    ...[...exclude, ...avoid].map((x) => "no " + words(x)),
  ];
  $("limits").hidden = !stated.length;
  $("limits").replaceChildren();
  node($("limits"), "span", "You asked for: " + stated.join(", "));
  button($("limits"), "Remove", "btn", async () => {
    await api("limits", undefined, "DELETE");
    stale();
    await refresh();
  });
}

// Group orders. Friends change the cart from their own page, so this one looks for news.

const groupAct = (cart, path, body, method) => async () => {
  try {
    carts = (await json(`group/${cart.number}${path}`, body, method)).carts;
    stale();
    drawCarts();
  } catch (e) {
    $("cart-error").textContent = e.message;
  }
};
function drawGroup(cart) {
  const box = $("group");
  box.replaceChildren();
  box.hidden = !busyCart(cart);
  if (box.hidden) return;
  if (!cart.group) {
    button(box, "Order with friends", "btn outline", () => openGroup(cart.restaurant_id));
    return;
  }
  const { friends, open } = cart.group;
  const act = (...args) => groupAct(cart, ...args);
  const head = node(box, "div", "", "row");
  node(head, "h3", "Group order");
  if (cart.group.link) button(head, "Share link", "btn", () => openGroup(cart.restaurant_id));
  if (!friends.length) node(box, "p", "No friends have joined yet.");
  for (const f of friends) {
    const row = node(box, "div", "", "row friend");
    const text = node(row, "div");
    node(text, "strong", f.name);
    node(text, "span", eats(f), "card-facts");
    button(row, "Remove", "btn", act("/friends/" + f.id, undefined, "DELETE")).ariaLabel =
      `Remove ${f.name} and their dishes`;
    for (const i of f.items) {
      const line = node(box, "div", "", "row friend-line");
      node(line, "span", `${i.quantity} × ${i.name}`);
      node(line, "span", rupees(i.price * i.quantity), "amount");
    }
    if (!f.items.length) node(box, "p", "Nothing added yet.");
  }
  if (friends.length) {
    node(box, "h3", "Who owes what");
    for (const [name, owes] of [["You", cart.group.you_owe], ...friends.map((f) => [f.name, f.owes])]) {
      const row = node(box, "div", "", "row friend-line");
      node(row, "span", name);
      node(row, "span", rupees(owes), "amount");
    }
    node(box, "p", "For your own reckoning. One person pays the demo order.", "facts");
  }
  if (!open) node(box, "p", "Friends can't join or change anything now.");
  const foot = node(box, "div", "", "row");
  button(foot, open ? "Stop changes" : "Allow changes", "btn", act("", { open: !open }, "PUT"));
  button(foot, "End group order", "btn", act("", undefined, "DELETE"));
}
function openGroup(restaurant) {
  const cart = carts.find((c) => c.group && c.active && c.restaurant_id === restaurant);
  $("group-error").textContent = "";
  $("group-form").hidden = !!cart;
  $("group-link").hidden = !cart;
  $("group-form").dataset.restaurant = restaurant;
  if (cart) {
    $("link").value = `${location.origin}/join/${cart.group.code}`;
    $("copy").textContent = "Copy link";
    $("send-link").hidden = !navigator.share;
  } else $("host").value = localStorage.host || "";
  const cap = (cart || current()).limits.max_price;
  $("group-limit").textContent = cap
    ? `You asked for up to ${rupees(cap)}. That covers everyone's dishes together. Remove it in the cart if friends need more.`
    : "";
  if ($("menu").open) $("menu").close();
  if (!$("group-dialog").open) $("group-dialog").showModal();
}
$("group-form").onsubmit = async (e) => {
  e.preventDefault();
  const restaurant = $("group-form").dataset.restaurant;
  const host = $("host").value.trim();
  try {
    await json("group", { restaurant_id: restaurant, host });
    localStorage.host = host;
    await refresh();
    openGroup(restaurant);
  } catch (err) {
    $("group-error").textContent = err.message;
  }
};
$("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("link").value);
    $("copy").textContent = "Copied";
  } catch {
    $("link").select();
    $("group-error").textContent = "Copy the selected link yourself.";
  }
};
$("send-link").onclick = () =>
  navigator
    .share({ title: "Order with me on Twiggy Genie", url: $("link").value })
    .catch(() => {});
const friendsOf = (list) =>
  Object.fromEntries(
    list.filter((c) => c.group).map((c) => [c.group.code, { cart: c, friends: c.group.friends }]),
  );
async function lookForFriends() {
  if (busy || document.hidden || !carts.some((c) => c.group)) return;
  const before = JSON.stringify(carts);
  const next = (await json("carts")).carts;
  if (busy || JSON.stringify(carts) !== before || JSON.stringify(next) === before) return;
  const was = friendsOf(carts);
  carts = next;
  const news = [];
  let dishes = false;
  for (const [code, { cart, friends }] of Object.entries(friendsOf(next)))
    for (const f of friends) {
      const old = was[code]?.friends.find((x) => x.id === f.id);
      if (!old) news.push(`${f.name} joined Cart ${cart.number}.`);
      if (JSON.stringify(old?.items || []) !== JSON.stringify(f.items)) {
        dishes = true;
        news.push(`${f.name} now has ${f.items.map((i) => `${i.quantity} × ${i.name}`).join(", ") || "no dishes"}.`);
      }
    }
  const checking = !!ticket;
  if (dishes) stale();
  drawCarts();
  if (!news.length) return;
  message(news.join(" ") + (checking && dishes ? " Check the order again before you pay." : ""), "status news");
  if (checking && dishes) suggestions([`Checkout cart ${current().number}`]);
}
setInterval(() => lookForFriends().catch(() => {}), 4000);

function stepper(parent, dish, cart, after = refresh) {
  const box = node(parent, "div", "", "stepper");
  const change = (n) => async () => {
    try {
      const r = await json("commerce/add_to_cart", {
        dish_id: dish.id,
        cart,
        ...(n ? { action: "set", quantity: n } : { action: "remove" }),
      });
      if (!r.ok) throw Error(r.error);
      stale();
      await refresh();
      if (after !== refresh) await after();
    } catch (e) {
      // Never leave a quantity on screen that was not saved.
      ($("menu").open ? $("menu-error") : $("cart-error")).textContent = e.message;
    }
  };
  button(box, "−", "step", change(dish.quantity - 1)).ariaLabel = "One less " + dish.name;
  node(box, "span", dish.quantity);
  button(box, "+", "step", change(dish.quantity + 1)).ariaLabel = "One more " + dish.name;
  return box;
}
// A changed cart ends any open checkout, on screen as well as on the server.
function stale() {
  ticket = "";
  for (const el of document.querySelectorAll(".pay")) {
    el.classList.add("old");
    for (const c of el.querySelectorAll("button, input")) c.disabled = true;
  }
}
async function pick(dish) {
  const before = current();
  const r = await json("pick", { dish_id: dish.id });
  stale();
  await refresh();
  const moved = busyCart(before) && r.cart !== before.number;
  return (
    `Added ${dish.name} to Cart ${r.cart}.` +
    (moved ? ` It is from a different restaurant, so Cart ${before.number} is unchanged.` : "")
  );
}

// Restaurants and dishes

function shelf(parent, cards, label) {
  const box = node(parent, "div", "", "shelf");
  const row = node(box, "div", "", "shelf-row");
  row.setAttribute("role", "list");
  row.setAttribute("aria-label", label);
  row.tabIndex = 0;
  for (const c of cards) {
    const card = node(row, "article", "", "card");
    card.setAttribute("role", "listitem");
    const open = button(card, "", "card-main", () => openMenu(c.restaurant_id));
    open.setAttribute("aria-label", `Open the menu of ${c.restaurant}`);
    open.append(art(c.cuisine));
    if (c.tag) node(open, "span", c.tag, "tag");
    node(open, "strong", c.restaurant, "card-name");
    node(open, "span", `${c.rating} ★ · ${c.eta} min · ${c.cuisine}`, "card-facts");
    if (c.dish) {
      const line = node(card, "div", "", "card-dish");
      const text = node(line, "div");
      kind(text, c.dish.veg_type);
      node(text, "span", c.dish.name, "dish-name");
      node(text, "strong", rupees(c.dish.price), "amount");
      button(line, "Add", "btn add", async (e) => {
        if (busy) return;
        const el = e.currentTarget;
        el.disabled = true;
        try {
          const said = await pick(c.dish);
          message(said);
          noteTurn(`Add ${c.dish.name} from ${c.restaurant}`, said);
          suggestions([`Checkout cart ${current().number}`, "Make it two", `Show the menu of ${c.restaurant}`]);
        } catch (err) {
          message(err.message + " Nothing was added.");
        }
        el.disabled = false;
      }).setAttribute("aria-label", `Add ${c.dish.name} from ${c.restaurant}`);
    } else {
      node(open, "span", `${c.dishes} dishes for you, from ${rupees(c.price_from)}`, "card-facts");
    }
  }
  const slide = (way) => () => row.scrollBy({ left: way * row.clientWidth * 0.8, behavior: "smooth" });
  const back = button(box, "‹", "slide back", slide(-1));
  const next = button(box, "›", "slide next", slide(1));
  back.ariaLabel = "Earlier restaurants";
  next.ariaLabel = "More restaurants";
  const show = () => {
    back.hidden = row.scrollLeft < 8;
    next.hidden = row.scrollLeft + row.clientWidth > row.scrollWidth - 8;
  };
  row.onscroll = show;
  new ResizeObserver(show).observe(row);
  return box;
}
let openPlace = "";
async function openMenu(id) {
  openPlace = id;
  $("menu-filter").value = "";
  $("menu-error").textContent = "";
  if (await drawMenu()) {
    if (!$("menu").open) $("menu").showModal();
    $("menu").scrollTop = 0;
  }
}
async function drawMenu() {
  const r = await json("commerce/get_menu", { restaurant_id: openPlace });
  if (!r.ok) {
    message(r.error);
    return false;
  }
  const place = r.restaurants[0];
  $("menu-title").textContent = place.name;
  $("menu-facts").textContent = [
    place.cuisine,
    place.rating + " ★",
    "Open " + place.open_hours,
    place.travel_minutes + " min away, plus cooking",
    r.note,
  ]
    .filter(Boolean)
    .join(" · ");
  const list = $("menu-list");
  const find = $("menu-filter").value.trim().toLowerCase();
  list.replaceChildren();
  const dishes = r.items
    .filter((i) => i.name.toLowerCase().includes(find))
    .sort((a, b) => b.rating - a.rating);
  if (!dishes.length)
    node(list, "p", find ? "No dish here matches that." : "Nothing here suits this cart.", "facts");
  const held = carts.filter((c) => c.restaurant_id === openPlace && c.items.length);
  const cart = held.find((c) => c.active) || held.find((c) => String(c.people) === String(current().people));
  for (const d of dishes) {
    const row = node(list, "div", "", "dish");
    dishText(row, d);
    const inCart = cart?.items.find((i) => i.id === d.id);
    if (inCart) stepper(row, inCart, cart.number, drawMenu);
    else
      button(row, "Add", "btn add", async (e) => {
        e.currentTarget.disabled = true;
        $("menu-error").textContent = "";
        try {
          noteTurn(`Add ${d.name} from ${place.name}`, await pick(d));
        } catch (err) {
          $("menu-error").textContent = err.message;
        }
        await drawMenu();
      }).setAttribute("aria-label", "Add " + d.name);
  }
  const n = cart ? cart.quantity : 0;
  $("menu-done").textContent = n
    ? `Done · Cart ${cart.number}, ${n} item${n > 1 ? "s" : ""}, ${rupees(cart.total)}`
    : "Back to chat";
  return true;
}
$("menu-filter").oninput = drawMenu;
$("menu-group").onclick = () => openGroup(openPlace);
$("menu").onclose = () => {
  const cart = current();
  if (cart.restaurant_id === openPlace && cart.items.length) {
    const said = `Cart ${cart.number} from ${cart.restaurant}: ${cart.items.map((i) => i.quantity + " × " + i.name).join(", ")}. Total ${rupees(cart.total)}.`;
    message(said);
    suggestions([`Checkout cart ${cart.number}`, "Show me restaurants"]);
  }
};

// Checkout

function payCard(r, again) {
  const box = node($("feed"), "section", "", "pay");
  const who = r.people.length ? " for " + people(r.people) : "";
  node(box, "h3", `Cart ${r.cart}${who}`);
  const eta = Math.max(...r.items.map((i) => i.eta));
  node(box, "p", `${r.items[0].restaurant} · about ${eta} min`, "facts");
  for (const i of r.items) {
    const row = node(box, "div", "", "row");
    node(row, "span", `${i.quantity} × ${i.name}${i.who ? " for " + i.who : ""}`);
    node(row, "span", rupees(i.price * i.quantity), "amount");
  }
  const total = node(box, "div", "", "row total");
  node(total, "span", "Total");
  node(total, "span", rupees(r.total), "amount");
  node(box, "p", `Delivered to ${r.address}`, "facts");
  if (r.delivery_note) node(box, "p", `Your note: ${r.delivery_note}`, "facts");
  const ways = node(box, "fieldset", "", "ways");
  node(ways, "legend", "Pay with (demo, no money is taken)");
  for (const [key, name] of Object.entries(PAY)) {
    const label = node(ways, "label", "", "way");
    const input = node(label, "input");
    input.type = "radio";
    input.name = "pay-" + r.confirmation_id;
    input.checked = key === payment;
    input.onchange = () => {
      payment = key;
      name_();
    };
    label.append(name);
  }
  const go = button(box, "", "btn primary", () => ask("yes"));
  const name_ = () => {
    go.textContent = again
      ? `Yes, I am sure · ${rupees(r.total)}`
      : (payment === "cod" ? "Place order · " : "Pay and place order · ") + rupees(r.total);
  };
  name_();
  button(box, "Not yet", "btn", () => ask("no"));
}
function drawOrders(live, latest) {
  const box = $("tracking");
  const shown = live.length ? live : latest ? [latest] : [];
  box.hidden = !shown.length;
  box.replaceChildren();
  for (const o of shown) {
    const el = node(box, "div", "", o.status === "CANCELLED" ? "status off" : "status");
    node(el, "strong", `${o.items[0].restaurant} · ${sentence(o.status)}`);
    node(el, "span", `${rupees(o.total)} · ${PAY[o.payment_method]}, simulated`, "status-facts");
    if (o.status !== "CANCELLED") {
      stages(el, o.status);
    }
  }
}
async function stream(response, cb) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    const parts = buf.split("\n");
    buf = parts.pop();
    for (const line of parts)
      if (line) cb(JSON.parse(line.replace(/^data: /, "")));
  }
}
const seen = {};
async function track() {
  watch?.abort();
  watch = new AbortController();
  try {
    const r = await fetch("/api/events", {
      headers: { Authorization: "Bearer " + token },
      signal: watch.signal,
    });
    if (r.ok)
      await stream(r, ({ order, live }) => {
        drawOrders(live, order);
        for (const o of order && !live.some((x) => x.order_id === order.order_id) ? [...live, order] : live) {
          // The first sight of an order is its current state. Only later changes are news.
          const old = seen[o.order_id];
          seen[o.order_id] = o.status;
          if (old && old !== o.status)
            message(`${o.items[0].restaurant}: ${sentence(o.status)}`, "status news");
        }
      });
  } catch (e) {
    if (e.name !== "AbortError") {
      $("tracking").hidden = false;
      $("tracking").textContent = "Live updates stopped. Say track my order to check.";
    }
  }
}

// Chat

function suggestions(list) {
  document.querySelectorAll(".replies").forEach((el) => el.remove());
  if (!list.length) return;
  const box = node($("feed"), "div", "", "chips replies");
  for (const text of list)
    button(box, text, "chip", () =>
      text === "Set my location" ? openLocation() : ask(text),
    );
  scrollFeed();
}
function noteTurn(question, answer) {
  context = [...context, { question: question.slice(0, 800), answer: answer.slice(0, 1200) }].slice(-3);
}
async function ask(text) {
  if (busy || !text.trim()) return;
  hush();
  if (/^(?:please )?(?:read|say) (?:that|it|this)(?: out)?(?: loud| aloud)?[.!]?$/i.test(text.trim())) {
    $("text").value = "";
    message(text, "bubble me");
    return speak() || message(heard ? "This browser can't read aloud." : "There's nothing to read out yet.");
  }
  busy = true;
  const held = ticket;
  $("text").value = "";
  $("activity").textContent = "Genie is checking the kitchens…";
  message(text, "bubble me");
  suggestions([]);
  stale();
  const steps = message("", "steps", "details"),
    used = node(steps, "summary", "Checking"),
    trace = node(steps, "div", "", "trace"),
    answer = message("");
  let done;
  try {
    const res = await api("chat", {
      text,
      confirmation_id: held,
      previous,
      context,
      offers,
      pending,
      payment,
    });
    await stream(res, (e) => {
      if (e.tool)
        trace.textContent +=
          (trace.textContent ? "\n" : "") + (e.ok ? "✓ " : "× ") + e.summary;
      if (e.delta) answer.textContent += e.delta;
      if (e.error) answer.textContent = e.error;
      if (e.message) done = e;
      scrollFeed();
    });
    if (done) await finish(done, text, used, trace, answer);
  } catch (e) {
    answer.textContent = e.message;
  } finally {
    busy = false;
    $("activity").textContent = "";
    // A stated allergy or a new place may have changed the profile.
    if (token) profile = await json("profile");
    await refresh();
    scrollFeed();
  }
}
async function finish(e, text, used, trace, answer) {
  answer.textContent = e.lead || e.message;
  ticket = e.result?.confirmation_id || "";
  offers = e.offers;
  pending = e.pending;
  payment = e.payment || payment;
  const by = e.usage?.fallback
    ? "Backup rules (model unavailable)"
    : e.usage?.requests
      ? `${e.usage.model} · ${e.usage.requests} model calls`
      : "Rules";
  const calls = trace.textContent.split("\n").filter(Boolean).length;
  used.parentNode.hidden = !calls && !e.usage?.requests;
  used.textContent = `${by} · ${calls} step${calls === 1 ? "" : "s"}`;
  if (e.notice) {
    const box = node($("feed"), "div", "", "notice");
    const face = node(box, "img");
    face.src = "/brand/genie-careful.svg";
    face.alt = "";
    node(box, "span", e.notice);
  }
  if (e.cards.length) shelf($("feed"), e.cards, "Restaurants that match");
  if (ticket) payCard(e.result, e.result.ok === false);
  suggestions(e.suggest);
  if (e.result?.order || /^clear( cart)?$/i.test(text.trim())) {
    previous = "";
    context = [];
  } else if (!e.usage?.error && !/^(yes|confirm|no|haan|place order|yes please)$/i.test(text.trim())) {
    noteTurn(text, e.message);
  }
  if (trace.textContent.includes("search_restaurants") && e.result?.items?.length && !previous)
    previous = text;
  if (e.result?.order) track();
  if (e.menu) await openMenu(e.menu);
  if (e.open === "location") openLocation();
  if (e.open === "memory") openMemory();
  if (e.open === "group") {
    await refresh();
    openGroup(current().restaurant_id);
  }
  heard = spoken(e);
  if (aloud) speak();
}
$("compose").onsubmit = (e) => {
  e.preventDefault();
  ask($("text").value);
};
// Openers follow the clock. A past order adds "My usual".
async function welcome() {
  const h = new Date().getHours(),
    meal =
      h < 11
        ? ["Idli under ₹200", "Something quick and mild"]
        : h < 16
          ? ["Veg thali", "A light lunch under ₹300"]
          : h < 19
            ? ["Street food under ₹150", "Something sweet"]
            : ["Spicy dinner under ₹300", "Dosa for two"];
  const chips = [...meal, "Surprise me", "Kuch teekha 300 ke andar"];
  const [past, home] = await Promise.all([json("usual"), json("home")]);
  if (past.items.length) chips.unshift("My usual from " + past.items[0].restaurant);
  $("openers").replaceChildren();
  for (const c of chips) button($("openers"), c, "chip", () => ask(c));
  $("near").replaceChildren();
  $("near").hidden = !home.cards.length || $("hero").hidden;
  node($("near"), "h2", "Open near you");
  shelf($("near"), home.cards, "Open near you");
}
$("checkout").onclick = () => ask("checkout cart " + current().number);
$("clear").onclick = () => ask("clear cart " + current().number);

// Location

async function openLocation() {
  const data = await json("places");
  areas = data.areas;
  $("place-error").textContent = "";
  $("city").replaceChildren(...Object.keys(areas).map((c) => new Option(c)));
  $("city").value = profile.city;
  fillAreas();
  const area = areas[profile.city].find((a) => profile.address.includes(a));
  $("area").value = area || "";
  $("address").value = area === profile.address || profile.address === "City centre" || profile.address.startsWith("Current location") ? "" : profile.address;
  $("label").value = "";
  $("saved").replaceChildren();
  for (const s of data.saved) {
    const row = node($("saved"), "div", "", "row saved");
    const go = button(row, "", "btn saved-go", () => move({ label: s.label }));
    node(go, "strong", s.label);
    node(go, "span", `${s.address}, ${s.city}`, "card-facts");
    button(row, "Forget", "btn", async () => {
      await api("places/" + encodeURIComponent(s.label), undefined, "DELETE");
      openLocation();
    }).ariaLabel = "Forget " + s.label;
  }
  if (!$("location").open) $("location").showModal();
}
function fillAreas() {
  $("area").replaceChildren(
    new Option("City centre", ""),
    ...areas[$("city").value].map((a) => new Option(a)),
  );
}
$("city").onchange = fillAreas;
async function move(place) {
  $("place-error").textContent = "";
  try {
    const r = await json("location", place);
    profile = r.profile;
    sessionStorage.located = "1";
    $("location").close();
    stale();
    offers = [];
    await refresh();
    if ($("hero").hidden) {
      message(r.message);
      noteTurn("Change my location", r.message);
      suggestions(["Show me what's open", "What's the fastest?"]);
    } else await welcome();
  } catch (e) {
    $("place-error").textContent = e.message;
  }
}
$("place").onsubmit = (e) => {
  e.preventDefault();
  move({
    city: $("city").value,
    area: $("area").value,
    address: $("address").value.trim(),
    label: $("label").value.trim(),
  });
};
$("locate").onclick = () => {
  $("place-error").textContent = "";
  if (!navigator.geolocation) {
    $("place-error").textContent = "This browser can't share a location. Pick an area instead.";
    return;
  }
  $("locate").textContent = "Finding you…";
  const over = () => ($("locate").textContent = "Use my current location");
  navigator.geolocation.getCurrentPosition(
    (p) => {
      over();
      move({ lat: p.coords.latitude, lng: p.coords.longitude });
    },
    () => {
      over();
      $("place-error").textContent = "I couldn't get your location. Pick an area instead.";
    },
    { timeout: 10000, maximumAge: 60000 },
  );
};
$("loc").onclick = openLocation;

// Memory

async function openMemory() {
  const data = await json("memory");
  for (const id of ["warning", "person-error"]) $(id).textContent = "";
  for (const id of ["diet", "person-diet"])
    $(id).replaceChildren(...Object.entries(DIETS).map(([k, v]) => new Option(v, k)));
  $("diet").value = profile.diet;
  $("budget").value = profile.budget;
  choices($("mine"), profile.allergens);
  $("use-history").checked = !data.wishes.quiet;
  $("plain").checked = !!data.wishes.plain;
  $("spice").value = data.wishes.spice || "";
  $("taste").textContent = data.taste.orders
    ? `From your last orders: you like ${data.taste.cuisines.join(", ")}, and often pick ${data.taste.dishes.join(", ")}. I use this to order suggestions.`
    : "After your first order I also learn which cuisines and dishes you like.";
  $("people").replaceChildren();
  for (const p of data.people) {
    const row = node($("people"), "div", "", "row saved");
    const text = node(row, "div");
    node(text, "strong", p.name);
    node(
      text,
      "span",
      eats(p),
      "card-facts",
    );
    button(row, "Edit", "btn", () => editPerson(p)).ariaLabel = "Edit " + p.name;
    button(row, "Forget", "btn", async () => {
      await api("people/" + encodeURIComponent(p.name), undefined, "DELETE");
      stale();
      await refresh();
      openMemory();
    }).ariaLabel = "Forget " + p.name;
  }
  editPerson({ name: "", diet: "veg", allergens: [] });
  if (!$("modal").open) $("modal").showModal();
}
function editPerson(p) {
  $("person-name").value = p.name;
  $("person-diet").value = p.diet || "veg";
  choices($("theirs"), p.allergens);
  if (p.name) $("person-name").focus();
}
$("use-history").onchange = (e) => json("wishes", { quiet: !e.target.checked }, "PUT");
$("plain").onchange = (e) => json("wishes", { plain: e.target.checked }, "PUT");
$("spice").onchange = (e) => json("wishes", { spice: e.target.value }, "PUT");
$("edit").onclick = openMemory;
$("details").onsubmit = async (e) => {
  e.preventDefault();
  try {
    const { removed } = await json(
      "profile",
      { ...profile, diet: $("diet").value, budget: +$("budget").value, allergens: ticked($("mine")), unsure: (profile.unsure || []).filter((x) => x !== "diet") },
      "PUT",
    );
    profile = await json("profile");
    stale();
    offers = [];
    await refresh();
    $("modal").close();
    if (removed.length) message(`Saved. I removed ${removed.join(", ")} because it no longer suits you.`);
    else if (!$("hero").hidden) await welcome();
  } catch (e) {
    $("warning").textContent = e.message;
  }
};
$("person").onsubmit = async (e) => {
  e.preventDefault();
  try {
    const { removed } = await json(
      "people",
      { name: $("person-name").value.trim(), diet: $("person-diet").value, allergens: ticked($("theirs")) },
      "PUT",
    );
    stale();
    await refresh();
    await openMemory();
    if (removed.length) $("person-error").textContent = `Removed from the cart: ${removed.join(", ")}.`;
  } catch (e) {
    $("person-error").textContent = e.message;
  }
};
for (const el of document.querySelectorAll("[data-close]"))
  el.onclick = () => el.closest("dialog").close();

$("account").onclick = async () => {
  if (sessionStorage.member) await json("logout", {});
  sessionStorage.clear();
  location.href = "/login";
};

// Voice. Speech only ever fills the message box. Sending is always a separate press.

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const WAIT = "I'll wait for a clear confirmation. Use the button on the order when you're ready.";
const COUNTS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
const MIC_HELP = {
  "not-allowed": "Microphone access is off. You can type here.",
  "service-not-allowed": "Microphone access is off. You can type here.",
  "no-speech": "I didn't hear anything. Try again, or type here.",
};
let listening = null;

function countIn(text) {
  const word = text.toLowerCase().match(new RegExp(`\\b(?:\\d+|${COUNTS.join("|")})\\b`))?.[0];
  return word === undefined ? null : COUNTS.includes(word) ? COUNTS.indexOf(word) : +word;
}
function hear(ways) {
  const [{ transcript, confidence }] = ways;
  const text = transcript.trim();
  if (!text) return MIC_HELP["no-speech"];
  // A half-heard "yeah… wait" beside an open checkout is not an answer.
  if (ticket && /^(?:yes|yeah|yep|ok|okay|sure|haan)\b/i.test(text) && !/^(?:yes|haan|place (?:the )?order)[.!]?$/i.test(text))
    return WAIT;
  const said = new Map(ways.map((w) => [countIn(w.transcript), w.transcript.trim()]));
  said.delete(null);
  if (said.size > 1) {
    const options = [...said].slice(0, 3);
    const names = options.map(([n]) => COUNTS[n] || n);
    message(`Did you mean ${names.join(" or ")}? Nothing has been added.`);
    suggestions([]);
    const box = node($("feed"), "div", "", "chips replies");
    options.forEach(([, words], i) =>
      button(box, names[i], "chip", () => {
        box.remove();
        draft(words);
        $("activity").textContent = "Check what I heard, then press send.";
      }),
    );
    scrollFeed();
    return "Choose the number I should use.";
  }
  draft(text);
  const n = countIn(text);
  if (n > 5 && confidence > 0 && confidence < 0.7)
    return `I heard ${COUNTS[n] || n}, but I'm not sure. Check the number, then press send.`;
  return "Check what I heard, then press send.";
}
function draft(text) {
  const kept = $("text").value.trim();
  $("text").value = (kept ? kept + " " : "") + text;
  $("text").focus();
}
$("mic").hidden = !Recognition;
$("mic").onclick = () => {
  if (listening) return listening.stop();
  hush();
  const rec = (listening = new Recognition());
  let said = "";
  rec.lang = "en-IN";
  rec.maxAlternatives = 3;
  rec.onresult = (e) => {
    const last = e.results[e.results.length - 1];
    if (last.isFinal === false) {
      if (ticket) said = WAIT;
      return;
    }
    aloud = true;
    said = hear([...last]);
  };
  rec.onerror = (e) => {
    said = MIC_HELP[e.error] || "I couldn't hear that. You can type here.";
    $("text").focus();
  };
  rec.onend = () => {
    listening = null;
    $("mic").setAttribute("aria-pressed", false);
    $("activity").textContent = said || MIC_HELP["no-speech"];
  };
  try {
    rec.start();
    $("mic").setAttribute("aria-pressed", true);
    $("activity").textContent = "Listening… Press the microphone again to stop.";
  } catch {
    rec.onerror({});
    rec.onend();
  }
};
// What is said aloud is short, and leaves out the address and every order number.
function spoken(e) {
  const r = e.result;
  if (ticket)
    return `${r.items.map((i) => `${i.quantity} ${i.name}`).join(", ")} from ${r.items[0].restaurant}. Total ${r.total} rupees. Please check the order on screen before you confirm.`;
  if (r?.order) return `Order placed with ${r.order.items[0].restaurant}. Total ${r.order.total} rupees.`;
  const shown = e.cards.filter((c) => c.dish).slice(0, 2);
  const found = shown.map((c) => `${c.dish.name} from ${c.restaurant}, ₹${c.dish.price}, ${c.dish.eta ?? c.eta} minutes`);
  return [...found, e.lead || e.message]
    .join(". ")
    .replaceAll(profile.address, "your address")
    .replace(/\b[0-9a-f]{12,}\b/g, "")
    .replace(/₹(\d+(?:,\d+)*(?:\.\d+)?)/g, "$1 rupees")
    .split("\n")
    .slice(0, 4)
    .join(". ")
    .slice(0, 260);
}
function speak() {
  if (!heard || !window.speechSynthesis) return false;
  speechSynthesis.cancel();
  const words = new SpeechSynthesisUtterance(heard);
  words.lang = "en-IN";
  words.onend = words.onerror = () => ($("hush").hidden = true);
  $("hush").hidden = false;
  speechSynthesis.speak(words);
  return true;
}
function hush() {
  window.speechSynthesis?.cancel();
  $("hush").hidden = true;
}
// Stopping also turns reading off until the microphone is used again.
$("hush").onclick = () => {
  aloud = false;
  hush();
};
(async () => {
  if (!entered) return;
  if (!token) remember(await json("eval/token", initial));
  profile = await json("profile");
  await refresh();
  await welcome();
  const { orders } = await json("orders");
  if (orders.length) track();
  // Food apps ask where you are first. Members gave an address when they signed up.
  if (profile.lat == null && profile.address === "City centre" && !sessionStorage.located) {
    sessionStorage.located = "1";
    openLocation();
  }
})();
