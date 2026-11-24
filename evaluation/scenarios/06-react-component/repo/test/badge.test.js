import { test } from "node:test";
import assert from "node:assert/strict";
import { h, renderToString } from "../src/h.js";
import { Badge } from "../src/components/Badge.js";

test("badge renders tone and children", () => {
  assert.equal(renderToString(h(Badge, { tone: "success" }, "Done")), '<span class="badge badge-success">Done</span>');
});
