// Runs docs/sim.js on the scenarios in docs/replay-data.js and prints what it finds as JSON.
// Reads {"sets": {scenario id: [[label ids to remove], ...]}} on stdin.
// tests/test_replay_site.py compares the output with the Python package.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const docs = path.join(__dirname, "..", "..", "docs");
const Sim = require(path.join(docs, "sim.js"));

const sandbox = { window: {} };
vm.runInNewContext(fs.readFileSync(path.join(docs, "replay-data.js"), "utf8"), sandbox);
const D = sandbox.window.LB_REPLAY;

const num = (v) => (v === Infinity ? "inf" : v === -Infinity ? "-inf" : v);
const contact = (c, start) => (c === null ? null : { step: c.frame - start, agent: c.agent, kind: c.kind });

function scenarioResult(stored, sets) {
  const s = Sim.makeScenario(stored, D.dt);
  const pathAgents = Sim.inPath(s, D.check.margin);
  const hz = Sim.hazardCase(s, D.lanes, D.through, D.planner, D.check, D.hazard);
  const sums = { x: 0, y: 0, v: 0, samples: 0 };
  [s.ego].concat(s.agents).forEach((t) => {
    for (let f = t.start; f < t.end; f++) { sums.x += Sim.X(t, f); sums.y += Sim.Y(t, f); sums.v += Sim.V(t, f); sums.samples += 1; }
  });
  const runs = sets.map((ids) => {
    const missing = {};
    ids.forEach((id) => { missing[id] = true; });
    const f = Sim.follow(s, pathAgents, D.planner, D.check, missing);
    const first = Sim.firstViolation(f.run, D.check);
    const outcome = hz.decide(missing), real = hz.really(outcome);
    return {
      follow: {
        verdict: f.verdict, reason: f.reason, leads: f.run.leads, contact: contact(f.run.contact, s.start),
        hit: contact(f.hit, s.start), hollow: f.hollow, first: first === null ? null : [first.step, first.lead],
        xs: f.run.xs, vs: f.run.vs, accels: f.run.accels, gaps: f.run.gaps.map(num), ttcs: f.run.ttcs.map(num),
      },
      hazard: {
        verdict: outcome.verdict, reason: outcome.reason, step: outcome.step, lane: outcome.lane, braking: outcome.braking,
        used: outcome.used, hollow: hz.hollow(outcome), real: real === null ? null : num(real.braking),
      },
    };
  });
  return {
    path: pathAgents.map((a) => a.id), sums,
    hazard: { lane: hz.lane, hit_step: hz.hitStep, x: hz.hazardX, y: hz.hazardY, last_step: hz.lastStep, nearby: hz.nearby.map((a) => a.id) },
    runs,
  };
}

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => { input += chunk; });
process.stdin.on("end", () => {
  const sets = JSON.parse(input).sets, out = {};
  D.scenarios.forEach((stored) => { out[stored.id] = scenarioResult(stored, sets[stored.id] || [[]]); });
  process.stdout.write(JSON.stringify(out));
});
