"""사안 묶음 실험용으로 사건·정치인 이름을 JSON 으로 떨군다 (드라이런 전용, 쓰기 없음)."""
import json
import sys

from db import get_client, get_politicians
from storyline_builder import _all_clusters

out = sys.argv[1] if len(sys.argv) > 1 else "events-dump.json"
client = get_client()
events = [{k: e.get(k) for k in ("id", "actor_name", "summary", "first_reported_at", "category")}
          for e in _all_clusters(client) if e.get("summary")]
people = sorted({p["name"] for p in get_politicians()})
with open(out, "w", encoding="utf-8") as f:
    json.dump({"events": events, "people": people}, f, ensure_ascii=False)
print(f"사건 {len(events)}건 · 인물 {len(people)}명 → {out}")
