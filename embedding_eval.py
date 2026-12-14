"""임베딩 대체 후보를 실제 사건으로 잰다 (DB 에 쓰지 않는다).

배경: OpenAI 크레딧이 0 이 되면서 사건 매칭 Stage 2 와 '비슷한 사례' 가 꺼졌다.
사용자가 공급자를 Claude 하나로 모으기로 했는데, Anthropic 에는 임베딩 API 가 없다.
그래서 돈 드는 새 계정 없이 크롤러 안에서 도는 무료 모델을 고른다.

정답 두 가지:
  1) **같은 사건 쌍 판정** — 같은 인물·7일 이내 사건 쌍을 뽑아 Sonnet 5.5 가
     '같은 사건인가' 를 판정한다(정답지). 각 방식의 코사인으로 AUC·최적 F1 을 잰다.
     Stage 2 가 실제로 하는 일이 이것이다.
  2) **OpenAI 이웃 일치** — 저장된 text-embedding-3-small 벡터가 있는 사건끼리
     top-5 이웃이 얼마나 겹치는지. 예전 품질을 얼마나 따라가는지의 참고치.

    python embedding_eval.py --pairs 200 --seed 20261214
"""
import argparse
import json
import math
import random
import time
from datetime import datetime

import numpy as np

from db import get_client, fetch_all
from model_caps import QUALITY_MODEL, json_output, text_of

CANDIDATES = [
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
    "google/embeddinggemma-300m",
    "Qwen/Qwen3-Embedding-0.6B-Q",
    "intfloat/multilingual-e5-large",
]


def _parse_vec(v):
    if v is None:
        return None
    if isinstance(v, str):
        v = json.loads(v)
    a = np.asarray(v, dtype=np.float32)
    n = np.linalg.norm(a)
    return a / n if n else None


def load_events(client) -> list[dict]:
    rows = fetch_all(lambda s, e: client.table("issue_clusters")
                     .select("id, actor_name, category, first_reported_at, summary, embedding, representative_issue_id")
                     .range(s, e).execute().data)
    rep_ids = [r["representative_issue_id"] for r in rows if r.get("representative_issue_id")]
    titles = {}
    for i in range(0, len(rep_ids), 200):
        chunk = rep_ids[i:i + 200]
        for it in client.table("issues").select("id, title, summary").in_("id", chunk).execute().data:
            titles[it["id"]] = it
    out = []
    for r in rows:
        rep = titles.get(r.get("representative_issue_id")) or {}
        title = (rep.get("title") or "").strip()
        body = (rep.get("summary") or r.get("summary") or "").strip()
        if not title:
            continue
        out.append({**r, "title": title, "text": f"{title} {body[:500]}".strip(),
                    "openai": _parse_vec(r.get("embedding"))})
    return out


def _day(e):
    return datetime.fromisoformat((e["first_reported_at"] or "1970-01-01")[:19])


