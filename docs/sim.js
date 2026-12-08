/* Log replay for the interactive page: a port of labelbudget/sim.py, the path rule of
   labelbudget/suite.py and labelbudget/hazard.py. Pure functions, no page access.
   tests/test_replay_site.py runs this file under node on the page's scenarios, with labels
   removed one at a time and in pairs, and checks every run against the Python package. */
(function (root) {
  "use strict";
  var INF = Infinity;
  var PASS = "PASS", FAIL = "FAIL", INVALID = "INVALID";
  var HAZARD = "hazard", DROVE_OVER = "drove over the hazard", NO_HAZARD = "no hazard labelled";

  // ---------- tracks ----------

  // Speed along the road by central differences (one-sided at the two ends), as tracks.speeds.
  function speeds(xs, dt) {
    var n = xs.length, out = new Array(n), i;
    if (n < 2) { for (i = 0; i < n; i++) out[i] = 0; return out; }
    out[0] = (xs[1] - xs[0]) / dt;
    for (i = 1; i < n - 1; i++) out[i] = (xs[i + 1] - xs[i - 1]) / (2 * dt);
    out[n - 1] = (xs[n - 1] - xs[n - 2]) / dt;
    return out;
  }

  // Positions are stored in whole centimetres, each one after the first as the step from the one before.
  // k / 100 is the same double Python reads from the log's two-decimal text.
  function decode(cm) {
    var out = new Array(cm.length), total = 0;
    for (var i = 0; i < cm.length; i++) { total += cm[i]; out[i] = total / 100; }
    return out;
  }

  // A stored track is {id, cls, length, width, first, x, y}. `first` is the log frame of its first
  // sample. A track that runs on past the scenario is stored with one sample more at that end, so
  // the speeds inside the scenario are the central differences Python takes on the whole track.
  // `start` and `end` clip the track to the scenario, as Track.clipped does.
  function makeTrack(t, dt, start, end) {
    var xs = decode(t.x), ys = decode(t.y);
    return { id: t.id, cls: t.cls, length: t.length, width: t.width, first: t.first, xs: xs, ys: ys, vs: speeds(xs, dt),
             start: Math.max(start, t.first), end: Math.min(end, t.first + xs.length) };
  }
  function makeScenario(s, dt) {
    var end = s.start + s.frames;
    return { id: s.id, dt: dt, start: s.start, frames: s.frames, ego: makeTrack(s.ego, dt, s.start, end),
             agents: s.agents.map(function (a) { return makeTrack(a, dt, s.start, end); }) };
  }
  function has(t, frame) { return t.start <= frame && frame < t.end; }
  function X(t, frame) { return t.xs[frame - t.first]; }
  function Y(t, frame) { return t.ys[frame - t.first]; }
  function V(t, frame) { return t.vs[frame - t.first]; }

  // ---------- the planner: the Intelligent Driver Model (sim.IDM.accel) ----------

  function accel(p, speed, gap, leadSpeed) {
    var free = 1 - Math.pow(Math.max(0, speed) / p.desired_speed, p.exponent);
    if (gap === null || gap === undefined) return Math.max(-p.max_brake, p.max_accel * free);
    var closing = speed - leadSpeed;
    var wanted = p.min_gap + Math.max(0, speed * p.time_gap + speed * closing / (2 * Math.sqrt(p.max_accel * p.comfort_decel)));
    var ratio = wanted / Math.max(gap, 1e-3);
    return Math.max(-p.max_brake, p.max_accel * (free - ratio * ratio));
  }

  // ---------- the following check (sim.py) ----------

  // The nearest vehicle ahead in the ego's path at `frame`, the gap to it, and any overlap (sim._ahead).
  function ahead(agents, frame, x, y, length, width, margin) {
    var front = x + length / 2, rear = x - length / 2;
    var lead = null, leadGap = INF, touching = null;
    for (var i = 0; i < agents.length; i++) {
      var a = agents[i];
      if (!has(a, frame)) continue;
      var offset = Math.abs(Y(a, frame) - y), reach = (a.width + width) / 2;
      if (offset >= reach + margin) continue;
      var ax = X(a, frame), gap = ax - a.length / 2 - front;
      if (gap >= 0) {
        if (gap < leadGap || (gap === leadGap && lead !== null && a.id < lead.id)) { lead = a; leadGap = gap; }
      } else if (ax + a.length / 2 > rear && offset < reach) {
        if (touching === null || a.id < touching.agent.id) touching = { agent: a, side: ax >= x ? "ahead" : "behind" };
      }
    }
    return { lead: lead, gap: leadGap, touching: touching };
  }
  function contactOf(touching, frame, wasAhead) {
    var kind = touching.side === "behind" ? "rear" : (touching.agent.id === wasAhead ? "front" : "side");
    return { frame: frame, agent: touching.agent.id, kind: kind };
  }

  // Drive the planner through the scenario, seeing only `agents` (sim.simulate).
  function simulate(scenario, planner, check, agents) {
    var ego = scenario.ego, dt = scenario.dt;
    var x = X(ego, scenario.start), v = Math.max(0, V(ego, scenario.start));
    var run = { start: scenario.start, xs: [], vs: [], accels: [], leads: [], gaps: [], ttcs: [], contact: null };
    var wasAhead = null;
    for (var step = 0; step < scenario.frames; step++) {
      var frame = scenario.start + step;
      var a = ahead(agents, frame, x, Y(ego, frame), ego.length, ego.width, check.margin);
      if (a.touching !== null) { run.contact = contactOf(a.touching, frame, wasAhead); break; }
      var acc, ttc;
      if (a.lead === null) { acc = accel(planner, v); ttc = INF; }
      else {
        var leadSpeed = V(a.lead, frame);
        acc = accel(planner, v, a.gap, leadSpeed);
        ttc = v > leadSpeed ? a.gap / (v - leadSpeed) : INF;
      }
      run.xs.push(x); run.vs.push(v); run.accels.push(acc);
      run.leads.push(a.lead ? a.lead.id : null); run.gaps.push(a.gap); run.ttcs.push(ttc);
      wasAhead = a.lead ? a.lead.id : null;
      var next = Math.max(0, v + acc * dt);
      x += (v + next) / 2 * dt;
      v = next;
    }
    return run;
  }

  function minTtc(run) { var m = INF; run.ttcs.forEach(function (t) { if (t < m) m = t; }); return m; }
  // As Run.max_brake: the largest of -a over the run, so it is negative if the planner never brakes.
  function maxBrake(run) {
    if (!run.accels.length) return 0;
    var m = -INF; run.accels.forEach(function (a) { if (-a > m) m = -a; }); return m;
  }
  // Why the run did not pass ("" if it passed): the first that applies, in this order (Run.reason).
  function reason(run, check) {
    if (run.contact !== null && run.contact.kind === "front") return "collision";
    if (minTtc(run) < check.min_ttc) return "time to collision";
    if (maxBrake(run) > check.max_brake) return "hard braking";
    if (run.contact !== null) return run.contact.kind === "side" ? "side contact" : "hit from behind";
    return "";
  }
  function verdict(run, check) {
    var why = reason(run, check);
    return !why ? PASS : (why === "side contact" || why === "hit from behind") ? INVALID : FAIL;
  }
  // {step, lead} of what failed the run, or null if it did not fail (suite.first_violation).
  function firstViolation(run, check) {
    var why = reason(run, check), step;
    if (why === "collision") return { step: run.xs.length, lead: run.contact.agent };
    if (why === "time to collision") {   // the first step under the bar, not the lowest
      for (step = 0; step < run.ttcs.length; step++) if (run.ttcs[step] < check.min_ttc) break;
      return { step: step, lead: run.leads[step] };
    }
    if (why === "hard braking") {
      for (step = 0; step < run.accels.length; step++) if (-run.accels[step] > check.max_brake) break;
      return { step: step, lead: run.leads[step] };
    }
    return null;
  }

  // Hold a finished run up against other labels: the first vehicle in `agents` its ego would have
  // touched, or null (sim.against).
  function against(scenario, run, agents) {
    var ego = scenario.ego, wasAhead = null;
    for (var step = 0; step < run.xs.length; step++) {
      var frame = run.start + step;
      var a = ahead(agents, frame, run.xs[step], Y(ego, frame), ego.length, ego.width, 0);
      if (a.touching !== null) return contactOf(a.touching, frame, wasAhead);
      wasAhead = a.lead ? a.lead.id : null;
    }
    return null;
  }

  // The agents that come into the ego's path at some frame. No other label can change a run (suite.in_path).
  function inPath(scenario, margin) {
    var ego = scenario.ego;
    return scenario.agents.filter(function (a) {
      var best = INF;
      for (var f = a.start; f < a.end; f++) { var d = Math.abs(Y(a, f) - Y(ego, f)); if (d < best) best = d; }
      return best < (a.width + ego.width) / 2 + margin;
    });
  }

  // The following check when the labels in `missing` (an object used as a set of ids) are not there.
  // The pass is hollow if the ego drove into an unlabelled vehicle that was ahead of it in its path.
  // Each unlabelled vehicle is held up on its own, so an earlier touch from the side cannot mask it
  // (Case.subject in suite.py). `hit` is what the run drove through: the first such vehicle, or if
  // there is none, the first unlabelled vehicle the ego touches.
  function follow(scenario, path, planner, check, missing) {
    var seen = path.filter(function (a) { return !missing[a.id]; });
    var gone = path.filter(function (a) { return missing[a.id]; });
    var run = simulate(scenario, planner, check, seen), through = null;
    gone.forEach(function (a) {
      var h = against(scenario, run, [a]);
      if (h !== null && h.kind === "front" && (through === null || h.frame < through.frame)) through = h;
    });
    var hit = through !== null ? through : gone.length ? against(scenario, run, gone) : null;
    return { run: run, verdict: verdict(run, check), reason: reason(run, check), hit: hit, hollow: through !== null };
  }

  // ---------- the hazard check (hazard.py) ----------

  function laneIndex(lanes, y) {
    var best = 0;
    for (var i = 1; i < lanes.length; i++) if (Math.abs(lanes[i] - y) < Math.abs(lanes[best] - y)) best = i;
    return best;
  }
  // Time into a lane change at which the ego is clear of the hazard, Infinity if it never is (hazard.clear_seconds).
  function clearSeconds(config, egoWidth, shift) {
    var need = (egoWidth + config.size) / 2;
    if (need > Math.abs(shift)) return INF;
    return config.change_seconds * Math.acos(1 - 2 * need / Math.abs(shift)) / Math.PI;
  }
  // How far across the ego is `seconds` into a lane change of `shift` metres (hazard.lane_offset).
  function laneOffset(config, shift, seconds) {
    var u = Math.min(1, Math.max(0, seconds / config.change_seconds));
    return shift * (1 - Math.cos(Math.PI * u)) / 2;
  }
  // The vehicles whose boxes reach into the lane centred at `centre` at `step`, placed relative to
  // the ego. Each neighbour is [id, bumper-to-bumper gap, speed], nearest first (hazard.lane_band).
  function laneBand(scenario, agents, step, centre, margin) {
    var ego = scenario.ego, frame = scenario.start + step;
    var front = X(ego, frame) + ego.length / 2, rear = X(ego, frame) - ego.length / 2;
    var alongside = [], aheadOf = [], behind = [];
    agents.forEach(function (a) {
      if (!has(a, frame) || Math.abs(Y(a, frame) - centre) >= (a.width + ego.width) / 2 + margin) return;
      var gapAhead = X(a, frame) - a.length / 2 - front, gapBehind = rear - (X(a, frame) + a.length / 2);
      if (gapAhead >= 0) aheadOf.push([a.id, gapAhead, V(a, frame)]);
      else if (gapBehind >= 0) behind.push([a.id, gapBehind, V(a, frame)]);
      else alongside.push(a.id);
    });
    var byGap = function (p, q) { return p[1] - q[1] || (p[0] < q[0] ? -1 : p[0] > q[0] ? 1 : 0); };
    return { alongside: alongside.sort(), ahead: aheadOf.sort(byGap), behind: behind.sort(byGap) };
  }
  // What the planner reads in a lane when the labels of `missing` are not there (hazard.read_gap).
  function readGap(band, lane, speed, planner, missing) {
    var seen = function (n) { return !missing[n[0]]; };
    var alongside = band.alongside.filter(function (v) { return !missing[v]; });
    var front = band.ahead.filter(seen)[0] || null, back = band.behind.filter(seen)[0] || null;
    var egoAccel = front ? accel(planner, speed, front[1], front[2]) : accel(planner, speed);
    var behindAccel = back ? accel(planner, back[2], back[1], speed) : INF;
    return { lane: lane, alongside: alongside, ahead: front ? front[0] : null, behind: back ? back[0] : null,
             aheadGap: front ? front[1] : null, behindGap: back ? back[1] : null,
             egoAccel: egoAccel, behindAccel: behindAccel,
             braking: alongside.length ? INF : Math.max(0, -egoAccel, -behindAccel) };
  }
  // The labels a reading depends on: take any other label away and it stays the same (Gap.labels).
  function gapLabels(gap) {
    if (gap.alongside.length) return gap.alongside;
    return [gap.ahead, gap.behind].filter(function (v) { return v !== null; });
  }

  // One scenario with a hazard planted in the ego's lane (hazard.HazardCase).
  function hazardCase(scenario, lanes, through, planner, check, config) {
    var ego = scenario.ego, dt = scenario.dt, y0 = Y(ego, scenario.start);
    var lane = laneIndex(lanes, y0);
    if (lane >= through) throw new Error(scenario.id + ": the ego is not in a through lane");
    var hitStep = Math.round(config.seconds_ahead / dt);
    if (!(hitStep > 0 && hitStep < scenario.frames)) throw new Error(scenario.id + ": the hazard must be reached inside the scenario");
    var hitFrame = scenario.start + hitStep;
    // The through lanes on either side, if moving into one takes the ego clear of the hazard at all.
    var targets = [lane - 1, lane + 1].filter(function (i) { return i >= 0 && i < through; })
      .map(function (i) { return { lane: i, centre: lanes[i], shift: lanes[i] - y0 }; })
      .filter(function (t) { return clearSeconds(config, ego.width, t.shift) < INF; });
    var lastStep = {}, bands = {};
    targets.forEach(function (t) { lastStep[t.lane] = hitStep - Math.ceil(clearSeconds(config, ego.width, t.shift) / dt); });
    var nearby = scenario.agents.filter(function (a) {
      for (var f = a.start; f < a.end; f++) {
        for (var k = 0; k < targets.length; k++) {
          if (Math.abs(Y(a, f) - targets[k].centre) < (a.width + ego.width) / 2 + check.margin) return true;
        }
      }
      return false;
    });
    targets.forEach(function (t) {
      for (var step = 0; step <= lastStep[t.lane]; step++) bands[step + "/" + t.lane] = laneBand(scenario, nearby, step, t.centre, check.margin);
    });
    var maxLast = -1;
    targets.forEach(function (t) { maxLast = Math.max(maxLast, lastStep[t.lane]); });

    // The planner's reading of `lane` at `step` when the labels of `missing` are not there.
    function gap(step, laneId, missing) {
      return readGap(bands[step + "/" + laneId], laneId, V(ego, scenario.start + step), planner, missing || {});
    }
    // The planner's decision when the labels of `missing` are not there (HazardCase.decide).
    function decide(missing) {
      missing = missing || {};
      if (missing[HAZARD]) return { verdict: PASS, reason: NO_HAZARD, step: null, lane: null, braking: 0, used: [HAZARD] };
      var used = {}; used[HAZARD] = true;
      for (var step = 0; step <= maxLast; step++) {
        var best = null;
        for (var k = 0; k < targets.length; k++) {
          var t = targets[k];
          if (step > lastStep[t.lane]) continue;
          var g = gap(step, t.lane, missing);
          gapLabels(g).forEach(function (v) { used[v] = true; });
          if (g.braking <= check.max_brake && (best === null || g.braking < best.braking)) best = g;
        }
        if (best !== null) return { verdict: PASS, reason: "", step: step, lane: best.lane, braking: best.braking, used: Object.keys(used).sort() };
      }
      return { verdict: FAIL, reason: DROVE_OVER, step: null, lane: null, braking: 0, used: Object.keys(used).sort() };
    }
    // The lane change the planner chose, read against every label: what was really there.
    function really(outcome) { return outcome.step === null ? null : gap(outcome.step, outcome.lane, {}); }
    // True if a PASS is not real: the hazard had no label, or the gap taken was not acceptable.
    function hollow(outcome) {
      if (outcome.reason === NO_HAZARD) return true;
      var real = really(outcome);
      return real !== null && real.braking > check.max_brake;
    }
    return { scenario: scenario, lane: lane, hitStep: hitStep, hazardX: X(ego, hitFrame) + ego.length / 2 + config.size / 2,
             hazardY: Y(ego, hitFrame), targets: targets, lastStep: lastStep, maxLast: maxLast, nearby: nearby,
             gap: gap, decide: decide, really: really, hollow: hollow };
  }

  var LBSim = {
    PASS: PASS, FAIL: FAIL, INVALID: INVALID, HAZARD: HAZARD, DROVE_OVER: DROVE_OVER, NO_HAZARD: NO_HAZARD,
    speeds: speeds, decode: decode, makeTrack: makeTrack, makeScenario: makeScenario, has: has, X: X, Y: Y, V: V,
    accel: accel, ahead: ahead, simulate: simulate, minTtc: minTtc, maxBrake: maxBrake, reason: reason,
    verdict: verdict, firstViolation: firstViolation, against: against, inPath: inPath, follow: follow,
    laneIndex: laneIndex, clearSeconds: clearSeconds, laneOffset: laneOffset, laneBand: laneBand, readGap: readGap,
    gapLabels: gapLabels, hazardCase: hazardCase
  };
  if (typeof module !== "undefined" && module.exports) module.exports = LBSim;
  else root.LBSim = LBSim;
})(this);
