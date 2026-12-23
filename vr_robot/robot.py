"""VR-robot: ændrer Benjamins daglige VR-tidsgrænse i Metas Familiecenter.

Henter ordrer fra familieappen (vr-api.php) hvert 20. sekund og udfører dem i en rigtig
browser med et vedvarende login. Kl. 00.05 sætter den grænsen tilbage til aftalen.
Login sker kun ved, at Kim selv logger ind i browservinduet under "VR-robot" i Home Assistant.
"""
import asyncio
import datetime as dt
import html
import json
import os
import time
import traceback
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web
from playwright.async_api import async_playwright, TimeoutError as PwTimeout

TZ = ZoneInfo("Europe/Copenhagen")
OPT = json.load(open("/data/options.json"))
APP = OPT["app_url"]
KEY = OPT.get("robot_key", "")
KONTO = str(OPT.get("meta_konto_id", "")).strip()
# Pythons ugedage: 0 = mandag
NOEGLER = ["mandag", "tirsdag", "onsdag", "torsdag", "fredag", "loerdag", "soendag"]
DAGNAVN = ["Mandag", "Tirsdag", "Onsdag", "Torsdag", "Fredag", "Lørdag", "Søndag"]
AFTALE = [int(OPT[k]) for k in NOEGLER]
TC = f"https://familycenter.meta.com/accounts/{KONTO}/time_controls/?account_type=VR"
DL = f"https://familycenter.meta.com/accounts/{KONTO}/screentime_daily_limits/?account_type=VR"
STATE = "/data/state.json"
ST = f"https://familycenter.meta.com/accounts_v2/{KONTO}/screentime/?account_type=VR"
MS = "https://account.microsoft.com/family/"
TILLADT = ("familycenter.meta.com", "account.microsoft.com", "family.microsoft.com")


class LoginMangler(Exception):
    pass


def time_now():
    return int(time.time())


def nu():
    return dt.datetime.now(TZ)


def load_state():
    try:
        s = json.load(open(STATE))
    except Exception:
        s = {}
    if s.get("dato") != nu().date().isoformat():
        s = {"dato": nu().date().isoformat(), "ekstra": 0, "rest": False, "nulstillet": s.get("nulstillet", "")}
    return s


def save_state(s):
    json.dump(s, open(STATE, "w"))


def etiket(minutter: int) -> str:
    """Minutter → teksten i Metas liste, fx 90 → '1 time 30 minutter'."""
    m = max(15, min(int(round(minutter / 15) * 15), 23 * 60 + 45))
    t, r = divmod(m, 60)
    dele = []
    if t:
        dele.append("1 time" if t == 1 else f"{t} timer")
    if r:
        dele.append(f"{r} minutter")
    return " ".join(dele)


def minutter_af(t: str) -> int:
    """'5 t. 14 min.' → 314, '1 t.' → 60, '11 min.' → 11"""
    import re
    m = re.search(r"(\d+)\s*t\b", t); n = re.search(r"(\d+)\s*min", t)
    return (int(m.group(1)) * 60 if m else 0) + (int(n.group(1)) if n else 0)


