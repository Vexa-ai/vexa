/* Shell · which records a page may draw.

   A record is drawn only when it fits. Two kinds of record never fit, and are substrate for agents to rebuild:
     unowned   no installed Type declares its kind;
     misfit    it has a Type and fails it.
   The install marks a misfit (and an unowned record, once the owner said yes for its kind) with a Substrate fact, and only the
   install's own facts count: a Substrate fact written by anyone else is ignored. A record with any substrate stage is not drawn:
   substrate, elaborated (rebuilt, waiting to be deleted) or marked for deletion.

   Every list and every page filters its records through isDrawable before it draws them.
*/

function ownedKinds(typeBodies) {
  const owned = new Set();
  for (const type of typeBodies) owned.add(type.name);          // a Type owns the records of its own kind
  return owned;
}

// record: as the core gives it, its facts newest first; installers: the ids whose Substrate facts count (the operator's, from brain.operator())
function isDrawable(record, owned, installers) {
  if (!owned.has(record.body.kind)) return false;                          // unowned
  return substrateStage(record, installers) === null;                      // misfit, rebuilt or marked for deletion
}

function substrateStage(record, installers) {
  for (const fact of record.facts || []) {
    const body = fact.body || {};
    if (body.kind === "substrate" && installers.has(String(fact.by))) return body.stage;
  }
  return null;
}

if (typeof module !== "undefined") module.exports = { ownedKinds, isDrawable, substrateStage };
