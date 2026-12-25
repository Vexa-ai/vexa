/** How a log line names a speaker: by the length of the name, never the name itself. */
export const speakerInLog = (name: string): string => `speaker (${name.length}-character name)`;
