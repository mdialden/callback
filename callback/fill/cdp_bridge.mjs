// Relay between Callback (stdin/stdout, one JSON message per line) and a Chrome DevTools WebSocket.
// Needs Node 22+ (built-in WebSocket). Usage: node cdp_bridge.mjs <webSocketDebuggerUrl>
import readline from "node:readline";

const url = process.argv[2];
if (!url || typeof WebSocket === "undefined") {
  process.stderr.write("need a ws:// URL and Node 22+ (built-in WebSocket)\n");
  process.exit(2);
}
const ws = new WebSocket(url);
ws.addEventListener("open", () => {
  process.stdout.write("open\n");
  const rl = readline.createInterface({ input: process.stdin });
  rl.on("line", (line) => { if (line.trim()) ws.send(line); });
  rl.on("close", () => ws.close());
});
ws.addEventListener("message", (ev) => {
  const text = typeof ev.data === "string" ? ev.data : Buffer.from(ev.data).toString("utf8");
  process.stdout.write(text.replace(/\n/g, " ") + "\n");
});
ws.addEventListener("error", (ev) => { process.stderr.write("websocket error " + (ev.message || "") + "\n"); process.exit(1); });
ws.addEventListener("close", () => process.exit(0));
