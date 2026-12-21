"""
Monitor de preventa: Omar Courtz en Venezuela (gira "Por Si Mañana No Estoy" 2027).

Corre en bucle durante MAX_MINUTES y avisa por Telegram (y, si se configura, ntfy)
SOLO cuando aparece algo nuevo y relevante. Hecho para GitHub Actions; también corre en la PC.

Uso:
  python monitor.py               vigilancia normal (bucle)
  python monitor.py --once        una sola vuelta
  python monitor.py --dry         no envía nada: imprime lo que habría mandado
  python monitor.py --test-alert  manda una alerta de prueba de "¡YA!" para probar el teléfono

Variables de entorno: TELEGRAM_TOKEN, TELEGRAM_CHAT_ID (uno o varios, separados por coma),
NTFY_TOPIC (opcional), MAX_MINUTES (opcional, 340 por omisión), STATE_FILE (opcional).
"""
import json, os, re, subprocess, sys, time, unicodedata, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

# ---------------------------------------------------------------- configuración
CARACAS = timezone(timedelta(hours=-4))          # Venezuela no tiene horario de verano
SLOW_DAY, SLOW_NIGHT = 120, 300                   # boleteras: cada 2 min de 7 am a 11:59 pm, 5 min de madrugada
FAST_DAY, FAST_NIGHT = 30, 60                     # página oficial (archivo liviano): 30 s / 60 s
MAX_MINUTES = int(os.environ.get("MAX_MINUTES", "340"))
HEARTBEAT_HOUR = 8                                # 8:00 am, hora de Caracas
FAILS_BEFORE_WARNING = 5
STATE_FILE = Path(os.environ.get("STATE_FILE") or Path(__file__).with_name("state.json"))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

ARGS = set(sys.argv[1:])
DRY = "--dry" in ARGS

ARTIST = re.compile(r"omar courtz|courtz|\bousi\b|por si manana no estoy")
PLACE = re.compile(r"caracas|venezuela|poliedro")
HOT = re.compile(r"preventa|pre-?sale|venta|comprar|entradas|tickets?\b|boletos?|precios?|"
                 r"taquilla|agotad|sold ?out|mapa|fila virtual|zonas?\b")
BLOCK_SIGNS = ("just a moment", "attention required", "access denied", "verify you are human",
               "verifying you are human", "performing security verification",
               "verificacion de seguridad en curso", "cf-browser-verification", "checking your browser")

TOUR_PAGE = "https://www.ousioficial.com/tourdates/"

# kind: "dates" = archivo de fechas de la página oficial; "json" = API pública de la boletera;
#       "render" = página que hay que abrir con navegador; "rss" = Google News.
# role: "oficial" / "ticket" (boletera: si aparece -> ¡YA!) / "info".
# every: segundos mínimos entre revisiones (para fuentes que no necesitan ir cada 2 min).
# match: "text+links" = líneas de texto y enlaces; "links" = solo enlaces (para páginas que
#        muestran la ciudad del visitante o repiten lo buscado).
SOURCES = [
    {"name": "Página oficial de la gira", "role": "oficial", "kind": "dates", "fast": True,
     "url": TOUR_PAGE},
    {"name": "Tienda VIP oficial (Ousi Pass)", "role": "ticket", "kind": "render", "pattern": PLACE,
     "match": "links", "url": "https://vip.porsimanananoestoy.com/"},
    {"name": "MakeTicket", "role": "ticket", "kind": "render", "pattern": ARTIST,
     "url": "https://maketicket.online/"},
    {"name": "Kreatickets", "role": "ticket", "kind": "render", "pattern": ARTIST,
     "url": "https://ventas.kreatickets.com/venta/eventList"},
    {"name": "MDTicket", "role": "ticket", "kind": "render", "pattern": ARTIST,
     "url": "https://mdticket.com/tienda/"},
    {"name": "Ticketplate", "role": "ticket", "kind": "json", "pattern": ARTIST,
     "url": "https://get.ticketplate.com/website-api/events/list/?limit=100",
     "extra": ["https://get.ticketplate.com/clients-api/events/featured/?country_code=VE"],
     "event_url": "https://ticketplate.com/{slug}"},
    {"name": "MiTickera", "role": "ticket", "kind": "json", "pattern": ARTIST, "method": "POST",
     "url": "https://portal.mitickera.com/shows/web-search",
     "event_url": "https://portal.mitickera.com/shop/{_id}"},
    {"name": "Bandsintown", "role": "info", "kind": "render", "pattern": PLACE, "match": "links", "every": 600,
     "url": "https://www.bandsintown.com/es/a/15578176-omar-courtz"},
    {"name": "Google News", "role": "info", "kind": "rss", "every": 600, "urls": [
        "https://news.google.com/rss/search?q=%22Omar+Courtz%22+(Venezuela+OR+Caracas+OR+Poliedro)+when:7d"
        "&hl=es-419&gl=VE&ceid=VE:es-419",
        "https://news.google.com/rss/search?q=%22Omar+Courtz%22+(preventa+OR+entradas+OR+boletos)+when:7d"
        "&hl=es-419&gl=VE&ceid=VE:es-419"]},
]


