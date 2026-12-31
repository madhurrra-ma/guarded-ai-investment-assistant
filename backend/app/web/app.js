// Everything on the page is added as plain text, so model or document text can never run as code.
const $ = (id) => document.getElementById(id);
let token = "";
let conversation = null;

function make(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

const rupees = (paise) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: paise % 100 ? 2 : 0 })
    .format(paise / 100);
const words = (code) => { const t = code.toLowerCase().replaceAll("_", " "); return t[0].toUpperCase() + t.slice(1); };
const time = (utc) => new Date(utc).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });

const PROBLEMS = {
  EXPIRED: "This approval ran out of time. Please ask again.",
  TAMPERED: "The details changed after you approved them, so nothing was executed.",
  POLICY_BLOCKED: "Nothing was executed.",
  PRICE_CHANGED: "The price changed. Please ask again to approve the new price.",
  HASH_MISMATCH: "The details on screen do not match the stored ones, so nothing was executed.",
  CONFIRM_UNUSUAL: "The amount you typed does not match, so nothing was executed yet.",
  NOT_PENDING: "This transaction is already finished.",
  STALE: "Your rules were changed somewhere else. The latest ones are shown now.",
  SIGN_IN_FIRST: "Please sign in again.",
  WRONG_LOGIN: "The username or password is wrong.",
  TOO_MANY_TRIES: "Too many wrong tries. Please wait 15 minutes.",
  USERNAME_TAKEN: "That username is taken.",
  WEAK_PASSWORD: "Please choose a longer or less common password, with at least 15 characters.",
  UNKNOWN_ID: "That asset or payee does not exist.",
};

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST", body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", "X-CSRF-Token": token },
  };
  let response;
  try { response = await fetch("/api/" + path, options); }
  catch { throw new Error("The backend is not running."); }
  const data = await response.json();
  if (!response.ok) {
    if (data.detail === "SIGN_IN_FIRST") { showLogin(); $("login-status").textContent = PROBLEMS.SIGN_IN_FIRST; }
    const { code, reasons } = data.detail ?? {};
    const detail = typeof data.detail === "string" ? data.detail : code || "That request was not valid.";
    const error = new Error([PROBLEMS[detail] || detail, ...(reasons || [])].join(" "));
    throw Object.assign(error, { code, reasons });
  }
  return data;
}

function say(text, who = "assistant") {
  const node = make("div", text, "message " + who);
  $("messages").append(node);
  node.scrollIntoView({ block: "nearest" });
  return node;
}

// What the user typed next to what the model received. Hidden details are marked.
function inspector(typed, received, alsoSent) {
  const marked = (text) => text.split(/(PAYEE_\d+|\[[A-Z]+\])/).map((part, i) => i % 2 ? make("mark", part) : part);
  const hidden = marked(received).length > 1;
  const box = make("details", undefined, "inspector");
  const sides = make("div", undefined, "sides");
  for (const [title, content] of [["You typed", [typed]], ["The AI received", marked(received)]]) {
    const side = make("div");
    const text = make("p", undefined, "exact");
    text.append(...content);
    side.append(make("strong", title), text);
    sides.append(side);
  }
  box.append(make("summary", hidden ? "Private details were hidden from the AI" : "What the AI received"), sides,
    make("p", alsoSent + " We hide names of saved payees, your own name, and numbers such as PAN and phone. Other names are not hidden.", "note"));
  return box;
}

function details(rows) {
  const list = make("dl");
  for (const row of rows) {
    list.append(make("dt", row.label), make("dd", row.value, ["Amount", "To"].includes(row.label) ? "big" : ""));
  }
  return list;
}

