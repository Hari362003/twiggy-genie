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
  "₹" + n.toLocaleString("en-IN", { minimumFractionDigits: Number.isInteger(n) ? 0 : 2 });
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
function dishText(parent, d) {
  const text = node(parent, "div");
  kind(text, d.veg_type);
  node(text, "strong", d.name, "dish-name");
  node(text, "span", `${rupees(d.price)} · ${d.rating} ★ · ${d.eta} min · ${spiceName(d.spice_level)}`, "card-facts");
  if (d.allergens.length)
    node(text, "span", "Contains " + d.allergens.map(words).join(", "), "card-facts");
}
function stages(parent, status) {
  const bar = node(parent, "div", "", "stages");
  bar.setAttribute("aria-hidden", "true");
  STAGES.forEach((s, n) => node(bar, "i", "", n <= STAGES.indexOf(status) ? "on" : ""));
}
