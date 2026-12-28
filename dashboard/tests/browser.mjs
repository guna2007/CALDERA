import { chromium } from "playwright";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import assert from "node:assert/strict";
import { once } from "node:events";
const runs = JSON.parse(readFileSync("src/replays.json"));
const server = createServer((req, res) => {
  const m = req.url.match(
    /^\/portfolio\/(live|replay)\/(assets\/index-[\w-]+\.(css|js))?$/,
  );
  if (!m) {
    res.writeHead(404);
    res.end();
    return;
  }
  const content = readFileSync("dist/" + m[1] + "/" + (m[2] || "index.html"));
  res.setHeader(
    "Content-Type",
    m[3] === "css"
      ? "text/css"
      : m[3] === "js"
        ? "text/javascript"
        : "text/html",
  );
  res.end(content);
});
server.listen(0, "127.0.0.1");
await once(server, "listening");
const base = "http://127.0.0.1:" + server.address().port + "/portfolio/";
const browser = await chromium.launch({
  channel: process.env.CALDERA_BROWSER || undefined,
});
const problems = [];
try {
  for (const width of [390, 1440]) {
    const page = await browser.newPage({
      viewport: { width, height: width === 390 ? 844 : 960 },
    });
    page.setDefaultTimeout(6000);
    page.on("pageerror", (e) => problems.push(e.message));
    page.on("request", (req) => {
      if (!req.url().startsWith(base + "replay/") || ["fetch", "xhr", "websocket"].includes(req.resourceType()))
        problems.push(req.url());
    });
    const check = async (name) => {
      assert(
        await page.evaluate(() => document.body.scrollWidth <= innerWidth),
        "overflow on " + name + " " + width,
      );
      if (process.env.CALDERA_SCREENSHOTS)
        await page.screenshot({
          path: "../docs/screenshots/" + name + "-" + width + ".png",
          fullPage: true,
        });
    };
    const click = (label) =>
      page.getByRole("button", { name: label, exact: true }).click();
    await page.goto(base + "replay/");
    await page.getByText("Incident overview").waitFor();
    assert.equal(await page.locator("tbody tr").count(), 6);
    await check("overview");
    await page
      .getByLabel("Outcome", { exact: true })
      .selectOption("inconclusive");
    assert.equal(await page.locator("tbody tr").count(), 1);
    await page.getByText("Ambiguous symptoms").click();
    await page
      .getByRole("heading", { name: /Needs Human Investigation/ })
      .waitFor();
    await page.getByRole("link", { name: "Scenario explorer" }).click();
    await click("Play");
    await click("Pause");
    await click("Restart");
    await click("Step");
    assert.equal(await page.locator(".timeline li").count(), 1);
    await click("Jump to result");
    await check("explorer");
    await page.getByText("Inspect evidence", { exact: false }).click();
    await page.reload();
    await page.getByText("Evidence timeline").waitFor();
    await check("cascade");
    await page.locator(".verdict button").first().click();
    assert(
      await page.evaluate(() => document.activeElement.id.startsWith("cite-")),
    );
    await page.close();
    console.log("Replay passed at", width);
  }
  const page = await browser.newPage();
  page.setDefaultTimeout(6000);
  page.on("pageerror", (e) => problems.push(e.message));
  let state = "offline",
    posts = 0;
  const incident = runs[0].incident;
  await page.route("**/api/**", (route) => {
    if (state === "offline") return route.abort();
    if (route.request().method() === "POST") {
      posts++;
      assert.equal(
        route.request().headers().authorization,
        "Bearer write-test",
      );
      assert.equal(route.request().postDataJSON().revision, incident.revision);
      return route.fulfill({ status: 409 });
    }
    return route.fulfill({ json: incident });
  });
  await page.goto(base + "live/#/incident/" + incident.id);
  const connect = async (write = false) => {
    await page.getByLabel("Read token").fill("read-test");
    if (write) await page.getByLabel(/Reviewer token/).fill("write-test");
    await page.getByRole("button", { name: "Connect", exact: true }).click();
  };
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  assert(await page.getByLabel("Read token").isVisible());
  await connect();
  await page.getByRole("alert").waitFor();
  state = "ready";
  await page.getByText("Refresh", { exact: true }).click();
  await page.getByText("Reviewer access required for feedback.").waitFor();
  assert.equal(await page.getByText("Submit review").count(), 0);
  await page.getByText("Disconnect").click();
  await connect(true);
  await page.getByText("Submit review").click();
  await page.getByText(/Stale revision/).waitFor();
  assert.equal(posts, 1);
  assert(
    await page.evaluate(() => !localStorage.length && !sessionStorage.length),
  );
  assert.deepEqual(problems, []);
  console.log("Live UI passed with intercepted test API");
} finally {
  await browser.close();
  server.close();
}
