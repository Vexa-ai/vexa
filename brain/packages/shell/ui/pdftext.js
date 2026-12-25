/* Shell · pdftext.js: the words of a pdf. files.js loads it, in its own thread, with the first pdf it meets: filePdf(buffer) -> {text, at}, or an Error whose
   message is the word it is left out with: locked (a password, or a lock against copying), none (pictures of pages, no words in them), broken.
   It reads what the file says, never its picture. The objects are found wherever they stand, so a damaged index does not matter and the last version of
   one wins. Pages go in their order, each page's strings in the order it draws them, letters by the fonts' own tables. Where a string begins, beside the end
   of the one before, tells whether it goes on, is a word further, on the next line or in the next paragraph. */
var filePdf = (function () {
  "use strict";
  const MOST = 2e8, PAGES = 5000, DEEP = 8;   // bytes one stream may unpack to, pages read, forms drawn inside forms
  const NONE = "\\0\\t\\n\\f\\r ", END = NONE + "()<>\\[\\]{}\\/%";
  const NUM = /[+-]?(?:\d+\.?\d*|\.\d+)/y, REG = new RegExp("[^" + END + "]+", "y"), REF = new RegExp("(\\d+)[" + NONE + "]+\\d+[" + NONE + "]+R(?=[" + END + "]|$)", "y");
  const ESC = { n: "\n", r: "\r", t: "\t", b: "\b", f: "\f", "\n": "", "\r": "" };

  // ── What the file is made of: numbers, "/names", strings, lists, tables of "/name": value, references, words ──────────────────────────────
  class Word { constructor(w) { this.w = w } }
  class Str { constructor(s) { this.s = s } }              // its bytes, a character each
  class Ref { constructor(n) { this.n = n } }
  class Stream { constructor(d, at) { this.d = d; this.at = at } }
  const chars = b => { const o = []; for (let i = 0; i < b.length; i += 32768) o.push(String.fromCharCode.apply(null, b.subarray(i, i + 32768))); return o.join("") };
  const unhex = h => { let o = ""; h = h.replace(/[^0-9A-Fa-f]/g, ""); for (let i = 0; i < h.length; i += 2) o += String.fromCharCode(parseInt((h.slice(i, i + 2) + "0").slice(0, 2), 16)); return o };
  const isWord = (v, w) => v instanceof Word && v.w === w, isTable = v => !!v && typeof v === "object" && Object.getPrototypeOf(v) === null;

  class Reader {   // one value after another; undefined at the end
    constructor(s, p) { this.s = s; this.p = p || 0 }
    blank() {
      const s = this.s;
      for (;;) { let c = s.charCodeAt(this.p); if (c === 32 || c === 10 || c === 13 || c === 9 || c === 0 || c === 12) this.p++; else if (c === 37) { while (this.p < s.length && (c = s.charCodeAt(this.p)) !== 10 && c !== 13) this.p++ } else return }
    }
    take(r) { r.lastIndex = this.p; const m = r.exec(this.s); if (m) this.p += m[0].length; return m }
    next() {
      this.blank(); const s = this.s, c = s[this.p]; let m, k, v;
      if (c === undefined) return undefined;
      if (c === "/") { this.p++; m = this.take(REG); return "/" + (m ? m[0].replace(/#([0-9A-Fa-f]{2})/g, (all, h) => String.fromCharCode(parseInt(h, 16))) : "") }
      if (c === "(") return this.string();
      if (c === "<" && s[this.p + 1] !== "<") { k = s.indexOf(">", this.p); if (k < 0) k = s.length; v = new Str(unhex(s.slice(this.p + 1, k))); this.p = k + 1; return v }
      if (c === "<") {
        this.p += 2; v = Object.create(null);
        for (;;) { k = this.next(); if (k === undefined || isWord(k, ">>")) return v; if (typeof k !== "string") continue; m = this.next(); if (m === undefined || isWord(m, ">>")) return v; v[k] = m }
      }
      if (c === ">") { this.p += s[this.p + 1] === ">" ? 2 : 1; return new Word(">>") }
      if (c === "[") { this.p++; v = []; for (;;) { k = this.next(); if (k === undefined || isWord(k, "]")) return v; v.push(k) } }
      if (c === "]" || c === "{" || c === "}" || c === ")") { this.p++; return new Word(c) }
      if (c >= "0" && c <= "9" && (m = this.take(REF))) return new Ref(Number(m[1]));
      if ((m = this.take(NUM))) return Number(m[0]);
      v = this.take(REG)[0]; return v === "true" ? true : v === "false" ? false : v === "null" ? null : new Word(v);
    }
    string() {
      const s = this.s; let p = this.p + 1, from = p, deep = 1, o = "", c, m;
      for (; p < s.length; p++) {
        c = s[p];
        if (c === "\\") {
          o += s.slice(from, p);
          if ((m = /^[0-7]{1,3}/.exec(s.substr(p + 1, 3)))) { o += String.fromCharCode(parseInt(m[0], 8) & 255); p += m[0].length }
          else { c = s[p + 1] || ""; o += ESC[c] !== undefined ? ESC[c] : c; p += c === "\r" && s[p + 2] === "\n" ? 2 : 1 }
          from = p + 1;
        } else if (c === "(") deep++; else if (c === ")" && !--deep) break;
      }
      this.p = p + 1; return new Str(o + s.slice(from, p));
    }
  }

  // ── Packed bytes ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
  const L_BASE = [3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258], L_MORE = [0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0];
  const D_BASE = [1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577], D_MORE = [0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13];
  const ORDER = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15];
  function growing(first) {
    let b = new Uint8Array(first), n = 0;
    return { put(x) { if (n === b.length) this.room(1); b[n++] = x }, room(k) { if (n + k > MOST) throw new Error("size"); if (n + k > b.length) { const c = new Uint8Array(Math.min(MOST, Math.max(n + k, b.length * 2))); c.set(b); b = c } },
             back(d, k) { if (d > n) throw new Error("broken"); this.room(k); for (; k; k--, n++) b[n] = b[n - d] }, all() { return b.subarray(0, n) } };
  }
  function codes(lens) {   // a table from the next bits to “symbol, its length”
    const count = new Uint16Array(17), from = new Uint16Array(17); let max = 1, at = 0;
    for (const l of lens) { count[l]++; if (l > max) max = l } count[0] = 0;
    for (let i = 1; i <= max; i++) { at = (at + count[i - 1]) << 1; from[i] = at }
    const t = new Int32Array(1 << max);
    lens.forEach((l, i) => { if (!l) return; let c = from[l]++, r = 0; for (let k = 0; k < l; k++) { r = r << 1 | c & 1; c >>= 1 } for (let j = r; j < t.length; j += 1 << l) t[j] = i << 4 | l });
    return { t: t, max: max };
  }
  let FIXED = null;
  function inflate(b) {   // what can be undone of it: a stream cut short, or with bytes behind its end, still gives what it holds
    const out = growing(b.length * 4 + 256); let p = (b[0] & 15) === 8 && ((b[0] << 8 | b[1]) % 31) === 0 ? 2 : 0, hold = 0, have = 0, last = 0;
    const bits = n => { while (have < n) { if (p > b.length + 8) throw new Error("cut"); hold |= (b[p++] || 0) << have; have += 8 } const v = hold & ((1 << n) - 1); hold >>>= n; have -= n; return v };
    const symbol = c => { while (have < c.max) { if (p > b.length + 8) throw new Error("cut"); hold |= (b[p++] || 0) << have; have += 8 } const e = c.t[hold & ((1 << c.max) - 1)], l = e & 15; if (!l) throw new Error("broken"); hold >>>= l; have -= l; return e >> 4 };
    try {
      while (!last) {
        last = bits(1); const kind = bits(2); let lit, dist;
        if (kind === 0) { hold = 0; p -= have >> 3; have = 0; let n = b[p] | b[p + 1] << 8; p += 4; for (; n > 0 && p < b.length; n--) out.put(b[p++]); if (n > 0) break; continue }
        if (kind === 3) break;
        if (kind === 1) { if (!FIXED) { const l = []; for (let i = 0; i < 288; i++) l.push(i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8); FIXED = [codes(l), codes(new Array(30).fill(5))] } lit = FIXED[0]; dist = FIXED[1] }
        else {
          const nl = bits(5) + 257, nd = bits(5) + 1, nc = bits(4) + 4, cl = new Array(19).fill(0), l = []; for (let i = 0; i < nc; i++) cl[ORDER[i]] = bits(3);
          const c = codes(cl); while (l.length < nl + nd) { const v = symbol(c); if (v < 16) l.push(v); else { const of = v === 16 ? l[l.length - 1] || 0 : 0; for (let n = v === 16 ? 3 + bits(2) : v === 17 ? 3 + bits(3) : 11 + bits(7); n; n--) l.push(of) } }
          lit = codes(l.slice(0, nl)); dist = codes(l.slice(nl, nl + nd));
        }
        for (;;) { const v = symbol(lit); if (v < 256) out.put(v); else if (v === 256) break; else { const n = L_BASE[v - 257] + bits(L_MORE[v - 257]), d = symbol(dist); out.back(D_BASE[d] + bits(D_MORE[d]), n) } }
      }
    } catch (e) { if (e.message === "size") throw e }
    return out.all();
  }
  function lzw(b, early) {
    const out = growing(b.length * 4 + 256); let hold = 0, have = 0, size = 9, list = [], was = null;
    const fresh = () => { list = []; for (let i = 0; i < 256; i++) list.push([i]); list.push([], []); size = 9; was = null }; fresh();
    for (const x of b) {
      hold = (hold << 8 | x) & 0xffffff; have += 8; if (have < size) continue;
      const v = hold >> (have - size) & ((1 << size) - 1); have -= size;
      if (v === 257) break; if (v === 256) { fresh(); continue }
      const e = v < list.length ? list[v] : was ? was.concat(was[0]) : null; if (!e) break; e.forEach(y => out.put(y));
      if (was && list.length < 4096) list.push(was.concat(e[0])); was = e; const n = list.length + early; size = n < 512 ? 9 : n < 1024 ? 10 : n < 2048 ? 11 : 12;
    }
    return out.all();
  }
  function a85(b) {
    const out = growing(b.length); let v = 0, n = 0;
    for (const x of b) { if (x === 126) break; if (x === 122 && !n) { for (let i = 0; i < 4; i++) out.put(0); continue } if (x < 33 || x > 117) continue; v = v * 85 + x - 33; if (++n === 5) { for (let i = 24; i >= 0; i -= 8) out.put(v / 2 ** i & 255); v = n = 0 } }
    if (n > 1) { for (let i = n; i < 5; i++) v = v * 85 + 84; for (let i = 0; i < n - 1; i++) out.put(v / 2 ** (24 - 8 * i) & 255) } return out.all();
  }
  function runs(b) { const out = growing(b.length * 2); for (let i = 0; i < b.length && b[i] !== 128;) { const n = b[i++]; if (n < 128) { for (let k = 0; k <= n && i < b.length; k++) out.put(b[i++]) } else { for (let k = 257 - n; k; k--) out.put(b[i] || 0); i++ } } return out.all() }
  function rowed(b, row, one) {   // rows kept as differences, each with its own way of it before it (a png's)
    const n = Math.ceil(b.length / (row + 1)), o = new Uint8Array(n * row);
    for (let y = 0; y < n; y++) { const how = b[y * (row + 1)], at = y * row;
      for (let x = 0; x < row; x++) { const l = x >= one ? o[at + x - one] : 0, u = y ? o[at + x - row] : 0, c = y && x >= one ? o[at + x - row - one] : 0; let add = 0;
        if (how === 1) add = l; else if (how === 2) add = u; else if (how === 3) add = l + u >> 1; else if (how === 4) { const e = l + u - c, a = Math.abs(e - l), h = Math.abs(e - u), k = Math.abs(e - c); add = a <= h && a <= k ? l : h <= k ? u : c }
        o[at + x] = (b[y * (row + 1) + 1 + x] || 0) + add } }
    return o;
  }

  // ── The file: its objects by number ────────────────────────────────────────────────────────────────────────────────────────────────────────
  class File {
    constructor(bytes) {
      this.bytes = bytes; this.s = chars(bytes); this.objects = new Map(); this.known = new Map(); this.fonts = new Map(); this.heads = []; let m;
      const each = new RegExp("(\\d+)[" + NONE + "]+\\d+[" + NONE + "]+obj(?![A-Za-z])", "g"), packs = [];
      while ((m = each.exec(this.s))) {
        const o = { at: m.index + m[0].length, place: m.index }, head = this.s.substr(o.at, 400).split(/endobj|\d[\0\t\n\f\r ]+obj/)[0]; this.objects.set(Number(m[1]), o); if (/\/(?:ObjStm|XRef)(?![A-Za-z])/.test(head)) packs.push([Number(m[1]), o]);
        const long = /\/Length[\0\t\n\f\r ]+(\d+)(?!\d|[\0\t\n\f\r ]+\d+[\0\t\n\f\r ]+R)/.exec(head), from = /[>\0\t\n\f\r ]stream\r?\n/.exec(head);
        if (long && from && long.index < from.index) { const end = o.at + from.index + from[0].length + Number(long[1]); if (/^[\0\t\n\f\r ]*endstream/.test(this.s.substr(end, 24))) each.lastIndex = end }   // a file kept inside this one has objects of its own
      }
      for (const x of this.s.matchAll(/trailer/g)) { const d = new Reader(this.s, x.index + 7).next(); if (isTable(d)) this.heads.push(d) }
      const inside = [];
      for (const [n, o] of packs) { if (this.objects.get(n) !== o) continue; const x = this.load(n); if (!(x instanceof Stream)) continue; if (x.d["/Type"] === "/XRef") this.heads.push(x.d); else if (x.d["/Type"] === "/ObjStm") inside.push([x, o]) }
      if (this.heads.some(d => d["/Encrypt"])) throw new Error("locked");
      for (const [x, o] of inside) {   // objects packed together: each is newer than what stands before its pack
        const b = this.open(x); if (!b) continue; const s = chars(b), r = new Reader(s), first = this.number(x.d["/First"]), n = this.number(x.d["/N"]);
        for (let i = 0; i < n; i++) { const k = r.next(), at = r.next(); if (typeof k !== "number" || typeof at !== "number") break; const had = this.objects.get(k); if (!had || had.place < o.place) { this.objects.set(k, { at: first + at, place: o.place, s: s }); this.known.delete(k) } }
      }
    }
    load(n) {
      if (this.known.has(n)) return this.known.get(n); const o = this.objects.get(n); if (!o) return null;
      this.known.set(n, null); const r = new Reader(o.s || this.s, o.at); let v = r.next();
      if (isTable(v) && !o.s) { r.blank(); if (this.s.startsWith("stream", r.p)) { let p = r.p + 6; if (this.s[p] === "\r") p++; if (this.s[p] === "\n") p++; v = new Stream(v, p) } }
      if (v === undefined || v instanceof Word) v = null; this.known.set(n, v); return v;
    }
    get(v) { for (let i = 0; v instanceof Ref && i < 20; i++) v = this.load(v.n); return v === undefined || v instanceof Ref ? null : v }
    table(v) { v = this.get(v); return isTable(v) ? v : v instanceof Stream ? v.d : Object.create(null) }
    list(v) { v = this.get(v); return Array.isArray(v) ? v : [] }
    number(v, or) { v = this.get(v); return typeof v === "number" ? v : or || 0 }
    open(x) {   // a stream's bytes, unpacked; null when they are a picture's
      const s = this.s, long = this.get(x.d["/Length"]); let end = x.at + long, b;
      if (typeof long !== "number" || long < 0 || !/^[\0\t\n\f\r ]*endstream/.test(s.substr(end, 24))) { end = s.indexOf("endstream", x.at); if (end < 0) end = s.length; if (s[end - 1] === "\n") end--; if (s[end - 1] === "\r") end-- }
      b = this.bytes.subarray(x.at, end); const all = v => { v = this.get(v); return v === null ? [] : Array.isArray(v) ? v : [v] }, how = all(x.d["/Filter"]), more = all(x.d["/DecodeParms"]);
      for (let i = 0; i < how.length; i++) { const f = this.get(how[i]), p = this.table(more[i]);
        if (/^\/(?:FlateDecode|Fl|LZWDecode|LZW)$/.test(f)) { b = f[1] === "F" ? inflate(b) : lzw(b, this.number(p["/EarlyChange"], p["/EarlyChange"] === 0 ? 0 : 1)); const bits = this.number(p["/Colors"], 1) * this.number(p["/BitsPerComponent"], 8); if (this.number(p["/Predictor"]) >= 10) b = rowed(b, Math.ceil(this.number(p["/Columns"], 1) * bits / 8), Math.max(1, bits >> 3)) }
        else if (/^\/(?:ASCII85Decode|A85)$/.test(f)) b = a85(b); else if (/^\/(?:ASCIIHexDecode|AHx)$/.test(f)) b = Uint8Array.from(unhex(chars(b).split(">")[0]), c => c.charCodeAt(0)); else if (/^\/(?:RunLengthDecode|RL)$/.test(f)) b = runs(b); else return null }
      return b;
    }
    pages() {
      const got = [], seen = new Set();
      const walk = (v, res) => { if (v instanceof Ref) { if (seen.has(v.n)) return; seen.add(v.n) } const d = this.table(v), kids = this.list(d["/Kids"]); res = d["/Resources"] || res; if (kids.length) kids.forEach(k => walk(k, res)); else if (d["/Contents"] || d["/Type"] === "/Page") got.push({ d: d, res: res }) };
      this.heads.forEach(h => walk(this.table(h["/Root"])["/Pages"]));
      if (!got.length) Array.from(this.objects.entries()).sort((a, b) => a[1].place - b[1].place).forEach(([n]) => { const d = this.table(new Ref(n)); if (d["/Type"] === "/Page") got.push({ d: d, res: d["/Resources"] }) });
      return got.slice(0, PAGES);
    }
  }

  // ── Letters: what a font's codes stand for, and how wide each is ───────────────────────────────────────────────────────────────────────────
  const utf16 = h => { const s = unhex(h); if (s.length < 2) return s; let o = ""; for (let i = 0; i + 1 < s.length; i += 2) o += String.fromCharCode(s.charCodeAt(i) << 8 | s.charCodeAt(i + 1)); return o };
  const ANSI = "\u20ac\0\u201a\u0192\u201e\u2026\u2020\u2021\u02c6\u2030\u0160\u2039\u0152\0\u017d\0\0\u2018\u2019\u201c\u201d\u2022\u2013\u2014\u02dc\u2122\u0161\u203a\u0153\0\u017e\u0178";   // its codes 128 to 159; the others are the letters' own numbers
  const ROOTS = "\u2ec4\u897f\u2ec5\u89c1\u2ec6\u89d2\u2ec9\u8d1d\u2ecb\u8f66\u2ed3\u957f\u2ed4\u95e8\u2ed8\u9752\u2ed9\u97e6\u2eda\u9875\u2edb\u98ce\u2edc\u98de\u2edd\u98df\u2ee2\u9a6c\u2ee3\u9aa8\u2ee4\u9b3c\u2ee5\u9c7c\u2ee6\u9e1f\u2ee7\u5364\u2ee8\u9ea6\u2ee9\u9ec4\u2eec\u9f50\u2eee\u9f7f\u2ef0\u9f99\u2ef3\u9f9f\u2ec1\u864e";   // a sign's root -> the sign, where a font says the root
  const clean = s => s.replace(/[\u2ec1-\u2ef3]/g, c => { const i = ROOTS.indexOf(c); return i < 0 ? c : ROOTS[i + 1] }).replace(/[\u2f00-\u2fdf]/g, c => c.normalize("NFKC")).replace(/\uf0b7/g, "\u2022").replace(/[\ufb00-\ufb06]/g, c => ["ff", "fi", "fl", "ffi", "ffl", "st", "st"][c.charCodeAt(0) - 0xfb00]).replace(/[\0-\x08\x0b-\x1f\x7f\ue000-\uf8ff\ufffd]/g, "");
  function lettersOf(s) {   // a table the file gives: code -> letters
    const m = new Map(), hex = "<([0-9A-Fa-f\\s]*)>\\s*"; let x;
    for (const part of s.matchAll(/beginbf(char|range)([\s\S]*?)endbf/g)) {
      if (part[1] === "char") { for (x of part[2].matchAll(new RegExp(hex + "(?:" + hex + "|/([^\\s/<>]+))", "g"))) m.set(parseInt(x[1].replace(/\s/g, ""), 16), x[2] !== undefined ? utf16(x[2]) : glyph(x[3])) }
      else for (x of part[2].matchAll(new RegExp(hex + hex + "(?:" + hex + "|\\[([^\\]]*)\\])", "g"))) {
        const a = parseInt(x[1].replace(/\s/g, ""), 16), b = Math.min(parseInt(x[2].replace(/\s/g, ""), 16), a + 65535), many = x[4] !== undefined ? Array.from(x[4].matchAll(/<([^>]*)>/g), y => utf16(y[1])) : null, one = many ? "" : utf16(x[3]);
        for (let c = a; c <= b; c++) { if (many) { if (many[c - a] !== undefined) m.set(c, many[c - a]) } else if (one) m.set(c, one.slice(0, -1) + String.fromCharCode(one.charCodeAt(one.length - 1) + c - a)) }
      }
    }
    return m;
  }
  const NAMED = {}, MARKS = { acute: "\u0301", grave: "\u0300", circumflex: "\u0302", dieresis: "\u0308", tilde: "\u0303", ring: "\u030a", cedilla: "\u0327", caron: "\u030c", ogonek: "\u0328", macron: "\u0304", breve: "\u0306", dotaccent: "\u0307", hungarumlaut: "\u030b", commaaccent: "\u0326" };
  ("exclam=!|quotedbl=\"|numbersign=#|dollar=$|percent=%|ampersand=&|quotesingle='|parenleft=(|parenright=)|asterisk=*|plus=+|comma=,|hyphen=-|minus=\u2212|period=.|slash=/|colon=:|semicolon=;|less=<|equal==|greater=>|question=?|at=@|bracketleft=[|backslash=\\" +
   "|bracketright=]|asciicircum=^|underscore=_|grave=`|braceleft={|braceright=}|asciitilde=~|zero=0|one=1|two=2|three=3|four=4|five=5|six=6|seven=7|eight=8|nine=9|quoteleft=\u2018|quoteright=\u2019|quotedblleft=\u201c|quotedblright=\u201d|quotesinglbase=\u201a|quotedblbase=\u201e" +
   "|guillemotleft=\u00ab|guillemotright=\u00bb|guilsinglleft=\u2039|guilsinglright=\u203a|endash=\u2013|emdash=\u2014|bullet=\u2022|ellipsis=\u2026|periodcentered=\u00b7|middot=\u00b7|section=\u00a7|paragraph=\u00b6|copyright=\u00a9|registered=\u00ae|trademark=\u2122|degree=\u00b0|plusminus=\u00b1|multiply=\u00d7" +
   "|divide=\u00f7|fraction=\u2044|onehalf=\u00bd|onequarter=\u00bc|threequarters=\u00be|onesuperior=\u00b9|twosuperior=\u00b2|threesuperior=\u00b3|sterling=\u00a3|yen=\u00a5|cent=\u00a2|currency=\u00a4|Euro=\u20ac|euro=\u20ac|florin=\u0192|exclamdown=\u00a1|questiondown=\u00bf|germandbls=\u00df|ae=\u00e6|AE=\u00c6|oe=\u0153|OE=\u0152" +
   "|oslash=\u00f8|Oslash=\u00d8|lslash=\u0142|Lslash=\u0141|dotlessi=\u0131|eth=\u00f0|Eth=\u00d0|thorn=\u00fe|Thorn=\u00de|dcroat=\u0111|Dcroat=\u0110|ordfeminine=\u00aa|ordmasculine=\u00ba|dagger=\u2020|daggerdbl=\u2021|perthousand=\u2030|mu=\u00b5|sfthyphen=-|ff=ff|fi=fi|fl=fl|ffi=ffi|ffl=ffl|numero=\u2116|afii61352=\u2116")
    .split("|").forEach(x => { const i = x.indexOf("=", 1); NAMED[x.slice(0, i)] = x.slice(i + 1) });
  function glyph(name) {   // the letters a glyph's name says
    name = String(name).replace(/^\//, ""); if (name.length === 1) return name; if (/^(?:nb|nonbreaking)?spac/.test(name)) return " "; if (Object.hasOwn(NAMED, name)) return NAMED[name];
    let m = /^uni((?:[0-9A-F]{4})+)/.exec(name); if (m) return utf16(m[1]); if ((m = /^u([0-9A-F]{4,6})(?:\.|$)/.exec(name))) return parseInt(m[1], 16) < 0x110000 ? String.fromCodePoint(parseInt(m[1], 16)) : "";
    if ((m = /^afii(100\d\d)$/.exec(name))) { const n = Number(m[1]), low = n >= 10065 ? 48 : 0, k = n - low; if (k === 10023) return low ? "\u0451" : "\u0401"; if (k >= 10017 && k <= 10049) return String.fromCharCode(0x410 + (low ? 32 : 0) + k - 10017 - (k > 10023 ? 1 : 0)) }
    if ((m = /^([A-Za-z])([a-z]{4,12})$/.exec(name)) && Object.hasOwn(MARKS, m[2])) return (m[1] + MARKS[m[2]]).normalize("NFC");
    if ((m = /^([^.]+)\.[a-z0-9]+/.exec(name))) return glyph(m[1]); return name.includes("_") ? name.split("_").map(glyph).join("") : "";
  }
  const OLD = { 39: "\u2019", 96: "\u2018", 169: "'", 170: "\u201c", 174: "fi", 175: "fl", 177: "\u2013", 183: "\u2022", 185: "\u201e", 186: "\u201d", 188: "\u2026", 208: "\u2014" };   // where the oldest table of codes differs most
  function fontOf(file, ref) {   // -> {two: two bytes a code, say(code), wide(code): in thousandths, tall}
    const key = ref instanceof Ref ? ref.n : null; if (key !== null && file.fonts.has(key)) return file.fonts.get(key);
    const d = file.table(ref), two = file.get(d["/Subtype"]) === "/Type0", base = two ? file.table(file.list(d["/DescendantFonts"])[0]) : d, about = file.table(base["/FontDescriptor"]), table = file.get(d["/ToUnicode"]);
    let given = new Map(), say, wide, tall = 1; if (table instanceof Stream) { const b = file.open(table); if (b) given = lettersOf(chars(b)) }
    if (two) {
      const plain = /UCS2|UTF16/.test(String(file.get(d["/Encoding"]))), w = new Map(), list = file.list(base["/W"]), usual = file.number(base["/DW"], 1000);
      for (let i = 0; i < list.length;) { const a = file.number(list[i]), b = file.get(list[i + 1]); if (Array.isArray(b)) { b.forEach((x, k) => w.set(a + k, file.number(x))); i += 2 } else { const x = file.number(list[i + 2]); for (let c = a; c <= Math.min(b, a + 65535); c++) w.set(c, x); i += 3 } }
      say = c => given.has(c) ? given.get(c) : plain ? String.fromCharCode(c) : ""; wide = c => w.has(c) ? w.get(c) : usual;
    } else {
      const enc = file.get(d["/Encoding"]), of = typeof enc === "string" ? enc : isTable(enc) ? file.get(enc["/BaseEncoding"]) : null, names = new Map(), type1 = file.get(d["/Subtype"]) === "/Type1";
      const mac = of === "/MacRomanEncoding" ? new TextDecoder("macintosh") : null, own = file.get(about["/FontFile"]);
      if (!of && own instanceof Stream) { const b = file.open(own); if (b) for (const m of chars(b.subarray(0, 60000)).matchAll(/dup\s+(\d+)\s*\/(\S+)\s+put/g)) names.set(Number(m[1]), m[2]) }   // the font's own table, in its first part
      if (isTable(enc)) { let at = 0; file.list(enc["/Differences"]).forEach(x => { x = file.get(x); if (typeof x === "number") at = x; else if (typeof x === "string") names.set(at++, x) }) }
      say = c => { const g = given.get(c); if (g && clean(g)) return g; if (names.has(c)) { const n = glyph(names.get(c)); if (n) return n } return type1 && !of && !names.size && OLD[c] ? OLD[c] : c < 32 || names.has(c) ? "" : mac ? mac.decode(Uint8Array.of(c)) : c > 127 && c < 160 ? ANSI[c - 128] : String.fromCharCode(c) };
      const first = file.number(d["/FirstChar"]), ws = file.list(d["/Widths"]), fm = file.list(d["/FontMatrix"]), box = file.list(d["/FontBBox"]).map(x => file.number(x)), drawn = file.get(d["/Subtype"]) === "/Type3" && fm.length === 6;
      const miss = file.number(about["/MissingWidth"], /Courier|Mono/i.test(String(file.get(d["/BaseFont"]))) ? 600 : 500), k = drawn ? Math.abs(file.number(fm[0])) * 1000 : 1; if (drawn && box[3] - box[1] > 0) tall = Math.abs(file.number(fm[3])) * (box[3] - box[1]);
      wide = c => c >= first && c - first < ws.length ? file.number(ws[c - first]) * k : miss;
    }
    const memo = new Map(), f = { two: two, tall: tall, wide: wide, say: c => { let t = memo.get(c); if (t === undefined) memo.set(c, t = clean(String(say(c) || ""))); return t } };
    if (key !== null) file.fonts.set(key, f); return f;
  }

  // ── A page: its strings, set one after another ─────────────────────────────────────────────────────────────────────────────────────────────
  const by = (a, b) => [a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3], a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5]];
  const GAP = 0.15, RIGHT = /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]/, LEFT = /[A-Za-z\u00c0-\u058f\p{N}]/u, PAIR = "()[]{}<>\u00ab\u00bb";   // a gap between words in heights of the letters; letters read from the right, and from the left
  const flip = s => Array.from(s).reverse().map(c => { const i = PAIR.indexOf(c); return i < 0 ? c : PAIR[i ^ 1] }).join("");
  function turned(s) {   // a line as it is seen -> as it is read
    const n = Array.from(s).reduce((k, c) => k + (RIGHT.test(c) ? 1 : LEFT.test(c) ? -1 : 0), 0), part = new RegExp(n > 0 ? LEFT.source + "(?:[^" + RIGHT.source.slice(1) + "*" + LEFT.source + ")?" : RIGHT.source + "(?:[^A-Za-z\\u00c0-\\u058f\\p{N}]*" + RIGHT.source + ")?", "gu");
    return (n > 0 ? flip(s) : s).replace(part, flip).replace(/[\ufb1d-\ufdff\ufe70-\ufefc]/g, c => c.normalize("NFKC"));
  }
  class Sheet {
    constructor() { this.out = []; this.line = []; this.last = null; this.pitch = 0; this.lost = 0; this.held = 0 }
    put(t, x0, y0, x1, y1, tall) {
      const l = this.last, now = { t: t, x0: x0, y0: y0, x1: x1, y1: y1, tall: tall, gap: "" };
      if (l && t === l.t && t.trim() && Math.hypot(x0 - l.x0, y0 - l.y0) < tall * 0.12) return;   // the same string drawn twice, to look bold
      if (l) {
        const long = Math.hypot(l.x1 - l.x0, l.y1 - l.y0) || 1, ux = (l.x1 - l.x0) / long, uy = (l.y1 - l.y0) / long, dx = x0 - l.x1, dy = y0 - l.y1, along = dx * ux + dy * uy, down = Math.abs(dx * uy - dy * ux), big = Math.max(tall, l.tall) || 1;
        if (down < big * 0.5 && (along > -big * 0.7 || (RIGHT.test(t) && RIGHT.test(l.t)))) { if (along > big * GAP && !/\s$/.test(l.t) && !/^\s/.test(t)) now.gap = " " }
        else { const far = down < big * 0.5 ? false : this.pitch ? down > this.pitch * 1.3 && down > big * 1.25 : down > big * 1.9; this.end(); this.out.push(far ? "\n\n" : "\n"); if (down >= big * 0.5 && (!far || !this.pitch)) this.pitch = down }
      }
      this.line.push(now); this.last = now;
    }
    end() {
      let line = this.line; this.line = [];
      if (!line.some(p => RIGHT.test(p.t))) { line.forEach(p => this.out.push(p.gap, p.t)); return }
      line = line.sort((a, b) => a.x0 - b.x0); this.out.push(turned(line.map((p, i) => (i && p.x0 - line[i - 1].x1 > p.tall * GAP ? " " : "") + p.t).join("")).replace(/ {2,}/g, " "));
    }
  }
  function draw(file, sheet, text, res, ctm, deep) {
    if (deep > DEEP || !/T[jJ]|Do|['"]/.test(text)) return;
    const r = new Reader(text), fonts = file.table(file.table(res)["/Font"]), forms = file.table(file.table(res)["/XObject"]), kept = []; let v, a = [], tm = [1, 0, 0, 1, 0, 0], lm = tm, spaced = 0, st = { ctm: ctm, font: null, size: 1, tc: 0, tw: 0, tz: 1, tl: 0, rise: 0 };
    const num = i => typeof a[i] === "number" ? a[i] : 0, line = (x, y) => { tm = lm = by([1, 0, 0, 1, x, y], lm) };
    const show = s => {
      if (!(s instanceof Str) || !st.font) return; const f = st.font, b = s.s, step = f.two ? 2 : 1; let t = "", go = 0;
      const apart = b.length === 2 * step && st.tc > Math.abs(st.size) * GAP && st.tc !== spaced; if (b.length > 2 * step) spaced = st.tc;   // two letters set apart in one string are two words, unless all the text is set wide
      for (let i = 0; i < b.length; i += step) { const c = f.two ? b.charCodeAt(i) << 8 | (b.charCodeAt(i + 1) || 0) : b.charCodeAt(i), x = f.say(c); t += (i && apart ? " " : "") + (x.length > 1 && RIGHT.test(x) ? flip(x) : x); if (x) sheet.held++; else sheet.lost++; go += (f.wide(c) / 1000 * st.size + st.tc + (!f.two && c === 32 ? st.tw : 0)) * st.tz }
      const m = by(tm, st.ctm), at = x => [m[0] * x + m[2] * st.rise + m[4], m[1] * x + m[3] * st.rise + m[5]], p = at(0), q = at(go - (apart ? st.tc * st.tz : 0)); if (t) sheet.put(t, p[0], p[1], q[0], q[1], Math.abs(st.size) * Math.hypot(m[2], m[3]) * f.tall); tm = by([1, 0, 0, 1, go, 0], tm);
    };
    while ((v = r.next()) !== undefined) {
      if (!(v instanceof Word)) { a.push(v); if (a.length > 200) a.shift(); continue }
      switch (v.w) {
        case "q": kept.push(Object.assign({}, st)); if (kept.length > 500) kept.shift(); break;
        case "Q": if (kept.length) st = kept.pop(); break;
        case "cm": if (a.length >= 6) st.ctm = by(a.slice(-6).map(Number), st.ctm); break;
        case "BT": tm = lm = [1, 0, 0, 1, 0, 0]; break;
        case "Tf": st.font = fonts[a[0]] !== undefined ? fontOf(file, fonts[a[0]]) : null; st.size = num(1); break;
        case "Td": line(num(0), num(1)); break;
        case "TD": st.tl = -num(1); line(num(0), num(1)); break;
        case "Tm": if (a.length >= 6) tm = lm = a.slice(-6).map(Number); break;
        case "T*": line(0, -st.tl); break;
        case "TL": st.tl = num(0); break; case "Tc": st.tc = num(0); break; case "Tw": st.tw = num(0); break; case "Tz": st.tz = num(0) / 100; break; case "Ts": st.rise = num(0); break;
        case "Tj": show(a[a.length - 1]); break;
        case "'": line(0, -st.tl); show(a[a.length - 1]); break;
        case "\"": st.tw = num(0); st.tc = num(1); line(0, -st.tl); show(a[2]); break;
        case "TJ": (Array.isArray(a[a.length - 1]) ? a[a.length - 1] : []).forEach(x => { if (typeof x === "number") tm = by([1, 0, 0, 1, -x / 1000 * st.size * st.tz, 0], tm); else show(x) }); break;
        case "Do": form(file, sheet, forms[a[0]], res, st.ctm, deep + 1); break;
        case "ID": { const e = /[\0\t\n\f\r ]EI(?=[\0\t\n\f\r ]|$)/g; e.lastIndex = r.p; const m = e.exec(text); r.p = m ? m.index + 3 : text.length; break }   // a small picture's bytes
      }
      a = [];
    }
  }
  function form(file, sheet, ref, res, ctm, deep) {
    const x = file.get(ref); if (!(x instanceof Stream) || x.d["/Subtype"] === "/Image") return; const b = file.open(x), m = file.list(x.d["/Matrix"]).map(y => file.number(y));
    if (b) draw(file, sheet, chars(b), x.d["/Resources"] || res, m.length === 6 ? by(m, ctm) : ctm, deep);
  }
  function wordsOf(file, page) {
    const sheet = new Sheet(), all = file.get(page.d["/Contents"]), parts = (Array.isArray(all) ? all : [all]).map(x => { x = file.get(x); const b = x instanceof Stream ? file.open(x) : null; return b ? chars(b) : "" });
    draw(file, sheet, parts.join("\n"), page.res, [1, 0, 0, 1, 0, 0], 0);
    file.list(page.d["/Annots"]).forEach(y => {   // what was filled in, or written over the page
      const n = file.table(y); if (!/^\/(?:Widget|FreeText)$/.test(String(file.get(n["/Subtype"])))) return; let ap = file.get(file.table(n["/AP"])["/N"]); if (isTable(ap)) ap = file.get(ap[file.get(n["/AS"])]);
      const at = file.list(n["/Rect"]).map(z => file.number(z)); if (ap instanceof Stream) form(file, sheet, ap, page.res, [1, 0, 0, 1, at[0] || 0, at[1] || 0], 1) });
    sheet.end(); return { gone: all === null && !!page.d["/Contents"], text: sheet.out.join("").replace(/\u00ad\n/g, "").replace(/\u00ad/g, "-").replace(/(\p{Ll})-\n(?=\p{Ll})/gu, "$1").replace(/[ \t]+\n/g, "\n").trim(), lost: sheet.lost, held: sheet.held };
  }

  return function (buffer) {
    const bytes = new Uint8Array(buffer); if (!chars(bytes.subarray(0, 1100)).includes("%PDF")) throw new Error("broken");
    const file = new File(bytes), pages = file.pages(), got = []; let lost = 0, held = 0, gone = false, at = "";
    if (!pages.length) throw new Error("broken");
    for (const p of pages) { const w = wordsOf(file, p); lost += w.lost; held += w.held; gone = gone || w.gone; if (w.text) got.push(w.text) }
    if (lost > held) throw new Error("broken");                         // its fonts do not say what most of its signs are
    const text = got.join("\n\n"); if (!/[\p{L}\p{N}]/u.test(text)) throw new Error(gone ? "broken" : "none");
    for (const h of file.heads) { const info = file.table(h["/Info"]), d = file.get(info["/ModDate"]) || file.get(info["/CreationDate"]), m = d instanceof Str ? /((?:19|20)\d\d)(\d\d)(\d\d)/.exec(d.s) : null; if (m) at = m[1] + "-" + m[2] + "-" + m[3] }
    return { text: text, at: at };
  };
})();
if (typeof module !== "undefined") module.exports = filePdf;
