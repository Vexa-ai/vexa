/**
 * How much memory the bot's container may still take before it is killed.
 *
 * cgroup v2, where a container sees its own limit. The page cache that can be dropped at once counts as free.
 */
import { readFileSync } from 'node:fs';

/** In bytes; undefined where there is no limit, or none that can be read. */
export function freeMemory(read: (file: string) => string = (file) => readFileSync(`/sys/fs/cgroup/${file}`, 'utf8')): number | undefined {
  try {
    const limit = Number(read('memory.max')), used = Number(read('memory.current'));
    const droppable = Number(/^inactive_file (\d+)$/m.exec(read('memory.stat'))?.[1] ?? 0);
    const free = limit - used + droppable;
    return Number.isFinite(free) ? free : undefined;      // "max" is no number: no limit
  } catch {
    return undefined;
  }
}
