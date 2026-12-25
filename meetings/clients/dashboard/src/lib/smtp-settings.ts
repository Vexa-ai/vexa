/**
 * The mail relay of the emailed sign-in link, read from the SMTP_* settings.
 * The one place that decides whether mail is set up, and how it is sent.
 */

/** What each deployment calls the settings that can be missing. */
const NAMES = {
  SMTP_USER: "Compose and Lite: VEXA_MAIL_SMTP_USER, Helm: dashboard.mail.user",
  SMTP_PASS: "Compose and Lite: VEXA_MAIL_SMTP_PASSWORD, Helm: secrets.mailSmtpPassword",
  SMTP_FROM: "Compose and Lite: VEXA_MAIL_SMTP_FROM, Helm: dashboard.mail.from",
  NEXTAUTH_URL: "Lite: DASHBOARD_PUBLIC_URL, Helm: dashboard.publicUrl",
  NEXT_PUBLIC_APP_URL: "Compose: NEXTAUTH_URL, Lite: DASHBOARD_PUBLIC_URL, Helm: dashboard.publicUrl",
};
export type SmtpSetting = keyof typeof NAMES;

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
      /** The dashboard's public address, without a slash at its end. The link in the mail starts with it. */
      address: string;
    };

function faulty(setting: SmtpSetting, why: string, what = "is not set"): SmtpSettings {
  return { state: "faulty", setting, reason: `${setting} ${what} (${NAMES[setting]}), ${why}. No mail is sent.` };
}

/** An absolute http(s) address without a login in it, and without a slash at its end; else null. */
function publicAddress(value: string): string | null {
  try {
    const url = new URL(value);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) return null;
    return `${url.origin}${url.pathname}`.replace(/\/+$/, "");
  } catch {
    return null;
  }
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

  // Read through a variable: a build puts the value it has into every process.env.NEXT_PUBLIC_*
  // that is written out, and the address belongs to the deployment, not to the image.
  const env = process.env;
  const appUrl = (env.NEXT_PUBLIC_APP_URL ?? "").trim();
  const read: SmtpSetting = appUrl ? "NEXT_PUBLIC_APP_URL" : "NEXTAUTH_URL";
  const configured = appUrl || (env.NEXTAUTH_URL ?? "").trim();
  if (!configured) return faulty("NEXTAUTH_URL", "and sign-in mail needs the dashboard's public address");
  const address = publicAddress(configured);
  if (!address) return faulty(read, "but sign-in mail needs an address like https://vexa.example.com", "is not a web address");

  const login = user && pass ? { user, pass } : undefined;
  return {
    state: "on",
    host,
    port: parseInt(process.env.SMTP_PORT || "", 10) || (login ? 587 : 25),
    secure: ["1", "true"].includes(process.env.SMTP_SECURE || ""),
    login,
    from,
    address,
  };
}
