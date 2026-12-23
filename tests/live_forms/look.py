"""Look at one real form before a test: read only, behind the fence, nothing typed, pressed or uploaded.

    python3 tests/live_forms/look.py <system> <url> <folder>

Writes the questions, a picture, the text, the page and its scripts' addresses. Says first whether a bot check is on show: then the form is not used.
"""
from __future__ import annotations

import base64
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent.parent), str(HERE)]


def main() -> int:
    from boxes import boxes
    from callback.fill import tabs
    from callback.fill.cdp import Browser
    from fence import Fence
    system, url, d = sys.argv[1], sys.argv[2], Path(sys.argv[3]).resolve()
    d.mkdir(parents=True)
    r = json.loads((HERE / "systems.json").read_text(encoding="utf-8"))[system]
    rules = {"pages": r["pages"], "allow": [x for x in r["allow"] if x["tag"] == "read the posting"]}
    prof = Path(tempfile.mkdtemp(prefix="cb-look-"))
    f = Fence(prof, rules, d / "network.jsonl", ["testperson"])
    try:
        b = Browser(f.start())
        tab = tabs.open_tab(b, url)
        time.sleep(6)
        found = boxes(tab)
        m = tab.call("Page.getLayoutMetrics")["cssContentSize"]
        tab.call("Emulation.setDeviceMetricsOverride", {"width": 1000, "height": min(int(m["height"]), 6000), "deviceScaleFactor": 1, "mobile": False})
        time.sleep(1.5)
        found = found or boxes(tab)
        (d / "page.png").write_bytes(base64.b64decode(tab.call("Page.captureScreenshot", {"format": "png"})["data"]))
        frs = tabs.frames(tab)
        (d / "page.html").write_text("\n<!--FRAME-->\n".join(x.eval("document.documentElement.outerHTML") or "" for x in frs), encoding="utf-8")
        (d / "text.txt").write_text("\n---\n".join(x.eval("document.body.innerText") or "" for x in frs), encoding="utf-8")
        (d / "scripts.json").write_text(json.dumps(tab.eval("performance.getEntriesByType('resource').map(x => x.name)"), indent=0), encoding="utf-8")
        print("BOT CHECK ON SHOW:", found) if found else print("no bot check on show")
        print(tab.url(), [x.url[:100] for x in frs])
        for r in tabs.dump(tab, frs):
            print("*" if r["required"] else " ", r["kind"], "|", r.get("section"), "|", r["label"][:260], "|", str(r.get("options") or "")[:500], "|", r.get("value"))
        print("buttons", tabs.page_state(tab, frs)["buttons"])
        b.close()
    finally:
        f.stop()
        shutil.rmtree(prof, ignore_errors=True)
    for r in f.seen:
        print(r["kind"], r.get("tag") or r.get("how") or r.get("why"), r.get("method"), (r.get("url") or "")[:140])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
