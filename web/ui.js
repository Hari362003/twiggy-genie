// Shared by the main page and the page friends open from a group order link.
const $ = (id) => document.getElementById(id);
const DIETS = {
  veg: "Vegetarian",
  jain: "Jain",
  eggetarian: "Eggetarian",
  nonveg: "Non-vegetarian",
};
const ALLERGENS = ["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"];
const KINDS = { veg: "Veg", egg: "Egg", nonveg: "Non-veg" };
const STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const rupees = (n) =>
  "₹" +
  n.toLocaleString("en-IN", {
    minimumFractionDigits: Number.isInteger(n) ? 0 : 2,
    maximumFractionDigits: 2,
  });
// Genie's sentences come with plain numbers. On screen every amount is grouped the same way.
const grouped = (text) => text.replace(/₹(\d{4,})/g, (_, n) => rupees(+n));
const words = (s) => s.replaceAll("_", " ");
const sentence = (s) => words(s)[0].toUpperCase() + words(s).slice(1).toLowerCase();
function node(parent, tag, value = "", cls = "") {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = value;
  parent?.append(el);
  return el;
}
function button(parent, label, cls, act) {
  const el = node(parent, "button", label, cls);
  el.type = "button";
  el.onclick = act;
  return el;
}
function kind(parent, type) {
  const el = node(parent, "span", KINDS[type], "kind " + type);
  return el;
}
function choices(box, chosen) {
  box.querySelectorAll("label").forEach((x) => x.remove());
  for (const a of ALLERGENS) {
    const label = node(box, "label", "", "check");
    const input = node(label, "input");
    input.type = "checkbox";
    input.value = a;
    input.checked = chosen.includes(a) || (chosen.includes("nut") && /nut/.test(a));
    label.append(sentence(a));
  }
}
const ticked = (box) => [...box.querySelectorAll(":checked")].map((x) => x.value);
const spiceName = (n) => ["Not spicy", "Mild", "Mild", "Medium", "Hot", "Very hot"][n];
const eats = (p) =>
  [DIETS[p.diet] || "Diet not set", ...p.allergens.map((a) => "no " + words(a))].join(" · ");
function price(parent, amount, note = "", cls = "price") {
  const el = node(parent, "span", "", cls);
  node(el, "strong", rupees(amount));
  if (note) node(el, "small", note);
  return el;
}
// Averages and counts come from the menu data. A count is shown only when the data has one.
function rating(value, count) {
  if (count === 0) return "No ratings yet";
  if (value == null) return "";
  return count > 0
    ? `★ ${value} (${count.toLocaleString("en-IN")} rating${count === 1 ? "" : "s"})`
    : `★ ${value}/5`;
}
const listed = (d) =>
  d.allergens_known === false
    ? "Allergens not listed. Ask the restaurant."
    : d.allergens.length
      ? "Contains " + d.allergens.map(words).join(", ")
      : "";
function facts(parent, d) {
  const line = node(parent, "span", "", "card-facts");
  kind(line, d.veg_type);
  node(
    line,
    "span",
    [spiceName(d.spice_level), `Est. ${d.arrives_in} min`].join(" · "),
  );
  const rated = rating(d.rating, d.rating_count);
  if (rated) node(line, "span", (d.rating_count ? "" : "Dish ") + rated, "rated");
  const has = listed(d);
  if (has) node(parent, "span", has, "contains");
}
function dishText(parent, d, named = true) {
  const text = node(parent, "div", "", "dish-text");
  if (named) node(text, "strong", d.name, "dish-name");
  facts(text, d);
  return text;
}
function stages(parent, status) {
  const bar = node(parent, "div", "", "stages");
  bar.setAttribute("aria-hidden", "true");
  STAGES.forEach((s, n) => node(bar, "i", "", n <= STAGES.indexOf(status) ? "on" : ""));
}
