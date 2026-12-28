import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parseEnv } from "node:util";
import { createServer } from "vite";
import { chromium } from "playwright";

const env = parseEnv(readFileSync("../.env", "utf8"));
const server = await createServer({ mode: "live", server: { host:"127.0.0.1", strictPort:true, port:5173 } });
await server.listen();
const browser = await chromium.launch({channel: process.env.CALDERA_BROWSER || undefined});
try {
  const page = await browser.newPage({viewport:{width:390,height:844}});
  await page.goto("http://127.0.0.1:5173/");
  await page.getByLabel("Read token").fill(env.READ_TOKEN);
  await page.getByLabel(/Reviewer token/).fill(env.REVIEW_TOKEN);
  await page.getByRole("button", {name:"Connect",exact:true}).click();
  await page.getByText("Incident overview").waitFor();
  await page.getByRole("link", {name:"Scenario explorer"}).click();
  await page.getByRole("button", {name:"Run scenario"}).click();
  await page.getByText("Evidence timeline").waitFor({ timeout: 60000 });
  assert(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
  await page.setViewportSize({width:1440,height:960});
  assert(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
  await page.getByText("Submit review").click();
  await page.getByText(/Review saved/).waitFor();
  assert(await page.evaluate(()=> !localStorage.length && !sessionStorage.length));
  console.log("Live Vite proxy, demo, polling and rating passed");
} finally {
  await browser.close();
  await server.close();
}
