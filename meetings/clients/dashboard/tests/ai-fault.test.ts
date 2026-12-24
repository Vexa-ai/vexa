import { describe, expect, it } from "vitest";
import { APICallError, RetryError, TypeValidationError } from "ai";
import { aiFaultLine } from "@/lib/ai-fault";

const SAID = "we ship on Friday";

const refused = new APICallError({
  message: "Incorrect API key provided",
  url: "https://ai.example/v1/chat",
  requestBodyValues: { system: `TRANSCRIPT: Priya Nair: ${SAID}` },
  statusCode: 401,
});

describe("what the log says of a failed answer", () => {
  it("names the refusal and not the transcript that was sent", () => {
    expect(aiFaultLine(refused)).toBe("AI_APICallError HTTP 401: Incorrect API key provided");
  });

  it("looks through the retries to the last refusal", () => {
    const retried = new RetryError({ message: "Failed after 3 attempts", reason: "maxRetriesExceeded", errors: [refused] });
    expect(aiFaultLine(retried)).toBe("AI_APICallError HTTP 401: Incorrect API key provided");
  });

  it("gives only the name of an error whose message quotes what was exchanged", () => {
    const line = aiFaultLine(new TypeValidationError({ value: { answer: SAID }, cause: new Error("shape") }));
    expect(line).toBe("AI_TypeValidationError");
  });

  it("keeps the message of a missing setting", () => {
    expect(aiFaultLine(new Error("AI_API_KEY is required for OpenAI"))).toBe("Error: AI_API_KEY is required for OpenAI");
  });
});
