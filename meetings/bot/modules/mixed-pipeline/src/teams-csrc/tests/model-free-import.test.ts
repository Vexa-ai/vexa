/**
 * Regression test (#2050): importing the model-free subpath exports (`./naming` and `./teams-csrc`)
 * must never pull in `@huggingface/transformers`, `onnxruntime-node`, or `sharp`.
 */
import module from 'node:module';

const forbidden = new Set<string>();
module.registerHooks({
  resolve(specifier, context, nextResolve) {
    if (
      specifier.includes('transformers') ||
      specifier.includes('onnxruntime') ||
      specifier === 'sharp'
    ) {
      forbidden.add(`${specifier} (from ${context.parentURL ?? 'unknown'})`);
      throw new Error(`ML import forbidden on model-free subpath: ${specifier}`);
    }
    return nextResolve(specifier, context);
  },
});

const naming = await import('../../naming/index.js');
const teams = await import('../index.js');

if (typeof naming.normalizeNameForIdentity !== 'function') {
  throw new Error('normalizeNameForIdentity missing from naming export');
}
if (typeof teams.TeamsCsrcGmeetPipeline !== 'function') {
  throw new Error('TeamsCsrcGmeetPipeline missing from teams-csrc export');
}
if (forbidden.size > 0) {
  throw new Error(`Model-free subpaths imported ML modules: ${[...forbidden].join(', ')}`);
}
console.log('model-free-import: ok (0 ML imports)');