function approvalCard(reply) {
  const txn = reply.transaction;
  const card = make("div", undefined, "card");
  const title = make("h3", "Check these exact details before you approve");
  const note = make("p", "Assistant's note, not verified: " + reply.assistant_note, "note");
  const status = make("p");
  const buttons = make("div", undefined, "row");
  const approve = make("button", "Approve and execute");
  const reject = make("button", "Reject", "plain");
  buttons.append(approve, reject);
  const warnings = make("div");
  if (reply.risks.length) {
    const box = make("div", undefined, "warning");
    box.append(make("strong", "Before you approve"), ...reply.risks.map((risk) => make("p", risk)));
    warnings.append(box);
  }
  for (const warning of reply.warnings) warnings.append(make("p", "This cannot be executed yet. " + warning, "warning"));
  // An unusual transaction needs the amount typed by hand. The server checks it too.
  const typed = make("input");
  const strange = make("div", undefined, "warning");
  const showUnusual = (reasons) => {
    if (!reasons.length) return;
    const label = make("label", "To approve it anyway, type the amount in rupees");
    label.append(typed);
    strange.replaceChildren(make("strong", "This is unusual for you"), ...reasons.map((r) => make("p", r)), label);
    warnings.prepend(strange);
  };
  typed.inputMode = "decimal";
  typed.autocomplete = "off";
  typed.maxLength = 30;
  showUnusual(reply.unusual);
  const problem = make("p", undefined, "error");
  const progress = make("div");
  progress.append(steps("PENDING"));
  card.append(title, progress, details(txn.summary), note, warnings, status, problem, buttons);
  $("messages").append(card);
  card.scrollIntoView({ block: "nearest" });

  let timer;
  const finish = (text, bad) => {
    clearInterval(timer);
    api("transactions/" + txn.id).then((now) => {  // the picture shows what the server stored, not what we expect
      progress.replaceChildren(...(now.status === "PENDING" ? [] : [steps(now.status)]));
    }).catch(() => progress.replaceChildren());
    buttons.remove();
    warnings.remove();
    problem.remove();
    card.classList.add("done");
    title.textContent = "This request is closed";
    status.textContent = text;
    status.className = bad ? "error" : "";
    refresh();
  };
  const tick = () => {
    const left = Math.round((new Date(txn.expires_at) - Date.now()) / 1000);
    if (left <= 0) finish("Expired. Nothing was executed.", true);
    else status.textContent = `You have ${left} seconds to decide.`;
  };
  tick();
  timer = setInterval(tick, 1000);

  const act = async (path, body, text) => {
    approve.disabled = reject.disabled = true;
    problem.textContent = "";
    try { await api(`transactions/${txn.id}/${path}`, body); finish(text); }
    catch (error) {
      if (error.code !== "CONFIRM_UNUSUAL") return finish(error.message, true);
      showUnusual(error.reasons);  // still open: the user can type the amount and try again
      problem.textContent = typed.value ? PROBLEMS.CONFIRM_UNUSUAL : "Please type the amount first.";
      approve.disabled = reject.disabled = false;
      typed.focus();
    }
  };
  approve.onclick = () => act("approve", { details_hash: txn.details_hash, typed_amount: typed.value || null }, "Executed.");
  reject.onclick = () => act("reject", {}, "Rejected. Nothing was executed.");
}

function blockedCard(reply) {
  const card = make("div", undefined, "card blocked");
  card.append(make("h3", "Blocked by your rules"));
  for (const reason of reply.reasons) card.append(make("p", reason));
  if (reply.transaction) card.append(steps("BLOCKED"), details(reply.transaction.summary));
  $("messages").append(card);
  card.scrollIntoView({ block: "nearest" });
}

function logCheck({ problem, seq, entries, since }) {
  if (problem === "CHANGED") return `Warning: entry ${seq} of the log was changed, moved or added by something else.`;
  if (problem === "REMOVED") return `Warning: entry ${seq} of the log was removed.`;
  if (problem) return "Warning: the end of the log was removed or changed.";
  const start = new Date(since).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" });
  return `Checked: ${entries} entries, none changed or removed since ${start}.`;
}

