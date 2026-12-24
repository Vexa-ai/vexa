import { withBasePath } from "@/lib/base-path";

/** Bot accounts: signed-in browsers a meeting bot can join as. */
export type BotPlatform = "google" | "microsoft" | "zoom";
export const PLATFORM_NAMES: Record<BotPlatform, string> = { google: "Google", microsoft: "Microsoft", zoom: "Zoom" };

export interface BotAccount {
  id: string;
  owner: string;
  platform: BotPlatform;
  display_name: string;
  state: "ok" | "signed_out";
  mine?: boolean;
}

export interface BotAccountList {
  accounts: BotAccount[];
  /** Whether this person may sign in and delete the company's accounts. */
  managesCompany: boolean;
  /** Whether this is the deployment's admin account, which signs accounts in for the company unless told otherwise. */
  adminAccount: boolean;
}

/** Whose a new account is. */
export type Owner = "me" | "company";

export interface SignInSession {
  id: string;
  password: string;
  platform: BotPlatform;
}

export type SignInStatus = "starting" | "ready" | "saved" | "failed" | "closed";
export const isFinal = (status: SignInStatus) => ["saved", "failed", "closed"].includes(status);
const STATUSES: unknown[] = ["starting", "ready", "saved", "failed", "closed"];

const api = (path = "") => withBasePath(`/api/vexa/bot-accounts${path}`);

export const isCompany = (account: BotAccount) => account.owner === "company";
export const canManage = (account: BotAccount, managesCompany: boolean) =>
  isCompany(account) ? managesCompany : account.mine !== false;

/**
 * Whose a new account is: what was chosen, else the company's for the admin
 * account and the person's own for anybody else. Only who manages the company's
 * accounts can choose the company.
 */
export function newAccountOwner(
  { managesCompany, adminAccount }: Pick<BotAccountList, "managesCompany" | "adminAccount">,
  chosen?: Owner
): Owner {
  if (!managesCompany) return "me";
  return chosen ?? (adminAccount ? "company" : "me");
}

/** Unknown reads as no: an account then stays private to the person. */
async function isAdminAccount(): Promise<boolean> {
  try {
    const response = await fetch(withBasePath("/api/vexa/auth/me"), { cache: "no-store" });
    return response.ok && (await response.json())?.admin_account === true;
  } catch {
    return false;
  }
}

/** The list, or null when this deployment does not answer for bot accounts. */
export async function listBotAccounts(): Promise<BotAccountList | null> {
  try {
    const response = await fetch(api(), { cache: "no-store" });
    if (!response.ok) return null;
    const data = await response.json();
    const managesCompany = data?.manages_company === true;
    return {
      accounts: Array.isArray(data?.accounts) ? data.accounts : [],
      managesCompany,
      adminAccount: managesCompany && (await isAdminAccount()),
    };
  } catch {
    return null;
  }
}

export async function deleteBotAccount(id: string): Promise<void> {
  const response = await fetch(api(`/${encodeURIComponent(id)}`), { method: "DELETE" });
  if (!response.ok) throw new Error("Could not delete this bot account. Please try again.");
}

/** Open a browser to sign in a new account of `owner`, or `again` one that keeps its own owner. */
export async function startSignIn(
  platform: BotPlatform,
  owner: Owner,
  again?: BotAccount
): Promise<SignInSession> {
  const response = await fetch(api("/sessions"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(
      again ? { platform, owner: isCompany(again) ? "company" : "me", account_id: again.id } : { platform, owner }
    ),
  });
  const data = await response.json().catch(() => null);
  const failed = "Could not start a sign-in browser. Please try again.";
  if (!response.ok) throw new Error(typeof data?.detail === "string" ? data.detail : failed);
  if (!/^[0-9a-f]{32}$/.test(data?.session_id) || typeof data.vnc_password !== "string") throw new Error(failed);
  return { id: data.session_id, password: data.vnc_password, platform };
}

/** Where a sign-in stands, or null when this time it could not be read. */
export async function readSignIn(id: string): Promise<{ status: SignInStatus; detail: string } | null> {
  try {
    const response = await fetch(api(`/sessions/${id}`), { cache: "no-store" });
    if (response.status === 404) return { status: "closed", detail: "" };
    if (!response.ok) return null;
    const data = await response.json();
    if (!STATUSES.includes(data?.status)) return null;
    return { status: data.status, detail: typeof data.detail === "string" ? data.detail : "" };
  } catch {
    return null;
  }
}

/** End a sign-in before it saved anything. */
export async function closeSignIn(id: string): Promise<void> {
  await fetch(api(`/sessions/${id}`), { method: "DELETE" }).catch(() => {});
}

/** The live view. Its password is in the fragment only, which a browser never sends. */
export function liveViewSrc({ id, password }: SignInSession): string {
  const fragment = new URLSearchParams({
    autoconnect: "1",
    resize: "remote",
    path: withBasePath(`/bot-accounts/sessions/${id}/vnc`).slice(1),
    password,
  });
  return `${api(`/sessions/${id}/view/vnc.html`)}#${fragment}`;
}
