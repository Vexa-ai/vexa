/** The prompt a person starts from; `{url}` stands for the transcript. */
export const DEFAULT_ASSISTANT_PROMPT = "Read from {url} so I can ask questions about it.";

const ADDRESS = {
  chatgpt: "https://chatgpt.com/?hints=search&q=",
  perplexity: "https://www.perplexity.ai/search?q=",
};

/**
 * The address that opens an assistant with the person's prompt. The transcript itself goes by the
 * clipboard: no address serves it without a sign-in, so an assistant could read none.
 */
export function assistantLink(provider: keyof typeof ADDRESS, prompt: string): string {
  const text = prompt.replaceAll("{url}", "the meeting transcript I paste next");
  return ADDRESS[provider] + encodeURIComponent(text);
}
