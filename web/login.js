const $ = (id) => document.getElementById(id);
let mode = "login";

function show(next) {
  mode = next;
  const signup = mode === "signup";
  $("title").textContent = signup ? "Create your account" : "Welcome back";
  $("lead").textContent = signup
    ? "Genie uses this to pick dishes that are right for you."
    : "Sign in, then tell Genie what you feel like eating.";
  $("submit").textContent = signup ? "Create account" : "Sign in";
  $("extra").hidden = $("extra").disabled = !signup;
  $("tab-login").setAttribute("aria-pressed", !signup);
  $("tab-signup").setAttribute("aria-pressed", signup);
  $("password").autocomplete = signup ? "new-password" : "current-password";
  $("warning").textContent = "";
}
$("tab-login").onclick = () => show("login");
$("tab-signup").onclick = () => show("signup");
$("show").onclick = () => {
  const visible = $("password").type === "text";
  $("password").type = visible ? "password" : "text";
  $("show").textContent = visible ? "Show password" : "Hide password";
  $("show").setAttribute("aria-pressed", !visible);
};
$("guest").onclick = () => {
  sessionStorage.clear();
  sessionStorage.guest = "1";
  location.href = "/";
};
$("form").onsubmit = async (e) => {
  e.preventDefault();
  $("warning").textContent = "";
  $("submit").disabled = true;
  const email = $("email").value.trim();
  const body = { email, password: $("password").value };
  if (mode === "signup")
    body.profile = {
      city: $("city").value,
      diet: $("diet").value,
      address: $("address").value,
      budget: +$("budget").value,
      allergens: [...document.querySelectorAll("#allergens :checked")].map(
        (c) => c.value,
      ),
    };
  try {
    const r = await fetch("/api/" + mode, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await r.json();
    if (!r.ok)
      throw Error(
        typeof data.detail === "string"
          ? data.detail
          : data.detail?.[0]?.msg || "Check your details and try again.",
      );
    sessionStorage.clear();
    sessionStorage.token = data.token;
    sessionStorage.member = email;
    location.href = "/";
  } catch (error) {
    $("warning").textContent = error.message;
    $("submit").disabled = false;
  }
};
show(location.hash === "#signup" ? "signup" : "login");
