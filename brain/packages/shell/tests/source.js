/* What the tests read as text.
     source         the Shell's package.py, then every Python file of the sections it is split into
     another(name)  the same for the package beside it
     css(selector)  the rules of ui/shell.css whose selector matches (every rule when none is given), comments left out; an @media
                    or @container rule stands with its matching rules inside it */
const fs = require("fs"), path = require("path");
function another(name) {
  const root = path.join(__dirname, "../..", name), out = [fs.readFileSync(path.join(root, "package.py"), "utf8")];
  fs.readdirSync(root, { withFileTypes: true }).filter((d) => d.isDirectory() && ["tests", "ui"].indexOf(d.name) < 0).forEach((d) =>
    fs.readdirSync(path.join(root, d.name)).filter((f) => /\.py$/.test(f)).sort().forEach((f) => out.push(fs.readFileSync(path.join(root, d.name, f), "utf8"))));
  return out.join("\n\n\n");
}
function rules(text, selector) {
  const out = [];
  for (let i = 0, open; (open = text.indexOf("{", i)) >= 0;) {
    const head = text.slice(i, open).trim().replace(/\s+/g, " ");
    let end = open + 1;
    for (let depth = 1; end < text.length && depth; end++) depth += text[end] === "{" ? 1 : text[end] === "}" ? -1 : 0;
    const body = text.slice(open + 1, end - 1);
    if (head[0] === "@" && body.indexOf("{") >= 0) { const inner = rules(body, selector); if (inner) out.push(head + " {\n" + inner + "\n}") }
    else if (selector.test(head)) out.push(head + " {" + body + "}");
    i = end;
  }
  return out.join("\n");
}
const css = (selector) => rules(fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, ""), selector || /./);
module.exports = { source: another("shell"), another: another, css: css };
