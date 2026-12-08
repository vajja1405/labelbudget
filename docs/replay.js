/* The real-traffic section of the page. Suite-wide numbers come from replay-data.js, which the
   Python package builds. The viewer re-runs both checks in the browser with sim.js, a port of the
   package's simulator that the test suite checks against Python on these same scenarios. */
(function () {
  "use strict";
  var R = window.LB_REPLAY, S = window.LBSim, U = window.LBUI;
  if (!R || !S || !U) return;
  var $ = U.$, el = U.el, scale = U.scale, esc = U.esc, comma = U.comma, newSvg = U.newSvg, svgPoint = U.svgPoint,
      showTip = U.showTip, hideTip = U.hideTip, axes = U.axes;
  var REP = R.report, P = R.planner, C = R.check, HZ = R.hazard, DT = R.dt, LANES = R.lanes;
  var KEPT = R.hazard_label_kept;   // the hazard check's hidden shares with the hazard's own label never missing
  var F = REP.following, H = REP.hazard, SCN = REP.scenarios, SRC = REP.log.source, RATES = REP.settings.rates;
  var FOLLOWING = "following";
  var BLUE = "var(--s1)", ORANGE = "var(--s2)", AQUA = "var(--s3)";
  var CREATED = "var(--text-3)";   // failures that are not real: a neutral, not a third hue
  var TTC_CAP = 10;   // the time-to-collision chart stops here; "not closing" is drawn at the top

  // ---------- small helpers ----------
  function f1(x) { return x.toFixed(1); }
  function f2(x) { return x.toFixed(2); }
  function pct(x, d) { return (100 * x).toFixed(d === undefined ? 1 : d) + "%"; }
  function rateLabel(r) { var v = 100 * r; return (v < 1 ? v.toFixed(1) : String(Math.round(v))) + "%"; }
  function secs(step) { return (step * DT).toFixed(1) + " s"; }
  function cap(s) { return s.charAt(0).toUpperCase() + s.slice(1); }
  function lerp(a, b, f) { return a + (b - a) * f; }
  function joined(items, last) {
    return items.length < 2 ? items.join("") : items.slice(0, -1).join(", ") + " " + last + " " + items[items.length - 1];
  }
  function only(id) { var m = {}; m[id] = true; return m; }
  function halo(color) { return "paint-order:stroke;stroke:" + color + ";stroke-width:3px;stroke-linejoin:round;"; }
  // SVG text with inline style: the page's stylesheet sets fill and size for chart text, and inline style wins over it.
  function label(parent, x, y, s, style, attrs) {
    var t = el("text", Object.assign({ x: x, y: y, style: style || "" }, attrs || {}), parent);
    t.textContent = s;
    return t;
  }
  function show(node, on) { node.style.display = on ? "" : "none"; }
  function statusHtml(kind, text) {
    return '<span class="status ' + kind + '"><span class="ico" aria-hidden="true">' + (kind === "ok" ? "✓" : kind === "bad" ? "✗" : "!") +
      "</span>" + esc(text) + "</span>";
  }
  function row(k, v) { return '<div class="r"><span>' + esc(k) + '</span><b class="num">' + esc(v) + "</b></div>"; }
  function swatch(color) { return '<span class="swatch" style="background:' + color + '"></span>'; }
  function radios(box, name, options, value, onChange) {
    box.innerHTML = options.map(function (o, k) {
      var id = name + "-" + k;
      return '<input type="radio" name="' + name + '" id="' + id + '" value="' + esc(o.value) + '"' + (o.value === value ? " checked" : "") +
        '><label for="' + id + '">' + esc(o.text) + "</label>";
    }).join("");
    Array.prototype.forEach.call(box.querySelectorAll("input"), function (input) {
      input.addEventListener("change", function () { if (input.checked) onChange(input.value); });
    });
  }
  function niceTicks(v) {
    var k = Math.pow(10, Math.floor(Math.log10(v))), steps = [0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5, 10], step = 10 * k, out = [];
    for (var s = 0; s < steps.length; s++) if (v / (steps[s] * k) <= 4) { step = steps[s] * k; break; }
    var top = Math.ceil(v / step - 1e-9) * step;
    for (var t = 0; t <= top + step / 2; t += step) out.push(Math.round(t * 1e6) / 1e6);
    return out;
  }

  // ---------- the section's words ----------
  var minutes = Math.round(REP.log.seconds / 60);
  $("strip-text").textContent = comma(SCN.used) + " test scenarios cut from " + minutes + " minutes of recorded freeway traffic. In " +
    F.failures_one_label_from_passing + " of one check's " + F.fail + " failures, taking away a single vehicle's label turns the failure into a pass.";
  $("replay-intro").textContent = minutes + " minutes of traffic on " + SRC.location + ", filmed from a tall building: " + comma(REP.log.vehicles) +
    " vehicles, " + REP.log.hz + " positions a second. Every car or truck that keeps its lane for " + REP.settings.scenario_seconds +
    " seconds becomes a test scenario: " + comma(SCN.used) + " of them, holding " + comma(SCN.labels) +
    " vehicle labels. Two checks run on each one, and then labels are taken away. " +
    "A label here is one vehicle in one scenario, so a vehicle near several egos is counted once for each.";
  $("rp-credit").innerHTML = 'Vehicle trajectories: <a href="' + esc(SRC.url) + '">' + esc(SRC.dataset) + "</a>, " + esc(SRC.publisher) +
    ', <a href="' + esc(SRC.licence_url) + '">' + esc(SRC.licence) + "</a>. " + esc(SRC.location) + ", " + esc(SRC.period) +
    ". Changes made: " + esc(SRC.changes) + ".";
  $("rp-how-scenarios").textContent = "Every car or truck that keeps its lane through a " + REP.settings.scenario_seconds +
    " s window is the ego of one scenario, with every vehicle that comes within " + REP.settings.reach_m + " m of it: " + comma(SCN.found) +
    " scenarios. " + SCN.start_breaks_check + " are left out because the planner's first step already breaks the check, and " +
    SCN.replay_artefact + " because the run on complete labels ends in a replay artefact. That leaves " + comma(SCN.used) + ".";
  $("rp-limit-drift").textContent = "Other vehicles do not react to the simulated ego. When the following check fails, the simulated ego is a median of " +
    F.ego_drift_at_failure.median_m + " m from where the recorded driver was (within 5 m in " + F.ego_drift_at_failure.within_5_m + " of " + F.fail +
    " failures). Runs that end in a side or rear contact are set aside as replay artefacts.";

  // =====================================================================================
  // 1. The replay viewer
  // =====================================================================================
  var stored = {}, prepared = {};
  R.scenarios.forEach(function (s) { stored[s.id] = s; });
  var view = { p: null, check: FOLLOWING, missing: {}, cur: null, t: 0, tMax: 99, playing: false, fresh: true };
  var road = null, charts = [], raf = null, lastTs = 0, liveStep = -1;

  function leadIds(run) {
    var seen = {}, out = [];
    run.leads.forEach(function (v) { if (v !== null && !seen[v]) { seen[v] = true; out.push(v); } });
    return out;
  }
  function prepare(id) {
    if (prepared[id]) return prepared[id];
    var sc = S.makeScenario(stored[id], DT), inPath = S.inPath(sc, C.margin);
    var hz = S.hazardCase(sc, LANES, R.through, P, C, HZ);
    var p = { id: id, sc: sc, path: inPath, hz: hz, byId: {}, isPath: {}, isNear: {} };
    sc.agents.forEach(function (a) { p.byId[a.id] = a; });
    inPath.forEach(function (a) { p.isPath[a.id] = true; });
    hz.nearby.forEach(function (a) { p.isNear[a.id] = true; });
    var baseF = S.follow(sc, inPath, P, C, {}), baseH = hz.decide({});
    p.base = { follow: baseF, hazard: baseH };
    // the labels whose removal alone changes the result, worked out the way the Python package does it
    p.decisiveF = baseF.verdict !== S.FAIL ? [] : leadIds(baseF.run).filter(function (v) { return S.follow(sc, inPath, P, C, only(v)).verdict === S.PASS; });
    p.decisiveH = baseH.verdict !== S.FAIL ? [] : baseH.used.filter(function (v) { return v !== S.HAZARD && hz.decide(only(v)).verdict === S.PASS; });
    p.earlyH = baseH.verdict !== S.PASS ? [] : baseH.used.filter(function (v) { return v !== S.HAZARD && hz.hollow(hz.decide(only(v))); });
    return (prepared[id] = p);
  }
  function nameOf(p, id) {
    if (id === S.HAZARD) return "the hazard";
    var a = p.byId[id];
    return (a ? a.cls : "vehicle") + " " + id;
  }
  function sideOf(p, lane) { return lane < p.hz.lane ? "left" : "right"; }
  function colorOf(p, lane) { return lane < p.hz.lane ? BLUE : AQUA; }
  function targetOf(p, lane) { return p.hz.targets.filter(function (t) { return t.lane === lane; })[0]; }
  function removed(vehiclesOnly) {
    return Object.keys(view.missing).filter(function (v) { return !(vehiclesOnly && v === S.HAZARD); }).sort();
  }
  // How the vehicle came to be ahead of the ego (Case.cause in suite.py).
  function cause(p, id) {
    var a = p.byId[id], sc = p.sc;
    if (!a) return "";
    var egoLane = S.laneIndex(LANES, S.Y(sc.ego, sc.start));
    var before = S.laneIndex(LANES, S.Y(a, a.start)), after = S.laneIndex(LANES, S.Y(a, a.end - 1));
    if (before !== egoLane && after === egoLane) return "changes into the ego's lane";
    if (before !== egoLane && after === before) return "edges into the ego's path";
    return "";
  }

  function compute() {
    var p = view.p, f = S.follow(p.sc, p.path, P, C, view.missing), h = p.hz.decide(view.missing);
    var n = f.run.xs.length, last = n - 1;
    // one more position: where the ego is a step after the last recorded one (the frame of a contact, if the run ended in one)
    if (n) {
      var next = Math.max(0, f.run.vs[last] + f.run.accels[last] * DT);
      f.xs = f.run.xs.concat([f.run.xs[last] + (f.run.vs[last] + next) / 2 * DT]);
    } else {
      f.xs = [S.X(p.sc.ego, p.sc.start), S.X(p.sc.ego, p.sc.start)];
    }
    view.cur = { follow: f, hazard: h, real: p.hz.really(h), hollowH: p.hz.hollow(h) };
    view.tMax = view.check === FOLLOWING ? (f.run.contact ? n : Math.max(0, n - 1)) : Math.min(p.sc.frames - 1, p.hz.hitStep + 10);
  }
  // The moment worth looking at first: where the check broke, or where the planner decided.
  function focusStep() {
    var p = view.p, cur = view.cur;
    if (view.check === FOLLOWING) {
      var f = cur.follow, fv = S.firstViolation(f.run, C);
      if (fv) return Math.min(fv.step, view.tMax);
      if (f.run.contact) return view.tMax;
      if (f.hit) return Math.min(f.hit.frame - p.sc.start, view.tMax);
      var b = S.firstViolation(p.base.follow.run, C);
      return b ? Math.min(b.step, view.tMax) : 0;
    }
    if (cur.hazard.reason === S.NO_HAZARD) return p.hz.hitStep;
    return cur.hazard.step !== null ? cur.hazard.step : Math.max(0, p.hz.maxLast);
  }

  // ---------- what happened, in words ----------
  function runText(p, res) {
    var run = res.run, why = res.reason, fv = S.firstViolation(run, C), who, how;
    if (why === "hard braking") {
      who = fv.lead; how = who === null ? "" : cause(p, who);
      return (who === null ? "" : cap(nameOf(p, who)) + " " + (how || "is ahead") + ", " + f1(run.gaps[fv.step]) + " m in front. ") +
        "At " + secs(fv.step) + " the planner brakes harder than the " + C.max_brake + " m/s² bound, and reaches " + f2(S.maxBrake(run)) + " m/s².";
    }
    if (why === "time to collision") {
      who = fv.lead; how = cause(p, who);
      return cap(nameOf(p, who)) + " " + (how || "is ahead") + ". At " + secs(fv.step) + " it is " + f1(run.gaps[fv.step]) +
        " m in front and the time to collision is " + f2(run.ttcs[fv.step]) + " s, under the " + C.min_ttc + " s bar.";
    }
    if (why === "collision") return "At " + secs(run.xs.length) + " the ego runs into " + nameOf(p, run.contact.agent) + ".";
    if (why) {
      return "At " + secs(run.xs.length) + " " + nameOf(p, run.contact.agent) + (why === "side contact" ? " comes into the ego from the side" : " runs into the ego from behind") +
        ". The other vehicles replay a recording and cannot react to where the simulated ego is, so this run is set aside as a replay artefact: neither a pass nor a fail.";
    }
    var low = S.minTtc(run), peak = Math.max(0, S.maxBrake(run));
    return (peak < 0.005 ? "The planner never has to brake" : "The planner never brakes harder than " + f2(peak) + " m/s²") +
      (low <= 3 * TTC_CAP ? ", and the time to collision stays at " + f1(low) + " s or more." : ", and it never closes quickly on a vehicle ahead.");
  }
  function followStory(p) {
    var cur = view.cur.follow, base = p.base.follow, gone = removed(true);
    var rel = gone.filter(function (v) { return p.isPath[v]; }), irr = gone.filter(function (v) { return !p.isPath[v]; });
    var many = rel.length > 1, parts = [];
    if (!rel.length) parts.push(runText(p, cur));
    else {
      parts.push("Without the label" + (many ? "s" : "") + " of " + joined(rel.map(function (v) { return nameOf(p, v); }), "and") +
        ", the planner and the check cannot see " + (many ? "them" : "it") + ". " + runText(p, cur));
      if (cur.verdict === S.PASS) {
        if (cur.hit && cur.hit.kind === "front") {
          parts.push("At " + secs(cur.hit.frame - p.sc.start) + " the ego drives into " + nameOf(p, cur.hit.agent) + ", and nothing reports it. " +
            (base.verdict === S.FAIL ? "The real failure is hidden behind a hollow pass." : "A hollow pass."));
        } else if (cur.hit) {
          parts.push("At " + secs(cur.hit.frame - p.sc.start) + " the unlabelled " + nameOf(p, cur.hit.agent) + " overlaps the ego from " +
            (cur.hit.kind === "side" ? "the side" : "behind") + ", which the check cannot see." + (base.verdict === S.FAIL ? " The real failure is hidden." : ""));
        } else if (base.verdict === S.FAIL) {
          parts.push("The real failure is hidden, and the simulated ego never reaches " + (many ? "them" : "it") + ", so nothing in this run looks wrong.");
        }
      } else if (cur.verdict === S.FAIL) {
        parts.push(base.verdict === S.PASS ? "With every label this scenario passes: the missing label created this failure." : "Still a failure.");
      }
    }
    if (irr.length) {
      parts.push(cap(joined(irr.map(function (v) { return nameOf(p, v); }), "and")) + (irr.length > 1 ? " never come" : " never comes") +
        " into the ego's path, so " + (irr.length > 1 ? "their labels" : "its label") + " cannot change this check.");
    }
    return parts.join(" ");
  }

  // Who sets the braking of a reading, as a clause.
  function brakeWho(p, g) {
    if (!(g.braking > 0)) return "nobody would have to brake";
    if (-g.egoAccel >= -g.behindAccel) return "the ego would brake at " + f2(g.braking) + " m/s²" + (g.ahead === null ? "" : " for " + nameOf(p, g.ahead) + " ahead");
    return nameOf(p, g.behind) + " behind would have to brake at " + f2(g.braking) + " m/s²";
  }
  function blockedWhy(p, g) { return g.alongside.length ? nameOf(p, g.alongside[0]) + " is alongside" : brakeWho(p, g); }
  // The reading with the least braking over every step and lane, or null if a vehicle is alongside throughout.
  function closest(p, missing) {
    var best = null;
    p.hz.targets.forEach(function (t) {
      for (var s = 0; s <= p.hz.lastStep[t.lane]; s++) {
        var g = p.hz.gap(s, t.lane, missing);
        if (isFinite(g.braking) && (best === null || g.braking < best.g.braking)) best = { g: g, step: s };
      }
    });
    return best;
  }
  function decisionText(p, out, missing) {
    var hz = p.hz;
    if (out.reason === S.NO_HAZARD) {
      return "The hazard has no label, so the planner has nothing to avoid and the check has nothing to test. It passes, and the ego drives over the hazard at " +
        secs(hz.hitStep) + ".";
    }
    if (out.verdict === S.PASS) {
      var g = hz.gap(out.step, out.lane, missing), clear = S.clearSeconds(HZ, p.sc.ego.width, targetOf(p, out.lane).shift);
      return (out.step === 0 ? "From the start the " + sideOf(p, out.lane) + " lane is open" : "At " + secs(out.step) + " a gap opens in the " + sideOf(p, out.lane) + " lane") +
        ": nobody alongside, and " + brakeWho(p, g) + ". The planner changes lanes and has moved clear of the hazard " + f1(clear) + " s later.";
    }
    var c = closest(p, missing);
    return "No acceptable gap opens by " + secs(Math.max(0, hz.maxLast)) + ", the last moment a lane change could still clear the hazard. " +
      (c === null ? "A vehicle is alongside in every lane the ego could move to, the whole time. "
        : c.g.braking > P.max_brake - 0.005 ? "Whenever nobody is alongside, someone would have to brake at " + P.max_brake + " m/s², as hard as this planner's model goes. "
        : "The nearest it comes: at " + secs(c.step) + " in the " + sideOf(p, c.g.lane) + " lane, " + brakeWho(p, c.g) + ", over the " + C.max_brake + " m/s² bound. ") +
      "The ego drives over the hazard at " + secs(hz.hitStep) + ".";
  }
  function hazardStory(p) {
    var cur = view.cur.hazard, base = p.base.hazard, m = view.missing, gone = removed(true), parts = [];
    if (m[S.HAZARD]) {
      parts.push(decisionText(p, cur, m));
      parts.push(base.verdict === S.FAIL ? "With every label this scenario fails, so the real failure is hidden behind a hollow pass."
        : "A hollow pass: with every label the planner changes lanes at " + secs(base.step) + ".");
      return parts.join(" ");
    }
    var rel = gone.filter(function (v) { return p.isNear[v]; }), irr = gone.filter(function (v) { return !p.isNear[v]; });
    var said = decisionText(p, cur, m);
    parts.push(rel.length ? "Without the label" + (rel.length > 1 ? "s" : "") + " of " + joined(rel.map(function (v) { return nameOf(p, v); }), "and") + ", " +
      said.charAt(0).toLowerCase() + said.slice(1) : said);
    if (cur.verdict === S.PASS && rel.length) {
      if (view.cur.hollowH) {
        parts.push("Really, " + blockedWhy(p, view.cur.real) + ". " +
          (base.verdict === S.FAIL ? "The real failure is hidden behind a hollow pass." : "A hollow pass: with every label the planner " +
            (base.lane !== cur.lane ? "takes the " + sideOf(p, base.lane) + " lane at " : "waits until ") + secs(base.step) + "."));
      } else if (base.verdict === S.PASS && (base.step !== cur.step || base.lane !== cur.lane)) {
        parts.push("With every label the planner takes the " + sideOf(p, base.lane) + " lane at " + secs(base.step) + ".");
      } else if (base.verdict === S.PASS) {
        parts.push("The same decision as with every label.");
      }
    } else if (cur.verdict === S.FAIL && rel.length) {
      parts.push(base.verdict === S.PASS ? "With every label the planner changes lanes at " + secs(base.step) +
        ": the missing label created this failure. With the nearest vehicle gone, the planner reads the next one." : "Still a failure.");
    }
    if (irr.length) {
      parts.push(cap(joined(irr.map(function (v) { return nameOf(p, v); }), "and")) + (irr.length > 1 ? " never reach" : " never reaches") +
        " into a lane the ego could move to, so " + (irr.length > 1 ? "their labels" : "its label") + " cannot change this check.");
    }
    return parts.join(" ");
  }
  function hintText(p) {
    var isF = view.check === FOLLOWING;
    if (removed(isF).length) return "Put the label back to compare, or take another one away.";
    function names(ids) {
      var shown = ids.slice(0, 3).map(function (v) { return nameOf(p, v); });
      if (ids.length > 3) shown.push((ids.length - 3) + " more");
      return joined(shown, "or");
    }
    if (isF && p.decisiveF.length) return "This failure is one label away from a pass. Take away the label of " + names(p.decisiveF) + ": click it on the road, or use the buttons under the road.";
    if (!isF && p.decisiveH.length) return "This failure is one label away from a pass. Take away the label of " + names(p.decisiveH) + ": click it on the road, or use the buttons under the road.";
    if (!isF && p.earlyH.length) return "Take away the label of " + names(p.earlyH) + " and the planner goes into a gap that is not there.";
    return "Click any vehicle" + (isF ? "" : ", or the hazard,") + " to take its label away.";
  }

  function renderVerdict() {
    var p = view.p, isF = view.check === FOLLOWING, cur = view.cur;
    var curV = isF ? cur.follow.verdict : cur.hazard.verdict, baseV = isF ? p.base.follow.verdict : p.base.hazard.verdict;
    var gone = removed(isF), hollow = curV === S.PASS && (isF ? cur.follow.hollow : cur.hollowH), status;
    if (!gone.length) status = statusHtml("ok", "Every label is present: the reference verdict");
    else if (curV === S.INVALID) status = statusHtml("warn", "No verdict: a replay artefact");
    else if (curV !== baseV) status = statusHtml("bad", curV === S.PASS ? "Wrong verdict: a real failure is hidden" : "Wrong verdict: the missing label created a failure");
    else if (hollow) status = statusHtml("warn", "Right verdict, but the pass is hollow");
    else status = statusHtml("ok", "Right verdict");
    var baseText = isF ? (baseV === S.PASS ? "PASS" : "FAIL, " + p.base.follow.reason)
      : (baseV === S.PASS ? "PASS, changes lanes at " + secs(p.base.hazard.step) : "FAIL, " + p.base.hazard.reason);
    var req = isF ? "no at-fault collision · time to collision ≥ " + C.min_ttc + " s · braking ≤ " + C.max_brake + " m/s²"
      : "avoid a " + HZ.size + " m hazard " + HZ.seconds_ahead + " s ahead · nobody brakes harder than " + C.max_brake + " m/s²";
    $("rp-verdict").innerHTML =
      '<div class="head"><span class="name">' + (isF ? "Following check" : "Hazard check") + '</span><span class="req">' + esc(req) + "</span></div>" +
      '<div class="line"><span class="chip">' + (curV === S.INVALID ? "NO VERDICT" : curV) + "</span>" +
      (gone.length ? "with " + gone.length + " label" + (gone.length > 1 ? "s" : "") + " removed" : "on complete labels") + "</div>" +
      (gone.length ? '<div class="line">With every label: ' + esc(baseText) + "</div>" : "") + status +
      '<p class="story">' + esc(isF ? followStory(p) : hazardStory(p)) + '</p><p class="hint">' + esc(hintText(p)) + "</p>";
  }

  function renderLabels() {
    var p = view.p, isF = view.check === FOLLOWING, ids = [];
    function add(v) { if (ids.indexOf(v) < 0) ids.push(v); }
    if (isF) {
      leadIds(p.base.follow.run).forEach(add);
      leadIds(view.cur.follow.run).forEach(add);
    } else {
      add(S.HAZARD);
      p.base.hazard.used.forEach(add);
      view.cur.hazard.used.forEach(add);
    }
    removed(isF).forEach(add);
    var any = removed(isF).length > 0, box = $("rp-labels");
    var had = box.contains(document.activeElement) ? document.activeElement.getAttribute("data-id") : null;
    box.setAttribute("aria-label", isF ? "Labels this run depends on" : "Labels this decision depends on");
    // aria-pressed drives the styling; the hidden words say what "pressed" means here
    box.innerHTML = "<span>" + (isF ? "Labels this run depends on:" : "Labels this decision depends on:") + "</span>" + ids.map(function (v) {
      var off = !!view.missing[v];
      return '<button type="button" data-id="' + esc(v) + '" aria-pressed="' + off + '" title="' + (off ? "Put this label back" : "Take this label away") + '">' +
        esc(nameOf(p, v).replace(/^the /, "")) + '<span class="sr">' + (off ? ", label removed" : ", label present") + "</span></button>";
    }).join("") + '<button type="button" class="reset" data-id=""' + (any ? "" : " disabled") + ">Put all labels back</button>";
    // Rebuilding the row drops keyboard focus: put it back on the same label, or on the first label if that button is gone.
    if (had !== null) {
      var same = Array.prototype.filter.call(box.querySelectorAll("button"), function (b) { return b.getAttribute("data-id") === had && !b.disabled; })[0];
      var next = same || box.querySelector("button:not([disabled])");
      if (next) next.focus();
    }
  }
  $("rp-labels").addEventListener("click", function (evt) {
    var b = evt.target.closest ? evt.target.closest("button") : null;
    if (!b || b.disabled) return;
    var id = b.getAttribute("data-id");
    if (id) toggle(id); else { view.missing = {}; refresh(true); }
  });

  function aboutText(p) {
    var ego = p.sc.ego, v = S.V(ego, p.sc.start);
    return "Scenario " + p.sc.id + ". The ego is a " + ego.cls + ", " + f1(ego.length) + " m long, in lane " + (p.hz.lane + 1) + " of " + R.through +
      " counted from the left, starting at " + f1(v) + " m/s (" + Math.round(v * 2.23694) + " mph). " + p.sc.agents.length + " other vehicles come within " +
      REP.settings.reach_m + " m of it in these " + REP.settings.scenario_seconds + " seconds: " + p.path.length + " come into its path and " +
      p.hz.nearby.length + " into a lane it could move to.";
  }
  function glyphs() {
    var p = view.p, isF = view.check === FOLLOWING;
    function sw(inner) { return '<svg width="34" height="20" viewBox="0 0 34 20" aria-hidden="true">' + inner + "</svg>"; }
    function box(attrs) { return '<rect x="7" y="5" width="20" height="10" rx="2" ' + attrs + "/>"; }
    var items = [[sw(box('fill="var(--text)"')), isF ? "The ego, driven by the planner" : "The ego"]];
    if (isF) items.push([sw(box('fill="none" stroke="var(--text-2)" stroke-width="1.2" stroke-dasharray="3 3"')), "Where the recorded driver was"]);
    else items.push([sw('<circle cx="17" cy="10" r="7.5" fill="none" stroke="var(--text)" stroke-width="1.5"/><circle cx="17" cy="10" r="3" fill="var(--text)"/>'), "The planted hazard"]);
    items.push([sw(box('fill="var(--surface)" stroke="var(--text-3)" stroke-width="1.2"')), "A labelled vehicle, faded if it cannot affect this check"]);
    if (isF) items.push([sw(box('fill="var(--surface)" stroke="var(--s1)" stroke-width="2.5"')), "The vehicle the planner is following now"]);
    else {
      p.hz.targets.forEach(function (t) {
        var c = t.lane < p.hz.lane ? "var(--s1)" : "var(--s3)";
        items.push([sw(box('fill="var(--surface)" stroke="' + c + '" stroke-width="2.5"')), "A vehicle the planner is reading in the " + sideOf(p, t.lane) + " lane"]);
      });
      items.push([sw(box('fill="var(--s1)" fill-opacity="0.12" stroke="var(--s1)" stroke-width="1.5" stroke-dasharray="4 3"')), "Where the ego would be after a lane change"]);
    }
    items.push([sw(box('fill="none" stroke="var(--s2)" stroke-width="2" stroke-dasharray="4 3"')), "No label: the planner and the check cannot see it"]);
    $("rp-glyphs").innerHTML = items.map(function (g) { return "<div>" + g[0] + "<span>" + g[1] + "</span></div>"; }).join("");
  }

  // ---------- the road ----------
  // Where a track is at a time between two steps, or null if it is not in the scenario then.
  function posAt(track, t) {
    var sc = view.p.sc, i = Math.floor(t), f = t - i, frame = sc.start + i;
    var a = S.has(track, frame), b = S.has(track, frame + 1);
    if (a && b && f > 0) return { x: lerp(S.X(track, frame), S.X(track, frame + 1), f), y: lerp(S.Y(track, frame), S.Y(track, frame + 1), f) };
    if (a) return { x: S.X(track, frame), y: S.Y(track, frame) };
    if (b && f >= 0.5) return { x: S.X(track, frame + 1), y: S.Y(track, frame + 1) };
    return null;
  }
  function vehicleTip(a) {
    var p = view.p, off = !!view.missing[a.id], matters = view.check === FOLLOWING ? p.isPath[a.id] : p.isNear[a.id];
    var frame = p.sc.start + Math.min(Math.floor(view.t), p.sc.frames - 1);
    return '<div class="t">' + esc(a.cls + " " + a.id) + "</div>" + row("size", f1(a.length) + " × " + f1(a.width) + " m") +
      (S.has(a, frame) ? row("speed", f1(S.V(a, frame)) + " m/s") : "") + row("label", off ? "removed" : "present") +
      '<div class="small">' + (matters ? "" : (view.check === FOLLOWING ? "Never in the ego's path. " : "Never in a lane the ego could move to. ")) +
      (off ? "Click to put its label back." : "Click to take its label away.") + "</div>";
  }

  function buildRoad() {
    var p = view.p, sc = p.sc, ego = sc.ego, box = $("rp-road"), isF = view.check === FOLLOWING;
    var narrow = box.clientWidth < 640;
    var W = narrow ? 480 : 1000, back = narrow ? 12 : 40, fwd = narrow ? 36 : 80, ppm = W / (back + fwd), fs = narrow ? 13 : 11;
    var n = LANES.length, edge0 = LANES[0] - (LANES[1] - LANES[0]) / 2, edge1 = LANES[n - 1] + (LANES[n - 1] - LANES[n - 2]) / 2;
    var top = 40, roadH = (edge1 - edge0) * ppm, HH = Math.round(top + roadH + 32);
    var svg = newSvg(box, W, HH, "Top-down replay of scenario " + sc.id + ": the ego and the vehicles around it on a " + n + "-lane freeway, " +
      (isF ? "following check" : "hazard check"));
    function sy(y) { return top + (y - edge0) * ppm; }
    var clip = el("clipPath", { id: "rp-clip" }, el("defs", {}, svg));
    el("rect", { x: 0, y: 0, width: W, height: HH }, clip);
    el("rect", { x: 0, y: top, width: W, height: roadH, fill: "var(--surface-2)" }, svg);
    var stripes = [];
    for (var k = 0; k < n - 1; k++) {
      var aux = k >= R.through - 1, dash = (aux ? 0.9 : 3) * ppm, space = (aux ? 2.7 : 9) * ppm, yy = sy((LANES[k] + LANES[k + 1]) / 2);
      stripes.push({ period: dash + space, node: el("line", { x1: -dash - space, x2: W + dash + space, y1: yy, y2: yy, stroke: "var(--text-3)", "stroke-width": 1.2,
        "stroke-dasharray": dash.toFixed(1) + " " + space.toFixed(1), opacity: 0.7, "clip-path": "url(#rp-clip)" }, svg) });
    }
    [top, top + roadH].forEach(function (y) { el("line", { x1: 0, x2: W, y1: y, y2: y, stroke: "var(--text-3)", "stroke-width": 1.5 }, svg); });
    if (n > R.through) label(svg, 8, sy(LANES[n - 1]) + 4, "auxiliary lane", "font-size:" + fs + "px;fill:var(--text-3);");
    label(svg, 0, 14, isF ? "The planner drives the ego. Everyone else replays the recording." : "Everyone moves as recorded. The lane change is drawn, not simulated.",
      "font-size:" + fs + "px;fill:var(--text-2);");
    var by = HH - 11, bar = 10 * ppm;
    el("path", { d: "M1," + (by - 4) + "V" + (by + 4) + "M1," + by + "H" + (1 + bar) + "M" + (1 + bar) + "," + (by - 4) + "V" + (by + 4), stroke: "var(--text-2)", "stroke-width": 1.2, fill: "none" }, svg);
    label(svg, bar + 9, by + 4, "10 m", "font-size:" + fs + "px;");
    label(svg, W, by + 4, "direction of travel →", "font-size:" + fs + "px;", { "text-anchor": "end" });

    var under = el("g", { "clip-path": "url(#rp-clip)" }, svg), cars = el("g", { "clip-path": "url(#rp-clip)" }, svg), over = el("g", { "clip-path": "url(#rp-clip)" }, svg);
    var tagStyle = "font-size:" + (fs - 1) + "px;fill:var(--text);" + halo("var(--surface-2)");
    var boldStyle = "font-size:" + fs + "px;font-weight:700;fill:var(--text);" + halo("var(--surface-2)");
    var hzNode = null, slots = [], link = null;
    if (isF) {
      link = { line: el("line", { stroke: BLUE, "stroke-width": 1.5 }, under), text: label(over, 0, 0, "", tagStyle, { "text-anchor": "middle" }) };
    } else {
      slots = p.hz.targets.map(function (t) {
        var color = colorOf(p, t.lane);
        return { t: t, color: color,
          rect: el("rect", { rx: 2, width: ego.length * ppm, height: ego.width * ppm, fill: color, "fill-opacity": 0.12, stroke: color, "stroke-width": 1.5, "stroke-dasharray": "4 3" }, under),
          ahead: el("line", { stroke: color, "stroke-width": 1.5 }, under), behind: el("line", { stroke: color, "stroke-width": 1.5 }, under) };
      });
      hzNode = { g: el("g", { style: "cursor:pointer" }, under), state: null };
      el("circle", { r: 14, fill: "transparent" }, hzNode.g);
      hzNode.ring = el("circle", { r: 9, fill: "none", "stroke-width": 1.5 }, hzNode.g);
      hzNode.dot = el("circle", { r: Math.max(3, HZ.size * ppm / 2) }, hzNode.g);
      hzNode.text = label(over, 0, 0, "", boldStyle, { "text-anchor": "middle" });
      hzNode.far = label(over, W - 6, 0, "", tagStyle, { "text-anchor": "end" });
      hzNode.g.addEventListener("click", function () { toggle(S.HAZARD); });
      hzNode.g.addEventListener("pointermove", function (evt) {
        showTip('<div class="t">The planted hazard</div>' + row("size", HZ.size + " m") + row("label", view.missing[S.HAZARD] ? "removed" : "present") +
          '<div class="small">' + (view.missing[S.HAZARD] ? "Click to put its label back." : "Click to take its label away.") + "</div>", evt);
      });
      hzNode.g.addEventListener("pointerleave", hideTip);
    }
    var nodes = sc.agents.map(function (a) {
      var g = el("g", { style: "cursor:pointer" }, cars), w = a.length * ppm, h = a.width * ppm;
      var rect = el("rect", { x: -w / 2, y: -h / 2, width: w, height: h, rx: Math.min(3, h / 3) }, g);
      var tag = label(over, 0, 0, "", tagStyle);
      show(tag, false);
      g.addEventListener("click", function () { toggle(a.id); });
      g.addEventListener("pointermove", function (evt) { showTip(vehicleTip(a), evt); });
      g.addEventListener("pointerleave", hideTip);
      return { a: a, g: g, rect: rect, tag: tag, key: null, on: null, w: w, h: h };
    });
    var ew = ego.length * ppm, eh = ego.width * ppm, ghost = null;
    if (isF) ghost = el("rect", { x: -ew / 2, y: -eh / 2, width: ew, height: eh, rx: Math.min(3, eh / 3), fill: "none", stroke: "var(--text-2)", "stroke-width": 1.2, "stroke-dasharray": "3 3" }, cars);
    var egoG = el("g", {}, cars);
    el("rect", { x: -ew / 2, y: -eh / 2, width: ew, height: eh, rx: Math.min(3, eh / 3), fill: "var(--text)" }, egoG);
    if (ew >= 26) label(egoG, 0, 3.5, "ego", "font-size:10px;font-weight:700;fill:var(--surface);", { "text-anchor": "middle" });
    var flag = label(over, 0, 0, "", boldStyle, { "text-anchor": "end" });
    road = { narrow: narrow, W: W, back: back, fwd: fwd, ppm: ppm, fs: fs, sy: sy, stripes: stripes, hz: hzNode, slots: slots, link: link, nodes: nodes,
             ego: egoG, ghost: ghost, ew: ew, eh: eh, flag: flag, flagText: null };
  }

  function drawRoad() {
    var r = road, p = view.p, sc = p.sc, ego = sc.ego, isF = view.check === FOLLOWING, m = view.missing, cur = view.cur;
    var t = Math.min(view.t, view.tMax), i = Math.floor(t + 1e-9);
    var logged = posAt(ego, Math.min(t, sc.frames - 1)), cam = logged.x;
    function sx(x) { return (x - cam + r.back) * r.ppm; }
    function place(node, x, y) { node.setAttribute("transform", "translate(" + x.toFixed(1) + "," + y.toFixed(1) + ")"); }
    r.stripes.forEach(function (s) { s.node.setAttribute("stroke-dashoffset", ((cam * r.ppm) % s.period).toFixed(1)); });

    // the ego
    var ex = logged.x, ey = logged.y, out = cur.hazard, flag = "";
    if (isF) {
      var xs = cur.follow.xs, j = Math.max(0, Math.min(i, xs.length - 2));
      ex = lerp(xs[j], xs[j + 1], Math.max(0, Math.min(1, t - j)));
      place(r.ghost, sx(logged.x), r.sy(logged.y));
      show(r.ghost, Math.abs(ex - logged.x) * r.ppm > 1.5);
    } else if (out.step !== null && t > out.step) {
      ey += S.laneOffset(HZ, targetOf(p, out.lane).shift, (t - out.step) * DT);
    }
    place(r.ego, sx(ex), r.sy(ey));

    // what the planner is reading at this step
    var reading = {};
    if (isF) {
      var run = cur.follow.run, lead = i < run.leads.length ? run.leads[i] : null, lp = lead === null ? null : posAt(p.byId[lead], t);
      show(r.link.line, lp !== null); show(r.link.text, lp !== null);
      if (lp !== null) {
        reading[lead] = BLUE;
        var x1 = sx(ex + ego.length / 2), x2 = sx(lp.x - p.byId[lead].length / 2), yy = r.sy(ey);
        r.link.line.setAttribute("x1", x1.toFixed(1)); r.link.line.setAttribute("x2", x2.toFixed(1));
        r.link.line.setAttribute("y1", yy.toFixed(1)); r.link.line.setAttribute("y2", yy.toFixed(1));
        r.link.text.setAttribute("x", Math.min(r.W - 34, Math.max(x1 + 20, (x1 + x2) / 2)).toFixed(1));
        r.link.text.setAttribute("y", (yy + r.eh / 2 + r.fs + 3).toFixed(1));
        r.link.text.textContent = "gap " + f1(run.gaps[i]) + " m";
      }
      if (i < run.accels.length) {
        if (-run.accels[i] > C.max_brake) flag = "braking " + f1(-run.accels[i]) + " m/s²";
        else if (run.ttcs[i] < C.min_ttc) flag = "time to collision " + f1(run.ttcs[i]) + " s";
      }
      if (run.contact && t >= run.xs.length - 0.01) flag = "contact with " + nameOf(p, run.contact.agent);
    }
    r.slots.forEach(function (s) {
      var on = !m[S.HAZARD] && i <= p.hz.lastStep[s.t.lane] && (out.step === null || i <= out.step);
      show(s.rect, on); show(s.ahead, false); show(s.behind, false);
      if (!on) return;
      var g = p.hz.gap(i, s.t.lane, m), cy = r.sy(s.t.centre), front = sx(logged.x + ego.length / 2), rear = sx(logged.x - ego.length / 2);
      s.rect.setAttribute("x", rear.toFixed(1)); s.rect.setAttribute("y", (cy - r.eh / 2).toFixed(1));
      if (g.alongside.length) { g.alongside.forEach(function (v) { reading[v] = s.color; }); return; }
      [[s.ahead, g.ahead, front, -1], [s.behind, g.behind, rear, 1]].forEach(function (q) {
        var pos = q[1] === null ? null : posAt(p.byId[q[1]], t);
        if (pos === null) return;
        reading[q[1]] = s.color;
        show(q[0], true);
        q[0].setAttribute("x1", q[2].toFixed(1)); q[0].setAttribute("x2", sx(pos.x + q[3] * p.byId[q[1]].length / 2).toFixed(1));
        q[0].setAttribute("y1", cy.toFixed(1)); q[0].setAttribute("y2", cy.toFixed(1));
      });
    });

    // the hazard
    if (r.hz) {
      var hx = sx(p.hz.hazardX), hy = r.sy(p.hz.hazardY), off = !!m[S.HAZARD], ahead = p.hz.hazardX - (logged.x + ego.length / 2);
      place(r.hz.g, hx, hy);
      if (r.hz.state !== off) {
        r.hz.state = off;
        r.hz.ring.setAttribute("stroke", off ? ORANGE : "var(--text)"); r.hz.ring.setAttribute("stroke-dasharray", off ? "4 3" : "none");
        r.hz.dot.setAttribute("fill", off ? "none" : "var(--text)"); r.hz.dot.setAttribute("stroke", off ? ORANGE : "none");
        r.hz.text.textContent = off ? "hazard · no label" : "hazard";
      }
      var inView = hx <= r.W - 4;
      show(r.hz.text, inView && hx > -20); show(r.hz.far, !inView);
      r.hz.text.setAttribute("x", Math.max(34, Math.min(r.W - 52, hx)).toFixed(1)); r.hz.text.setAttribute("y", (hy - 15).toFixed(1));
      r.hz.far.setAttribute("y", (hy - r.eh / 2 - 6).toFixed(1));
      r.hz.far.textContent = "hazard " + Math.round(ahead) + " m ahead ▸";
      var over = Math.abs(ex - p.hz.hazardX) <= (ego.length + HZ.size) / 2 && Math.abs(ey - p.hz.hazardY) < (ego.width + HZ.size) / 2;
      if (over) {
        flag = off ? "drives over the hazard: nothing reports it" : "drives over the hazard";
        show(r.hz.text, false);   // the flag names it, in the same place
      } else if (out.step !== null && t > out.step && (t - out.step) * DT < HZ.change_seconds) flag = "changing lanes";
    }

    // everyone else
    r.nodes.forEach(function (nd) {
      var a = nd.a, pos = posAt(a, t), x = pos === null ? 0 : sx(pos.x), on = pos !== null && x > -nd.w && x < r.W + nd.w;
      if (on !== nd.on) { nd.on = on; show(nd.g, on); if (!on) show(nd.tag, false); }
      if (!on) return;
      var y = r.sy(pos.y), gone = !!m[a.id], color = reading[a.id] || "", matters = isF ? p.isPath[a.id] : p.isNear[a.id];
      place(nd.g, x, y);
      var key = (gone ? "x" : "") + color + (matters ? "" : "f") + "|" + (on ? 1 : 0);
      if (key !== nd.key) {
        nd.key = key;
        nd.rect.setAttribute("fill", gone ? "none" : "var(--surface)");
        nd.rect.setAttribute("stroke", gone ? ORANGE : color || "var(--text-3)");
        nd.rect.setAttribute("stroke-width", gone ? 2 : color ? 2.5 : 1.2);
        nd.rect.setAttribute("stroke-dasharray", gone ? "4 3" : "none");
        nd.g.setAttribute("opacity", gone || color || matters ? 1 : 0.5);
        nd.tag.textContent = gone ? a.cls + " " + a.id + " · no label" : color ? a.cls + " " + a.id : "";
        nd.tagged = gone || !!color;
      }
      show(nd.tag, nd.tagged);
      if (nd.tagged) { nd.tag.setAttribute("x", (x - nd.w / 2).toFixed(1)); nd.tag.setAttribute("y", (y - nd.h / 2 - 5).toFixed(1)); }
      if (isF && gone && p.isPath[a.id] && Math.abs(pos.x - ex) < (a.length + ego.length) / 2 && Math.abs(pos.y - ey) < (a.width + ego.width) / 2) {
        flag = "driving through " + a.cls + " " + a.id + ": nothing reports it";
        show(nd.tag, false);   // the flag names it
      }
    });
    if (flag !== r.flagText) { r.flagText = flag; r.flag.textContent = flag; }
    r.flag.setAttribute("x", Math.max(4, sx(ex + ego.length / 2)).toFixed(1));
    r.flag.setAttribute("y", (r.sy(ey) - r.eh / 2 - 7).toFixed(1));
    r.flag.setAttribute("text-anchor", sx(ex + ego.length / 2) < 210 ? "start" : "end");
    if (sx(ex + ego.length / 2) < 210) r.flag.setAttribute("x", Math.max(4, sx(ex - ego.length / 2)).toFixed(1));
  }

  // ---------- the line under the road ----------
  function readingText(p, g, tooLate) {
    if (tooLate) return "too late";
    if (g.alongside.length) return nameOf(p, g.alongside[0]) + " alongside, no gap";
    return (g.ahead === null ? "clear ahead" : nameOf(p, g.ahead) + " " + f1(g.aheadGap) + " m ahead") + ", " +
      (g.behind === null ? "clear behind" : nameOf(p, g.behind) + " " + f1(g.behindGap) + " m behind") + ": would ask " + f2(g.braking) + " m/s²";
  }
  function liveText(i) {
    var p = view.p, sc = p.sc, s = secs(i) + " · ";
    if (view.check === FOLLOWING) {
      var run = view.cur.follow.run;
      if (i >= run.xs.length) return s + "the run ended here";
      var lead = run.leads[i], acc = run.accels[i];
      var doing = acc < 0 ? "braking " + f2(-acc) + " m/s²" : "accelerating " + f2(acc) + " m/s²";
      s += "ego at " + f1(run.vs[i]) + " m/s · ";
      if (lead === null) return s + "nothing ahead in its path · " + doing;
      var closing = run.vs[i] - S.V(p.byId[lead], sc.start + i);
      return s + nameOf(p, lead) + " ahead, gap " + f1(run.gaps[i]) + " m, " +
        (closing > 0.05 ? "closing at " + f1(closing) + " m/s" : closing < -0.05 ? "pulling away at " + f1(-closing) + " m/s" : "at the same speed") +
        " · " + doing + (isFinite(run.ttcs[i]) ? " · time to collision " + f1(run.ttcs[i]) + " s" : "");
    }
    var out = view.cur.hazard, hz = p.hz;
    if (view.missing[S.HAZARD]) return s + "the hazard has no label, so the planner is not looking for a gap";
    if (out.step !== null && i > out.step) {
      return s + ((i - out.step) * DT < HZ.change_seconds ? "moving into the " + sideOf(p, out.lane) + " lane since " + secs(out.step) : "in the " + sideOf(p, out.lane) + " lane") +
        " (drawn, not simulated)";
    }
    return s + hz.targets.map(function (t) {
      var late = i > hz.lastStep[t.lane];
      return sideOf(p, t.lane) + " lane: " + readingText(p, late ? null : hz.gap(i, t.lane, view.missing), late);
    }).join(" · ");
  }

  // ---------- charts over time ----------
  function timeChart(box, o) {
    var W = 520, HH = o.bands ? 206 : 186, m = { l: 40, r: 84, t: o.bands ? 42 : 26, b: 24, w: W, h: HH };
    var svg = newSvg(box, W, HH, o.label);
    var x = scale(0, o.xMax, m.l, W - m.r), y = scale(0, o.yMax, HH - m.b, m.t);
    function sxStep(s) { return x(Math.min(s * DT, o.xMax)); }
    if (o.shade !== undefined && o.shade * DT < o.xMax) {
      el("rect", { x: sxStep(o.shade), y: m.t, width: x(o.xMax) - sxStep(o.shade), height: HH - m.b - m.t, fill: "var(--surface-2)" }, svg);
      if (x(o.xMax) - sxStep(o.shade) > 60) label(svg, (x(o.xMax) + sxStep(o.shade)) / 2, m.t + 15, "too late", "font-size:11px;", { "text-anchor": "middle" });
    }
    axes(svg, x, y, Object.assign({ xTicks: o.xTicks, yTicks: o.yTicks, xFmt: function (v) { return v + " s"; }, yFmt: o.yFmt || String, title: o.title }, m));
    if (o.bound) {
      el("line", { x1: m.l, x2: W - m.r, y1: y(o.bound.value), y2: y(o.bound.value), stroke: "var(--text-2)", "stroke-width": 1.5, "stroke-dasharray": "5 4" }, svg);
      label(svg, W - m.r + 6, y(o.bound.value) + 4, o.bound.text, "font-size:11px;");
    }
    // a strip above the plot for each lane: filled while a vehicle is alongside on these labels,
    // outlined while one is alongside only when every label is there
    (o.bands || []).forEach(function (b, k) {
      var yy = m.t - 9 - 7 * k;
      [[b.steps, true], [b.real || [], false]].forEach(function (kind) {
        var start = null;
        kind[0].concat([false]).forEach(function (flag, s) {
          if (flag && start === null) start = s;
          if (!flag && start !== null) {
            var x0 = sxStep(Math.max(0, start - 0.5)), w = Math.max(2, sxStep(s - 0.5) - x0);
            el("rect", kind[1] ? { x: x0, y: yy, width: w, height: 4, rx: 2, fill: b.color }
              : { x: x0 + 0.5, y: yy + 0.5, width: Math.max(1, w - 1), height: 3, rx: 1.5, fill: "none", stroke: b.color, "stroke-width": 1 }, svg);
            start = null;
          }
        });
      });
    });
    if (o.bands && o.bands.length) label(svg, W - m.r + 6, m.t - 6 - 3.5 * (o.bands.length - 1), "alongside", "font-size:11px;");
    var ends = [];
    o.series.forEach(function (s) {
      var d = "", count = 0, lastPt = null;
      s.values.concat([null]).forEach(function (v, k) {
        if (v === null || v === undefined) { if (count === 1) d += "h0.1"; count = 0; return; }
        var px = sxStep(k), py = y(Math.max(0, Math.min(v, o.yMax)));
        d += (count ? "L" : "M") + px.toFixed(1) + "," + py.toFixed(1);
        count++; lastPt = [px, py];
      });
      el("path", { d: d, fill: "none", stroke: s.color, "stroke-width": s.width || 2, "stroke-dasharray": s.dash, "stroke-linejoin": "round", "stroke-linecap": "round" }, svg);
      if (s.end && lastPt) ends.push({ text: s.end, x: lastPt[0], y: lastPt[1] });
    });
    // keep the labels at the line ends apart from each other, and from the bound's label when they reach the right edge
    ends.sort(function (a, b) { return a.y - b.y; });
    for (var k = 1; k < ends.length; k++) if (ends[k].y - ends[k - 1].y < 13) ends[k].y = ends[k - 1].y + 13;
    // ...but not below the plot, into the tick labels: from the bottom up, hold each label above the floor
    var floorY = HH - m.b - 2;
    for (var q = ends.length - 1; q >= 0; q--) {
      if (ends[q].y > floorY) ends[q].y = floorY;
      if (q < ends.length - 1 && ends[q + 1].y - ends[q].y < 13) ends[q].y = ends[q + 1].y - 13;
    }
    ends.forEach(function (e) {
      var by = o.bound ? y(o.bound.value) : null;
      if (by !== null && e.x > W - m.r - 50 && Math.abs(e.y - by) < 13) e.y = by + (e.y >= by ? 13 : -13);
      label(svg, e.x + 6, e.y + 4, e.text, "font-size:11px;");
    });
    (o.markers || []).forEach(function (mk) {
      var px = sxStep(mk.step), py = y(Math.min(mk.value, o.yMax));
      el("circle", { cx: px, cy: py, r: 5, fill: mk.color, stroke: "var(--surface)", "stroke-width": 2 }, svg);
      label(svg, px + 9, py - 8, mk.text, "font-size:11px;font-weight:700;fill:var(--text);" + halo("var(--surface)"));
    });
    if (o.note) label(svg, (m.l + W - m.r) / 2, (m.t + HH - m.b) / 2, o.note, "font-size:12px;fill:var(--text);" + halo("var(--surface)"), { "text-anchor": "middle" });
    var cursor = el("line", { y1: m.t, y2: HH - m.b, stroke: "var(--text-3)", "stroke-width": 1 }, svg);
    var hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: HH - m.t - m.b, fill: "transparent", style: "cursor:crosshair" }, svg);
    function stepAt(evt) { return Math.max(0, Math.min(o.steps - 1, Math.round(x.inv(svgPoint(svg, evt).x) / DT))); }
    hit.addEventListener("pointermove", function (evt) { showTip(o.tip(stepAt(evt)), evt); });
    hit.addEventListener("pointerleave", hideTip);
    hit.addEventListener("click", function (evt) { stop(); view.t = Math.min(stepAt(evt), view.tMax); view.fresh = false; renderFrame(); });
    return { cursor: function (t) { var cx = sxStep(t); cursor.setAttribute("x1", cx.toFixed(1)); cursor.setAttribute("x2", cx.toFixed(1)); } };
  }

  function followTip(i) {
    var p = view.p, cur = view.cur.follow.run, base = p.base.follow.run, two = removed(true).some(function (v) { return p.isPath[v]; });
    function rows(run) {
      if (i >= run.xs.length) return row("the run", "ended");
      var lead = run.leads[i];
      return row("vehicle ahead", lead === null ? "none" : nameOf(p, lead)) + (lead === null ? "" : row("gap", f1(run.gaps[i]) + " m")) +
        row(run.accels[i] < 0 ? "braking asked" : "accelerating", f2(Math.abs(run.accels[i])) + " m/s²") +
        row("time to collision", isFinite(run.ttcs[i]) ? f1(run.ttcs[i]) + " s" : "not closing");
    }
    return '<div class="t">' + secs(i) + " into the scenario</div>" + (two ? '<div class="small">' + swatch(BLUE) + " on these labels</div>" : "") + rows(cur) +
      (two ? '<div class="small" style="margin-top:6px">' + swatch("var(--text-3)") + " with every label</div>" + rows(base) : "");
  }
  function hazardTip(i) {
    var p = view.p, hz = p.hz, two = !view.missing[S.HAZARD] && removed(true).some(function (v) { return p.isNear[v]; });
    return '<div class="t">' + secs(i) + " into the scenario</div>" + hz.targets.map(function (t) {
      var late = i > hz.lastStep[t.lane];
      return '<div class="small" style="margin-top:4px">' + swatch(colorOf(p, t.lane)) + " " + sideOf(p, t.lane) + " lane</div><div>" +
        esc(readingText(p, late ? null : hz.gap(i, t.lane, view.missing), late)) + "</div>" +
        (two && !late ? '<div class="small">with every label: ' + esc(readingText(p, hz.gap(i, t.lane, {}), false)) + "</div>" : "");
    }).join("");
  }

  function buildCharts() {
    var p = view.p, isF = view.check === FOLLOWING, legend = [];
    charts = [];
    show($("rp-chart2"), isF);
    if (isF) {
      var cur = view.cur.follow.run, base = p.base.follow.run, two = removed(true).some(function (v) { return p.isPath[v]; });
      var xMax = p.sc.frames * DT, ticks = [0, 2, 4, 6, 8, 10].filter(function (v) { return v <= xMax; });
      var brake = function (run) { return run.accels.map(function (a) { return Math.max(0, -a); }); };
      var ttc = function (run) { return run.ttcs.map(function (v) { return Math.min(v, TTC_CAP); }); };
      var both = function (fn) {
        return (two ? [{ color: "var(--text-3)", width: 1.5, values: fn(base), end: "every label" }] : [])
          .concat([{ color: BLUE, width: 2, values: fn(cur), end: two ? "these labels" : null }]);
      };
      charts.push(timeChart($("rp-chart"), { label: "Braking the planner asks for over the scenario, against the bound of " + C.max_brake + " metres per second squared",
        title: "Braking the planner asks for, m/s²", xMax: xMax, xTicks: ticks, yMax: P.max_brake, yTicks: [0, 3, 6, 9], steps: p.sc.frames,
        bound: { value: C.max_brake, text: "bound " + C.max_brake }, series: both(brake), tip: followTip }));
      charts.push(timeChart($("rp-chart2"), { label: "Time to collision over the scenario, against the bar of " + C.min_ttc + " seconds",
        title: "Time to collision, s (lower is worse)", xMax: xMax, xTicks: ticks, yMax: TTC_CAP, yTicks: [0, 5, 10],
        yFmt: function (v) { return v === TTC_CAP ? v + "+" : String(v); }, steps: p.sc.frames,
        bound: { value: C.min_ttc, text: "bar " + C.min_ttc + " s" }, series: both(ttc), tip: followTip }));
      if (two) legend = [swatch(BLUE) + "on these labels", swatch("var(--text-3)") + "with every label"];
      $("rp-chart-caption").textContent = "Step by step, ten times a second. Hover for the values, click to move the replay there.";
    } else {
      var hz = p.hz, m = view.missing, out = view.cur.hazard, noHazard = !!m[S.HAZARD];
      var twoH = !noHazard && removed(true).some(function (v) { return p.isNear[v]; });
      var series = [], bands = [], markers = [];
      hz.targets.forEach(function (t) {
        var color = colorOf(p, t.lane), values = [], real = [], along = [], alongReal = [];
        for (var s = 0; s <= hz.lastStep[t.lane]; s++) {
          var g = hz.gap(s, t.lane, m), full = hz.gap(s, t.lane, {});
          values.push(isFinite(g.braking) ? g.braking : null);
          real.push(isFinite(full.braking) ? full.braking : null);
          along.push(!isFinite(g.braking));
          alongReal.push(!isFinite(full.braking) && isFinite(g.braking));
        }
        if (twoH) series.push({ color: color, width: 1.5, dash: "1 4", values: real });
        series.push({ color: color, width: 2, values: values, end: sideOf(p, t.lane) + " lane" });
        bands.push({ color: color, steps: along, real: twoH ? alongReal : [] });
        legend.push(swatch(color) + sideOf(p, t.lane) + " lane");
      });
      if (twoH) legend.push('<span class="mark dots"></span>with every label');
      if (out.step !== null && !noHazard) markers.push({ step: out.step, value: out.braking, color: colorOf(p, out.lane), text: "changes lanes" });
      charts.push(timeChart($("rp-chart"), { label: "For each lane the ego could move to, the hardest braking a lane change would ask of anyone, over time",
        title: "Hardest braking a lane change would ask, m/s²", xMax: hz.hitStep * DT, xTicks: [0, 1, 2, 3, 4, 5].filter(function (v) { return v <= hz.hitStep * DT; }),
        yMax: P.max_brake, yTicks: [0, 3, 6, 9], steps: hz.hitStep + 1, shade: hz.maxLast + 1, bound: { value: C.max_brake, text: "bound " + C.max_brake },
        series: series, bands: bands, markers: markers, note: noHazard ? "No hazard label: the planner is not looking for a gap" : null, tip: hazardTip }));
      $("rp-chart-caption").textContent = "What the planner reads in each lane it could move to. It takes the first reading at or under the bound. " +
        "A bar above the chart marks the moments a vehicle is alongside, when there is no gap at all" +
        (twoH ? " (an outlined bar: alongside only when every label is there)" : "") + ". Hover for the values, click to move the replay there.";
    }
    $("rp-legend").innerHTML = legend.map(function (s) { return "<span>" + s + "</span>"; }).join("");
  }

  // ---------- putting the viewer together ----------
  function renderFrame() {
    var t = Math.min(view.t, view.tMax), i = Math.floor(t + 1e-9);
    drawRoad();
    charts.forEach(function (c) { c.cursor(t); });
    $("rp-time").value = Math.round(t);
    $("rp-time").setAttribute("aria-valuetext", (t * DT).toFixed(1) + " seconds");   // the value itself is a step number
    $("rp-clock").textContent = (t * DT).toFixed(1) + " s";
    if (i !== liveStep) { liveStep = i; $("rp-live").textContent = liveText(i); }
  }
  function refresh(jump) {
    stop();
    compute();
    if (jump) { view.t = focusStep(); view.fresh = true; }
    view.t = Math.min(view.t, view.tMax);
    $("rp-time").max = view.tMax;
    buildCharts();
    renderVerdict();
    renderLabels();
    liveStep = -1;
    renderFrame();
  }
  function rebuild() {
    $("rp-about").textContent = aboutText(view.p);
    glyphs();
    buildRoad();
    refresh(true);
  }
  function toggle(id) {
    hideTip();
    if (view.missing[id]) delete view.missing[id]; else view.missing[id] = true;
    refresh(true);
  }
  function syncChips() {
    Array.prototype.forEach.call(document.querySelectorAll('input[name="rp-example"]'), function (input) {
      var ex = R.examples[+input.value];
      input.checked = ex.scenario === view.p.id && ex.check === view.check;
    });
    $("rp-check-following").checked = view.check === FOLLOWING;
    $("rp-check-hazard").checked = view.check !== FOLLOWING;
  }
  function setExample(k) {
    var ex = R.examples[k];
    view.p = prepare(ex.scenario); view.check = ex.check; view.missing = {};
    syncChips();
    rebuild();
  }
  function tick(ts) {
    if (!view.playing) return;
    if (lastTs) view.t = Math.min(view.tMax, view.t + Math.min(400, ts - lastTs) / 1000 / DT);
    lastTs = ts;
    renderFrame();
    if (view.t >= view.tMax) { stop(); return; }
    raf = requestAnimationFrame(tick);
  }
  function play() {
    if (view.fresh || view.t >= view.tMax) view.t = 0;
    view.fresh = false; view.playing = true; lastTs = 0;
    $("rp-play").textContent = "❚❚ Pause";
    raf = requestAnimationFrame(tick);
  }
  function stop() {
    view.playing = false;
    if (raf) cancelAnimationFrame(raf);
    raf = null;
    $("rp-play").textContent = "▶ Play";
  }
  radios($("rp-examples"), "rp-example", R.examples.map(function (ex, k) { return { value: String(k), text: ex.title }; }), "0", function (v) { setExample(+v); });
  Array.prototype.forEach.call(document.querySelectorAll('input[name="rp-check"]'), function (input) {
    input.addEventListener("change", function () { if (!input.checked) return; view.check = input.value; syncChips(); rebuild(); });
  });
  $("rp-play").addEventListener("click", function () { if (view.playing) stop(); else play(); });
  $("rp-time").addEventListener("input", function (e) { stop(); view.t = +e.target.value; view.fresh = false; renderFrame(); });

  // =====================================================================================
  // 2. Missing labels over the whole suite
  // =====================================================================================
  var PLACEMENTS = [{ key: "random", name: "At random", short: "random", color: BLUE },
                    { key: "lane_changers", name: "Lane changers first", short: "lane changers", color: ORANGE }];
  var CHECKS = [{ key: "following", name: "Following check", data: F }, { key: "hazard", name: "Hazard check", data: H }];
  function missRows(data, placement) { return data.misses.filter(function (r) { return r.placement === placement; }); }
  function at(data, placement, rate) { return missRows(data, placement).filter(function (r) { return r.rate === rate; })[0]; }
  function n2(x) { return x >= 100 ? comma(Math.round(x)) : x.toFixed(x >= 10 ? 1 : 2); }

  function missChart(box, check) {
    var W = 520, HH = 300, m = { l: 46, r: 92, t: 28, b: 42, w: W, h: HH };
    var svg = newSvg(box, W, HH, check.name + ": share of its real failures hidden, against the share of labels missing, for two ways of placing the misses");
    var lx = scale(Math.log(RATES[0]), Math.log(RATES[RATES.length - 1]), m.l + 14, W - m.r - 6);
    var x = function (r) { return lx(Math.log(r)); }, y = scale(0, 1, HH - m.b, m.t);
    axes(svg, x, y, Object.assign({ xTicks: RATES, yTicks: [0, 0.25, 0.5, 0.75, 1], xFmt: rateLabel, yFmt: function (v) { return Math.round(100 * v) + "%"; },
      xLabel: "labels missing (log scale)", title: check.name + ": real failures hidden (of " + comma(check.data.fail) + ")" }, m));
    var ends = [];
    PLACEMENTS.forEach(function (pl) {
      var pts = missRows(check.data, pl.key).map(function (r) { return [x(r.rate), y(r.hidden_share)]; });
      el("path", { d: U.path(pts), fill: "none", stroke: pl.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, svg);
      pts.forEach(function (q) { el("circle", { cx: q[0], cy: q[1], r: 4, fill: pl.color, stroke: "var(--surface)", "stroke-width": 2 }, svg); });
      ends.push({ text: pl.short, x: pts[pts.length - 1][0], y: pts[pts.length - 1][1] });
    });
    ends.sort(function (a, b) { return a.y - b.y; });
    for (var k = 1; k < ends.length; k++) if (ends[k].y - ends[k - 1].y < 13) ends[k].y = ends[k - 1].y + 13;
    ends.forEach(function (e) { label(svg, e.x + 9, e.y + 4, e.text, "font-size:11px;"); });
    var cursor = el("line", { y1: m.t, y2: HH - m.b, stroke: "var(--text-3)", "stroke-width": 1, opacity: 0 }, svg);
    var hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: HH - m.t - m.b, fill: "transparent", style: "cursor:crosshair" }, svg);
    hit.addEventListener("pointermove", function (evt) {
      var px = svgPoint(svg, evt).x, best = 0;
      RATES.forEach(function (r, k) { if (Math.abs(x(r) - px) < Math.abs(x(RATES[best]) - px)) best = k; });
      cursor.setAttribute("x1", x(RATES[best])); cursor.setAttribute("x2", x(RATES[best])); cursor.setAttribute("opacity", 1);
      showTip('<div class="t">' + rateLabel(RATES[best]) + " of labels missing</div>" + PLACEMENTS.map(function (pl) {
        var r = at(check.data, pl.key, RATES[best]);
        return '<div class="r"><span>' + swatch(pl.color) + pl.name + '</span><b class="num">' + pct(r.hidden_share) + " hidden</b></div>" +
          '<div class="r small"><span>hidden · created · reported</span><span class="num">' + n2(r.hidden) + " · " + n2(r.created) + " · " + n2(r.reported) + "</span></div>" +
          '<div class="r small"><span>hollow passes</span><span class="num">' + n2(r.hollow) + "</span></div>";
      }).join(""), evt);
    });
    hit.addEventListener("pointerleave", function () { hideTip(); cursor.setAttribute("opacity", 0); });
  }

  function reportChart(box, check) {
    var rows = missRows(check.data, "random"), truth = check.data.fail;
    var ticks = niceTicks(Math.max(truth, Math.max.apply(null, rows.map(function (r) { return r.reported; })))), topV = ticks[ticks.length - 1];
    var W = 520, HH = 300, m = { l: 52, r: 92, t: 28, b: 42, w: W, h: HH };
    var svg = newSvg(box, W, HH, check.name + ": failures the suite reports as labels go missing at random, split into real failures still caught and failures the misses created");
    var band = (W - m.l - m.r) / rows.length, bw = Math.min(40, band * 0.62);
    var x = function (k) { return m.l + band * (k + 0.5); }, y = scale(0, topV, HH - m.b, m.t);
    axes(svg, x, y, Object.assign({ xTicks: rows.map(function (r, k) { return k; }), yTicks: ticks, xFmt: function (k) { return rateLabel(rows[k].rate); }, yFmt: comma,
      xLabel: "labels missing, at random", title: check.name + ": failures the suite reports" }, m));
    function bar(x0, yTop, yBottom, fill, round) {
      var h = yBottom - yTop, r = round ? Math.min(4, h / 2, bw / 2) : 0;
      return el("path", { d: "M" + x0 + "," + yBottom + "V" + (yTop + r) + "Q" + x0 + "," + yTop + " " + (x0 + r) + "," + yTop + "H" + (x0 + bw - r) +
        "Q" + (x0 + bw) + "," + yTop + " " + (x0 + bw) + "," + (yTop + r) + "V" + yBottom + "Z", fill: fill }, svg);
    }
    rows.forEach(function (r, k) {
      var x0 = x(k) - bw / 2, y0 = y(0), yc = y(r.caught), made = y(r.caught) - y(r.caught + r.created);
      if (made >= 0.4) {
        made = Math.max(1.5, made);
        bar(x0, yc + 1, y0, BLUE, false);
        bar(x0, yc - 1 - made, yc - 1, CREATED, true);
      } else bar(x0, yc, y0, BLUE, true);
      if (k === rows.length - 1) {
        label(svg, x0 + bw + 6, (yc + y0) / 2 + 4, n2(r.caught) + " real", "font-size:11px;");
        if (made >= 0.4) label(svg, x0 + bw + 6, Math.min(yc - 1 - made / 2 + 4, (yc + y0) / 2 - 10), n2(r.created) + " created", "font-size:11px;");
      }
      var hit = el("rect", { x: x(k) - band / 2, y: m.t, width: band, height: HH - m.t - m.b, fill: "transparent" }, svg);
      hit.addEventListener("pointermove", function (evt) {
        showTip('<div class="t">' + rateLabel(r.rate) + " of labels missing, at random</div>" + row("real failures still reported", n2(r.caught)) +
          row("real failures hidden", n2(r.hidden)) + (r.lost > 0 ? row("real failures set aside as artefacts", n2(r.lost)) : "") +
          row("failures the misses created", n2(r.created)) + row("reported in all", n2(r.reported)) + row("hollow passes", n2(r.hollow)), evt);
      });
      hit.addEventListener("pointerleave", hideTip);
    });
    el("line", { x1: m.l, x2: W - m.r, y1: y(truth), y2: y(truth), stroke: "var(--text-2)", "stroke-width": 1.5, "stroke-dasharray": "5 4", "pointer-events": "none" }, svg);
    label(svg, m.l + 4, y(truth) - 6, comma(truth) + " real failures", "font-size:11px;" + halo("var(--surface)"), { "pointer-events": "none" });
  }

  (function () {
    var five = RATES.indexOf(0.05) >= 0 ? 0.05 : RATES[Math.floor(RATES.length / 2)], ten = RATES.indexOf(0.1) >= 0 ? 0.1 : RATES[RATES.length - 1];
    $("rp-miss-intro").textContent = "Every scenario was run again with a share of its labels taken away (in the hazard check the hazard's own label is one of them): " +
      REP.settings.trials + " seeded trials for each share, and two ways of choosing the labels. “At random” takes any label. “Lane changers first” takes labels of vehicles " +
      "that change lanes before any other, a stress case and not a claim about real errors. A real failure is hidden when its scenario now passes. " +
      "A pass is hollow when the run behind it is not real: in the following check the ego drove through a vehicle nobody labelled; " +
      "in the hazard check it moved into a gap that was not there or drove over a hazard nobody labelled.";
    $("rp-miss-legend").innerHTML = PLACEMENTS.map(function (pl) { return "<span>" + swatch(pl.color) + pl.name + "</span>"; }).join("");
    missChart($("rp-miss-following"), CHECKS[0]);
    missChart($("rp-miss-hazard"), CHECKS[1]);
    var fr = at(F, "random", five), fl = at(F, "lane_changers", five), hr = at(H, "random", five), hl = at(H, "lane_changers", five);
    $("rp-miss-takeaway").textContent = "Which missing labels matter depends on the check. With " + rateLabel(five) + " of labels missing, the following check loses " +
      pct(fr.hidden_share) + " of its real failures when the misses fall at random and " + pct(fl.hidden_share) + " when they fall on vehicles that change lanes. " +
      "The hazard check is the other way round: " + pct(hr.hidden_share) + " at random, " + pct(hl.hidden_share) + " on lane changers." +
      (KEPT && KEPT.rate === five ? " Part of that is the hazard's own label, which can go missing too: with it never missing, the shares are " +
        pct(KEPT.random) + " and " + pct(KEPT.lane_changers) + "." : "");
    $("rp-rep-legend").innerHTML = "<span>" + swatch(BLUE) + "real failures still reported</span>" +
      "<span>" + swatch(CREATED) + 'failures the missing labels created</span><span><span class="dash"></span>the real count</span>';
    reportChart($("rp-rep-following"), CHECKS[0]);
    reportChart($("rp-rep-hazard"), CHECKS[1]);
    var t = at(F, "random", ten), th = at(H, "random", ten);
    // Real failures that are not caught either now pass (hidden) or end as a replay artefact (lost), so real - hidden - lost + created = reported.
    // A hollow pass can be a hidden failure too, but at most t.hidden of them are, so "most" holds when there are more than twice that.
    $("rp-rep-takeaway").textContent = "A steady failure count is not a sign of good labels. With " + rateLabel(ten) + " of labels missing at random, the following check still reports " +
      n2(t.reported) + " failures against " + F.fail + " real ones, but " + n2(t.created) + " of them are failures the missing labels created. Of the real failures, " +
      n2(t.hidden) + " now pass" + (t.lost > 0 ? " and another " + n2(t.lost) + " are set aside as replay artefacts" : "") + ". " +
      "Hollow passes do not show at all: in " + n2(t.hollow) + " passes per run the ego drove through a vehicle nobody labelled." +
      (t.hollow > 2 * t.hidden ? " Most of those scenarios pass on complete labels too: the verdict is right, the run behind it is not." : "") +
      " The hazard check's count just falls, to " + n2(th.reported) + " of " + comma(H.fail) + ".";
    var head = "<tr><th>Check</th><th>Labels taken</th><th>Missing</th><th>Hidden</th><th>Share hidden</th><th>Set aside as artefacts</th><th>Created</th><th>Reported</th><th>Hollow passes</th></tr>";
    var body = CHECKS.map(function (c) {
      return PLACEMENTS.map(function (pl) {
        return missRows(c.data, pl.key).map(function (r) {
          return "<tr><td>" + c.name + " (" + comma(c.data.fail) + " real)</td><td>" + pl.name.toLowerCase() + "</td><td>" + rateLabel(r.rate) + "</td><td>" + r.hidden.toFixed(2) +
            "</td><td>" + pct(r.hidden_share) + "</td><td>" + r.lost.toFixed(2) + "</td><td>" + r.created.toFixed(2) + "</td><td>" + r.reported.toFixed(2) + "</td><td>" + r.hollow.toFixed(2) + "</td></tr>";
        }).join("");
      }).join("");
    }).join("");
    $("rp-miss-table").innerHTML = '<table><caption class="sr">Mean over ' + REP.settings.trials + " seeded trials, for each check, placement and share of missing labels</caption><thead>" +
      head + "</thead><tbody>" + body + "</tbody></table>";
  })();

  // =====================================================================================
  // 3. Where the deciding labels are
  // =====================================================================================
  var REGIONS = [{ value: "ahead", text: "The ego's path ahead" }, { value: "beside", text: "The lanes next to it" }, { value: "either", text: "Both" }];
  var scope = { region: "either", reach: 20, guide: null, geo: null };
  var reaches = [];
  REP.scope.forEach(function (s) { if (reaches.indexOf(s.reach) < 0) reaches.push(s.reach); });
  if (reaches.indexOf(scope.reach) < 0) scope.reach = reaches[0];
  function scopeRow(region, reach) { return REP.scope.filter(function (s) { return s.region === region && s.reach === reach; })[0]; }
  var EGO = { length: 4.6, width: 1.9, lane: 3.6 };   // a typical car and lane, for the guide only

  function buildScope() {
    var box = $("rp-scope"), narrow = box.clientWidth < 640;
    var W = narrow ? 560 : 1000, m = { l: 34, r: 14, t: 18, b: 40 }, xr = 40, yr = 8;
    var ppm = (W - m.l - m.r) / (2 * xr), plotH = 2 * yr * ppm, HH = Math.round(m.t + plotH + m.b);
    var svg = newSvg(box, W, HH, "Where the labels that decide a result sit relative to the ego: " + R.decisive.following.length +
      " for the following check, mostly ahead in its path, and " + comma(R.decisive.hazard.length) + " for the hazard check, in the lanes next to it");
    var x = scale(-xr, xr, m.l, W - m.r), y = scale(-yr, yr, m.t, m.t + plotH);
    el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: plotH, fill: "var(--surface-2)" }, svg);
    var g = el("g", { "class": "axis" }, svg);
    [-1.5, -0.5, 0.5, 1.5].forEach(function (k) { el("line", { x1: m.l, x2: W - m.r, y1: y(k * EGO.lane), y2: y(k * EGO.lane), "class": "gridline", style: "stroke:var(--border)" }, g); });
    [-40, -30, -20, -10, 0, 10, 20, 30, 40].forEach(function (v) {
      el("line", { x1: x(v), x2: x(v), y1: m.t + plotH, y2: m.t + plotH + 4 }, g);
      label(g, x(v), m.t + plotH + 18, v === 0 ? "0" : Math.abs(v) + " m", "", { "text-anchor": "middle" });
    });
    label(g, m.l, HH - 4, "◀ behind the ego", "");
    label(g, W - m.r, HH - 4, "ahead of the ego ▶", "", { "text-anchor": "end" });
    label(g, m.l - 6, y(-EGO.lane) + 4, "left", "", { "text-anchor": "end" });
    label(g, m.l - 6, y(EGO.lane) + 4, "right", "", { "text-anchor": "end" });
    var guide = el("g", {}, svg);
    R.decisive.hazard.forEach(function (d) { el("circle", { cx: x(d[0]).toFixed(1), cy: y(d[1]).toFixed(1), r: narrow ? 1.6 : 2.2, fill: AQUA, "fill-opacity": 0.35 }, svg); });
    el("rect", { x: x(-EGO.length / 2), y: y(-EGO.width / 2), width: EGO.length * ppm, height: EGO.width * ppm, rx: 2, fill: "var(--text)" }, svg);
    R.decisive.following.forEach(function (d) {
      var cx = x(d[0]), cy = y(d[1]), s = narrow ? 4 : 5;
      el("path", { d: "M" + cx + "," + (cy - s) + "L" + (cx + s) + "," + cy + "L" + cx + "," + (cy + s) + "L" + (cx - s) + "," + cy + "Z", fill: "var(--text)", stroke: "var(--surface-2)", "stroke-width": 1.5 }, svg);
    });
    var ring = el("circle", { r: 7, fill: "none", stroke: "var(--text)", "stroke-width": 1.5, opacity: 0, "pointer-events": "none" }, svg);
    var hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: plotH, fill: "transparent" }, svg);
    hit.addEventListener("pointermove", function (evt) {
      var pt = svgPoint(svg, evt), best = null;
      function consider(d, kind, bias) {
        var dx = x(d[0]) - pt.x, dy = y(d[1]) - pt.y, dist = Math.sqrt(dx * dx + dy * dy) - bias;
        if (dist < 9 && (best === null || dist < best.dist)) best = { d: d, kind: kind, dist: dist };
      }
      R.decisive.following.forEach(function (d) { consider(d, "following", 3); });
      R.decisive.hazard.forEach(function (d) { consider(d, "hazard", 0); });
      if (best === null) { hideTip(); ring.setAttribute("opacity", 0); return; }
      var d = best.d;
      ring.setAttribute("cx", x(d[0])); ring.setAttribute("cy", y(d[1])); ring.setAttribute("opacity", 1);
      showTip('<div class="t">Decides a ' + best.kind + " check result</div>" +
        row(d[0] >= 0 ? "ahead of the ego" : "behind the ego", f1(Math.abs(d[0])) + " m") + row(d[1] >= 0 ? "to its right" : "to its left", f2(Math.abs(d[1])) + " m") +
        (best.kind === "hazard" ? row("in the lane the planner read", R.decisive.roles[d[2]]) : "") + '<div class="small">centre to centre, at the moment that mattered</div>', evt);
    });
    hit.addEventListener("pointerleave", function () { hideTip(); ring.setAttribute("opacity", 0); });
    scope.guide = guide; scope.geo = { x: x, y: y, narrow: narrow };
    drawGuide();
  }
  function drawGuide() {
    var g = scope.guide, x = scope.geo.x, y = scope.geo.y, d = scope.reach, half = EGO.length / 2, lane = EGO.lane;
    g.innerHTML = "";
    function region(x0, x1, y0, y1) {
      el("rect", { x: x(Math.max(-40, x0)), y: y(y0), width: x(Math.min(40, x1)) - x(Math.max(-40, x0)), height: y(y1) - y(y0), fill: "var(--band)", stroke: "var(--band-stroke)", "stroke-dasharray": "4 3" }, g);
    }
    if (scope.region !== "beside") region(half, half + d, -lane / 2, lane / 2);
    if (scope.region !== "ahead") { region(-half - d, half + d, -1.5 * lane, -lane / 2); region(-half - d, half + d, lane / 2, 1.5 * lane); }
  }
  function renderScope() {
    var s = scopeRow(scope.region, scope.reach), nf = R.decisive.following.length, nh = R.decisive.hazard.length;
    $("rp-scope-outs").innerHTML =
      '<div class="out"><div class="k">Share of all labels inside</div><div class="v">' + pct(s.share) + '</div><div class="s">' + comma(s.labels) + " of " + comma(SCN.labels) + "</div></div>" +
      '<div class="out"><div class="k">Following check</div><div class="v">' + s.following + " of " + nf + '</div><div class="s">deciding labels inside</div></div>' +
      '<div class="out"><div class="k">Hazard check</div><div class="v">' + comma(s.hazard) + " of " + comma(nh) + '</div><div class="s">deciding labels inside</div></div>';
    drawGuide();
  }
  (function () {
    var nf = R.decisive.following.length, nh = R.decisive.hazard.length, place = H.decisive_by_place;
    $("rp-scope-intro").textContent = "Each mark is one label that decides a result: take that label alone away and a failing scenario passes. " +
      "It is drawn where the vehicle was, relative to the ego, at the moment that mattered: when the following check broke, or when the planner changed lanes without the label. " +
      "Pick a region to see how much of the suite's labels it covers and how many deciding labels it holds. " +
      "As above, a label is one vehicle in one scenario, so a vehicle near several egos is counted once for each.";
    radios($("rp-region"), "rp-region-opt", REGIONS, scope.region, function (v) { scope.region = v; renderScope(); });
    radios($("rp-reach"), "rp-reach-opt", reaches.map(function (d) { return { value: String(d), text: d + " m" }; }), String(scope.reach), function (v) { scope.reach = +v; renderScope(); });
    $("rp-scope-legend").innerHTML =
      '<span><svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M7,1L13,7L7,13L1,7Z" fill="var(--text)"/></svg>decides a following check result (' + nf + " labels)</span>" +
      "<span>" + swatch(AQUA) + "decides a hazard check result (" + comma(nh) + " labels)</span>" +
      '<span><svg width="20" height="12" viewBox="0 0 20 12" aria-hidden="true"><rect x="1" y="1" width="18" height="10" fill="var(--band)" stroke="var(--band-stroke)" stroke-dasharray="4 3"/></svg>the region</span>' +
      '<span><svg width="20" height="12" viewBox="0 0 20 12" aria-hidden="true"><rect x="2" y="2" width="16" height="8" rx="2" fill="var(--text)"/></svg>the ego</span>';
    buildScope();
    renderScope();
    $("rp-scope-caption").textContent = "Offsets are centre to centre. Of the hazard check's deciding labels, " + comma(place.alongside) + " were alongside the ego, " +
      comma(place.behind) + " behind it and " + comma(place.ahead) + " ahead of it in the lane the planner read. The shaded guide is drawn for a typical car and lane. " +
      "The counts above measure bumper to bumper and count a vehicle that is inside the region at any moment of its scenario, so a mark can sit outside the guide and still be counted.";
    var a = scopeRow("ahead", 20) || scopeRow("ahead", reaches[0]), e = scopeRow("either", a.reach), left = (nf - e.following) + (nh - e.hazard);
    $("rp-scope-takeaway").textContent = "A scope drawn for one check misses the other. The ego's path up to " + a.reach + " m ahead is " + pct(a.share) +
      " of the labels and holds " + a.following + " of the " + nf + " labels that decide the following check, but " + a.hazard + " of the " + comma(nh) +
      " that decide the hazard check. Both regions together, at the same reach, are " + pct(e.share) + " of the labels and hold " +
      (left === 0 ? "every deciding label of both checks." : "all but " + left + " of the " + comma(nf + nh) + " deciding labels.");
    var names = { ahead: "in the ego's path, ahead", beside: "in a lane next to the ego's", either: "either" };
    $("rp-scope-table").innerHTML = '<table><caption class="sr">For each region and reach: the labels inside it and the deciding labels of each check it holds</caption><thead>' +
      "<tr><th>Region</th><th>Reach</th><th>Labels inside</th><th>Share of all labels</th><th>Following, of " + nf + "</th><th>Hazard, of " + comma(nh) + "</th></tr></thead><tbody>" +
      REP.scope.map(function (s) {
        return "<tr><td>" + names[s.region] + "</td><td>" + s.reach + " m</td><td>" + comma(s.labels) + "</td><td>" + pct(s.share) + "</td><td>" + s.following + "</td><td>" + comma(s.hazard) + "</td></tr>";
      }).join("") + "</tbody></table>";
  })();

  // ---------- start ----------
  setExample(0);
  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      if (road && ($("rp-road").clientWidth < 640) !== road.narrow) { buildRoad(); liveStep = -1; renderFrame(); }
      if (scope.geo && ($("rp-scope").clientWidth < 640) !== scope.geo.narrow) buildScope();
    }, 150);
  });
})();
