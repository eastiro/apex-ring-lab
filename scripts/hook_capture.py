"""Reload the verified tab with a fetch/XHR hook installed, so the big
winnerjourney payload is captured in memory before the app consumes it."""
import asyncio, json, sys
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "raw" / "replay"; OUT.mkdir(parents=True, exist_ok=True)
GID = sys.argv[1] if len(sys.argv) > 1 else "04d731cfbdcb00dbc9af67714d8e8e11"

HOOK = r"""
(() => {
  if (window.__CAPTURE_INSTALLED__) return;
  window.__CAPTURE_INSTALLED__ = true;
  window.__CAP = {};
  const want = "algs-replay-api";
  const of = window.fetch;
  window.fetch = async function(...args) {
    const url = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url) || '';
    const res = await of.apply(this, args);
    if (url.includes(want)) {
      try {
        const clone = res.clone();
        const txt = await clone.text();
        const kind = url.split('/').pop().split('?')[0];
        window.__CAP[kind] = txt;
        window.__CAP_META = window.__CAP_META || {};
        window.__CAP_META[kind] = { url: url, status: res.status, len: txt.length };
        console.log("CAPTURED", kind, txt.length);
      } catch (e) { console.log("cap fail", e && e.message); }
    }
    return res;
  };
  const oo = XMLHttpRequest.prototype.open;
  const os = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(m, u, ...r) { this.__u = u; return oo.call(this, m, u, ...r); };
  XMLHttpRequest.prototype.send = function(...a) {
    this.addEventListener('load', function() {
      try {
        if (this.__u && this.__u.includes(want)) {
          const kind = this.__u.split('/').pop().split('?')[0];
          window.__CAP[kind] = this.responseText;
          console.log("CAPTURED-XHR", kind, this.responseText.length);
        }
      } catch (e) {}
    });
    return os.apply(this, a);
  };
})();
"""

async def main():
    async with async_playwright() as p:
        br = await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx = br.contexts[0]
        pg = None
        for page in ctx.pages:
            if "algswj.apexlegendsstatus.com" in page.url:
                pg = page; break
        if not pg:
            print("no tab"); return
        await pg.add_init_script(HOOK)
        print("hook installed, reloading...")
        await pg.reload(wait_until="domcontentloaded", timeout=120000)

        for i in range(40):
            await pg.wait_for_timeout(2000)
            cap = await pg.evaluate("() => Object.keys(window.__CAP || {})")
            if cap:
                print(f"[{i*2}s] captured: {cap}", flush=True)
                if "winnerjourney" in cap:
                    break
            elif i % 5 == 0:
                print(f"[{i*2}s] waiting...", flush=True)

        caps = await pg.evaluate("() => window.__CAP || {}")
        meta = await pg.evaluate("() => window.__CAP_META || {}")
        print("meta:", json.dumps(meta, indent=1)[:600])
        for kind, body in caps.items():
            if len(body) > 500:
                fp = OUT / f"{GID}__{kind}.json"
                fp.write_text(body, encoding="utf-8")
                print(f"saved {fp.name} {len(body)/1024:.0f} KB")

        if "winnerjourney" in caps:
            doc = json.loads(caps["winnerjourney"])
            print("\n=== JOURNEY STRUCTURE ===")
            if isinstance(doc, dict):
                for k, v in doc.items():
                    if isinstance(v, list):
                        print(f"  {k}: list[{len(v)}]")
                        if v: print(f"      first: {json.dumps(v[0], ensure_ascii=False)[:400]}")
                    elif isinstance(v, dict):
                        print(f"  {k}: dict {list(v.keys())[:16]}")
                    else:
                        print(f"  {k}: {repr(v)[:120]}")
                rings = doc.get("rings")
                if isinstance(rings, list) and rings:
                    print("\n  RINGS:")
                    for r in rings:
                        print("    ", json.dumps(r, ensure_ascii=False)[:260])
        await br.close()

asyncio.run(main())