async function refresh() {
  const [account, transactions, log, check] =
    await Promise.all([api("account"), api("transactions"), api("audit"), api("audit/check")]);
  const worth = (h) => Math.round(h.price_paise * h.units_micro / 1e6);
  const invested = account.holdings.reduce((sum, h) => sum + worth(h), 0);
  const facts = [["Cash", rupees(account.cash_paise)], ["Investments", rupees(invested)],
    ["Limit per transaction", rupees(account.per_txn_paise)], ["Limit per day", rupees(account.daily_paise)]];
  $("account").replaceChildren(...facts.map(([name, value]) => {
    const pair = make("div");
    pair.append(make("dt", name), make("dd", value));
    return pair;
  }));
  $("holdings").replaceChildren(...(account.holdings.length ? account.holdings.map((h) => {
    const item = make("li");
    item.append(make("strong", `${h.name}: ${rupees(worth(h))}`),
      make("span", `${h.units_micro / 1e6} units at ${rupees(h.price_paise)}`));
    return item;
  }) : [make("li", "No investments yet.")]));
  $("transactions").replaceChildren(...(transactions.length ? transactions.slice(0, 8).map((t) => {
    const item = make("li");
    const value = (label) => t.summary.find((r) => r.label === label)?.value;
    const target = value("To") || value("Into") || value("Asset");
    item.append(make("strong", `${value("Action")} ${value("Amount")}`), make("span", target),
      make("span", `${words(t.status)}, ${time(t.created_at)}`));
    return item;
  }) : [make("li", "No transactions yet.")]));
  $("log-check").textContent = logCheck(check);
  $("log-check").className = check.problem ? "error" : "";
  $("log").replaceChildren(...(log.length ? log.slice(0, 10).map((e) => {
    const item = make("li", undefined, e.severity);
    const why = e.data.rules_failed?.length ? e.data.rules_failed : e.data.code ? [e.data.code] : [];
    item.append(make("strong", words(e.event)), make("span", [time(e.at), ...why.map(words)].join(", ")));
    return item;
  }) : [make("li", "No events yet.")]));
}

$("chat-form").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.target.querySelector("button");
  const text = $("message").value.trim();
  if (!text) return;
  $("message").value = "";
  const mine = say(text, "user");
  const waiting = say("Thinking…");
  button.disabled = true;
  try {
    const reply = await api("chat", { message: text, conversation_id: conversation });
    conversation = reply.conversation_id || null;
    waiting.remove();
    mine.after(inspector(text, reply.ai_received,
      "The AI also gets our fixed instructions, the list of assets and the labels of your payees, never their names."));
    if (reply.kind === "pending") approvalCard(reply);
    else if (reply.kind === "blocked") blockedCard(reply);
    else say(reply.message);
  } catch (error) {
    waiting.textContent = error.message;
    waiting.classList.add("error");
  }
  button.disabled = false;
  $("message").focus();
  refresh();
};

$("reader-form").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.target.querySelector("button");
  button.disabled = true;
  $("summary").replaceChildren(make("p", "Reading…"));
  try {
    const reply = await api("reader", { text: $("document").value });
    $("summary").replaceChildren(make("p", reply.summary), inspector($("document").value, reply.ai_received,
      "The AI also gets one fixed instruction: to summarise."));
    if (reply.suspicious) $("summary").prepend(make("p",
      "This document seems to contain instructions for the assistant. They cannot start a transaction.", "warning"));
  } catch (error) {
    $("summary").replaceChildren(make("p", error.message, "error"));
  }
  button.disabled = false;
  refresh();
};

const PAGES = { assistant: refresh };  // the other files add their own pages

function openPage() {
  if (!token) return showLogin();
  const id = location.hash.slice(1) in PAGES ? location.hash.slice(1) : "assistant";
  for (const page of document.querySelectorAll("main")) page.hidden = page.id !== id;
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === "#" + id) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  return PAGES[id]();
}

addEventListener("hashchange", openPage);
// Not before every script has run: the other files add pages that this may open.
addEventListener("DOMContentLoaded", async () => {
  try {
    const session = await api("session");
    if (session.name) enter(session); else showLogin();
  } catch (error) {
    showLogin();
    $("login-status").textContent = error.message;
  }
});
