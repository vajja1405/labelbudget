/* labelbudget math for the interactive page: a line-by-line port of need.py, stats.py and
   pipeline.py. tests/test_site.py runs this file under node and checks every function
   against the Python package, so the page and the command line give the same answers. */
(function (root) {
  "use strict";

  // The overlap that flips each metric soonest: misses on model misses inflate recall,
  // and random misses deflate precision the most.
  var WORST_CASE_OVERLAP = { recall: 1.0, precision: 0.0 };

  function unit(name, value, lowOpen) {
    var ok = typeof value === "number" && (lowOpen ? value > 0 && value <= 1 : value >= 0 && value <= 1);
    if (!ok) throw new Error(name + " must be a number " + (lowOpen ? "above 0 and at most 1" : "between 0 and 1") + ", got " + value);
    return value;
  }

  /* stats.py: blindly re-labelled objects, all correct, that show the miss rate is <= maxRate. */
  function zeroFailureSampleSize(maxRate, confidence) {
    if (confidence === undefined) confidence = 0.95;
    if (!(maxRate > 0 && maxRate < 1)) throw new Error("max_rate must be strictly between 0 and 1");
    if (!(confidence > 0 && confidence < 1)) throw new Error("confidence must be strictly between 0 and 1");
    var logMiss = Math.log1p(-maxRate), logTarget = Math.log(1 - confidence);
    if (!isFinite(logTarget / logMiss)) throw new Error("max_rate " + maxRate + " is too small to size an audit");
    var n = Math.max(1, Math.ceil(logTarget / logMiss - 1e-9));
    while (n * logMiss > logTarget + 1e-12) n += 1;  // guard against float rounding
    return n;
  }

  /* need.py: the share of missing labels at which a check's verdict flips (null if it cannot). */
  function missBudget(metric, measured, minimum, overlap) {
    if (!Object.prototype.hasOwnProperty.call(WORST_CASE_OVERLAP, metric)) throw new Error("metric must be one of precision, recall, got " + metric);
    unit("measured", measured);
    unit("min", minimum);
    var o = overlap === null || overlap === undefined ? WORST_CASE_OVERLAP[metric] : overlap;
    unit("overlap", o);
    if (minimum <= 0) return null;  // a check with min 0 always passes
    var passes = measured >= minimum, direction, m;
    if (metric === "recall") {
      if (o === 0) return null;
      if (passes) { direction = "hidden"; m = (1 - minimum / measured) / o; }
      else { direction = "added"; m = (1 - measured / minimum) / o; }
    } else {
      if (o === 1) return null;
      if (passes) { direction = "added"; m = (measured - minimum) / (measured - o * minimum); }
      else { direction = "hidden"; m = (minimum - measured) / (minimum - o * measured); }
    }
    if (m >= 1) return null;
    return { metric: metric, measured: measured, minimum: minimum, overlap: o, direction: direction,
             missBudget: m, passes: passes, requiredLabelRecall: 1 - m };
  }

  function auditObjects(need, confidence) {
    if (need.missBudget <= 0) return null;  // no margin: no finite audit can show zero misses
    return zeroFailureSampleSize(need.missBudget, confidence === undefined ? 0.95 : confidence);
  }

  function auditFrames(need, objectsPerFrame, confidence) {
    var n = auditObjects(need, confidence);
    if (n === null || !(objectsPerFrame > 0)) return null;
    return Math.ceil(n / objectsPerFrame - 1e-9);
  }

  // Python's format(x, f".{d}f"). toFixed rounds an exact tie (15.625 to two places) up and Python rounds it to
  // the even digit. The exact ties at d places are the floats with x * 2^(d+1) an odd integer.
  function fixed(x, d) {
    var s = x.toFixed(d), twice = x * Math.pow(2, d + 1), last;
    if (Number.isInteger(twice) && Math.abs(twice) % 2 === 1) {
      last = s.charCodeAt(s.length - 1) - 48;
      if (last % 2 === 1) s = s.slice(0, -1) + (last - 1);
    }
    return s;
  }

  function pct(x) { return fixed(100 * x, 2) + "%"; }

  // Python's format(x, "g") for the plain values the page uses.
  function g(x) { return String(parseFloat(x.toPrecision(6))); }

  function whereMissesLand(overlap, short) {
    if (overlap === 1) return short ? "all misses on model misses" : "every missing label is an object the model also missed";
    if (overlap === 0) return short ? "random misses" : "missing labels fall at random";
    if (short) return "overlap " + g(overlap);
    return g(100 * overlap) + "% of missing labels go to objects the model also missed and the rest fall at random";
  }

  /* need.py explain(): the paragraphs the `need` command prints. */
  function explain(need, confidence, objectsPerFrame) {
    if (confidence === undefined) confidence = 0.95;
    var verdict = need.passes ? "PASS" : "FAIL";
    var effect = need.metric === "recall"
      ? "Label misses on objects the model also missed raise measured recall"
      : "Random label misses lower measured precision (the model's detections of unlabelled objects count as false positives)";
    var where = whereMissesLand(need.overlap) + (need.overlap === WORST_CASE_OVERLAP[need.metric] ? ", the worst case" : "");
    var n = auditObjects(need, confidence);
    if (n === null) {
      return [effect + ". No margin: the measured value sits on the bar, so any miss of this kind can flip the verdict (" + where + ")."];
    }
    var risk;
    if (need.direction === "hidden") {
      risk = "so label errors can produce a " + verdict + " like this one. It is wrong if more than " +
        pct(need.missBudget) + " of the slice's real objects are missing from the labels";
    } else {
      var other = need.passes ? "FAIL" : "PASS";
      risk = "so this " + verdict + " turns into a false " + other + " if more than " + pct(need.missBudget) +
        " of the slice's real objects are missing from the labels";
    }
    var frames = objectsPerFrame ? auditFrames(need, objectsPerFrame, confidence) : null;
    return [
      effect + ", " + risk + " (" + where + ").",
      "Label quality needed: label recall >= " + pct(need.requiredLabelRecall) + " in this slice.",
      "To show it: blindly re-label randomly chosen whole frames until " + n + " objects in the slice are covered" +
        (frames ? " (about " + frames + " frames)" : "") + ". Zero misses among them shows label recall >= " +
        pct(need.requiredLabelRecall) + " at " + g(100 * confidence) + "% confidence."
    ];
  }

  /* Expected metric values when a share m of the slice's objects is missing from the labels
     and a share o of the misses go to model misses (need.py's module docstring). */
  function closedRecall(r, o, m) { return r / (1 - o * m); }
  function closedPrecision(p, o, m) { return p * (1 - m) / (1 - o * m); }

  /* pipeline.py: the auto-label review planner. */
  function draftQ(trueRecall, autoRecall, shared) {
    var r = unit("true_recall", trueRecall);
    var k = 1 - unit("auto_recall", autoRecall, true);
    var s = unit("shared", shared);
    if (k <= 0) return null;
    var modelMisses = 1 - r;
    var ks = Math.min(s * k, modelMisses);
    var rest = k - ks;
    var atRandom = ks < 1 ? rest * (modelMisses - ks) / (1 - ks) : 0;
    return (ks + atRandom) / k;
  }

  function measuredRecall(trueRecall, missRate, q) {
    var r = unit("true_recall", trueRecall), m = unit("miss_rate", missRate);
    unit("q", q);
    if (m >= 1) throw new Error("miss_rate must be below 1: with no labels there is nothing to score");
    return (r - (1 - q) * m) / (1 - m);
  }

  function flipMissRate(trueRecall, q, minimum) {
    var r = unit("true_recall", trueRecall), t = unit("min", minimum);
    unit("q", q);
    if (r < t) {
      if (q <= 1 - r) return null;
      return (t - r) / (q + t - 1);
    }
    if (q >= 1 - r) return null;
    return (r - t) / (1 - q - t);
  }

  // pipeline.py's BAR_SLACK: rounding can put a measured recall that meets the bar exactly in the math a hair
  // below it, so a value this close to the bar counts as on it. Also kept within [0, 1].
  var BAR_SLACK = 1e-9;
  function onBar(value, minimum) {
    return Math.abs(value - minimum) <= BAR_SLACK ? minimum : Math.min(1, Math.max(0, value));
  }

  /* ReviewPlan: catchRate is the share of the draft's misses that review adds back (with hardRatio below 1,
     of the misses on objects the model found); review adds back hardRatio * catchRate of the draft's misses
     on objects the model also missed. */
  function reviewPlan(trueRecall, autoRecall, shared, catchRate, minimum, hardRatio) {
    if (hardRatio === undefined) hardRatio = 1;
    unit("true_recall", trueRecall);
    unit("auto_recall", autoRecall, true);
    unit("shared", shared);
    unit("catch", catchRate);
    unit("min", minimum);
    unit("hard_ratio", hardRatio);
    var k = 1 - autoRecall;
    var q0 = draftQ(trueRecall, autoRecall, shared);
    // [misses on model misses, misses on objects the model found] left after review, as shares
    function left(c) { return q0 === null ? [0, 0] : [q0 * k * (1 - hardRatio * c), (1 - q0) * k * (1 - c)]; }
    function measuredAt(c) { var l = left(c); return onBar((trueRecall - l[1]) / (1 - l[0] - l[1]), minimum); }
    var now = left(catchRate), missRate = now[0] + now[1], measured = measuredAt(catchRate);
    var trulyPasses = trueRecall >= minimum, rule;
    if (q0 === null) {
      rule = { kind: "nothing", value: null };
    } else {
      var right0 = (measuredAt(0) >= minimum) === trulyPasses, right1 = (measuredAt(1) >= minimum) === trulyPasses;
      if (right0 && right1) rule = { kind: "any", value: null };
      else if (!right0 && !right1) rule = { kind: "none", value: null };
      else {
        var start = left(0), slope = start[1] * (1 - minimum) - minimum * hardRatio * start[0];
        var c = slope ? (minimum * (1 - k) - trueRecall + start[1]) / slope : 0;
        rule = { kind: right1 ? "at_least" : "at_most", value: Math.min(1, Math.max(0, c)) };
      }
    }
    var minHardRatio = q0 === null || trulyPasses ? null : Math.max(0, 1 - (1 - trueRecall / minimum) / left(0)[0]);
    // min_shared(): the smallest `shared` at which this review ends in a wrong PASS (0 if even independent
    // blind spots do, null if no value does). Measured recall grows with `shared`.
    function passesAt(s) {
      var q = draftQ(trueRecall, autoRecall, s);
      var hard = q * k * (1 - hardRatio * catchRate), easy = (1 - q) * k * (1 - catchRate);
      return onBar((trueRecall - easy) / (1 - hard - easy), minimum) >= minimum;
    }
    var minShared = null;
    if (!trulyPasses && q0 !== null) {
      if (passesAt(0)) minShared = 0;
      else if (passesAt(1)) {
        var qStar = (minimum - trueRecall + k * (1 - catchRate) * (1 - minimum)) /
          (k * (1 - catchRate) + minimum * k * catchRate * (1 - hardRatio));
        minShared = Math.min(1, Math.max(0, (qStar - (1 - trueRecall)) / (trueRecall - k + qStar * k)));
      }
    }
    return {
      draftMissRate: k, draftQ: q0, q: missRate > 0 ? now[0] / missRate : null, missRate: missRate,
      labelRecall: 1 - missRate, measured: measured, trulyPasses: trulyPasses, seenPasses: measured >= minimum,
      catchRule: rule, minHardRatio: minHardRatio, minShared: minShared,
      ownerNeed: missBudget("recall", measured, minimum)
    };
  }

  var LB = {
    WORST_CASE_OVERLAP: WORST_CASE_OVERLAP, zeroFailureSampleSize: zeroFailureSampleSize,
    missBudget: missBudget, auditObjects: auditObjects, auditFrames: auditFrames, fixed: fixed, pct: pct,
    whereMissesLand: whereMissesLand, explain: explain, closedRecall: closedRecall,
    closedPrecision: closedPrecision, draftQ: draftQ, measuredRecall: measuredRecall,
    flipMissRate: flipMissRate, reviewPlan: reviewPlan
  };
  if (typeof module !== "undefined" && module.exports) module.exports = LB;
  else root.LB = LB;
})(this);
