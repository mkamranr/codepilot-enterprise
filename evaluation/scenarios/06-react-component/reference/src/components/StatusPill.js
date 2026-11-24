import { h } from "../h.js";

const STATUSES = {
  running: ["Running", "info"],
  failed: ["Failed", "danger"],
  completed: ["Completed", "success"],
  awaiting_approval: ["Awaiting approval", "warning"],
};

export function StatusPill({ status, title }) {
  const [label, tone] = STATUSES[status] ?? [String(status), "neutral"];
  return h("span", { className: `pill pill-${tone}`, role: "status", title }, label);
}
