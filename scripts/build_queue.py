"""Pick the harvest queue: Y6-Split2 Pro League, balanced across regions."""
import json, sys, collections
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
idx = json.loads((ROOT / "data" / "tournament_index.json").read_text(encoding="utf-8"))
raw = json.loads((ROOT / "raw" / "final_rings.json").read_text(encoding="utf-8"))
havemap = {r["game_id"]: r for r in raw}

TARGET = 150
scope = {g: v for g, v in idx.items()
         if v.get("split") == "Y6-Split2" and v.get("league") == "Pro-League"}

by_region = collections.defaultdict(list)
for g, v in scope.items():
    by_region[v["region"]].append(g)

# round-robin across regions, guessr-anchored games first (they let us validate)
for r in by_region:
    by_region[r].sort(key=lambda g: (g not in havemap, g))

queue, i = [], 0
regions = sorted(by_region)
while len(queue) < TARGET:
    added = False
    for r in regions:
        if i < len(by_region[r]) and len(queue) < TARGET:
            queue.append(by_region[r][i]); added = True
    if not added:
        break
    i += 1

out = [{"match_id": g, "region": scope[g]["region"], "day": scope[g].get("day"),
        "group": scope[g].get("group"), "title": scope[g].get("game_title"),
        "has_guessr": g in havemap} for g in queue]
(ROOT / "data" / "harvest_queue.json").write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                                 encoding="utf-8")
print(f"queue={len(queue)}")
print("  by region:", dict(collections.Counter(x["region"] for x in out)))
print("  with 4-ring guessr anchor:", sum(1 for x in out if x["has_guessr"]))
