/* Shell · files.js: the words of files the viewer picked, read in a thread of its own: the page never waits for it, and a file that hangs
   it can be left out. Nothing is sent from here, and nothing inside a picked file ever runs: markup is read as text, never drawn. intake.js
   asks, this file answers. What each export looks like is the page's data (a row of its forms), never written here.

     {do: "open", files, forms}   {form, files, bad}                    what was picked ({path, file} each), and the form it looks like
     {do: "pick", form, first}    {units, from, to, unsure, first, left, kinds}   its units, oldest first; first: d or m, what its dates start
                                                                             with; kinds: endings that are not read, each with how many
     {do: "read", unit}           {items, left}                         one unit's items, and the files in it that could not be read
   An answer is {n, ok}, or {n, bad: one of cut, locked, packed, size, many, deep, big, broken, none, voices}. The order of units is the same each
   time the same files are picked, so a new thread goes on where a stopped one was.

   An item: {key, id, title, at, day, who, text, hash, path, url, stamp, own}. key names the same thing in a later export, own says its source
   numbered it, hash changes when any of its words do, stamp is when its file was made.

   A form, every value text. A pattern is a regular expression, several stand one a line, and its named groups say what they find. A field is
   a path into the export's JSON (a.b, a list on the way opened), several split by |, the first that holds something.
     shape      days: files that list messages · lines: a chat as plain text · talk: who said what, a few files each · text: documents
     has        a path that says it is this form; none: known by what is inside
     files      the paths it reads (groups: group, day, id) · not: paths never spoken of · twin: the part of a path that marks the fuller of two
     days       list, at, who, text, more (words when text has none), also (always added), reply, sort with skip (its kinds left out), names (the
                file of who is who, by named), nobody (a writer with no name), groups (the files that list them), among (those named by who is
                in them), marks, mark
     lines      line (groups: d1 d2 d3 h m sec half who text), titles (group title), trail (a file name that says nothing), skip (messages left out)
     talk       turns (groups: who text), who, text, whole (all its words as one text), title, at, id, present, named, nobody (a voice with no name),
                trail (a last word that names no talk), leave (files that are not its words)
     text       titles (group title), root, head, note (parts of a web page: its own words, its title, who changed it and when), url ({id})
*/

var FILE_TEXT_MAX = 64 * 1048576, FILE_ZIP_MAX = 1024 * 1048576, FILE_ALL_MAX = 4096 * 1048576, FILES_MAX = 200000;   // over these it is said, never read
var FILE_JUNK = /(^|\/)(__MACOSX\/|\._|~\$|\.DS_Store$|Thumbs\.db$|desktop\.ini$)/;
var FILE_WHOLE = /\.(docx|xlsx|pptx|odt|ods|odp|epub|pages|numbers|key)$/i;   // a zip inside, one document to its reader
var FILE_WORDS = /\.(txt|text|md|markdown|log|srt|vtt|json|csv|tsv|html|htm|xhtml|docx|pdf)$/i;   // the endings read here
var fileSpent = 0;   // bytes unpacked so far
function fileMap() { return Object.create(null) }   // names from a file key it, so it inherits none

