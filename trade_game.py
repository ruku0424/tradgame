# 실행: python trade_game.py  →  브라우저에서 http://localhost:8000
import json, random, socket, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

GOODS = ["쌀", "옷", "기계", "석유"]
WORKERS = 10
MODES = {  # 이름: (무역 1회 운송비, 도착 시간(초))
    "배": (6, 45), "비행기": (20, 0), "차": (2, 20), "철도": (0, 5)}
BUILD = {"차": 20, "철도": 60}  # 통행 허가·건설비 (두 나라가 반씩)

ROUND = 90  # 라운드 길이(초)
REGIONS = {"평야": "쌀", "방직 도시": "옷", "공업 지대": "기계", "사막 유전": "석유"}

lock = threading.Lock()
rooms = {}
# 아래 변수들은 요청마다 해당 방의 것으로 바뀝니다 (lock 안에서만 사용)
players, links, requests, routes = {}, set(), set(), set()
offers, chats, shipments, game = {}, [], [], {}

def add_country(name, ai=False, seed=""):
    used = [p["region"] for p in players.values()]
    rng = random.Random(seed or None)  # 같은 시드 = 같은 지역과 생산력
    region = rng.choice(list(REGIONS)) if seed else random.choice([r for r in REGIONS if used.count(r) == min(map(used.count, REGIONS))])
    main = REGIONS[region]
    token, pid = uuid.uuid4().hex, str(new_id())
    players[pid] = {"token": token, "name": name, "ai": ai, "region": region, "gold": 60, "made": False,
                    "table": {g: rng.randint(6, 9) if g == main else rng.randint(1, 5) for g in GOODS},
                    "stock": {g: 30 if g == main else 0 for g in GOODS}}
    return token

def ai_produce():
    for p in players.values():
        if p["ai"] and not p["made"]:
            for g in GOODS:
                p["stock"][g] += p["table"][g] * (4 if g == REGIONS[p["region"]] else 2)
            p["made"] = True

def enter(code, create=False):
    now = time.time()
    for c in [c for c, r in rooms.items() if now - r["game"]["seen"] > 3600]:
        del rooms[c]
    new = code not in rooms
    if new:
        if not create: return False
        need(len(rooms) < 100, "서버에 방이 가득 찼습니다.")
        rooms[code] = {"players": {}, "links": set(), "requests": set(), "routes": set(),
                       "offers": {}, "chats": [], "shipments": [],
                       "game": {"next": 1, "round": 1, "until": now + ROUND, "seen": now}}
    globals().update(rooms[code])
    game["seen"] = now
    if new:
        for i in "ABC": add_country("AI " + i + "국", ai=True)
        ai_produce()
    return True

def room_code(v):
    return "".join(c for c in str(v).lower() if c.isalnum())[:12] or "public"

def tick():
    now = time.time()
    if now >= game["until"]:
        game["round"] += 1
        game["until"] = now + ROUND
        for p in players.values():
            p["made"] = False
            p["gold"] += 20
        ai_produce()
    arrive()
    for oid, o in list(offers.items()):
        ai = players[o["to"]]
        if not ai["ai"] or now - o["at"] < 3: continue
        try:
            if o["kind"] == "trade":  # AI는 생산에 드는 일손이 이득일 때만 수락
                need(o["n"] / ai["table"][o["give"]] > o["m"] / ai["table"][o["get"]], "그 조건은 우리에게 이득이 없습니다.")
            act({"type": "accept", "id": oid, "token": ai["token"]})
        except ValueError as e:
            chats.append({"from": o["to"], "to": o["from"], "text": str(e)})
            offers.pop(oid, None)

def pair(a, b): return frozenset((a, b))

def need(cond, msg):
    if not cond: raise ValueError(msg)

def new_id():
    game["next"] += 1
    return game["next"]

def number(v, low=0):
    n = int(v)
    need(low <= n <= 100000, "수량을 확인해 주세요.")
    return n

def arrive():
    now = time.time()
    for s in shipments[:]:
        if s["at"] <= now:
            players[s["to"]]["stock"][s["good"]] += s["qty"]
            shipments.remove(s)

