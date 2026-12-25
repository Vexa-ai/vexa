/**
 * React's hooks as plain functions, so a component or a hook runs in node without a DOM: state lives in
 * slots kept between calls, each effect runs once after the first call, and the returned elements are
 * searched for their handlers. Use with `vi.mock("react", ...)` and `hooks`.
 */
import type { ReactElement, ReactNode } from "react";

let slots: unknown[] = [];
let next = 0;
let pending: (() => unknown)[] = [];

export const hooks = {
  useState<T>(init: T | (() => T)) {
    const at = next++;
    if (!(at in slots)) slots[at] = typeof init === "function" ? (init as () => T)() : init;
    const set = (value: T | ((old: T) => T)) => {
      slots[at] = typeof value === "function" ? (value as (old: T) => T)(slots[at] as T) : value;
    };
    return [slots[at] as T, set] as const;
  },
  useRef<T>(init: T) {
    const at = next++;
    if (!(at in slots)) slots[at] = { current: init };
    return slots[at] as { current: T };
  },
  useCallback<T>(fn: T) {
    next++;
    return fn;
  },
  useMemo<T>(fn: () => T) {
    next++;
    return fn();
  },
  useImperativeHandle() {
    next++;
  },
  useEffect(fn: () => unknown) {
    const at = next++;
    if (!(at in slots)) {
      slots[at] = true;
      pending.push(fn);
    }
  },
};

/** Forgets every slot: the next call is a first one. */
export function reset() {
  slots = [];
  next = 0;
  pending = [];
}

/**
 * Calls `fn` as React would render it, then runs the effects that are new. `attach` runs between the two,
 * where React would set the refs of the elements drawn.
 */
export function render<T>(fn: () => T, attach?: (out: T) => void): T {
  next = 0;
  const out = fn();
  attach?.(out);
  const now = pending;
  pending = [];
  for (const effect of now) effect();
  return out;
}

/** Lets queued promises settle. */
export async function settle(times = 20) {
  for (let i = 0; i < times; i++) await new Promise((r) => setTimeout(r, 0));
}

function isElement(node: unknown): node is ReactElement<Record<string, unknown>> {
  return typeof node === "object" && node !== null && "props" in node;
}

/** Every element under `node`, itself included. */
export function elements(node: ReactNode): ReactElement<Record<string, unknown>>[] {
  if (Array.isArray(node)) return node.flatMap(elements);
  if (!isElement(node)) return [];
  return [node, ...elements(node.props.children as ReactNode)];
}

/** The text an element holds, its children's included. */
export function text(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(text).join("");
  return isElement(node) ? text(node.props.children as ReactNode) : "";
}