# ---------------------------------------------------------------- utilidades
def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def now_ccs():
    return datetime.now(CARACAS)


def log(msg):
    print(f"{now_ccs():%d-%m %H:%M:%S} {msg}", flush=True)


def http_get(url, method="GET", timeout=30):
    req = urllib.request.Request(url, method=method, data=b"" if method == "POST" else None,
                                 headers={"User-Agent": UA, "Accept-Language": "es-VE,es;q=0.9",
                                          "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def http_bytes(url, referer=None, timeout=30):
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
        return r.read(), r.headers.get_content_type()


def clean_href(h):
    """Quita el ancla y los parámetros de seguimiento para que un mismo evento no cuente como nuevo."""
    h = (h or "").split("#")[0]
    h = re.sub(r"([?&])(utm_\w+|came_from|fbclid|gclid)=[^&]*", r"\1", h)
    return re.sub(r"[?&]+$", "", re.sub(r"&&+", "&", h.replace("?&", "?")))


def send(text, urgent=False, link=None):
    """Telegram (uno o varios chats) + ntfy opcional. Devuelve True si salió por algún canal."""
    if DRY:
        print("\n[DRY] " + ("URGENTE " if urgent else "") + text.replace("\n", "\n      ") + "\n", flush=True)
        return True
    ok = False
    token = os.environ.get("TELEGRAM_TOKEN")
    for chat in filter(None, (c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(","))):
        if not token:
            break
        data = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000],
                                       "disable_web_page_preview": "false"}).encode()
        for _ in range(3):
            try:
                urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=20)
                ok = True
                break
            except Exception as e:
                print("Error Telegram:", e)
                time.sleep(3)
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        headers = {"Priority": "5" if urgent else "3",
                   "Title": "OMAR COURTZ - YA" if urgent else "Omar Courtz",
                   "Tags": "rotating_light" if urgent else "bell"}
        if link:
            headers["Click"] = link          # tocar la notificación abre el enlace de compra
            headers["Actions"] = f"view, Abrir, {link}"
        try:
            urllib.request.urlopen(urllib.request.Request(
                f"https://ntfy.sh/{topic}", data=text[:3500].encode(), headers=headers), timeout=20)
            ok = True
        except Exception as e:
            print("Error ntfy:", e)
    if not ok:
        print("[aviso no enviado]\n" + text)
    return ok


def send_go(text, link):
    """La alerta de ¡YA!: 3 veces seguidas para que suene fuerte."""
    for _ in range(3):
        send(text, urgent=True, link=link)
        time.sleep(0 if DRY else 2)


