// Minimal React-style element factory + server renderer (no dependencies, so the scenario runs offline).
const VOID = new Set(["br", "hr", "img", "input"]);
const escape = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

export function h(type, props, ...children) {
  return { type, props: props ?? {}, children: children.flat() };
}

export function renderToString(node) {
  if (node === null || node === undefined || node === false) return "";
  if (typeof node === "string" || typeof node === "number") return escape(node);
  if (typeof node.type === "function") return renderToString(node.type({ ...node.props, children: node.children }));
  const attrs = Object.entries(node.props)
    .filter(([, v]) => v !== undefined && v !== null && v !== false)
    .map(([k, v]) => ` ${k === "className" ? "class" : k}="${escape(v)}"`).join("");
  if (VOID.has(node.type)) return `<${node.type}${attrs}>`;
  return `<${node.type}${attrs}>${node.children.map(renderToString).join("")}</${node.type}>`;
}
