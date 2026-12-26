// Placed orders: tracking, the time left to change one, and the editor.
// Every deadline comes from the server, and is measured against the server's clock.
let skew = 0;
let tracked = [];
let connected = true;
const serverNow = () => Date.now() / 1000 + skew;
const syncClock = (now) => now && (skew = now - Date.now() / 1000);
const clock = (at) =>
  new Date(at * 1000).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
const shortId = (o) => "#" + o.order_id.slice(0, 6);
const left = (o) => (o.edit_until && o.status === "PLACED" ? Math.max(0, o.edit_until - serverNow()) : 0);
const countdown = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const change = (n) => (n ? `${n > 0 ? "+" : "−"}${rupees(Math.abs(n))}` : "No price change");

function noteLine(parent, label, text, cls = "note-line") {
  const p = node(parent, "p", "", cls);
  node(p, "span", label + " ");
  node(p, "b", text);
  return p;
}
function orderLines(parent, o) {
  for (const i of o.items) {
    const row = node(parent, "div", "", "row order-line");
    node(row, "span", `${i.quantity} × ${i.name}${i.who ? " for " + i.who : ""}`);
    node(row, "span", rupees(i.price * i.quantity), "amount");
    if (i.note) noteLine(parent, "Kitchen note", i.note);
  }
  if (o.kitchen_note) noteLine(parent, "Kitchen note for the order", o.kitchen_note);
  if (o.delivery_note) noteLine(parent, "Delivery instructions", o.delivery_note);
}
function drawOrders(live, latest) {
  const box = $("tracking");
  tracked = live.length ? live : latest ? [latest] : [];
  box.hidden = !tracked.length;
  const opened = new Set([...box.querySelectorAll("details[open]")].map((d) => d.dataset.id));
  const focus = box.contains(document.activeElement) ? document.activeElement.dataset.key : "";
  box.replaceChildren();
  for (const o of tracked) {
    const el = node(box, "section", "", o.status === "CANCELLED" ? "status off order" : "status order");
    el.setAttribute("aria-label", `Order ${shortId(o)} from ${o.items[0].restaurant}`);
    const head = node(el, "div", "", "row");
    node(head, "strong", `${o.items[0].restaurant} · ${sentence(o.status)}`);
    node(head, "span", shortId(o), "ref");
    if (o.status !== "CANCELLED") stages(el, o.status);
    if (o.status !== "CANCELLED" && o.status !== "DELIVERED" && o.placed_at)
      node(el, "p", `Est. arrival ${clock(o.placed_at + o.arrives_in * 60)}, ${o.arrives_in} min after ordering`);
    const more = node(el, "details", "", "order-details");
    more.dataset.id = o.order_id;
    more.open = opened.has(o.order_id) || !opened.size;
    node(more, "summary", `${count(o.items.reduce((n, i) => n + i.quantity, 0))} · ${rupees(o.total)}`);
    orderLines(more, o);
    node(more, "p", `${PAY[o.payment_method]}, simulated. ${o.status === "CANCELLED" ? "" : "Deliver to " + o.address}`);
    if (o.changes?.length)
      node(more, "p", "Changed after ordering: " + o.changes.map((c) => change(c.difference)).join(", "));
    if (left(o)) {
      const time = node(el, "div", "", "window");
      time.dataset.order = o.order_id;
      const now = node(time, "strong", "", "left");
      now.setAttribute("aria-hidden", "true"); // Read out only at milestones, not every second.
      node(time, "p", `You can change it until ${clock(o.edit_until)}. Your original order continues unless you confirm changes.`);
      const row = node(time, "div", "", "pair");
      button(row, "Edit order", "btn primary", () => openOrder(o)).dataset.key = "edit" + o.order_id;
      button(row, "Cancel order", "btn outline", () => askCancel(o)).dataset.key = "cancel" + o.order_id;
    } else if (o.status === "PLACED" || o.status === "ACCEPTED") {
      if (o.edit_until) node(el, "p", "The time for changes is over. This is your confirmed order.");
      button(el, "Cancel order", "btn outline", () => askCancel(o)).dataset.key = "cancel" + o.order_id;
    }
    if (!connected) {
      node(el, "p", "Live updates stopped. This is the last known state.");
      button(el, "Refresh status", "btn outline", resync);
    }
  }
  if (focus) box.querySelector(`[data-key="${focus}"]`)?.focus();
  tick();
  drawDock();
}
const spokenAt = {};
function tick() {
  for (const el of document.querySelectorAll(".window")) {
    const o = tracked.find((x) => x.order_id === el.dataset.order);
    const s = o ? left(o) : 0;
    const text = !connected
      ? `Offline · changes close at ${clock(o.edit_until)}`
      : s
        ? `Order placed · Edit for ${countdown(s)}`
        : "Checking the order…";
    el.querySelector(".left").textContent = text;
    el.classList.toggle("soon", s > 0 && s <= 60);
    const stage = s <= 0 ? "over" : s <= 60 ? "minute" : "";
    if (stage && spokenAt[o.order_id] !== stage) {
      spokenAt[o.order_id] = stage;
      announce(
        stage === "minute"
          ? `One minute left to change your order from ${o.items[0].restaurant}.`
          : `The time to change your order from ${o.items[0].restaurant} is over. It continues as you confirmed it.`,
      );
      if (stage === "over") resync();
    }
  }
  const o = editing && tracked.find((x) => x.order_id === editing.order.order_id);
  if (o && $("order-dialog").open) {
    const s = left(o);
    $("order-left").textContent = s ? `${countdown(s)} left, until ${clock(o.edit_until)}` : "Time is over";
    $("order-left").classList.toggle("soon", s <= 60);
    if (!s && !editing.over) closeEditing(o);
  }
  const dock = $("dock-order");
  const first = tracked.find((x) => left(x));
  if (first && connected) dock.textContent = `Order placed · Edit for ${countdown(left(first))}`;
}
setInterval(tick, 1000);

