// Takes a message from bridge.py and sends it in a chat tab, without activating
// the tab or raising a window.
const HOST = "voice_keys_browser";
const BUDGET = 20000; // bridge.py gives up after 25 s, voice-keys after 30 s
const SITES = {
  gemini: {
    name: "Gemini",
    home: "https://gemini.google.com/app",
    match: ["https://gemini.google.com/app*", "https://gemini.google.com/u/*/app*",
      "https://gemini.google.com/gem/*", "https://gemini.google.com/u/*/gem/*"],
    signedOut: 'a[href*="accounts.google.com/ServiceLogin"]',
    box: 'form [role="textbox"][contenteditable="true"]',
    button: '[data-test-id="send-button"]',
    sent: '[data-test-id="user-query"]',
  },
  dots: {
    name: "Dots",
    home: null, // each dot has its own address, so its tab must be open
    match: ["https://chatgpt.com/dots/*"],
    signedOut: 'a[href*="/auth/login"]',
    box: '[role="textbox"][contenteditable="true"]',
    button: 'button[aria-label*="send" i], button[data-testid*="send" i]',
    sent: "article",
  },
};

let port = null;

function connect() {
  if (port) return;
  port = chrome.runtime.connectNative(HOST);
  port.onMessage.addListener(async ({ id, target, message }) => {
    let error = null;
    try {
      await send(SITES[target], message);
    } catch (failure) {
      error = failure.message;
    }
    port?.postMessage({ id, error });
  });
  port.onDisconnect.addListener(() => {
    console.warn("bridge gone:", chrome.runtime.lastError?.message);
    port = null;
  });
}

async function send(site, message) {
  // Gemini's editor drops typed line breaks, gluing words together.
  const text = message.replace(/\s+/g, " ").trim();
  const deadline = Date.now() + BUDGET;
  const tabs = await chrome.tabs.query({ url: site.match });
  const pinned = tabs.filter((t) => t.pinned);
  if (pinned.length > 1) throw new Error(`${pinned.length} ${site.name} tabs are pinned, pin only one`);
  let tab = pinned[0] ?? tabs[0];
  if (!tab) {
    if (!site.home) throw new Error(`No ${site.name} tab is open in Chrome`);
    tab = await chrome.tabs.create({ url: site.home, active: false }).catch(() => {
      throw new Error("No Chrome window is open");
    });
  } else if (tab.discarded) {
    await chrome.tabs.reload(tab.id);
  } else if (tab.frozen) {
    // Only a reload would wake it from here, and that loses a draft typed there.
    throw new Error(`Chrome froze the ${site.name} tab: click it once`);
  }
  await chrome.tabs.update(tab.id, { autoDiscardable: false });

  const run = async (func) => {
    const [frame] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func, args: [site, text] });
    return frame.result;
  };
  // Waits here, not in the page: Chrome slows timers in background tabs.
  const until = async (end, func) => {
    let state = `${site.name} tab did not load (sign-in or consent page?)`;
    for (;;) {
      state = await run(func).catch(() => state);
      if (state === true) return;
      if (Date.now() > end) throw new Error(state);
      await new Promise((done) => setTimeout(done, 250));
    }
  };

  await until(deadline - 8000, type);
  try {
    await until(deadline - 5000, click);
  } catch (failure) {
    await run(clear).catch(() => {}); // our own text must not block the next one
    throw failure;
  }
  await until(deadline, arrived);
}

// The four functions below run inside the chat page. Each returns true or the reason.

function type(site, text) {
  if (document.querySelector(site.signedOut)) return `Signed out of ${site.name}`;
  const box = document.querySelector(site.box);
  if (!box) return `No ${site.name} message box found`;
  if (box.textContent.trim()) return `${site.name} box already holds a draft`;
  box.focus();
  document.execCommand("insertText", false, text);
  return true;
}

function click(site, text) {
  const bare = (s) => s.replace(/\s+/g, "");
  const box = document.querySelector(site.box);
  if (!box || bare(box.textContent) !== bare(text)) return `${site.name} box did not take the text`;
  // The nearest match around the box, so a "send" elsewhere on the page is never clicked.
  let area = box;
  for (let up = 0; up < 8 && area.parentElement && !area.querySelector(site.button); up++) area = area.parentElement;
  const button = area.querySelector(site.button);
  if (!button || button.disabled || button.getAttribute("aria-disabled") === "true") {
    const seen = [...area.querySelectorAll("button")].map((b) => b.getAttribute("aria-label") ?? b.dataset.testid ?? "?");
    return `No send button (${site.name} still answering?) Buttons near the box: ${seen.slice(-8).join(", ")}`;
  }
  for (const old of document.querySelectorAll(site.sent)) old.dataset.voiceKeys = "old";
  button.click();
  return true;
}

function clear(site, text) {
  const bare = (s) => s.replace(/\s+/g, "");
  const box = document.querySelector(site.box);
  if (!box || bare(box.textContent) !== bare(text)) return;
  box.focus();
  document.execCommand("selectAll");
  document.execCommand("delete");
}

function arrived(site, text) {
  const bare = (s) => s.replace(/\s+/g, "");
  const box = document.querySelector(site.box);
  const shown = [...document.querySelectorAll(site.sent)]
    .some((entry) => !entry.dataset.voiceKeys && bare(entry.textContent).includes(bare(text)));
  return (shown && !box?.textContent.trim()) || `Sent, but unconfirmed: check ${site.name}`;
}

chrome.runtime.onStartup.addListener(connect);
chrome.alarms.create("reconnect", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
connect();
