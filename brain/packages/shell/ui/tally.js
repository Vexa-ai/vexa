/* Shell · Tally: counts and sums over a list, as the core worked them out.

   by "stage": one row per stage. With a Type named (props.kind), the rows follow its Flow's stages in order, read from its
   Kind/2 as the Board reads them (board.js readFlow), and a stage the core gave no row for shows as missing, never as 0.
   by "moved": one row per period a move was made in, in the order the core gave them.
   The Tally adds nothing up: no total, no average, no time in stage. What the core does not give is missing, and a stage with
   sums in several currencies keeps one row per currency. A value that is not text or a number is drawn as the missing mark.

   props: kind (the Type's name, optional), by ("stage" | "moved"), rows [{key, count, sum, unit}]
*/

function tallyLabels() {
  return (typeof module !== "undefined" ? require("./words.js") : { shellWords: shellWords }).shellWords();   // the compiled words (words.js)
}

function tallyNumber(v) {
  return typeof v === "number" && isFinite(v) ? v : null;
}

function tallyModel(props, flow) {
  const given = (props.rows || []).map(function (r) {
    return { key: typeof r.key === "string" ? r.key : null, count: tallyNumber(r.count), sum: tallyNumber(r.sum),
             unit: typeof r.unit === "string" && r.unit ? r.unit : null };
  });
  if (props.by !== "stage" || !flow) return { by: props.by, rows: given };
  const stages = Object.keys(flow.stages);
  const rows = [];
  stages.forEach(function (stage) {
    const of = given.filter(function (r) { return r.key === stage });   // one row per currency the core gave for the stage
    rows.push.apply(rows, of.length ? of : [{ key: stage, count: null, sum: null, unit: null }]);
  });
  return { by: props.by, rows: rows.concat(given.filter(function (r) { return stages.indexOf(r.key) < 0 })) };
}

function drawTally(doc, model) {
  const { LABELS, MISSING } = tallyLabels();
  const el = function (tag, cls, text) {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = typeof text === "string" || typeof text === "number" ? String(text) : MISSING;
    return e;
  };
  const table = el("table", "shell-tally");
  table.setAttribute("data-by", model.by);
  const head = el("tr");
  head.appendChild(el("th", null, ""));
  head.appendChild(el("th", "shell-num", LABELS.count));
  head.appendChild(el("th", "shell-num", LABELS.sum));
  table.appendChild(head);
  model.rows.forEach(function (row) {
    const tr = el("tr");
    tr.appendChild(el("td", "shell-key", row.key));
    tr.appendChild(el("td", "shell-num", row.count === null ? null : row.count.toLocaleString("en")));
    tr.appendChild(el("td", "shell-num", row.sum === null ? null : row.sum.toLocaleString("en") + (row.unit ? " " + row.unit : "")));
    table.appendChild(tr);
  });
  return table;
}

if (typeof module !== "undefined") module.exports = { tallyModel, drawTally };
