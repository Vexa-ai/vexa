/* Shell · Board: records by stage, for any Flow.

   The columns are the stages of the Flow the Type is on, in the Flow's own order, read from the Type's Kind/2 (kind:<Type>,
   base.flow: what the compiler wrote from the Flow). Only the operator's Kind counts: anyone may write a record of kind Kind.
   Each record goes in the column of its own stage, as the core gives it. A record whose stage the Flow does not list goes in a
   last column under the missing mark. The Board counts nothing and works out nothing: a count, a sum or how long a record has
   been in its stage is a Tally's, and comes from the core. A value that is not text is drawn as the missing mark. Before drawing,
   drawableItems() keeps only the items the person may see that are drawable (never substrate).

   props: as the page gives them (package.py Board): kind (the Type's name), items [{id, name, stage}], empty
*/

function boardLabels() {
  return (typeof module !== "undefined" ? require("./words.js") : { shellWords: shellWords }).shellWords();   // the compiled words (words.js)
}

async function readFlow(brain, kind) {
  const operator = await brain.operator();
  const record = await brain.byKey("kind:" + kind);
  if (!record || record.vouched !== true || String(record.by) !== String(operator)) return null;
  const base = record.body && record.body.base;
  return base && base.flow && base.flow.stages ? base.flow : null;
}

// the items a Board may draw: each read as the person, kept only when they may see it and it is drawable (drawable.js): a record
// of the Board's Type that is not substrate. installers: the ids whose Substrate facts count.
async function drawableItems(brain, kind, items, installers) {
  const isDrawable = typeof module !== "undefined" ? require("./drawable.js").isDrawable : window.isDrawable;
  const kept = [];
  for (const item of items || []) {
    const record = item && typeof item.id === "string" ? await brain.byId(item.id) : null;
    let body = record && record.body;
    if (typeof body === "string") { try { body = JSON.parse(body) } catch (e) { body = null } }
    if (body && isDrawable({ body: body, facts: record.facts || [] }, new Set([kind]), installers)) kept.push(item);
  }
  return kept;
}

function boardModel(props, flow) {
  const stages = flow ? Object.keys(flow.stages) : [];
  const columns = stages.map(function (stage) {
    return { stage: stage, kind: flow.stages[stage].kind, items: [] };
  });
  const unknown = { stage: null, kind: null, items: [] };
  (props.items || []).forEach(function (item) {
    const column = columns.find(function (c) { return c.stage === item.stage });
    (column || unknown).items.push({ id: item.id, name: item.name === undefined ? null : item.name });
  });
  if (unknown.items.length) columns.push(unknown);
  return { kind: props.kind, flow: flow ? flow.name : null, columns: columns, empty: props.empty === undefined ? null : props.empty };
}

function drawBoard(doc, model) {
  const { MISSING } = boardLabels();
  const el = function (tag, cls, text) {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = typeof text === "string" || typeof text === "number" ? String(text) : MISSING;
    return e;
  };
  const board = el("div", "shell-board");
  if (typeof model.kind === "string") board.setAttribute("data-kind", model.kind);
  if (!model.columns.length) {
    board.appendChild(el("div", "shell-missing", null));            // no Flow to read: the stages are missing
    return board;
  }
  model.columns.forEach(function (column) {
    const col = el("section", "shell-column" + (column.kind ? " shell-" + column.kind : ""));
    col.appendChild(el("h3", "shell-stage", column.stage));
    const list = el("ul", "shell-cards");
    column.items.forEach(function (item) {
      const card = el("li", "shell-card", item.name);
      if (typeof item.id === "string") card.setAttribute("data-id", item.id);
      list.appendChild(card);
    });
    if (!column.items.length && model.empty !== null) list.appendChild(el("li", "shell-empty", model.empty));
    col.appendChild(list);
    board.appendChild(col);
  });
  return board;
}

if (typeof module !== "undefined") module.exports = { readFlow, drawableItems, boardModel, drawBoard };
