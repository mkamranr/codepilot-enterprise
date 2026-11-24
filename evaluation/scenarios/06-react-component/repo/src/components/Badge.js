import { h } from "../h.js";

/** <Badge tone="success">Done</Badge> */
export function Badge({ tone = "neutral", children }) {
  return h("span", { className: `badge badge-${tone}` }, ...children);
}
