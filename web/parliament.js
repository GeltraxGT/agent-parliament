"use strict";
/*
 * Agent Parliament — in-browser miniature.
 *
 * This is a genuine small implementation of the protocol in SPEC.md,
 * not a canned animation: members register with weights, agents
 * propose rules from observed metrics, evidence cites those metrics,
 * votes are tallied by registered weight under quorum + threshold,
 * laws supersede / are repealed / expire by sunset, and the shared
 * queueing system runs under whatever rules are in force.
 * Programmatic agents only. No LLM. No network. No external resources.
 */

var CLASSES = ["urgent", "normal", "bulk"];
var RULE_KEYS = [
  "rate_limit.urgent", "rate_limit.normal", "rate_limit.bulk",
  "priority.urgent", "priority.normal", "priority.bulk",
  "reserve.urgent"
];
var DEFAULT_RULES = {
  "priority.urgent": 3, "priority.normal": 2, "priority.bulk": 1,
  "reserve.urgent": 0.0
};
var FIXED_RULES = {
  "priority.urgent": 3, "priority.normal": 2, "priority.bulk": 1,
  "reserve.urgent": 0.2, "rate_limit.bulk": 14
};
var NO_RULES = {
  "priority.urgent": 1, "priority.normal": 1, "priority.bulk": 1,
  "reserve.urgent": 0.0
};
var MEMBERS = [
  { name: "urgent-advocate", role: "speaks for urgent traffic", weight: 1.0 },
  { name: "bulk-advocate", role: "speaks for bulk traffic", weight: 1.0 },
  { name: "fairness", role: "guards even completion across classes", weight: 1.1 },
  { name: "efficiency", role: "guards throughput, hates drops", weight: 1.0 },
  { name: "stability", role: "opposes churn, defends the status quo", weight: 0.9 }
];
var QUORUM = 0.6;
var THRESHOLD = 0.5;
var SESSION_EVERY = 25;
var CYCLE_TICKS = 200;

/* ---------- deterministic randomness + arrivals ---------- */

