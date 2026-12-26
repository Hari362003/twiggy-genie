const initial = {
  city: "Bengaluru",
  diet: "veg",
  budget: 500,
  allergens: [],
  address: "City centre",
  // These are defaults, not facts, so Genie asks before it relies on them.
  unsure: ["diet", "city", "budget"],
};
// First visit: sign in, create an account or choose guest mode on the login page.
const entered = sessionStorage.token || sessionStorage.guest;
if (!entered) location.replace("/login");
const PAY = { upi: "UPI", card: "Card", cod: "Cash on delivery" };
let changing = false; // The open ticket is for a change to a placed order, not for the cart.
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
  deliveryNote = "",
  waiting = false, // The first message is kept until an area is chosen.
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
  if (!$("hero").hidden) {
    $("hero").hidden = $("start").hidden = true;
    document.querySelector(".chat").classList.remove("entry");
  }
  const follow = atEnd();
  const el = node($("feed"), tag, grouped(t), cls);
  follow ? scrollFeed() : drawJump();
  return el;
}
// New messages never pull away someone who is reading earlier ones.
const atEnd = () => $("feed").scrollHeight - $("feed").scrollTop - $("feed").clientHeight < 90;
function scrollFeed() {
  $("feed").scrollTop = $("feed").scrollHeight;
  drawJump();
}
const drawJump = () => ($("jump").hidden = atEnd());
$("feed").addEventListener("scroll", drawJump, { passive: true });
$("jump").onclick = () => {
  scrollFeed();
  $("text").focus({ preventScroll: true });
};
// Read out by a screen reader. With an undo it is also shown for a moment.
let toastTimer;
function announce(text, undo) {
  const box = $("toast");
  // While a dialog is open, everything outside it is out of reach.
  ([...document.querySelectorAll("dialog[open]")].at(-1) || document.body).append($("status"), box);
  $("status").textContent = text;
  box.replaceChildren();
  clearTimeout(toastTimer);
  box.hidden = !undo;
  if (!undo) return;
  node(box, "span", text);
  button(box, "Undo", "btn", undo);
  toastTimer = setTimeout(() => (box.hidden = true), 9000);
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
  const known = !profile.unsure?.includes("city");
  $("loc-lead").textContent = known ? "Food near" : "Where are you?";
  $("loc-name").textContent = known
    ? profile.address + (profile.address.includes(profile.city) ? "" : ", " + profile.city)
    : "Choose your area";
  $("loc").title = $("loc-name").textContent;
  $("loc").setAttribute("aria-label", known ? `Food near ${$("loc-name").textContent}. Change` : "Choose your area");
  $("account").textContent = sessionStorage.member ? "Sign out" : "Sign in";
  $("who").textContent = sessionStorage.member || "Guest";
  const usual = (key) => (profile.unsure?.includes(key) ? " (default)" : "");
  $("prefs-title").textContent = sessionStorage.member ? "What Genie remembers" : "Current preferences";
  $("summary").textContent = [
    (DIETS[profile.diet] || profile.diet) + usual("diet"),
    rupees(profile.budget) + " budget" + usual("budget"),
    ...profile.allergens.map((a) => "No " + words(a)),
  ].join(" · ");
  const data = await json("carts");
  carts = data.carts;
  deliveryNote = data.delivery_note;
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
  $("ticket").classList.toggle("bare", !busyCart(cart));
  drawCheckout();
  $("clear").hidden = !cart.quantity;
  const kept = document.activeElement?.dataset?.key;
  $("items").replaceChildren();
  if (!busyCart(cart)) {
    const e = node($("items"), "div", "Your cart is empty", "empty");
    node(e, "p", "Ask for a dish and it will show up here.");
  } else {
    const who = cart.people.length ? " · for " + people(cart.people) : "";
    node($("items"), "p", [cart.restaurant, cart.arrives_in && `Est. ${cart.arrives_in} min`].filter(Boolean).join(" · ") + who);
  }
  if (cart.group) node($("items"), "h3", "Your dishes");
  if (cart.group && !cart.items.length) node($("items"), "p", "You haven't added anything yet.");
  for (const i of cart.items) cartLine($("items"), cart, i);
  if (cart.quantity) drawNotes(cart);
  if (kept) document.querySelector(`#items [data-key="${kept}"]`)?.focus();
  drawBudget(cart);
  drawGroup(cart);
  const { max_price: cap, exclude = [], avoid = [] } = cart.limits;
  const stated = [
    ...(cap ? [cart.limits.strict ? "under " + rupees(cap + 1) : "up to " + rupees(cap)] : []),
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
  syncAdds();
  drawDock();
}
function cartLine(box, cart, i) {
  const row = node(box, "div", "", "row line");
  const text = node(row, "div");
  node(text, "strong", i.name);
  node(text, "span", i.quantity > 1 ? `${i.quantity} × ${rupees(i.price)}` : `${rupees(i.price)} each`, "card-facts");
  node(row, "span", rupees(i.price * i.quantity), "amount");
  if (i.note) noteLine(box, "Kitchen note", i.note);
  const tools = node(box, "div", "", "row tools");
  stepper(tools, i, cart.number);
  const note = button(tools, i.note ? "Edit note" : "Add note", "btn", () => noteItem(cart, i));
  note.ariaLabel = `${i.note ? "Edit" : "Add"} note for ${i.name}`;
  note.dataset.key = "note" + i.line;
  if (cart.group?.friends.length) {
    const on = cart.group.shared.includes(i.id);
    const split = button(tools, on ? "Split ✓" : "Split", "btn", groupAct(cart, "/shared", { dish_id: i.id, on: !on }, "PUT"));
    split.ariaLabel = `Split ${i.name} with everyone`;
    split.setAttribute("aria-pressed", on);
  }
  button(tools, "Remove", "btn", () => removeLine(cart, i)).ariaLabel = "Remove " + i.name;
}
async function removeLine(cart, i) {
  try {
    await json(`carts/${cart.number}/line`, { line: i.line, quantity: 0 }, "PUT");
    stale();
    await refresh();
    announce(`Removed ${i.name}. Total ${rupees(current().total)}.`, async () => {
      $("toast").hidden = true;
      try {
        const r = await json("commerce/add_to_cart", { dish_id: i.id, quantity: i.quantity, cart: cart.number });
        if (!r.ok) throw Error(r.error);
        if (i.note) await json(`carts/${cart.number}/note`, { line: i.id, text: i.note, quantity: i.quantity }, "PUT");
        stale();
        announce(`${i.name} is back in your cart.`);
      } catch (e) {
        $("cart-error").textContent = e.message;
      }
      await refresh();
    });
  } catch (e) {
    $("cart-error").textContent = e.message;
  }
}
/* Notes about the whole order. Where they go is said, because the two are read by different people. */
function drawNotes(cart) {
  for (const [label, text, open] of [
    ["Kitchen note for this order", cart.kitchen_note, () => noteKitchen(cart)],
    ["Delivery instructions", deliveryNote, noteDelivery],
  ]) {
    const row = node($("items"), "div", "", "row order-note");
    const words_ = node(row, "div");
    node(words_, "span", label);
    if (text) node(words_, "b", text);
    button(row, text ? "Edit" : "Add", "btn", open).ariaLabel = `${text ? "Edit" : "Add"} ${label.toLowerCase()}`;
  }
}
function drawBudget(cart) {
  const box = $("budget-bar");
  box.hidden = !cart.quantity;
  box.replaceChildren();
  if (box.hidden) return;
  const rest = profile.budget - cart.total;
  const line = node(box, "p", `${rupees(cart.total)} of ${rupees(profile.budget)} · `);
  node(line, "b", rest >= 0 ? `${rupees(rest)} left` : `${rupees(-rest)} over`);
  const bar = node(box, "progress");
  bar.max = profile.budget;
  bar.value = Math.min(cart.total, profile.budget);
  bar.ariaLabel = `Usual budget used: ${rupees(cart.total)} of ${rupees(profile.budget)}`;
  node(box, "p", "Your usual budget" + (profile.unsure?.includes("budget") ? " (default)" : "") + (rest < 0 ? ". I'll ask you twice before ordering." : ""), "facts");
}
/* One next step at a time: review the cart, or go back from the review to the cart. */
function drawCheckout() {
  const cart = current();
  const go = $("checkout");
  go.disabled = !cart.quantity || !!cart.problem;
  go.className = ticket && !changing ? "btn outline" : "btn primary";
  go.textContent = ticket && !changing ? "Edit cart" : cart.quantity ? "Review order · " + rupees(cart.total) : "Review order";
  drawDock();
}
const count = (n) => `${n} item${n === 1 ? "" : "s"}`;
/* On a phone the cart is one tap away, above the message box. */
function drawDock() {
  const cart = current();
  $("dock-cart").hidden = !cart.quantity || (!!ticket && !changing); // The review has its own way back.
  $("dock-cart").textContent = `View cart · ${count(cart.quantity)} · ${rupees(cart.total)}`;
  const o = tracked.find((x) => !["DELIVERED", "CANCELLED"].includes(x.status));
  $("dock-order").hidden = !o;
  if (o && !(left(o) && connected)) $("dock-order").textContent = `${o.items[0].restaurant} · ${sentence(o.status)}`;
  $("dock").hidden = $("dock-cart").hidden && $("dock-order").hidden;
}
const phone = matchMedia("(max-width: 800px)");
function placeTicket() {
  const sheet = $("cart-sheet");
  if (phone.matches) $("sheet-body").append($("ticket"));
  else {
    if (sheet.open) sheet.close();
    document.querySelector(".shop").append($("ticket"));
  }
}
phone.addEventListener("change", placeTicket);
placeTicket();
function showCart(part) {
  if (phone.matches && !$("cart-sheet").open) $("cart-sheet").showModal();
  if (part === "order") $("tracking").scrollIntoView({ block: "start" });
  else {
    $("cart-title").focus({ preventScroll: phone.matches });
    if (phone.matches) $("cart-sheet").scrollTop = 0;
  }
}
$("dock-cart").onclick = () => showCart();
$("dock-order").onclick = () => showCart("order");
const inCart = (id) => {
  for (const c of carts) {
    const n = c.items.filter((i) => i.id === id).reduce((sum, i) => sum + i.quantity, 0);
    if (n) return { cart: c, dish: { ...c.items.find((i) => i.id === id), quantity: n } };
  }
};
/* Every Add button turns into a stepper once its dish is in a cart, wherever it was added. */
function addSlot(parent, d, from, after) {
  const slot = node(parent, "div", "", "slot");
  slot.dish = d;
  slot.from = from;
  slot.after = after;
  drawSlot(slot);
  return slot;
}
function drawSlot(slot) {
  const { dish: d, from } = slot;
  const have = inCart(d.id);
  const state = have ? `${have.cart.number}:${have.dish.quantity}` : "none";
  if (slot.dataset.state === state) return;
  const inside = slot.contains(document.activeElement);
  slot.dataset.state = state;
  slot.replaceChildren();
  if (have) stepper(slot, have.dish, have.cart.number, slot.after);
  else {
    const add = button(slot, slot.after ? "Add" : `Add · ${rupees(d.price)}`, "btn add", async () => {
      if (add.disabled) return;
      add.disabled = true;
      try {
        const said = await pick(d);
        noteTurn(`Add ${d.name} from ${from}`, said);
        if (slot.after) await slot.after();
        else {
          message(said);
          suggestions([reviewText(), `Show the menu of ${from}`]);
        }
        announce(`Added ${d.name}. Total ${rupees(current().total)}.`);
      } catch (err) {
        if (slot.after) $("menu-error").textContent = err.message;
        else message(err.message + " Nothing was added.");
      }
      add.disabled = false;
    });
    add.setAttribute("aria-label", `Add ${d.name} from ${from}, ${rupees(d.price)}`);
  }
  if (inside) slot.querySelector("button:last-child")?.focus();
}
const syncAdds = () => document.querySelectorAll(".slot").forEach((el) => el.dish && drawSlot(el));
const reviewText = () => (carts.filter((c) => c.quantity).length > 1 ? "Review cart " + current().number : "Review my order");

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
  const { max_price: cap, strict } = (cart || current()).limits;
  $("group-limit").textContent = cap
    ? `You asked for ${strict ? "under " + rupees(cap + 1) : "up to " + rupees(cap)}. That covers everyone's dishes together. Remove it in the cart if friends need more.`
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
  if (checking && dishes) suggestions([reviewText()]);
}
setInterval(() => lookForFriends().catch(() => {}), 4000);

