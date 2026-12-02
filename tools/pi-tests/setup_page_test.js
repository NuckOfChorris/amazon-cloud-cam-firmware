/* Runs the set-up page's own script (native/setup-page/index.html) outside a
 * browser, against a real setupd, and plays a person: waits for the list of
 * networks, picks one (or types a name), types a password, presses Join.
 *
 *   node setup_page_test.js <index.html> <nacl.js> <host> <port> <pick | type> <name> <password>
 *
 * Prints what the page showed at the end, as JSON. The page's elements are
 * stand-ins that remember what the script sets on them; its requests go to
 * the real server. Started by pi_setup_test.py.
 */
"use strict";
const fs = require("fs"), http = require("http"), vm = require("vm");
const [, , pagePath, naclPath, host, port, how, name, password] = process.argv;
const page = fs.readFileSync(pagePath, "utf8");
const script = page.slice(page.lastIndexOf("<script>") + 8, page.lastIndexOf("</script>"));
const elements = {};
function element(id) {
  if (!elements[id]) {
    elements[id] = { id, value: "", textContent: "", hidden: id === "failed" || id === "full" || id === "done", disabled: false,
      type: "", checked: false, children: [], className: "", html: "",
      get innerHTML() { return this.html; },
      set innerHTML(v) { this.html = v; this.children = []; },
      appendChild(c) { this.children.push(c); }, focus() {} };
  }
  return elements[id];
}
let made = 0;
const document = {
  getElementById: element,
  createElement() { return element("made" + made++); },
  createTextNode(t) { return { text: t }; },
};
function XMLHttpRequest() { this.timeout = 0; }
XMLHttpRequest.prototype.open = function (method, path) { this.method = method; this.path = path; };
XMLHttpRequest.prototype.send = function (body) {
  const x = this;
  const req = http.request({ host, port, method: x.method, path: x.path, headers: { Host: host } }, (res) => {
    let data = "";
    res.on("data", (d) => (data += d));
    res.on("end", () => { x.status = res.statusCode; x.responseText = data; x.onload(); });
  });
  req.on("error", () => x.onerror());
  req.end(body || undefined);
};
const sandbox = { document, XMLHttpRequest, setTimeout, console, unescape, escape, encodeURIComponent, decodeURIComponent,
  Uint8Array, Int32Array, Float64Array, parseInt, String, JSON, self: {}, crypto: require("crypto").webcrypto };
sandbox.window = sandbox;
sandbox.self = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(naclPath, "utf8"), sandbox);
vm.runInContext(script, sandbox);

function wait(test, what, then) {
  const start = Date.now();
  (function again() {
    if (test()) return then();
    if (Date.now() - start > 20000) { console.log(JSON.stringify({ error: "timed out waiting for " + what })); process.exit(1); }
    setTimeout(again, 100);
  })();
}
wait(() => element("who").textContent.indexOf("You are talking to") === 0, "the first state", () => {
  const rows = element("list").children.map((li) => li.children[0]);
  const listed = rows.map((b) => ({ name: b.children[0].text, note: b.children[1].textContent, disabled: b.disabled }));
  if (how === "pick") {
    const row = rows.find((b) => b.children[0].text === name);
    if (!row) { console.log(JSON.stringify({ error: "not in the list", listed })); process.exit(1); }
    row.onclick();
  } else {
    element("name").value = name;
    element("name").oninput();
  }
  element("pass").value = password;
  element("pass").oninput();
  const couldJoin = !element("join").disabled;
  if (couldJoin) element("join").onclick();
  wait(() => !couldJoin || !element("done").hidden || /did not/.test(element("msg").textContent), "an end", () => {
    console.log(JSON.stringify({ who: element("who").textContent, listed, couldJoin, done: !element("done").hidden,
      doneName: element("donename").textContent, hint: element("hint").textContent, msg: element("msg").textContent, failedShown: !element("failed").hidden,
      fullShown: !element("full").hidden, key: sandbox.cloudcamWpaKey ? "present" : "missing" }));
    process.exit(0);
  });
});
