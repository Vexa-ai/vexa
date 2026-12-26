import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { elements, hooks, render, reset, settle, text } from "./fake-react";

vi.mock("react", async (actual) => ({ ...(await actual<typeof import("react")>()), ...hooks }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

let downloaded: string[];

beforeEach(() => {
  reset();
  vi.resetModules();
  downloaded = [];
  vi.stubEnv("NEXT_PUBLIC_BASE_PATH", "/vexa");
  vi.stubGlobal("fetch", async () => ({
    json: async () => ({ wsUrl: "", apiUrl: "https://api.vexa.example.com", authToken: "vxa_user_0123456789abcdef" }),
  }));
  vi.stubGlobal("navigator", { clipboard: { writeText: async () => {} } });
  vi.stubGlobal("Blob", class { constructor(parts: string[]) { downloaded.push(parts.join("")); } });
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }));
  vi.stubGlobal("document", {
    createElement: () => ({ click() {}, style: {} }),
    body: { appendChild() {}, removeChild() {} },
  });
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

async function page() {
  const { default: MCPPage } = await import("@/app/mcp/page");
  render(() => MCPPage());
  await settle();
  return render(() => MCPPage());
}

describe("the MCP page", () => {
  it("gives VS Code a file with its servers under servers, the key VS Code reads", async () => {
    const tree = await page();
    const card = elements(tree).find((el) => typeof el.props.onClick === "function" && text(el.props.children as never).includes("Connect to VS Code"))!;
    (card.props.onClick as () => void)();
    const file = JSON.parse(downloaded[0]);
    expect(Object.keys(file)).toEqual(["servers"]);
    expect(file.servers.Vexa.args).toContain("https://api.vexa.example.com/mcp");
  });

  it("names the places the editors read", async () => {
    const shown = text(await page());
    expect(shown).toContain("MCP: Open User Configuration");
    expect(shown).toContain("claude mcp add-json --scope user Vexa");
    expect(shown).not.toContain("~/.vscode/mcp.json");
    expect(shown).not.toContain("~/.claude/mcp.json");
  });

  it("keeps the key out of files that live in a project", async () => {
    const shown = text(await page());
    expect(shown).not.toContain(".vscode/mcp.json");
    expect(shown).not.toContain(".mcp.json at the root");
    expect(shown).toContain("not in a project folder you commit");
  });

  it("draws its icons under the dashboard's base path", async () => {
    const icons = elements(await page()).filter((el) => typeof el.props.src === "string").map((el) => el.props.src);
    expect(icons).toEqual(["/vexa/icons/cursor.svg", "/vexa/icons/vscode.svg"]);
  });
});
