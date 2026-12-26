// The page a friend opens from a group order link. It can only change their own dishes.
const code = location.pathname.split("/").pop();
const key = "group-" + code;
let token = localStorage[key] || "",
  page = null,
  drawn = "",
  busy = false;

async function api(path = "", body, method) {
  const r = await fetch("/api/join/" + encodeURIComponent(code) + path, {
    method: method || (body ? "POST" : "GET"),
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json();
  if (r.status === 401) {
    // The host removed this friend, or the browser kept an old token.
    localStorage.removeItem(key);
    token = "";
  }
  if (!r.ok)
    throw Error(typeof data.detail === "string" ? data.detail : data.detail?.[0]?.msg || "Check your details.");
  return data;
}
const dietOptions = (first) => [
  ...(first ? [new Option("Choose one", "")] : []),
  ...Object.entries(DIETS).map(([k, v]) => new Option(v, k)),
];

async function invite(note = "") {
  page = null;
  drawn = "";
  $("order").hidden = true;
  $("invite").hidden = false;
  $("join").hidden = true;
  let i;
  try {
    i = await api();
  } catch (e) {
    $("invite-title").textContent = "This link doesn't work";
    $("lead").textContent = e.message;
    return;
  }
  if (i.state !== "open") {
    $("invite-title").textContent = {
      closed: `${i.host} isn't taking more dishes`,
      placed: "This order has been placed",
      ended: "This group order has ended",
    }[i.state];
    $("lead").textContent = `Ask ${i.host} if you still want to add something.`;
    return;
  }
  $("invite-title").textContent = `Order with ${i.host}`;
  $("lead").textContent = `${note}${i.restaurant} · ${i.cuisine} · ${i.city}`;
  $("sees").textContent = `${i.host} sees your name, diet, allergies and dishes. Friends see your name and dishes.`;
  $("diet").replaceChildren(...dietOptions(true));
  choices($("allergies"), []);
  $("join").hidden = false;
}
$("join").onsubmit = async (e) => {
  e.preventDefault();
  $("join-error").textContent = "";
  $("enter").disabled = true;
  try {
    const r = await api("", {
      name: $("name").value.trim(),
      diet: $("diet").value,
      allergens: ticked($("allergies")),
    });
    token = localStorage[key] = r.token;
    await load();
  } catch (err) {
    $("join-error").textContent = err.message;
  }
  $("enter").disabled = false;
};

async function load() {
  const next = await api("/order");
  if (!busy) show(next);
}
function show(next) {
  page = next;
  const now = JSON.stringify(next);
  if (now === drawn) return; // Nothing new, so keep the reader's place and focus.
  drawn = now;
  draw();
}
function draw() {
  $("invite").hidden = true;
  $("order").hidden = false;
  const open = page.state === "open";
  $("who").textContent = page.me.name;
  $("title").textContent = page.restaurant;
  $("facts").textContent = `${page.cuisine} · ${page.host}'s group order`;
  $("banner").hidden = open && !page.note;
  $("banner").className = page.state === "ended" ? "status off" : "status";
  $("banner").textContent = {
    open: page.note,
    closed: `${page.host} isn't taking more changes. Your dishes are saved.`,
    ended: `${page.host} ended this group order. Nothing was ordered from it.`,
    placed: page.order ? `${page.host} placed the order. Status: ${sentence(page.order.status)}.` : "",
  }[page.state];
  $("progress").hidden = !page.order || page.order.status === "CANCELLED";
  $("progress").replaceChildren();
  if (page.order) stages($("progress"), page.order.status);
  document.querySelector(".chat").classList.toggle("done", !open);
  $("find").hidden = $("edit").hidden = !open;
  $("rules").textContent = eats(page.me);

  const own = page.mine.reduce((n, i) => n + i.price * i.quantity, 0);
  $("share").textContent = rupees(page.share ?? own);
  $("split").textContent = page.split.length
    ? `Includes your part of ${page.split.join(" and ")}, split between everyone.`
    : "";
  $("left").textContent =
    page.left === null ? "" : `${rupees(page.left)} left of the limit ${page.host} set for everyone.`;
  $("mine").replaceChildren();
  if (!page.mine.length) node($("mine"), "p", open ? "Add something from the menu." : "No dishes.");
  for (const i of page.mine) {
    const row = node($("mine"), "div", "", "row line");
    node(row, "strong", `${i.quantity} × ${i.name}`);
    node(row, "span", rupees(i.price * i.quantity), "amount");
    if (open) stepper($("mine"), i);
  }
  $("others").replaceChildren();
  if (!page.others.length) node($("others"), "p", "No other dishes yet.");
  for (const o of page.others) node($("others"), "p", `${o.name}: ${o.quantity} × ${o.dish}`);
  drawMenu();
}
function drawMenu() {
  const list = $("menu-list");
  const find = $("filter").value.trim().toLowerCase();
  list.replaceChildren();
  if (page.state !== "open") return;
  const found = page.menu
    .filter((d) => d.name.toLowerCase().includes(find))
    .sort((a, b) => (b.rating || 0) - (a.rating || 0));
  if (page.hidden)
    node(list, "p", `${page.hidden} ${page.hidden === 1 ? "dish is" : "dishes are"} hidden because of diet or allergies.`, "facts");
  if (!found.length) node(list, "p", find ? "No dish here matches that." : "Nothing here suits you.", "facts");
  for (const d of found) {
    const row = node(list, "div", "", "dish");
    dishText(row, d);
    const side = node(row, "div", "", "dish-side");
    price(side, d.price);
    const have = page.mine.find((i) => i.id === d.id);
    if (have) stepper(side, have);
    else button(side, "Add", "btn add", () => set(d.id, 1)).setAttribute("aria-label", `Add ${d.name}, ${rupees(d.price)}`);
  }
}
function stepper(parent, d) {
  const box = node(parent, "div", "", "stepper");
  button(box, "−", "step", () => set(d.id, d.quantity - 1)).ariaLabel = "One less " + d.name;
  node(box, "span", d.quantity);
  button(box, "+", "step", () => set(d.id, d.quantity + 1)).ariaLabel = "One more " + d.name;
}
async function set(dish_id, quantity) {
  if (busy) return;
  busy = true;
  $("error").textContent = "";
  try {
    show(await api("/order", { dish_id, quantity }, "PUT"));
  } catch (e) {
    if (!token) await invite("You are no longer in this order. ");
    else {
      $("error").textContent = quantity > 20 ? "You can add up to 20 of a dish." : e.message;
      $("error").scrollIntoView({ block: "nearest" });
    }
  }
  busy = false;
}
$("filter").oninput = drawMenu;
$("edit").onclick = () => {
  $("change-error").textContent = "";
  $("new-diet").replaceChildren(...dietOptions(false));
  $("new-diet").value = page.me.diet;
  choices($("new-allergies"), page.me.allergens);
  $("mine-rules").showModal();
};
$("change").onsubmit = async (e) => {
  e.preventDefault();
  try {
    const { removed, ...next } = await api(
      "/me",
      { diet: $("new-diet").value, allergens: ticked($("new-allergies")) },
      "PUT",
    );
    show(next);
    $("mine-rules").close();
    $("error").textContent = removed.length ? `Removed ${removed.join(", ")} because it no longer suits you.` : "";
  } catch (err) {
    $("change-error").textContent = err.message;
  }
};
for (const el of document.querySelectorAll("[data-close]"))
  el.onclick = () => el.closest("dialog").close();

async function poll() {
  if (!token || busy || document.hidden) return;
  try {
    await load();
  } catch (e) {
    if (!token) await invite("You are no longer in this order. ");
  }
}
(async () => {
  if (token)
    try {
      await load();
    } catch {}
  if (!page) await invite();
  setInterval(poll, 4000);
})();