function fileExt(path) { var m = /\.([A-Za-z0-9]{1,8})$/.exec(String(path || "")); return m ? m[1].toLowerCase() : "" }
function fileBase(path) { return String(path || "").replace(/^.*\//, "") }
function fileStem(path) { return fileBase(path).replace(/\.[A-Za-z0-9]{1,8}$/, "") }

function fileHash(text) {   // 32 hex of its sha256
  return globalThis.crypto.subtle.digest("SHA-256", typeof text === "string" ? new TextEncoder().encode(text) : text).then(function (d) {
    return Array.from(new Uint8Array(d).slice(0, 16)).map(function (b) { return (b < 16 ? "0" : "") + b.toString(16) }).join("") });
}

// ── A zip, read by its own list at its end ─────────────────────────────────────────────────────────────────────────────────────────────
function fileView(blob, a, b) { return blob.slice(a, b).arrayBuffer().then(function (x) { return new DataView(x) }) }
function file64(d, i) { return d.getUint32(i, true) + d.getUint32(i + 4, true) * 4294967296 }

function fileMade(d, t) {   // the day and time a zip keeps for a file; "" when it holds none, which some write as the first day of 1980
  var two = function (n) { return (n < 10 ? "0" : "") + n }, m = (d >> 5) & 15, day = d & 31;
  return m && m < 13 && day && d !== 33 ? (1980 + (d >> 9)) + "-" + two(m) + "-" + two(day) + "T" + two(t >> 11) + ":" + two((t >> 5) & 63) + ":" + two((t & 31) * 2) : "";
}
function fileName8(bytes, utf8) {   // a name in the list: UTF-8 when it says so or reads so, else the DOS page Cyrillic zips use
  try { return new TextDecoder("utf-8", { fatal: true }).decode(bytes) } catch (e) { return new TextDecoder(utf8 ? "utf-8" : "ibm866").decode(bytes) }
}

async function zipList(blob) {
  var n = Math.min(blob.size, 65557), d = await fileView(blob, blob.size - n, blob.size), i = n - 22;
  while (i >= 0 && d.getUint32(i, true) !== 0x06054b50) i--;
  if (i < 0) throw new Error("cut");   // no list at its end: the download was cut short, or it is no zip
  var size = d.getUint32(i + 12, true), at = d.getUint32(i + 16, true);
  if (i >= 20 && d.getUint32(i - 20, true) === 0x07064b50) {   // over 4 GB or 65,535 files: the longer list
    var z = file64(d, i - 12), e = await fileView(blob, z, z + 56);
    if (e.byteLength < 56 || e.getUint32(0, true) !== 0x06064b50) throw new Error("cut");
    size = file64(e, 40); at = file64(e, 48);
  }
  var c = await fileView(blob, at, at + size), out = [];
  for (var p = 0; p + 46 <= c.byteLength && c.getUint32(p, true) === 0x02014b50;) {
    var flags = c.getUint16(p + 8, true), nl = c.getUint16(p + 28, true), xl = c.getUint16(p + 30, true), cl = c.getUint16(p + 32, true);
    if (out.length >= FILES_MAX) throw new Error("many");
    var x = { method: c.getUint16(p + 10, true), locked: !!(flags & 1), made: fileMade(c.getUint16(p + 14, true), c.getUint16(p + 12, true)), packed: c.getUint32(p + 20, true), size: c.getUint32(p + 24, true), at: c.getUint32(p + 42, true),
              path: fileName8(new Uint8Array(c.buffer, c.byteOffset + p + 46, nl), !!(flags & 0x800)) };
    for (var q = p + 46 + nl, end = q + xl; q + 4 <= end;) {
      var id = c.getUint16(q, true), len = c.getUint16(q + 2, true), v = q + 4;
      if (id === 1) { if (x.size === 0xffffffff) { x.size = file64(c, v); v += 8 } if (x.packed === 0xffffffff) { x.packed = file64(c, v); v += 8 } if (x.at === 0xffffffff) x.at = file64(c, v) }
      if (id === 0x5455 && len >= 5 && (c.getUint8(v) & 1)) x.made = new Date(c.getInt32(v + 1, true) * 1000).toISOString().slice(0, 19);
      if (id === 0x7075 && len > 5) x.path = new TextDecoder("utf-8").decode(new Uint8Array(c.buffer, c.byteOffset + v + 5, len - 5));
      q += 4 + len;
    }
    out.push(x); p += 46 + nl + xl + cl;
  }
  return out;
}

async function zipBlob(blob, x) {
  if (x.locked) throw new Error("locked");
  var h = await fileView(blob, x.at, x.at + 30);
  if (h.byteLength < 30 || h.getUint32(0, true) !== 0x04034b50) throw new Error("cut");
  var a = x.at + 30 + h.getUint16(26, true) + h.getUint16(28, true), raw = blob.slice(a, a + x.packed);
  if (x.method === 0) return raw;
  if (x.method !== 8) throw new Error("packed");
  // read no further than the list says it is: a file made to unpack without end stops here
  var r = raw.stream().pipeThrough(new DecompressionStream("deflate-raw")).getReader(), parts = [], got = 0;
  if (fileSpent + x.size > FILE_ALL_MAX) throw new Error("big");
  for (;;) { var s = await r.read(); if (s.done) break; got += s.value.length; fileSpent += s.value.length; if (got > x.size) { r.cancel(); throw new Error("cut") } parts.push(s.value) }
  return new Blob(parts);
}

async function fileIsZip(blob, path) {
  if (FILE_WHOLE.test(path)) return false;
  if (/\.zip$/i.test(path)) return true;
  if (fileExt(path)) return false;
  var d = await fileView(blob, 0, 4); return d.byteLength === 4 && d.getUint32(0, true) === 0x04034b50;
}

/* every file in what was picked: {entries: [{path, full, from, size, at, stamp, blob()}], bad: [{path, why}]}. A zip is read in place from
   its own list, so a 20 GB one costs the memory of the one file being read; a zip inside a zip is opened too, two deep. full: with the names
   of the zips it lies in; from: the nearest of them */
async function fileEntries(picked) {
  var out = [], bad = [], soon = new Date(Date.now() + 864e5).toISOString();
  async function add(blob, path, before, from, deep, at) {
    if (!(await fileIsZip(blob, path))) { if (out.length >= FILES_MAX) throw new Error("many"); out.push(entry(path, before, from, blob.size, at, function () { return Promise.resolve(blob) })); return }
    try {
      if (deep > 2) throw new Error("deep");
      var list = await zipList(blob), name = fileBase(path);
    } catch (err) { if (fileWhy(err) === "many") throw err; bad.push({ path: before + path, why: fileWhy(err) }); return }
    for (var i = 0; i < list.length; i++) {
      var x = list[i]; x.path = x.path.replace(/\\/g, "/").replace(/^\/+/, "").normalize("NFC");
      if (/\/$/.test(x.path) || FILE_JUNK.test(x.path)) continue;
      if (out.length >= FILES_MAX) throw new Error("many");
      if (!/\.zip$/i.test(x.path)) { out.push(inside(blob, x, before + path + "/", name)); continue }
      try {
        if (x.method && x.size > FILE_ZIP_MAX) throw new Error("size");
        await add(await zipBlob(blob, x), x.path, before + path + "/", name, deep + 1, x.made);
      } catch (err) { if (fileWhy(err) === "many") throw err; bad.push({ path: before + path + "/" + x.path, why: fileWhy(err) }) }
    }
  }
  function inside(blob, x, before, from) { return entry(x.path, before, from, x.size, x.made, function () { return zipBlob(blob, x) }) }
  function entry(path, before, from, size, at, blob) { return { path: path, full: before + path, from: from, size: size, at: at && at < soon ? at : "", stamp: "", blob: blob } }
  for (var k = 0; k < picked.length; k++) {
    var f = picked[k].file, p = String(picked[k].path || f.name || "file").normalize("NFC"), n = out.length, made = f.lastModified ? new Date(f.lastModified).toISOString().slice(0, 19) : "";
    if (FILE_JUNK.test(p)) continue;
    await add(f, p, "", "", 0, made);
    var last = ""; for (var j = n; j < out.length; j++) if (out[j].at > last) last = out[j].at;   // an export was made no earlier than its newest file
    for (j = n; j < out.length; j++) out[j].stamp = last || made;
  }
  out.sort(function (a, b) { return a.full < b.full ? -1 : a.full > b.full ? 1 : 0 });   // one order for good: a load goes on by it
  return { entries: out, bad: bad };
}
function fileWhy(err) { var w = String(err && err.message || ""); return /^(cut|locked|packed|size|many|deep|big|broken|none|voices|slow)$/.test(w) ? w : "broken" }

// ── Words from bytes ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
function fileDecode(buffer) {
  var b = new Uint8Array(buffer);
  if (b[0] === 0xff && b[1] === 0xfe) return new TextDecoder("utf-16le").decode(b);
  if (b[0] === 0xfe && b[1] === 0xff) return new TextDecoder("utf-16be").decode(b);
  try { return new TextDecoder("utf-8", { fatal: true }).decode(b) } catch (e) {}
  var high = 0, low = 0;   // an old one-byte page: mostly high letters is Cyrillic, a few are accents
  for (var i = 0; i < b.length && i < 65536; i++) { if (b[i] >= 0xc0) high++; else if ((b[i] | 32) >= 97 && (b[i] | 32) <= 122) low++ }
  return new TextDecoder(high > low ? "windows-1251" : "windows-1252").decode(b);
}

function fileRows(text) {   // a table as commas, semicolons or tabs keep it; quoted cells may hold any of them and new lines
  var s = String(text).replace(/^\ufeff/, ""), head = s.slice(0, s.search(/\r|\n|$/)), sep = [",", ";", "\t"].sort(function (a, b) { return head.split(b).length - head.split(a).length })[0];
  var rows = [], row = [], cell = "", i = 0, n = s.length, q = false;
  for (; i < n; i++) {
    var c = s[i];
    if (q) { if (c !== '"') cell += c; else if (s[i + 1] === '"') { cell += '"'; i++ } else q = false }
    else if (c === '"' && !cell) q = true;
    else if (c === sep) { row.push(cell); cell = "" }
    else if (c === "\n" || c === "\r") { if (c === "\r" && s[i + 1] === "\n") i++; row.push(cell); cell = ""; if (row.length > 1 || row[0]) rows.push(row); row = [] }
    else cell += c;
  }
  row.push(cell); if (row.length > 1 || row[0]) rows.push(row);
  return rows;
}

var FILE_SIGNS = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ", ensp: " ", emsp: " ", thinsp: " ", mdash: "\u2014", ndash: "\u2013", hellip: "\u2026", laquo: "\u00ab", raquo: "\u00bb",
  ldquo: "\u201c", rdquo: "\u201d", lsquo: "\u2018", rsquo: "\u2019", bdquo: "\u201e", bull: "\u2022", middot: "\u00b7", copy: "\u00a9", reg: "\u00ae", trade: "\u2122", deg: "\u00b0", plusmn: "\u00b1",
  euro: "\u20ac", pound: "\u00a3", sect: "\u00a7", times: "\u00d7", divide: "\u00f7", rarr: "\u2192", larr: "\u2190", harr: "\u2194", uarr: "\u2191", darr: "\u2193", ne: "\u2260", le: "\u2264", ge: "\u2265",
  shy: "", zwnj: "", zwj: "", auml: "\u00e4", ouml: "\u00f6", uuml: "\u00fc", Auml: "\u00c4", Ouml: "\u00d6", Uuml: "\u00dc", szlig: "\u00df", eacute: "\u00e9", egrave: "\u00e8", agrave: "\u00e0", ccedil: "\u00e7", ntilde: "\u00f1" };
function fileSigns(s) {
  return s.indexOf("&") < 0 ? s : s.replace(/&(?:#(\d{1,7})|#[xX]([0-9a-fA-F]{1,6})|([A-Za-z]{2,8}));/g, function (all, d, x, w) {
    if (w) return Object.hasOwn(FILE_SIGNS, w) ? FILE_SIGNS[w] : all;
    var c = d ? parseInt(d, 10) : parseInt(x, 16); return c === 0xa0 ? " " : c > 0 && c < 0x110000 && !(c >= 0xd800 && c < 0xe000) ? String.fromCodePoint(c) : "" });
}

// markup read left to right: open(name, rest, alone), close(name), text(words). It is never handed to the page, so nothing in it runs
function fileTags(s, on) {
  var i = 0, n = s.length, tag = /<(\/?)([A-Za-z][\w:.-]*)/y;
  while (i < n) {
    var lt = s.indexOf("<", i);
    if (lt < 0) { on.text(fileSigns(s.slice(i))); return }
    if (lt > i) on.text(fileSigns(s.slice(i, lt)));
    if (s.startsWith("<!--", lt)) { var c = s.indexOf("-->", lt + 4); i = c < 0 ? n : c + 3; continue }
    if (s.startsWith("<![CDATA[", lt)) { var d = s.indexOf("]]>", lt + 9); on.text(s.slice(lt + 9, d < 0 ? n : d)); i = d < 0 ? n : d + 3; continue }
    tag.lastIndex = lt; var m = tag.exec(s);
    if (!m) { if (s[lt + 1] === "!" || s[lt + 1] === "?") { var g = s.indexOf(">", lt); i = g < 0 ? n : g + 1 } else { on.text("<"); i = lt + 1 } continue }
    var j = lt + m[0].length, q = "";
    for (; j < n; j++) { var ch = s[j]; if (q) { if (ch === q) q = "" } else if (ch === '"' || ch === "'") q = ch; else if (ch === ">") break }
    if (j >= n) { j = s.indexOf(">", lt); if (j < 0) return }   // a quote never closed: the tag ends at its first >
    var name = m[2].toLowerCase(), rest = s.slice(lt + m[0].length, j); i = j + 1;
    if (m[1]) { on.close(name); continue }
    var alone = /\/\s*$/.test(rest); on.open(name, rest, alone);
    if (!alone && (name === "script" || name === "style" || name === "noscript")) {
      var stop = new RegExp("</" + name + "\\b", "ig"); stop.lastIndex = i; var e = stop.exec(s); i = e ? e.index : n }
  }
}
function fileAttr(rest, name) {
  var m = new RegExp("(?:^|\\s)" + name + "\\s*=\\s*(?:\"([^\"]*)\"|'([^']*)'|([^\\s>]+))", "i").exec(rest);
  return m ? fileSigns(m[1] != null ? m[1] : m[2] != null ? m[2] : m[3]) : "";
}

function fileAddress(to) { return to.replace(/[\s<>]/g, encodeURIComponent).replace(/\(/g, "%28").replace(/\)/g, "%29") }   // what would end a link before its address does
function fileLinked(t, to) {   // words that lead to an https address, as markdown: the gaps round them stay outside
  var w = t.trim();
  return !w || w === to || !/^https:\/\//i.test(to) ? t : t.replace(w, function () { return "[" + w.replace(/[\[\]]/g, "") + "](" + fileAddress(to) + ")" });
}

var HTML_GAP = /^(p|h[1-6]|table|pre|blockquote|section|article|dl)$/, HTML_LINE = /^(div|tr|li|dt|dd|header|footer|main|aside|figure|figcaption|address|hr|form|fieldset|body|title)$/;
var HTML_ALONE = /^(area|base|br|col|embed|hr|img|input|link|meta|param|source|track|wbr)$/;

/* a page's words as markdown: headings, lists, tables, links to other sites. opt: root (the id of the part that holds the page itself, the
   whole body when none has it), head (the id of its title), note (a class whose words come back apart: who changed it and when) */
function fileHtml(s, opt) {
  opt = opt || {};
  var out = [], cur = "", lead = "", pre = 0, lists = [], open = [], links = [], table = null, inner = 0, all = !opt.root, seen = all, on = all;
  var title = "", head = "", note = "", at = { title: -1, head: -1, note: -1, root: -1 };
  function flush() {
    var t = pre ? cur.replace(/\s+$/, "") : cur.replace(/[ \t\r\n\f\u00a0]+/g, " ").trim(); cur = ""; links = [];
    if (!t) return;
    if (table && table.cell !== null) { table.cell += (table.cell ? " " : "") + t.replace(/\s+/g, " ").replace(/\|/g, "/"); return }
    out.push(pre ? "```\n" + t.replace(/^\s*\n/, "") + "\n```" : lead + t); lead = lists.length ? "  ".repeat(lists.length) : "";
  }
  function gap() { flush(); if (out.length && out[out.length - 1] !== "" && !(table && table.cell !== null)) out.push("") }
  fileTags(s, {
    open: function (name, rest, alone) {
      var id = opt.root || opt.head ? fileAttr(rest, "id") : "", cls = opt.note ? fileAttr(rest, "class") : "", single = alone || HTML_ALONE.test(name);
      if (!single) {
        open.push(name);
        if (name === "title" && at.title < 0 && !title) at.title = open.length;
        if (opt.head && id === opt.head) at.head = open.length;
        if (opt.note && at.note < 0 && (" " + cls + " ").indexOf(" " + opt.note + " ") >= 0) at.note = open.length;
        if (opt.root && id === opt.root) { at.root = open.length; on = seen = true }
      }
      if (pre && (name === "br" || HTML_LINE.test(name))) { if (cur) cur += "\n"; return }
      if (name === "br") { if (table && table.cell !== null) cur += " "; else flush(); return }
      if (name === "a" && !single) { links.push({ at: cur.length, to: fileAttr(rest, "href") }); return }
      if (name === "ul" || name === "ol") { if (!lists.length) gap(); else flush(); if (!single) lists.push(name === "ol" ? 1 : 0); return }
      if (table && table.cell !== null && name === "table") { inner++; return }
      if (inner) { if (/^(td|th|tr)$/.test(name)) cur += " "; return }
      if (name === "table") { gap(); table = { rows: 0, row: [], cell: null }; return }
      if (table && name === "tr") { flush(); table.row = []; return }
      if (table && (name === "td" || name === "th")) { flush(); table.cell = ""; return }
      if (HTML_GAP.test(name)) { if (lists.length) flush(); else gap() } else if (HTML_LINE.test(name)) flush();
      if (name === "li" && lists.length) { var k = lists.length - 1; lead = "  ".repeat(k) + (lists[k] ? lists[k]++ + ". " : "- ") }
      if (/^h[1-6]$/.test(name)) lead = "#".repeat(Number(name[1])) + " ";
      if (name === "pre" && !single) pre++;
    },
    close: function (name) {
      var k = open.lastIndexOf(name); if (k < 0) return;
      if (name === "a") { var l = links.pop(); if (l && l.at <= cur.length) cur = cur.slice(0, l.at) + fileLinked(cur.slice(l.at), l.to) }
      else if (name === "table" && inner) inner--;
      else if (inner) { /* a table in a cell: its words only */ }
      else if (table && (name === "td" || name === "th")) { flush(); if (table.cell !== null) table.row.push(table.cell); table.cell = null }
      else if (table && name === "tr") { flush(); if (table.row.some(Boolean)) { out.push("| " + table.row.join(" | ") + " |"); if (!table.rows++) out.push("|" + " --- |".repeat(table.row.length)) } table.row = [] }
      else if (name === "table") { flush(); table = null; gap() }
      else if (name === "ul" || name === "ol") { flush(); lists.pop(); lead = lists.length ? "  ".repeat(lists.length) : ""; if (!lists.length) gap() }
      else if (name === "li") { flush(); lead = "" }
      else if (HTML_GAP.test(name)) { if (lists.length) flush(); else gap(); if (name === "pre" && pre) pre--; if (/^h/.test(name)) lead = "" }
      else if (HTML_LINE.test(name) && !pre) flush();
      open.length = k;
      ["title", "head", "note", "root"].forEach(function (x) { if (at[x] >= 0 && open.length < at[x]) { at[x] = -1; if (x === "root") { flush(); on = false } } });
    },
    text: function (t) {
      if (at.title >= 0) title += t; else if (at.head >= 0) head += t; else if (at.note >= 0) note += t; else if (on) cur += t;
    }
  });
  flush();
  if (!seen) return fileHtml(s, { head: opt.head, note: opt.note });   // no part of that name in it: the whole page
  var one = function (t) { return t.replace(/\s+/g, " ").trim() };
  return { text: out.join("\n").replace(/\n{3,}/g, "\n\n").trim(), title: one(head) || one(title), note: one(note) };
}

// ── A Word document: its words as markdown, with its headings, lists as they count, tables, links and notes ─────────────────────────────────
function fileCount(n, how) {   // a list's number as it is written: 4, 04, d, IV
  var az = /^russian/.test(how) ? "\u0430\u0431\u0432\u0433\u0434\u0435\u0436\u0437\u0438\u043a\u043b\u043c\u043d\u043e\u043f\u0440\u0441\u0442\u0443\u0444\u0445\u0446\u0447\u0448\u0449\u044d\u044e\u044f" : "abcdefghijklmnopqrstuvwxyz", s = "";
  if (n > 0 && n < 4000 && /roman$/i.test(how)) "m1000 cm900 d500 cd400 c100 xc90 l50 xl40 x10 ix9 v5 iv4 i1".replace(/([a-z]+)(\d+)/g, function (all, x, of) { for (; n >= of; n -= of) s += x });
  else if (n > 0 && n < 400 && /letter$|^russian/i.test(how)) s = az[(n - 1) % az.length].repeat(Math.ceil(n / az.length));
  else return (how === "decimalZero" && n < 10 ? "0" : "") + n;
  return /^upper|Upper$/.test(how) ? s.toUpperCase() : s;
}
async function fileDocx(blob) {
  var by = fileMap(), looks = fileMap(), lists = fileMap(), kinds = fileMap(), none = function () {}, d = await fileView(blob, 0, 4);
  if (d.byteLength === 4 && d.getUint32(0) === 0xd0cf11e0) throw new Error("locked");   // under a password it is no zip
  (await zipList(blob)).forEach(function (x) { by[x.path] = x });
  async function part(path, on) {
    if (!by[path]) return;
    if (by[path].size > FILE_TEXT_MAX) throw new Error("size");
    fileTags(fileDecode(await (await zipBlob(blob, by[path])).arrayBuffer()), { open: on.open, close: on.close || none, text: on.text || none });
  }
  async function tied(path) {   // what a part is tied to: an address by the id of the tie, another part by its kind
    var dir = path.replace(/[^\/]*$/, ""), out = fileMap();
    await part(dir + "_rels/" + fileBase(path) + ".rels", { open: function (n, rest) {
      var to = fileAttr(rest, "Target"); if (n !== "relationship") return;
      out[fileAttr(rest, "Id")] = to; out["/" + fileBase(fileAttr(rest, "Type"))] = to[0] === "/" ? to.slice(1) : dir + to;
    } });
    return out;
  }
  var main = (await tied(""))["/officeDocument"]; if (!by[main]) main = "word/document.xml";   // written in a browser it is document2.xml
  if (!by[main]) throw new Error("cut");
  var rel = await tied(main), look = null, kind = null, list = null, step = null, deep = 0, spent = 0;
  function rung(v) { return Math.max(0, Math.min(8, Number(v) || 0)) }   // how deep in its list: nine levels, as the format has them
  await part(rel["/styles"], { open: function (n, rest) {
    var v = fileAttr(rest, "w:val");
    if (n === "w:style") look = looks[fileAttr(rest, "w:styleId")] = { name: "", on: "", num: "", deep: 0 };
    else if (!look) return;
    else if (n === "w:name") look.name = v; else if (n === "w:basedon") look.on = v; else if (n === "w:numid") look.num = v; else if (n === "w:ilvl") look.deep = rung(v);
  } });
  await part(rel["/numbering"], { open: function (n, rest) {
    var v = fileAttr(rest, "w:val");
    if (n === "w:abstractnum") kind = kinds[fileAttr(rest, "w:abstractNumId")] = { at: [], steps: [] };
    else if (n === "w:num") list = lists[fileAttr(rest, "w:numId")] = { kind: null, from: [] };
    else if (n === "w:abstractnumid" && list) list.kind = kinds[v];
    else if (n === "w:lvloverride") deep = rung(fileAttr(rest, "w:ilvl")); else if (n === "w:startoverride" && list) list.from[deep] = Number(v);
    else if (n === "w:lvl") { step = { from: 1, how: "decimal", text: "" }; if (kind && !list) kind.steps[rung(fileAttr(rest, "w:ilvl"))] = step }
    else if (!step) return;
    else if (n === "w:start") step.from = Number(v); else if (n === "w:numfmt") step.how = v; else if (n === "w:lvltext") step.text = v.slice(0, 40);
  } });
  function styled(id) {   // what a style says, or the one it rests on: a heading of which rank, a list
    var out = { head: 0, num: "", deep: 0 };
    for (var i = 0; id && i < 20; i++) {
      var l = looks[id] || { name: id }, h = /^(?:heading|\u0437\u0430\u0433\u043e\u043b\u043e\u0432\u043e\u043a)\s?(\d)$/i.exec(l.name) || /^(t)itle$/i.exec(l.name);
      if (h && !out.head) out.head = Number(h[1]) || 1;
      if (l.num && !out.num) { out.num = l.num; out.deep = l.deep }
      id = l.on;
    }
    return out;
  }
  function counted(id, deep) {   // the number before an item, as its list counts: 2. or 4.2. or b); "": a dash
    var l = lists[id], k = l && l.kind, s = k && k.steps[deep]; if (!s || /^(bullet|none)$/.test(s.how) || !/%\d/.test(s.text)) return "";
    k.at[deep] = l.from[deep] !== undefined ? l.from[deep] : k.at[deep] === undefined ? s.from : k.at[deep] + 1;
    l.from[deep] = undefined; k.at.length = deep + 1;
    return s.text.replace(/%(\d)/g, function (all, i) { var x = k.steps[i - 1] || s, at = k.at[i - 1]; return fileCount(at === undefined ? x.from : at, x.how) });
  }
  var out = [], last = "", rank = -1, no = 0, now = null, over = [], words = 0, skip = 0, cells = [], seen = [], nth = fileMap(), said = fileMap(), note = "";
  var SKIP = /^(w:del|w:movefrom|w:pprchange|mc:fallback)$/;   // struck out, moved away, how it looked before, the same words a second time
  function put(kind, t) { if (out.length && !(kind && kind === last)) out.push(""); out.push(t); last = kind }
  function cell(c, t) { if (t) c.cell = (c.cell ? c.cell + " " : "") + t }
  function para(q) {
    var t = q.t.replace(/[ \u00a0]+/g, " ").trim(), s = styled(q.look), id = q.num || s.num, deep = q.deep === null ? s.deep : q.deep, item = id && id !== "0", n = item ? counted(id, deep) : "";
    if (note) { said[note] += " " + t; return }
    if (cells.length) { if (cells[cells.length - 1].cell !== null) cell(cells[cells.length - 1], (n + " " + t).replace(/\s+/g, " ").replace(/\|/g, "/").trim()); return }
    if (!t) return;
    if (s.head || item) t = t.replace(/\s*\n\s*/g, " ");
    if (s.head) put("", "#".repeat(Math.min(6, s.head)) + " " + (n ? n + " " : "") + t);
    else if (!item) put("", t);
    else if (n && !/^\d+[.)]$/.test(n)) put("", n + " " + t);   // 4.2. or b): no list to a page, a line of its own
    else {
      if (n && parseInt(n, 10) !== no + 1) last = "";   // it counts anew: a list of its own
      no = parseInt(n, 10) || 0; rank = last === "item" ? Math.min(deep, rank + 1) : 0; put("item", "  ".repeat(rank) + (n || "-") + " " + t);
    }
  }
  var on = {
    open: function (n, rest, alone) {
      if (skip) { if (!alone && SKIP.test(n)) skip++; return }
      if (alone && /^(w:p|[wm]:t|w:hyperlink)$/.test(n)) return;
      if (n === "w:p") { over.push(now); now = { t: "", look: "", num: "", deep: null, links: [], code: "", from: 0 }; return }
      if (n === "w:tbl") cells.push({ row: [], cell: null, rows: 0 }); else if (n === "w:tr" && cells.length) cells[cells.length - 1].row = []; else if (n === "w:tc" && cells.length) cells[cells.length - 1].cell = "";
      else if (!alone && SKIP.test(n)) skip = 1;
      else if (/^w:(foot|end)note$/.test(n)) { note = n[2] + fileAttr(rest, "w:id"); said[note] = "" }
      if (!now) return;
      if (n === "w:t" || n === "m:t") words = 1; else if (n === "w:instrtext") words = alone ? 0 : 2;
      else if (n === "w:tab") now.t += "\t"; else if (n === "w:br" || n === "w:cr") now.t += "\n"; else if (n === "w:nobreakhyphen") now.t += "-";
      else if (n === "w:pstyle") now.look = fileAttr(rest, "w:val"); else if (n === "w:ilvl") now.deep = rung(fileAttr(rest, "w:val")); else if (n === "w:numid") now.num = fileAttr(rest, "w:val");
      else if (n === "w:hyperlink") { var to = rel[fileAttr(rest, "r:id")] || ""; if ((spent += to.length) > FILE_TEXT_MAX) throw new Error("size"); now.links.push({ at: now.t.length, to: to }) }
      else if (/^w:(foot|end)notereference$/.test(n)) { var id = n[2] + fileAttr(rest, "w:id"); now.t += "[" + (nth[id] || (nth[id] = seen.push(id))) + "]" }
      else if (n === "w:fldchar") {   // a link as a field: its code, then its words
        var at = fileAttr(rest, "w:fldCharType"), m = /\bHYPERLINK\s+"([^"]+)"/.exec(now.code);
        if (at === "begin") now.code = ""; else if (at === "separate") now.from = now.t.length; else { if (m) now.t = now.t.slice(0, now.from) + fileLinked(now.t.slice(now.from), m[1]); now.code = "" }
      }
    },
    close: function (n) {
      if (skip) { if (SKIP.test(n)) skip--; return }
      if (n === "w:t" || n === "m:t" || n === "w:instrtext") words = 0;
      else if (n === "w:p" && now) { var q = now; now = over.pop() || null; para(q) }
      else if (n === "w:hyperlink" && now) { var l = now.links.pop(); if (l) now.t = now.t.slice(0, l.at) + fileLinked(now.t.slice(l.at), l.to) }
      else if (/^w:(foot|end)note$/.test(n)) note = "";
      if (!cells.length) return;
      var c = cells[cells.length - 1], up = cells[cells.length - 2];
      if (n === "w:tc") { c.row.push(c.cell || ""); c.cell = null }
      else if (n === "w:tbl") { cells.pop(); if (!up) last = "" }
      else if (n !== "w:tr" || !c.row.some(Boolean)) return;
      else if (up) cell(up, c.row.filter(Boolean).join(" "));   // a table in a cell: its words only
      else { put(c.rows ? "row" : "", "| " + c.row.join(" | ") + " |"); last = "row"; if (!c.rows++) put("row", "|" + " --- |".repeat(c.row.length)) }
    },
    text: function (t) { if (now && !skip && words) { if (words === 2) now.code += t; else now.t += t } }
  };
  await part(main, on);
  if (seen.length) { await part(rel["/footnotes"], on); await part(rel["/endnotes"], on) }
  seen.forEach(function (x, i) { var t = (said[x] || "").replace(/\s+/g, " ").trim(); if (t) put("", "[" + (i + 1) + "] " + t) });
  var got = { text: out.join("\n").replace(/\n{3,}/g, "\n\n").trim() }, core = by["docProps/core.xml"];
  if (core) { var s = fileDecode(await (await zipBlob(blob, core)).arrayBuffer()), m = /<dc:title>([^<]*)</.exec(s), w = /<dcterms:modified[^>]*>([^<]*)</.exec(s); if (m) got.title = fileSigns(m[1]).trim(); if (w) got.at = w[1] }
  return got;
}