def sample_pairs(events, n, seed, hard=False):
    """같은 인물 · 7일 이내. 인물이 없으면 같은 카테고리 · 3일 이내."""
    rng = random.Random(seed)
    pairs = []
    by_actor = {}
    for e in events:
        by_actor.setdefault(e.get("actor_name") or "", []).append(e)
    for actor, group in by_actor.items():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                gap = abs((_day(a) - _day(b)).days)
                if actor and gap <= 7:
                    pairs.append((a, b))
                elif not actor and gap <= 3 and a.get("category") == b.get("category"):
                    pairs.append((a, b))
    rng.shuffle(pairs)
    if not hard:
        return pairs[:n]
    # 어려운 쌍: 글자 3-gram 유사도 상위 25% 후보에서 뽑는다 — 무작위 표본엔 같은 사건이
    # 6/240 뿐이라 임계값을 정하기에 양성이 너무 적다
    pos = {e["id"]: i for i, e in enumerate(events)}
    ng = char_ngram_vectors([e["text"] for e in events])
    scored = sorted(pairs, key=lambda ab: -_sparse_cos(ng[pos[ab[0]["id"]]], ng[pos[ab[1]["id"]]]))
    top = scored[: max(n, len(scored) // 4)]
    rng.shuffle(top)
    return top[:n]


SYSTEM = ("한국 정치 뉴스의 두 사건 제목·요약을 보고, 같은 현실 사건(같은 행위, 같은 발언, "
          "같은 처분, 같은 회의)을 다룬 것인지 판정한다. 같은 인물의 다른 사건, "
          "같은 사안의 다른 국면(예: 기소와 1심 판결)은 다른 사건이다.")
SCHEMA = {"type": "object", "properties": {"answers": {"type": "array", "items": {
    "type": "object", "properties": {"i": {"type": "integer"}, "same": {"type": "boolean"}},
    "required": ["i", "same"], "additionalProperties": False}}},
    "required": ["answers"], "additionalProperties": False}


def label_pairs(pairs, batch=20):
    import anthropic
    from config import ANTHROPIC_API_KEY
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    labels = {}
    cost_in = cost_out = 0
    for s in range(0, len(pairs), batch):
        chunk = pairs[s:s + batch]
        lines = []
        for k, (a, b) in enumerate(chunk):
            lines.append(f"[{s + k}]\nA: {a['text'][:300]}\nB: {b['text'][:300]}")
        msg = client.messages.create(
            model=QUALITY_MODEL, max_tokens=4000, system=SYSTEM,
            messages=[{"role": "user", "content": "\n\n".join(lines) + "\n\n각 번호마다 같은 사건이면 same=true."}],
            output_config=json_output(SCHEMA),
        )
        cost_in += msg.usage.input_tokens
        cost_out += msg.usage.output_tokens
        for a in json.loads(text_of(msg))["answers"]:
            labels[a["i"]] = bool(a["same"])
    print(f"[label] {len(labels)}/{len(pairs)} 판정 · 입력 {cost_in} 출력 {cost_out} 토큰")
    return labels


def auc(scores, ys):
    pos = [s for s, y in zip(scores, ys) if y]
    neg = [s for s, y in zip(scores, ys) if not y]
    if not pos or not neg:
        return float("nan")
    wins = sum((p > q) + 0.5 * (p == q) for p in pos for q in neg)
    return wins / (len(pos) * len(neg))


def best_f1(scores, ys):
    best = (0.0, None)
    for t in sorted(set(scores)):
        tp = sum(1 for s, y in zip(scores, ys) if s >= t and y)
        fp = sum(1 for s, y in zip(scores, ys) if s >= t and not y)
        fn = sum(1 for s, y in zip(scores, ys) if s < t and y)
        if tp == 0:
            continue
        p, r = tp / (tp + fp), tp / (tp + fn)
        f = 2 * p * r / (p + r)
        if f > best[0]:
            best = (f, t)
    return best


def char_ngram_vectors(texts, n=3):
    from collections import Counter
    docs = [Counter(t.replace(" ", "")[i:i + n] for i in range(max(0, len(t.replace(" ", "")) - n + 1))) for t in texts]
    df = Counter(g for d in docs for g in d)
    N = len(docs)
    vecs = []
    for d in docs:
        v = {g: (1 + math.log(c)) * math.log((N + 1) / (df[g] + 1)) for g, c in d.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({g: x / norm for g, x in v.items()})
    return vecs


def _sparse_cos(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(g, 0.0) for g, x in a.items())


def encode(model_name, texts):
    from fastembed import TextEmbedding
    t0 = time.time()
    m = TextEmbedding(model_name=model_name)
    load = time.time() - t0
    prefix = ""
    if "e5" in model_name:
        prefix = "query: "
    elif "embeddinggemma" in model_name:
        prefix = "task: sentence similarity | query: "
    t1 = time.time()
    vecs = [np.asarray(v, dtype=np.float32) for v in m.embed([prefix + t for t in texts], batch_size=32)]
    enc = time.time() - t1
    vecs = [v / (np.linalg.norm(v) or 1.0) for v in vecs]
    return vecs, load, enc / max(1, len(texts))


def neighbor_overlap(events, vecs, k=5):
    idx = [i for i, e in enumerate(events) if e["openai"] is not None]
    if len(idx) < k + 2:
        return float("nan")
    O = np.stack([events[i]["openai"] for i in idx])
    C = np.stack([vecs[i] for i in idx])
    so, sc = O @ O.T, C @ C.T
    np.fill_diagonal(so, -9)
    np.fill_diagonal(sc, -9)
    tot = 0.0
    for r in range(len(idx)):
        a = set(np.argsort(-so[r])[:k])
        b = set(np.argsort(-sc[r])[:k])
        tot += len(a & b) / k
    return tot / len(idx)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", type=int, default=200)
    ap.add_argument("--seed", type=int, default=20261214)
    ap.add_argument("--models", default=",".join(CANDIDATES))
    ap.add_argument("--hard", action="store_true", help="글자 유사도 상위 쌍에서 표본 (양성 늘리기)")
    args = ap.parse_args()

    client = get_client()
    events = load_events(client)
    print(f"[data] 사건 {len(events)}건 · OpenAI 벡터 있는 사건 {sum(e['openai'] is not None for e in events)}건")
    pairs = sample_pairs(events, args.pairs, args.seed, hard=args.hard)
    labels = label_pairs(pairs)
    keep = [k for k in range(len(pairs)) if k in labels]
    ys = [labels[k] for k in keep]
    print(f"[pairs] {len(keep)}쌍 · 같은 사건 {sum(ys)} · 다른 사건 {len(ys) - sum(ys)}")

    pos = {e["id"]: i for i, e in enumerate(events)}
    results = []

    def cutoffs(sims):
        """MATCH 후보: 그 이상에서 정밀도 ≥ 0.95 인 가장 낮은 값.
        REJECT 후보: 그 이하에 같은 사건이 하나도 없는 가장 높은 값."""
        order = sorted(zip(sims, ys), key=lambda t: -t[0])
        match = None
        tp = fp = 0
        for s_, y in order:
            tp += y; fp += 1 - y
            if tp and tp / (tp + fp) >= 0.95:
                match = s_
        pos_min = min((s_ for s_, y in zip(sims, ys) if y), default=None)
        return match, pos_min

    def report(name, sims, overlap, extra=""):
        m_, r_ = cutoffs(sims)
        extra = f"{extra} · MATCH≥{m_ if m_ is None else round(m_, 3)} · 양성최저 {r_ if r_ is None else round(r_, 3)}"
        pos = sorted(s_ for s_, y in zip(sims, ys) if y)
        neg = sorted(s_ for s_, y in zip(sims, ys) if not y)
        def pct(xs, q):
            return None if not xs else round(float(xs[min(len(xs) - 1, int(q * len(xs)))]), 3)
        extra += (f" · 양성 p10 {pct(pos, 0.10)} p50 {pct(pos, 0.5)}"
                  f" · 음성 p50 {pct(neg, 0.5)} p90 {pct(neg, 0.9)} p95 {pct(neg, 0.95)} p99 {pct(neg, 0.99)}")
        a = auc(sims, ys)
        f, t = best_f1(sims, ys)
        results.append({"method": name, "auc": round(a, 3), "f1": round(f, 3),
                        "threshold": None if t is None else round(float(t), 3),
                        "openai_top5_overlap": None if overlap != overlap else round(overlap, 3), "extra": extra})
        print(f"[result] {name:62s} AUC {a:.3f} · F1 {f:.3f} @ {t if t is None else round(float(t), 3)} · OpenAI top5 겹침 {overlap:.3f} {extra}")

    # OpenAI — 두 사건 모두 벡터가 있는 쌍에서만
    sub = [(k, y) for k, y in zip(keep, ys)
           if pairs[k][0]["openai"] is not None and pairs[k][1]["openai"] is not None]
    if len(sub) >= 10:
        s = [float(pairs[k][0]["openai"] @ pairs[k][1]["openai"]) for k, _ in sub]
        yy = [y for _, y in sub]
        print(f"[result] openai text-embedding-3-small (벡터 있는 {len(sub)}쌍만) AUC {auc(s, yy):.3f} · F1 {best_f1(s, yy)[0]:.3f}")

    texts = [e["text"] for e in events]
    ng = char_ngram_vectors(texts)
    sims = [_sparse_cos(ng[pos[pairs[k][0]["id"]]], ng[pos[pairs[k][1]["id"]]]) for k in keep]
    report("char-3gram tf-idf (모델 없음)", sims, float("nan"))

    for name in [m for m in args.models.split(",") if m]:
        try:
            vecs, load, per = encode(name, texts)
        except Exception as ex:  # 한 모델이 안 받아져도 나머지는 잰다
            print(f"[skip] {name}: {type(ex).__name__}: {ex}")
            continue
        sims = [float(vecs[pos[pairs[k][0]["id"]]] @ vecs[pos[pairs[k][1]["id"]]]) for k in keep]
        report(name, sims, neighbor_overlap(events, vecs), f"· 로드 {load:.0f}s · 건당 {per * 1000:.0f}ms")

    print("EVAL_JSON " + json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