/* Read the saved orders again. Used after a reload, a lost connection and a return to the tab. */
async function resync() {
  try {
    const data = await json("orders");
    syncClock(data.now);
    const live = data.orders.filter((o) => !["DELIVERED", "CANCELLED"].includes(o.status));
    connected = true;
    drawOrders(live, data.orders[0]);
    if (live.length) track();
    return data.orders;
  } catch (e) {
    connected = false;
    drawOrders(tracked.filter((o) => o.status !== "CANCELLED"), tracked[0]);
    throw e;
  }
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && tracked.length) resync().catch(() => {});
});
addEventListener("online", () => resync().catch(() => {}));
addEventListener("offline", () => {
  if (!tracked.length) return;
  connected = false;
  drawOrders(tracked, tracked[0]);
});

const seen = {};
let retry = 0;
async function track() {
  watch?.abort();
  const mine = (watch = new AbortController());
  try {
    const r = await fetch("/api/events", {
      headers: { Authorization: "Bearer " + token },
      signal: mine.signal,
    });
    if (!r.ok) throw Error("No updates");
    let live = [];
    await stream(r, (e) => {
      syncClock(e.now);
      connected = true;
      retry = 0;
      live = e.live;
      drawOrders(e.live, e.order);
      const { order } = e;
      for (const o of order && !live.some((x) => x.order_id === order.order_id) ? [...live, order] : live) {
        // The first sight of an order is its current state. Only later changes are news.
        const old = seen[o.order_id];
        seen[o.order_id] = o.status;
        if (old && old !== o.status) message(`${o.items[0].restaurant}: ${sentence(o.status)}`, "status news");
      }
    });
    if (live.length) throw Error("The updates ended early");
  } catch (e) {
    if (mine.signal.aborted) return;
    connected = false;
    drawOrders(tracked, tracked[0]);
    retry = Math.min(retry + 1, 5);
    setTimeout(() => mine === watch && resync().catch(() => {}), retry * 3000);
  }
}