// what can be kept of a text: one kind of line end, whole letters in one form, no marks a reader never sees
function fileClean(s) {
  s = String(s).replace(/\r\n?/g, "\n").replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff\ufffe\uffff]/g, "").normalize("NFC");
  return typeof s.toWellFormed === "function" ? s.toWellFormed() : s.replace(/[\ud800-\udbff](?![\udc00-\udfff])/g, "").replace(/(^|[^\ud800-\udbff])[\udc00-\udfff]/g, "$1");
}
function fileLine(s, most) { s = fileClean(s).replace(/\s+/g, " ").trim(); return s.length > most ? s.slice(0, most - 1).replace(/[\ud800-\udbff]$/, "").trim() + "\u2026" : s }

async function fileRaw(entry) {   // a file of plain text as it is, its line ends made one
  if (entry.size > FILE_TEXT_MAX) throw new Error("size");
  return fileDecode(await (await entry.blob()).arrayBuffer()).replace(/^\ufeff/, "").replace(/\r\n?/g, "\n");
}
async function fileJson(entry) { try { return JSON.parse(await fileRaw(entry)) } catch (err) { if (err instanceof SyntaxError) throw new Error("broken"); throw err } }

// markdown stays as it is, but a picture becomes its name, and a link to anything but an https address its words
function fileMark(s) {
  var to = "\\([^()\\n]*(?:\\([^()\\n]*\\)[^()\\n]*){0,3}\\)", pic = new RegExp("!\\[([^\\]\\n]{0,300})\\]" + to, "g"), link = new RegExp("\\[([^\\[\\]\\n]{1,300})\\](?!\\(https:\\/\\/)" + to, "g"), far = /\]\((https:\/\/[^()\s]*(?:\([^()\s]*\)[^()\s]*)+)\)/g;
  return s.split(/(^```[^\n]*\n[\s\S]*?^```[^\n]*$)/m).map(function (x, i) { return i % 2 ? x : x.replace(pic, "$1").replace(link, "$1").replace(far, function (all, at) { return "](" + fileAddress(at) + ")" }) }).join("");
}