def act(d):
    kind = d.get("type")
    if kind == "join":
        name = str(d.get("name", "")).strip()[:12]
        need(name, "나라 이름을 입력해 주세요.")
        need(all(p["name"] != name for p in players.values()), "이미 있는 나라 이름입니다.")
        need(len(players) < 15, "이 방은 가득 찼습니다.")
        return {"token": add_country(name, seed=str(d.get("seed", "")).strip()[:30])}
    me = next((i for i, p in players.items() if p["token"] == d.get("token")), None)
    need(me, "다시 입장해 주세요.")
    mine = players[me]
    other = d.get("to")

    if kind == "produce":
        alloc = {g: number(d["alloc"].get(g, 0)) for g in GOODS}
        need(not mine["made"], "이번 라운드는 이미 생산했습니다.")
        need(sum(alloc.values()) <= WORKERS, f"일꾼은 {WORKERS}명까지입니다.")
        for g in GOODS:
            mine["stock"][g] += alloc[g] * mine["table"][g]
        mine["made"] = True
    elif kind == "request":
        need(other in players and other != me, "상대 나라를 골라 주세요.")
        if players[other]["ai"] or (other, me) in requests:
            links.add(pair(me, other))
            requests.discard((other, me))
        elif pair(me, other) not in links:
            requests.add((me, other))
    elif kind in ("chat", "offer", "route"):
        need(other in players and pair(me, other) in links, "먼저 무역 협상을 맺어야 합니다.")
        if kind == "chat":
            text = str(d.get("text", "")).strip()[:200]
            if text:
                chats.append({"from": me, "to": other, "text": text})
                del chats[:-300]
        elif kind == "route":
            mode = d.get("mode")
            need(mode in BUILD, "길 종류를 골라 주세요.")
            need((pair(me, other), mode) not in routes, "이미 연결되어 있습니다.")
            offers[str(new_id())] = {"kind": "route", "from": me, "to": other, "mode": mode, "at": time.time()}
        else:
            o = {"kind": "trade", "from": me, "to": other, "mode": d.get("mode"),
                 "give": d.get("give"), "get": d.get("get"),
                 "n": number(d.get("n"), 1), "m": number(d.get("m"), 1)}
            need(o["give"] in GOODS and o["get"] in GOODS and o["mode"] in MODES, "항목을 확인해 주세요.")
            need(o["mode"] not in BUILD or (pair(me, other), o["mode"]) in routes, "아직 그 길이 없습니다.")
            o["at"] = time.time()
            offers[str(new_id())] = o
    elif kind in ("accept", "reject"):
        oid = d.get("id")
        o = offers.get(oid)
        need(o and me in (o["from"], o["to"]), "사라진 제안입니다.")
        if kind == "accept":
            need(me == o["to"], "상대방만 수락할 수 있습니다.")
            a, b = players[o["from"]], mine
            if o["kind"] == "route":
                key = (pair(o["from"], me), o["mode"])
                need(key not in routes, "이미 연결되어 있습니다.")
                cost = BUILD[o["mode"]] // 2
                need(min(a["gold"], b["gold"]) >= cost, "두 나라 중 골드가 부족한 곳이 있습니다.")
                routes.add(key)
            else:
                price, delay = MODES[o["mode"]]
                cost = price // 2
                need(min(a["gold"], b["gold"]) >= cost, "운송비가 부족합니다.")
                need(a["stock"][o["give"]] >= o["n"], "제안한 나라의 재고가 부족합니다.")
                need(b["stock"][o["get"]] >= o["m"], "내 재고가 부족합니다.")
                a["stock"][o["give"]] -= o["n"]
                b["stock"][o["get"]] -= o["m"]
                at = time.time() + delay
                shipments.append({"from": o["from"], "to": me, "good": o["give"], "qty": o["n"], "at": at})
                shipments.append({"from": me, "to": o["from"], "good": o["get"], "qty": o["m"], "at": at})
            a["gold"] -= cost
            b["gold"] -= cost
        del offers[oid]
    else:
        need(False, "알 수 없는 요청입니다.")
    return {}

def state(token):
    me = next((i for i, p in players.items() if p["token"] == token), None)
    if not me: return {"me": None}
    partners = [i for i in players if pair(me, i) in links]
    public = [{"id": i, "name": p["name"], "made": p["made"], "sets": min(p["stock"].values()),
               "gold": p["gold"], "ai": p["ai"], "region": p["region"]} for i, p in players.items()]
    mine = {k: v for k, v in players[me].items() if k != "token"}
    now = time.time()
    return {"me": me, "mine": mine, "round": game["round"], "left": max(0, int(game["until"] - time.time())),
            "players": sorted(public, key=lambda p: (-p["sets"], -p["gold"])),
            "tables": {i: players[i]["table"] for i in partners},  # 협상 상대 표만 공개
            "requests": [a for a, b in requests if b == me],
            "offers": [dict(o, id=k) for k, o in offers.items() if me in (o["from"], o["to"])],
            "routes": [[i, m] for i in partners for p, m in routes if p == pair(me, i)],
            "chats": [c for c in chats if me in (c["from"], c["to"])],
            "ships": [dict(s, left=int(s["at"] - now) + 1) for s in shipments if s["to"] == me]}