function askCancel(o) {
  $("cancel-about").textContent =
    `${o.items[0].restaurant} ${shortId(o)}, ${rupees(o.total)}. Payment was simulated, so there is nothing to refund.`;
  $("cancel-error").textContent = "";
  $("cancel-yes").onclick = async () => {
    $("cancel-yes").disabled = true;
    try {
      const r = await json("commerce/cancel_order", { order_id: o.order_id });
      if (!r.ok) throw Error(r.error);
      $("cancel-dialog").close();
      if ($("order-dialog").open) $("order-dialog").close();
      message(`Your order from ${o.items[0].restaurant} is cancelled. No money was taken.`);
    } catch (e) {
      $("cancel-error").textContent = e.message;
    }
    $("cancel-yes").disabled = false;
    resync().catch(() => {});
  };
  $("cancel-dialog").showModal();
}

// The editor works on a copy. The order itself only changes when the server confirms a review.
let editing = null;
const own = (o) => o.items.filter((i) => !i.who);
async function openOrder(o) {
  editing = {
    order: o,
    items: own(o).map((i) => ({ ...i })),
    kitchen_note: o.kitchen_note,
    delivery_note: o.delivery_note,
    review: null,
    over: false,
    menu: [],
  };
  $("order-title").textContent = `Edit order · ${o.items[0].restaurant}`;
  $("order-error").textContent = "";
  $("order-find").value = "";
  drawEditor();
  if (!$("order-dialog").open) $("order-dialog").showModal();
  tick();
  try {
    const r = await json("commerce/get_menu", { restaurant_id: o.items[0].restaurant_id });
    if (editing?.order.order_id === o.order_id) {
      editing.menu = r.items || [];
      drawFind();
    }
  } catch {
    $("order-found").textContent = "I couldn't load the menu. You can still change what is in the order.";
  }
}
function changed() {
  editing.review = null;
  $("order-error").textContent = "";
  drawEditor();
}
function drawEditor() {
  const e = editing;
  const box = $("order-lines");
  const focus = box.contains(document.activeElement) ? document.activeElement.ariaLabel : "";
  box.replaceChildren();
  $("order-edit").hidden = !!e.review || e.over;
  $("order-review").hidden = !e.review && !e.over;
  if (e.over) {
    $("order-review").replaceChildren();
    node($("order-review"), "h3", "Your confirmed order");
    orderLines($("order-review"), e.order);
    const row = node($("order-review"), "div", "", "row total");
    node(row, "span", "Total");
    node(row, "span", rupees(e.order.total), "amount");
    return;
  }
  if (e.review) return drawReview();
  e.items.forEach((i, n) => {
    const row = node(box, "div", "", "edit-line");
    const head = node(row, "div", "", "row");
    node(head, "strong", i.name, "dish-name");
    node(head, "span", `${rupees(i.price)} each`, "amount");
    if (i.note) noteLine(row, "Kitchen note", i.note);
    const tools = node(row, "div", "", "row");
    const step = node(tools, "div", "", "stepper");
    const less = button(step, "−", "step", () => {
      if (i.quantity > 1) i.quantity--;
      else e.items.splice(n, 1);
      changed();
    });
    less.ariaLabel = i.quantity > 1 ? "One less " + i.name : "Remove " + i.name;
    node(step, "span", i.quantity);
    button(step, "+", "step", () => {
      if (i.quantity < 99) i.quantity++;
      changed();
    }).ariaLabel = "One more " + i.name;
    button(tools, i.note ? "Edit note" : "Add note", "btn", () =>
      openNote({
        kind: "item",
        title: `Kitchen note · ${i.name}`,
        about: "It is saved with the order when you confirm the changes.",
        text: i.note,
        count: i.quantity,
        action: "Use this note",
        save: async (text, quantity) => {
          const said = text.trim();
          if (quantity < i.quantity) {
            i.quantity -= quantity;
            e.items.splice(n + 1, 0, { ...i, quantity, note: said });
          } else i.note = said;
          changed();
        },
      }),
    ).ariaLabel = `${i.note ? "Edit" : "Add"} note for ${i.name}`;
    button(tools, "Remove", "btn", () => {
      e.items.splice(n, 1);
      changed();
    }).ariaLabel = "Remove all " + i.name;
  });
  if (!e.items.length) node(box, "p", "Nothing of yours is left. To stop the whole order, cancel it instead.", "facts");
  for (const i of e.order.items.filter((x) => x.who))
    node(box, "p", `${i.quantity} × ${i.name} for ${i.who} stays as it is.`, "facts");
  for (const [id, key, name] of [
    ["order-kitchen", "kitchen_note", "kitchen"],
    ["order-delivery", "delivery_note", "delivery"],
  ]) {
    const label = name === "kitchen" ? "Kitchen note for this order" : "Delivery instructions";
    $(id).replaceChildren();
    const row = node($(id), "div", "", "row");
    const text = node(row, "div");
    node(text, "strong", label);
    node(text, "p", e[key] || "None", "facts");
    button(row, e[key] ? "Edit" : "Add", "btn", () =>
      openNote({
        kind: name, title: label, about: "It is saved with the order when you confirm the changes.",
        text: e[key], action: "Use this note",
        save: async (t) => {
          e[key] = t.trim();
          changed();
        },
      }),
    ).ariaLabel = `${e[key] ? "Edit" : "Add"} ${label.toLowerCase()}`;
  }
  const same =
    JSON.stringify(e.items.map((i) => [i.id, i.quantity, i.note])) ===
      JSON.stringify(own(e.order).map((i) => [i.id, i.quantity, i.note])) &&
    e.kitchen_note === e.order.kitchen_note &&
    e.delivery_note === e.order.delivery_note;
  $("order-check").disabled = same;
  $("order-check").textContent = e.items.length || e.order.items.some((i) => i.who) ? "Review changes" : "Cancel order";
  drawFind();
  if (focus) [...box.querySelectorAll("button")].find((b) => b.ariaLabel === focus)?.focus();
}
function drawFind() {
  const box = $("order-found");
  const find = $("order-find").value.trim().toLowerCase();
  box.replaceChildren();
  if (!find) return;
  const found = editing.menu.filter((d) => d.name.toLowerCase().includes(find)).slice(0, 6);
  if (!found.length) node(box, "p", "No dish here matches that and suits you.", "facts");
  for (const d of found) {
    const row = node(box, "div", "", "dish");
    dishText(row, d);
    const side = node(row, "div", "", "dish-side");
    price(side, d.price);
    button(side, "Add", "btn add", () => {
      const had = editing.items.find((i) => i.id === d.id && !i.note);
      if (had) had.quantity++;
      else editing.items.push({ ...d, quantity: 1, note: "" });
      $("order-find").value = "";
      changed();
      announce(`${d.name} is in your draft. Review the changes to save it.`);
      $("order-find").focus();
    }).ariaLabel = `Add ${d.name}, ${rupees(d.price)}`;
  }
}
$("order-find").oninput = drawFind;

