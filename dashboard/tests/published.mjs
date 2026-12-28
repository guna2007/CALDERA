import { chromium } from "playwright";
import assert from "node:assert/strict";

const site = "https://guna2007.github.io/CALDERA/";
const browser = await chromium.launch({channel: process.env.CALDERA_BROWSER || undefined});
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const unexpected = [];
  page.on("request", req => {
    if (!req.url().startsWith(site) || ["xhr","fetch"].includes(req.resourceType())) unexpected.push(req.url());
  });
  const response = await page.goto(site);
  assert.equal(response.status(), 200);
  await page.getByText("Incident overview").waitFor();
  assert.equal(await page.locator("tbody tr").count(), 6);
  await page.getByText("Ambiguous symptoms").click();
  await page.reload();
  await page.getByRole("heading", {name:/Needs Human Investigation/}).waitFor();
  assert.deepEqual(unexpected, []);
  console.log("Public simulation verified at", site);
} finally {
  await browser.close();
}