class Robot:
    def __init__(self):
        self.ctx = None
        self.page = None
        self.laas = asyncio.Lock()
        self.status = "starter"
        self.tekst = ""
        self.log = []
        self.forbrug = {}       # {dato: {enhed: minutter}} – sendes til familieappen
        self.forbrug_t = 0
        self.login_til = 0     # mens nogen logger ind, rører baggrundsopgaverne ikke browseren

    def noter(self, t):
        self.log.append(f"{nu():%d/%m %H.%M.%S} {t}")
        self.log = self.log[-60:]
        print(t, flush=True)

    async def start(self):
        pw = await async_playwright().start()
        self.ctx = await pw.chromium.launch_persistent_context(
            "/data/profil", headless=False, locale="da-DK", timezone_id="Europe/Copenhagen",
            viewport={"width": 1240, "height": 860}, args=["--no-sandbox", "--disable-dev-shm-usage"])
        self.page = self.ctx.pages[0] if self.ctx.pages else await self.ctx.new_page()
        self.page.set_default_timeout(20000)
        self.ctx.on("page", self.ny_fane)

    def ny_fane(self, side):
        """Åbner en side et nyt vindue (fx Microsofts "Log på"), følger robotten med, så det kan ses og bruges."""
        side.set_default_timeout(20000)
        gammel = self.page
        self.page = side
        async def luk():
            try:
                await gammel.close()
            except Exception:
                pass
        asyncio.get_event_loop().create_task(luk())

    # ---------- hjælpere på Metas side ----------
    async def cookies_og_konto(self):
        p = self.page
        for _ in range(3):
            knap = p.get_by_text("Afvis valgfrie cookies", exact=True)
            if await knap.count() and await knap.first.is_visible():
                await knap.first.click()
                await p.wait_for_timeout(1500)
            fortsaet = p.get_by_text("Fortsæt som", exact=False)
            if "auth.meta.com" in p.url and await fortsaet.count() and await fortsaet.first.is_visible():
                await fortsaet.first.click()
                await p.wait_for_timeout(4000)
                continue
            break

    async def til_tidsstyring(self):
        p = self.page
        await p.goto(TC, wait_until="domcontentloaded")
        await p.wait_for_timeout(2500)
        await self.cookies_og_konto()
        if "/time_controls/" not in p.url:
            await p.goto(TC, wait_until="domcontentloaded")
            await p.wait_for_timeout(2500)
        if "/time_controls/" not in p.url or not await p.get_by_text("Daglig tidsgrænse for brug af VR").count():
            raise LoginMangler("Robotten er ikke logget ind på Meta.")

    async def vr_kontakt(self):
        k = self.page.locator('input[role="switch"]').first
        await k.wait_for(state="attached")
        return k

    async def saet_kontakt(self, til: bool):
        await self.til_tidsstyring()
        k = await self.vr_kontakt()
        if await k.is_checked() == til:
            return
        await k.click(force=True)
        for _ in range(20):
            await self.page.wait_for_timeout(500)
            if await k.is_checked() == til:
                break
        # tjek, at Meta har gemt det
        await self.til_tidsstyring()
        if await (await self.vr_kontakt()).is_checked() != til:
            raise RuntimeError("Meta gemte ikke ændringen af kontakten.")

    async def saet_graenser(self, minutter: list):
        p = self.page
        await self.til_tidsstyring()
        await p.goto(DL, wait_until="domcontentloaded")
        dlg = p.get_by_role("dialog")
        await dlg.wait_for()
        await p.wait_for_timeout(1000)
        tilpas = dlg.get_by_text("Tilpas dage", exact=True)
        radio = dlg.locator('input[type="radio"]').nth(1)
        if not await radio.is_checked():
            await tilpas.click()
            await p.wait_for_timeout(800)
        aendret = False
        for i, navn in enumerate(DAGNAVN):
            oensket = etiket(minutter[i])
            cb = dlg.get_by_role("combobox").filter(has_text=navn).first
            linjer = [x.strip() for x in (await cb.inner_text()).split("\n") if x.strip()]
            if len(linjer) > 1 and linjer[1] == oensket:
                continue
            await cb.scroll_into_view_if_needed()
            await cb.click()
            await p.wait_for_timeout(600)
            valg = p.get_by_role("option", name=oensket, exact=True).locator("visible=true").first
            await valg.scroll_into_view_if_needed()
            await valg.click()
            await p.wait_for_timeout(400)
            linjer = [x.strip() for x in (await cb.inner_text()).split("\n") if x.strip()]
            if len(linjer) < 2 or linjer[1] != oensket:
                raise RuntimeError(f"Kunne ikke vælge {oensket} for {navn}.")
            aendret = True
        if aendret:
            await dlg.get_by_role("button", name="Indstil").click()
            await p.wait_for_url("**/time_controls/**", timeout=30000)
            await p.wait_for_timeout(1500)
        else:
            await p.goto(TC, wait_until="domcontentloaded")

    # ---------- ordrer ----------
    async def udfoer(self, ordre: dict):
        s = load_state()
        dag = nu().weekday()
        if ordre["type"] == "ekstra":
            s["ekstra"] += int(ordre["min"])
            graenser = list(AFTALE)
            graenser[dag] = AFTALE[dag] + s["ekstra"]
            await self.saet_graenser(graenser)
            if not s["rest"]:
                await self.saet_kontakt(True)
        elif ordre["type"] == "rest":
            await self.saet_kontakt(False)
            s["rest"] = True
        elif ordre["type"] == "nulstil":
            await self.nulstil()
            s = load_state()
        save_state(s)

    async def nulstil(self):
        await self.saet_graenser(list(AFTALE))
        await self.saet_kontakt(True)
        s = load_state()
        s.update({"ekstra": 0, "rest": False, "nulstillet": nu().date().isoformat()})
        save_state(s)
        self.noter("Grænsen er sat tilbage til aftalen.")

    async def koer_sikkert(self, fn, *a):
        while time_now() < self.login_til:
            await asyncio.sleep(10)
        async with self.laas:
            try:
                await fn(*a)
                self.status, self.tekst = "ok", ""
                return True, ""
            except LoginMangler as e:
                self.status, self.tekst = "login", str(e)
                self.noter(str(e))
                return False, "Robotten skal logges ind på Meta igen (Home Assistant → VR-robot)."
            except (PwTimeout, Exception) as e:
                self.status, self.tekst = "fejl", f"{type(e).__name__}: {e}"[:180]
                self.noter("Fejl: " + traceback.format_exc()[-600:])
                return False, "Metas side svarede ikke som ventet. Brug VR-knappen til Familiecenter."

    # ---------- forbrug ----------
    async def vr_forbrug(self):
        """Læser Metas søjlediagram (de seneste 7 dage, sidste søjle = i dag)."""
        p = self.page
        await p.goto(ST, wait_until="domcontentloaded")
        await p.wait_for_timeout(5000)
        await self.cookies_og_konto()
        if "/screentime/" not in p.url:
            raise LoginMangler("Robotten er ikke logget ind på Meta.")
        labels = await p.evaluate("""() => [...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label'))
            .filter(x => /^(Man|Tir|Ons|Tor|Fre|Lør|Søn)\\.,/.test(x))""")
        if len(labels) < 7:
            raise RuntimeError(f"Fandt kun {len(labels)} dage i Metas diagram.")
        labels = labels[-7:]
        i_dag = nu().date()
        if not labels[-1].startswith(["Man", "Tir", "Ons", "Tor", "Fre", "Lør", "Søn"][i_dag.weekday()]):
            raise RuntimeError("Metas sidste søjle er ikke i dag: " + labels[-1])
        for i, l in enumerate(labels):
            d = (i_dag - dt.timedelta(days=6 - i)).isoformat()
            self.forbrug.setdefault(d, {})["VR"] = minutter_af(l.split(",", 1)[1])

    async def ms_forbrug(self):
        """Microsoft Family: skærmtid pr. computer (bygges færdig, når robotten er logget ind hos Microsoft)."""
        return

    async def hent_forbrug(self):
        await self.vr_forbrug()
        try:
            await self.ms_forbrug()
        except Exception as e:
            self.noter(f"Microsoft Family: {e}")
        self.forbrug_t = time_now()

    async def maal(self):
        """Hvert 15. minut (kl. 6–24): læs forbrug."""
        while True:
            if 6 <= nu().hour:
                await self.koer_sikkert(self.hent_forbrug)
            await asyncio.sleep(900)

    # ---------- løkker ----------
    async def poll(self):
        resultat = None
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as http:
            while True:
                try:
                    s = load_state()
                    body = {"status": self.status, "tekst": self.tekst, "i_dag": {"ekstra": s["ekstra"], "rest": s["rest"]}}
                    if resultat:
                        body["resultat"] = resultat
                    if self.forbrug:
                        body["forbrug"] = self.forbrug
                    async with http.post(APP, json=body, headers={"X-Robot-Key": KEY}) as r:
                        svar = await r.json(content_type=None)
                        if r.status == 403:
                            self.status, self.tekst = "fejl", "Forkert robot-nøgle"
                    resultat = None
                    if r.status == 200 and body.get("forbrug") is self.forbrug:
                        self.forbrug = {}
                    ordre = (svar or {}).get("ordre")
                    if ordre:
                        self.noter(f"Ordre: {ordre}")
                        ok, fejl = await self.koer_sikkert(self.udfoer, ordre)
                        resultat = {"id": ordre["id"], "ok": ok, "fejl": fejl}
                        continue
                except Exception as e:
                    self.noter(f"Kunne ikke nå familieappen: {e}")
                await asyncio.sleep(20)

    async def nat(self):
        while True:
            t = nu()
            s = load_state()
            if (t.hour, t.minute) >= (0, 5) and s.get("nulstillet") != t.date().isoformat():
                ok, _ = await self.koer_sikkert(self.nulstil)
                if not ok:
                    await asyncio.sleep(600)
                    continue
            await asyncio.sleep(60)

    async def tjek(self):
        """Ved start og hver 6. time: er vi stadig logget ind?"""
        while True:
            await self.koer_sikkert(self.til_tidsstyring)
            await asyncio.sleep(6 * 3600)


