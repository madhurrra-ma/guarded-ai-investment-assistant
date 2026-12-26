let rules = null;

function checkboxes(target, items, describe) {
  target.replaceChildren(...items.map((item) => {
    const label = make("label");
    const box = make("input");
    box.type = "checkbox";
    box.value = item.id;
    box.checked = item.allowed;
    label.append(box, describe(item));
    return label;
  }));
}

function showExecute({ execute: { state, expires_at } }) {
  $("execute-state").textContent = {
    active: `On until ${time(expires_at)}. After that, nothing can be executed.`,
    expired: "Expired. Nothing can be executed.",
    revoked: "Turned off. Nothing can be executed.",
  }[state];
  $("revoke").disabled = state !== "active";
}

function showSettings(data) {
  rules = data;
  showExecute(data);
  $("per-txn").value = data.per_txn_paise / 100;
  $("daily").value = data.daily_paise / 100;
  checkboxes($("allowed-assets"), data.assets, (a) => a.name);
  checkboxes($("allowed-payees"), data.payees, (p) => `${p.name}, account ending ${p.account_last4}`);
  askToConfirm([]);
}

function askToConfirm(reasons) {
  $("looser").hidden = !reasons.length;
  $("looser").replaceChildren(...(reasons.length ? [make("strong", "This makes your rules looser."),
    ...reasons.map((r) => make("p", r))] : []));
  $("save-rules").textContent = reasons.length ? "Save looser rules" : "Save rules";
}

const loadSettings = async () => showSettings(await api("settings"));
const chosen = (id) => [...$(id).querySelectorAll("input:checked")].map((box) => box.value);

$("rules-form").oninput = () => { askToConfirm([]); $("rules-status").textContent = ""; };
$("rules-form").onsubmit = async (event) => {
  event.preventDefault();
  const status = $("rules-status");
  status.className = "";
  status.textContent = "";
  if (Number($("daily").value) < Number($("per-txn").value)) {
    status.className = "error";
    status.textContent = "The daily limit cannot be lower than the limit per transaction.";
    return;
  }
  try {
    showSettings(await api("settings", {
      per_txn_rupees: Number($("per-txn").value), daily_rupees: Number($("daily").value),
      assets: chosen("allowed-assets"), payees: chosen("allowed-payees"),
      policy_version: rules.policy_version, confirm: !$("looser").hidden,
    }));
    status.textContent = "Saved.";
    refresh();
  } catch (error) {
    if (error.code === "CONFIRM_LOOSER") return askToConfirm(error.reasons);
    if (error.code === "STALE") await loadSettings();
    status.className = "error";
    status.textContent = error.message;
  }
};

for (const action of ["renew", "revoke"]) {
  $(action).onclick = async () => {
    try { showExecute(await api("settings/" + action, {})); refresh(); }
    catch (error) { $("execute-state").textContent = error.message; }
  };
}

PAGES.settings = loadSettings;
