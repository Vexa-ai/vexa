/**
 * gate:graph — acyclic dependency graph + the allowed-edges seam (P3, shared/docs/docs/governance/architecture.mdx).
 * Invoked by shared/checks/gates.mjs once packages exist; the rules below are the machine form of
 * the dependency-rules block. Extend as domains land (Stage 1+).
 */
module.exports = {
  forbidden: [
    {
      name: "no-circular",
      comment: "P3 — a cycle is mud; the graph must be acyclic.",
      severity: "error",
      from: {},
      to: { circular: true },
    },
    {
      name: "runtime-depends-on-nothing-above",
      comment: "P3 — the kernel's internals depend on nothing above; it may own contracts but not import a domain.",
      severity: "error",
      from: { path: "^meetings/runtime/(services|modules|src)/" },
      to: { path: "^((integrations|clients|sdks)/(services|modules)|meetings/(meeting-api|bot|desktop|transcription|gateway|identity|clients/mcp))/" },
    },
  ],
  options: {
    doNotFollow: { path: "node_modules" },
    exclude: { path: "^meetings/clients/dashboard/" },   // vendored Next.js app — pending the principled refactor
    tsConfig: { fileName: "tsconfig.base.json" },
  },
};
