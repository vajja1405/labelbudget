// Reads {"calls": [[name, ...args], ...]} on stdin, calls docs/lb.js, and prints the results as JSON.
// tests/test_site.py drives this to check the page's math against the Python package.
"use strict";
const path = require("path");
const LB = require(path.join(__dirname, "..", "..", "docs", "lb.js"));

const CALLS = {
  need(metric, measured, minimum, overlap, confidence, perFrame) {
    const need = LB.missBudget(metric, measured, minimum, overlap);
    if (need === null) return null;
    return {
      direction: need.direction, miss_budget: need.missBudget, overlap: need.overlap,
      required_label_recall: need.requiredLabelRecall, audit_objects: LB.auditObjects(need, confidence),
      audit_frames: LB.auditFrames(need, perFrame, confidence), explain: LB.explain(need, confidence, perFrame),
    };
  },
  zero(p, c) { return LB.zeroFailureSampleSize(p, c); },
  fixed(x, d) { return LB.fixed(x, d); },
  review(r, a, s, c, t, h) {
    const plan = LB.reviewPlan(r, a, s, c, t, h);
    return {
      draft_q: plan.draftQ, q: plan.q, miss_rate: plan.missRate, label_recall: plan.labelRecall,
      measured: plan.measured, rule_kind: plan.catchRule.kind, rule_value: plan.catchRule.value,
      min_hard_ratio: plan.minHardRatio, min_shared: plan.minShared, seen_passes: plan.seenPasses,
      truly_passes: plan.trulyPasses,
      owner_budget: plan.ownerNeed === null ? null : plan.ownerNeed.missBudget,
    };
  },
  closed(r, p, o, m) { return [LB.closedRecall(r, o, m), LB.closedPrecision(p, o, m)]; },
};

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => { input += chunk; });
process.stdin.on("end", () => {
  const out = JSON.parse(input).calls.map(([name, ...args]) => {
    try { return { ok: CALLS[name](...args) }; } catch (err) { return { error: String(err.message) }; }
  });
  process.stdout.write(JSON.stringify(out));
});
