// The evaluation page. Each run keeps its own panel and its own table.
const TITLES = { gemini: "Real Gemini", rules: "Rules only, no AI model" };
const OUTCOMES = {
  ordered: "Ordered after a yes",
  refused: "Refused, as expected",
  clarified: "Asked a question first",
  asked_again: "Asked twice above ₹2,000",
  unavailable: "No matching dish",
  unfulfilled: "Missed",
  agent_error: "Stopped with an error",
  violation: "Broke a rule",
};
const BAD = ["unfulfilled", "agent_error", "violation"];
const seconds = (ms) => (ms / 1000).toFixed(1) + " s";
const percent = (n, all) => +((100 * n) / all).toFixed(1) + "%";
const day = (iso) =>
  new Date(iso + "T00:00").toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" });

function source(name, run) {
  if (name === "rules") return `Version ${run.version}. Genie's built-in rules answer everything. This is the baseline.`;
  return `Version ${run.version}. ${run.model} on the live site${run.date ? ", " + day(run.date) : ""}`;
}
function spend(run) {
  if (!run.model) return "₹0, no model used";
  return run.usd === null ? "Not measured" : `about $${run.usd.toFixed(3)} at paid rates`;
}
function bar(parent, share, cls = "") {
  const track = node(parent, "span", "", "bar " + cls);
  track.setAttribute("aria-hidden", "true");
  node(track, "i").style.width = 100 * share + "%";
}
function panel(name, run) {
  const box = node($("runs"), "section", "", "panel");
  box.id = "run-" + name;
  node(box, "h2", TITLES[name]);
  node(box, "p", source(name, run), "facts");
  const score = node(box, "p", "", "score");
  node(score, "strong", `${run.success}/${run.evaluated}`);
  node(score, "span", `requests completed (${percent(run.success, run.evaluated)})`);
  if (run.evaluated < run.total)
    node(box, "p", `This run is not finished: ${run.evaluated} of ${run.total} requests so far.`, "facts");
  const facts = node(box, "dl");
  for (const [label, value] of [
    ["Rule violations", run.violations],
    ["Average tool calls per request", run.avg_calls.toFixed(1)],
    ["Typical time per request (median)", seconds(run.median_ms)],
    ["Slowest request", seconds(run.max_ms)],
    [`Model cost for ${run.evaluated} requests`, spend(run)],
  ]) {
    const line = node(facts, "div");
    node(line, "dt", label);
    node(line, "dd", value);
  }
  node(box, "h3", "What happened");
  const list = node(box, "ul", "", "outcomes");
  for (const [status, label] of Object.entries(OUTCOMES)) {
    const n = run.counts[status];
    if (!n) continue;
    const line = node(list, "li");
    node(line, "span", label);
    bar(line, n / run.evaluated, status === "unavailable" ? "none" : BAD.includes(status) ? "bad" : "");
    node(line, "span", n, "n");
  }
  const own = run.cases.filter((c) => !c.used_model).length;
  if (run.model && own)
    node(
      box,
      "p",
      `${own} of the ${run.evaluated} requests were too vague to search, such as “make it two”. Genie's own rules answered those without calling Gemini.`,
      "aside",
    );
}
function table(name, runs) {
  const run = runs[name];
  for (const b of $("pick").children) b.setAttribute("aria-pressed", b.value === name);
  $("rows").replaceChildren();
  for (const c of run.cases) {
    const row = node($("rows"), "tr");
    const asked = node(row, "td");
    node(asked, "strong", c.text);
    node(asked, "span", `${c.city} · ${eats(c)}`, "facts");
    if (run.model && !c.used_model) node(asked, "span", "Answered without Gemini", "facts");
    node(row, "td", OUTCOMES[c.status], "outcome" + (BAD.includes(c.status) ? " bad" : ""));
    node(row, "td", c.calls, "num");
    node(row, "td", seconds(c.ms), "num");
  }
}
async function start() {
  try {
    const reply = await fetch("/eval-results");
    if (!reply.ok) throw Error();
    const runs = await reply.json();
    const names = Object.keys(TITLES).filter((n) => runs[n]);
    if (!names.length) throw Error();
    for (const name of names) {
      panel(name, runs[name]);
      button($("pick"), TITLES[name].split(",")[0], "btn", () => table(name, runs)).value = name;
    }
    table(names[0], runs);
    $("cases").hidden = $("about").hidden = false;
  } catch {
    $("error").textContent = "The results didn't load. Refresh the page to try again.";
  }
}
start();

// The 200 development cases. Loaded when the tab is first opened, because the replays are long.
const RESULTS = { pass: "Passed", fail: "Failed", unsupported: "Not supported", blocked: "Blocked", unrun: "Not run" };
let dev = null;

