/**
 * Unit tests for parseMeetingInput — the URL/code parser that determines
 * which platform a meeting belongs to.
 */
import { describe, it, expect } from "vitest";
import { parseMeetingInput } from "@/lib/parse-meeting-input";

describe("parseMeetingInput", () => {
  describe("empty / invalid input", () => {
    it("returns null for empty string", () => {
      expect(parseMeetingInput("")).toBeNull();
    });

    it("returns null for whitespace only", () => {
      expect(parseMeetingInput("   ")).toBeNull();
    });
  });

  describe("Google Meet", () => {
    it("parses full URL", () => {
      const r = parseMeetingInput("https://meet.google.com/abc-defg-hij");
      expect(r).toEqual({ platform: "google_meet", meetingId: "abc-defg-hij" });
    });

    it("parses URL without protocol", () => {
      const r = parseMeetingInput("meet.google.com/abc-defg-hij");
      expect(r).toEqual({ platform: "google_meet", meetingId: "abc-defg-hij" });
    });

    it("parses bare meeting code", () => {
      const r = parseMeetingInput("abc-defg-hij");
      expect(r).toEqual({ platform: "google_meet", meetingId: "abc-defg-hij" });
    });

    it("lowercases the meeting code", () => {
      const r = parseMeetingInput("ABC-DEFG-HIJ");
      expect(r?.meetingId).toBe("abc-defg-hij");
    });
  });

  describe("Zoom", () => {
    it("parses standard zoom URL", () => {
      const r = parseMeetingInput("https://zoom.us/j/85000000071?pwd=secret");
      expect(r?.platform).toBe("zoom");
      expect(r?.meetingId).toBe("85000000071");
      expect(r?.passcode).toBe("secret");
    });

    it("returns originalUrl for a zoom URL so meeting_url is forwarded (#897)", () => {
      const url = "https://zoom.us/j/85000000071?pwd=secret";
      const r = parseMeetingInput(url);
      expect(r?.platform).toBe("zoom");
      expect(r?.originalUrl).toBe(url);
    });

    it("does not set originalUrl for a bare zoom meeting ID (no URL to forward)", () => {
      const r = parseMeetingInput("850000071");
      expect(r?.platform).toBe("zoom");
      expect(r?.originalUrl).toBeUndefined();
    });

    it("parses subdomain zoom URL", () => {
      const r = parseMeetingInput("https://us05web.zoom.us/j/85000000071");
      expect(r?.platform).toBe("zoom");
      expect(r?.meetingId).toBe("85000000071");
    });

    it("parses bare zoom meeting ID (9-11 digits)", () => {
      const r = parseMeetingInput("850000071");
      expect(r?.platform).toBe("zoom");
      expect(r?.meetingId).toBe("850000071");
    });
  });

  describe("Microsoft Teams", () => {
    it("parses teams.live.com URL with passcode", () => {
      const r = parseMeetingInput(
        "https://teams.live.com/meet/9300000000034?p=TESTTEAMSPASSCODE2"
      );
      expect(r?.platform).toBe("teams");
      expect(r?.passcode).toBe("TESTTEAMSPASSCODE2");
      expect(r?.originalUrl).toBeDefined();
    });

    it("parses teams.microsoft.com meetup-join URL", () => {
      const r = parseMeetingInput(
        "https://teams.microsoft.com/l/meetup-join/meeting123"
      );
      expect(r?.platform).toBe("teams");
    });

    it("parses a Teams link that carries a malformed percent-escape", () => {
      // A deep link cut off on copy ends in a truncated escape; the server parser
      // (urllib.parse.unquote) accepts these links, so the client must too, never throw.
      const join = "https://teams.microsoft.com/l/meetup-join/";
      const thread = "19:meeting_NzQ1ZjM0YjQtYzA4@thread.v2";
      const path = "19%3ameeting_NzQ1ZjM0YjQtYzA4%40thread.v2";
      expect(parseMeetingInput(`${join}${path}/0?context=%7b%22Tid%22%3a%2`)?.meetingId).toBe(thread);
      expect(parseMeetingInput(`${join}${path}/0%`)?.meetingId).toBe(thread);
      // A truncated multi-byte UTF-8 sequence in the same escape run as the thread id's separators
      // still lets the ASCII escapes (%3a, %40) decode.
      expect(parseMeetingInput(`${join}19%E2%82%3ameeting_NzQ1%40thread.v2`)?.meetingId).toBe(
        "19%E2%82:meeting_NzQ1@thread.v2"
      );
      // Malformed AND no thread id: still not a throw.
      expect(parseMeetingInput(`${join}%E2%82%2`)?.platform).toBe("teams");
    });

    it("parses a classic deep link on teams.cloud.microsoft", () => {
      const r = parseMeetingInput(
        "https://teams.cloud.microsoft/l/meetup-join/19%3ameeting_NzAbCdEf%40thread.v2/0?context=%7b%7d"
      );
      expect(r?.platform).toBe("teams");
      expect(r?.meetingId).toBe("19:meeting_NzAbCdEf@thread.v2");
      expect(r?.platformNeeded).toBeUndefined();
    });

    it("parses a short link with passcode on teams.cloud.microsoft", () => {
      const url = "https://teams.cloud.microsoft/meet/2345678901234?p=abc";
      expect(parseMeetingInput(url)).toEqual({
        platform: "teams", meetingId: "2345678901234", passcode: "abc", originalUrl: url,
      });
    });

    it.each([
      "https://teams.cloud.microsoft.evil.example/meet/2345678901234?p=abc",
      "https://teams.cloud.microsoft.evil.example/l/meetup-join/19%3ameeting_NzAbCdEf%40thread.v2",
      "https://evilteams.cloud.microsoft/meet/2345678901234?p=abc",
      "https://evil.example/teams.cloud.microsoft/meet/2345678901234?p=abc",
    ])("does not read a look-alike host as Teams: %s", (url) => {
      const r = parseMeetingInput(url);
      expect(r?.platform === "teams" && !r?.platformNeeded).toBe(false);
    });

    it("reads a Teams link inside a sentence, keeping the link alone", () => {
      const link = "https://teams.microsoft.com/meet/2345678901234?p=abc";
      expect(parseMeetingInput(`Join: ${link}`)).toEqual({
        platform: "teams", meetingId: "2345678901234", passcode: "abc", originalUrl: link,
      });
    });

    it("reads a Teams link inside a whole pasted invitation", () => {
      const link = "https://teams.cloud.microsoft/l/meetup-join/19%3ameeting_NzAbCdEf%40thread.v2/0?context=%7b%7d";
      const text = `Microsoft Teams meeting\nJoin on your computer, mobile app or room device\n${link}\nMeeting ID: 234 567 890 123\nPasscode: zz9`;
      expect(parseMeetingInput(text)).toEqual({
        platform: "teams", meetingId: "19:meeting_NzAbCdEf@thread.v2", passcode: undefined, originalUrl: link,
      });
    });

    it("reads a Teams link in angle brackets", () => {
      const link = "https://teams.live.com/meet/9300000000034?p=abc";
      expect(parseMeetingInput(`<${link}>`)).toEqual({
        platform: "teams", meetingId: "9300000000034", passcode: "abc", originalUrl: link,
      });
    });

    it("keeps a closing bracket that belongs to the link, and drops one that closes the sentence", () => {
      const link = 'https://teams.microsoft.com/l/meetup-join/19%3ameeting_NzAbCdEf%40thread.v2/0?context={"Tid":"1"}';
      expect(parseMeetingInput(link)?.originalUrl).toBe(link);
      expect(parseMeetingInput(`(see ${link}).`)?.originalUrl).toBe(link);
    });

    it("takes the passcode from the Teams link alone", () => {
      const link = "https://teams.microsoft.com/meet/2345678901234";
      const r = parseMeetingInput(`${link} notes: https://docs.example.test/page?p=other`);
      expect(r?.originalUrl).toBe(link);
      expect(r?.passcode).toBeUndefined();
    });

    it("refuses a look-alike Teams host inside text too", () => {
      for (const text of [
        "Join: https://teams.cloud.microsoft.evil.example/meet/2345678901234?p=abc",
        "Join: <https://teams.microsoft.com@evil.example/meet/2345678901234?p=abc>",
      ]) {
        const r = parseMeetingInput(text);
        expect(r?.platform === "teams" && !r?.platformNeeded).toBe(false);
      }
    });

    it("leaves a Safe Links-wrapped Teams link to the platform picker, as before", () => {
      const safe = "https://nam12.safelinks.protection.outlook.com/?url=https%3A%2F%2Fteams.microsoft.com%2Fmeet%2F2345678901234%3Fp%3Dabc&data=05&reserved=0";
      const r = parseMeetingInput(safe);
      expect(r?.platformNeeded).toBe(true);
      expect(r?.originalUrl).toBe(safe);
    });

    it("parses bare Teams meeting ID (12+ digits)", () => {
      const r = parseMeetingInput("930000000003400");
      expect(r?.platform).toBe("teams");
    });
  });

  it.each([
    ["Teams", "https://teams.live.com/meet/9300000000034?p=100%"],
    ["Teams, unknown path", "https://teams.microsoft.com/v2/930000?p=100%"],
    ["Zoom", "https://zoom.us/j/85000000071?pwd=100%"],
    ["an unknown host", "https://meet.example.com/meeting/960000000?password=100%"],
  ])("keeps a passcode with a stray percent sign, never throws: %s", (_name, url) => {
    expect(parseMeetingInput(url)?.passcode).toBe("100%");
  });

  // v0.10.5 — white-label / enterprise URLs we don't recognize per-vendor
  // (Linux Foundation Zoom, AWS Chime portals, Bloomberg, etc.). Parser must
  // signal platformNeeded=true so the modal asks the user to pick. Backend's
  // Path 3 (URL + platform) trust model handles the rest.
  describe("platformNeeded — white-label / enterprise URLs", () => {
    const LFX_URL =
      "https://zoom-lfx.platform.linuxfoundation.org/meeting/96000000084?password=example-passcode";

    it("flags LFX zoom-portal URL as platformNeeded with zoom heuristic", () => {
      const r = parseMeetingInput(LFX_URL);
      expect(r).not.toBeNull();
      expect(r?.platformNeeded).toBe(true);
      // Heuristic: URL contains "zoom" → default platform=zoom (user can override)
      expect(r?.platform).toBe("zoom");
      // Best-effort numeric ID extraction
      expect(r?.meetingId).toBe("96000000084");
      // Passcode under password= query param
      expect(r?.passcode).toBe("example-passcode");
      expect(r?.originalUrl).toBe(LFX_URL);
    });

    it("defaults to google_meet when URL doesn't hint at zoom", () => {
      const r = parseMeetingInput(
        "https://conference.example.com/join/123456789?meeting=foo"
      );
      expect(r?.platformNeeded).toBe(true);
      expect(r?.platform).toBe("google_meet");
    });

    it("returns null for non-meeting-looking URLs", () => {
      // Bare domain with nothing meeting-ish — don't false-positive
      expect(parseMeetingInput("https://example.com/")).toBeNull();
    });

    it("preserves originalUrl so backend can navigate verbatim", () => {
      const r = parseMeetingInput(LFX_URL);
      expect(r?.originalUrl).toBe(LFX_URL);
    });

    it("never flags canonical Zoom URL as platformNeeded", () => {
      const r = parseMeetingInput("https://zoom.us/j/85000000071?pwd=secret");
      expect(r?.platformNeeded).toBeUndefined();
    });

    it("never flags canonical Google Meet URL as platformNeeded", () => {
      const r = parseMeetingInput("https://meet.google.com/abc-defg-hij");
      expect(r?.platformNeeded).toBeUndefined();
    });
  });
});
