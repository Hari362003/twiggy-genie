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
  if (name === "rules") return "Genie's built-in rules answer everything. This is the baseline.";
  return `${run.model} on the live site${run.date ? ", " + day(run.date) : ""}`;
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
