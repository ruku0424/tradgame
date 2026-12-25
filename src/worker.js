import { DurableObject } from "cloudflare:workers";

const GOODS = ["쌀", "옷", "석유"], WORKERS = 10, ROUND = 90;
const ONLINE = 30, FORGET = 600; // 초: 접속 표시 기준, 기록 삭제 기준
const POP_COST = [10, 20, 45, 90, 180, 360];  // 인구 단계별 골드
const TECH_MIN = [5, 10, 30, 70], TECH_WORK = [0, 0, 3, 6]; // 기술 1~4단계 최저가, 노동력
const workers = p => WORKERS + 2 * p.pop;
function baseTech(table, main) { // 자원이 부족한 시드일수록 가진 기술이 높음
  const sum = GOODS.reduce((s, g) => s + table[g], 0);
  const bonus = sum <= 5 ? 2 : sum <= 6 ? 1 : 0;
  return Object.fromEntries(GOODS.map(g => [g, g === main ? 2 + bonus : 0]));
}
const haul = p => Math.floor(workers(p) / 2); // 라운드당 거래 노동력
const TECH_COST = [10, 25, 60, 150]; // 골드로 직접 올리는 비용 (1~4단계)
const costOf = (p, g) => 4 - p.table[g]; // 1개에 필요한 일꾼 (특산품 1명)
const online = p => !!p && now() - p.seen < ONLINE;
const MODES = { "배": [6, 20], "비행기": [20, 100000], "차": [2, 10], "철도": [0, 100000] }; // [운송비, 최대 상자]
const BUILD = { "차": 20, "철도": 60 };
const REGIONS = { "평야": "쌀", "방직 도시": "옷", "사막 유전": "석유" };