robot = Robot()


# ---------- side i Home Assistant (ingress) ----------
def side(req, indhold):
    base = req.headers.get("X-Ingress-Path", "")
    return web.Response(content_type="text/html", text=f"""<!doctype html><html lang="da"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>VR-robot</title>
<style>body{{font-family:system-ui;margin:20px;max-width:760px}}a.k,button{{display:inline-block;padding:10px 14px;margin:4px 6px 4px 0;border-radius:10px;border:1px solid #2f6fdf;background:#2f6fdf;color:#fff;text-decoration:none;font-size:15px;cursor:pointer}}
.s{{background:#fff;color:#2f6fdf}}pre{{background:#f3f4f6;padding:10px;font-size:12px;white-space:pre-wrap}}</style></head><body>
<h1>🥽 VR-robot</h1>{indhold}
<p><a class="k" href="{base}/login">Log ind på Meta</a> <a class="k" href="{base}/login?mal=ms">Log ind på Microsoft Family</a> <a class="k s" href="{base}/">Opdater</a>
<form method="post" action="{base}/nulstil" style="display:inline"><button class="s">Sæt tilbage til aftalen nu</button></form></p>
</body></html>""")


async def h_forside(req):
    s = load_state()
    mangler = [n for n, v in (("robot_key", KEY), ("meta_konto_id", KONTO)) if not v]
    farve = {"ok": "🟢 Klar", "login": "⚠️ Skal logges ind på Meta", "fejl": "⚠️ Fejl", "starter": "⏳ Starter"}.get(robot.status, robot.status)
    aftale = ", ".join(f"{DAGNAVN[i][:3]} {etiket(m)}" for i, m in enumerate(AFTALE))
    x = f"<p><b>Status:</b> {farve} {html.escape(robot.tekst)}</p>"
    if mangler:
        x += f"<p>⚠️ Udfyld under Konfiguration: <b>{', '.join(mangler)}</b>, og genstart.</p>"
    x += f"<p><b>Aftalen:</b> {html.escape(aftale)}<br><b>I dag:</b> {s['ekstra']} min ekstra{' · fri resten af dagen' if s['rest'] else ''}</p>"
    x += "<details><summary>Log</summary><pre>" + html.escape("\n".join(reversed(robot.log))) + "</pre></details>"
    return side(req, x)


