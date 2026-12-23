/** What a launch may carry, as data: the values of a hot configuration, before or after the bounds are applied. */

/** group (or platform) -> name -> value */
export type HotValues = Record<string, Record<string, unknown>>;

export const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);
