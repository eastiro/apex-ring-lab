import asyncio, json, sys
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parent.parent
OUT=ROOT/"raw"/"replay"; OUT.mkdir(parents=True,exist_ok=True)
BASE="https://algs-replay-api.apexlegendsstatus.com"
idx=json.loads((ROOT/"data"/"tournament_index.json").read_text(encoding="utf-8"))
ALL=list(idx.keys())

FETCH_JS = """
async (args) => {
  const out=[];
  for (const g of args.gids) {
    const t0=Date.now();
    try {
      const r=await fetch(args.base+'/'+g+'/api/winnerjourney',{credentials:'include'});
      const txt=await r.text();
      out.push({gid:g,status:r.status,len:txt.length,ms:Date.now()-t0,
                body:(r.status===200&&txt.length>2000)?txt:''});
    } catch(e){ out.push({gid:g,status:-1,len:0,ms:Date.now()-t0,body:'',err:String(e)}); }
  }
  return out;
}
"""
async def main():
    async with async_playwright() as p:
        br=await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        ctx=br.contexts[0]
        pg=None
        for page in ctx.pages:
            if "algswj.apexlegendsstatus.com" in page.url: pg=page
        if not pg: print("no tab"); return
        print("tab:",pg.url,flush=True)
        ck=await ctx.cookies()
        (OUT/"cookies_after_verify.json").write_text(json.dumps(ck,indent=1),encoding="utf-8")
        print("cookies:",[c["name"] for c in ck if "apexlegendsstatus" in c["domain"]],flush=True)

        SEED="04d731cfbdcb00dbc9af67714d8e8e11"
        probe=[g for g in ALL if g!=SEED][:3]
        got=await pg.evaluate(FETCH_JS,{"gids":probe,"base":BASE})
        print("--- PROBE ---",flush=True)
        for x in got:
            print(f"  {x['gid'][:12]} status={x['status']} len={x['len']:7d} {x['ms']}ms",flush=True)
        hits=[x for x in got if x["status"]==200 and x["len"]>2000]
        for x in hits: (OUT/f"{x['gid']}__winnerjourney.json").write_text(x["body"],encoding="utf-8")
        if not hits:
            print("!! grant is per-game or already expired",flush=True)
            # try the seed itself in case only that one is authorized
            g2=await pg.evaluate(FETCH_JS,{"gids":[SEED],"base":BASE})
            print("  seed:",g2[0]["status"],g2[0]["len"],flush=True)
            if g2[0]["status"]==200 and g2[0]["len"]>2000:
                (OUT/f"{SEED}__winnerjourney.json").write_text(g2[0]["body"],encoding="utf-8")
                print("  saved seed payload",flush=True)
            await br.close(); return
        print(f">>> GRANT OK ({len(hits)}/{len(probe)}). Bulk harvesting...",flush=True)
        remaining=[g for g in ALL if g not in {x['gid'] for x in hits}]
        fine=len(hits); dead=0; BATCH=8
        for i in range(0,len(remaining),BATCH):
            res=await pg.evaluate(FETCH_JS,{"gids":remaining[i:i+BATCH],"base":BASE})
            for x in res:
                if x["status"]==200 and x["len"]>2000:
                    (OUT/f"{x['gid']}__winnerjourney.json").write_text(x["body"],encoding="utf-8")
                    fine+=1; dead=0
                else: dead+=1
            if (i//BATCH)%5==0:
                print(f"  [{i+BATCH}/{len(remaining)}] ok={fine} dead={dead} last={res[-1]['status']}",flush=True)
            if dead>=16:
                print("!! grant exhausted",flush=True); break
        print("DONE saved:",len(list(OUT.glob('*__winnerjourney.json'))),flush=True)
        await br.close()
asyncio.run(main())
