/**
 * The mail relay of the emailed sign-in link, read from the SMTP_* settings.
 * The one place that decides whether mail is set up, and how it is sent.
 */

export type SmtpSetting = "SMTP_USER" | "SMTP_PASS" | "SMTP_FROM";

export type SmtpSettings =
  /** No relay is named: no mail, and nothing is wrong. */
  | { state: "off" }
  /** A relay is named, but `setting` is missing. No mail goes out until it is set. */
  | { state: "faulty"; setting: SmtpSetting; reason: string }
  | {
      state: "on";
      host: string;
      port: number;
      /** TLS from the first byte. */
      secure: boolean;
      /** Without one the relay is used without signing in to it. */
      login?: { user: string; pass: string };
      from: string;
    };

function faulty(setting: SmtpSetting, why: string): SmtpSettings {
  return { state: "faulty", setting, reason: `${setting} is not set, ${why}. No mail is sent.` };
}

export function smtpSettings(): SmtpSettings {
  const host = process.env.SMTP_HOST;
  const user = process.env.SMTP_USER;
  const pass = process.env.SMTP_PASS;
  if (!host) return { state: "off" };

  // Half a login is a mistake: sending without it would hide a password that was never handed over.
  if (user && !pass) return faulty("SMTP_PASS", "but SMTP_USER is; set both, or neither for a relay without a login");
  if (pass && !user) return faulty("SMTP_USER", "but SMTP_PASS is; set both, or neither for a relay without a login");

  // There is no default sender: an address of ours would be sent from a server that is not ours.
  const from = process.env.SMTP_FROM || user;
  if (!from) return faulty("SMTP_FROM", "and without SMTP_USER there is no other sender address");

  const login = user && pass ? { user, pass } : undefined;
  return {
    state: "on",
    host,
    port: parseInt(process.env.SMTP_PORT || "", 10) || (login ? 587 : 25),
    secure: ["1", "true"].includes(process.env.SMTP_SECURE || ""),
    login,
    from,
  };
}
