/** `--name value` from the command line, or undefined. */
export function option(name: string): string | undefined {
  const at = process.argv.indexOf(`--${name}`);
  return at >= 0 ? process.argv[at + 1] : undefined;
}

/** Was `--name` given? */
export function flag(name: string): boolean {
  return process.argv.includes(`--${name}`);
}