function mulberry32(seed) {
  var a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    var t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function poisson(rand, mean) {
  var limit = Math.exp(-mean);
  var k = 0;
  var p = 1;
  do { k += 1; p *= rand(); } while (p > limit);
  return k - 1;
}

function phaseAt(tick) {
  var t = ((tick % CYCLE_TICKS) + CYCLE_TICKS) % CYCLE_TICKS;
  if (t < 50) return { id: "normal", label: "normal load", capacity: 24,
    means: { urgent: 3, normal: 8, bulk: 6 } };
  if (t < 100) return { id: "flood", label: "bulk flood", capacity: 24,
    means: { urgent: 3, normal: 8, bulk: 24 } };
  if (t < 150) return { id: "surge", label: "urgent surge", capacity: 24,
    means: { urgent: 15, normal: 8, bulk: 6 } };
  return { id: "drop", label: "capacity drop (half capacity)", capacity: 12,
    means: { urgent: 3, normal: 8, bulk: 6 } };
}

/* One arrival stream, generated once and replayed identically in
 * every mode, so mode comparisons differ only in governance. */
function generateArrivals(seed, ticks) {
  var rand = mulberry32(seed);
  var stream = [];
  for (var tick = 0; tick < ticks; tick += 1) {
    var means = phaseAt(tick).means;
    var row = {};
    CLASSES.forEach(function (cls) { row[cls] = poisson(rand, means[cls]); });
    stream.push(row);
  }
  return stream;
}

/* ---------- the governed system ---------- */

function SharedSystem() {
  this.queues = {};
  this.arrived = {}; this.completed = {}; this.dropped = {};
  this.waitSum = {}; this.waitCount = {};
  var self = this;
  CLASSES.forEach(function (cls) {
    self.queues[cls] = { items: [], head: 0 };
    self.arrived[cls] = 0; self.completed[cls] = 0; self.dropped[cls] = 0;
    self.waitSum[cls] = 0; self.waitCount[cls] = 0;
  });
}
SharedSystem.prototype.queueLength = function (cls) {
  var q = this.queues[cls];
  return q.items.length - q.head;
};
/* Split `capacity` by priority weights (largest remainder), then
 * redistribute any share a class cannot use to backlogged classes:
 * the server is work-conserving and never idles over a backlog. */
SharedSystem.prototype.allocate = function (capacity, rules, alreadyServed) {
  var alloc = { urgent: 0, normal: 0, bulk: 0 };
  var remaining = capacity;
  var guard = 0;
  while (remaining > 0 && guard < 10) {
    guard += 1;
    var hungry = CLASSES.filter(function (cls) {
      return this.queueLength(cls) - alreadyServed[cls] - alloc[cls] > 0;
    }, this);
    if (hungry.length === 0) break;
    var totalWeight = hungry.reduce(function (s, cls) {
      return s + (rules["priority." + cls] || 1);
    }, 0);
    var shares = hungry.map(function (cls) {
      var exact = remaining * (rules["priority." + cls] || 1) / totalWeight;
      return { cls: cls, base: Math.floor(exact), frac: exact - Math.floor(exact) };
    });
    var handed = shares.reduce(function (s, x) { return s + x.base; }, 0);
    shares.sort(function (a, b) { return b.frac - a.frac; });
    for (var i = 0; handed < remaining && i < shares.length; i += 1) {
      shares[i].base += 1; handed += 1;
    }
    var used = 0;
    shares.forEach(function (x) {
      var room = this.queueLength(x.cls) - alreadyServed[x.cls] - alloc[x.cls];
      var give = Math.min(x.base, room);
      alloc[x.cls] += give; used += give;
    }, this);
    if (used === 0) break;
    remaining -= used;
  }
  return alloc;
};
SharedSystem.prototype.step = function (tick, arrivals, rules, capacity) {
  var self = this;
  var result = { admitted: {}, dropped: {}, completed: {}, waits: {} };
  CLASSES.forEach(function (cls) {
    var n = arrivals[cls] || 0;
    self.arrived[cls] += n;
    var limit = rules["rate_limit." + cls];
    var admit = (limit === undefined) ? n : Math.min(n, Math.floor(limit));
    for (var i = 0; i < admit; i += 1) self.queues[cls].items.push(tick);
    result.admitted[cls] = admit;
    result.dropped[cls] = n - admit;
    self.dropped[cls] += n - admit;
  });
  /* Reserve first: that fraction of capacity serves urgent before
   * the weighted split of what remains. */
  var served = { urgent: 0, normal: 0, bulk: 0 };
  var reserveSlots = Math.floor(capacity * (rules["reserve.urgent"] || 0));
  served.urgent = Math.min(reserveSlots, this.queueLength("urgent"));
  var split = this.allocate(capacity - served.urgent, rules, served);
  CLASSES.forEach(function (cls) { served[cls] += split[cls]; });
  CLASSES.forEach(function (cls) {
    var q = self.queues[cls];
    var waitTotal = 0;
    for (var i = 0; i < served[cls]; i += 1) {
      waitTotal += tick - q.items[q.head];
      q.head += 1;
    }
    if (q.head > 1024) { q.items = q.items.slice(q.head); q.head = 0; }
    result.completed[cls] = served[cls];
    result.waits[cls] = served[cls] ? waitTotal / served[cls] : null;
    self.completed[cls] += served[cls];
    self.waitSum[cls] += waitTotal;
    self.waitCount[cls] += served[cls];
  });
  return result;
};
SharedSystem.prototype.meanWait = function (cls) {
  return this.waitCount[cls] ? this.waitSum[cls] / this.waitCount[cls] : 0;
};
SharedSystem.prototype.completionRatio = function (cls) {
  return this.arrived[cls] ? this.completed[cls] / this.arrived[cls] : 1;
};

function jain(values) {
  if (!values.length) return 1;
  var sum = values.reduce(function (a, b) { return a + b; }, 0);
  var squares = values.reduce(function (a, b) { return a + b * b; }, 0);
  if (squares === 0) return 1;
  return (sum * sum) / (values.length * squares);
}

/* ---------- the parliament ---------- */

function validateRuleValue(key, value) {
  if (RULE_KEYS.indexOf(key) === -1) throw new Error("unknown rule key: " + key);
  if (typeof value !== "number" || !isFinite(value)) {
    throw new Error("rule value must be a finite number");
  }
  if (key.indexOf("rate_limit.") === 0 && value < 1) {
    throw new Error(key + " must be >= 1");
  }
  if (key.indexOf("priority.") === 0 && value <= 0) {
    throw new Error(key + " must be > 0");
  }
  if (key === "reserve.urgent" && (value < 0 || value > 0.9)) {
    throw new Error("reserve.urgent must be within 0..0.9");
  }
}

function Parliament(quorum, threshold) {
  this.quorum = quorum;
  this.threshold = threshold;
  this.members = {};       /* name -> registered weight */
  this.proposals = {};     /* id -> proposal record */
  this.laws = [];          /* every law ever enacted, in order */
  this.history = [];       /* ordered event log (strings for the UI) */
}
Parliament.prototype.registerMember = function (name, weight) {
  if (this.members[name] !== undefined) throw new Error("duplicate member: " + name);
  if (!(weight > 0)) throw new Error("member weight must be > 0");
  this.members[name] = weight;
};
Parliament.prototype.totalWeight = function () {
  var self = this;
  return Object.keys(this.members).reduce(function (s, n) {
    return s + self.members[n];
  }, 0);
};
Parliament.prototype.propose = function (p) {
  if (this.members[p.author] === undefined) throw new Error("author is not a member");
  if (this.proposals[p.id]) throw new Error("duplicate proposal id: " + p.id);
  if (!p.title) throw new Error("proposal needs a title");
  if (!(p.sunsetTicks > 0)) throw new Error("sunset_ticks must be > 0");
  validateRuleValue(p.key, p.value);
  p.action = p.action || "enact";
  p.status = "open";
  p.evidence = [];
  p.votes = {};            /* voter -> {choice, claimedWeight} */
  this.proposals[p.id] = p;
  this.history.push({ tick: p.tick, event: "proposal", id: p.id });
  return p;
};
Parliament.prototype.openProposal = function (id) {
  var p = this.proposals[id];
  if (!p) throw new Error("unknown proposal: " + id);
  if (p.status !== "open") throw new Error("proposal already decided: " + id);
  return p;
};
Parliament.prototype.submitEvidence = function (ev) {
  if (this.members[ev.author] === undefined) throw new Error("author is not a member");
  if (ev.stance !== "support" && ev.stance !== "oppose") throw new Error("bad stance");
  if (!ev.metric) throw new Error("evidence must cite a metric");
  if (ev.strength < 0 || ev.strength > 1) throw new Error("strength must be in [0,1]");
  var p = this.openProposal(ev.proposalId);
  p.evidence.push(ev);
  this.history.push({ tick: ev.tick, event: "evidence", id: ev.proposalId });
};
Parliament.prototype.debateScore = function (id) {
  var p = this.proposals[id];
  if (!p) throw new Error("unknown proposal: " + id);
  return p.evidence.reduce(function (s, ev) {
    return s + (ev.stance === "support" ? ev.strength : -ev.strength);
  }, 0);
};
Parliament.prototype.castVote = function (vote) {
  if (this.members[vote.voter] === undefined) throw new Error("voter is not a member");
  if (["yes", "no", "abstain"].indexOf(vote.choice) === -1) throw new Error("bad choice");
  var p = this.openProposal(vote.proposalId);
  if (p.votes[vote.voter]) throw new Error("duplicate vote from " + vote.voter);
  /* vote.weight is advisory and deliberately stored but never counted:
   * the tally uses registered weight only (anti-spoofing, SPEC §10). */
  p.votes[vote.voter] = { choice: vote.choice, claimedWeight: vote.weight || 1 };
  this.history.push({ tick: vote.tick, event: "vote", id: vote.proposalId });
};
Parliament.prototype.expireLaws = function (tick) {
  var expired = [];
  this.laws.forEach(function (law) {
    if (law.status === "active" && law.expiresTick <= tick) {
      law.status = "expired";
      expired.push(law);
      this.history.push({ tick: tick, event: "expired", id: law.id });
    }
  }, this);
  return expired;
};
Parliament.prototype.activeLaws = function (tick) {
  this.expireLaws(tick);
  return this.laws.filter(function (law) { return law.status === "active"; });
};
Parliament.prototype.currentRules = function (tick) {
  var rules = {};
  Object.keys(DEFAULT_RULES).forEach(function (k) { rules[k] = DEFAULT_RULES[k]; });
  this.activeLaws(tick).forEach(function (law) { rules[law.key] = law.value; });
  return rules;
};
Parliament.prototype.closeVote = function (id, tick) {
  var p = this.openProposal(id);
  var yes = 0, no = 0, abstain = 0;
  Object.keys(p.votes).forEach(function (voter) {
    var w = this.members[voter]; /* registered weight, never claimed */
    var choice = p.votes[voter].choice;
    if (choice === "yes") yes += w;
    else if (choice === "no") no += w;
    else abstain += w;
  }, this);
  var total = this.totalWeight();
  var participation = total ? (yes + no + abstain) / total : 0;
  var verdict = { yes: yes, no: no, abstain: abstain, participation: participation,
    quorumMet: participation >= this.quorum, passed: false, law: null, reason: "" };
  if (!verdict.quorumMet) {
    verdict.reason = "failed for lack of quorum";
  } else if (yes + no === 0) {
    verdict.reason = "failed: no decisive votes (everyone abstained)";
  } else if (yes / (yes + no) > this.threshold) {
    verdict.passed = true;
    verdict.reason = "passed";
  } else {
    verdict.reason = "rejected: yes did not exceed the threshold of decisive weight";
  }
  if (!verdict.passed) {
    p.status = "rejected";
    this.history.push({ tick: tick, event: "rejected", id: id });
    return verdict;
  }
  if (p.action === "repeal") {
    p.status = "repealed";
    var target = null;
    this.activeLaws(tick).forEach(function (law) {
      if (law.key === p.key) target = law;
    });
    if (target) {
      target.status = "repealed";
      verdict.law = target;
      this.history.push({ tick: tick, event: "repealed", id: target.id });
    } else {
      this.history.push({ tick: tick, event: "repealed", id: id });
    }
    return verdict;
  }
  p.status = "enacted";
  this.activeLaws(tick).forEach(function (law) {
    if (law.key === p.key) {
      law.status = "superseded";
      this.history.push({ tick: tick, event: "superseded", id: law.id });
    }
  }, this);
  var law = {
    id: p.id, key: p.key, value: p.value, author: p.author, title: p.title,
    enactedTick: tick, expiresTick: tick + p.sunsetTicks, status: "active",
    votesFor: yes, votesAgainst: no
  };
  this.laws.push(law);
  verdict.law = law;
  this.history.push({ tick: tick, event: "enacted", id: id });
  return verdict;
};

/* ---------- programmatic agents ---------- */

function fmt(x, digits) {
  return Number(x).toFixed(digits === undefined ? 2 : digits);
}

/* Metrics over the window since the last session. */
function windowMetrics(sim) {
  var w = sim.window;
  function ratio(cls) { return w.arrived[cls] ? w.completed[cls] / w.arrived[cls] : 1; }
  function wait(cls) { return w.waitCount[cls] ? w.waitSum[cls] / w.waitCount[cls] : 0; }
  var arrived = CLASSES.reduce(function (s, c) { return s + w.arrived[c]; }, 0);
  var dropped = CLASSES.reduce(function (s, c) { return s + w.dropped[c]; }, 0);
  return {
    urgentWait: wait("urgent"), normalWait: wait("normal"), bulkWait: wait("bulk"),
    urgentRatio: ratio("urgent"), normalRatio: ratio("normal"), bulkRatio: ratio("bulk"),
    dropRatio: arrived ? dropped / arrived : 0,
    fairness: jain([ratio("urgent"), ratio("normal"), ratio("bulk")]),
    queues: {
      urgent: sim.system.queueLength("urgent"),
      normal: sim.system.queueLength("normal"),
      bulk: sim.system.queueLength("bulk")
    }
  };
}

var proposalCounter = 0;
function draft(author, title, key, value, rationale, tick, urgency, action, sunset) {
  proposalCounter += 1;
  return {
    id: "p" + proposalCounter, author: author, title: title, key: key,
    value: value, rationale: rationale, tick: tick, urgency: urgency,
    action: action || "enact", sunsetTicks: sunset || 100
  };
}

/* Each agent looks at the same observed metrics and proposes only
 * when its constituency is actually hurting. Deterministic. */
function maybePropose(name, m, rules, tick, parliament) {
  var reserve = rules["reserve.urgent"] || 0;
  var bulkLimit = rules["rate_limit.bulk"];
  if (name === "urgent-advocate") {
    if (m.urgentWait > 1.1 && reserve < 0.45) {
      return draft(name, "Reserve capacity for urgent first", "reserve.urgent",
        Math.min(0.45, Math.round((reserve + 0.2) * 100) / 100),
        "Urgent mean wait is " + fmt(m.urgentWait, 1) + " ticks; reserve more capacity for urgent before the weighted split.",
        tick, m.urgentWait * 1.6);
    }
    if (m.urgentWait > 0.8 && (bulkLimit === undefined || bulkLimit > 12)) {
      return draft(name, "Cap bulk admissions", "rate_limit.bulk", 12,
        "Urgent mean wait is " + fmt(m.urgentWait, 1) + " ticks while bulk queue holds " +
        m.queues.bulk + " requests; cap bulk admissions at 12 per tick.",
        tick, m.urgentWait - 0.5);
    }
  }
  if (name === "bulk-advocate") {
    if (m.bulkRatio < 0.55 && m.urgentWait < 2.5 && (rules["priority.bulk"] || 1) < 4) {
      return draft(name, "Raise bulk priority weight", "priority.bulk",
        (rules["priority.bulk"] || 1) + 1,
        "Bulk completion ratio is " + fmt(m.bulkRatio) + "; bulk is starving and needs a larger service share.",
        tick, (0.55 - m.bulkRatio) * 6);
    }
    if (bulkLimit !== undefined && m.bulkRatio < 0.45 && m.urgentWait < 1.5) {
      return draft(name, "Loosen the bulk rate limit", "rate_limit.bulk", bulkLimit + 8,
        "Bulk completion ratio is " + fmt(m.bulkRatio) + " under a rate limit of " +
        bulkLimit + "; admit more bulk per tick.",
        tick, 1.2);
    }
  }
  if (name === "fairness") {
    if (m.fairness < 0.82) {
      var ratios = { urgent: m.urgentRatio, normal: m.normalRatio, bulk: m.bulkRatio };
      var worst = CLASSES.slice().sort(function (a, b) { return ratios[a] - ratios[b]; })[0];
      if ((rules["priority." + worst] || 1) < 5) {
        return draft(name, "Lift the worst-served class (" + worst + ")",
          "priority." + worst, (rules["priority." + worst] || 1) + 1,
          "Fairness index is " + fmt(m.fairness) + " and " + worst +
          " completes only " + fmt(ratios[worst]) + " of arrivals; raise its priority weight.",
          tick, (0.82 - m.fairness) * 8);
      }
    }
  }
  if (name === "efficiency") {
    var totalQueue = m.queues.urgent + m.queues.normal + m.queues.bulk;
    if (totalQueue > 180 && (bulkLimit === undefined || bulkLimit > 10)) {
      return draft(name, "Shed bulk load at admission", "rate_limit.bulk", 10,
        "Total queue is " + totalQueue + " requests; shedding bulk at admission beats queueing work that waits hundreds of ticks.",
        tick, totalQueue / 120);
    }
    if (m.dropRatio > 0.22 && (bulkLimit === undefined || bulkLimit > 10)) {
      return draft(name, "Shed bulk load at admission", "rate_limit.bulk", 10,
        "Drop ratio is " + fmt(m.dropRatio) + "; shedding bulk at admission beats queueing work that never completes.",
        tick, m.dropRatio * 5);
    }
    if (m.normalWait > 4 && (rules["priority.normal"] || 2) < 5) {
      return draft(name, "Raise normal priority weight", "priority.normal",
        (rules["priority.normal"] || 2) + 1,
        "Normal mean wait is " + fmt(m.normalWait, 1) + " ticks; normal traffic is the throughput backbone.",
        tick, m.normalWait / 3);
    }
  }
  if (name === "stability") {
    var recent = parliament.laws.filter(function (law) {
      return law.enactedTick > tick - 60;
    });
    var active = parliament.activeLaws(tick);
    if (recent.length >= 3 && active.length) {
      var newest = active[active.length - 1];
      return draft(name, "Repeal the newest law (" + newest.key + ")", newest.key,
        newest.value,
        recent.length + " laws enacted in 60 ticks is churn; repeal the newest and let the system settle.",
        tick, 1.0, "repeal");
    }
    var expiring = active.filter(function (law) {
      return law.expiresTick - tick <= 30;
    })[0];
    if (expiring && m.fairness > 0.85 && m.urgentWait < 2.5) {
      return draft(name, "Re-enact " + expiring.key + " before it sunsets",
        expiring.key, expiring.value,
        "The " + expiring.key + " law sunsets at tick " + expiring.expiresTick +
        " while fairness is " + fmt(m.fairness) + "; conditions say keep it, with a longer sunset.",
        tick, 0.8, "enact", 150);
    }
  }
  return null;
}

/* Constituency scoring: returns a vote choice plus evidence citing a
 * real observed metric. The author always supports its own proposal. */
function evaluate(name, proposal, m, rules) {
  function ev(stance, metric, observed, strength, note) {
    return { stance: stance, metric: metric, observed: observed,
      strength: Math.max(0.05, Math.min(1, strength)), note: note };
  }
  if (proposal.author === name) {
    return { choice: "yes",
      evidence: ev("support", "urgent_mean_wait", m.urgentWait, 0.8,
        "Author: " + proposal.rationale) };
  }
  var key = proposal.key;
  var current = rules[key];
  var raising = current === undefined || proposal.value > current;
  if (name === "urgent-advocate") {
    if (proposal.action === "repeal" && key === "reserve.urgent") {
      return { choice: "no", evidence: ev("oppose", "urgent_mean_wait", m.urgentWait, 0.7,
        "Repealing the urgent reserve while urgent wait is " + fmt(m.urgentWait, 1) + " ticks hurts urgent first.") };
    }
    if (key === "reserve.urgent" && raising) {
      return { choice: "yes", evidence: ev("support", "urgent_mean_wait", m.urgentWait, 0.75,
        "Urgent wait " + fmt(m.urgentWait, 1) + " ticks justifies a larger reserve.") };
    }
    if (key === "rate_limit.bulk" && !raising) {
      return { choice: "yes", evidence: ev("support", "bulk_queue_length", m.queues.bulk, 0.6,
        "Bulk queue holds " + m.queues.bulk + "; capping admissions protects urgent.") };
    }
    if (key === "priority.bulk" && raising && m.urgentWait > 2) {
      return { choice: "no", evidence: ev("oppose", "urgent_mean_wait", m.urgentWait, 0.65,
        "Raising bulk share while urgent wait is " + fmt(m.urgentWait, 1) + " ticks is backwards.") };
    }
    return { choice: "abstain", evidence: null };
  }
  if (name === "bulk-advocate") {
    if (key === "priority.bulk" && raising) {
      return { choice: "yes", evidence: ev("support", "bulk_completion_ratio", m.bulkRatio, 0.75,
        "Bulk completes only " + fmt(m.bulkRatio) + " of arrivals.") };
    }
    if (key === "rate_limit.bulk" && raising) {
      return { choice: "yes", evidence: ev("support", "bulk_completion_ratio", m.bulkRatio, 0.6,
        "A looser bulk limit lifts a completion ratio of " + fmt(m.bulkRatio) + ".") };
    }
    if (key === "reserve.urgent" && proposal.value > 0.3) {
      return { choice: "no", evidence: ev("oppose", "bulk_completion_ratio", m.bulkRatio, 0.65,
        "Reserve above 0.3 starves bulk, already at " + fmt(m.bulkRatio) + " completion.") };
    }
    if (key === "rate_limit.bulk" && !raising) {
      return { choice: "no", evidence: ev("oppose", "bulk_completion_ratio", m.bulkRatio, 0.6,
        "Capping bulk admissions drops work bulk could have finished; ratio is " + fmt(m.bulkRatio) + ".") };
    }
    return { choice: "abstain", evidence: null };
  }
  if (name === "fairness") {
    var ratiosNow = { urgent: m.urgentRatio, normal: m.normalRatio, bulk: m.bulkRatio };
    var worstNow = CLASSES.slice().sort(function (a, b) { return ratiosNow[a] - ratiosNow[b]; })[0];
    if (m.fairness < 0.85 && key === "priority." + worstNow && raising) {
      return { choice: "yes", evidence: ev("support", "fairness_jain", m.fairness, 0.7,
        "Fairness index " + fmt(m.fairness) + " is uneven; lifting a class share helps.") };
    }
    if (key === "reserve.urgent" && proposal.value > 0.45) {
      return { choice: "no", evidence: ev("oppose", "fairness_jain", m.fairness, 0.6,
        "A reserve above 0.35 is capture by one class; fairness is " + fmt(m.fairness) + ".") };
    }
    if (key === "rate_limit.bulk" && !raising && m.bulkRatio < 0.5) {
      return { choice: "no", evidence: ev("oppose", "bulk_completion_ratio", m.bulkRatio, 0.55,
        "Bulk already completes only " + fmt(m.bulkRatio) + "; do not cap it further.") };
    }
    if (proposal.action === "repeal") {
      return { choice: "abstain", evidence: null };
    }
    return { choice: "abstain", evidence: null };
  }
  if (name === "efficiency") {
    if (key.indexOf("rate_limit.") === 0 && !raising && m.dropRatio > 0.15) {
      return { choice: "yes", evidence: ev("support", "drop_ratio", m.dropRatio, 0.7,
        "Drop ratio " + fmt(m.dropRatio) + " means admitted work is wasted; shed earlier.") };
    }
    if (key === "reserve.urgent" && proposal.value <= 0.35) {
      return { choice: "yes", evidence: ev("support", "urgent_mean_wait", m.urgentWait, 0.5,
        "A moderate reserve cuts urgent wait (" + fmt(m.urgentWait, 1) + " ticks) cheaply.") };
    }
    if (key === "priority.bulk" && raising && (m.urgentWait > 1.5 || m.queues.bulk > 120)) {
      return { choice: "no", evidence: ev("oppose", "urgent_mean_wait", m.urgentWait, 0.55,
        "Raising bulk share while urgent wait is " + fmt(m.urgentWait, 1) + " ticks wastes capacity on the backlog.") };
    }
    if (key.indexOf("priority.") === 0 && raising) {
      return { choice: "yes", evidence: ev("support", "normal_mean_wait", m.normalWait, 0.45,
        "Rebalancing shares toward backlog improves throughput; normal wait is " + fmt(m.normalWait, 1) + " ticks.") };
    }
    return { choice: "abstain", evidence: null };
  }
  /* stability: change must earn it */
  if (proposal.action === "repeal") {
    return { choice: "yes", evidence: ev("support", "fairness_jain", m.fairness, 0.55,
      "Repeal reduces churn; the system can settle under defaults.") };
  }
  if (current !== undefined && proposal.value === current) {
    return { choice: "yes", evidence: ev("support", "fairness_jain", m.fairness, 0.5,
      "Re-enacting the same value is continuity, not churn.") };
  }
  if (m.urgentWait > 4 || m.fairness < 0.7) {
    return { choice: "yes", evidence: ev("support", "urgent_mean_wait", m.urgentWait, 0.5,
      "Conditions are bad enough (urgent wait " + fmt(m.urgentWait, 1) +
      " ticks, fairness " + fmt(m.fairness) + ") that change is warranted.") };
  }
  return { choice: "no", evidence: ev("oppose", "fairness_jain", m.fairness, 0.45,
    "Fairness " + fmt(m.fairness) + " and urgent wait " + fmt(m.urgentWait, 1) +
    " ticks do not justify another rule change yet.") };
}

/* ---------- simulation (one mode, replayable) ---------- */

function Simulation(mode, arrivals) {
  this.mode = mode;
  this.arrivals = arrivals;
  this.tick = 0;
  this.system = new SharedSystem();
  this.parliament = null;
  if (mode === "legislated") {
    this.parliament = new Parliament(QUORUM, THRESHOLD);
    var self = this;
    MEMBERS.forEach(function (member) {
      self.parliament.registerMember(member.name, member.weight);
    });
  }
  this.lastSession = null;
  this.log = [];
  this.resetWindow();
}
Simulation.prototype.resetWindow = function () {
  this.window = { arrived: {}, completed: {}, dropped: {}, waitSum: {}, waitCount: {} };
  var self = this;
  CLASSES.forEach(function (cls) {
    self.window.arrived[cls] = 0; self.window.completed[cls] = 0;
    self.window.dropped[cls] = 0; self.window.waitSum[cls] = 0;
    self.window.waitCount[cls] = 0;
  });
};
Simulation.prototype.rules = function () {
  if (this.mode === "fixed") return FIXED_RULES;
  if (this.mode === "no_rules") return NO_RULES;
  return this.parliament.currentRules(this.tick);
};
Simulation.prototype.step = function () {
  this.tick += 1;
  var phase = phaseAt(this.tick);
  var arrivals = this.arrivals[(this.tick - 1) % this.arrivals.length];
  var expired = [];
  if (this.parliament) expired = this.parliament.expireLaws(this.tick);
  var self = this;
  expired.forEach(function (law) {
    self.log.push("Tick " + self.tick + ": law " + law.key + " = " + law.value +
      " expired by sunset; the key reverts to its default.");
  });
  var before = {};
  CLASSES.forEach(function (cls) {
    before[cls] = { waitSum: self.system.waitSum[cls], waitCount: self.system.waitCount[cls] };
  });
  var result = this.system.step(this.tick, arrivals, this.rules(), phase.capacity);
  CLASSES.forEach(function (cls) {
    self.window.arrived[cls] += arrivals[cls] || 0;
    self.window.completed[cls] += result.completed[cls];
    self.window.dropped[cls] += result.dropped[cls];
    self.window.waitSum[cls] += self.system.waitSum[cls] - before[cls].waitSum;
    self.window.waitCount[cls] += self.system.waitCount[cls] - before[cls].waitCount;
  });
  if (this.mode === "legislated" && this.tick % SESSION_EVERY === 0) {
    this.holdSession();
  }
  return result;
};
/* One session: agents may each draft a proposal from observed
 * metrics; up to three most urgent drafts are taken up in turn,
 * each debated with evidence, voted on by all five seats, and
 * closed under quorum + threshold. */
Simulation.prototype.holdSession = function () {
  var m = windowMetrics(this);
  var rules = this.rules();
  var drafts = [];
  var self = this;
  MEMBERS.forEach(function (member) {
    var d = maybePropose(member.name, m, rules, self.tick, self.parliament);
    if (d) drafts.push(d);
  });
  this.resetWindow();
  if (!drafts.length) {
    this.log.push("Tick " + this.tick + ": session sat; no member proposed — " +
      "conditions did not justify a rule change.");
    this.lastSession = { tick: this.tick, proposal: null,
      verdictText: "Session sat at tick " + this.tick + "; no proposal was made." };
    return;
  }
  drafts.sort(function (a, b) { return b.urgency - a.urgency; });
  var session = this;
  drafts.slice(0, 3).forEach(function (draftProposal) {
    session.decideProposal(draftProposal, m);
  });
};
Simulation.prototype.decideProposal = function (draftProposal, m) {
  var rules = this.rules();
  var self = this;
  var proposal = this.parliament.propose(draftProposal);
  var votes = {};
  MEMBERS.forEach(function (member) {
    var judgement = evaluate(member.name, proposal, m, rules);
    if (judgement.evidence) {
      self.parliament.submitEvidence({
        id: proposal.id + "-ev-" + member.name, author: member.name,
        proposalId: proposal.id, stance: judgement.evidence.stance,
        metric: judgement.evidence.metric, observed: judgement.evidence.observed,
        strength: judgement.evidence.strength, note: judgement.evidence.note,
        tick: self.tick
      });
    }
    self.parliament.castVote({
      voter: member.name, proposalId: proposal.id,
      choice: judgement.choice, weight: 1, tick: self.tick
    });
    votes[member.name] = judgement.choice;
  });
  var verdict = this.parliament.closeVote(proposal.id, this.tick);
  var score = this.parliament.debateScore(proposal.id);
  var verdictText;
  if (verdict.passed && proposal.action === "repeal") {
    verdictText = "Passed: repeal of " + proposal.key + " enacted" +
      (verdict.law ? "; the active law is repealed." : "; no active law existed to repeal.");
  } else if (verdict.passed) {
    verdictText = "Passed and enacted: " + proposal.key + " = " + proposal.value +
      " until sunset at tick " + verdict.law.expiresTick + ".";
  } else {
    verdictText = "Not enacted: the proposal " + verdict.reason + ".";
  }
  this.log.push("Tick " + this.tick + " session: " + proposal.author + " proposed " +
    proposal.key + " = " + proposal.value + " (" + proposal.action + ", sunset " +
    proposal.sunsetTicks + " ticks). Debate score " + fmt(score) + ". " + verdictText);
  this.lastSession = {
    tick: this.tick, proposal: proposal, votes: votes, verdict: verdict,
    debateScore: score, verdictText: verdictText
  };
};
Simulation.prototype.summary = function () {
  var self = this;
  var completed = CLASSES.reduce(function (s, c) { return s + self.system.completed[c]; }, 0);
  var dropped = CLASSES.reduce(function (s, c) { return s + self.system.dropped[c]; }, 0);
  return {
    mode: this.mode, ticks: this.tick, completed: completed, dropped: dropped,
    urgentMeanWait: this.system.meanWait("urgent"),
    fairness: jain(CLASSES.map(function (c) { return self.system.completionRatio(c); })),
    lawsEnacted: this.parliament ? this.parliament.laws.length : 0
  };
};

function runComparison(seed) {
  var arrivals = generateArrivals(seed, 400);
  return ["legislated", "fixed", "no_rules"].map(function (mode) {
    var sim = new Simulation(mode, arrivals);
    for (var i = 0; i < 400; i += 1) sim.step();
    return sim.summary();
  });
}

/* ---------- browser UI ---------- */

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, function (ch) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
  });
}

