// End-to-end: the unmodified extension and bridge in a throwaway headless Chromium,
// with the chat site's name pointed at a local page that mimics its input box.
// Run: node test.mjs gemini, node test.mjs dots (safe side by side, and next to the bridge in daily use)
import { spawn, execFileSync } from "node:child_process";
import { mkdirSync, rmSync, copyFileSync, writeFileSync, readFileSync } from "node:fs";
import https from "node:https";

const target = process.argv[2];
const dots = target === "dots";
const [site, host, path] = dots ? ["Dots", "chatgpt.com", "/dots/abc"] : ["Gemini", "gemini.google.com", "/app"];
const [bridgePort, debugPort, webPort] = dots ? [47394, 9334, 8444] : [47393, 9333, 8443];

const here = import.meta.dirname;
const run = `${here}/test-run/${site.toLowerCase()}`;
rmSync(run, { recursive: true, force: true });
mkdirSync(`${run}/profile`, { recursive: true });
copyFileSync(`${here}/install.sh`, `${run}/install.sh`);
writeFileSync(`${run}/bridge.py`,
  readFileSync(`${here}/bridge.py`, "utf8").replace("PORT = 47392", `PORT = ${bridgePort}`));
execFileSync("sh", [`${run}/install.sh`, `${run}/profile`]);
const secret = readFileSync(`${run}/secret`, "utf8").trim();

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
let failed = 0;
const check = (name, ok, seen = "") => {
  failed += !ok;
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${seen ? `  [${seen}]` : ""}`);
};

async function post(message, headers = { Authorization: `Bearer ${secret}` }) {
  try {
    const r = await fetch(`http://127.0.0.1:${bridgePort}/${target}`,
      { method: "POST", headers, body: JSON.stringify({ message }) });
    return `${r.status} ${r.statusText}`;
  } catch (error) {
    return error.cause?.code ?? error.message;
  }
}

class Page {
  static async open(url) {
    const page = new Page();
    page.ws = new WebSocket(url);
    page.pending = new Map();
    page.id = 0;
    page.ws.onmessage = ({ data }) => {
      const m = JSON.parse(data);
      page.pending.get(m.id)?.(m);
    };
    await new Promise((done, fail) => { page.ws.onopen = done; page.ws.onerror = fail; });
    return page;
  }
  call(method, params) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((done) => this.pending.set(id, done));
  }
  async eval(expression) {
    const m = await this.call("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    return m.result?.result?.value;
  }
}

const targets = () => fetch(`http://127.0.0.1:${debugPort}/json/list`).then((r) => r.json());
const openWorker = async () => Page.open((await targets())
  .find((t) => t.type === "service_worker" && t.url.includes("ddbofgd")).webSocketDebuggerUrl);

execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj",
  `/CN=${host}`, "-keyout", `${run}/key.pem`, "-out", `${run}/cert.pem`], { stdio: "ignore" });
const server = https.createServer(
  { key: readFileSync(`${run}/key.pem`), cert: readFileSync(`${run}/cert.pem`) },
  (_req, res) => res.writeHead(200, { "Content-Type": "text/html" }).end(readFileSync(`${here}/mimic.html`)),
).listen(webPort, "127.0.0.1");

const browser = spawn("chromium", ["--headless=new", `--user-data-dir=${run}/profile`,
  `--remote-debugging-port=${debugPort}`, "--no-first-run", "--disable-sync",
  `--load-extension=${here}/extension`, `--host-resolver-rules=MAP ${host} 127.0.0.1:${webPort}`,
  "--ignore-certificate-errors", "about:blank"], { stdio: "ignore" });
