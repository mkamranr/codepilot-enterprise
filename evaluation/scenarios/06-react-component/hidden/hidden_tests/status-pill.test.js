import { test } from "node:test";
import assert from "node:assert/strict";
import { h, renderToString } from "../src/h.js";
import { StatusPill } from "../src/components/StatusPill.js";

const render = (props) => renderToString(h(StatusPill, props));

for (const [status, label, tone] of [["running", "Running", "info"], ["failed", "Failed", "danger"],
  ["completed", "Completed", "success"], ["awaiting_approval", "Awaiting approval", "warning"]]) {
  test(`maps ${status}`, () => {
    assert.equal(render({ status }), `<span class="pill pill-${tone}" role="status">${label}</span>`);
  });
}

test("unknown status is neutral and escaped", () => {
  assert.equal(render({ status: "<odd>" }), '<span class="pill pill-neutral" role="status">&lt;odd&gt;</span>');
});

test("title attribute", () => {
  assert.match(render({ status: "failed", title: "Exit code 1" }), / title="Exit code 1"/);
  assert.doesNotMatch(render({ status: "failed" }), /title=/);
});
