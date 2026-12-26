// node brain/packages/shell/tests/excerpt_test.js · a list row's sub line from a markdown field: its words only, no table or marks.
// Test data only.
const host = require("../ui/host.js"), fs = require("fs"), path = require("path");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok   " : "FAIL ") + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const x = host.excerpt;
const lead = "Every plan is made in three parts, each resting on the one below:\n\n| Part | What it is |\n|---|---|\n| First | the base |\n\nThe **first** keeps [[Records|r1]] and [facts](https://x.test) [1].";
ok("a table, its pipes and its rule are left out", x(lead) === "Every plan is made in three parts, each resting on the one below: The first keeps Records and facts.", x(lead));
ok("heading marks, quotes and list marks go; their words stay", x("## Lead\n> said so\n- one\n1. two") === "Lead said so one two", x("## Lead\n> said so\n- one\n1. two"));
ok("emphasis, code and strike lose their marks", x("*For our project*, see `code` and ~~old~~ __bold__") === "For our project, see code and old bold", x("*For our project*, see `code` and ~~old~~ __bold__"));
ok("a fenced block and HTML are left out", x("Before\n```\nx = 1\n```\n<b>After</b>") === "Before After", x("Before\n```\nx = 1\n```\n<b>After</b>"));
ok("plain text comes back as it was (a call's “Google Meet · abc-defg-hij”, a snake_case code)", x("Google Meet · abc-defg-hij") === "Google Meet · abc-defg-hij" && x("job_rules_v2") === "job_rules_v2" && x(null) === null, null);
ok("nothing but a table is no sub line", x("| a | b |\n|---|---|") === null, x("| a | b |\n|---|---|"));
const H = fs.readFileSync(path.join(__dirname, "../ui/host.js"), "utf8");
ok("every list's sub line goes through it", /sb = excerpt\(sb\);/.test(H), null);
console.log(fails ? "excerpt FAILED " + fails : "excerpt all passed"); process.exit(fails ? 1 : 0);