async def h_login(req):
    base = req.headers.get("X-Ingress-Path", "")
    mal = MS if req.query.get("mal") == "ms" else TC
    robot.login_til = time_now() + 900
    async def aaben():
        try:
            async with robot.laas:
                await robot.page.goto(mal, wait_until="domcontentloaded")
        except Exception:
            pass
    asyncio.create_task(aaben())
    hvor = "Microsoft Family" if mal == MS else "Meta"
    return side(req, f"""<p>Log ind på {hvor} i billedet herunder (din egen konto). <b>Tryk</b> på billedet for at trykke på siden.
Skriv tekst i feltet og tryk <b>Send</b> – den bliver skrevet dér, hvor markøren står på Metas side. Når du ser <b>Tidsstyring</b>, er du færdig: tryk <b>Opdater</b>.
Det, du skriver, bliver kun sendt videre til Metas side; robotten gemmer det ikke.</p>
<div style="display:flex;gap:6px;flex-wrap:wrap;margin:8px 0">
<input id="t" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="Tekst til feltet" style="flex:1;min-width:180px;padding:10px;font-size:16px;border-radius:10px;border:1px solid #999">
<button onclick="tast()">Send</button><button class="s" onclick="tryk('Enter')">Enter</button>
<button class="s" onclick="tryk('Tab')">Tab</button><button class="s" onclick="tryk('Backspace')">⌫</button>
<label style="align-self:center"><input type="checkbox" id="skjul"> Skjul (adgangskode)</label></div>
<img id="s" style="width:100%;border:1px solid #ccc;border-radius:10px;cursor:pointer" alt="Metas side">
<script>
const B="{base}";
document.getElementById('skjul').onchange=e=>document.getElementById('t').type=e.target.checked?'password':'text';
async function post(u,d){{await fetch(B+u,{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(d)}});setTimeout(hent,400);}}
async function tast(){{const f=document.getElementById('t');await post('/tast',{{tekst:f.value}});f.value='';}}
function tryk(k){{post('/tast',{{tast:k}});}}
document.getElementById('s').onclick=e=>{{const r=e.target.getBoundingClientRect();post('/klik',{{x:(e.clientX-r.left)/r.width,y:(e.clientY-r.top)/r.height}});}};
function hent(){{document.getElementById('s').src=B+'/skaerm.jpg?'+Date.now();}}
hent();setInterval(hent,1500);
</script>""")


