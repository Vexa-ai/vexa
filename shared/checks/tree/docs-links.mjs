// The verdict of gate:docs-links on one `mint broken-links` run (see shared/checks/gates.mjs).
export const MINT_VERSION = "4.2.1018";
export function judgeMintOutput(status, out) {
  const errs = [];
  const parse = out.split("\n").filter((l) => /Unable to parse|Error compiling|Expected a closing tag/i.test(l));
  if (parse.length) errs.push("docs pages that do not compile:", ...parse.map((l) => "   " + l.trim()));
  if (status !== 0) errs.push(`mint broken-links exited ${status}`);
  if (!/no broken links found/.test(out)) errs.push("mint broken-links did not report success:", ...out.trim().split("\n").slice(-15).map((l) => "   " + l));
  return errs;
}

const REPO_LINK = /github\.com\/Vexa-ai\/vexa\/(?:blob|tree)\/([^/\s]+)\/([^\s\][)<>"'`#?]+)/g;
// A candidate of a release, vX.Y.Z-rc.N, is a published tag too.
const RELEASE = /^v(\d+)\.(\d+)\.(\d+)(?:-rc\.\d+)?$/;

// True for a release tag older than VERSION: its tree is history, which this one cannot answer for.
function olderRelease(ref, version) {
  const tag = RELEASE.exec(ref);
  const now = RELEASE.exec(`v${version}`);
  if (!tag || !now) return false;
  const i = [1, 2, 3].find((n) => tag[n] !== now[n]);
  return i !== undefined && Number(tag[i]) < Number(now[i]);
}

// Links to files of this repository on GitHub: at `main`, and at the tag of this release or a coming one, the
// path must exist in this tree. The documentation tool does not follow them.
export function judgeRepoLinks(pages, exists, version) {
  const errs = [];
  for (const { path, text } of pages) {
    text.split("\n").forEach((line, i) => {
      for (const [, ref, raw] of line.matchAll(REPO_LINK)) {
        const target = raw.replace(/[/.,;:]+$/, "");
        const where = `${path}:${i + 1}`;
        if (ref !== "main" && !RELEASE.test(ref)) errs.push(`${where} links to ${ref}, neither main nor a release tag`);
        else if (!olderRelease(ref, version) && !exists(target)) errs.push(`${where} links to ${ref}/${target}, which this tree does not hold`);
      }
    });
  }
  return errs;
}
