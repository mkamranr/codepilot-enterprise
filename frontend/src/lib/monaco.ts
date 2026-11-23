// Monaco is bundled locally — @monaco-editor/react's default loader fetches from a CDN, which is unavailable in
// air-gapped deployments. Only the base editor worker is needed for diff viewing.
import { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor/esm/vs/editor/editor.api";
import "monaco-editor/esm/vs/basic-languages/monaco.contribution";
import EditorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";

self.MonacoEnvironment = { getWorker: () => new EditorWorker() };
loader.config({ monaco });

const EXT: Record<string, string> = {
  py: "python", ts: "typescript", tsx: "typescript", js: "javascript", jsx: "javascript", mjs: "javascript", json: "json",
  java: "java", cs: "csharp", go: "go", rb: "ruby", rs: "rust", kt: "kotlin", php: "php", sql: "sql", yml: "yaml",
  yaml: "yaml", md: "markdown", html: "html", css: "css", scss: "scss", xml: "xml", sh: "shell", toml: "ini", ini: "ini",
  dockerfile: "dockerfile",
};

export function languageFor(path: string): string {
  const name = path.split("/").pop()?.toLowerCase() ?? "";
  if (name === "dockerfile") return "dockerfile";
  return EXT[name.split(".").pop() ?? ""] ?? "plaintext";
}
