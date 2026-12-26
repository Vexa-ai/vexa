/* Shell · when.js: the one way a time reads on screen, for every component that draws one.

     parse(value)        -> { at: Date, time: true | false } for an ISO date ("2026-11-27") or date and time ("…T14:45:19Z"), or null
     day(value, now)     -> "27 Nov 2026", or "27 Nov" in now's year; null when the value is no date
     time(value)         -> "14:45" when the value has a time, else null
     full(value, now)    -> the day, and the time when there is one, joined as the Shell's words say
     dayKey(value)       -> "2026-11-27": the UTC day it falls on, for grouping

   Always UTC. The formats come from the compiled words (words.js, dates); this file holds no words. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory(require("./words.js").shellWords);
  else root.shellWhen = factory(shellWords);
})(typeof self !== "undefined" ? self : this, function (words) {
  "use strict";
  var D = new Proxy({}, { get: function (_, k) { return words().DATES[k] } }), ISO = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$/;
  function parse(v) {
    if (typeof v !== "string") return null;
    var m = ISO.exec(v.trim()); if (!m) return null;
    var at = new Date(m[4] ? v.trim().replace(" ", "T") + (m[7] ? "" : "Z") : v.trim() + "T00:00:00Z");
    return isNaN(at) ? null : { at: at, time: !!m[4] };
  }
  function fmt(opts, at) { return new Intl.DateTimeFormat(D.locale, opts).format(at) }
  function day(v, now) {
    var p = parse(v); if (!p) return null;
    var y = (now || new Date()).getUTCFullYear();
    return fmt(p.at.getUTCFullYear() === y ? D.dayThisYear : D.day, p.at);
  }
  function time(v) { var p = parse(v); return p && p.time ? fmt(D.time, p.at) : null }
  function full(v, now) { var d = day(v, now), t = time(v); return d == null ? null : t ? d + D.join + t : d }
  function dayKey(v) { var p = parse(v); return p ? p.at.toISOString().slice(0, 10) : null }
  return { parse: parse, day: day, time: time, full: full, dayKey: dayKey };
});
