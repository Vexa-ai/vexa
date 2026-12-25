/**
 * Which lines of the chat are new, told by where they stand.
 *
 * Zoom keeps only the lines near the visible part of its list in the page, so a line can leave the page and come back,
 * and an old one can appear long after the reader started. What the reader knows is one sequence, from the oldest line
 * to the newest; each look shows a stretch of it. A line below everything known is new. One that appears above a line
 * from before the first look is as old as that line.
 */

/** One line as a look shows it. `key` tells lines apart as well as the page allows: its own id, else its text.
 *  `index` is its place in the whole list, where the page gives one. */
export interface ShownLine { key: string; index?: number }

/** `known`: seen before. `standing`: written before the first look. `new`: everything else. */
export type LineAge = 'known' | 'standing' | 'new';

interface KnownLine extends ShownLine { standing: boolean }

export interface LineOrder {
  /** The first look: every line in it stood there before. */
  firstLook(lines: ShownLine[]): void;
  /** Each later look: the age of each line in it. */
  look(lines: ShownLine[]): LineAge[];
}

/** How many lines are remembered. */
const REMEMBERED = 500;

export function createLineOrder(remembered = REMEMBERED): LineOrder {
  let known: KnownLine[] = [];
  let forgot = false;

  /** Where in `known` the first shown line stands, by the place that makes most lines agree. Of two equally good places
   *  the later one: the list shows its end unless somebody scrolls. `null` when nothing agrees. */
  const placeOf = (lines: ShownLine[]): number | null => {
    let best = 0, place: number | null = null;
    for (let at = 1 - lines.length; at < known.length; at++) {
      let agree = 0;
      for (let j = Math.max(0, -at); j < lines.length && at + j < known.length; j++) {
        if (known[at + j].key === lines[j].key) agree++;
      }
      if (agree > 0 && agree >= best) { best = agree; place = at; }
    }
    return place;
  };

  return {
    firstLook(lines) { known = lines.map((l) => ({ ...l, standing: true })); },
    look(lines) {
      const place = placeOf(lines);
      if (place === null) return lines.map((line) => {
        // Nothing in common with what is known: only the list's own numbering says whether it stands above.
        const lastStanding = Math.max(-1, ...known.filter((k) => k.standing).map((k) => k.index ?? -1));
        const standing = line.index !== undefined && line.index < lastStanding;
        if (standing) known.splice(known.filter((k) => k.standing && (k.index ?? -1) < line.index!).length, 0, { ...line, standing });
        else known.push({ ...line, standing });
        return standing ? 'standing' : 'new';
      });

      const seen = new Set(known.map((k) => k.key));
      const matched = lines.map((l, j) => known[place + j]?.key === l.key);
      const lastMatched = matched.lastIndexOf(true);
      const standingBelow = lines.map((_, j) => lines.some((__, i) => i >= j && matched[i] && known[place + i].standing));
      let inserted = 0;
      let next = Math.max(0, place);         // where in `known` the line after the previous shown one belongs
      const ages = lines.map((line, j): LineAge => {
        if (matched[j]) { next = place + j + inserted + 1; return 'known'; }
        // Lines may have been deleted between the known ones: words found where they are expected are the same line.
        if (j < lastMatched) { if (seen.has(line.key)) return 'known'; }
        else {
          const later = known.findIndex((k, i) => i >= next && k.key === line.key);
          if (later >= 0) { next = later + 1; return 'known'; }
        }
        const standing = standingBelow[j] || (forgot && next === 0);
        known.splice(next, 0, { ...line, standing });
        next++;
        inserted++;
        return standing ? 'standing' : 'new';
      });
      if (known.length > remembered) { known = known.slice(known.length - remembered); forgot = true; }
      return ages;
    },
  };
}
