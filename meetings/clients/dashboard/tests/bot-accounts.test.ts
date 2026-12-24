import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AccountList } from "@/components/bot-accounts/account-list";
import { OwnerChoice } from "@/components/bot-accounts/owner-choice";
import { LiveView } from "@/components/bot-accounts/sign-in-window";
import {
  closeSignIn,
  deleteBotAccount,
  listBotAccounts,
  liveViewSrc,
  newAccountOwner,
  readSignIn,
  startSignIn,
  type BotAccount,
} from "@/lib/bot-accounts";

const ID = "0123456789abcdef0123456789abcdef";
const mine: BotAccount = { id: "a1", owner: "user:7", platform: "google", display_name: "Notes bot", state: "ok", mine: true };
const company: BotAccount = { id: "c1", owner: "company", platform: "zoom", display_name: "Company bot", state: "signed_out", mine: false };
const session = { id: ID, password: "p&w#1", platform: "google" as const };

const fetchMock = vi.fn();
beforeEach(() => vi.stubGlobal("fetch", fetchMock));
afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});
const answer = (body: unknown, status = 200) => fetchMock.mockResolvedValueOnce(Response.json(body, { status }));
const sent = () => {
  const [url, init] = fetchMock.mock.calls.at(-1)!;
  return { url, method: init?.method ?? "GET", body: init?.body ? JSON.parse(init.body) : undefined };
};

describe("the list", () => {
  const rows = (accounts: BotAccount[], managesCompany: boolean) =>
    renderToStaticMarkup(
      createElement(AccountList, { accounts, managesCompany, busy: false, onSignInAgain: () => {}, onDelete: () => {} })
    );

  it("shows whose an account is and whether it is signed in", () => {
    const html = rows([mine, company], false);
    for (const text of ["Notes bot", "Google · Me", "OK", "Company bot", "Zoom · Company", "Signed out"]) {
      expect(html).toContain(text);
    }
  });

  it("offers to sign in again only an account that is signed out", () => {
    expect(rows([mine], false)).not.toContain("Sign in again");
    expect(rows([{ ...mine, state: "signed_out" }], false)).toContain("Sign in again");
  });

  it("shows a company account's buttons only to who manages the company's accounts", () => {
    expect(rows([company], false)).not.toContain("<button");
    expect(rows([company], true)).toContain("Sign in again");
    expect(rows([company], true)).toContain("Delete Company bot");
  });

  it("reads accounts and the right to manage the company's; a refusal is null", async () => {
    answer({ accounts: [mine], manages_company: false });
    expect(await listBotAccounts()).toEqual({ accounts: [mine], managesCompany: false, adminAccount: false });
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(["/api/vexa/bot-accounts"]);
    answer({ detail: { reason: "feature_disabled" } }, 403);
    expect(await listBotAccounts()).toBeNull();
  });

  it("deletes one account", async () => {
    answer({ deleted: true });
    await deleteBotAccount("a1");
    expect(sent()).toMatchObject({ url: "/api/vexa/bot-accounts/a1", method: "DELETE" });
    answer({}, 404);
    await expect(deleteBotAccount("a1")).rejects.toThrow("Could not delete");
  });
});

