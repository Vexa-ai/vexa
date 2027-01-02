"""A plain page of ours: one sheet of style for all of them, the signs at its top, its rows and its days.

Nothing is loaded from anywhere and no script runs, so a sign is drawn in the page itself, or it is a letter. What stands at its place decides how it looks:
in a `<p class=do>` the first thing is the one to press and the others are quiet.
"""

import datetime
import html

from core.api.request.forms import Page

# The colours, letters and buttons are those of the pages of the panel, which come with a Package: the core cannot load them, so the few that a plain page needs
# stand here once more. Light or dark is as the browser says, for what a person chose in the panel is not known here.
LIGHT = ("--bg:#fafafa;--fill:#e9e9ec;--control:#f4f4f5;--inverse:#18181b;--on-inverse:#fff;--border:#e4e4e7;--text-1:#18181b;--text-2:#3f3f46;--text-3:#5f5f66;"
         "--danger:#b91c1c;--good:#1b6e4e;--ring:#2d5fb8")
DARK = ("--bg:#141414;--fill:#262626;--control:#262626;--inverse:#ededed;--on-inverse:#141414;--border:#2a2a2a;--text-1:#ededed;--text-2:#d4d4d4;--text-3:#a3a3a3;"
        "--danger:#fca5a5;--good:#5fc99a;--ring:#8dbbff")
STYLE = ":root{color-scheme:light dark;%s}@media(prefers-color-scheme:dark){:root{%s}}" % (LIGHT, DARK) + """
*{box-sizing:border-box}
body{max-width:452px;margin:0 auto;padding:clamp(28px,13vh,128px) 16px 56px;background:var(--bg);color:var(--text-2);overflow-wrap:anywhere;
font:400 15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}
h1{margin:20px 0 12px;font-size:22px;font-weight:600;line-height:1.3;letter-spacing:-.01em;color:var(--text-1)}
h2{margin:28px 0 6px;font-size:15px;font-weight:600;color:var(--text-1)}
p{margin:0 0 12px}b{font-weight:600;color:var(--text-1)}a{color:var(--text-1);text-underline-offset:3px}
ul{margin:0 0 16px;padding-left:18px}li{margin:3px 0}li::marker{color:var(--text-3)}
.signs{display:flex;align-items:center;gap:8px;height:40px;color:var(--text-1)}.signs svg{width:28px;height:28px}
.signs i{width:20px;border-top:1px solid var(--text-3);opacity:.6}
.signs b{display:grid;place-items:center;width:40px;height:40px;border:1px solid var(--border);border-radius:10px;background:var(--control);font-size:18px}
dl{display:grid;grid-template-columns:minmax(88px,auto) 1fr;margin:16px 0;border-bottom:1px solid var(--border);font-size:14px}
dt,dd{margin:0;padding:9px 0;border-top:1px solid var(--border)}dt{padding-right:20px;color:var(--text-3)}dd{color:var(--text-1);white-space:pre-wrap}
.quiet{font-size:13.5px;color:var(--text-3)}.no{color:var(--danger)}.good{color:var(--good)}
.code{margin:20px 0;font:600 28px/1.2 ui-monospace,SFMono-Regular,Menlo,monospace;letter-spacing:.06em;color:var(--text-1)}
label{display:block;margin:12px 0;color:var(--text-1)}
input{font:inherit;accent-color:var(--inverse)}
input:not([type=checkbox],[type=radio]){display:block;width:100%;height:40px;margin-top:6px;padding:0 12px;border:1px solid var(--border);border-radius:8px;
background:var(--bg);color:var(--text-1);font-size:16px}
input::placeholder{color:var(--text-3)}
label+.quiet{margin-top:8px}
label:has(>[type=checkbox],>[type=radio]){margin:0;padding:6px 0 6px 28px;cursor:pointer}
[type=checkbox],[type=radio]{width:16px;height:16px;margin:0 8px 0 -28px;vertical-align:-2px}
details{margin:12px 0}summary{color:var(--text-1);cursor:pointer}details>*+*{margin-top:8px}
.do{display:flex;flex-wrap:wrap;gap:8px;margin:24px 0 12px}
.do>*{display:inline-flex;align-items:center;justify-content:center;min-height:36px;padding:0 14px;border:1px solid transparent;border-radius:8px;background:none;
color:var(--text-3);font-family:inherit;font-size:14px;font-weight:500;line-height:1.2;text-decoration:none;cursor:pointer}
.do>:hover{color:var(--text-1);background:var(--fill)}
.do>:first-child{background:var(--inverse);color:var(--on-inverse)}.do>:first-child:hover{opacity:.88}
.each{flex-direction:column}.each>*,.each>:first-child,.or>:first-child{border-color:var(--border);background:none;color:var(--text-1)}
.each>:first-child:hover,.or>:first-child:hover{background:var(--fill);opacity:1}
:is(a,button,input,summary):focus-visible{outline:2px solid var(--ring);outline-offset:2px}
@media(pointer:coarse),(max-width:480px){body{padding-top:40px}.do{flex-direction:column}.do>*{min-height:44px;font-size:16px}}
.go{animation:wait 0s 1s both}@keyframes wait{from{pointer-events:none;opacity:.4}to{pointer-events:auto}}"""
# .go: a button that lets somebody in wakes after a second, so that nobody is led to press it with the second half of a double click.