function initUi() {
  var seed = 42;
  var arrivals = generateArrivals(seed, 400);
  var mode = "legislated";
  var sim = new Simulation(mode, arrivals);
  var timer = null;
  var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  var el = {};
  ["loading", "stat-tick", "stat-phase", "stat-mode", "stat-capacity", "stat-status",
   "seats", "proposal-card", "evidence-for", "evidence-against",
   "tally-yes", "tally-no", "tally-abstain",
   "tally-yes-num", "tally-no-num", "tally-abstain-num", "tally-verdict",
   "metrics-body", "queue-bars", "stat-fairness", "stat-rules",
   "comparison-body", "law-book", "session-log",
   "btn-step", "btn-play", "btn-reset"].forEach(function (id) {
    el[id] = document.getElementById(id);
  });

  el.seats.innerHTML = MEMBERS.map(function (member) {
    return '<article class="seat" id="seat-' + member.name + '">' +
      '<p class="seat-name">' + escapeHtml(member.name) + "</p>" +
      '<p class="seat-role">' + escapeHtml(member.role) + "</p>" +
      '<p class="seat-weight">Registered weight ' + fmt(member.weight, 1) + "</p>" +
      '<p class="seat-vote">Last vote: <span class="vote-word vote-none">not yet voted</span></p>' +
      "</article>";
  }).join("");

  el["queue-bars"].innerHTML = CLASSES.map(function (cls) {
    return '<div class="queue-row"><span>' + cls + '</span>' +
      '<div class="queue-track"><div class="queue-fill queue-' + cls +
      '" id="queue-' + cls + '"></div></div>' +
      '<span id="queue-num-' + cls + '">0</span></div>';
  }).join("");

  var modeNames = { legislated: "legislated", fixed: "fixed rules", no_rules: "no rules" };

  function fairnessWords(value) {
    if (value >= 0.98) return "perfectly even";
    if (value >= 0.9) return "fairly even";
    if (value >= 0.75) return "uneven";
    return "badly uneven — one class is being starved";
  }

  function render() {
    var phase = phaseAt(sim.tick);
    el["stat-tick"].textContent = String(sim.tick);
    el["stat-phase"].textContent = phase.label;
    el["stat-mode"].textContent = modeNames[mode];
    el["stat-capacity"].textContent = phase.capacity + " / tick";

    var session = sim.lastSession;
    MEMBERS.forEach(function (member) {
      var seat = document.getElementById("seat-" + member.name);
      var word = seat.querySelector(".vote-word");
      var choice = session && session.votes ? session.votes[member.name] : null;
      word.textContent = choice || "not yet voted";
      word.className = "vote-word " + (choice ? "vote-" + choice : "vote-none");
      seat.classList.toggle("is-author",
        !!(session && session.proposal && session.proposal.author === member.name));
    });

    if (session && session.proposal) {
      var p = session.proposal;
      el["proposal-card"].innerHTML =
        '<p class="proposal-title">' + escapeHtml(p.title) + "</p>" +
        '<p class="proposal-meta">Proposed by ' + escapeHtml(p.author) +
        " at tick " + p.tick + " · action: " + escapeHtml(p.action) +
        " · sunset " + p.sunsetTicks + " ticks · status: " + escapeHtml(p.status) +
        " · debate score " + fmt(session.debateScore) + "</p>" +
        '<p class="proposal-rule">' + escapeHtml(p.key) + " = " + p.value + "</p>" +
        '<p class="proposal-rationale">' + escapeHtml(p.rationale) + "</p>";
      var forList = p.evidence.filter(function (e) { return e.stance === "support"; });
      var againstList = p.evidence.filter(function (e) { return e.stance === "oppose"; });
      function evidenceHtml(list, emptyText) {
        if (!list.length) return "<li>" + emptyText + "</li>";
        return list.map(function (e) {
          return "<li><strong>" + escapeHtml(e.author) + "</strong> — " +
            escapeHtml(e.note) + ' <span class="evidence-metric">[' +
            escapeHtml(e.metric) + " = " + fmt(e.observed) +
            ", strength " + fmt(e.strength) + "]</span></li>";
        }).join("");
      }
      el["evidence-for"].innerHTML = evidenceHtml(forList, "No supporting evidence submitted.");
      el["evidence-against"].innerHTML = evidenceHtml(againstList, "No opposing evidence submitted.");
      var v = session.verdict;
      var total = MEMBERS.reduce(function (s, m) { return s + m.weight; }, 0);
      el["tally-yes"].style.width = (100 * v.yes / total) + "%";
      el["tally-no"].style.width = (100 * v.no / total) + "%";
      el["tally-abstain"].style.width = (100 * v.abstain / total) + "%";
      el["tally-yes-num"].textContent = fmt(v.yes, 1);
      el["tally-no-num"].textContent = fmt(v.no, 1);
      el["tally-abstain-num"].textContent = fmt(v.abstain, 1);
      el["tally-verdict"].textContent = session.verdictText +
        " Quorum " + (v.quorumMet ? "met" : "not met") + " (" +
        fmt(v.participation * 100, 0) + "% of registered weight voted; 60% required).";
    } else if (mode !== "legislated") {
      el["proposal-card"].innerHTML = '<p class="empty-note">The parliament is not sitting in ' +
        modeNames[mode] + " mode — rules are " +
        (mode === "fixed" ? "hand-tuned and held constant." : "absent: equal priorities, no limits, no reserve.") +
        " Switch to legislated to watch proposals, debate, and votes.</p>";
      el["evidence-for"].innerHTML = "<li>No debate in this mode.</li>";
      el["evidence-against"].innerHTML = "<li>No debate in this mode.</li>";
      el["tally-verdict"].textContent = "No vote: governance is switched off in this mode.";
    }

    el["metrics-body"].innerHTML = CLASSES.map(function (cls) {
      return "<tr><td><span class=\"class-dot dot-" + cls + '"></span>' + cls + "</td>" +
        "<td>" + sim.system.queueLength(cls) + "</td>" +
        "<td>" + fmt(sim.system.meanWait(cls), 1) + " ticks</td>" +
        "<td>" + sim.system.completed[cls] + "</td>" +
        "<td>" + sim.system.dropped[cls] + "</td></tr>";
    }).join("");
    CLASSES.forEach(function (cls) {
      var q = sim.system.queueLength(cls);
      document.getElementById("queue-" + cls).style.width =
        Math.min(100, q / 3) + "%";
      document.getElementById("queue-num-" + cls).textContent = String(q);
    });
    var fairness = jain(CLASSES.map(function (c) {
      return sim.system.completionRatio(c);
    }));
    el["stat-fairness"].textContent = fmt(fairness) + " — " + fairnessWords(fairness);
    var rules = sim.rules();
    el["stat-rules"].textContent = RULE_KEYS.filter(function (k) {
      return rules[k] !== undefined;
    }).map(function (k) { return k + " = " + rules[k]; }).join(", ") +
      (mode === "legislated" ? " (defaults plus active laws)" : "");

    if (sim.parliament && sim.parliament.laws.length) {
      var laws = sim.parliament.laws.slice(-8).reverse();
      el["law-book"].innerHTML = laws.map(function (law) {
        var remaining = Math.max(0, law.expiresTick - sim.tick);
        var span = Math.max(1, law.expiresTick - law.enactedTick);
        var pct = law.status === "active" ? Math.round(100 * remaining / span) : 0;
        var words = law.status === "active"
          ? "Active — sunsets in " + remaining + " ticks (at tick " + law.expiresTick +
            ") unless re-proposed and re-passed."
          : "Status: " + law.status + " (enacted tick " + law.enactedTick +
            ", would have sunset at tick " + law.expiresTick + ").";
        return '<article class="law' + (law.status === "active" ? "" : " is-dead") + '">' +
          '<p class="law-title">' + escapeHtml(law.title) + "</p>" +
          '<p class="law-meta"><span class="law-rule">' + escapeHtml(law.key) +
          " = " + law.value + "</span> · by " + escapeHtml(law.author) +
          " · enacted tick " + law.enactedTick + " · votes " +
          fmt(law.votesFor, 1) + " for, " + fmt(law.votesAgainst, 1) + " against</p>" +
          '<div class="sunset-track" aria-hidden="true"><div class="sunset-fill" style="width:' +
          pct + '%"></div></div>' +
          '<p class="sunset-words">' + escapeHtml(words) + "</p></article>";
      }).join("");
    } else {
      el["law-book"].innerHTML = '<p class="empty-note">' +
        (mode === "legislated"
          ? "No laws enacted yet. The first session sits at tick 25."
          : "No law book in this mode — nothing is legislated, so nothing sunsets.") +
        "</p>";
    }

    el["session-log"].innerHTML = sim.log.slice(-30).map(function (line) {
      return "<li>" + escapeHtml(line) + "</li>";
    }).join("");
    el["session-log"].scrollTop = el["session-log"].scrollHeight;
  }

  function setStatus(text) { el["stat-status"].textContent = text; }

  function stepOnce() {
    var logBefore = sim.log.length;
    sim.step();
    if (sim.log.length > logBefore) {
      setStatus(sim.log[sim.log.length - 1]);
    } else if (mode === "legislated") {
      var next = SESSION_EVERY - (sim.tick % SESSION_EVERY);
      setStatus("Tick " + sim.tick + ", " + phaseAt(sim.tick).label +
        ". Next session in " + next + " ticks.");
    } else {
      setStatus("Tick " + sim.tick + ", " + phaseAt(sim.tick).label +
        ", running under " + modeNames[mode] + ".");
    }
    render();
  }

  function stopPlaying() {
    if (timer !== null) { window.clearInterval(timer); timer = null; }
    el["btn-play"].textContent = "Play";
    el["btn-play"].setAttribute("aria-pressed", "false");
  }
  function togglePlay() {
    if (timer !== null) { stopPlaying(); setStatus("Paused at tick " + sim.tick + "."); return; }
    el["btn-play"].textContent = "Pause";
    el["btn-play"].setAttribute("aria-pressed", "true");
    timer = window.setInterval(stepOnce, reducedMotion ? 450 : 140);
  }
  function reset(newMode) {
    stopPlaying();
    if (newMode) mode = newMode;
    sim = new Simulation(mode, arrivals);
    document.querySelectorAll(".mode-btn").forEach(function (btn) {
      var active = btn.getAttribute("data-mode") === mode;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    setStatus(mode === "legislated"
      ? "Parliament convened. First session at tick 25."
      : "Reset under " + modeNames[mode] + " on the same seeded load.");
    render();
  }

  el["btn-step"].addEventListener("click", function () { stopPlaying(); stepOnce(); });
  el["btn-play"].addEventListener("click", togglePlay);
  el["btn-reset"].addEventListener("click", function () { reset(); });
  document.querySelectorAll(".mode-btn").forEach(function (btn) {
    btn.addEventListener("click", function () { reset(btn.getAttribute("data-mode")); });
  });
  document.addEventListener("keydown", function (event) {
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    var tag = (event.target && event.target.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    var key = event.key.toLowerCase();
    if (key === "s") { stopPlaying(); stepOnce(); }
    else if (key === "p") { togglePlay(); }
    else if (key === "r") { reset(); }
    else if (key === "1") { reset("legislated"); }
    else if (key === "2") { reset("fixed"); }
    else if (key === "3") { reset("no_rules"); }
  });

  /* Comparison counters: run the same miniature headlessly in all
   * three modes over the identical arrival stream. */
  var comparison = runComparison(seed);
  el["comparison-body"].innerHTML = comparison.map(function (row) {
    return "<tr><td>" + modeNames[row.mode] + "</td><td>" + row.completed +
      "</td><td>" + row.dropped + "</td><td>" + fmt(row.urgentMeanWait, 1) +
      " ticks</td><td>" + fmt(row.fairness) + " (" + fairnessWords(row.fairness) +
      ")</td><td>" + (row.mode === "legislated" ? row.lawsEnacted + " enacted" : "—") +
      "</td></tr>";
  }).join("");

  render();
  window.setTimeout(function () {
    el.loading.classList.add("is-done");
    el.loading.setAttribute("aria-hidden", "true");
  }, reducedMotion ? 0 : 350);
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initUi);
  } else {
    initUi();
  }
}
if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    Parliament: Parliament, SharedSystem: SharedSystem, Simulation: Simulation,
    generateArrivals: generateArrivals, runComparison: runComparison,
    phaseAt: phaseAt, jain: jain, RULE_KEYS: RULE_KEYS, MEMBERS: MEMBERS
  };
}
