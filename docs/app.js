/* The interactive page. Simulated numbers come from site-data.js (built by the Python package);
   the calculators use lb.js, a port of the package's math that the test suite checks against Python. */
(function () {
  "use strict";
  var D = window.LB_DATA, LB = window.LB, SVGNS = "http://www.w3.org/2000/svg";
  var RECALL = D.checks[0], PRECISION = D.checks[1];
  var SERIES = [
    { key: 0, name: "At random", short: "random", color: "var(--s1)" },
    { key: 0.5, name: "Half on model misses", short: "half", color: "var(--s3)" },
    { key: 1, name: "All on model misses", short: "all", color: "var(--s2)" }
  ];

  // ---------- helpers ----------
  function $(id) { return document.getElementById(id); }
  function pyKey(x) { return Number.isInteger(x) ? x.toFixed(1) : String(x); }  // Python repr of a float
  // LB.fixed formats like Python, so the page shows the digits the CLI prints
  function f3(x) { return LB.fixed(x, 3); }
  function pc(x, d) { return LB.fixed(100 * x, d === undefined ? 2 : d) + "%"; }
  function comma(n) { return n.toLocaleString("en-US"); }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function el(tag, attrs, parent) {
    var e = document.createElementNS(SVGNS, tag);
    for (var k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function txt(parent, x, y, s, attrs) {
    var t = el("text", Object.assign({ x: x, y: y }, attrs || {}), parent);
    t.textContent = s;
    return t;
  }
  function scale(d0, d1, r0, r1) {
    var f = function (v) { return r0 + (v - d0) / (d1 - d0) * (r1 - r0); };
    f.inv = function (p) { return d0 + (p - r0) / (r1 - r0) * (d1 - d0); };
    return f;
  }
  function newSvg(container, w, h, label) {
    container.innerHTML = "";
    var svg = el("svg", { viewBox: "0 0 " + w + " " + h, role: "img", "aria-label": label }, container);
    return svg;
  }
  function svgPoint(svg, evt) {
    var pt = svg.createSVGPoint();
    pt.x = evt.clientX; pt.y = evt.clientY;
    return pt.matrixTransform(svg.getScreenCTM().inverse());
  }
  var tip = $("tip");
  function showTip(html, evt) {
    tip.innerHTML = html;
    tip.classList.add("on");
    var pad = 14, x = evt.pageX + pad, y = evt.pageY + pad;
    var w = tip.offsetWidth, h = tip.offsetHeight;
    var right = window.scrollX + document.documentElement.clientWidth - 8;
    var bottom = window.scrollY + document.documentElement.clientHeight - 8;
    if (x + w > right) x = evt.pageX - w - pad;
    if (y + h > bottom) y = evt.pageY - h - pad;
    tip.style.left = Math.max(window.scrollX + 4, x) + "px";
    tip.style.top = y + "px";
  }
  function hideTip() { tip.classList.remove("on"); }
  document.addEventListener("keydown", function (evt) { if (evt.key === "Escape") hideTip(); });   // dismiss without moving the pointer
  function verdictOf(value, minimum) { return value >= minimum ? "PASS" : "FAIL"; }
  function statusHtml(ok, label) {
    return '<span class="status ' + (ok ? "ok" : "bad") + '"><span class="ico" aria-hidden="true">' + (ok ? "✓" : "✗") +
      "</span>" + esc(label) + "</span>";
  }
  function axes(svg, x, y, o) {
    var g = el("g", { "class": "axis" }, svg);
    o.yTicks.forEach(function (v) {
      el("line", { x1: o.l, x2: o.w - o.r, y1: y(v), y2: y(v), "class": "gridline" }, g);
      txt(g, o.l - 8, y(v) + 4, o.yFmt(v), { "text-anchor": "end" });
    });
    el("line", { x1: o.l, x2: o.w - o.r, y1: o.h - o.b, y2: o.h - o.b }, g);
    o.xTicks.forEach(function (v) {
      el("line", { x1: x(v), x2: x(v), y1: o.h - o.b, y2: o.h - o.b + 4 }, g);
      txt(g, x(v), o.h - o.b + 18, o.xFmt(v), { "text-anchor": "middle" });
    });
    if (o.xLabel) txt(g, (o.l + o.w - o.r) / 2, o.h - 4, o.xLabel, { "text-anchor": "middle" });
    if (o.title) txt(g, o.l, 16, o.title, { "class": "title" });
    return g;
  }
  function path(points) {
    return points.map(function (p, i) { return (i ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1); }).join("");
  }
  // Shared with replay.js, which draws the real-traffic section.
  window.LBUI = { $: $, pc: pc, comma: comma, esc: esc, el: el, txt: txt, scale: scale, newSvg: newSvg, svgPoint: svgPoint,
                  showTip: showTip, hideTip: hideTip, statusHtml: statusHtml, axes: axes, path: path };

  // ---------- theme ----------
  (function () {
    var root = document.documentElement;
    try { var saved = localStorage.getItem("lb-theme"); if (saved) root.setAttribute("data-theme", saved); } catch (e) { /* storage blocked */ }
    $("theme").addEventListener("click", function () {
      var dark = root.getAttribute("data-theme") ? root.getAttribute("data-theme") === "dark"
        : window.matchMedia("(prefers-color-scheme: dark)").matches;
      var next = dark ? "light" : "dark";
      root.setAttribute("data-theme", next);
      try { localStorage.setItem("lb-theme", next); } catch (e) { /* storage blocked */ }
    });
  })();

  // ---------- hero ----------
  $("banner-text").textContent = D.banner.replace(/^SYNTHETIC DATA:\s*/, "").replace(/^./, function (c) { return c.toUpperCase(); });
  $("tile-flip").textContent = pc(D.flip.closed_form_all_shared);
  $("tile-need").textContent = pc(1 - D.need_example.miss_budget);
  $("tile-audit").textContent = comma(D.need_example.audit_objects);
  $("m-flip").textContent = pc(D.flip.closed_form_all_shared);
  $("version").textContent = "v" + D.version;
  $("demo-intro").textContent = "The check: recall ≥ " + RECALL.min.toFixed(2) + " for cars, trucks and motorcycles in the ego lane at 150–250 m. " +
    "On complete labels the model's recall there is " + f3(RECALL.clean.value) + " (" + comma(RECALL.clean.num) + " of " +
    comma(RECALL.clean.den) + " objects), so the check should fail. Now take labels away.";

  // ---------- 1. the sweep ----------
  var rates = D.sweep.rates, trials = D.sweep.trials;
  var state = { i: rates.indexOf(0.04), o: 1 };
  if (state.i < 0) state.i = 0;
  function cell(check, o, i) {
    var s = D.sweep.series[check.name][pyKey(o)];
    return { mean: s.mean[i], passes: s.passes[i] };
  }
  function cellVerdict(c) { return 2 * c.passes > trials ? "PASS" : 2 * c.passes === trials ? "TIE" : "FAIL"; }

  $("sweep-legend").innerHTML = SERIES.map(function (s) {
    return '<span><span class="swatch" style="background:' + s.color + '"></span>' + s.name + "</span>";
  }).join("") + '<span><span class="dash"></span>pass bar ' + RECALL.min.toFixed(2) + "</span>";
  $("sweep-caption").textContent = "Each point is the mean of " + trials + " seeded trials on " + comma(D.scene.frames) +
    " synthetic frames (" + comma(RECALL.slice_labels) + " labelled objects in the slice). Hover for values; click to move the slider.";

  function verdictCard(container, check, c) {
    var clean = verdictOf(check.clean.value, check.min), seen = cellVerdict(c), right = seen === clean;
    var name = check.metric === "recall" ? "Recall check" : "Precision check";
    container.innerHTML =
      '<div class="head"><span class="name">' + name + '</span><span class="req">' + check.metric + " ≥ " + check.min.toFixed(2) + " · ego lane, 150–250 m</span></div>" +
      '<div class="value num">' + f3(c.mean) + "</div>" +
      '<div class="line"><span class="chip">' + seen + "</span>passes in " + c.passes + " of " + trials + " seeded trials</div>" +
      '<div class="line">On complete labels: ' + f3(check.clean.value) + " → " + clean + "</div>" +
      statusHtml(right, right ? "Right verdict" : "Wrong verdict");
  }

  function takeaway() {
    var rate = rates[state.i], o = state.o;
    var r = cell(RECALL, o, state.i), p = cell(PRECISION, o, state.i);
    var rWrong = cellVerdict(r) !== verdictOf(RECALL.clean.value, RECALL.min);
    var pWrong = cellVerdict(p) !== verdictOf(PRECISION.clean.value, PRECISION.min);
    if (rate === 0) return "On complete labels both verdicts are right: recall fails at " + f3(RECALL.clean.value) + " and precision passes at " + f3(PRECISION.clean.value) + ".";
    if (o === 1) {
      return rWrong
        ? "Wrong, and silent. These labels are missing on objects the model also missed, so the misses leave recall's denominator while its hits stay the same. Recall rises to " + f3(r.mean) + " and passes. Precision does not move, so nothing looks wrong."
        : "Recall is creeping up, to " + f3(r.mean) + ", because these misses leave the denominator. Precision does not move. From " + pc(D.flip.closed_form_all_shared) + " (closed form) the failing model passes.";
    }
    if (o === 0) {
      return pWrong
        ? "Random misses leave recall where it is, but precision falls to " + f3(p.mean) + ": the model's detections of unlabelled objects count as false positives. This FAIL is wrong too, but it is visible."
        : "Random misses leave recall where it is. Precision falls to " + f3(p.mean) + " because the model's detections of unlabelled objects now count as false positives, which someone would notice.";
    }
    return "With half the misses on model misses, recall drifts up (" + f3(r.mean) + ") and precision drifts down (" + f3(p.mean) + "), each more slowly than at the extremes." +
      (rWrong ? " The recall check already passes, wrongly." : "") + (pWrong ? " The precision check already fails, wrongly." : "");
  }

  var sweepCharts = [];
  function sweepChart(container, check) {
    var W = 520, H = 300, m = { l: 46, r: 52, t: 28, b: 42, w: W, h: H };   // r: room for the "random" end label
    var svg = newSvg(container, W, H, check.metric + " against the share of missing labels, for three kinds of miss");
    var x = scale(0, 0.06, m.l, W - m.r), y = scale(0.88, 0.97, H - m.b, m.t);
    axes(svg, x, y, Object.assign({ xTicks: [0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06], yTicks: [0.88, 0.9, 0.92, 0.94, 0.96],
      xFmt: function (v) { return Math.round(v * 100) + "%"; }, yFmt: function (v) { return v.toFixed(2); },
      xLabel: "labels missing in the slice", title: check.metric === "recall" ? "Recall" : "Precision" }, m));
    var bar = el("line", { x1: m.l, x2: W - m.r, y1: y(check.min), y2: y(check.min), stroke: "var(--text-2)", "stroke-width": 1.5, "stroke-dasharray": "5 4" }, svg);
    txt(svg, m.l + 4, y(check.min) - 6, "pass bar " + check.min.toFixed(2), { "font-size": 11 });
    var lines = SERIES.map(function (s) {
      var pts = rates.map(function (r, i) { return [x(r), y(cell(check, s.key, i).mean)]; });
      var line = el("path", { d: path(pts), fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, svg);
      var last = pts[pts.length - 1];
      var label = txt(svg, last[0] + 6, last[1] + 4, s.short, { "font-size": 11, fill: "var(--text-2)" });
      return { s: s, line: line, label: label, y: last[1] };
    });
    // keep end labels apart
    var sorted = lines.slice().sort(function (a, b) { return a.y - b.y; });
    for (var k = 1; k < sorted.length; k++) {
      if (sorted[k].y - sorted[k - 1].y < 13) sorted[k].y = sorted[k - 1].y + 13;
      sorted[k].label.setAttribute("y", sorted[k].y + 4);
    }
    var cursor = el("line", { y1: m.t, y2: H - m.b, stroke: "var(--text-3)", "stroke-width": 1 }, svg);
    var dots = SERIES.map(function (s) { return el("circle", { r: 4.5, fill: s.color, stroke: "var(--surface)", "stroke-width": 2 }, svg); });
    var hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent", style: "cursor:crosshair" }, svg);
    function nearest(evt) {
      var p = svgPoint(svg, evt), r = x.inv(p.x), best = 0;
      rates.forEach(function (v, i) { if (Math.abs(v - r) < Math.abs(rates[best] - r)) best = i; });
      return best;
    }
    hit.addEventListener("pointermove", function (evt) {
      var i = nearest(evt);
      var html = '<div class="t">' + pc(rates[i]) + " of labels missing</div>" + SERIES.map(function (s) {
        var c = cell(check, s.key, i);
        return '<div class="r"><span><span class="swatch" style="background:' + s.color + '"></span>' + s.name + "</span><b class=\"num\">" + f3(c.mean) + "</b></div>" +
          '<div class="r small"><span>passes in</span><span class="num">' + c.passes + " of " + trials + "</span></div>";
      }).join("");
      showTip(html, evt);
    });
    hit.addEventListener("pointerleave", hideTip);
    hit.addEventListener("click", function (evt) { state.i = nearest(evt); $("rate").value = state.i; renderSweep(); });
    return {
      update: function () {
        var cx = x(rates[state.i]);
        cursor.setAttribute("x1", cx); cursor.setAttribute("x2", cx);
        lines.forEach(function (l) {
          var on = l.s.key === state.o;
          l.line.setAttribute("stroke-width", on ? 3 : 1.5);
          l.line.setAttribute("opacity", on ? 1 : 0.35);
          l.label.setAttribute("font-weight", on ? 700 : 400);
        });
        SERIES.forEach(function (s, k) {
          dots[k].setAttribute("cx", cx);
          dots[k].setAttribute("cy", y(cell(check, s.key, state.i).mean));
          dots[k].setAttribute("opacity", s.key === state.o ? 1 : 0.35);
        });
        bar.parentNode.appendChild(bar);
      }
    };
  }

  function sweepTable() {
    var head = "<tr><th>Missing</th>" + ["Recall", "Precision"].map(function (m) {
      return SERIES.map(function (s) { return "<th>" + m + ", " + s.short + "</th>"; }).join("");
    }).join("") + "</tr>";
    var rows = rates.map(function (r, i) {
      return "<tr><td>" + pc(r) + "</td>" + [RECALL, PRECISION].map(function (c) {
        return SERIES.map(function (s) { var v = cell(c, s.key, i); return "<td>" + f3(v.mean) + " (" + v.passes + "/" + trials + ")</td>"; }).join("");
      }).join("") + "</tr>";
    }).join("");
    $("sweep-table").innerHTML = "<table><caption class=\"sr\">Mean recall and precision, with passing trials, for each share of missing labels</caption><thead>" + head + "</thead><tbody>" + rows + "</tbody></table>";
  }

  function renderSweep() {
    $("rate-out").textContent = pc(rates[state.i]);
    $("rate").setAttribute("aria-valuetext", pc(rates[state.i]) + " of labels missing");   // the value itself is a step number
    verdictCard($("card-recall"), RECALL, cell(RECALL, state.o, state.i));
    verdictCard($("card-precision"), PRECISION, cell(PRECISION, state.o, state.i));
    $("demo-takeaway").textContent = takeaway();
    sweepCharts.forEach(function (c) { c.update(); });
  }
  // One short line for screen readers once a change settles, instead of both cards read out at every slider step.
  function sayDemo() {
    function one(name, check) {
      var c = cell(check, state.o, state.i), seen = cellVerdict(c);
      return name + " " + f3(c.mean) + ", " + seen + ", " + (seen === verdictOf(check.clean.value, check.min) ? "right" : "wrong") + " verdict.";
    }
    $("demo-status").textContent = pc(rates[state.i]) + " of labels missing. " + one("Recall", RECALL) + " " + one("Precision", PRECISION);
  }
  $("rate").max = rates.length - 1;
  $("rate").value = state.i;
  $("rate").addEventListener("input", function (e) { state.i = +e.target.value; renderSweep(); });
  $("rate").addEventListener("change", sayDemo);
  Array.prototype.forEach.call(document.querySelectorAll('input[name="where"]'), function (r) {
    r.addEventListener("change", function () { state.o = +r.value; renderSweep(); sayDemo(); });
  });
  sweepCharts = [sweepChart($("chart-recall"), RECALL), sweepChart($("chart-precision"), PRECISION)];
  sweepTable();
  renderSweep();

  // ---------- 2. the scene viewer ----------
  var scene = { kind: "shared", k: 0 };
  var GLYPH = { car: [21, 12], truck: [31, 13], motorcycle: [13, 8], debris: [9, 9] };
  function renderScene() {
    var frames = D.frames[scene.kind], f = frames[scene.k];
    var color = scene.kind === "shared" ? "var(--s2)" : "var(--s1)";
    $("frame-label").textContent = "Frame " + (scene.k + 1) + " of " + frames.length + " (#" + f.frame + ")";
    var narrow = $("scene-svg").clientWidth < 640;  // on phones, zoom into the far range so the glyphs stay readable
    var W = narrow ? 560 : 1000, H = 262, top = 30, laneH = 50, x0 = narrow ? 24 : 70, x1 = W - 20;
    var rng = D.scene.max_range_m, lw = D.scene.lane_width_m, start = narrow ? 120 : 0;
    var sx = scale(start, rng, x0, x1);
    function sy(ym) { return top + 2.5 * laneH - (ym / lw) * laneH; }
    var svg = newSvg($("scene-svg"), W, H, "Bird's-eye view of synthetic frame " + f.frame);
    el("rect", { x: x0, y: top, width: x1 - x0, height: 4 * laneH, fill: "var(--surface-2)", rx: 4 }, svg);
    [1, 2, 3].forEach(function (k) {
      el("line", { x1: x0, x2: x1, y1: top + k * laneH, y2: top + k * laneH, stroke: "var(--text-3)", "stroke-dasharray": "10 10", "stroke-width": 1, opacity: 0.6 }, svg);
    });
    el("rect", { x: sx(150), y: sy(lw / 2), width: sx(250) - sx(150), height: laneH, fill: "var(--band)", stroke: "var(--band-stroke)", "stroke-dasharray": "4 3" }, svg);
    txt(svg, sx(150), top - 9, "check's slice: ego lane, 150–250 m", { "font-size": 12, fill: "var(--text-2)" });
    if (narrow) {
      txt(svg, x0 + 4, sy(0) + 4, "◀ ego car " + start + " m back", { "font-size": 11 });
    } else {
      el("rect", { x: x0 - 30, y: sy(0) - 6, width: 22, height: 12, rx: 3, fill: "var(--text)" }, svg);
      txt(svg, x0 - 19, sy(0) - 11, "ego", { "text-anchor": "middle", "font-size": 11 });
    }
    (narrow ? [150, 200, 250] : [0, 50, 100, 150, 200, 250]).forEach(function (v) {
      el("line", { x1: sx(v), x2: sx(v), y1: top + 4 * laneH, y2: top + 4 * laneH + 5, stroke: "var(--text-3)" }, svg);
      txt(svg, sx(v), top + 4 * laneH + 19, v + " m", { "text-anchor": "middle", "font-size": 11 });
    });
    var byId = {};
    f.objects.forEach(function (o) { byId[o.id] = o; });
    f.objects.forEach(function (o) {
      if (o.x < start) return;
      var g = GLYPH[o.cls] || [10, 8], cx = sx(o.x), cy = sy(o.y);
      var attrs = { x: cx - g[0] / 2, y: cy - g[1] / 2, width: g[0], height: g[1], rx: 2 };
      var grp = el("g", { opacity: o.slice || o.dropped ? 1 : 0.4 }, svg);
      if (o.dropped) {
        el("rect", Object.assign({}, attrs, { fill: "none", stroke: color, "stroke-width": 2, "stroke-dasharray": "3 2" }), grp);
        el("circle", { cx: cx, cy: cy, r: 19, fill: "none", stroke: color, "stroke-width": 1.5 }, grp);
        txt(grp, cx, cy - 24, "missing label", { "text-anchor": "middle", "font-size": 11, fill: "var(--text)", "font-weight": 700 });
      } else {
        el("rect", Object.assign({}, attrs, { fill: "var(--surface)", stroke: "var(--text-2)", "stroke-width": 1.5 }), grp);
      }
      grp.addEventListener("pointermove", function (evt) {
        var what = o.dropped ? (o.detected ? "label missing; its detection now counts as a false positive" : "label missing and the model missed it: the check never counts it")
          : (o.detected ? "labelled and detected" : "labelled, not detected: counts against recall");
        showTip('<div class="t">' + o.cls + " at " + o.x.toFixed(0) + " m</div>" + esc(what) + (o.slice ? "" : '<div class="small">outside the check\'s slice</div>'), evt);
      });
      grp.addEventListener("pointerleave", hideTip);
    });
    f.detections.forEach(function (p) {
      if (p.x < start) return;
      var owner = p.object ? byId[p.object] : null;
      var inSlice = owner ? owner.slice || owner.dropped : true;
      var dot = el("circle", { cx: sx(p.x), cy: sy(p.y), r: 4.5, fill: "var(--text)", stroke: "var(--surface)", "stroke-width": 1.5, opacity: inSlice ? 1 : 0.4 }, svg);
      dot.addEventListener("pointermove", function (evt) {
        showTip('<div class="t">detection: ' + p.cls + " at " + p.x.toFixed(0) + " m</div>" + (owner ? (owner.dropped ? "its object's label is missing, so it counts as a false positive" : "matches a label") : "no object there: a false positive"), evt);
      });
      dot.addEventListener("pointerleave", hideTip);
    });
    var dropped = f.objects.filter(function (o) { return o.dropped; })[0];
    var inSlice = f.objects.filter(function (o) { return o.slice; });
    var hitsBefore = inSlice.filter(function (o) { return o.detected; }).length;
    var kept = inSlice.filter(function (o) { return !o.dropped; });
    var hitsAfter = kept.filter(function (o) { return o.detected; }).length;
    var count = " In this frame the recall check counts " + hitsBefore + " of " + inSlice.length + " on complete labels and " + hitsAfter + " of " + kept.length + " on these labels.";
    $("scene-callout").textContent = scene.kind === "shared"
      ? "The dashed " + dropped.cls + " at " + dropped.x.toFixed(0) + " m is real. The model missed it, and the labels miss it too. With no label and no detection, the recall check never counts it, so the model's miss vanishes from the score." + count
      : "The dashed " + dropped.cls + " at " + dropped.x.toFixed(0) + " m is real and the model detected it, but its label is missing. The detection has nothing to match, so it counts as a false positive: precision drops, which someone would notice." + count;
  }
  function glyphLegend() {
    function sw(inner) { return '<svg width="30" height="20" viewBox="0 0 30 20" aria-hidden="true">' + inner + "</svg>"; }
    var box = '<rect x="7" y="5.5" width="16" height="9" rx="2" fill="var(--surface)" stroke="var(--text-2)" stroke-width="1.5"/>';
    var dot = '<circle cx="15" cy="10" r="3.5" fill="var(--text)" stroke="var(--surface)" stroke-width="1.5"/>';
    var dash = function (c) { return '<rect x="7" y="5.5" width="16" height="9" rx="2" fill="none" stroke="' + c + '" stroke-width="2" stroke-dasharray="3 2"/>'; };
    $("glyph-legend").innerHTML = [
      [sw(box + dot), "Labelled and detected: a hit"],
      [sw(box), "Labelled, not detected: counts against recall"],
      [sw('<circle cx="15" cy="10" r="3.5" fill="var(--text)"/>'), "Detection with no label: a false positive"],
      [sw(dash("var(--s2)")), "Missing label, model also missed it: invisible"],
      [sw(dash("var(--s1)") + dot), "Missing label, model detected it: a visible false positive"],
      [sw('<rect x="2" y="3" width="26" height="14" fill="var(--band)" stroke="var(--band-stroke)" stroke-dasharray="4 3"/>'), "The check's slice; faded objects are outside it"]
    ].map(function (r) { return "<div>" + r[0] + "<span>" + r[1] + "</span></div>"; }).join("");
  }
  Array.prototype.forEach.call(document.querySelectorAll('input[name="scen"]'), function (r) {
    r.addEventListener("change", function () { scene.kind = r.value; scene.k = 0; renderScene(); });
  });
  $("prev").addEventListener("click", function () { var n = D.frames[scene.kind].length; scene.k = (scene.k + n - 1) % n; renderScene(); });
  $("next").addEventListener("click", function () { scene.k = (scene.k + 1) % D.frames[scene.kind].length; renderScene(); });
  glyphLegend();
  renderScene();
  var lastNarrow = $("scene-svg").clientWidth < 640;
  window.addEventListener("resize", function () {
    var now = $("scene-svg").clientWidth < 640;
    if (now !== lastNarrow) { lastNarrow = now; renderScene(); }
  });

  // ---------- 3. need ----------
  function needInputs() {
    var metric = document.querySelector('input[name="nm"]:checked').value;
    var ov = $("n-overlap").value;
    return { metric: metric, measured: parseFloat($("n-measured").value), minimum: parseFloat($("n-min").value),
             overlap: ov === "" ? null : parseFloat(ov), confidence: parseFloat($("n-conf").value), opf: parseFloat($("n-opf").value) };
  }
  function renderNeed() {
    var a = needInputs(), out = $("need-out");
    var bad = [a.measured, a.minimum].some(function (v) { return !(v >= 0 && v <= 1); }) || !(a.opf > 0);
    if (bad) { out.innerHTML = '<p class="note">Enter a measured value and a pass bar between 0 and 1, and a positive number of objects per frame.</p>'; $("need-chart").innerHTML = ""; return; }
    var need = LB.missBudget(a.metric, a.measured, a.minimum, a.overlap);
    var cmd = "python3 -m labelbudget need --metric " + a.metric + " --measured " + a.measured + " --min " + a.minimum +
      (a.overlap === null ? "" : " --overlap " + a.overlap) + (a.confidence !== 0.95 ? " --confidence " + a.confidence : "") + " --objects-per-frame " + a.opf;
    var head = '<div class="statusline"><div><span class="chip">' + verdictOf(a.measured, a.minimum) + "</span> " + a.metric + " " + f3(a.measured) + " against a pass bar of " + f3(a.minimum) + "</div></div>";
    if (need === null) {
      var o = a.overlap === null ? LB.WORST_CASE_OVERLAP[a.metric] : a.overlap;
      var where = o === 0 ? "at random" : o === 1 ? "on objects the model also missed" : "with overlap " + o;
      out.innerHTML = head + '<p class="note">' + (a.minimum > 0 ? "Missing labels " + where + " cannot flip this verdict (in expectation)." : "A check with a bar of 0 always passes.") + "</p>" +
        '<div class="cli"><pre><code>' + esc(cmd) + "</code></pre></div>";
      $("need-chart").innerHTML = ""; $("need-chart-caption").textContent = "";
      return;
    }
    var n = LB.auditObjects(need, a.confidence), frames = LB.auditFrames(need, a.opf, a.confidence);
    out.innerHTML = head +
      '<div class="outs">' +
      '<div class="out"><div class="k">Miss budget</div><div class="v">' + LB.pct(need.missBudget) + '</div><div class="s">of the slice\'s real objects</div></div>' +
      '<div class="out"><div class="k">Label recall needed</div><div class="v">≥ ' + LB.pct(need.requiredLabelRecall) + '</div><div class="s">in this slice</div></div>' +
      '<div class="out"><div class="k">Blind audit</div><div class="v">' + (n === null ? "none" : comma(n)) + '</div><div class="s">' + (n === null ? "no margin" : "objects" + (frames ? ", about " + comma(frames) + " frames" : "")) + "</div></div>" +
      "</div>" +
      '<div class="explain note">' + LB.explain(need, a.confidence, a.opf).map(function (p) { return "<p>" + esc(p) + "</p>"; }).join("") + "</div>" +
      '<div class="cli"><pre><code>' + esc(cmd) + "</code></pre></div>";
    needChart(a);
  }
  function needChart(a) {
    // the top margin leaves the point's label a row of its own under the title when the point is pinned at the cap
    var W = 640, H = 234, m = { l: 52, r: 18, t: 40, b: 40, w: W, h: H }, cap = 1000;
    var lo = Math.max(0.001, a.minimum - 0.05), hi = Math.min(1, a.minimum + 0.05);
    var svg = newSvg($("need-chart"), W, H, "Blind audit size against the measured value, for this pass bar");
    var x = scale(lo, hi, m.l, W - m.r), y = scale(0, cap, H - m.b, m.t);
    var ticks = []; for (var v = Math.ceil(lo * 100) / 100; v <= hi + 1e-9; v += 0.01) ticks.push(+v.toFixed(2));
    axes(svg, x, y, Object.assign({ xTicks: ticks.filter(function (t, i) { return i % 2 === 0; }), yTicks: [0, 250, 500, 750, 1000],
      xFmt: function (t) { return t.toFixed(2); }, yFmt: function (t) { return t === cap ? "1,000+" : String(t); },
      xLabel: "measured " + a.metric, title: "Objects to audit (zero misses, " + Math.round(a.confidence * 100) + "% confidence)" }, m));
    var clip = "clip-need";
    var defs = el("defs", {}, svg), cp = el("clipPath", { id: clip }, defs);
    el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b }, cp);
    var segs = [[]];
    for (var k = 0; k <= 240; k++) {
      var mv = lo + (hi - lo) * k / 240, nd = LB.missBudget(a.metric, mv, a.minimum, a.overlap), cnt = nd ? LB.auditObjects(nd, a.confidence) : null;
      if (cnt === null) { if (segs[segs.length - 1].length) segs.push([]); continue; }
      segs[segs.length - 1].push([x(mv), y(Math.min(cnt, cap * 1.2))]);
    }
    segs.forEach(function (s) { if (s.length > 1) el("path", { d: path(s), fill: "none", stroke: "var(--text)", "stroke-width": 2, "clip-path": "url(#" + clip + ")" }, svg); });
    el("line", { x1: x(a.minimum), x2: x(a.minimum), y1: m.t, y2: H - m.b, stroke: "var(--text-2)", "stroke-dasharray": "5 4" }, svg);
    txt(svg, x(a.minimum) + 5, m.t + 12, "pass bar", { "font-size": 11 });
    var need = LB.missBudget(a.metric, a.measured, a.minimum, a.overlap), n = need ? LB.auditObjects(need, a.confidence) : null;
    if (n !== null && a.measured >= lo && a.measured <= hi) {
      var cx = x(a.measured), cy = y(Math.min(n, cap));
      el("circle", { cx: cx, cy: cy, r: 5, fill: "var(--text)", stroke: "var(--surface)", "stroke-width": 2 }, svg);
      txt(svg, cx + (cx > W - 120 ? -8 : 8), cy - 8, comma(n) + " objects", { "font-size": 12, "font-weight": 700, fill: "var(--text)", "text-anchor": cx > W - 120 ? "end" : "start" });
    }
    $("need-chart-caption").textContent = "The closer the measured value sits to the bar, the smaller the miss budget and the bigger the audit. Roughly 3 divided by the budget at 95% (the rule of three).";
  }
  ["n-measured", "n-min", "n-overlap", "n-conf", "n-opf"].forEach(function (id) { $(id).addEventListener("input", renderNeed); });
  Array.prototype.forEach.call(document.querySelectorAll('input[name="nm"]'), function (r) { r.addEventListener("change", renderNeed); });
  renderNeed();

  // ---------- 4. review planner ----------
  var P = D.planner;
  var rv = { r: $("rv-r"), t: $("rv-t"), a: $("rv-a"), s: $("rv-s"), c: $("rv-c"), h: $("rv-h") };
  rv.r.step = "0.0001"; rv.r.value = P.true_recall; rv.t.value = P.min; rv.a.value = P.auto_recall; rv.s.value = P.shared; rv.c.value = P.catch_draft_shown;
  rv.h.value = P.hard_ratio;
  // Preset buttons. Every number comes from site_data.py's PLANNER_DEFAULTS.
  $("pre-shown").textContent = "Reviewer sees the draft · " + pc(P.catch_draft_shown, 0);
  $("pre-blind").textContent = "Blind second pass · " + pc(P.catch_blind, 0);
  var SHARED_NAMES = { "0": "Independent", "0.5": "Half shared", "0.9": "Mostly shared" };
  var HARD_NAMES = { "1": "Found as well as the others", "0.5": "Found half as well" };
  function presetButtons(box, values, names, slider, fmt) {
    return values.map(function (value) {
      var b = document.createElement("button");
      b.type = "button"; b.setAttribute("aria-pressed", "false");
      b.textContent = (names[String(value)] || "Preset") + " · " + fmt(value);
      b.addEventListener("click", function () { slider.value = value; renderReview(); sayReview(); });
      $(box).appendChild(b);
      return { value: value, button: b };
    });
  }
  var sharedPresets = presetButtons("pre-shared", P.shared_presets, SHARED_NAMES, rv.s, function (v) { return String(v); });
  var hardPresets = presetButtons("pre-hard", P.hard_presets, HARD_NAMES, rv.h, function (v) { return v + "×"; });
  $("preset-note").innerHTML = "Every starting value is an assumption. Only the catch rate for a reviewer who sees the draft, " + pc(P.catch_draft_shown, 0) +
    ", sits near a published result, and that result is from another field, not from driving data: " +
    "clinicians shown pre-filled suggestions annotated a median 58% of the spans the suggestions left out, against 74% for clinicians working without them " +
    '(<a href="https://arxiv.org/abs/2103.04725">Levy et al., CHI 2021</a>). The blind second pass\'s ' + pc(P.catch_blind, 0) +
    " has no published anchor: it is above the 74% measured without suggestions. No public study I could find measures, for driving labels, " +
    "how far an auto-labeller's misses line up with a model's, or how much harder those misses are for a reviewer to find. Mostly shared and half as well are stress cases.";
  function readPlan() { return { r: +rv.r.value, t: +rv.t.value, a: +rv.a.value, s: +rv.s.value, c: +rv.c.value, h: +rv.h.value }; }
  // What the catch rate has to be, from the plan's catch rule: [big value, small line under it].
  function catchFloor(plan, h) {
    var rule = plan.catchRule, of = h === 1 ? "of the draft's misses" : "of the draft's misses on objects the model found";
    if (rule.kind === "nothing") return ["—", "the draft misses nothing"];
    if (rule.kind === "any") return ["any", "even no review keeps it right"];
    if (rule.kind === "at_least") return [rule.value === 0 ? "0%" : "≥ " + pc(rule.value, 1), of];
    var fix = "a ratio above " + LB.fixed(plan.minHardRatio, 2) + "× fixes it";
    if (rule.kind === "at_most") return ["< " + pc(rule.value, 1), "more removes the visible misses; " + fix];
    return ["no rate works", fix];
  }
  // How shared the blind spots must be for this review to end in a wrong PASS: [big value, small line under it].
  function sharedFloor(plan) {
    if (plan.trulyPasses) return ["—", "the model truly passes"];
    if (plan.draftQ === null) return ["—", "the draft misses nothing"];
    if (plan.minShared === null) return ["no value", "of shared blind spots flips it, with this review"];
    if (plan.minShared === 0) return ["any value", "even independent misses flip it, with this review"];
    return ["≥ " + LB.fixed(plan.minShared, 2), "shared blind spots, with this review"];
  }
  var reviewLine = "";   // the verdict in one line, for the status that screen readers hear
  function sayReview() { $("review-status").textContent = reviewLine; }
  function renderReview() {
    var v = readPlan(), plan = LB.reviewPlan(v.r, v.a, v.s, v.c, v.t, v.h);
    $("rv-r-out").textContent = v.r.toFixed(4);   // the slider moves in steps of 0.0001
    $("rv-t-out").textContent = v.t.toFixed(3); $("rv-a-out").textContent = pc(v.a, 1);
    $("rv-s-out").textContent = v.s.toFixed(2); $("rv-c-out").textContent = pc(v.c, 0);
    $("rv-h-out").textContent = v.h.toFixed(2) + "× (" + pc(v.h * v.c, 0) + ")";
    rv.a.setAttribute("aria-valuetext", pc(v.a, 1)); rv.c.setAttribute("aria-valuetext", pc(v.c, 0));
    rv.h.setAttribute("aria-valuetext", v.h.toFixed(2) + " times (" + pc(v.h * v.c, 0) + ")");
    $("pre-shown").setAttribute("aria-pressed", String(Math.abs(v.c - P.catch_draft_shown) < 1e-9));
    $("pre-blind").setAttribute("aria-pressed", String(Math.abs(v.c - P.catch_blind) < 1e-9));
    sharedPresets.forEach(function (p) { p.button.setAttribute("aria-pressed", String(Math.abs(v.s - p.value) < 1e-9)); });
    hardPresets.forEach(function (p) { p.button.setAttribute("aria-pressed", String(Math.abs(v.h - p.value) < 1e-9)); });
    var right = plan.seenPasses === plan.trulyPasses, seen = plan.seenPasses ? "PASS" : "FAIL", truth = plan.trulyPasses ? "PASS" : "FAIL";
    reviewLine = "Recall the check sees " + f3(plan.measured) + ": " + seen + (right ? ", which is right." : ", which is wrong: on complete labels it would " + truth + ".");
    var floor = catchFloor(plan, v.h), blind = sharedFloor(plan);
    var need = plan.ownerNeed, needLine = "";
    if (need && need.passes) {
      var n = LB.auditObjects(need, 0.95), met = plan.labelRecall >= need.requiredLabelRecall;
      needLine = "From the measured value alone, <code>need</code> asks for label recall ≥ " + LB.pct(need.requiredLabelRecall) + " in the slice: " +
        (met ? "met here." : "<b>not met</b> here.") + (n ? " Zero misses in a blind audit of " + comma(n) + " objects would show it." : "");
    }
    $("review-out").innerHTML =
      '<div class="outs four">' +
      '<div class="out"><div class="k">Labels after review</div><div class="v">' + LB.pct(plan.labelRecall) + '</div><div class="s">label recall; ' + LB.pct(plan.missRate) + " missing</div></div>" +
      '<div class="out"><div class="k">Recall the check sees</div><div class="v">' + f3(plan.measured) + '</div><div class="s">true ' + f3(v.r) + "</div></div>" +
      '<div class="out"><div class="k">Review must catch</div><div class="v">' + floor[0] + '</div><div class="s">' + floor[1] + "</div></div>" +
      '<div class="out"><div class="k">A wrong PASS needs</div><div class="v">' + blind[0] + '</div><div class="s">' + blind[1] + "</div></div>" +
      "</div>" +
      '<div class="statusline">' + statusHtml(right, seen + (right ? ", which is right" : ", which is wrong: on complete labels it would " + truth)) +
      '<span class="note">' + (plan.draftQ === null ? "The draft misses nothing." : plan.q === null ? "Review adds back every miss." :
        pc(plan.q, 1) + " of the labels still missing are objects the model also missed" + (v.h === 1 ? "." : " (" + pc(plan.draftQ, 1) + " in the draft).")) + "</span>" +
      (needLine ? '<span class="note">' + needLine + "</span>" : "") + "</div>";
    $("review-cli").textContent = "python3 -m labelbudget review --true-recall " + v.r + " --min " + v.t + " --auto-recall " + v.a + " --shared " + v.s + " --catch " + v.c +
      (v.h === 1 ? "" : " --hard-ratio " + v.h);
    reviewChart(v, plan);
  }
  function reviewChart(v, plan) {
    var W = 640, H = 230, m = { l: 52, r: 110, t: 26, b: 40, w: W, h: H };
    var svg = newSvg($("review-chart"), W, H, "Measured recall against the share of the draft's misses that review catches");
    var vals = []; for (var k = 0; k <= 100; k++) vals.push(LB.reviewPlan(v.r, v.a, v.s, k / 100, v.t, v.h).measured);
    var lo = Math.min(v.r, v.t, Math.min.apply(null, vals)), hi = Math.max(v.t, Math.max.apply(null, vals));
    var padv = Math.max(0.005, (hi - lo) * 0.15); lo -= padv; hi += padv;
    var x = scale(0, 1, m.l, W - m.r), y = scale(lo, hi, H - m.b, m.t);
    var step = (hi - lo) > 0.08 ? 0.02 : (hi - lo) > 0.04 ? 0.01 : 0.005, yt = [];
    for (var t = Math.ceil(lo / step) * step; t <= hi + 1e-9; t += step) yt.push(+t.toFixed(3));
    // Shade the catch rates that give the wrong verdict (one range: measured recall is monotone in the catch rate).
    var rule = plan.catchRule, wrong = rule.kind === "at_least" ? [0, rule.value] : rule.kind === "at_most" ? [rule.value, 1] : rule.kind === "none" ? [0, 1] : null;
    if (wrong && wrong[1] > wrong[0]) {
      el("rect", { x: x(wrong[0]), y: m.t, width: x(wrong[1]) - x(wrong[0]), height: H - m.t - m.b, fill: "var(--bad)", opacity: 0.08 }, svg);
      txt(svg, x(wrong[0]) + 6, m.t + 14, "wrong " + (plan.trulyPasses ? "FAIL" : "PASS"), { "font-size": 11, fill: "var(--bad-text)", "font-weight": 700 });
    }
    axes(svg, x, y, Object.assign({ xTicks: [0, 0.25, 0.5, 0.75, 1], yTicks: yt, xFmt: function (t) { return Math.round(t * 100) + "%"; },
      yFmt: function (t) { return t.toFixed(step < 0.01 ? 3 : 2); }, xLabel: v.h === 1 ? "share of the draft's misses that review catches" : "share of the draft's misses on objects the model found that review catches", title: "Recall the check sees" }, m));
    el("line", { x1: m.l, x2: W - m.r, y1: y(v.t), y2: y(v.t), stroke: "var(--text-2)", "stroke-dasharray": "5 4", "stroke-width": 1.5 }, svg);
    txt(svg, W - m.r + 6, y(v.t) + 4, "pass bar " + v.t.toFixed(3), { "font-size": 11 });
    el("line", { x1: m.l, x2: W - m.r, y1: y(v.r), y2: y(v.r), stroke: "var(--text-3)", "stroke-dasharray": "1 3", "stroke-width": 1.5 }, svg);
    // when the two lines are close, put the true-recall label on its own side of the pass bar's label
    var dy = y(v.r) - y(v.t);
    txt(svg, W - m.r + 6, y(v.r) + (Math.abs(dy) < 14 ? (dy >= 0 ? 16 : -8) : 4), "true recall " + f3(v.r), { "font-size": 11 });
    var pts = vals.map(function (val, k) { return [x(k / 100), y(val)]; });
    el("path", { d: path(pts), fill: "none", stroke: "var(--s2)", "stroke-width": 2.5 }, svg);
    var cx = x(v.c), cy = y(plan.measured);
    el("line", { x1: cx, x2: cx, y1: m.t, y2: H - m.b, stroke: "var(--text-3)" }, svg);
    el("circle", { cx: cx, cy: cy, r: 5, fill: "var(--s2)", stroke: "var(--surface)", "stroke-width": 2 }, svg);
    var hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent", style: "cursor:crosshair" }, svg);
    hit.addEventListener("pointermove", function (evt) {
      var c = Math.max(0, Math.min(1, Math.round(x.inv(svgPoint(svg, evt).x) * 100) / 100));
      var p = LB.reviewPlan(v.r, v.a, v.s, c, v.t, v.h);
      showTip('<div class="t">Review catches ' + pc(c, 0) + (v.h === 1 ? "" : " (" + pc(v.h * c, 0) + " of the misses the model also missed)") + "</div>" +
        '<div class="r"><span>label recall</span><b class="num">' + LB.pct(p.labelRecall) + "</b></div>" +
        '<div class="r"><span>recall the check sees</span><b class="num">' + f3(p.measured) + "</b></div>" +
        '<div class="r"><span>verdict</span><b>' + (p.seenPasses ? "PASS" : "FAIL") + (p.seenPasses === p.trulyPasses ? " (right)" : " (wrong)") + "</b></div>", evt);
    });
    hit.addEventListener("pointerleave", hideTip);
    hit.addEventListener("click", function (evt) { rv.c.value = Math.max(0, Math.min(1, Math.round(x.inv(svgPoint(svg, evt).x) * 100) / 100)); renderReview(); sayReview(); });
  }
  Object.keys(rv).forEach(function (k) { rv[k].addEventListener("input", renderReview); rv[k].addEventListener("change", sayReview); });
  $("pre-shown").addEventListener("click", function () { rv.c.value = P.catch_draft_shown; renderReview(); sayReview(); });
  $("pre-blind").addEventListener("click", function () { rv.c.value = P.catch_blind; renderReview(); sayReview(); });
  renderReview();

  // ---------- 5. audit ----------
  var A = D.audits, col = {};
  A.columns.forEach(function (c, i) { col[c] = i; });
  var audit = { share: 0.25, draw: D.scene.seed };
  var VERDICT = {
    flips: { label: "Caught", cls: "ok", ico: "✓", color: "var(--good)", text: "the PASS comes from label errors" },
    uncertain: { label: "Uncertain", cls: "warn", ico: "!", color: "var(--warn)", text: "the corrected range straddles the bar; audit more frames" },
    holds: { label: "Missed", cls: "bad", ico: "✗", color: "var(--bad)", text: "the audit did not catch the false PASS" }
  };
  $("audit-intro").textContent = "Suppose the labels really are missing " + pc(A.rate, 0) + " of these far vehicles, all of them objects the model also missed. The recall check now passes, at " +
    f3(A.measured) + ". A blind re-label of randomly chosen frames, done without the labels in view, measures the misses and corrects the recall.";
  $("share-seg").innerHTML = A.shares.map(function (s, i) {
    return '<input type="radio" name="share" id="sh' + i + '" value="' + s + '"' + (s === audit.share ? " checked" : "") + '><label for="sh' + i + '">' + (s === 1 ? "All frames" : pc(s, 0)) + "</label>";
  }).join("");
  Array.prototype.forEach.call(document.querySelectorAll('input[name="share"]'), function (r) {
    r.addEventListener("change", function () { audit.share = +r.value; renderAudit(); });
  });
  $("audit-legend").innerHTML = ["flips", "uncertain", "holds"].map(function (k) {
    return '<span><span class="swatch" style="background:' + VERDICT[k].color + '"></span>' + VERDICT[k].label + "</span>";
  }).join("") + '<span><span class="dash"></span>pass bar ' + RECALL.min.toFixed(2) + "</span>";
  var allRows = [].concat.apply([], A.shares.map(function (s) { return A.draws[pyKey(s)]; }));
  var xLo = Math.floor((Math.min.apply(null, allRows.map(function (r) { return r[col.low]; })) - 0.005) * 100) / 100;
  var xHi = Math.max(Math.ceil((Math.max.apply(null, allRows.map(function (r) { return r[col.high]; })) + 0.005) * 100) / 100, RECALL.min + 0.01);

  function drawText(row, k) {
    var v = VERDICT[row[col.verdict]];
    return "Draw " + k + ": " + comma(row[col.frames]) + " frames re-labelled blind, " + comma(row[col.audited]) + " objects in the slice.\n" +
      row[col.label_misses] + " missing from the labels (" + pc(row[col.label_misses] / row[col.audited], 1) + ", 95% CI " + pc(row[col.miss_low], 1) + "–" + pc(row[col.miss_high], 1) + "), " +
      row[col.shared_misses] + " of them also missed by the model.\n" +
      "Recall corrected for the audited misses: " + f3(row[col.estimate]) + " (range " + f3(row[col.low]) + "–" + f3(row[col.high]) + ").\n" +
      v.label + ": " + v.text + "." + (audit.share === 0.25 && k === D.scene.seed ? "\nThis is the draw the demo command prints." : "");
  }
  function renderAudit() {
    var rows = A.draws[pyKey(audit.share)], n = rows.length;
    var tally = { flips: 0, uncertain: 0, holds: 0 };
    rows.forEach(function (r) { tally[r[col.verdict]] += 1; });
    $("audit-counts").innerHTML = ["flips", "uncertain", "holds"].map(function (k) {
      var v = VERDICT[k];
      return '<span class="status ' + v.cls + '"><span class="ico" aria-hidden="true">' + v.ico + "</span>" + v.label + " in " + tally[k] + " of " + n + " draws</span>";
    }).join("");
    var rowH = 10, W = 1000, m = { l: 64, r: 90, t: 40, b: 42 }, H = m.t + n * rowH + m.b;
    var svg = newSvg($("audit-chart"), W, H, "Corrected recall ranges for " + n + " seeded audit draws at " + pc(audit.share, 0) + " of frames");
    var x = scale(xLo, xHi, m.l, W - m.r);
    var g = el("g", { "class": "axis" }, svg);
    for (var t = Math.ceil(xLo * 100) / 100; t <= xHi + 1e-9; t += 0.01) {
      var tt = +t.toFixed(2), major = Math.round(tt * 100) % 2 === 0;
      el("line", { x1: x(tt), x2: x(tt), y1: m.t - 4, y2: H - m.b, "class": "gridline" }, g);
      if (major) txt(g, x(tt), H - m.b + 18, tt.toFixed(2), { "text-anchor": "middle" });
    }
    txt(g, (m.l + W - m.r) / 2, H - 6, "recall corrected for the audited misses (range from the 95% intervals)", { "text-anchor": "middle" });
    txt(g, m.l - 10, m.t + 4, "draw 0", { "text-anchor": "end", "font-size": 11 });
    txt(g, m.l - 10, m.t + (n - 1) * rowH + 4, "draw " + (n - 1), { "text-anchor": "end", "font-size": 11 });
    el("line", { x1: x(RECALL.min), x2: x(RECALL.min), y1: m.t - 6, y2: H - m.b, stroke: "var(--text-2)", "stroke-dasharray": "5 4", "stroke-width": 1.5 }, svg);
    txt(svg, x(RECALL.min) + 6, H - m.b - 4, "pass bar " + RECALL.min.toFixed(2), { "font-size": 11 });
    el("line", { x1: x(RECALL.clean.value), x2: x(RECALL.clean.value), y1: m.t - 6, y2: H - m.b, stroke: "var(--text-2)", "stroke-width": 1 }, svg);
    txt(svg, x(RECALL.clean.value), m.t - 12, "true recall " + f3(RECALL.clean.value), { "text-anchor": "middle", "font-size": 11 });
    el("path", { d: "M" + x(A.measured) + "," + (m.t - 6) + " l-5,-8 l10,0 z", fill: "var(--text)" }, svg);
    txt(svg, x(A.measured) + 8, m.t - 12, "on the labels " + f3(A.measured), { "font-size": 11 });
    rows.forEach(function (r, k) {
      var cy = m.t + k * rowH, v = VERDICT[r[col.verdict]], sel = k === audit.draw;
      var grp = el("g", { style: "cursor:pointer" }, svg);
      if (sel) el("rect", { x: m.l, y: cy - rowH / 2, width: W - m.l - m.r, height: rowH, fill: "var(--surface-2)" }, grp);
      el("rect", { x: m.l, y: cy - rowH / 2, width: W - m.l - m.r, height: rowH, fill: "transparent" }, grp);
      el("line", { x1: x(r[col.low]), x2: x(r[col.high]), y1: cy, y2: cy, stroke: v.color, "stroke-width": sel ? 3.5 : 2, "stroke-linecap": "round" }, grp);
      el("circle", { cx: x(r[col.estimate]), cy: cy, r: sel ? 4 : 3, fill: v.color, stroke: "var(--surface)", "stroke-width": 1.5 }, grp);
      grp.addEventListener("pointermove", function (evt) {
        showTip('<div class="t">Draw ' + k + ": " + v.label + "</div>" + '<div class="r"><span>corrected recall</span><b class="num">' + f3(r[col.estimate]) + "</b></div>" +
          '<div class="r"><span>range</span><span class="num">' + f3(r[col.low]) + "–" + f3(r[col.high]) + "</span></div>" +
          '<div class="r"><span>missing labels found</span><span class="num">' + r[col.label_misses] + " of " + r[col.audited] + "</span></div>", evt);
      });
      grp.addEventListener("pointerleave", hideTip);
      grp.addEventListener("click", function () { audit.draw = k; renderAudit(); });
    });
    $("audit-caption").textContent = "Each row is one seeded draw of " + (audit.share === 1 ? "all frames (every draw is the same audit)" : pc(audit.share, 0) + " of the " + comma(D.scene.frames) + " frames") +
      ". A line entirely below the bar means the audit shows the PASS came from label errors. Click a row, or type a draw number below, for its numbers.";
    $("draw-title").textContent = "Draw " + audit.draw + (audit.share === 0.25 && audit.draw === D.scene.seed ? " (the demo's draw)" : "");
    $("draw-detail").textContent = drawText(rows[audit.draw], audit.draw);
    var pick = $("draw-pick");
    pick.max = n - 1;
    if (+pick.value !== audit.draw || pick.value === "") pick.value = audit.draw;
    $("audit-table").innerHTML = '<table><caption class="sr">Each seeded draw at ' + pc(audit.share, 0) + " of frames: missing labels found, corrected recall with its range, and what the audit shows</caption>" +
      "<thead><tr><th>Draw</th><th>Missing labels found</th><th>Corrected recall</th><th>Range</th><th>Result</th></tr></thead><tbody>" +
      rows.map(function (r, k) {
        return "<tr><td>" + k + "</td><td>" + r[col.label_misses] + " of " + comma(r[col.audited]) + "</td><td>" + f3(r[col.estimate]) + "</td><td>" +
          f3(r[col.low]) + "–" + f3(r[col.high]) + "</td><td>" + VERDICT[r[col.verdict]].label + "</td></tr>";
      }).join("") + "</tbody></table>";
  }
  // The chart's rows only take clicks; a typed draw number works from the keyboard and on a phone.
  $("draw-pick").addEventListener("input", function (e) {
    var k = +e.target.value, n = A.draws[pyKey(audit.share)].length;
    if (e.target.value !== "" && k === Math.floor(k) && k >= 0 && k < n) { audit.draw = k; renderAudit(); }
  });
  $("draw-pick").addEventListener("change", function (e) { e.target.value = audit.draw; });   // an unusable entry falls back to the shown draw
  renderAudit();
})();
