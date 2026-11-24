import { test } from "node:test";
import assert from "node:assert/strict";
import { h, renderToString } from "../src/h.js";
import { StatusPill } from "../src/components/StatusPill.js";

test("running", () => {
  assert.equal(renderToString(h(StatusPill, { status: "running" })), '<span class="pill pill-info" role="status">Running</span>');
});