def _multipart(fields, file_field, filename, data, ctype):
    b = f"----monitor{int(time.time() * 1000)}"
    out = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
    out.append(f'--{b}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
               f'Content-Type: {ctype}\r\n\r\n'.encode() + data + b"\r\n")
    out.append(f"--{b}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={b}"


def send_photos(images, caption, referer=None, link=None):
    """Manda las imágenes (afiche, mapa, precios) a Telegram; la primera lleva el texto. Máximo 6."""
    images = list(dict.fromkeys(images))[:6]
    if not images:
        return
    if DRY:
        print("\n[DRY] IMÁGENES · " + caption.splitlines()[0] + "\n      " + "\n      ".join(images) + "\n", flush=True)
        return
    token = os.environ.get("TELEGRAM_TOKEN")
    chats = [c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(",") if c.strip()]
    for i, url in enumerate(images):
        try:
            data, ctype = http_bytes(url, referer)
        except Exception as e:
            print("No se pudo bajar la imagen", url, e)
            continue
        if len(data) > 9_500_000 or not ctype.startswith("image/"):
            continue
        name = "imagen." + ctype.split("/")[-1].replace("jpeg", "jpg")
        for chat in chats if token else []:
            for method, field in (("sendPhoto", "photo"), ("sendDocument", "document")):
                body, ct = _multipart({"chat_id": chat, "caption": caption[:1000] if i == 0 else ""},
                                      field, name, data, ctype)
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"https://api.telegram.org/bot{token}/{method}", data=body,
                        headers={"Content-Type": ct}), timeout=60)
                    break
                except Exception as e:
                    print(f"Error Telegram {method}:", e)
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        headers = {"Title": "Omar Courtz", "Tags": "frame_with_picture", "Attach": images[0]}
        if link:
            headers["Click"] = link
        try:
            urllib.request.urlopen(urllib.request.Request(
                f"https://ntfy.sh/{topic}", data=caption[:3000].encode(), headers=headers), timeout=20)
        except Exception as e:
            print("Error ntfy:", e)


# ---------------------------------------------------------------- lectores
def parse_dates_js(js):
    """Convierte dates.js (arreglos de objetos JS) en {region: [dict, ...]}."""
    out = {}
    for name, body in re.findall(r"const\s+(tourDates\w+)\s*=\s*\[(.*?)\];", js, re.S):
        out[name.replace("tourDates", "").lower()] = [
            dict(re.findall(r'"?(\w+)"?\s*:\s*"([^"]*)"', obj)) for obj in re.findall(r"\{(.*?)\}", body, re.S)]
    return out


def fetch_dates():
    """Lee la página de la gira para saber qué archivo de fechas usa hoy y lo descarga sin caché."""
    _, html = http_get(TOUR_PAGE)
    m = re.search(r'src="(js/[\w\-]*dates[\w\-]*\.js)(\?v=[^"]*)?"', html)
    path = m.group(1) if m else "js/dates.js"
    _, js = http_get(f"{TOUR_PAGE}{path}?v={int(time.time())}")
    return html, js


