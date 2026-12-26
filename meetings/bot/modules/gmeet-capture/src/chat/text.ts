/**
 * How two chat texts are compared: whitespace collapsed, and for labels also lower-cased.
 */

export const normalize = (t: string): string => t.replace(/\s+/g, ' ').trim();
export const fold = (t: string): string => normalize(t).toLowerCase();
