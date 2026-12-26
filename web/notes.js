// The one editor for notes: on a dish, for the kitchen, or for the delivery.
const MAX_NOTE = 200;
const SHORTCUTS = {
  item: ["Extra spicy", "Less spicy", "Less oil"],
  kitchen: ["Pack separately", "No cutlery"],
  delivery: ["Don't ring the bell", "Leave it at the door"],
};
let noteJob = null;
const length = (text) => [...text].length;

/* job: {kind, title, about, text, count, action, save(text, quantity)}. save returns a promise. */
function openNote(job) {
  noteJob = job;
  $("note-title").textContent = job.title;
  $("note-about").textContent = job.about || "";
  $("note-text").value = job.text || "";
  $("note-error").textContent = "";
  $("note-shortcuts").replaceChildren();
  for (const s of SHORTCUTS[job.kind])
    button($("note-shortcuts"), s, "chip small", () => {
      const now = $("note-text").value.trim();
      $("note-text").value = now ? `${now}, ${s[0].toLowerCase()}${s.slice(1)}` : s;
      countNote();
      $("note-text").focus();
    });
  $("note-some").hidden = !(job.count > 1);
  $("note-quantity").replaceChildren();
  for (let n = job.count || 1; n > 0; n--)
    $("note-quantity").append(new Option(n === job.count ? `All ${n}` : `${n} of ${job.count}`, n));
  $("note-save").textContent = job.action || "Save note";
  $("note-remove").hidden = !job.text;
  countNote();
  $("note-dialog").showModal();
  $("note-text").focus();
}
function countNote() {
  const n = length($("note-text").value.trim());
  $("note-count").textContent = `${n} of ${MAX_NOTE} characters`;
  const over = n > MAX_NOTE;
  $("note-count").classList.toggle("over", over);
  $("note-text").setAttribute("aria-invalid", over);
  $("note-error").textContent = over
    ? `That is ${n - MAX_NOTE} over the limit. Shorten it to save it. Nothing is cut for you.`
    : "";
  $("note-save").disabled = over || (!n && !noteJob?.text);
}
async function saveNote(text) {
  $("note-save").disabled = $("note-remove").disabled = true;
  try {
    await noteJob.save(text, +$("note-quantity").value || 1);
    $("note-dialog").close();
  } catch (e) {
    $("note-error").textContent = e.message;
  }
  $("note-remove").disabled = false;
  $("note-save").disabled = false;
}
$("note-text").oninput = countNote;
$("note-form").onsubmit = (e) => {
  e.preventDefault();
  if (length($("note-text").value.trim()) <= MAX_NOTE) saveNote($("note-text").value);
};
$("note-remove").onclick = () => saveNote("");

// Saving always goes to the server first. The page then shows what was really stored.
async function noteSaved(path, body, saidOk) {
  const checking = !!ticket;
  const r = await json(path, body, "PUT");
  stale();
  await refresh();
  announce(saidOk);
  if (checking) suggestions(["Review my order"]);
  return r;
}
const SUBJECT = "Request saved, subject to restaurant availability.";
function noteItem(cart, i) {
  openNote({
    kind: "item",
    title: `Kitchen note · ${i.name}`,
    about: "A request, not a promise. For an allergy, use your preferences instead.",
    text: i.note,
    count: i.quantity,
    save: (text, quantity) =>
      noteSaved(`carts/${cart.number}/note`, { line: i.line, text, quantity }, text.trim() ? SUBJECT : "Note removed."),
  });
}
function noteKitchen(cart) {
  openNote({
    kind: "kitchen",
    title: "Kitchen note for this order",
    about: `For ${cart.restaurant}, about the whole order.`,
    text: cart.kitchen_note,
    save: (text) => noteSaved(`carts/${cart.number}/kitchen`, { text }, text.trim() ? SUBJECT : "Note removed."),
  });
}
function noteDelivery() {
  openNote({
    kind: "delivery",
    title: "Delivery instructions",
    about: "For your next order only. This demo has no rider, so nobody reads it.",
    text: deliveryNote,
    save: (text) => noteSaved("delivery-note", { text }, text.trim() ? "Delivery instructions saved." : "Delivery instructions removed."),
  });
}
