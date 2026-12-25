/**
 * How two chat texts are compared: by their letters and digits. The page may break a line where the writer did, draw a
 * smiley for its characters, or drop spaces at the ends. A text without letters is compared as it stands, without spaces.
 */
const bare = (text: string): string => {
  const plain = text.normalize('NFKC');
  return plain.replace(/[^\p{L}\p{N}]+/gu, '') || plain.replace(/\s+/g, '');
};

export const sameWords = (a: string, b: string): boolean => bare(a) === bare(b);
export const hasWords = (text: string): boolean => bare(text) !== '';