MARK = ("M657.89 367.455L760.118 308.797C767.782 304.399 777.56 307.047 781.958 314.712L822.422 385.232C826.82 392.897 824.172 402.675 816.507 407.073L714.28 "
        "465.73C603.946 529.039 466 451.575 462.625 324.414L459.376 201.997C459.142 193.164 466.113 185.813 474.946 185.579L556.222 183.422C565.056 183.187 "
        "572.407 190.158 572.641 198.991L575.89 321.407C576.99 362.842 621.938 388.083 657.89 367.455ZM316.544 465.963L214.632 406.759C206.991 402.321 204.395 "
        "392.528 208.834 384.888L249.674 314.585C254.113 306.944 263.905 304.348 271.546 308.787L373.459 367.99C483.452 431.887 485.34 590.083 376.902 "
        "656.587L272.511 720.609C264.978 725.229 255.127 722.867 250.507 715.334L208.001 646.026C203.381 638.493 205.742 628.641 213.275 624.022L317.666 560C353 "
        "538.33 352.385 486.783 316.544 465.963ZM556.237 845.957C565.073 845.981 572.256 838.837 572.279 830L572.594 712.14C572.705 670.69 617.039 644.384 "
        "653.472 664.149L761.112 722.544C768.879 726.757 778.592 723.877 782.806 716.109L821.575 644.644C825.789 636.876 822.908 627.164 815.141 622.95L707.501 "
        "564.556C595.688 503.898 459.63 584.63 459.29 711.837L459.975 829.697C458.952 838.534 466.096 845.716 474.932 845.74L556.237 845.957Z")
VEXA = "<svg viewBox='160 160 710 710' fill=currentColor fill-rule=evenodd role=img aria-label=Vexa><path d='%s'/></svg>" % MARK


BY_A_LINK = "<p>Open the link you were given to sign in, then open this page again.</p>"      # where one can sign in with no service


def page(title: str, inner: str, leads_on: bool = False, service: str = "") -> Page:
    """A page of our own, without a script. `inner` is HTML, and whoever writes it escapes what is not theirs. `service`: the one it is about, if any.

    `leads_on`: its form leads to another site in the end. A browser would hold `form-action` against every step of that way, so the rule is
    left out there; the form's own address is fixed."""
    rule = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'" + ("" if leads_on else "; form-action 'self'")
    body = ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<meta name=color-scheme content='light dark'><title>%s</title><style>%s</style>%s<h1>%s</h1>%s</html>"
            % (html.escape(title), STYLE, _signs(service), html.escape(title), inner))
    return Page(body.encode(), "text/html; charset=utf-8", headers={
        "Content-Security-Policy": rule, "X-Frame-Options": "DENY", "Cache-Control": "no-store",
        "Referrer-Policy": "same-origin"})      # with "no-referrer" a browser sends "Origin: null" with our own form, and it would be refused


def _signs(service: str) -> str:
    """The sign of Vexa; before it the first letter of the service that is to be joined to it."""
    letter = next((sign for sign in service if sign.isalnum()), "")
    return "<div class=signs>%s%s</div>" % ("<b aria-hidden=true>%s</b><i></i>" % html.escape(letter.upper()) if letter else "", VEXA)


def rows(pairs) -> str:
    """Each a name and a value, as text: whatever stands in them is escaped here."""
    return "<dl>%s</dl>" % "".join("<dt>%s</dt><dd>%s</dd>" % (html.escape(name), html.escape(str(value))) for name, value in pairs)


def day(moment: datetime.datetime) -> str:
    """1 January 2028, as it is in UTC."""
    return moment.astimezone(datetime.UTC).strftime("%-d %B %Y")
