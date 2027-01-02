import assert from "node:assert/strict";
import test from "node:test";
import { classifyTypecheck } from "./typecheck.mjs";

const BUNDLE_ERR =
  "src/worker.ts(15,24): error TS2307: Cannot find module " +
  "'./data/bundle.json' or its corresponding type declarations.\n";
const TYPE_ERR = "src/app.tsx(1,1): error TS2322: Type 'string' is not assignable.\n";

test("clean tsc passes", () => {
  assert.equal(
    classifyTypecheck({ status: 0, output: "", bundleExists: false }),
    "pass",
  );
});

test("sole bundle TS2307 with bundle absent is data-missing", () => {
  assert.equal(
    classifyTypecheck({ status: 2, output: BUNDLE_ERR, bundleExists: false }),
    "data-missing",
  );
});

test("bundle TS2307 plus a real type error still fails", () => {
  assert.equal(
    classifyTypecheck({
      status: 2,
      output: BUNDLE_ERR + TYPE_ERR,
      bundleExists: false,
    }),
    "fail",
  );
});

test("bundle TS2307 with bundle present still fails", () => {
  assert.equal(
    classifyTypecheck({ status: 2, output: BUNDLE_ERR, bundleExists: true }),
    "fail",
  );
});

test("real type error alone fails", () => {
  assert.equal(
    classifyTypecheck({ status: 2, output: TYPE_ERR, bundleExists: false }),
    "fail",
  );
});