async def h_skaerm(req):
    try:
        b = await robot.page.screenshot(type="jpeg", quality=60)
    except Exception:
        b = b""
    return web.Response(body=b, content_type="image/jpeg", headers={"Cache-Control": "no-store"})


async def h_klik(req):
    robot.login_til = max(robot.login_til, time_now() + 600)
    d = await req.json()
    vp = robot.page.viewport_size or {"width": 1240, "height": 860}
    await robot.page.mouse.click(float(d["x"]) * vp["width"], float(d["y"]) * vp["height"])
    return web.Response(text="ok")


async def h_tast(req):
    robot.login_til = max(robot.login_til, time_now() + 600)
    d = await req.json()
    # står markøren ikke i et felt, så brug det første synlige tekstfelt på siden
    try:
        await robot.page.evaluate("""() => { const a = document.activeElement;
          if (a && /^(INPUT|TEXTAREA)$/.test(a.tagName)) return;
          const f = [...document.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=submit]),textarea')]
            .find(e => e.offsetParent !== null && !e.disabled); if (f) f.focus(); }""")
    except Exception:
        pass
    if d.get("tast") in ("Enter", "Tab", "Backspace"):
        await robot.page.keyboard.press(d["tast"])
    elif d.get("tekst"):
        await robot.page.keyboard.type(str(d["tekst"])[:200], delay=30)
    return web.Response(text="ok")


async def h_tekst(req):
    """Til opsætning: åbn en side hos Meta/Microsoft og returnér dens tekst (kun de tilladte værter)."""
    from urllib.parse import urlparse
    url = req.query.get("url", "")
    if urlparse(url).hostname not in TILLADT:
        raise web.HTTPForbidden(text="Ikke tilladt")
    async with robot.laas:
        await robot.page.goto(url, wait_until="domcontentloaded")
        await robot.page.wait_for_timeout(int(req.query.get("vent", "5000")))
        t = await robot.page.evaluate("() => document.body.innerText")
        links = await robot.page.evaluate("() => [...document.querySelectorAll('a[href]')].map(a => a.href).filter(h => h.includes('family')).slice(0, 80)")
        aria = await robot.page.evaluate("""() => [...document.querySelectorAll('[aria-label],svg title,[role=img],[data-tooltip],rect,path[aria-label]')]
            .map(e => (e.tagName + '|' + (e.getAttribute('aria-label') || e.textContent || '') + '|' + (e.getAttribute('height') || '')).slice(0, 160))
            .filter(x => x.split('|')[1].trim()).slice(0, 300)""")
    return web.json_response({"url": robot.page.url, "tekst": t[:20000], "links": links, "aria": aria})


async def h_nulstil(req):
    asyncio.create_task(robot.koer_sikkert(robot.nulstil))
    raise web.HTTPFound((req.headers.get("X-Ingress-Path", "") or "") + "/")


async def main():
    await robot.start()
    app = web.Application()
    app.router.add_get("/", h_forside)
    app.router.add_get("/login", h_login)
    app.router.add_post("/nulstil", h_nulstil)
    app.router.add_get("/skaerm.jpg", h_skaerm)
    app.router.add_post("/klik", h_klik)
    app.router.add_post("/tast", h_tast)
    app.router.add_get("/tekst", h_tekst)
    run = web.AppRunner(app)
    await run.setup()
    await web.TCPSite(run, "0.0.0.0", 8099).start()
    robot.noter("VR-robotten er startet.")
    if KEY and KONTO:
        await asyncio.gather(robot.poll(), robot.nat(), robot.tjek(), robot.maal())
    else:
        robot.status, robot.tekst = "fejl", "Mangler robot_key eller meta_konto_id."
        await asyncio.Event().wait()


asyncio.run(main())
