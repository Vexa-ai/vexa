/**
 * How chat texts and names are compared: invisible characters dropped, whitespace collapsed, and for names also
 * lower-cased.
 */
export const normalize = (t: string): string => t.replace(/[\u200b\u2060\ufeff]/g, '').replace(/\s+/g, ' ').trim();
export const fold = (t: string): string => normalize(t).toLowerCase();