def page_images(html, base):
    """Imágenes de contenido de un HTML (afiches, banners), sin íconos, cursores ni logos."""
    srcs = re.findall(r'<img[^>]+src="([^"]+)"', html) + \
        re.findall(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', html)
    out = {clean_href(urllib.parse.urljoin(base, s)) for s in srcs if not s.startswith("data:")}
    return sorted(u for u in out if not re.search(r"\.(svg|gif|ico)(\?|$)|icon|cursor|logo|favicon", u, re.I))


def fetch_event_page(context, url):
    """Abre una página de evento con imágenes, baja hasta el final (para que carguen) y devuelve texto e imágenes."""
    page = context.new_page()
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
        try:
            page.wait_for_load_state("networkidle", timeout=12000)
        except Exception:
            pass
        for _ in range(4):
            page.mouse.wheel(0, 2500)
            page.wait_for_timeout(600)
        page.wait_for_timeout(1500)
        text = page.inner_text("body")
        imgs = page.evaluate("""() => {
            const big = [...document.images].filter(i => i.naturalWidth >= 300 && i.naturalHeight >= 200)
                                            .map(i => i.currentSrc || i.src);
            const og = [...document.querySelectorAll('meta[property="og:image"]')].map(m => m.content);
            return [...big, ...og].filter(u => u && u.startsWith('http'));
        }""")
        return (resp.status if resp else 0), text, sorted({clean_href(u) for u in imgs})
    finally:
        page.close()


def fetch_render(context, url):
    page = context.new_page()
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
        try:
            page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        page.wait_for_timeout(1500)
        text = page.inner_text("body")
        links = page.eval_on_selector_all("a", "els => els.map(a => [a.innerText, a.href])")
        return (resp.status if resp else 0), text, links
    finally:
        page.close()


def json_events(src):
    """Lee la API pública y devuelve un enlace por evento, con su nombre y todos sus datos."""
    links, urls, pages = [], [src["url"]] + src.get("extra", []), 0
    while urls and pages < 8:
        url = urls.pop(0)
        pages += 1
        _, body = http_get(url, method=src.get("method", "GET"))
        data = json.loads(body)
        if isinstance(data, dict):
            if data.get("next"):
                urls.insert(0, data["next"])
            detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
            data = data.get("results") or detail.get("datos") or data.get("data") or []
        for ev in data if isinstance(data, list) else []:
            blob = json.dumps(ev, ensure_ascii=False)
            name = ev.get("name") or ev.get("title") or ev.get("_key") or ""
            if not isinstance(name, str):
                name = json.dumps(name, ensure_ascii=False)
            try:
                href = src["event_url"].format(**{k: v for k, v in ev.items() if isinstance(v, str)})
            except Exception:
                href = src["url"]
            when = ev.get("datetime") or ev.get("date_ini") or ""
            links.append((f"{name} {when} {ev.get('city_name') or ''} ||| {blob}", href))
    if not links:
        raise RuntimeError("la API no devolvió eventos")
    return links


def fetch_rss(src):
    items = []
    for i, u in enumerate(src["urls"]):
        if i:
            time.sleep(3)          # Google responde 429 si las consultas van pegadas
        _, body = http_get(u)
        items += ET.fromstring(body.encode()).findall(".//item")
    return items


# ---------------------------------------------------------------- lógica de cada fuente
def st_for(state, name):
    return state["sources"].setdefault(name, {"seen": [], "fails": 0, "warned": False, "baseline": False})


def mark_ok(src, st):
    if st.get("warned"):
        send(f"✅ {src['name']} volvió a cargar. La vigilancia sigue normal.")
    st["fails"], st["warned"] = 0, False


def mark_fail(src, st, why, first_cycle):
    st["fails"] = st.get("fails", 0) + 1
    log(f"{src['name']}: NO CARGÓ ({why})")
    if st["fails"] >= FAILS_BEFORE_WARNING and not st.get("warned") and not first_cycle:
        send(f"⚠️ {src['name']} lleva {st['fails']} revisiones seguidas sin cargar o bloqueando "
             f"al monitor ({why}). Mientras tanto, revísala a mano: {src['url']}")
        st["warned"] = True


def track(state, url, source):
    """Empieza a seguir la página de un evento: desde ahí avisa de precios, mapa, fechas e imágenes."""
    tracked = state.setdefault("tracked", {})
    url = clean_href(url)
    if url and url not in tracked and len(tracked) < 12:
        tracked[url] = {"source": source, "lines": [], "imgs": [], "baseline": False, "fails": 0}
        log(f"Siguiendo la página del evento: {url}")


# Líneas de una página de evento que traen información útil, y ruido que cambia solo (cuentas regresivas, cupos).
INFO = re.compile(r"\$|usd|\bbs\.?\b|bolivares|precio|zona|vip|general|platino|gold|diamante|preferencial|tribuna|"
                  r"pista|grada|preventa|pre-?sale|venta|fecha|hora|puertas|apertura|mapa|recinto|poliedro|"
                  r"localidad|cuota|cashea|maximo|limite|por persona|menores|edad|febrero|\bfeb\b|2027|agotad|sold out")
NOISE = re.compile(r"quedan|restan|faltan|disponibles?\b|cuenta regresiva|^[\d\s:.]+$|"
                   r"\b\d+\s*(d|h|m|s|dias?|horas?|min(utos)?|seg(undos)?)\s*[:\d]")


def page_lines(text):
    """{clave: texto para mostrar} de cada línea de la página, con la línea anterior como etiqueta cuando es corta
    (así «ROYALTY» + «REF165» llega como «ROYALTY → REF165»). Sin cuentas regresivas ni cupos."""
    found, prev = {}, ""
    for raw in (l.strip() for l in text.splitlines()):
        n = norm(raw)
        if len(n) < 2 or NOISE.search(n):
            continue
        shown = f"{prev} → {raw}" if prev and len(prev) <= 70 and len(raw) <= 60 else raw
        found.setdefault(f"{norm(prev)[:70]} | {n[:300]}", shown[:300])
        prev = raw
    return found


def check_tracked_page(url, tr, text, imgs, state=None):
    found = page_lines(text)
    new_keys = [k for k in found if k not in set(tr["lines"])]
    old_parts = {k.split(" | ", 1)[1] for k in tr["lines"]}
    # solo las líneas que de verdad son nuevas (no las que cambiaron de vecina, p. ej. «REF170 → BOHEMIAN»)
    new_lines = [k for k in new_keys if k.split(" | ", 1)[1] not in old_parts] or new_keys
    new_imgs = [u for u in imgs if u not in set(tr["imgs"])]
    tr["lines"] = sorted(set(tr["lines"]) | set(found))[-500:]
    tr["imgs"] = sorted(set(tr["imgs"]) | set(imgs))[-100:]
    src = tr["source"]
    log(f"Evento {url}: {len(found)} líneas útiles, {len(imgs)} imágenes, "
        f"{len(new_lines)} líneas y {len(new_imgs)} imágenes nuevas")
    if not tr["baseline"]:
        tr["baseline"] = True
        # el resumen se lee como la página: cada línea sola, sin los párrafos largos
        plain = list(dict.fromkeys(l.strip() for l in text.splitlines()
                                   if 1 < len(l.strip()) <= 200 and not NOISE.search(norm(l))))
        send(f"📋 Información del evento ({src}):\n👉 {url}\n\n"
             + ("\n".join(plain[:45]) or "Todavía no muestra precios ni detalles.")
             + "\n\nTe aviso apenas cambie algo (precios, zonas, mapa, fechas).", link=url)
        send_photos(imgs, f"📋 Imágenes del evento ({src}): afiche, mapa o precios.\n👉 {url}", referer=url, link=url)
        return
    if new_lines:
        send(f"🆕 Nueva información del evento ({src}):\n👉 {url}\n\n"
             + "\n".join("• " + found[k] for k in new_lines[:25]), link=url)
    if new_imgs:
        send_photos(new_imgs, f"🆕 Imagen nueva del evento ({src}): puede ser el mapa, los precios o el afiche.\n👉 {url}",
                    referer=url, link=url)


def check_tracked(context, state):
    for url, tr in list(state.get("tracked", {}).items()):
        try:
            status, text, imgs = fetch_event_page(context, url)
            if status >= 400 or any(b in norm(text[:3000]) for b in BLOCK_SIGNS):
                raise RuntimeError(f"bloqueo o error HTTP {status}")
            check_tracked_page(url, tr, text, imgs, state)
            if tr.get("warned"):
                send(f"✅ La página del evento volvió a cargar: {url}")
            tr["fails"], tr["warned"] = 0, False
        except Exception as e:
            tr["fails"] = tr.get("fails", 0) + 1
            log(f"Evento {url}: NO CARGÓ ({str(e)[:100]})")
            if tr["fails"] >= FAILS_BEFORE_WARNING and not tr.get("warned"):
                send(f"⚠️ No puedo leer la página del evento (¿fila virtual o bloqueo?). Revísala a mano:\n👉 {url}",
                     link=url)
                tr["warned"] = True


def check_dates(src, st, state):
    """Página oficial: compara el estado exacto de cada fecha (coming / presale / tickets / enlace) y sus imágenes."""
    html, js = fetch_dates()
    regions = parse_dates_js(js)
    if not any(regions.values()):
        raise ValueError("cambió el formato del archivo de fechas")
    imgs = page_images(html, src["url"])
    if "imgs" in st:
        new_imgs = [u for u in imgs if u not in set(st["imgs"])]
        if new_imgs:
            send_photos(new_imgs, "🖼️ Imagen nueva en la página oficial de la gira (puede traer fechas, precios o "
                                  f"el mapa).\n👉 {src['url']}", referer=src["url"], link=src["url"])
    st["imgs"] = sorted(set(st.get("imgs", [])) | set(imgs))[-100:]
    visible = re.sub(r"(?s)<script.*?</script>|<style.*?</style>|<!--.*?-->", "", html)
    visible = re.sub(r"<[^>]+>", "\n", visible).replace("&amp;", "&").replace("&nbsp;", " ")
    lines = page_lines(visible)
    if "text" in st:
        new_text = [v for k, v in lines.items() if k not in set(st["text"])]
        if new_text:
            send("🆕 Texto nuevo en la página oficial de la gira:\n" + "\n".join("• " + v for v in new_text[:20])
                 + f"\n👉 {src['url']}", link=src["url"])
    st["text"] = sorted(set(st.get("text", [])) | set(lines))[-300:]
    flat = {f"{r}|{d.get('date')}|{d.get('city')}": d for r, items in regions.items() for d in items}
    prev = st.get("dates", {})
    st["dates"] = flat
    for d in flat.values():
        if PLACE.search(norm(d.get("city"))) and d.get("url") and st["baseline"]:
            track(state, d["url"], "enlace de la página oficial")
    if not st["baseline"]:
        st["baseline"] = True
        log(f"{src['name']}: línea base; Caracas = "
            f"{[d for d in flat.values() if PLACE.search(norm(d.get('city')))]}")
        return
    for key, d in flat.items():
        old = prev.get(key)
        if old == d:
            continue
        region, city = key.split("|")[0], d.get("city", "")
        is_vzla = bool(PLACE.search(norm(city)))
        status, url = d.get("status", ""), d.get("url", "")
        desc = (f"{d.get('date')} · {city} · {d.get('venue', '')}\n"
                f"Estado: {status or '-'} · Etiqueta: {d.get('labelStatus', '-')}"
                + (f"\nEnlace: {url}" if url else ""))
        if is_vzla and (status in ("presale", "tickets") or url or region == "ousipass") and not st.get("fired"):
            st["fired"] = True
            kind = ("PREVENTA" if status == "presale" else "OUSI PASS (VIP)" if region == "ousipass"
                    else "VENTA")
            send_go(f"🚨🚨 ¡YA! ENTRA AHORA 🚨🚨\nLa página oficial activó {kind} para CARACAS.\n"
                    f"👉 {url or src['url']}\n\n{desc}", url or src["url"])
        elif is_vzla:
            send(f"⚠️ Cambió la fecha de Caracas en la página oficial"
                 f"{'' if st.get('fired') else ' (todavía sin enlace de compra)'}:\n{desc}\n"
                 f"Antes: {json.dumps(old, ensure_ascii=False) if old else 'no existía'}\n👉 {src['url']}",
                 urgent=True, link=src["url"])
        elif status in ("presale", "tickets") and (not old or old.get("status") != status):
            send(f"🔔 Señal de la gira: {city} pasó a {status.upper()} en la página oficial. "
                 f"Las fechas cercanas (Caracas es el 19-feb) suelen abrir poco después.\n{desc}",
                 link=url or src["url"])
    new_vzla = any(PLACE.search(norm(k)) for k in set(flat) - set(prev))
    for key in set(prev) - set(flat):
        if PLACE.search(norm(key)) and not new_vzla:     # si solo cambió de día, ya se avisó arriba
            send(f"⚠️ La fecha de Caracas DESAPARECIÓ de la página oficial ({key}). Puede ser un cambio de "
                 f"fecha o de recinto: revisa {src['url']}", urgent=True, link=src["url"])


def relevant(text, links, src):
    rx = src["pattern"]
    lines = set()
    if src.get("match", "text+links") == "text+links":
        lines = {norm(l)[:200] for l in text.splitlines() if l.strip() and rx.search(norm(l))}
    hits = {}
    for t, h in links:
        if h and (rx.search(norm(h)) or rx.search(norm(t))):
            hits[clean_href(h)] = norm(t.split("|||")[0])[:120]
    return lines, hits


def check_page(src, st, text, links, state=None):
    lines, hits = relevant(text, links, src)
    keys = sorted(lines) + sorted(f"link:{h}" for h in hits)
    seen = set(st["seen"])
    new = [k for k in keys if k not in seen]
    st["seen"] = sorted(seen | set(keys))[-400:]
    log(f"{src['name']}: {len(lines)} líneas y {len(hits)} enlaces relevantes, {len(new)} nuevos")
    if not st["baseline"]:
        st["baseline"] = True
        if keys and src["role"] == "ticket":
            send(f"ℹ️ Al empezar, {src['name']} ya muestra algo relacionado (puede ser de la gira 2025):\n"
                 + "\n".join("• " + k[:150] for k in keys[:6]) + f"\n{src['url']}")
        return
    if not new:
        return
    new_links = [k[5:] for k in new if k.startswith("link:")]
    new_lines = [k for k in new if not k.startswith("link:")]
    link = new_links[0] if new_links else src["url"]
    if src["role"] == "ticket" and state is not None:
        for h in new_links:
            track(state, h, src["name"])
    detail = "\n".join("• " + l for l in new_lines[:6])
    if new_links:
        detail += ("\n\n" if detail else "") + "Enlaces:\n" + "\n".join(
            f"{hits.get(h, '')[:80]} → {h}" for h in new_links[:4])
    if src["role"] == "ticket" and not st.get("fired"):
        st["fired"] = True
        send_go(f"🚨🚨 ¡YA! ENTRA AHORA 🚨🚨\nApareció en {src['name']}.\n👉 {link}\n\n{detail}", link)
    elif src["role"] == "ticket":
        send(f"🔔 Novedad en {src['name']} (ya te avisé de este evento):\n👉 {link}\n\n{detail}", link=link)
    else:
        send(f"🔔 Novedad en {src['name']}:\n👉 {link}\n\n{detail}", link=link)


def check_news(src, st, state):
    seen = set(st["seen"])
    cutoff = datetime.now(timezone.utc) - timedelta(hours=72)
    fresh = []
    for it in fetch_rss(src):
        title, link = it.findtext("title", ""), it.findtext("link", "")
        t = norm(title)
        try:
            when = parsedate_to_datetime(it.findtext("pubDate", ""))
        except Exception:
            when = datetime.now(timezone.utc)
        if t[:160] in seen or when < cutoff or not ARTIST.search(t) or not (PLACE.search(t) or HOT.search(t)):
            continue
        seen.add(t[:160])
        fresh.append((title, link))
    st["seen"] = sorted(seen)[-400:]
    log(f"{src['name']}: {len(fresh)} noticias nuevas")
    if not st["baseline"]:
        st["baseline"] = True
        return
    for title, link in fresh:
        t = norm(title)
        if PLACE.search(t) and HOT.search(t):
            send(f"🔔 Noticia con datos de venta en Venezuela:\n{title}\n👉 {link}", link=link)
        else:
            state.setdefault("digest", []).append(f"{title} → {link}")


# ---------------------------------------------------------------- ciclo principal
def run_source(src, state, context, first_cycle):
    st = st_for(state, src["name"])
    if time.time() - st.get("last_try", 0) < src.get("every", 0) - 5:
        return
    st["last_try"] = time.time()
    try:
        if src["kind"] == "dates":
            check_dates(src, st, state)
        elif src["kind"] == "rss":
            check_news(src, st, state)
        elif src["kind"] == "json":
            check_page(src, st, "", json_events(src), state)
        else:
            status, text, links = fetch_render(context, src["url"])
            if status >= 400 or any(b in norm(text[:3000]) for b in BLOCK_SIGNS):
                raise RuntimeError(f"bloqueo o error HTTP {status}")
            if len(text.strip()) < 80:
                raise RuntimeError("página vacía")
            check_page(src, st, text, links, state)
        mark_ok(src, st)
    except Exception as e:
        mark_fail(src, st, str(e)[:120], first_cycle)


def save(state, push=False):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    if push and os.environ.get("GITHUB_ACTIONS"):
        subprocess.run("git add state.json && (git diff --cached --quiet || "
                       "(git commit -qm 'estado del monitor' && git pull -q --rebase && git push -q))",
                       shell=True, cwd=STATE_FILE.parent)


def fingerprint(state):
    """Lo que hay que guardar enseguida (sin contadores), para no hacer un commit cada 2 minutos."""
    return json.dumps({n: [s.get("seen"), s.get("dates"), s.get("warned"), s.get("fired"), s.get("imgs"), s.get("text")]
                       for n, s in state["sources"].items()}, sort_keys=True) + str(state.get("heartbeat")) + \
        json.dumps({u: [t["lines"], t["imgs"], t.get("warned")] for u, t in state.get("tracked", {}).items()},
                   sort_keys=True)


def heartbeat(state):
    now = now_ccs()
    today = now.strftime("%Y-%m-%d")
    if now.hour < HEARTBEAT_HOUR or state.get("heartbeat") == today:
        return
    stats = state.get("stats", {})
    down = [n for n, s in state["sources"].items() if s.get("fails")]
    dates = state["sources"].get(SOURCES[0]["name"], {}).get("dates", {})
    caracas = next((d for k, d in dates.items() if PLACE.search(norm(k))), None)
    msg = (f"🟢 Sigo vigilando Omar Courtz. Sin novedades de venta.\n"
           f"Revisiones desde el último aviso: {stats.get('cycles', 0)} vueltas completas y "
           f"{stats.get('fast', 0)} rápidas de la página oficial.")
    if caracas:
        msg += f"\nPágina oficial: {caracas.get('date')} Caracas, {caracas.get('venue')} → {caracas.get('status')}"
    if state.get("tracked"):
        msg += f"\nSiguiendo {len(state['tracked'])} página(s) del evento para avisarte de precios, mapa y fechas."
    if down:
        msg += "\nNo cargan ahora: " + ", ".join(down)
    if state.get("digest"):
        msg += "\n\nNoticias (sin datos de venta):\n" + "\n".join("• " + d for d in state["digest"][:8])
    send(msg)
    state["heartbeat"], state["stats"], state["digest"] = today, {}, []


def main():
    if "--test-alert" in ARGS:
        send_go("🚨🚨 ¡YA! ENTRA AHORA 🚨🚨\n(PRUEBA) Así se verá la alerta cuando salga la venta.\n"
                f"👉 {TOUR_PAGE}", TOUR_PAGE)
        return
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    state.setdefault("sources", {})
    brand_new = not state["sources"]
    for a in sys.argv[1:]:              # python monitor.py https://...  = seguir esa página de evento a mano
        if a.startswith("http"):
            track(state, a, "agregada a mano")
    if brand_new:
        state["heartbeat"] = now_ccs().strftime("%Y-%m-%d")    # el primer "sigo vigilando" será mañana
    from playwright.sync_api import sync_playwright
    end = time.time() + MAX_MINUTES * 60
    fast = [s for s in SOURCES if s.get("fast")]
    last_full, first_cycle, saved = 0.0, True, fingerprint(state)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        while True:
            night = now_ccs().hour < 7
            started = time.time()
            stats = state.setdefault("stats", {})
            if started - last_full >= (SLOW_NIGHT if night else SLOW_DAY) - 5:
                context = browser.new_context(locale="es-VE", user_agent=UA, timezone_id="America/Caracas")
                context.route(re.compile(r"\.(png|jpe?g|gif|webp|svg|mp4|webm|woff2?|ttf)(\?|$)"),
                              lambda route: route.abort())
                for src in SOURCES:
                    run_source(src, state, context, first_cycle)
                context.close()
                if state.get("tracked"):        # páginas de evento: con imágenes, para ver mapa y precios
                    context = browser.new_context(locale="es-VE", user_agent=UA, timezone_id="America/Caracas")
                    check_tracked(context, state)
                    context.close()
                last_full = started
                stats["cycles"] = stats.get("cycles", 0) + 1
                if first_cycle and brand_new:
                    send("✅ Monitor Omar Courtz activo: página oficial cada 30 s (60 s de madrugada) y "
                         "boleteras cada 2 min (5 min de madrugada).\n" + "\n".join(
                             f"• {n}: {'OK' if not s['fails'] else 'NO CARGÓ'}"
                             for n, s in state["sources"].items()))
                first_cycle = False
            else:
                for src in fast:
                    run_source(src, state, None, False)
                stats["fast"] = stats.get("fast", 0) + 1
            heartbeat(state)
            fp = fingerprint(state)
            save(state, push=fp != saved)
            saved = fp
            if "--once" in ARGS or time.time() >= end:
                break
            time.sleep(max(3, (FAST_NIGHT if night else FAST_DAY) - (time.time() - started)))
        browser.close()
    save(state, push=True)      # al cerrar el turno guarda también los contadores


if __name__ == "__main__":
    main()
