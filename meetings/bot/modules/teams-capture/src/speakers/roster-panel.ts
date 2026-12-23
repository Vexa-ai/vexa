/**
 * The names the open participants panel lists; it is never opened by the module.
 *
 * The panel answers "who is in the room", which the tiles cannot when a layout hides them.
 * Opening it would change what people in the meeting see, so a closed panel yields nothing and
 * the watcher reports that it has no source of names.
 */
import { teamsRosterPanelSelectors, teamsRosterEntrySelectors } from './selectors.js';
import { extractTeamsSpeakerName, isSelfParticipantSurface } from './tile-name.js';

export interface TeamsRosterPanelState {
  /** Distinct display names resolved from panel rows. */
  names: string[];
  /** One entry per distinct panel row; null means the row is there but no safe name resolved. */
  entries: Array<string | null>;
}

/**
 * Read the panel: each row once, the bot's own row left out, each name through the name guard.
 * A bare lowercase name is accepted here, because every row of this panel is a participant.
 */
export function readTeamsRosterPanelState(
  root: ParentNode = document,
  opts?: { selfName?: string },
): TeamsRosterPanelState {
  const names: string[] = [];
  const entries: Array<string | null> = [];
  const seenNames = new Set<string>();
  const seenEntries = new Set<Element>();
  for (const panelSel of teamsRosterPanelSelectors) {
    let panels: Element[] = [];
    try { panels = Array.from(root.querySelectorAll(panelSel)); } catch { continue; }
    for (const panel of panels) {
      for (const entrySel of teamsRosterEntrySelectors) {
        let matchedEntries: Element[] = [];
        try { matchedEntries = Array.from(panel.querySelectorAll(entrySel)); } catch { continue; }
        for (const entry of matchedEntries) {
          if (!(entry instanceof HTMLElement)) continue;
          if (seenEntries.has(entry)) continue;
          seenEntries.add(entry);
          // OUR OWN ROW IS NOT A PARTICIPANT — dropped before it can be named OR counted, and by
          // the raw display string rather than the resolved one, so a bot name the candidate guard
          // refuses (the generated `VexaBot-<hex>`) still leaves as self instead of as unresolved.
          if (isSelfParticipantSurface(entry, opts?.selfName)) continue;
          // Same resolution order as a tile, minus the stream wrapper a roster row does not have:
          // stable attributes first, then the structural leaf scan (#1121) as the rot-proof floor.
          // The panel is name-authoritative, so a bare-lowercase row is a person, not a label.
          const name = extractTeamsSpeakerName(entry, { nameContext: { rosterAuthoritative: true } });
          entries.push(name || null);
          if (!name || seenNames.has(name)) continue;
          seenNames.add(name);
          names.push(name);
        }
      }
    }
  }
  return { names, entries };
}

/** Only the names of readTeamsRosterPanelState. */
export function readTeamsRosterPanel(root: ParentNode = document, opts?: { selfName?: string }): string[] {
  return readTeamsRosterPanelState(root, opts).names;
}
