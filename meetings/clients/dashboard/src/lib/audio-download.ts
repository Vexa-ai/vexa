// The audio a meeting page offers to download: one item for each recorded part.

/** One download for each part, in order. The file keeps the type the server gives it, so no extension is set here. */
export function audioDownloads(parts: { src: string }[], name: string): { label: string; href: string; filename: string }[] {
  return parts.map((part, index) =>
    parts.length === 1
      ? { label: "Download audio", href: part.src, filename: name }
      : { label: `Download audio, part ${index + 1}`, href: part.src, filename: `${name} (part ${index + 1})` },
  );
}