PAGE = r"""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>무역 항해</title>
<link href="https://fonts.googleapis.com/css2?family=Gowun+Dodum&display=swap" rel="stylesheet">
<style>
body{margin:0;background:#e6eef1;color:#14324a;font:16px/1.6 'Gowun Dodum',sans-serif}
header{background:#14324a;color:#fff;padding:12px 20px;border-bottom:6px solid #e0a100}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px;padding:16px}
section{background:#fff;border-top:3px solid #1f6f8b;padding:12px 16px;min-width:0}
h2{font-size:18px;margin:0 0 8px}table{width:100%;border-collapse:collapse;text-align:center}
td,th{border:1px solid #b8ccd4;padding:4px}
input,select,button{font:inherit;padding:4px 8px;margin:2px}input[type=number]{width:4.5em}
button{background:#1f6f8b;color:#fff;border:0;cursor:pointer}
#chat{height:160px;overflow:auto;border:1px solid #b8ccd4;padding:6px}
[hidden]{display:none!important}#msg{color:#c8452d;padding:0 20px;min-height:1.6em}
</style>
<header><b>무역 항해</b> <span id="top"></span></header>
<div id="msg"></div>
<div id="join" style="padding:20px"><input id="name" placeholder="우리 나라 이름" maxlength="12"><input id="seed" placeholder="지역 시드 (비우면 자동)" maxlength="30"><button onclick="join()">입장하기</button>
<p id="where"></p><button onclick="location.search='?room='+Math.random().toString(36).slice(2,8)">친구끼리 새 방 만들기</button></div>
<main id="game" hidden>
<section><h2>우리 나라</h2><div id="mine"></div>
<p>일꾼 10명 배치 (라운드당 1번)</p><div id="alloc"></div><button onclick="produce()">생산하기</button></section>
<section><h2>나라 목록</h2><div id="list"></div><div id="ships"></div></section>
<section><h2>협상</h2>상대 <select id="to" onchange="draw()"></select><div id="table"></div>
<div id="deal">
<p>내가 <select id="give"></select><input id="n" type="number" min="1" value="10">개 주고<br>
<select id="get"></select><input id="m" type="number" min="1" value="10">개 받기<br>
운송 <select id="mode"></select><button onclick="offer()">제안하기</button></p>
<button onclick="route('차')">차 통행 합의 요청 (20골드)</button><button onclick="route('철도')">철도 건설 요청 (60골드)</button>
</div><div id="offers"></div></section>
<section><h2>대화</h2><div id="chat"></div><input id="text" placeholder="협상 메시지" onkeydown="if(event.key=='Enter'&&!event.isComposing)talk()"><button onclick="talk()">보내기</button></section>
</main>
<script>
const G=["쌀","옷","기계","석유"], $=id=>document.getElementById(id);
const room=new URLSearchParams(location.search).get('room')||'public';
let token=sessionStorage.getItem('t_'+room), S=null;
const esc=s=>String(s).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
function html(id,h){const e=$(id); if(e._h!==h){e._h=h;e.innerHTML=h}}
const opts=a=>a.map(x=>`<option>${x}</option>`).join('');
$('give').innerHTML=$('get').innerHTML=opts(G);
$('alloc').innerHTML=G.map((g,i)=>`${g} <input type="number" id="a${i}" min="0" max="10" value="0"> `).join('');
async function send(d){
  const r=await (await fetch('/act',{method:'POST',body:JSON.stringify({token,room,...d})})).json();
  $('msg').textContent=r.error||''; await poll(); return r;
}
async function join(){const r=await send({type:'join',name:$('name').value,seed:$('seed').value}); if(r.token){token=r.token;sessionStorage.setItem('t_'+room,token);poll()}}
const produce=()=>send({type:'produce',alloc:Object.fromEntries(G.map((g,i)=>[g,$('a'+i).value||0]))});
const offer=()=>send({type:'offer',to:$('to').value,give:$('give').value,n:$('n').value,get:$('get').value,m:$('m').value,mode:$('mode').value});
const route=mode=>send({type:'route',to:$('to').value,mode});
function talk(){send({type:'chat',to:$('to').value,text:$('text').value});$('text').value=''}
const nm=id=>esc((S.players.find(p=>p.id===id)||{}).name||'');
function draw(){
  if(!S||!S.me)return;
  const m=S.mine;
  html('top',`${esc(m.name)} (${m.region}) | ${S.round}라운드, 다음까지 ${S.left}초 | 방: ${esc(room)}`);
  html('mine',`<table><tr><th></th>${G.map(g=>`<th>${g}</th>`).join('')}</tr><tr><th>1명당 생산</th>${G.map(g=>`<td>${m.table[g]}</td>`).join('')}</tr><tr><th>재고</th>${G.map(g=>`<td>${m.stock[g]}</td>`).join('')}</tr></table>골드 ${m.gold} / ${m.made?'이번 라운드 생산 완료':'아직 생산 전'}`);
  const others=S.players.filter(p=>p.id!==S.me);
  html('list','<table><tr><th>나라</th><th>세트</th><th>골드</th><th></th></tr>'+S.players.map(p=>`<tr><td>${esc(p.name)}<br><small>${p.region}</small></td><td>${p.sets}</td><td>${p.gold}</td><td>${p.id===S.me?'우리':S.tables[p.id]?'협상 가능':`<button onclick="send({type:'request',to:'${p.id}'})">${S.requests.includes(p.id)?'요청 수락':'협상 요청'}</button>`}</td></tr>`).join('')+'</table>');
  html('ships',S.ships.map(s=>`<div>${s.good} ${s.qty}개 도착까지 ${s.left}초</div>`).join(''));
  const sel=$('to'), old=sel.value;
  html('to',others.filter(p=>S.tables[p.id]).map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join(''));
  if([...sel.options].some(o=>o.value===old))sel.value=old;
  const to=sel.value, t=S.tables[to]; $('deal').hidden=!t;
  html('table',t?`<table><tr><th>1명당 생산</th>${G.map(g=>`<th>${g}</th>`).join('')}</tr><tr><th>우리</th>${G.map(g=>`<td>${m.table[g]}</td>`).join('')}</tr><tr><th>${nm(to)}</th>${G.map(g=>`<td>${t[g]}</td>`).join('')}</tr></table>`:'<p>나라 목록에서 협상 요청을 보내고, 상대가 수락하면 생산표가 공개됩니다.</p>');
  const md=$('mode'), was=md.value;
  html('mode',opts(['배','비행기',...S.routes.filter(r=>r[0]===to).map(r=>r[1])])); if(was)md.value=was; if(!md.value)md.value='배';
  html('offers',S.offers.map(o=>`<p>${nm(o.from)} → ${nm(o.to)}: ${o.kind==='route'?o.mode+' 연결':`${o.give} ${o.n}개를 주고 ${o.get} ${o.m}개를 받기 (${o.mode})`}<br>${o.to===S.me?`<button onclick="send({type:'accept',id:'${o.id}'})">수락</button>`:''}<button onclick="send({type:'reject',id:'${o.id}'})">${o.to===S.me?'거절':'취소'}</button></p>`).join(''));
  html('chat',S.chats.filter(c=>c.from===to||c.to===to).map(c=>`<div><b>${nm(c.from)}</b> ${esc(c.text)}</div>`).join(''));
}
async function poll(){
  if(!token)return;
  try{S=await (await fetch('/state?room='+encodeURIComponent(room)+'&token='+token)).json()}catch(e){$('msg').textContent='서버 연결이 끊겼습니다.';return}
  $('join').hidden=!!S.me; $('game').hidden=!S.me; draw();
}
$('where').textContent=room==='public'?'지금은 누구나 들어오는 공개 방입니다.':'친구 초대 링크: '+location.href;
setInterval(poll,1000); poll();
</script></html>"""

class Handler(BaseHTTPRequestHandler):
    def reply(self, body, ctype="application/json"):
        data = (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/state":
            with lock:
                q = parse_qs(url.query)
                if enter(room_code(q.get("room", [""])[0])):
                    tick()
                    result = state(q.get("token", [""])[0])
                else:
                    result = {"me": None}
            self.reply(result)
        else:
            self.reply(PAGE, "text/html")

    def do_POST(self):
        try:
            d = json.loads(self.rfile.read(min(int(self.headers["Content-Length"]), 5000)))
            with lock:
                need(enter(room_code(d.get("room", "")), d.get("type") == "join"), "방이 사라졌습니다. 다시 입장해 주세요.")
                tick()
                result = act(d)
        except ValueError as e:
            result = {"error": str(e)}
        except (KeyError, TypeError, AttributeError):
            result = {"error": "잘못된 요청입니다."}
        self.reply(result)

    def log_message(self, *args): pass

if __name__ == "__main__":
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except OSError:
        ip = "localhost"
    print(f"내 컴퓨터: http://localhost:8000\n친구(같은 와이파이): http://{ip}:8000")
    import os
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 8000))), Handler).serve_forever()
