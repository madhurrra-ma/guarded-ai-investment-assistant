let entries = [];
let items = {};

const OUTCOMES = {
  PENDING: "Waiting for your decision", APPROVED: "Approved, not executed", EXECUTED: "Executed", BLOCKED: "Blocked by your rules",
  REJECTED: "You rejected it", CANCELLED: "You cancelled it", EXPIRED: "Ran out of time", FAILED: "Refused when executing",
};
const when = (utc) => new Date(utc).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const value = (item, amount) => item.price_paise === null ? amount : Math.round(amount * item.price_paise / 1e6);
const change = (paise) => paise === 0 ? "No change" : (paise > 0 ? "+" : "−") + rupees(Math.abs(paise));

// Start and now are rounded first, so the three numbers in a row always add up.
function showChanges(list) {
  const rows = list.map((i) => [i.name, value(i, i.start), value(i, i.now)]);
  const sum = (column) => rows.reduce((total, row) => total + row[column], 0);
  rows.push(["Total", sum(1), sum(2)]);
  table($("changes"), ["", "Start", "Change", "Now"],
    rows.map(([name, start, now]) => [name, rupees(start), change(now - start), rupees(now)]));
}

function moveLine(move) {
  const item = items[move.item];
  const shown = (amount) => item.price_paise === null ? rupees(amount) : `${amount / 1e6} units`;
  return `${item.name}: ${shown(move.before)} before, ${shown(move.after)} after`;
}

function requestCard(entry) {
  const find = (label) => entry.summary.find((r) => r.label === label)?.value;
  const card = make("article", undefined, "request");
  const target = find("To") || find("Into") || find("Asset");
  card.append(make("h3", `${find("Action")} ${find("Amount")}: ${target}`),
    make("p", `${OUTCOMES[entry.status]}, ${when(entry.at)}`, { EXECUTED: "good", BLOCKED: "bad", FAILED: "bad" }[entry.status]));
  card.append(steps(entry.status, entry.approved));
  if (entry.status === "FAILED") card.append(make("p", PROBLEMS[entry.refused] || "Nothing was executed."));
  for (const check of entry.checks) {
    for (const rule of check.rules) if (!rule.passed) card.append(make("p", rule.message));
  }
  for (const move of entry.moves) card.append(make("p", moveLine(move), "move"));

  const more = make("details");
  more.append(make("summary", "All checks"));
  for (const check of entry.checks) {
    const list = make("ul", undefined, "checks");
    list.append(...check.rules.map((rule) => {
      const line = make("li");
      line.append(make("span", rule.passed ? "Yes" : "No", rule.passed ? "good" : "bad"), " " + rule.label);
      return line;
    }));
    more.append(make("strong", check.stage === "PREPARE" ? "Before you were asked" : "Again, just before executing"), list);
  }
  card.append(more);
  return card;
}

function showRequests() {
  const wanted = $("show").value;
  const shown = entries.filter((e) => wanted === "all" || e.status === wanted
    || (wanted === "other" && !["EXECUTED", "BLOCKED"].includes(e.status)));
  $("history-status").textContent = shown.length ? `${shown.length} of ${entries.length} transactions` : "No transactions to show.";
  $("requests").replaceChildren(...shown.map(requestCard));
}

$("show").onchange = showRequests;

PAGES.history = async () => {
  try {
    const history = await api("history");
    entries = history.entries;
    items = Object.fromEntries(history.items.map((i) => [i.id, i]));
    showChanges(history.items);
    showRequests();
  } catch (error) {
    $("history-status").textContent = error.message;
  }
};