function stepper(parent, dish, cart, after) {
  const box = node(parent, "div", "", "stepper");
  const whole = !dish.line || box.closest(".slot");
  const act = (n) => async () => {
    if (!n) return removeLine({ number: cart }, dish);
    for (const b of box.querySelectorAll("button")) b.disabled = true;
    try {
      const r = whole
        ? await json("commerce/add_to_cart", { dish_id: dish.id, cart, action: "set", quantity: n })
        : { ok: true, ...(await json(`carts/${cart}/line`, { line: dish.line, quantity: n }, "PUT")) };
      if (!r.ok) throw Error(r.error);
      stale();
      await refresh();
      announce(`${n} × ${dish.name}. Total ${rupees(current().total)}.`);
      if (after) await after();
    } catch (e) {
      // Never leave a quantity on screen that was not saved.
      for (const b of box.querySelectorAll("button")) b.disabled = false;
      ($("menu").open ? $("menu-error") : $("cart-error")).textContent = e.message;
      if (!$("menu").open && phone.matches && !$("cart-sheet").open) message(e.message);
    }
  };
  const place = whole ? "card" : dish.line;
  const less = button(box, "−", "step", act(dish.quantity - 1));
  less.ariaLabel = dish.quantity > 1 ? "One less " + dish.name : "Remove " + dish.name;
  less.dataset.key = "less" + place;
  node(box, "span", dish.quantity);
  const more = button(box, "+", "step", act(dish.quantity + 1));
  more.ariaLabel = "One more " + dish.name;
  more.dataset.key = "more" + place;
  return box;
}
// A changed cart ends any open checkout, on screen as well as on the server.
function stale() {
  ticket = "";
  changing = false;
  drawCheckout();
  for (const el of document.querySelectorAll(".pay")) {
    el.classList.add("old");
    for (const c of el.querySelectorAll("button, input")) c.disabled = true;
    if (!el.querySelector(".ended")) node(el, "p", "This is no longer open.", "facts ended");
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

const REASONS = "Why this dish?";
function dishCard(row, c) {
  const card = node(row, "article", "", "card dish-card");
  card.setAttribute("role", "listitem");
  const top = node(card, "div", "", "card-top");
  top.append(art(c.cuisine));
  node(top, "strong", c.dish.name, "dish-name");
  price(top, c.dish.price);
  const place = button(card, `${c.restaurant} · ${c.city}`, "card-main", () => openMenu(c.restaurant_id));
  place.setAttribute("aria-label", `Open the menu of ${c.restaurant}, ${c.city}`);
  if (c.tag) node(card, "span", c.tag, "tag");
  facts(card, c.dish);
  const foot = node(card, "div", "", "card-foot");
  addSlot(foot, c.dish, c.restaurant);
  const more = node(foot, "div", "", "card-more");
  button(more, "Add note", "btn", () => noteDish(c)).ariaLabel = "Add note for " + c.dish.name;
  button(more, "Why this?", "btn", () => ask(`Why the ${c.dish.name}?`, `Why ${c.dish.name}?`)).ariaLabel = `Why ${c.dish.name}?`;
}
/* A note on a dish that isn't in the cart yet. Saving adds the dish, and the button says so. */
function noteDish(c) {
  const have = inCart(c.dish.id);
  if (have) return noteItem(have.cart, have.cart.items.find((i) => i.id === c.dish.id));
  openNote({
    kind: "item",
    title: `Kitchen note · ${c.dish.name}`,
    about: "This adds the dish to your cart with the note. It is a request, not a promise.",
    action: `Add with note · ${rupees(c.dish.price)}`,
    save: async (text) => {
      if (!text.trim()) throw Error("Write a note first, or use Add on the card.");
      const said = await pick(c.dish);
      const cart = inCart(c.dish.id).cart;
      await noteSaved(`carts/${cart.number}/note`, { line: c.dish.id, text, quantity: 1 }, SUBJECT);
      message(`${said} Kitchen note: “${text.trim()}”. ${SUBJECT}`);
      suggestions([reviewText()]);
    },
  });
}
function shelf(parent, cards, label) {
  const box = node(parent, "div", "", "shelf");
  const row = node(box, "div", "", cards.length === 1 ? "shelf-row single" : "shelf-row");
  row.setAttribute("role", "list");
  row.setAttribute("aria-label", label);
  if (cards.length > 1) row.tabIndex = 0;
  for (const c of cards) {
    if (c.dish) {
      dishCard(row, c);
      continue;
    }
    const card = node(row, "article", "", "card");
    card.setAttribute("role", "listitem");
    const open = button(card, "", "card-main", () => openMenu(c.restaurant_id));
    open.setAttribute("aria-label", `Open the menu of ${c.restaurant}`);
    open.append(art(c.cuisine));
    if (c.tag) node(open, "span", c.tag, "tag");
    node(open, "strong", c.restaurant, "card-name");
    const rated = rating(c.rating, c.rating_count);
    node(open, "span", [rated && "Restaurant " + rated, c.cuisine].filter(Boolean).join(" · "), "card-facts");
    node(open, "span", `Earliest est. ${c.arrives_in} min`, "card-facts");
    node(open, "span", `${c.dishes} dishes for you · From ${rupees(c.price_from)}`, "card-facts");
  }
  if (cards.length < 2) return box;
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const slide = (way) => () => row.scrollBy({ left: way * row.clientWidth * 0.8, behavior: still ? "auto" : "smooth" });
  const what = cards[0].dish ? "dishes" : "restaurants";
  const nav = node(box, "div", "", "slides");
  const back = button(nav, "‹", "slide back", slide(-1));
  const where = node(nav, "span", "");
  const next = button(nav, "›", "slide next", slide(1));
  back.ariaLabel = "Earlier " + what;
  next.ariaLabel = "More " + what;
  const show = () => {
    nav.hidden = row.scrollWidth <= row.clientWidth + 8;
    back.disabled = row.scrollLeft < 8;
    next.disabled = row.scrollLeft + row.clientWidth > row.scrollWidth - 8;
    const each = row.scrollWidth / cards.length;
    const first = Math.min(cards.length, Math.round(row.scrollLeft / each) + 1);
    const last = Math.min(cards.length, Math.max(first, Math.floor((row.scrollLeft + row.clientWidth) / each)));
    where.textContent = `${first === last ? first : `${first} to ${last}`} of ${cards.length}`;
  };
  row.onscroll = show;
  new ResizeObserver(show).observe(row);
  return box;
}
/* Every restaurant that is open, as a list to read down. A press opens the menu. */
function placeList(parent, cards) {
  const list = node(parent, "ul", "", "places");
  list.setAttribute("aria-label", "Open restaurants");
  for (const c of cards) {
    const open = button(node(list, "li"), "", "eatery", () => openMenu(c.restaurant_id));
    const rated = rating(c.rating, c.rating_count);
    node(open, "strong", c.restaurant);
    if (c.tag) node(open, "span", c.tag, "tag");
    node(open, "span", [c.cuisine, rated && "Restaurant " + rated].filter(Boolean).join(" · "), "card-facts");
    node(open, "span", `Earliest est. ${c.arrives_in} min · From ${rupees(c.price_from)}`, "card-facts");
  }
}
/* Two or three dishes with the same facts in the same rows, so they can be read across. */
function comparison(parent, cards) {
  const table = node(parent, "table", "", "compare");
  node(table, "caption", "Compared side by side", "unseen");
  const rows = [
    ["Price", (c, td) => price(td, c.dish.price)],
    ["Arrives", (c, td) => (td.textContent = `Est. ${c.dish.arrives_in} min`)],
    ["Dish rating", (c, td) => (td.textContent = rating(c.dish.rating, c.dish.rating_count) || "Not listed")],
    ["Type", (c, td) => kind(td, c.dish.veg_type)],
    ["Spice", (c, td) => (td.textContent = spiceName(c.dish.spice_level))],
    ["Contains", (c, td) => (td.textContent = listed(c.dish).replace(/^Contains /, "") || "None of the listed allergens")],
    ["From", (c, td) => (td.textContent = c.restaurant)],
  ];
  const head = node(node(table, "thead"), "tr");
  node(head, "td");
  for (const c of cards) node(head, "th", c.dish.name).scope = "col";
  const body = node(table, "tbody");
  for (const [label, fill] of rows) {
    const tr = node(body, "tr");
    node(tr, "th", label).scope = "row";
    for (const c of cards) fill(c, node(tr, "td"));
  }
  const last = node(body, "tr");
  node(last, "td");
  for (const c of cards) addSlot(node(last, "td"), c.dish, c.restaurant);
}
/* The limits behind the results. Changing one sends the same words a person would type. */
const LIMITS = {
  price: ["Any price", "Under ₹200", "Under ₹300", "Under ₹500"],
  time: ["Any time", "Within 20 min", "Within 30 min", "Within 45 min"],
  spice: ["Any spice", "Mild", "Spicy"],
};
function drawFilters(parent, filters) {
  document.querySelectorAll(".filters").forEach((el) => el.remove());
  if (!filters.length) return;
  const box = node(parent, "div", "", "filters");
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "Limits for these results");
  for (const f of filters) {
    if (f.locked) {
      const el = button(box, f.label, "filter locked", openMemory);
      el.ariaLabel = `${f.label}. Change it in your preferences`;
      continue;
    }
    const pick = node(box, "select", "", f.label ? "filter on" : "filter");
    pick.ariaLabel = { price: "Price limit", time: "Delivery time limit", spice: "Spice" }[f.key];
    const options = LIMITS[f.key];
    for (const o of f.label && !options.includes(f.label) ? [f.label, ...options] : options) pick.append(new Option(o));
    pick.value = f.label || options[0];
    pick.onchange = () => ask(pick.value);
  }
}
let openPlace = "",
  menuBefore = "";
async function openMenu(id) {
  openPlace = id;
  menuBefore = JSON.stringify(carts.map((c) => [c.number, c.total, c.quantity]));
  $("menu-filter").value = "";
  $("menu-error").textContent = "";
  $("menu-list").replaceChildren();
  if (await drawMenu()) {
    if (!$("menu").open) $("menu").showModal();
    $("menu-list").scrollTop = 0;
  }
}
const ORDER = {
  rating: (a, b) => (b.rating || 0) - (a.rating || 0),
  price: (a, b) => a.price - b.price,
  time: (a, b) => a.arrives_in - b.arrives_in,
};
async function drawMenu() {
  const r = await json("commerce/get_menu", { restaurant_id: openPlace });
  if (!r.ok) {
    message(r.error);
    return false;
  }
  const place = r.restaurants[0];
  const rated = rating(place.rating, place.rating_count);
  $("menu-title").textContent = place.name;
  $("menu-facts").textContent = [
    place.cuisine,
    rated && "Restaurant " + rated,
    "Open " + place.open_hours,
    r.note,
  ]
    .filter(Boolean)
    .join(" · ");
  const list = $("menu-list");
  const at = list.scrollTop;
  const opened = new Set([...list.querySelectorAll("details[open]")].map((d) => d.dataset.name));
  const focus = list.contains(document.activeElement) ? document.activeElement.closest(".slot")?.dish?.id : "";
  const find = $("menu-filter").value.trim().toLowerCase();
  list.replaceChildren();
  // The same name twice is one entry. The lowest price comes first, the rest are its options.
  const names = new Map();
  for (const d of r.items.filter((i) => i.name.toLowerCase().includes(find)))
    names.set(d.name, [...(names.get(d.name) || []), d].sort(ORDER.price));
  const groups = [...names.values()].sort((a, b) => ORDER[$("menu-sort").value](a[0], b[0]));
  if (!groups.length)
    node(list, "p", find ? "No dish here matches that." : "Nothing here suits this cart.", "facts");
  const row = (parent, d, named) => {
    const el = node(parent, "div", "", "dish");
    dishText(el, d, named);
    const side = node(el, "div", "", "dish-side");
    price(side, d.price);
    addSlot(side, d, place.name, drawMenu);
  };
  for (const [first, ...others] of groups) {
    row(list, first, true);
    if (!others.length) continue;
    const more = node(list, "details", "", "options");
    more.dataset.name = first.name;
    more.open = opened.has(first.name) || others.some((d) => inCart(d.id));
    node(more, "summary", `${others.length} more ${first.name} at ${others.map((d) => rupees(d.price)).join(" and ")}`);
    node(more, "p", "The menu doesn't say why these prices differ. The lowest is shown first.", "facts");
    for (const d of others) row(more, d, false);
  }
  list.scrollTop = at;
  if (focus) [...list.querySelectorAll(".slot")].find((x) => x.dish.id === focus)?.querySelector("button:last-child")?.focus({ preventScroll: true });
  const cart = carts.find((c) => c.restaurant_id === openPlace && c.active) || carts.find((c) => c.restaurant_id === openPlace);
  $("menu-done").textContent = cart?.quantity
    ? `View cart · ${count(cart.quantity)} · ${rupees(cart.total)}`
    : "Back to chat";
  $("menu-done").dataset.cart = cart?.quantity ? "1" : "";
  return true;
}
$("menu-filter").oninput = $("menu-sort").onchange = drawMenu;
$("menu-group").onclick = () => openGroup(openPlace);
$("menu-done").onclick = () => {
  $("menu").close();
  if ($("menu-done").dataset.cart) showCart();
};
$("menu").onclose = () => {
  const cart = current();
  if (menuBefore === JSON.stringify(carts.map((c) => [c.number, c.total, c.quantity]))) return;
  if (cart.restaurant_id === openPlace && cart.items.length) {
    message(`${cart.items.map((i) => i.quantity + " × " + i.name).join(", ")} from ${cart.restaurant} in your cart. Total ${rupees(cart.total)}.`);
    suggestions([reviewText(), "Show me restaurants"]);
  }
};

// Checkout

/* Turn a review off when its time is over, by the server's clock. */
function endAt(box, expires) {
  if (expires) setTimeout(() => box.isConnected && !box.classList.contains("old") && stale(), Math.max(0, expires - serverNow()) * 1000);
}
function payCard(r, again) {
  const box = node($("feed"), "section", "", "pay");
  const several = carts.length > 1 ? `Cart ${r.cart}` : "Your order";
  node(box, "h3", again ? "Not placed yet" : several + (r.people.length ? " for " + people(r.people) : ""));
  const due = Math.max(...r.items.map((i) => i.arrives_in));
  node(box, "p", `${r.items[0].restaurant} · Est. ${due} min`, "facts");
  for (const i of r.items) {
    const row = node(box, "div", "", "row");
    const text = node(row, "div");
    node(text, "span", `${i.quantity} × ${i.name}${i.who ? " for " + i.who : ""}`);
    if (i.quantity > 1) node(text, "small", ` ${rupees(i.price)} each`);
    node(row, "span", rupees(i.price * i.quantity), "amount");
    if (i.note) noteLine(box, "Kitchen note", i.note);
  }
  const fact = (label, text, name, act) => {
    const row = node(box, "div", "", "row fact");
    const words_ = node(row, "div");
    node(words_, "span", label);
    node(words_, "b", text);
    button(row, name, "btn", act).ariaLabel = `${name} ${label.toLowerCase()}`;
  };
  fact("Deliver to", r.address + (r.address.includes(profile.city) ? "" : ", " + profile.city), "Change", openLocation);
  const cart = carts.find((c) => c.number === r.cart);
  if (cart) fact("Kitchen note for this order", r.kitchen_note || "None", r.kitchen_note ? "Edit" : "Add", () => noteKitchen(cart));
  fact("Delivery instructions", r.delivery_note || "None", r.delivery_note ? "Edit" : "Add", noteDelivery);
  const fees = node(box, "div", "", "row fees");
  node(fees, "span", "Fees and taxes");
  node(fees, "span", "₹0, none in this demo");
  const total = node(box, "div", "", "row total");
  node(total, "span", "Total");
  node(total, "span", rupees(r.total), "amount");
  for (const w of r.warnings || []) node(box, "p", w, "warn");
  if (r.needs_extra_confirmation)
    node(box, "p", `${rupees(r.total)} is ${grouped(r.extra_confirmation_reasons.join(" and "))}. ${again ? "Are you sure?" : "I'll ask you twice."}`, "warn");
  const ways = node(box, "fieldset", "", "ways");
  node(ways, "legend", "Pay with (demo, no money is taken)");
  for (const [key, name] of Object.entries(PAY)) {
    const label = node(ways, "label", "", "way");
    const input = node(label, "input");
    input.type = "radio";
    input.name = "pay-" + r.confirmation_id;
    input.checked = key === payment;
    input.onchange = () => (payment = key);
    label.append(name);
  }
  button(box, (again ? "Yes, place demo order · " : "Place demo order · ") + rupees(r.total), "btn primary", () =>
    ask("yes", again ? "Yes, I'm sure" : "Place the demo order"),
  );
  button(box, "Back to cart", "btn", backToCart);
  node(box, "p", "For allergies, always check with the restaurant.", "facts");
  endAt(box, r.expires_at);
}
/* Leaving a review also ends it on the server, so a late yes can't order. */
async function backToCart() {
  stale();
  await json("review", undefined, "DELETE");
  announce("Back in your cart. Nothing was ordered.");
  showCart();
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
// Chat

function suggestions(list) {
  document.querySelectorAll(".replies").forEach((el) => el.remove());
  if (!list.length) return;
  const follow = atEnd();
  const box = node($("feed"), "div", "", "chips replies");
  for (const text of list)
    button(box, text, "chip", () =>
      text === "Set my location" ? openLocation() : ask(text),
    );
  if (follow) scrollFeed();
}
function noteTurn(question, answer) {
  context = [...context, { question: question.slice(0, 800), answer: answer.slice(0, 1200) }].slice(-3);
}
const DOING = {
  search_restaurants: "Checking prices and delivery times…",
  get_menu: "Reading the menu…",
  view_cart: "Checking your cart…",
  add_to_cart: "Updating your cart…",
  preview_order: "Preparing your review…",
  place_order: "Placing the demo order…",
  track_order: "Checking your order…",
};
const DONE = {
  search_restaurants: "Searched open restaurants",
  get_menu: "Read the menu",
  view_cart: "Checked the cart",
  add_to_cart: "Changed the cart",
  preview_order: "Prepared the review",
  place_order: "Asked to place the order",
  track_order: "Checked the order",
  cancel_order: "Asked to cancel the order",
  save_note: "Saved the note",
  review_change: "Checked the change to the order",
  confirm_change: "Asked to save the change",
  plan_meal: "Planned a meal for everyone",
};
// These need no area. Everything else depends on which restaurants are near.
const ANYWHERE = /^(?:hi|hey|hello|help|thanks|thank you|what (?:can|do|are) you\b|who are you|how (?:do|does|can)\b|i(?:'m| am) allergic\b)/i;

/* text is what Genie reads. shown is what a button press looks like in the conversation. */
async function ask(text, shown = text) {
  if (busy || !text.trim()) return;
  busy = true; // Someone who types quickly waits for the page, and nothing they wrote is lost.
  await ready;
  busy = false;
  hush();
  if (/^(?:please )?(?:read|say) (?:that|it|this)(?: out)?(?: loud| aloud)?[.!]?$/i.test(text.trim())) {
    $("text").value = "";
    message(text, "bubble me");
    return speak() || message(heard ? "This browser can't read aloud." : "There's nothing to read out yet.");
  }
  if (profile.unsure?.includes("city") && !ANYWHERE.test(text.trim())) {
    waiting = true;
    $("text").value = text;
    return openLocation();
  }
  busy = true;
  $("send").disabled = true;
  if ($("cart-sheet").open) $("cart-sheet").close();
  const held = ticket;
  $("text").value = "";
  $("activity").textContent = "Genie is checking…";
  const mine = message(shown, "bubble me");
  scrollFeed();
  suggestions([]);
  drawFilters($("feed"), []);
  stale();
  const answer = message("");
  const steps = [];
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
      if (e.tool) {
        steps.push(e);
        $("activity").textContent = DOING[e.tool] || "Genie is checking…";
      }
      if (e.delta) {
        const follow = atEnd();
        answer.textContent = grouped(answer.textContent + e.delta);
        if (follow) scrollFeed();
      }
      if (e.error) answer.textContent = e.error;
      if (e.message) done = e;
    });
    if (!done && !answer.textContent) throw Error("The answer didn't arrive.");
    if (done) await finish(done, text, steps, answer);
  } catch (e) {
    // The request may have reached the server. Show what is saved, and keep the words for a retry.
    answer.textContent = `${e instanceof TypeError ? "The connection dropped." : e.message} Your cart and orders show what is really saved, so check them before you try again.`;
    if (!$("text").value && text === shown) $("text").value = text;
    resync().catch(() => {});
  } finally {
    busy = false;
    $("send").disabled = false;
    $("activity").textContent = "";
    try {
      // A stated allergy or a new place may have changed the profile.
      if (token) profile = await json("profile");
      await refresh();
    } catch {
      announce("I can't reach the server right now.");
    }
    // Start of the answer first, when the whole answer doesn't fit.
    const top = mine.offsetTop - $("feed").offsetTop - 8;
    $("feed").scrollTop = Math.min(top, $("feed").scrollHeight);
    drawJump();
  }
}
/* What Genie did, in words first and as the exact tool call second. */
function drawSteps(parent, steps, usage) {
  if (!steps.length && !usage?.requests) return;
  const box = node(parent, "details", "", "steps");
  node(box, "summary", `How Genie checked · ${steps.length} step${steps.length === 1 ? "" : "s"}`);
  const list = node(box, "ol");
  for (const s of steps) {
    const li = node(list, "li", (DONE[s.tool] || sentence(s.tool)) + (s.ok ? "" : ", refused"));
    node(li, "code", s.summary);
  }
  node(
    box,
    "p",
    usage?.fallback
      ? "The AI model was unavailable, so Genie's own rules answered."
      : usage?.requests
        ? `Answered with ${usage.model}, ${usage.requests} model call${usage.requests === 1 ? "" : "s"}.`
        : "Answered by Genie's own rules, without an AI model.",
  );
}
async function finish(e, text, steps, answer) {
  answer.textContent = grouped(e.lead || e.message);
  ticket = e.result?.confirmation_id || "";
  changing = !!ticket && !!e.change;
  offers = e.offers;
  pending = e.pending;
  payment = e.payment || payment;
  drawCheckout();
  if (e.notice) {
    const box = node($("feed"), "div", "", "notice");
    const face = node(box, "img");
    face.src = "/brand/genie-careful.svg";
    face.alt = "";
    node(box, "span", e.notice);
  }
  if (e.cards.length) {
    if (e.filters.length) drawFilters($("feed"), e.filters);
    if (e.layout === "compare") comparison($("feed"), e.cards);
    else if (e.layout === "places") placeList($("feed"), e.cards);
    else shelf($("feed"), e.cards, e.cards[0].dish ? "Dishes that match" : "Restaurants that match");
  }
  if (ticket) changing ? changeCard(e.change) : payCard(e.result, e.result.ok === false);
  drawSteps($("feed"), steps, e.usage);
  suggestions(e.suggest);
  if (e.result?.order || /^clear( cart)?$/i.test(text.trim())) {
    previous = "";
    context = [];
  } else if (!e.usage?.error && !/^(yes|confirm|no|haan|place order|yes please)$/i.test(text.trim())) {
    noteTurn(text, e.message);
  }
  if (steps.some((s) => s.tool === "search_restaurants") && e.result?.items?.length && !previous)
    previous = text;
  if (e.result?.order) resync().catch(() => {});
  if (e.menu) await openMenu(e.menu);
  if (e.open === "location") openLocation();
  if (e.open === "memory") openMemory();
  if (e.open === "group") {
    await refresh();
    openGroup(current().restaurant_id);
  }
  if (e.open === "order") openOrder(e.result.order);
  if (e.open === "note") {
    await refresh();
    current().items.length === 1 ? noteItem(current(), current().items[0]) : showCart();
  }
  heard = spoken(e);
  if (aloud) speak();
}
$("compose").onsubmit = (e) => {
  e.preventDefault();
  ask($("text").value);
};
// Three ways to start. "My usual" appears only when there is a usual.
async function welcome() {
  const [past, home] = await Promise.all([json("usual"), json("home")]);
  const starters = [
    ["Pick for me", "Pick something for me"],
    ["Under ₹300", "Something under ₹300"],
    ["Within 30 min", "Something within 30 min"],
  ];
  if (past.items.length) {
    const mine = "My usual from " + past.items[0].restaurant;
    starters.splice(1, 1, [mine, mine]);
  }
  $("openers").replaceChildren();
  for (const [label, text] of starters) button($("openers"), label, "chip", () => ask(text));
  $("near").replaceChildren();
  $("near").hidden = !home.cards.length || profile.unsure?.includes("city");
  node($("near"), "h2", "Open near you");
  shelf($("near"), home.cards, "Open near you");
}
$("friends").onclick = () => ask("Order with friends");
$("prefs-link").onclick = openMemory;
$("checkout").onclick = () => (ticket && !changing ? backToCart() : ask(reviewText()));
$("clear").onclick = () => ask("clear cart " + current().number, "Clear my cart");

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
  $("exact").open = !!$("address").value;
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
    const send = waiting; // Closing resets it, a moment later.
    $("location").close();
    stale();
    offers = [];
    await refresh();
    if (send) {
      const first = $("text").value;
      if (first.trim()) return ask(first);
    }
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
$("location").onclose = () => {
  waiting = false; // Closed without an area: the message stays in the box, unsent.
  if (!busy) $("text").focus();
};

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
  $("defaults").hidden = !profile.unsure?.some((x) => x === "diet" || x === "budget");
  $("modal-title").textContent = sessionStorage.member ? "What Genie remembers" : "Current preferences";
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
      { ...profile, diet: $("diet").value, budget: +$("budget").value, allergens: ticked($("mine")), unsure: (profile.unsure || []).filter((x) => x !== "diet" && x !== "budget") },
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
  if (e.change && ticket)
    return `Your order would be ${e.change.total} rupees instead of ${e.change.order.total}. Please check the change on screen before you confirm.`;
  if (ticket)
    return `${r.items.map((i) => `${i.quantity} ${i.name}`).join(", ")} from ${r.items[0].restaurant}. Total ${r.total} rupees. Please check the order on screen before you confirm.`;
  if (r?.order && !e.change) return `Order placed with ${r.order.items[0].restaurant}. Total ${r.order.total} rupees.`;
  const shown = e.cards.filter((c) => c.dish).slice(0, 2);
  const found = shown.map((c) => `${c.dish.name} from ${c.restaurant}, ₹${c.dish.price}, ${c.dish.arrives_in} minutes`);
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
const ready = (async () => {
  if (!entered) return;
  if (!token) remember(await json("eval/token", initial));
  profile = await json("profile");
  await refresh();
  await welcome();
  resync().catch(() => {});
})();
ready.catch(() => message("I can't reach the server right now. Reload the page to try again."));
