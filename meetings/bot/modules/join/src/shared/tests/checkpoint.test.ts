/** The checkpoint pictures go to the configured folder. Run: npx tsx src/shared/tests/checkpoint.test.ts */
process.env.VEXA_SCREENSHOT_DIR = "/data/pictures";

void (async () => {
  const { checkpoint } = await import("../checkpoint");
  const paths: string[] = [];
  await checkpoint({ screenshot: async (o: any) => { paths.push(o.path); } } as any, "0-name-field-found");
  const ok = paths.join() === "/data/pictures/bot-checkpoint-0-name-field-found.png";
  console.log(`  ${ok ? "\x1b[32mPASS" : "\x1b[31mFAIL"}\x1b[0m  VEXA_SCREENSHOT_DIR names the folder${ok ? "" : ` — ${paths}`}`);
  if (!ok) process.exit(1);
})();
