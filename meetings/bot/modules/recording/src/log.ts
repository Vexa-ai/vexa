/**
 * The package's two log functions. They print to the console until the host replaces them, so the
 * package never imports the host's logger.
 */
type LogFn = (message: string) => void;
type LogJSONFn = (obj: any) => void;

let hostLog: LogFn = (m) => console.log(m);
let hostLogJSON: LogJSONFn = (o) => console.log(JSON.stringify(o));

/** Replace either logger. The host's log collectors depend on the exact output of its own logJSON. */
export function setLoggers(h: { log?: LogFn; logJSON?: LogJSONFn }): void {
  if (h.log) hostLog = h.log;
  if (h.logJSON) hostLogJSON = h.logJSON;
}

/** One plain log line. */
export const log: LogFn = (m) => hostLog(m);

/** One structured log record, passed through unchanged. */
export const logJSON: LogJSONFn = (o) => hostLogJSON(o);