const need = (ok, msg) => { if (!ok) throw new Error("!" + msg); };
const has = (o, k) => Object.hasOwn(o, k);
const pair = (a, b) => [a, b].sort().join("|");
const now = () => Date.now() / 1000;
const num = (v, low) => {
  const n = Number(v);
  need(Number.isInteger(n) && n >= low && n <= 100000, "수량을 확인해 주세요.");
  return n;
};
function seeded(text) { // 같은 시드 = 같은 결과
  let a = 2166136261;
  for (const c of text) a = Math.imul(a ^ c.codePointAt(0), 16777619);
  return () => {
    a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function addCountry(S, name, seed) {
  const names = Object.keys(REGIONS), used = Object.values(S.players).map(p => p.region);
  const count = r => used.filter(u => u === r).length;
  const rng = seed ? seeded(seed) : Math.random;
  const pool = seed ? names : names.filter(r => count(r) === Math.min(...names.map(count)));
  const region = pool[Math.floor(rng() * pool.length)], main = REGIONS[region];
  const table = {}, stock = {};
  for (const g of GOODS) {
    table[g] = g === main ? 3 : 1 + Math.floor(rng() * 2); // 일꾼 1명당 상자
    stock[g] = g === main ? 3 : 0;
  }
  const token = crypto.randomUUID();
  S.players[++S.next] = { v: 3, token, name, seen: now(), region, gold: 60, made: false, table, stock,
                          pop: 0, used: 0, tech: baseTech(table, main) };
  return token;
}

function newRoom() {
  return { next: 0, round: 1, until: now() + ROUND, players: {}, links: [], requests: [],
           routes: [], offers: {}, chats: [], ships: [] };
}

function remove(S, gone) { // 나간 유저와 관련 기록 삭제
  if (!gone.length) return false;
  const out = i => gone.includes(i), keep = x => !out(x.from) && !out(x.to);
  for (const i of gone) delete S.players[i];
  S.links = S.links.filter(k => !k.split("|").some(out));
  S.routes = S.routes.filter(k => !k.split("|").slice(0, 2).some(out));
  S.requests = S.requests.filter(r => !r.some(out));
  S.chats = S.chats.filter(keep);
  S.ships = S.ships.filter(keep);
  S.offers = Object.fromEntries(Object.entries(S.offers).filter(([, o]) => keep(o)));
  return true;
}

function act(S, d) {
  const P = S.players;
  if (d.type === "join") {
    const name = String(d.name ?? "").trim().slice(0, 12);
    remove(S, Object.keys(P).filter(i => now() - P[i].seen > FORGET));
    need(name, "나라 이름을 입력해 주세요.");
    need(Object.values(P).every(p => p.name !== name), "이미 있는 나라 이름입니다.");
    need(Object.values(P).filter(online).length < 15, "이 방은 가득 찼습니다.");
    return { token: addCountry(S, name, String(d.seed ?? "").trim().slice(0, 30)) };
  }
  const me = Object.keys(P).find(i => P[i].token === d.token);
  need(me, "다시 입장해 주세요.");
  const mine = P[me], other = String(d.to);

  if (d.type === "produce") {
    const alloc = GOODS.map(g => num(d.count?.[g] ?? 0, 0));
    const labor = GOODS.reduce((s, g, i) => s + alloc[i] * costOf(mine, g), 0);
    need(!mine.made, "이번 라운드는 이미 생산했습니다.");
    need(labor <= workers(mine) - mine.used, `남은 노동력은 ${workers(mine) - mine.used}명입니다.`);
    mine.used += labor;
    GOODS.forEach((g, i) => mine.stock[g] += alloc[i]);
    mine.made = true;
  } else if (d.type === "pop") {
    const cost = POP_COST[mine.pop];
    need(cost, "인구가 최고 단계입니다.");
    need(mine.gold >= cost, "골드가 부족합니다.");
    mine.gold -= cost;
    mine.pop++;
  } else if (d.type === "research") {
    need(GOODS.includes(d.good), "항목을 확인해 주세요.");
    const cost = TECH_COST[mine.tech[d.good]];
    need(cost, "이 기술은 최고 단계입니다.");
    need(mine.gold >= cost, "골드가 부족합니다.");
    mine.gold -= cost;
    mine.tech[d.good]++;
  } else if (d.type === "sell") {
    need(GOODS.includes(d.good), "항목을 확인해 주세요.");
    const qty = num(d.qty, 1);
    need(mine.stock[d.good] >= qty, "재고가 부족합니다.");
    mine.stock[d.good] -= qty;
    mine.gold += qty * (1 + mine.tech[d.good]);
  } else if (d.type === "request") {
    need(has(P, other) && other !== me && online(P[other]), "접속 중인 상대를 골라 주세요.");
    const back = S.requests.findIndex(([a, b]) => a === other && b === me);
    if (back >= 0) {
      S.requests.splice(back, 1);
      if (!S.links.includes(pair(me, other))) S.links.push(pair(me, other));
    } else if (!S.links.includes(pair(me, other)) && !S.requests.some(([a, b]) => a === me && b === other)) {
      S.requests.push([me, other]);
    }
  } else if (["chat", "offer", "route", "tech"].includes(d.type)) {
    need(online(P[other]), "상대가 접속 중이 아닙니다.");
    need(has(P, other) && S.links.includes(pair(me, other)), "먼저 무역 협상을 맺어야 합니다.");
    const road = m => S.routes.includes(pair(me, other) + "|" + m);
    if (d.type === "chat") {
      const text = String(d.text ?? "").trim().slice(0, 200);
      if (text) S.chats = [...S.chats, { from: me, to: other, text }].slice(-200);
    } else if (d.type === "tech") {
      need(GOODS.includes(d.good), "항목을 확인해 주세요.");
      const level = mine.tech[d.good], price = num(d.price, 1);
      need(P[other].tech[d.good] > level, "상대의 기술이 더 높아야 살 수 있습니다.");
      need(price >= TECH_MIN[level], `최저 가격은 ${TECH_MIN[level]}골드입니다.`);
      for (const [id, o] of Object.entries(S.offers))
        if (o.kind === "tech" && o.from === me && o.good === d.good) delete S.offers[id];
      S.offers[++S.next] = { kind: "tech", from: me, to: other, by: me, good: d.good, price, at: now() };
    } else if (d.type === "route") {
      need(has(BUILD, d.mode), "길 종류를 골라 주세요.");
      need(!road(d.mode), "이미 연결되어 있습니다.");
      S.offers[++S.next] = { kind: "route", from: me, to: other, mode: d.mode, at: now() };
    } else {
      need(GOODS.includes(d.give) && GOODS.includes(d.get) && has(MODES, d.mode), "항목을 확인해 주세요.");
      need(!has(BUILD, d.mode) || road(d.mode), "아직 그 길이 없습니다.");
      S.offers[++S.next] = { kind: "trade", from: me, to: other, mode: d.mode, give: d.give,
        get: d.get, n: num(d.n, 1), m: num(d.m, 1), at: now() };
    }
  } else if (d.type === "accept" || d.type === "reject" || d.type === "counter") {
    const o = has(S.offers, d.id) ? S.offers[d.id] : null;
    need(o && (o.from === me || o.to === me), "사라진 제안입니다.");
    if (d.type !== "reject") need((o.by ?? o.from) !== me, "상대의 답을 기다려 주세요.");
    if (d.type === "counter") {
      need(o.kind === "tech", "기술 거래만 흥정할 수 있습니다.");
      const price = num(d.price, 1), min = TECH_MIN[P[o.from].tech[o.good]];
      need(price >= min, `최저 가격은 ${min}골드입니다.`);
      Object.assign(o, { price, by: me });
      return {};
    }
    if (d.type === "accept" && o.kind === "tech") {
      const buyer = P[o.from], seller = P[o.to], level = buyer.tech[o.good];
      need(online(buyer) && online(seller), "상대가 접속 중이 아닙니다.");
      need(seller.tech[o.good] > level, "더 이상 살 수 없는 기술입니다.");
      need(buyer.gold >= o.price, "사는 나라의 골드가 부족합니다.");
      need(workers(buyer) - buyer.used >= TECH_WORK[level], `사는 나라의 노동력이 ${TECH_WORK[level]}명 필요합니다.`);
      buyer.gold -= o.price;
      seller.gold += o.price;
      buyer.used += TECH_WORK[level];
      buyer.tech[o.good]++;
    } else if (d.type === "accept") {
      need(online(P[o.from]), "상대가 접속 중이 아닙니다.");
      const a = P[o.from], b = mine;
      const [price, max] = o.kind === "route" ? [BUILD[o.mode]] : MODES[o.mode];
      const cost = price / 2;
      need(Math.min(a.gold, b.gold) >= cost, "두 나라 중 골드가 부족한 곳이 있습니다.");
      if (o.kind === "route") {
        const key = pair(o.from, me) + "|" + o.mode;
        need(!S.routes.includes(key), "이미 연결되어 있습니다.");
        S.routes.push(key);
      } else {
        need(a.stock[o.give] >= o.n, "제안한 나라의 재고가 부족합니다.");
        need(b.stock[o.get] >= o.m, "받는 나라의 재고가 부족합니다.");
        need(Math.max(o.n, o.m) <= max, `${o.mode}은(는) 한 번에 ${max}개까지입니다.`);
        const use = Math.ceil(Math.max(o.n, o.m) / 5); // 5개당 1
        need([a, b].every(p => haul(p) - (p.traded ?? 0) >= use), `거래 노동력이 두 나라 모두 ${use} 필요합니다. 다음 라운드에 채워집니다.`);
        a.traded = (a.traded ?? 0) + use; b.traded = (b.traded ?? 0) + use;
        a.stock[o.give] += -o.n; b.stock[o.give] += o.n; // 바로 도착
        b.stock[o.get] -= o.m; a.stock[o.get] += o.m;
        for (const [from, to, good, qty] of [[o.from, me, o.give, o.n], [me, o.from, o.get, o.m]])
          S.ships.push({ id: ++S.next, from, to, good, qty, mode: o.mode, at: now() }); // 지도 애니메이션용
      }
      a.gold -= cost;
      b.gold -= cost;
    }
    delete S.offers[d.id];
  } else need(false, "알 수 없는 요청입니다.");
  return {};
}

function tick(S) { // 바뀐 것이 있으면 true
  let changed = false;
  if (now() >= S.until) {
    changed = true;
    S.round++;
    S.until = now() + ROUND;
    for (const p of Object.values(S.players)) { p.made = false; p.used = 0; p.traded = 0; p.gold += 20; }
  }
  S.ships = S.ships.filter(s => now() - s.at < 12);
  return changed;
}

function view(S, token) {
  const P = S.players, me = Object.keys(P).find(i => P[i].token === token);
  if (!me) return { me: null };
  const partners = Object.keys(P).filter(i => online(P[i]) && S.links.includes(pair(me, i)));
  const { token: _, ...mine } = P[me];
  const mineOnly = list => list.filter(x => x.from === me || x.to === me);
  return {
    me, mine, workers: workers(P[me]), haul: haul(P[me]) - (P[me].traded ?? 0), popCost: POP_COST[P[me].pop] ?? null,
    techCost: TECH_COST, techMin: TECH_MIN, techWork: TECH_WORK,
    techs: Object.fromEntries(partners.map(i => [i, P[i].tech])), round: S.round, left: Math.max(0, Math.floor(S.until - now())),
    players: Object.entries(P).filter(([, p]) => online(p)).map(([id, p]) => ({ id, name: p.name, region: p.region, gold: p.gold, pop: p.pop, tech: p.tech,
      sets: Math.min(...Object.values(p.stock)) })).sort((a, b) => b.sets - a.sets || b.gold - a.gold),
    tables: Object.fromEntries(partners.map(i => [i, P[i].table])),
    requests: S.requests.filter(r => r[1] === me && online(P[r[0]])).map(r => r[0]),
    offers: mineOnly(Object.entries(S.offers).map(([id, o]) => ({ ...o, id }))).filter(o => online(P[o.from]) && online(P[o.to])),
    routes: partners.flatMap(i => Object.keys(BUILD)
      .filter(m => S.routes.includes(pair(me, i) + "|" + m)).map(m => [i, m])),
    chats: mineOnly(S.chats),
    ships: S.ships.filter(s => s.mode),
  };
}

export class Room extends DurableObject { // 방 하나 = 객체 하나
  // 로비 객체(__lobby)가 쓰는 방 목록
  async report(code, count) {
    await this.ctx.storage.put("r:" + code, { code, count, at: now() });
  }
  async rooms() {
    const open = [];
    for (const [key, r] of await this.ctx.storage.list({ prefix: "r:" })) {
      if (now() - r.at < ONLINE && r.count) open.push({ code: r.code, count: r.count });
      else await this.ctx.storage.delete(key);
    }
    return open.sort((a, b) => b.count - a.count).slice(0, 50);
  }

  async handle(d, code) {
    let S = await this.ctx.storage.get("s");
    if (!S) {
      if (d.type === "state") return { me: null };
      if (d.type !== "join") return { error: "방이 없습니다. 다시 입장해 주세요." };
      S = newRoom();
    }
    // 예전에 저장된 AI 나라는 지웁니다
    let changed = remove(S, Object.keys(S.players).filter(i => S.players[i].ai));
    for (const [id, p] of Object.entries(S.players)) if (!(p.v >= 2)) { // 상자 단위로 변환
      for (const s of S.ships) if (s.to === id) p.stock[s.good] += s.qty;
      for (const g of GOODS) {
        p.table[g] = g === REGIONS[p.region] ? 3 : p.table[g] >= 4 ? 2 : 1;
        p.stock[g] = Math.floor(p.stock[g] / 10);
      }
      p.v = 2; S.offers = {}; S.ships = S.ships.filter(s => s.to !== id); changed = true;
    }
    for (const p of Object.values(S.players)) if (p.v !== 3) { // 기계 삭제
      if (!REGIONS[p.region]) { p.region = "평야"; p.table["쌀"] = 3; }
      for (const o of [p.table, p.stock, p.tech]) if (o) delete o["기계"];
      p.v = 3; S.offers = {}; S.ships = []; changed = true;
    }
    for (const p of Object.values(S.players)) if (!p.tech) { // 예전 데이터 보정
      Object.assign(p, { pop: 0, used: 0, tech: baseTech(p.table, REGIONS[p.region]) });
      changed = true;
    }
    if (tick(S)) changed = true;
    const self = Object.values(S.players).find(p => p.token === d.token);
    const beat = !!self && !(now() - self.seen < 10);
    if (beat) { self.seen = now(); changed = true; }
    let result;
    try {
      result = d.type === "state" ? view(S, d.token) : act(S, d);
    } catch (e) {
      if (!e.message.startsWith("!")) throw e;
      result = { error: e.message.slice(1) };
    }
    if (changed || d.type !== "state") await this.ctx.storage.put("s", S);
    if (beat || (d.type === "join" && result.token)) {
      const lobby = this.env.ROOM.get(this.env.ROOM.idFromName("__lobby"));
      await lobby.report(code, Object.values(S.players).filter(online).length);
    }
    return result;
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    let d;
    if (url.pathname === "/rooms") {
      return Response.json(await env.ROOM.get(env.ROOM.idFromName("__lobby")).rooms());
    } else if (url.pathname === "/state") {
      d = { type: "state", room: url.searchParams.get("room"), token: url.searchParams.get("token") };
    } else if (url.pathname === "/act" && request.method === "POST") {
      const body = await request.text();
      if (body.length > 5000) return new Response("Too large", { status: 413 });
      try { d = JSON.parse(body); } catch { d = null; }
      if (!d || d.type === "state") return Response.json({ error: "잘못된 요청입니다." });
    } else return env.ASSETS ? env.ASSETS.fetch(request) : new Response("Not found", { status: 404 });
    const code = String(d.room ?? "").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "").slice(0, 12) || "public";
    return Response.json(await env.ROOM.get(env.ROOM.idFromName(code)).handle(d, code));
  },
};
