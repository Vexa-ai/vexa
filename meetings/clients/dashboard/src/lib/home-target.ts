/**
 * Where the front page leads: `/?meeting=<id>` opens that meeting, anything else the list of meetings.
 * Only a meeting's number is taken, so the link can lead nowhere but to a meeting's own page.
 */
export function homeTarget(meeting: string | string[] | undefined): string {
  return typeof meeting === "string" && /^[1-9]\d{0,18}$/.test(meeting) ? `/meetings/${meeting}` : "/meetings";
}
