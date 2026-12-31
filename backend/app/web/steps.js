// The way of one transaction, as a row of five steps. It only draws what the server says: it decides nothing.
const STEPS = ["You asked", "AI wrote it down", "Rules checked", "You approved", "Checked again, executed"];
const NOT_REACHED = { 3: "Your approval", 4: "Last check" };
const STOPPED = {  // status: [the step where it stopped, what that step says then]
  BLOCKED: [2, "Rules blocked it"],
  REJECTED: [3, "You rejected it"],
  CANCELLED: [3, "You cancelled it"],
  FAILED: [4, "Refused at the last check"],
};
const WAITING = { PENDING: [3, "Your decision"], APPROVED: [4, "Last check"] };

function steps(status, approved = false) {
  const late = status === "EXPIRED" ? [approved ? 4 : 3, "Ran out of time"] : undefined;
  const stopped = late || STOPPED[status];
  const waiting = WAITING[status];
  const [at, label] = stopped || waiting || [STEPS.length, ""];
  const list = document.createElement("ol");
  list.className = "steps";
  STEPS.forEach((name, i) => {
    const state = i < at ? "done" : i > at ? "later" : stopped ? "stopped" : "now";
    const step = document.createElement("li");
    step.className = state;
    const mark = document.createElement("span");
    mark.className = "mark";
    mark.textContent = { done: "✓", stopped: "✕", now: "●", later: "" }[state];
    mark.setAttribute("role", "img");
    mark.setAttribute("aria-label", { done: "Done:", stopped: "Stopped here:", now: "Now:", later: "Not reached:" }[state]);
    if (state === "now") step.setAttribute("aria-current", "step");
    step.append(mark, i === at ? label : state === "later" ? NOT_REACHED[i] : name);
    list.append(step);
  });
  return list;
}
