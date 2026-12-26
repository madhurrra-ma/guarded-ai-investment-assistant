let creating = false;

function showLogin() {
  token = "";
  $("account").replaceChildren();
  document.querySelector("nav").hidden = true;
  for (const page of document.querySelectorAll("main")) page.hidden = page.id !== "login";
}

function enter(session) {
  token = session.csrf_token;
  $("who").textContent = "Signed in as " + session.name;
  document.querySelector("nav").hidden = false;
  refresh();
  return openPage();
}

function setMode(create) {
  creating = create;
  $("login-title").textContent = $("login-button").textContent = create ? "Create a user" : "Sign in";
  $("login-switch").textContent = create ? "I already have a user" : "Create a user";
  $("name-field").hidden = $("password-hint").hidden = !create;
  $("name").required = create;
  $("password").minLength = create ? 15 : 0;
  $("password").autocomplete = create ? "new-password" : "current-password";
  $("login-status").textContent = "";
}

$("login-switch").onclick = () => setMode(!creating);
$("login-form").onsubmit = async (event) => {
  event.preventDefault();
  const button = $("login-button");
  button.disabled = true;
  $("login-status").textContent = "";
  const body = { username: $("username").value, password: $("password").value };
  if (creating) body.name = $("name").value.trim();
  try {
    await api(creating ? "sign-up" : "sign-in", body);
    location.reload();  // a fresh page, so nothing of an earlier user stays on the screen
  } catch (error) {
    $("login-status").textContent = error.message;
  }
  button.disabled = false;
};

$("sign-out").onclick = async () => {
  try { await api("sign-out", {}); } finally { location.reload(); }
};