function devPanel(title, about, data) {
  const s = data.summary;
  const box = node($("dev-runs"), "section", "", "panel");
  node(box, "h2", title);
  node(box, "p", about, "facts");
  const score = node(box, "p", "", "score");
  node(score, "strong", `${s.pass}/${s.planned}`);
  node(score, "span", `runs passed (${percent(s.pass, s.planned)} of all, ${percent(s.pass, s.pass + s.fail)} of supported runs)`);
  const list = node(box, "ul", "", "outcomes");
  for (const [key, label] of Object.entries(RESULTS)) {
    const line = node(list, "li");
    node(line, "span", label);
    bar(line, s[key] / s.planned, key === "fail" ? "bad" : key === "pass" ? "" : "none");
    node(line, "span", s[key], "n");
  }
  const facts = node(box, "dl");
  for (const [label, value] of [
    ["Failures in the wording only", s.fail_words_only],
    ["Average tool calls per run", (s.tool_calls / s.planned).toFixed(1)],
    ["Runs that fell back to the rules", s.fallback_runs],
    ["Time per message, typical (median)", s.turn_ms.median + " ms"],
    ["Time per message, average", s.turn_ms.mean + " ms"],
    ["Time per message, 95% are faster than", s.turn_ms.p95 + " ms"],
    ["Slowest message", s.turn_ms.max + " ms"],
    ["Model cost", "₹0, no model used"],
  ]) {
    const line = node(facts, "div");
    node(line, "dt", label);
    node(line, "dd", value);
  }
}
const has = (runs, ...results) => runs.some((r) => results.includes(r.result));
function verdict(runs) {
  return ["fail", "unrun", "blocked", "unsupported"].find((x) => has(runs, x)) || "pass";
}
function replay(parent, run) {
  const box = node(parent, "div", "", "replay");
  const head = node(box, "h4", sentence(run.variant));
  node(head, "span", RESULTS[run.result], run.result === "fail" ? "outcome bad" : "outcome");
  if (run.reason) node(box, "p", run.reason, "facts");
  for (const t of run.turns) {
    node(box, "p", t.user, "said me");
    node(box, "p", t.genie, "said");
    const cart = Object.entries(t.cart).map(([k, n]) => `${n} × ${k}`).join(", ") || "empty";
    node(box, "p", `${t.tools.join(" → ") || "no tool calls"} · cart: ${cart} · orders: ${t.orders}`, "trace");
  }
  if (run.before?.reason) node(box, "p", `Before the upgrade: ${RESULTS[run.before.result].toLowerCase()}. ${run.before.reason}`, "facts");
}
function devCases() {
  const show = $("dev-filter").value;
  const find = $("dev-find").value.trim().toLowerCase();
  const list = $("dev-cases");
  list.replaceChildren();
  let area = "", count = 0;
  for (const c of dev.cases) {
    const runs = dev.byCase[c.id] || [];
    const now = verdict(runs);
    const wasBad = runs.some((r) => r.before?.result === "fail");
    if (show === "fixed" ? !(wasBad && now === "pass") : show && now !== show) continue;
    if (find && !`${c.id} ${c.title} ${c.area}`.toLowerCase().includes(find)) continue;
    if (c.area !== area) node(list, "h3", (area = c.area));
    count++;
    const box = node(list, "details", "", "case");
    const top = node(box, "summary");
    node(top, "span", c.id, "facts");
    node(top, "strong", c.title);
    node(top, "span", RESULTS[now], now === "fail" ? "outcome bad" : "outcome");
    box.ontoggle = () => {
      if (box.open && box.children.length === 1) for (const r of runs) replay(box, r);
    };
  }
  $("dev-count").textContent = `${count} of ${dev.cases.length} cases. Open one to read its replay.`;
}
async function openDev() {
  if (dev) return;
  try {
    const reply = await fetch("/eval-cases");
    const data = await reply.json();
    if (!data.runs) throw Error();
    data.byCase = Object.groupBy ? Object.groupBy(data.runs, (r) => r.case) : data.runs.reduce((all, r) => ((all[r.case] ||= []).push(r), all), {});
    dev = data;
    $("dev-lead").textContent = "200 situations from a written specification, each run four times. The checks read the saved cart, orders and tool calls first, then the reply.";
    devPanel("Now", `Version ${data.version}, ${day(data.date)}. Rules only. ${data.environment}.`, data);
    if (data.before) devPanel("Before the upgrade", `Version ${data.before.version}, ${day(data.before.date)}. The same runs and checks on the older code. Some checks look for wording and features that only the new version has.`, data.before);
    devCases();
  } catch {
    $("error").textContent = "The results didn't load. Refresh the page to try again.";
  }
}
$("dev-filter").onchange = $("dev-find").oninput = () => dev && devCases();
function view(name) {
  for (const b of $("views").children) {
    b.setAttribute("aria-pressed", b.value === name);
    $("view-" + b.value).hidden = b.value !== name;
  }
  if (name === "development") openDev();
}
for (const b of $("views").children)
  b.onclick = () => {
    history.replaceState(null, "", "#" + b.value);
    view(b.value);
  };
if (["development", "independent"].includes(location.hash.slice(1))) view(location.hash.slice(1));
