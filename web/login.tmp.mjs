import { chromium } from "playwright";
const out = process.argv[2];
const b = await chromium.launch();
for (const scheme of ["light", "dark"]) {
  const p = await (await b.newContext({ viewport: { width: 390, height: 700 }, colorScheme: scheme })).newPage();
  await p.goto("http://127.0.0.1:5173/");
  await p.waitForSelector(".login");
  await p.waitForTimeout(500);
  await p.screenshot({ path: `${out}/login-${scheme}.png` });
}
await b.close();