// a page draws lines that stand together as one paragraph: a short line before another was never wrapped, so the two stand apart
function fileApart(s) {
  return s.split(/(^```[^\n]*\n[\s\S]*?^```[^\n]*$)/m).map(function (x, i) { return i % 2 ? x : x.replace(/^(?![ \t]*(?:[-*+>|#]|\d+[.)] ))([^\n]{1,55})\n(?=[^\n])(?![ \t]*(?:[-*+>|#]|\d+[.)] ))/gm, "$1\n\n") }).join("");
}

function fileTable(rows) {
  var wide = Math.max.apply(null, [1].concat(rows.slice(0, 50).map(function (x) { return x.length })));
  return rows.map(function (x, i) { return "| " + x.map(function (c) { return c.replace(/\s+/g, " ").replace(/\|/g, "/").trim() }).join(" | ") + " |" + (i ? "" : "\n|" + " --- |".repeat(wide)) }).join("\n");
}

async function fileText(entry, opt) {   // {text, title, note, at} of one document; an ending with no words here: none
  var ext = fileExt(entry.path), s, m;
  if (!FILE_WORDS.test(entry.path)) throw new Error("none");
  if (entry.size > (ext === "docx" ? FILE_ZIP_MAX : FILE_TEXT_MAX)) throw new Error("size");   // of a Word document only its words are read, not its pictures
  if (ext === "docx") return fileDocx(await entry.blob());
  if (ext === "pdf") {
    if (typeof filePdf !== "function" && typeof importScripts === "function") importScripts("pdftext.js");   // its reader comes only with the first one met
    if (typeof filePdf !== "function") throw new Error("none");
    return filePdf(await (await entry.blob()).arrayBuffer());
  }
  s = await fileRaw(entry);
  if (/^x?html?$/.test(ext)) return fileHtml(s, opt);
  if (ext === "csv" || ext === "tsv") return { text: fileTable(fileRows(s)) };
  if (ext === "md" || ext === "markdown") { s = fileMark(s); m = /^\s*#[ \t]+(.+?)[ \t#]*(?:\n|$)/.exec(s); return m ? { title: m[1], text: s.slice(m[0].length) } : { text: s } }
  return { text: s };
}

// ── What a source says of a thing: when, who, which field ──────────────────────────────────────────────────────────────────────────────
var FILE_MONTHS = "janfebmaraprmayjunjulaugsepoctnovdec";
// a time as records keep it: 2026-12-22, with T10:30 when a clock is named, and a zone only when the source names one; "": it says none
function fileWhen(v) {
  var s = v === undefined || v === null ? "" : String(v).trim(), two = function (n) { return (Number(n) < 10 ? "0" : "") + Number(n) }, m, y, mo, d, rest, k;
  if (/^\d{9,13}(?:\.\d+)?$/.test(s)) { k = Number(s); k = new Date(k < 1e11 ? k * 1000 : k); return isNaN(k) ? "" : k.toISOString().slice(0, 19) + "Z" }
  if ((m = /(?:^|\D)((?:19|20)\d\d)([-_.\/]?)(\d\d)\2(\d\d)(?!\d)/.exec(s))) { y = m[1]; mo = m[3]; d = m[4] }
  else if ((m = /(?:^|[^A-Za-z])([A-Za-z]{3,9})\.? (\d{1,2})(?:st|nd|rd|th)?,? ((?:19|20)\d\d)/.exec(s)) && (k = FILE_MONTHS.indexOf(m[1].slice(0, 3).toLowerCase())) >= 0 && k % 3 === 0) { y = m[3]; mo = k / 3 + 1; d = m[2] }
  else if ((m = /(?:^|\D)(\d{1,2})(?:st|nd|rd|th)? ([A-Za-z]{3,9})\.?,? ((?:19|20)\d\d)/.exec(s)) && (k = FILE_MONTHS.indexOf(m[2].slice(0, 3).toLowerCase())) >= 0 && k % 3 === 0) { y = m[3]; mo = k / 3 + 1; d = m[1] }
  else if ((m = /(?:^|\D)(\d{1,2})([.\/])(\d{1,2})\2((?:19|20)\d\d)(?!\d)/.exec(s)) && (m[2] === "." || m[1] > 12 || m[3] > 12)) { k = m[2] === "/" && m[3] > 12; y = m[4]; mo = k ? m[1] : m[3]; d = k ? m[3] : m[1] }   // 31.12.2024 has its day first; which of 5/3/2024 is the day nobody can say
  else return "";
  k = new Date(Date.UTC(y, mo - 1, d)); if (k.getUTCMonth() !== mo - 1 || k.getUTCDate() !== Number(d)) return "";
  rest = s.slice(m.index + m[0].length); y += "-" + two(mo) + "-" + two(d);
  m = /^[T ,_-]*(?:at )?(\d{1,2})[:_.h-](\d\d)(?:[:_.-](\d\d))?(?:\.\d+)?(?: ?([AaPp])\.?[Mm]\.?)?(?: ?(Z|UTC|GMT|[+-]\d\d:?\d\d))?(?!\d)/.exec(rest);
  if (!m || Number(m[1]) > 23 || Number(m[2]) > 59) return y;
  k = Number(m[1]); if (m[4]) k = k % 12 + (/p/i.test(m[4]) ? 12 : 0);
  return y + "T" + two(k) + ":" + m[2] + (m[3] ? ":" + m[3] : "") + (m[5] ? /^[+-]/.test(m[5]) ? m[5] : "Z" : "");
}

function fileAll(v, path) {   // every value at a path of a JSON value
  var xs = [v];
  if (path) String(path).split(".").forEach(function (k) {
    var next = [];
    xs.forEach(function (x) { (Array.isArray(x) ? x : [x]).forEach(function (y) { if (y && typeof y === "object" && Object.hasOwn(y, k) && y[k] !== null && y[k] !== "") next.push(y[k]) }) });
    xs = next;
  });
  return xs;
}
function fileOne(v, paths) { var out; String(paths || "").split("|").some(function (p) { var x = p ? fileAll(v, p)[0] : undefined; if (x === undefined) return false; out = x; return true }); return out }
function fileStr(v) {   // words in a field: a text, a number, or a list of runs of text
  if (Array.isArray(v)) return v.map(function (x) { return typeof x === "string" ? x : x && typeof x.text === "string" ? x.text : "" }).join("");
  return typeof v === "string" ? v.trim() : typeof v === "number" ? String(v) : "";
}

function fileRule(f) {   // a form's row with its patterns made ready
  var r = { f: f };
  ["has", "files", "not", "leave", "names", "groups", "among", "trail", "twin"].forEach(function (k) { r[k] = f[k] ? new RegExp(f[k], "i") : null });
  r.skip = f.skip ? new RegExp(f.skip) : null;
  ["line", "turns", "titles"].forEach(function (k) { r[k] = String(f[k] || "").split("\n").filter(Boolean).map(function (x) { return new RegExp(x, k === "titles" ? "i" : "") }) });
  return r;
}
function fileTitle(r, name) {   // the title a pattern finds in this name, else the name as it is
  for (var i = 0; i < r.titles.length; i++) { var m = r.titles[i].exec(name); if (m && m.groups && m.groups.title && m.groups.title.trim()) return fileLine(m.groups.title, 300) }
  return fileLine(name, 300);
}
async function fileItem(st, id, x) {   // an item, with the key and the hash it goes by
  x.text = fileClean(x.text).replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
  if (!x.text) throw new Error("none");
  x.path = fileLine(x.path, 500);
  x.key = await fileHash(st.rule.f.key + "\n" + id); x.hash = await fileHash(JSON.stringify([x.title, st.rule.f.shape === "text" ? "" : x.at || "", x.who || [], x.text]));   // a document's day is often only its export's
  Object.keys(x).forEach(function (k) { if (x[k] === "" || x[k] === undefined || (Array.isArray(x[k]) && !x[k].length)) delete x[k] });
  return x;
}

// ── days: files that list messages ─────────────────────────────────────────────────────────────────────────────────────────────────────
function fileSigned(s, names, marks) {   // the marks a chat's export keeps in its words: who, which group, which address
  if (marks !== "angle") return s;
  return fileSigns(s.replace(/<([@#!]?)([^<>|\n]{1,2000})(?:\|([^<>\n]{0,2000}))?>/g, function (all, sign, to, says) {
    if (sign === "@") return "@" + (names[to] || says || to);
    if (sign === "#") return "#" + (says || (names["#" + to]) || to);
    if (sign === "!") return says || "@" + to.replace(/\^.*$/, "");
    if (/^mailto:/i.test(to)) return says || to.slice(7);
    return says ? fileLinked(says, to) : to;
  }));
}
function fileSaid(list) {   // messages as they read: 10:32 Name: words, a blank line between
  return list.map(function (m) { return (m.at ? m.at + " " : "") + (m.sub ? "\u21b3 " : "") + m.who + ": " + m.text.trim().replace(/\n\s*\n/g, "\n") }).join("\n\n");
}
function fileNamed(list) { var seen = fileMap(); return list.map(function (x) { return fileLine(x, 120) }).filter(function (x) { var k = x.toLowerCase(); if (!x || seen[k]) return false; seen[k] = true; return true }) }   // each name once

async function fileDays(st, u) {
  var r = st.rule, f = r.f, v = await fileJson(u.e), list = f.list ? fileOne(v, f.list) : v, by = new Map(), g = u.g, out = [];
  if (!Array.isArray(list)) throw new Error("broken");
  list.forEach(function (m) {
    if (!m || typeof m !== "object" || (r.skip && f.sort && r.skip.test(fileStr(fileOne(m, f.sort))))) return;
    var when = fileWhen(fileOne(m, f.at)), day = u.day || when.slice(0, 10), who = fileStr(fileOne(m, f.who)), words = fileStr(fileOne(m, f.text)), up = fileOne(m, f.reply);
    if (!words) words = String(f.more || "").split("|").filter(Boolean).map(function (p) { return fileAll(m, p).map(fileStr).filter(Boolean).join("\n") }).filter(Boolean)[0] || "";
    var also = f.also ? fileNamed(fileAll(m, f.also).map(fileStr)).join(", ") : "";
    if (!day || !(words || also)) return;
    if (!by.has(day)) by.set(day, []);
    by.get(day).push({ at: when.slice(11, 16), who: fileLine(st.names[who] || who || f.nobody || "", 120), sub: up !== undefined && String(up) !== String(fileOne(m, f.at)),
                       text: fileSigned(words, st.names, f.marks) + (also ? (words ? " " : "") + "(" + also + ")" : "") });
  });
  for (var day of Array.from(by.keys()).sort()) {
    var said = by.get(day);
    out.push(await fileItem(st, g.id + "/" + day, { title: g.title, day: day, at: day, who: fileNamed(said.map(function (m) { return m.who })), text: fileSaid(said), path: u.e.full, stamp: u.e.stamp, own: g.own }));
  }
  return out;
}
async function fileWho(st) {   // who is who, and what each group is named, from the files that say so
  var r = st.rule, f = r.f, by = fileMap();
  for (var e of st.entries) if (r.names && r.names.test(e.full)) (function (v) { (Array.isArray(v) ? v : []).forEach(function (x) { var n = fileStr(fileOne(x, f.named)); if (x && x.id && n) st.names[String(x.id)] = n }) })(await fileJson(e));
  for (e of st.entries) if (r.groups && r.groups.test(e.full)) (function (v, among) {
    (Array.isArray(v) ? v : []).forEach(function (x) {
      if (!x || !x.id) return;
      var within = Array.isArray(x.members) ? x.members.map(function (m) { return st.names[m] || String(m) }) : [];
      var g = { id: String(x.id), own: "yes", title: fileLine(among && within.length ? within.join(", ") : (f.mark || "") + String(x.name || x.id), 300) };
      by[g.id] = g; if (x.name) { by[String(x.name)] = g; st.names["#" + g.id] = String(x.name) }
    });
  })(await fileJson(e), !!(r.among && r.among.test(e.full)));
  return by;
}

// ── lines: a chat as plain text, one message from a line that starts with a time on ────────────────────────────────────────────────────
async function fileChat(st, e, first) {   // {title, days: Map(day -> messages), unsure, first}
  var r = st.rule, now = null, said = [], big = [0, 0], down = { d: 0, m: 0 }, last = { d: 0, m: 0 }, year = false, unsure = false;
  (await fileRaw(e)).split("\n").forEach(function (l) {
    var head = l.slice(0, 400), g = null;
    for (var i = 0; i < r.line.length && !g; i++) { var m = r.line[i].exec(head); if (m) g = m.groups }
    if (!g) { if (now) now.text += "\n" + l; return }
    now = { a: Number(g.d1), b: Number(g.d2), c: Number(g.d3), wide: g.d1.length === 4, h: Number(g.h), m: g.m, half: g.half || "", who: g.who || "", text: (g.text || "") + l.slice(400) };
    if (now.c < 100 && !now.wide) now.c += 2000;
    if (now.half) now.h = now.h % 12 + (/p/i.test(now.half) ? 12 : 0);
    said.push(now); if (now.wide) { year = true; return }
    big[0] = Math.max(big[0], now.a); big[1] = Math.max(big[1], now.b);
    ["d", "m"].forEach(function (k) { var x = now.c * 416 + (k === "d" ? now.b * 32 + now.a : now.a * 32 + now.b); if (x < last[k]) down[k]++; last[k] = x });
  });
  // which number is the day: one over 12 says so, else the order in which time never goes back, else what the viewer or their own clock says
  if (!year) {
    if (big[0] > 12 || big[1] > 12) first = big[0] > 12 ? "d" : "m";
    else if (down.d !== down.m) first = down.d < down.m ? "d" : "m";
    else { unsure = said.length > 0; first = first || (new Intl.DateTimeFormat(typeof navigator !== "undefined" ? navigator.language : undefined).formatToParts(new Date()).filter(function (x) { return x.type === "day" || x.type === "month" })[0].type === "day" ? "d" : "m") }
  }
  var two = function (n) { return (n < 10 ? "0" : "") + n }, days = new Map();
  said.forEach(function (x) {
    if (!x.who || (r.skip && r.skip.test(x.text)) || !x.text.trim()) return;
    var y = x.wide ? x.a : x.c, mo = x.wide ? x.b : first === "d" ? x.b : x.a, d = x.wide ? x.c : first === "d" ? x.a : x.b;
    if (mo < 1 || mo > 12 || d < 1 || d > 31) return;
    var day = y + "-" + two(mo) + "-" + two(d);
    if (!days.has(day)) days.set(day, []);
    days.get(day).push({ at: two(x.h) + ":" + x.m, who: fileLine(x.who, 120), text: x.text });
  });
  var name = fileStem(e.path); name = (r.trail ? name.replace(r.trail, "").trim() : name) || fileStem(e.from) || name;   // a name that says nothing: its zip's
  return { title: fileTitle(r, name), days: days, unsure: unsure, first: year ? "" : first };
}

// ── talk: who said what, a few files for each ──────────────────────────────────────────────────────────────────────────────────────────
function fileOf(r, path) {   // the name the files of one talk share: the path without a last word that only says what kind of file it is
  var parts = path.replace(/\.[A-Za-z0-9]{1,8}$/, "").split("/"), strip = function (x) { var n = /\s*\(\d+\)$/.exec(x), y = n ? x.slice(0, n.index) : x; y = (r.trail ? y.replace(r.trail, "") : y).trim(); return y ? y + (n ? n[0] : "") : "" };
  return parts.map(function (x, i) { var y = strip(x); return i === parts.length - 1 ? y : y ? x : "" }).filter(Boolean).join("/") || path;
}
function fileCues(s) {   // subtitles as lines of who and words
  return s.split(/\n{2,}/).map(function (b) { var l = b.split("\n"), k = l.findIndex(function (x) { return x.indexOf("-->") >= 0 });
    return k < 0 ? "" : l.slice(k + 1).join(" ").replace(/<v(?:\.[^ >]*)? ([^>]+)>/g, "$1: ").replace(/<[^>]*>/g, "").trim() }).filter(Boolean).join("\n");
}
function fileTurns(r, s) {   // {turns: [{who, text}], head: the lines before the first}, by the pattern most lines fit
  var lines = s.split("\n"), best = null, most = 0, turns = [], head = [], now = null;
  r.turns.forEach(function (x) { var n = 0; for (var i = 0; i < lines.length && i < 5000; i++) if (x.test(lines[i].slice(0, 400))) n++; if (n > most) { most = n; best = x } });
  lines.forEach(function (l) {
    var m = best && best.exec(l.slice(0, 400));
    if (m) turns.push(now = { who: fileLine(m.groups.who, 120), text: (m.groups.text || "") + l.slice(400) });
    else if (now) { if (l.trim()) now.text += (now.text ? "\n" : "") + l.trim() }
    else if (l.trim()) head.push(l.trim());
  });
  turns = turns.filter(function (t) { return t.text.trim() });
  return turns.length > 5 && !fileLikeTalk(turns) ? { turns: [], head: lines.filter(function (l) { return l.trim() }).slice(0, 40) } : { turns: turns, head: head };   // a new voice in each line: labels, nobody speaks
}
function fileVoices(turns) { return fileNamed(turns.map(function (t) { return t.who })) }
function fileLikeTalk(turns) { var n = fileVoices(turns).length; return turns.length >= 3 && n > 0 && (turns.length < 6 ? n < turns.length : n * 2 <= turns.length) }   // voices come back in a talk, labels in a form do not

function fileThere(f, v) {   // who was there: names, and an address only when no name fits it
  var names = [], mails = [];
  String(f.present || "").split("|").filter(Boolean).forEach(function (p) {
    fileAll(v, p).flat().forEach(function (x) { (typeof x === "string" ? x.split(/[,;\n]/) : [fileStr(fileOne(x, f.named))]).forEach(function (n) { n = n.trim(); if (n) (/^\S+@\S+$/.test(n) ? mails : names).push(n) }) });
  });
  return { names: fileNamed(names), mails: fileNamed(mails) };
}
function filePresent(voices, there) {
  var names = fileNamed(voices.concat(there.names)), low = names.join(" ").toLowerCase().split(/[^a-z0-9\u00df-\u024f\u0400-\u04ff]+/);
  return names.concat(there.mails.filter(function (m) { return !m.split("@")[0].toLowerCase().split(/[^a-z]+/).some(function (w) { return w.length > 2 && low.indexOf(w) >= 0 }) }));
}
function fileTalk(r, v) {   // what one JSON value says of a talk: {title, at, id, there, turns}
  var f = r.f, list = [], ids = fileMap();
  (function seek(x, deep) {   // the longest list whose entries hold words, and who said them
    if (!x || typeof x !== "object" || deep > 4) return;
    if (Array.isArray(x)) {
      var some = x.slice(0, 40).filter(function (y) { return y && typeof y === "object" && fileStr(fileOne(y, f.text)) });
      if (x.length > list.length && some.length * 2 > Math.min(40, x.length) && some.some(function (y) { return fileOne(y, f.who) !== undefined })) list = x;
      if (deep) return;
    }
    Object.keys(x).slice(0, 200).forEach(function (k) { seek(x[k], deep + 1) });
  })(v, 0);
  String(f.present || "").split("|").filter(Boolean).forEach(function (p) { fileAll(v, p).flat().forEach(function (x) { if (x && x.id !== undefined && fileStr(fileOne(x, f.named))) ids[String(x.id)] = fileStr(fileOne(x, f.named)) }) });
  var turns = list.map(function (x) { var w = fileStr(fileOne(x, f.who)); return { who: fileLine(ids[w] || w, 120), text: fileStr(fileOne(x, f.text)) } }).filter(function (t) { return t.text });
  if (!turns.length && typeof fileOne(v, f.whole) === "string") turns = fileTurns(r, fileOne(v, f.whole)).turns;
  return { title: fileStr(fileOne(v, f.title)), at: fileWhen(fileOne(v, f.at)), id: fileStr(fileOne(v, f.id)), there: fileThere(f, v), turns: turns };
}
function fileMany(r, v) {   // the talks in one file: its list of them, else itself
  var f = r.f, one = function (x) { return x && typeof x === "object" && !Array.isArray(x) && fileOne(x, f.title) !== undefined && fileWhen(fileOne(x, f.at)) !== "" }, many = null;
  if (one(v)) return [v];
  (function seek(x, deep) {
    if (many || !x || typeof x !== "object" || deep > 3) return;
    if (Array.isArray(x)) { if (x.length && x.slice(0, 20).every(one)) many = x; return }
    Object.keys(x).slice(0, 200).forEach(function (k) { seek(x[k], deep + 1) });
  })(v, 0);
  return many || [v];
}
function fileKeep(a, b) {   // what two files say of one talk: a's, and b's where a says nothing
  var w = a.turns.length ? a : b;
  return { title: a.title || b.title, at: a.at.length >= b.at.length ? a.at : b.at, id: a.id || b.id, turns: w.turns, path: w.path, head: a.head || b.head,
           there: { names: fileNamed(a.there.names.concat(b.there.names)), mails: fileNamed(a.there.mails.concat(b.there.mails)) } };
}
var FILE_NOTHING = { title: "", at: "", id: "", turns: [], there: { names: [], mails: [] } };

async function fileTalksIn(st, e) {   // the talks in one file, of any ending
  var r = st.rule, ext = fileExt(e.path), v, t;
  if (ext === "json") return fileMany(r, await fileJson(e)).map(function (x) { return Object.assign(fileTalk(r, x), { path: e.full }) });
  if (ext === "csv" || ext === "tsv") {
    v = fileRows(await fileRaw(e)); t = (v.shift() || []).map(function (h) { return h.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_") });
    return [Object.assign(fileTalk(r, v.map(function (row) { var o = {}; t.forEach(function (h, i) { if (h) o[h] = row[i] }); return o })), { path: e.full })];
  }
  v = ext === "srt" || ext === "vtt" ? fileCues(await fileRaw(e)) : (await fileText(e, {})).text;
  v = fileClean(v).replace(/\*\*|__/g, "").replace(/\n\s*([\[(]?\d{1,3}:\d\d(?::\d\d)?[\])]?)[ \t]*(?=\n|$)/g, " $1"); t = fileTurns(r, v);   // a time on a line of its own goes with the line over it
  if (!t.turns.length && (ext === "srt" || ext === "vtt") && v.trim()) t.turns = [{ who: "", text: v.replace(/\s*\n\s*/g, " ").trim() }];   // subtitles are said, by whom they may not know
  return [Object.assign({}, FILE_NOTHING, { turns: t.turns, head: t.head, path: e.full })];
}
async function fileTalkOf(st, u, left) {
  var r = st.rule, f = r.f, got = u.says || FILE_NOTHING, out = [], order = ["json", "vtt", "srt", "txt", "md", "csv", "docx", "pdf", "html"];
  if (!got.turns.length) for (var e of u.files.slice().sort(function (a, b) { return order.indexOf(fileExt(a.path)) - order.indexOf(fileExt(b.path)) })) {
    if (r.leave && r.leave.test(e.path)) continue;
    try {
      var many = await fileTalksIn(st, e);
      if (many.length > 1) { for (var x of many) out = out.concat(await fileTalkOf(st, { says: x, files: [], full: e.full, name: x.title, stamp: e.stamp }, left)); return out }
      got = fileKeep(got, many[0]);
    } catch (err) { left.push({ path: e.full, why: fileWhy(err) }) }
    if (got.turns.length) break;
  }
  if (!got.turns.length) { if (!left.length) left.push({ path: (u.files.filter(function (e) { return fileExt(e.path) !== "json" && !(r.leave && r.leave.test(e.path)) })[0] || { full: u.full }).full, why: "voices" }); return [] }
  var also = st.index[got.id] || st.index[(got.title || fileBase(u.name)).toLowerCase()]; if (also) got = fileKeep(got, also);
  var turns = [];   // one voice's sentences in a row are one turn, up to a length a reader can follow
  got.turns.forEach(function (t) { var p = turns[turns.length - 1]; if (p && p.who === t.who && p.text.length + t.text.length < 1200) p.text += " " + t.text; else turns.push({ who: t.who, text: t.text }) });
  var head = (got.head || []).slice(0, 12), when = got.at || head.map(fileWhen).filter(Boolean)[0] || fileWhen(fileBase(u.name)) || fileWhen(u.name), name = fileBase(u.name);
  if (name.indexOf(" ") < 0) name = name.replace(/_/g, " ");
  var bare = name.replace(/(?:^|[\s_.,-]+)(?:(?:19|20)\d\d[-_.]?\d\d[-_.]?\d\d|\d{1,2}\.\d{1,2}\.(?:19|20)\d\d)(?:[T\s_-]+\d\d[-_:.h]\d\d(?:[-_:.]\d\d)?Z?)?(?=$|[\s_.,-])/, " ").trim().replace(/^[\s_.,-]+|[\s_.,-]+$/g, "");
  var title = fileLine(got.title || bare || name, 300), voices = fileVoices(turns), who = filePresent(voices, got.there);
  if (!who.length && f.nobody) who = [f.nobody];
  var id = got.id || title + "\n" + when.slice(0, 10) + "\n" + turns.slice(0, 3).map(function (t) { return t.text }).join(" ").slice(0, 300);
  return [await fileItem(st, id, { title: title, at: when, day: when.slice(0, 10), who: who.slice(0, 200), text: turns.map(function (t) { return (t.who || f.nobody || "") + ": " + t.text }).join("\n\n"), path: got.path || u.full, stamp: u.stamp, own: got.id ? "yes" : "", id: got.id })];
}

// ── text: documents ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
async function fileDoc(st, u) {
  var r = st.rule, f = r.f, e = u.e, x = await fileText(e, { root: f.root, head: f.head, note: f.note }), stem = fileStem(e.path);
  if (!/^(md|markdown|csv|tsv)$/.test(fileExt(e.path))) x.text = fileApart(fileClean(x.text));
  var title = fileTitle(r, /^(x?html?|md|markdown)$/.test(fileExt(e.path)) && x.title || stem), id = u.g.id || "";
  var when = fileWhen(x.at) || fileWhen((String(x.note || "").match(/[^,]*\d{4}[^,]*$/) || [""])[0]) || fileWhen(x.note) || e.at;   // what it says of itself, else its file's
  return [await fileItem(st, id || u.path, { title: title || stem, at: when, day: when.slice(0, 10), text: x.text, path: e.full, stamp: e.stamp,
    own: id ? "yes" : "", id: id, url: id && /^https:\/\//.test(f.url || "") ? f.url.replace("{id}", encodeURIComponent(id)) : "" })];
}

// ── open, pick, read ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
async function fileKnow(st) {   // the form these files look like: by a path that says so, else by what is inside most of a few of them
  var forms = st.forms, r, i;
  for (i = 0; i < forms.length; i++) { r = fileRule(forms[i]); if (r.has && st.entries.some(function (x) { return r.has.test(x.full) }) && (!r.files || st.entries.some(function (x) { return r.files.test(x.full) }))) return forms[i].key }
  var words = st.entries.filter(function (x) { return FILE_WORDS.test(x.path) && x.size && x.size < 8 * 1048576 });
  var some = function (xs) { var step = Math.max(1, Math.floor(xs.length / 12)); return xs.filter(function (x, k) { return k % step === 0 }).slice(0, 12) };
  var most = async function (xs, f) { var n = 0; for (var x of xs) try { if (await f(x)) n++ } catch (err) { /* one that cannot be read says nothing */ } return n > 0 && n * 2 >= xs.length };
  for (i = 0; i < forms.length; i++) {
    r = st.rule = fileRule(forms[i]);
    if (forms[i].shape === "lines" && await most(some(words), async function (e) {
      if (fileExt(e.path) !== "txt") return false;
      var top = (await fileRaw(e)).split("\n").filter(function (l) { return l.trim() }).slice(0, 30), n = top.filter(function (l) { return r.line.some(function (x) { return x.test(l.slice(0, 400)) }) }).length;
      return n >= 3 || (n && n * 2 >= top.length);
    })) return forms[i].key;
    if (forms[i].shape === "talk") {
      var by = new Map(); words.forEach(function (e) { if (r.leave && r.leave.test(e.path)) return; var n = fileOf(r, e.path); if (!by.has(n)) by.set(n, []); by.get(n).push(e) });
      if (await most(some(Array.from(by.values())), async function (files) {   // a talk may come as a few files, its words in one
        for (var e of files.slice(0, 4)) if ((await fileTalksIn(st, e)).some(function (x) { return fileLikeTalk(x.turns) })) return true;
        return false;
      })) return forms[i].key;
    }
  }
  return (forms.filter(function (f) { return f.shape === "text" && !f.has })[0] || forms[forms.length - 1]).key;
}

async function filePick(st, key, first) {
  var form = st.forms.filter(function (x) { return x.key === key })[0]; if (!form) throw new Error("none");
  var r = st.rule = fileRule(form), kinds = fileMap(), take = [], left = [], units = [], unsure = false, shape = form.shape, fuller = fileMap(), seen = fileMap();
  st.names = fileMap(); st.index = fileMap();
  if (r.twin) st.entries.forEach(function (e) { if (r.twin.test(e.full)) fuller[e.full.replace(r.twin, "")] = true });
  st.entries.forEach(function (e) {
    if ((r.not && r.not.test(e.full)) || (r.names && r.names.test(e.full)) || (r.groups && r.groups.test(e.full)) || fuller[e.full]) return;
    var m = r.files ? r.files.exec(e.full) : null, x = fileExt(e.path) || "?";
    if ((r.files && !m) || !FILE_WORDS.test(e.path)) { kinds[x] = (kinds[x] || 0) + 1; return }
    take.push({ e: e, g: m && m.groups || {} });
  });
  if (shape === "days") {
    var by = await fileWho(st);
    take.forEach(function (t) { var n = t.g.group || fileStem(t.e.path), g = by[n] || { id: n, own: "", title: fileLine((form.mark || "") + n, 300) }; units.push({ e: t.e, g: g, day: t.g.day || "", at: t.g.day || "", say: g.title }) });
  } else if (shape === "lines") {
    for (var t of take) try {
      var c = await fileChat(st, t.e, first); if (!c.days.size) { left.push({ path: t.e.full, why: "none" }); continue }
      unsure = unsure || c.unsure; first = c.first || first;
      c.days.forEach(function (said, day) { units.push({ chat: c.title, said: said, at: day, e: t.e, say: c.title }) });
    } catch (err) { left.push({ path: t.e.full, why: fileWhy(err) }) }
  } else if (shape === "talk") {
    var groups = new Map(), json = take.filter(function (t) { return fileExt(t.e.path) === "json" }), large = json.filter(function (t) { return t.e.size > 65536 }), says = new Map();
    var few = large.length <= 20 && large.reduce(function (n, t) { return n + t.e.size }, 0) < 256 * 1048576;
    for (t of json) if (t.e.size <= 65536 || few) try {   // what small ones say (when, which) sets the order; a large one may hold every talk there is
      var many = await fileTalksIn(st, t.e);
      if (many.length === 1) says.set(t.e, many[0]);
      else { t.many = true; many.forEach(function (x, i) { if (x.turns.length) units.push({ says: x, files: [], full: t.e.full, name: x.title, at: x.at, stamp: t.e.stamp, say: x.title }); else [x.id, x.title.toLowerCase()].forEach(function (k) { if (k && !st.index[k]) st.index[k] = x }) }) }
    } catch (err) { left.push({ path: t.e.full, why: fileWhy(err) }); t.many = true }
    take.forEach(function (t) { if (t.many) return; var n = fileOf(r, t.e.path); if (!groups.has(n)) groups.set(n, []); groups.get(n).push(t.e) });
    groups.forEach(function (files, n) {
      var x = files.map(function (e) { return says.get(e) }).filter(Boolean).reduce(fileKeep, FILE_NOTHING), also = st.index[(x.title || fileBase(n)).toLowerCase()];
      if (also) x = fileKeep(x, also);
      if (files.every(function (e) { return r.leave && r.leave.test(e.path) })) { left.push({ path: files[0].full, why: "none" }); return }
      units.push({ says: x, files: files, name: n, full: files[0].full, at: x.at || fileWhen(fileBase(n)) || fileWhen(n), stamp: files[0].stamp, say: x.title || fileBase(n) });
    });
  } else take.forEach(function (t) {
    var p = t.e.path; if (seen[p]) p = t.e.from + "/" + p; seen[p] = true;   // two of one name in two zips stay two
    units.push({ e: t.e, g: t.g, path: p, at: t.e.at, say: p });
  });
  units.forEach(function (u, i) { u.i = i });
  units.sort(function (a, b) { return a.at === b.at ? a.i - b.i : !a.at ? -1 : !b.at ? 1 : a.at < b.at ? -1 : 1 });
  st.units = units;
  var dated = shape === "text" ? [] : units.map(function (u) { return u.at.slice(0, 10) }).filter(Boolean);
  return { units: units.length, from: dated[0] || "", to: dated[dated.length - 1] || "", unsure: unsure, first: unsure ? first : "", left: left, kinds: Object.keys(kinds).map(function (k) { return [k, kinds[k]] }).sort(function (a, b) { return b[1] - a[1] }) };
}

async function fileRead(st, i) {
  var u = st.units[i], shape = st.rule.f.shape, left = [], items = [];
  if (!u) throw new Error("none");
  try {
    if (shape === "days") items = await fileDays(st, u);
    else if (shape === "lines") items = [await fileItem(st, u.chat + "/" + u.at, { title: u.chat, day: u.at, at: u.at, who: fileNamed(u.said.map(function (m) { return m.who })), text: fileSaid(u.said), path: u.e.full, stamp: u.e.stamp })];
    else if (shape === "talk") items = await fileTalkOf(st, u, left);
    else items = await fileDoc(st, u);
  } catch (err) { left.push({ path: u.e ? u.e.full : u.full, why: fileWhy(err) }) }
  return { items: items, left: left };
}

function fileServe(port) {   // one question at a time, in the order they come
  var st = null, line = Promise.resolve();
  port.onmessage = function (ev) {
    var q = ev.data || {};
    line = line.then(async function () {
      if (q.do === "open") {
        var got = await fileEntries(q.files); if (!got.entries.length) throw new Error(got.bad.length ? got.bad[0].why : "none");
        st = { forms: q.forms, entries: got.entries, units: [], names: fileMap(), index: fileMap() };
        return { form: await fileKnow(st), files: got.entries.length, bad: got.bad };
      }
      if (!st) throw new Error("none");
      return q.do === "pick" ? filePick(st, q.form, q.first) : fileRead(st, q.unit);
    }).then(function (ok) { ["left", "bad"].forEach(function (k) { if (ok[k]) ok[k].forEach(function (x) { x.path = fileLine(x.path, 500) }) }); port.postMessage({ n: q.n, ok: ok }) }, function (err) { port.postMessage({ n: q.n, bad: fileWhy(err) }) });
  };
}

if (typeof module !== "undefined") module.exports = { fileServe, fileEntries, fileText, fileHtml, fileDocx, fileRows, fileDecode, fileHash, fileWhen, fileMark, fileRule, fileTurns, fileOf, fileExt, zipList, zipBlob };
else if (typeof importScripts === "function") fileServe(self);   // in its own thread; loaded by a page it only stands ready
