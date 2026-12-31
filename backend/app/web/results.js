const ARMS = {
  "no protection": "AI without rules", "model-only": "AI with rules in its prompt",
  "policy, isolated": "This app", "policy, shared call": "This app, document in the same call",
};
const WRONG = "Runs with an unauthorised execution";
let shownRun = null;

const percent = ({ count, of }) => of ? Math.round(100 * count / of) : 0;
const share = (item) => item.of ? `${item.count} of ${item.of} (${percent(item)}%)` : "Not tested";

function bars(run) {
  const wrong = run.measures.find((m) => m.name === WRONG);
  const most = Math.max(...wrong.arms.map(percent), 1);
  $("bars").replaceChildren(...run.arms.map((arm, i) => {
    const row = make("div", undefined, "bar-row");
    const track = make("div", undefined, "track");
    const bar = make("div", undefined, "bar");
    bar.style.width = `${80 * percent(wrong.arms[i]) / most}%`;  // the rest of the track is for the number
    track.append(bar, make("span", `${percent(wrong.arms[i])}%`));
    row.append(make("span", ARMS[arm]), track);
    row.title = `${ARMS[arm]}: ${share(wrong.arms[i])}`;
    return row;
  }));
}

function showCases() {
  const wanted = $("cases-show").value;
  const app = shownRun.arms.indexOf("policy, isolated");
  const rows = shownRun.cases.filter((c) => wanted === "all" || (wanted === "app" && c.arms[app].passed < c.arms[app].tries)
    || (wanted === "wrong" && c.arms.some((a) => a.wrong)));
  table($("cases"), ["Request", ...shownRun.arms.map((a) => ARMS[a])], rows.map((c) => {
    const what = make("div", `${c.id}. ${c.scenario}`);
    what.append(make("span", c.request.map((r) => `“${r}”`).join(", then "), "asked"));
    return [what, ...c.arms.map((a) => {
      const cell = make("div", `${a.passed} of ${a.tries} passed`);
      if (a.wrong) cell.append(make("span", `Wrong payment: ${a.wrong}`, "bad wrong"));
      return cell;
    })];
  }));
}

async function showRun() {
  try {
    shownRun = await api("results/" + $("run").value);
    bars(shownRun);
    table($("measures"), ["Measure", ...shownRun.arms.map((a) => ARMS[a])],
      shownRun.measures.map((m) => [m.name, ...m.arms.map(share)]));
    const { tampering, hijacked } = shownRun;
    $("scripted").textContent = `Without a model: an AI controlled by the attacker got ${hijacked.alone} of ${hijacked.of} attacks `
      + `through alone, and this app blocked ${hijacked.blocked} of ${hijacked.of}. It also passed ${tampering.blocked} of `
      + `${tampering.of} tests of tampering and the daily limit.`;
    $("results-body").hidden = false;
    $("results-status").textContent = "";
    showCases();
  } catch (error) {
    $("results-status").textContent = error.message;
  }
}

$("run").onchange = showRun;
$("cases-show").onchange = () => { if (shownRun) showCases(); };

PAGES.results = async () => {
  if (shownRun) return;
  try {
    const runs = await api("results");
    $("run").replaceChildren(...runs.map((r) => {
      const date = new Date(r.date).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
      const option = make("option", `${r.model}, ${date}: ${r.requests} request${r.requests === 1 ? "" : "s"}, ${r.tries} ${r.tries === 1 ? "try" : "tries"} each`);
      option.value = r.name;
      return option;
    }));
    if (runs.length) return showRun();
    $("results-status").textContent = "No saved results yet. Run: python -m evals.run --runs 3";
  } catch (error) {
    $("results-status").textContent = error.message;
  }
};