function reviewRows(box, r) {
  const list = node(box, "ul", "", "diff");
  for (const line of r.lines) node(list, "li", grouped(line));
  const row = node(box, "div", "", "row total");
  node(row, "span", "New total");
  const sum = node(row, "span", "", "amount");
  if (r.difference) node(sum, "s", rupees(r.order.total)).ariaLabel = `Was ${rupees(r.order.total)}`;
  node(sum, "span", (r.difference ? " " : "") + rupees(r.total));
  node(box, "p", `${change(r.difference)}. ${r.difference ? "The adjustment is simulated." : ""}`, "facts");
  if (r.order.placed_at)
    node(box, "p", `Est. arrival ${clock(r.order.placed_at + r.arrives_in * 60)}, ${r.arrives_in} min after ordering`, "facts");
  for (const w of r.warnings) node(box, "p", w, "warn");
}
const confirmLabel = (r) =>
  !r.ok
    ? `Yes, I am sure · ${rupees(r.total)}`
    : r.difference
      ? `Confirm changes · ${change(r.difference)}`
      : "Save changes · No price change";
function drawReview() {
  const r = editing.review;
  const box = $("order-review");
  box.replaceChildren();
  node(box, "h3", r.ok ? "Check your changes" : "Not changed yet");
  if (!r.ok) node(box, "p", grouped(r.error), "warn");
  else if (r.needs_extra_confirmation)
    node(box, "p", `${rupees(r.total)} is ${grouped(r.extra_confirmation_reasons.join(" and "))}, so I'll ask you twice.`, "facts");
  reviewRows(box, r);
  const go = button(box, confirmLabel(r), "btn primary", () => sendChange(go));
  button(box, "Back to editing", "btn", () => {
    editing.review = null;
    drawEditor();
  });
  node(box, "p", "Your original order continues unless you confirm changes.", "facts");
  go.focus();
}
const body = (e) => ({
  revision: e.order.revision,
  items: e.items.map((i) => ({ dish_id: i.id, quantity: i.quantity, note: i.note || "" })),
  kitchen_note: e.kitchen_note || "",
  delivery_note: e.delivery_note || "",
});
$("order-check").onclick = async () => {
  const e = editing;
  if (!e.items.length && !e.order.items.some((i) => i.who)) return askCancel(e.order);
  $("order-check").disabled = true;
  try {
    const r = await json(`orders/${e.order.order_id}/changes`, body(e));
    if (!r.ok) refuseChange(r);
    else {
      e.review = r;
      drawEditor();
    }
  } catch (err) {
    $("order-error").textContent = navigator.onLine
      ? err.message
      : "You're offline. Your changes were not sent, and your confirmed order continues.";
    $("order-check").disabled = false;
  }
};
async function sendChange(go) {
  const e = editing;
  go.disabled = true;
  try {
    const r = await json(`orders/${e.order.order_id}/changes/confirm`, { confirmation_id: e.review.confirmation_id });
    if (r.applied) return await changeSaved(r.order, r.difference);
    if (r.confirmation_id) {
      e.review = r; // The first yes was counted. This one is separate.
      return drawEditor();
    }
    refuseChange(r);
  } catch {
    // The answer got lost. Read what was really saved before anyone tries again.
    try {
      const now = (await resync()).find((o) => o.order_id === e.order.order_id);
      if (now.revision > e.order.revision) return await changeSaved(now, now.changes.at(-1).difference);
      e.order = now;
      e.review = null;
      drawEditor();
      $("order-error").textContent = "The connection dropped. I checked, and your change was not saved. You can review it again.";
    } catch {
      $("order-error").textContent = "You're offline, so I can't tell yet whether your change was saved. I'll check when you're back. Don't send it again.";
    }
  }
}
async function changeSaved(o, difference) {
  $("order-dialog").close();
  message(`Your order from ${o.items[0].restaurant} is updated: ${o.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}. Total ${rupees(o.total)}${difference ? `, ${rupees(Math.abs(difference))} ${difference > 0 ? "more" : "less"} than before` : ""}.`);
  await resync().catch(() => {});
}
/* The server said no. Show its reason and the order it still holds. */
function refuseChange(r) {
  $("order-error").textContent = grouped(r.error);
  const e = editing;
  e.review = null;
  if (r.order) {
    const moved = r.order.revision !== e.order.revision;
    e.order = r.order;
    if (r.order.status !== "PLACED" || left(r.order) <= 0) return closeEditing(r.order, r.error);
    if (moved) Object.assign(e, { items: own(r.order).map((i) => ({ ...i })), kitchen_note: r.order.kitchen_note, delivery_note: r.order.delivery_note });
  }
  drawEditor();
}
function closeEditing(o, why = "") {
  editing.over = true;
  editing.review = null;
  editing.order = o;
  if ($("note-dialog").open) $("note-dialog").close();
  $("order-error").textContent =
    why || "The time to change this order is over, so your edits were discarded. It continues as you last confirmed it.";
  drawEditor();
}
$("order-discard").onclick = () => {
  json(`orders/${editing.order.order_id}/changes`, undefined, "DELETE").catch(() => {});
  $("order-dialog").close();
};
$("order-dialog").onclose = () => (editing = null);

/* A change proposed in chat gets the same review, with the answer sent as a message. */
function changeCard(r) {
  const box = node($("feed"), "section", "", "pay");
  node(box, "h3", r.ok ? "Check your changes" : "Not changed yet");
  node(box, "p", `${r.order.items[0].restaurant} ${shortId(r.order)} · until ${clock(r.order.edit_until)}`, "facts");
  reviewRows(box, r);
  button(box, confirmLabel(r), "btn primary", () => ask("yes", "Confirm the changes"));
  button(box, "Discard changes", "btn", () => ask("no", "Discard the changes"));
  endAt(box, r.expires_at);
}