try {
  for (let i = 0; i < 160 && (await post("")) === "ECONNREFUSED"; i++) await sleep(250);

  check("no key is refused", (await post("x", {})).startsWith("401"));
  check("web page (Origin) is refused", (await post("x",
    { Authorization: `Bearer ${secret}`, Origin: "https://evil.example" })).startsWith("403"));

  const front = await Page.open((await targets()).find((t) => t.type === "page").webSocketDebuggerUrl);

  let got;
  if (dots) {
    got = await post("x");
    check("no Dots tab: refused", got === "502 No Dots tab is open in Chrome", got);
    await (await openWorker()).eval(
      `chrome.tabs.create({url: "https://${host}${path}", active: false}).then(() => 1)`);
    await sleep(1000);
  }
  got = await post("hello from voice\n\n(Dictated by voice.)");
  check(dots ? "background tab: sends" : "no tab: opens one and sends", got === "200 OK", got);
  const tab = (await targets()).find((t) => t.url.startsWith(`https://${host}${path}`));
  const chat = await Page.open(tab.webSocketDebuggerUrl);
  check("page received it once, words not glued",
    (await chat.eval("JSON.stringify(window.sent)")) === '["hello from voice (Dictated by voice.)"]');
  check("chat tab stayed in the background", (await chat.eval("document.visibilityState")) === "hidden");
  check("front tab still visible", (await front.eval("document.visibilityState")) === "visible");

  got = await post("second one");
  check("existing background tab: sends", got === "200 OK", got);
  check("no second chat tab", (await targets()).filter((t) => t.url.startsWith(`https://${host}/`)).length === 1);

  const worker = await openWorker();
  const other = await worker.eval(`(async () => {
    const [first] = await chrome.tabs.query({url: SITES.${target}.match});
    await chrome.tabs.update(first.id, {pinned: true});
    return (await chrome.tabs.create({url: "https://${host}${path}", active: false, pinned: true})).id; })()`);
  await sleep(1000);
  got = await post("which one");
  check("two pinned tabs: refused", got === `502 2 ${site} tabs are pinned, pin only one`, got);
  await worker.eval(`chrome.tabs.update(${other}, {pinned: false}).then(() => 1)`);
  got = await post("to the pinned one");
  check("one pinned of two tabs: sends there", got === "200 OK"
    && (await chat.eval("window.sent.at(-1)")) === "to the pinned one", got);
  await worker.eval(`chrome.tabs.remove(${other}).then(() => 1)`);

  for (const [query, name, want] of [
    ["signedout", "signed out", `502 Signed out of ${site}`],
    ["draft", "draft in the box is left alone", `502 ${site} box already holds a draft`],
    ["nosend", "no send button", `502 No send button (${site} still answering?)`],
    ["swallow", "click that does nothing", `502 Sent, but unconfirmed: check ${site}`],
    ["nobox", "page without a message box", `502 No ${site} message box found`],
  ]) {
    await chat.eval(`location.href = "${path}?${query}"`);
    await sleep(1000);
    got = await post("third one");
    check(name, got.startsWith(want), got);
    const left = await chat.eval("document.querySelector('[role=textbox]')?.textContent ?? ''");
    if (query === "draft") check("draft unchanged", left === "my half written draft", left);
    if (query === "nosend") check("own text removed again", left === "", left);
  }

  await chat.eval(`location.href = "${path}?ok"`);
  await sleep(1000);
  const discarded = await (await openWorker()).eval(`chrome.tabs.query({url: SITES.${target}.match}).then(async ([t]) => {
    await chrome.tabs.update(t.id, {autoDiscardable: true});
    return (await chrome.tabs.discard(t.id))?.discarded; })`);
  got = await post("after sleep");
  check("discarded (asleep) tab: woken and sent", discarded === true && got === "200 OK", got);

  // Headless Chromium will not freeze a tab on request, so the worker is told it did.
  await (await openWorker()).eval(`{ const query = chrome.tabs.query.bind(chrome.tabs);
    chrome.tabs.query = async (q) => (await query(q)).map((t) => ({ ...t, frozen: true })); } 1`);
  got = await post("while frozen");
  check("frozen tab: left alone", got === "502 Chrome froze the " + site + " tab: click it once", got);

  const gone = new Promise((done) => browser.once("exit", done));
  browser.kill();
  await gone;
  await sleep(1000); // the bridge exits just after Chrome does
  got = await post("x");
  check("Chrome closed: connection refused", got === "ECONNREFUSED", got);
} finally {
  browser.kill();
  server.close();
}
process.exit(failed ? 1 : 0);
