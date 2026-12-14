// 사이트 기사 페이지의 '앞뒤 흐름'에 실제로 뜨는 연결을 뽑는다 (구조 점검용, 읽기만).
// 사이트 코드(src/lib/relations.ts)를 그대로 불러 data.ts getIssueFlow 와 같은 순서로 계산한다.
//   SITE_DIR=../minnat node --experimental-strip-types tools/flow_dump.mjs 25 > flow.json
// 결과는 structure_audit.py --judge-shown 이 채점하고, relation_judge.py --shown 이 규칙 연결을 판정한다.
const SITE = process.env.SITE_DIR || "../minnat";
const { relateIssues, mergeJudged, queryTerms } = await import(`${SITE}/src/lib/relations.ts`);
const BASE = process.env.SUPABASE_URL.replace(/\/$/, "") + "/rest/v1/";
const KEY = process.env.SUPABASE_SERVICE_KEY;
const H = { apikey: KEY, Authorization: `Bearer ${KEY}` };
const COLS = "id,title,summary,camp,actor_name,published_at";
const enc = encodeURIComponent;
async function q(path) {
  const r = await fetch(BASE + path, { headers: H });
  if (!r.ok) throw new Error(path.slice(0, 80) + " " + r.status);
  return r.json();
}
const names = (await q("politicians?select=name&limit=1000")).map((p) => p.name);
const safe = (t) => { t = t.trim(); return t.length >= 2 && t.length <= 20 && !/[,()"'*%\\]/.test(t) ? t : null; };

async function flow(issue) {
  const at = new Date(issue.published_at).getTime();
  const iso = (d) => new Date(at + d * 864e5).toISOString();
  const own = issue.actor_name
    ? await q(`issues?select=${COLS}&actor_name=eq.${enc(issue.actor_name)}&id=neq.${issue.id}&published_at=gte.${iso(-120)}&published_at=lte.${iso(120)}&order=published_at.desc&limit=300`)
    : [];
  const terms = [...new Set([issue.actor_name ?? "", ...queryTerms(issue, names)])].map(safe).filter(Boolean);
  let others = [];
  if (terms.length) {
    let p = `issues?select=${COLS}&or=(${enc(terms.map((w) => `title.ilike.*${w}*`).join(","))})&id=neq.${issue.id}&published_at=gte.${iso(-60)}&published_at=lte.${iso(60)}&order=published_at.desc&limit=200`;
    if (issue.actor_name) p += `&actor_name=neq.${enc(issue.actor_name)}`;
    others = await q(p);
  }
  const cols = "issue_id,related_id,kind,anchor_quote,related_quote,said";
  const rows = [...(await q(`issue_relations?select=${cols}&issue_id=eq.${issue.id}&limit=80`)),
                ...(await q(`issue_relations?select=${cols}&related_id=eq.${issue.id}&limit=80`))];
  const oid = (r) => (r.issue_id === issue.id ? r.related_id : r.issue_id);
  let judged = [];
  if (rows.length) {
    const items = await q(`issues?select=${COLS}&id=in.(${[...new Set(rows.map(oid))].join(",")})`);
    const m = new Map(items.map((x) => [x.id, x]));
    judged = rows.flatMap((r) => (m.get(oid(r)) ? [{ ...r, item: m.get(oid(r)) }] : []));
  }
  const seen = new Set();
  const pool = [...own, ...others].filter((x) => !seen.has(x.id) && seen.add(x.id));
  return mergeJudged(issue, relateIssues(issue, pool), judged);
}

// 고르는 법: 숫자 N → 최근 5일 기사 중 무작위 N개 (채점용)
//            --hours H → 최근 H시간 안에 들어온 기사 전부 (크롤 뒤 확인용)
//            --days D  → 최근 D일 기사 전부 (한 번 몰아서 확인)
const arg = process.argv[2] || "25";
let pick;
if (arg === "--hours" || arg === "--days") {
  const span = Number(process.argv[3]) * (arg === "--hours" ? 3600e3 : 864e5);
  const col = arg === "--hours" ? "created_at" : "published_at";
  const since = new Date(Date.now() - span).toISOString();
  pick = [];
  for (let off = 0; ; off += 1000) {
    const page = await q(`issues?select=${COLS}&${col}=gte.${since}&order=${col}.desc&limit=1000&offset=${off}`);
    pick.push(...page);
    if (page.length < 1000) break;
  }
} else {
  const since = new Date(Date.now() - 5 * 864e5).toISOString();
  const recent = await q(`issues?select=${COLS}&published_at=gte.${since}&actor_name=not.is.null&order=published_at.desc&limit=400`);
  // 고정 씨앗으로 섞는다 — 같은 날 다시 돌리면 같은 표본
  let seed = Number(process.env.SEED || new Date().toISOString().slice(0, 10).replace(/-/g, ""));
  const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
  pick = recent.map((x) => [rnd(), x]).sort((a, b) => a[0] - b[0]).map((x) => x[1]).slice(0, Number(arg));
}
const out = [];
for (const issue of pick) {
  const r = await flow(issue);
  const links = [];
  for (const k of ["earlier", "later", "otherSide"])
    for (const x of r[k]) links.push({ kind: k, src: x.judged ? "judged" : "rule", days: x.days, item: x.item, copies: x.copies.length });
  out.push({ issue, sameReport: r.sameReport.length, links });
}
console.log(JSON.stringify(out));