describe("a sign-in", () => {
  const opened = { session_id: ID, vnc_password: "p&w#1", platform: "google" };

  /** What a new sign-in sends for a person the services describe so, with `chosen` picked on the page. */
  const newSignIn = async (managesCompany: boolean, me: object | null, chosen?: "me" | "company") => {
    answer({ accounts: [], manages_company: managesCompany });
    if (managesCompany) answer(me, me ? 200 : 503);
    const owner = newAccountOwner((await listBotAccounts())!, chosen);
    answer(opened);
    expect(await startSignIn("google", owner)).toEqual(session);
    expect(sent()).toMatchObject({ url: "/api/vexa/bot-accounts/sessions", method: "POST" });
    return sent().body;
  };

  it("makes an operator who is not the admin account an account of their own", async () => {
    const operator = { is_admin: true, admin_account: false };
    expect(await newSignIn(true, operator)).toEqual({ platform: "google", owner: "me" });
    expect(await newSignIn(true, operator, "company")).toEqual({ platform: "google", owner: "company" });
  });

  it("makes the admin account one of the company's, unless it chose its own", async () => {
    const admin = { is_admin: true, admin_account: true };
    expect(await newSignIn(true, admin)).toEqual({ platform: "google", owner: "company" });
    expect(await newSignIn(true, admin, "me")).toEqual({ platform: "google", owner: "me" });
  });

  it("never makes a company account for anybody else, or when it is not known who asks", async () => {
    expect(await newSignIn(false, null)).toEqual({ platform: "google", owner: "me" });
    expect(await newSignIn(false, null, "company")).toEqual({ platform: "google", owner: "me" });
    expect(await newSignIn(true, null)).toEqual({ platform: "google", owner: "me" });
  });

  it("offers Me or Company to who manages the company's accounts, and to nobody else", () => {
    const operator = { accounts: [], managesCompany: true, adminAccount: false };
    const onChoose = vi.fn();
    const choice = OwnerChoice({ list: operator, onChoose })!;
    expect(renderToStaticMarkup(choice)).toContain("Whose bot account");
    expect(choice.props.value).toBe("me");
    choice.props.onValueChange("company");
    expect(onChoose).toHaveBeenCalledWith("company");
    expect(OwnerChoice({ list: operator, chosen: "company", onChoose })!.props.value).toBe("company");
    expect(OwnerChoice({ list: { ...operator, adminAccount: true }, onChoose })!.props.value).toBe("company");
    expect(OwnerChoice({ list: { ...operator, managesCompany: false }, chosen: "company", onChoose })).toBeNull();
  });

  it("again is for the same account and its owner", async () => {
    answer(opened);
    await startSignIn("google", "company", mine);
    expect(sent().body).toEqual({ platform: "google", owner: "me", account_id: "a1" });
    answer(opened);
    await startSignIn("zoom", "me", company);
    expect(sent().body).toEqual({ platform: "zoom", owner: "company", account_id: "c1" });
  });

  it("that is refused says why", async () => {
    answer({ detail: "you already have a browser session open" }, 409);
    await expect(startSignIn("google", "me")).rejects.toThrow("already have a browser session open");
    answer({ ...opened, session_id: "../x" });
    await expect(startSignIn("google", "me")).rejects.toThrow("Could not start");
  });

  it("is followed until it ends", async () => {
    answer({ status: "failed", detail: "timed out" });
    expect(await readSignIn(ID)).toEqual({ status: "failed", detail: "timed out" });
    answer({}, 404);
    expect(await readSignIn(ID)).toEqual({ status: "closed", detail: "" });
    answer({}, 502);
    expect(await readSignIn(ID)).toBeNull();
    answer({});
    await closeSignIn(ID);
    expect(sent()).toMatchObject({ url: `/api/vexa/bot-accounts/sessions/${ID}`, method: "DELETE" });
  });

  it("carries the view's password in the fragment only", () => {
    const url = new URL(liveViewSrc(session), "https://dashboard.example.com");
    expect(url.pathname).toBe(`/api/vexa/bot-accounts/sessions/${ID}/view/vnc.html`);
    expect(url.search).toBe("");
    const fragment = new URLSearchParams(url.hash.slice(1));
    expect(fragment.get("password")).toBe("p&w#1");
    expect(fragment.get("path")).toBe(`bot-accounts/sessions/${ID}/vnc`);
  });

  it("shows the browser only while the person can sign in", () => {
    const view = (status: "starting" | "ready" | "saved") =>
      renderToStaticMarkup(createElement(LiveView, { session, status }));
    expect(view("ready")).toContain("<iframe");
    expect(view("starting")).not.toContain("<iframe");
    expect(view("saved")).toContain("saved as a bot account");
  });
});
