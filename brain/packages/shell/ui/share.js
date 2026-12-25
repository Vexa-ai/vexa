/* Shell · share.js: the guest's Join page (?p=join), for an invite to one record. How an invite works, for the
   Join page's part in it:

   A grant is a person's press, never a tool's (pkg/tools.py NEVER_LINKED_BY_A_TOOL). It gives one person `see` on one record and
   nothing else: what is filed in that record is seen with it (Base's Filed passes seeing), never the rest of where it is kept.

   The steps, with no new core rule:
     1. Invite: the person types the guest's address. One write, as the person: a fact “invite” on the record {email, code}, the
        code 128 random bits. The link to send is ?p=join&s=<record>&c=<code>: no address in it.
     2. The guest signs in and opens it. The Join page writes nothing: it asks the core for the guest's own statement that their
        sign-in verified their address (GET /v1/who-attest, bound to the record and the invite, for 24 h) and gives a link back,
        ?o=<record>&share=<that statement>&c=<code>.
     3. Opened by someone who may change the record, its page finds the invite by its code and asks the core whether the statement
        is genuine (POST /v1/who-verify): Let in is offered only when it is, for this record and this invite, and the address its
        sign-in verified is the one the invite was for; that address is shown. Let in writes `see` from the guest's Person to the
        record and “shared” {person, code}. A code with no invite, or one already used, offers nothing. Remove ends the grant and
        writes “unshared” {person, code}.
   Why the code alone is not enough: anyone who got the join link could send a link back naming themselves. So the link
   back carries the core's word on whose sign-in verified which address, so a forwarded join link lets in no one but the address
   invited, and a forwarded link back lets in only the guest it names.
   The core decides every press (a refusal shows its own words). An open guest cannot grant anything (server.open_guard).

   brain: write(ops), whoami(), byId(id), fresh(), whoAttest(email, record, ctx), whoVerify(statement, record).
*/

// every word the Shell's own (ShellWords: share_*, join_*, copy_link, copied, none, remove, not_saved); a page's words, in this
// order, take their place: the press|how it goes|Copy|Copied|asks|Let in|Not now|the list's title|none|Remove|refused|the address box
function shareWords(text) {
  var w = typeof module !== "undefined" ? require("./words.js").shellWords() : shellWords(), L = w.LABELS || {}, S = w.SENTENCES || {}, M = w.MISSING;
  var d = { share: L.share_with, how: S.share_how, copy: L.copy_link, copied: L.copied, asks: S.share_asks, let_in: L.share_let_in, not_now: L.share_not_now,
            who: L.share_who, none: L.none, remove: L.remove, refused: L.not_saved, address: L.share_address, make: L.share_make,
            join_title: S.join_title, join_lede: S.join_lede, join_ask: L.join_ask, join_back: S.join_back, join_bad: S.join_bad };
  Object.keys(d).forEach(function (k) { if (typeof d[k] !== "string" || !d[k]) d[k] = M });
  var keys = ["share", "how", "copy", "copied", "asks", "let_in", "not_now", "who", "none", "remove", "refused", "address"];
  String(text || "").split("|").forEach(function (x, i) { if (x && keys[i]) d[keys[i]] = x });
  return d;
}

var SHARE_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
var SHARE_CODE = /^[0-9a-f]{32}$/;
var SHARE_STATEMENT = /^[A-Za-z0-9_-]{16,2048}\.[0-9a-f]{64}$/;   // who-attest's: its claims (base64url), then their HMAC
var SHARE_MAIL = /^[^@\s\x00-\x1f\x7f]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/;

function shareMake(doc) {
  return function (tag, cls, text) { var x = doc.createElement(tag); if (cls) x.className = cls; if (text != null) x.textContent = String(text); return x };
}

function shareHere(doc) {
  var w = doc.defaultView, l = w && w.location;
  return l ? String(l.origin) + String(l.pathname) : "";
}

function shareCopy(doc, make, text, words) {
  var row = make("div", "shell-share-link");
  var input = row.appendChild(make("input", "shell-share-url")); input.type = "text"; input.readOnly = true; input.value = text;
  var b = row.appendChild(make("button", "shell-ref-move shell-ref-move-main", words.copy)); b.type = "button";
  b.addEventListener("click", function () {
    input.select();
    var nav = doc.defaultView && doc.defaultView.navigator, done = function () { b.textContent = words.copied };
    if (nav && nav.clipboard && typeof nav.clipboard.writeText === "function") nav.clipboard.writeText(text).then(done, function () { try { doc.execCommand("copy"); done() } catch (e) {} });
    else { try { doc.execCommand("copy"); done() } catch (e) {} }
  });
  return row;
}

function shareBody(rec) {
  var b = rec && rec.body;
  if (typeof b === "string") { try { b = JSON.parse(b) } catch (e) { return null } }
  return b && typeof b === "object" ? b : null;
}

// the invite this statement is for: its record and its code (who-attest's ctx, opaque to the core)
function shareCtx(record, code) { return "shell-share:" + record + ":" + code }

/* the guest's Join page: ?p=join&s=<record>&c=<code>. It reads only the guest's own sign-in and the core's statement about it, and
   writes nothing. An address no sign-in of theirs verified gets the core's refusal, in its own words. */
function drawJoin(doc, brain, record, code, slot) {
  var make = shareMake(doc), W = shareWords("");
  var box = make("div", "shell-share shell-share-join");
  record = String(record || "").toLowerCase(); code = String(code || "").toLowerCase();
  box.appendChild(make("p", "shell-lede", W.join_lede));
  if (!SHARE_ID.test(record) || !SHARE_CODE.test(code) || !brain || typeof brain.whoAttest !== "function") { box.appendChild(make("p", "shell-empty", W.join_bad)); if (slot) slot.appendChild(box); return box }
  var go = box.appendChild(make("button", "shell-ref-move shell-ref-move-main", W.join_ask)); go.type = "button";
  go.addEventListener("click", function () {
    go.disabled = true;
    Promise.resolve(brain.whoami()).then(function (w) {
      var b = shareBody(w && w.node), mail = b && typeof b.email === "string" ? b.email.trim().toLowerCase() : "";
      if (!SHARE_MAIL.test(mail)) throw new Error("whoami");
      return brain.whoAttest(mail, record, shareCtx(record, code));
    }).then(function (a) {
      if (!a || typeof a.statement !== "string" || !SHARE_STATEMENT.test(a.statement)) throw new Error("who-attest");
      go.remove();
      box.appendChild(make("p", "shell-share-how", W.join_back));
      box.appendChild(shareCopy(doc, make, shareHere(doc) + "?o=" + record + "&share=" + encodeURIComponent(a.statement) + "&c=" + code, W));
    }).then(null, function (err) { go.disabled = false; box.appendChild(make("p", "shell-ref-said", W.refused + (err && err.message ? ": " + err.message : ""))) });
  });
  if (slot) slot.appendChild(box);
  return box;
}

if (typeof module !== "undefined") module.exports = { shareWords, shareCtx, drawJoin };
