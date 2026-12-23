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

# Botones de compra (texto completo del botón, ya normalizado) y frases de "todavía no se vende".
BUY = re.compile(r"(comprar|compra|buy|get tickets|comprar (ya|ahora|aqui|entradas|boletos|tickets)|"
                 r"compra (ya|aqui|tus entradas|tus boletos)|buy (now|tickets)|anadir al carrito|agregar al carrito|"
                 r"seleccionar (asientos|entradas|boletos|zona|ubicacion)|elegir (asientos|zona)|reservar)")
NOT_YET = re.compile(r"proximamente|muy pronto|coming soon|ventas? en pausa|venta no disponible|no disponible|"
                     r"registrate|lista de espera|notificarme|avisarme")
# Lo que dice cada etiqueta de la página oficial (labelMap de dates.js).
LABELS = {"newvenue": "NEW VENUE", "newdate": "NEW DATE", "soldout": "SOLD OUT",
          "newtickets": "NEW TICKETS", "lowtickets": "LOW TICKETS"}
REGION_NAMES = {"latam": "Latinoamérica", "usa": "EE. UU.", "ousipass": "Ousi Pass"}
# Para resumir de qué trata una línea nueva de una página de evento.
ICONS = [("⛔", "agotado", re.compile(r"agotad|sold ?out")),
         ("🎟️", "venta", re.compile(r"preventa|pre-?sale|venta|comprar|entradas|boletos|tickets?\b")),
         ("💲", "precios", re.compile(r"\$|usd|\bref\s?\d|\bbs\.?\s?\d|bolivares|precio|\d+[.,]\d{2}\b|€")),
         ("🗺️", "zonas o mapa", re.compile(r"mapa|zona|sector|tribuna|pista|grada|localidad|asiento|platino|"
                                           r"\bvip\b|general|preferencial|palco")),
         ("📅", "fechas u horas", re.compile(r"fecha|hora|puertas|apertura|enero|febrero|marzo|lunes|martes|"
                                            r"miercoles|jueves|viernes|sabado|domingo|\d{1,2}:\d{2}|\b[ap]\.?m\b"))]
PENDING = []        # mensajes que Telegram no recibió; se reintentan en cada vuelta y se guardan en state.json
CHANGES = []        # primeras líneas de los avisos de cambio, para el resumen diario

# kind: "dates" = archivo de fechas de la página oficial; "json" = API pública de la boletera;
#       "render" = página que hay que abrir con navegador; "rss" = Google News.
# role: "oficial" / "ticket" (boletera: si aparece -> ¡YA!) / "info".
# every: segundos mínimos entre revisiones (para fuentes que no necesitan ir cada 2 min).
# quiet_fails: si no carga, no manda aviso; se cuenta en el resumen de las 8 am (fuente secundaria).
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
     "quiet_fails": True, "url": "https://www.bandsintown.com/es/a/15578176-omar-courtz"},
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


def telegram(text, tries=3):
    """True si llegó, False si Telegram falló, None si no está configurado."""
    token = os.environ.get("TELEGRAM_TOKEN")
    chats = [c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(",") if c.strip()]
    if not token or not chats:
        return None
    ok = False
    for chat in chats:
        data = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000],
                                       "disable_web_page_preview": "false"}).encode()
        for i in range(tries):
            try:
                urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=20)
                ok = True
                break
            except Exception as e:
                print("Error Telegram:", e)
                if i < tries - 1:
                    time.sleep(3)
    return ok


def send(text, urgent=False, link=None):
    """Telegram (uno o varios chats) + ntfy opcional. Devuelve True si salió por algún canal.
    Solo el ¡YA! lleva «ENTRA AHORA»: es lo que hace sonar la alarma de MacroDroid.
    Si Telegram falla, el mensaje queda en PENDING y se reintenta en cada vuelta hasta que llegue."""
    first = text.splitlines()[0] if text else ""
    if "CAMBIO en" in first or "ENTRA AHORA" in first:
        CHANGES.append(first if "ENTRA AHORA" not in first else "🚨 ¡YA! " + text.splitlines()[1][:150])
    if DRY:
        print("\n[DRY] " + ("URGENTE " if urgent else "") + text.replace("\n", "\n      ") + "\n", flush=True)
        return True
    tg = telegram(text)
    if tg is False:
        PENDING.append({"text": text, "at": f"{now_ccs():%d-%m %I:%M %p}"})
        del PENDING[:-20]
    ok = bool(tg)
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        alarm = "ENTRA AHORA" in text
        headers = {"Priority": "5" if alarm else "4" if urgent else "3",
                   "Title": "OMAR COURTZ - YA" if alarm else "Omar Courtz - importante" if urgent else "Omar Courtz",
                   "Tags": "rotating_light" if alarm else "warning" if urgent else "bell"}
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
        if not send(text, urgent=True, link=link):
            break                           # quedó pendiente: retry_pending la repite hasta que llegue
        time.sleep(0 if DRY else 2)


def retry_pending():
    """Reintenta lo que Telegram no recibió, primero las alarmas. Al llegar, la alarma también suena 3 veces."""
    started = time.time()
    for item in sorted(PENDING, key=lambda p: "ENTRA AHORA" not in p["text"]):
        if time.time() - started > 60:      # que no frene la vigilancia
            break
        text = item["text"][:3900] + f"\n\n(Llegó con retraso: Telegram no respondía. Es de las {item['at']}.)"
        if telegram(text, tries=1):
            PENDING.remove(item)
            for _ in range(2 if "ENTRA AHORA" in text else 0):
                time.sleep(2)
                telegram(text, tries=1)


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
        text, buttons = page.inner_text("body"), []
        # el texto de los iframes cuenta (p. ej. el formulario de registro está dentro de uno)
        for fr in page.frames:
            try:
                if fr != page.main_frame:
                    text += "\n" + fr.inner_text("body", timeout=5000)
                buttons += fr.eval_on_selector_all(
                    "a, button, input[type=submit], input[type=button], [role=button]",
                    "els => els.map(e => (e.innerText || e.value || '').trim()).filter(t => t && t.length <= 40)")
            except Exception:
                pass
        imgs = page.evaluate("""() => {
            const big = [...document.images].filter(i => i.naturalWidth >= 300 && i.naturalHeight >= 200)
                                            .map(i => i.currentSrc || i.src);
            const og = [...document.querySelectorAll('meta[property="og:image"]')].map(m => m.content);
            return [...big, ...og].filter(u => u && u.startsWith('http'));
        }""")
        return (resp.status if resp else 0), text, sorted({clean_href(u) for u in imgs}), sorted(set(buttons))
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
    if st.get("warned") and not src.get("quiet_fails"):
        send(f"✅ {src['name']} volvió a cargar. La vigilancia sigue normal.")
    st["fails"], st["warned"] = 0, False


def mark_fail(src, st, why, first_cycle):
    st["fails"] = st.get("fails", 0) + 1
    log(f"{src['name']}: NO CARGÓ ({why})")
    if src.get("quiet_fails"):
        st["misses"] = st.get("misses", 0) + 1
        return
    if st["fails"] >= FAILS_BEFORE_WARNING and not st.get("warned") and not first_cycle:
        send(f"⚠️ {src['name']} lleva {st['fails']} revisiones seguidas sin cargar o bloqueando "
             f"al monitor ({why}). Mientras tanto, revísala a mano: {src['url']}")
        st["warned"] = True


OFFICIAL_LINK = "enlace de la página oficial"


def track(state, url, source, verify=False):
    """Sigue la página de un evento: desde ahí avisa de precios, mapa, fechas, imágenes y del botón de compra.
    verify=True: acaba de aparecer en una boletera y hay que confirmar si ya vende antes de sonar la alarma.
    Devuelve False solo si no queda cupo para seguirla."""
    tracked = state.setdefault("tracked", {})
    url = clean_href(url)
    if not url:
        return False
    if url in tracked:
        return True
    if len(tracked) >= 12:
        return False
    tracked[url] = {"source": source, "lines": [], "imgs": [], "baseline": False, "fails": 0, "v": 2}
    if verify:
        tracked[url]["verify"] = True
    log(f"Siguiendo la página del evento: {url}" + (" (confirmando si ya vende)" if verify else ""))
    return True


# Líneas de una página de evento que traen información útil, y ruido que cambia solo (cuentas regresivas, cupos).
INFO = re.compile(r"\$|usd|\bbs\.?\b|bolivares|precio|zona|vip|general|platino|gold|diamante|preferencial|tribuna|"
                  r"pista|grada|preventa|pre-?sale|venta|fecha|hora|puertas|apertura|mapa|recinto|poliedro|"
                  r"localidad|cuota|cashea|maximo|limite|por persona|menores|edad|febrero|\bfeb\b|2027|agotad|sold out")
NOISE = re.compile(r"quedan|restan|faltan|disponibles?\b|cuenta regresiva|^[\d\s:.]+$|"
                   r"\b\d+\s*(d|h|m|s|dias?|horas?|min(utos)?|seg(undos)?)\s*[:\d]")


def page_items(text):
    """{clave: (etiqueta, línea)} de cada línea de la página. La etiqueta es la línea anterior, que en las
    boleteras suele ser el nombre de la zona (ROYALTY / REF165). Sin cuentas regresivas ni cupos."""
    found, prev = {}, ""
    for raw in (l.strip() for l in text.splitlines()):
        n = norm(raw)
        if len(n) < 2 or NOISE.search(n):
            continue
        found.setdefault(f"{norm(prev)[:70]} | {n[:300]}", (prev[:70], raw[:300]))
        prev = raw
    return found


def is_label(label):
    """La línea anterior sirve de etiqueta si es un nombre corto (ROYALTY, Zona VIP), no otro precio."""
    return bool(label) and len(label) <= 40 and topic(label)[1] != "precios"


def is_value(raw):
    """Un valor suelto (REF165, $45, AGOTADO), que sin su etiqueta no se entiende."""
    return len(raw) <= 25 and ":" not in raw


def shown(label, raw):
    return f"{label} → {raw}" if is_label(label) and is_value(raw) else raw


def page_lines(text):
    """{clave: texto para mostrar}: «ROYALTY» + «REF165» llega como «ROYALTY → REF165»."""
    return {k: shown(l, r) for k, (l, r) in page_items(text).items()}


def topic(s):
    n = norm(s)
    return next(((ic, name) for ic, name, rx in ICONS if rx.search(n)), ("•", ""))


def buy_signals(text, buttons=None):
    """Botones de compra que muestra la página y frases de «todavía no se vende»."""
    cands = {norm(b).strip(" !¡>→»›") for b in (buttons or [])}
    cands |= {norm(l).strip(" !¡>→»›") for l in text.splitlines() if 0 < len(l.strip()) <= 30}
    buy = sorted(c for c in cands if BUY.fullmatch(c))
    wait = sorted({m.group(0) for m in NOT_YET.finditer(norm(text))})
    return buy, wait


def img_hint(url):
    n = norm(urllib.parse.unquote(url.rsplit("/", 1)[-1]))
    return (" Por el nombre del archivo, parece el MAPA." if re.search(r"mapa|map|plano|layout|seat|asiento", n) else
            " Por el nombre del archivo, parecen los PRECIOS." if re.search(r"precio|price|tarifa", n) else "")


def page_changes(last, items, new_keys):
    """Qué cambió en la página, línea por línea: «ROYALTY: REF165 → REF170», «Nuevo: …», «Ya no aparece: …»."""
    cur_parts = {k.split(" | ", 1)[1] for k in items}
    out, used = [], set()
    for k in new_keys:
        label, raw = items[k]
        prefix = k.split(" | ", 1)[0]
        # «antes → ahora» solo cuando es el valor de una etiqueta (ROYALTY: REF165 → REF170)
        olds = [o for o in last if prefix and o.split(" | ", 1)[0] == prefix and o not in used
                and o.split(" | ", 1)[1] not in cur_parts and is_value(last[o][1])] \
            if is_value(raw) else []
        ic = topic(raw)[0] if topic(raw)[1] else topic(label)[0]
        if olds:
            used.add(olds[0])
            out.append(f"{ic} {label + ': ' if is_label(label) else ''}{last[olds[0]][1]} → {raw}")
        else:
            out.append(f"{ic} Nuevo: {shown(label, raw)}")
    if out:
        for o, (label, raw) in last.items():
            if o not in used and o.split(" | ", 1)[1] not in cur_parts:
                out.append(f"✖️ Ya no aparece: {raw}")
    return out


def check_tracked_page(url, tr, text, imgs, state=None, buttons=None):
    items = page_items(text)
    found = {k: shown(l, r) for k, (l, r) in items.items()}
    buy, wait = buy_signals(text, buttons)
    known = set(tr["lines"])
    old_parts = {k.split(" | ", 1)[1] for k in known}
    # solo las líneas que de verdad son nuevas (no las que cambiaron de vecina, p. ej. «REF170 → BOHEMIAN»)
    new_keys = [k for k in found if k not in known and k.split(" | ", 1)[1] not in old_parts]
    new_imgs = [u for u in imgs if u not in set(tr["imgs"])]
    last = {k: tuple(v) for k, v in tr.get("last", {}).items()}
    tr["lines"] = sorted(known | set(found))[-500:]
    tr["imgs"] = sorted(set(tr["imgs"]) | set(imgs))[-100:]
    tr["last"] = {k: list(v) for k, v in list(items.items())[:400]}
    src = tr["source"]
    log(f"Evento {url}: {len(found)} líneas, {len(imgs)} imágenes, {len(new_keys)} líneas y "
        f"{len(new_imgs)} imágenes nuevas; compra={buy} espera={wait}")
    if not tr["baseline"]:
        tr["baseline"], tr["buy"] = True, buy
        if tr.pop("quiet", False):          # se volvió a leer con el lector nuevo: sin avisos repetidos
            return
        plain = list(dict.fromkeys(l.strip() for l in text.splitlines()
                                   if 1 < len(l.strip()) <= 200 and not NOISE.search(norm(l))))
        summary = "\n".join(plain[:40]) or "Todavía no muestra precios ni detalles."
        if tr.pop("verify", False):
            tr.pop("verify_warned", None)
            if buy and not wait:
                tr["fired"] = True
                send_go(f"🚨🚨 ¡YA! ENTRA AHORA 🚨🚨\nOmar Courtz apareció en {src} y la página YA tiene botón de "
                        f"compra («{buy[0].upper()}»).\n👉 {url}\n\nLo que dice la página:\n{summary}", url)
            elif buy:
                send(f"🟠 CAMBIO en {src} (apareció Omar Courtz; hay botón «{buy[0].upper()}» pero la página también "
                     f"dice «{wait[0]}»)\nNo puedo confirmar que ya venda: ábrela tú ya.\n👉 {url}\n\n"
                     f"Lo que dice la página:\n{summary}", urgent=True, link=url)
            else:
                send(f"🟠 CAMBIO en {src} (apareció el evento de Omar Courtz, todavía SIN venta abierta)\n"
                     f"No hay botón de compra" + (f"; la página dice «{wait[0]}»" if wait else "") + ".\n"
                     f"La alarma sonará apenas aparezca el botón de compra.\n👉 {url}\n\n"
                     f"Lo que dice la página:\n{summary}", urgent=True, link=url)
        else:
            send(f"📋 Información del evento ({src}):\n👉 {url}\n\n{summary}"
                 "\n\nTe aviso apenas cambie algo (precios, zonas, mapa, fechas, botón de compra).", link=url)
        send_photos(imgs, f"📋 Imágenes del evento ({src}): afiche, mapa o precios.\n👉 {url}", referer=url, link=url)
        return
    newly_buy = [b for b in buy if b not in tr.get("buy", [])]
    tr["buy"] = sorted(set(tr.get("buy", [])) | set(buy))
    changes = page_changes(last, items, new_keys)
    what = ("\n\nQué cambió:\n" + "\n".join(changes[:25])) if changes else ""
    if newly_buy and not wait and not tr.get("fired"):
        tr["fired"] = True
        send_go(f"🚨🚨 ¡YA! ENTRA AHORA 🚨🚨\nApareció el botón de compra («{newly_buy[0].upper()}») en la página "
                f"del evento ({src}).\n👉 {url}{what}", url)
    elif newly_buy:
        send(f"🟠 CAMBIO en la página del evento ({src}: apareció el botón «{newly_buy[0].upper()}»"
             + (f", pero también dice «{wait[0]}»" if wait else "") + ")\nRevísala ya.\n👉 " + url + what,
             urgent=True, link=url)
    elif changes:
        topics = list(dict.fromkeys(topic(c)[1] for c in changes if topic(c)[1]))
        send(f"🆕 CAMBIO en la página del evento ({src}" + (f": {', '.join(topics)}" if topics else "") + ")\n"
             f"👉 {url}{what}", link=url)
    if new_imgs:
        send_photos(new_imgs, f"🆕 CAMBIO en la página del evento ({src}): imagen nueva.{img_hint(new_imgs[0])}"
                              f" Puede ser el mapa, los precios o el afiche.\n👉 {url}", referer=url, link=url)


def check_tracked(context, state):
    for url, tr in list(state.get("tracked", {}).items()):
        try:
            status, text, imgs, buttons = fetch_event_page(context, url)
            if tr["source"] != OFFICIAL_LINK:
                watch_queue(state, tr, tr["source"], url, text)
            if status >= 400 or any(b in norm(text[:3000]) for b in BLOCK_SIGNS):
                raise RuntimeError(f"bloqueo o error HTTP {status}")
            check_tracked_page(url, tr, text, imgs, state, buttons)
            if tr.get("warned"):
                send(f"✅ La página del evento volvió a cargar: {url}")
            tr["fails"], tr["warned"] = 0, False
        except Exception as e:
            tr["fails"] = tr.get("fails", 0) + 1
            log(f"Evento {url}: NO CARGÓ ({str(e)[:100]})")
            if (sale_today(state) and tr["source"] != OFFICIAL_LINK and not tr.get("warned")
                    and (tr.get("verify") or tr["fails"] >= 2)):
                queue_alarm(state, tr["source"], url, "no me deja abrir la página del evento (puede ser fila virtual)")
            if tr.get("verify") and not tr.get("verify_warned"):
                tr["verify_warned"] = True
                send(f"🟠 CAMBIO en {tr['source']} (apareció Omar Courtz, pero no pude abrir su página: puede ser "
                     f"fila virtual o un error)\nÁbrela tú ya. Sigo intentando y la alarma sonará si veo el botón "
                     f"de compra.\n👉 {url}", urgent=True, link=url)
            elif tr["fails"] >= FAILS_BEFORE_WARNING and not tr.get("warned"):
                send(f"⚠️ No puedo leer la página del evento (¿fila virtual o bloqueo?). Revísala a mano:\n👉 {url}",
                     link=url)
                tr["warned"] = True


# ---------------------------------------------------------------- página oficial
def tour_button(d, region=""):
    """Lo mismo que muestra la página oficial en la columna del botón (createTourAction de dates.js)."""
    status, url = d.get("status", ""), d.get("url", "")
    if status in ("tickets", "presale", "register"):
        text = ("REGÍSTRATE" if status == "register" else "PRE-SALE" if status == "presale"
                else "OUSI PASS" if region == "ousipass" and url else "TICKETS")
        return text if url else f"{text} (sin enlace todavía)"
    if status == "onsale":
        return f"VENTA {d.get('saleDate', '')}".strip()
    if status == "soldout":
        return "SOLD OUT"
    if status in ("", "coming"):
        return "COMING SOON"
    return f"COMING SOON (estado nuevo «{status}»)"


def button_meaning(d, region=""):
    status, url = d.get("status", ""), d.get("url", "")
    if status in ("presale", "tickets") and url:
        return "la venta está abierta"
    if status in ("presale", "tickets"):
        return "botón de venta visible, todavía sin enlace: la venta está por abrir"
    if status == "register":
        return "registro abierto (formulario); todavía NO es la venta"
    if status == "onsale":
        return f"la venta abre el {d.get('saleDate', '?')}; todavía no se puede comprar"
    if status == "soldout":
        return "agotado"
    if status in ("", "coming"):
        return "todavía sin venta ni registro"
    return f"estado nuevo «{status}» que la página todavía no explica"


def entry_fields(d, region):
    return {"Fecha": d.get("date", ""), "Ciudad": d.get("city", ""), "Recinto": d.get("venue", ""),
            "Botón": tour_button(d, region), "Enlace": d.get("url") or "(ninguno)",
            "Etiqueta": LABELS.get(d.get("labelStatus"), d.get("labelStatus") or "(ninguna)")}


def entry_diff(old, new, region):
    """«Campo: antes → ahora» de una fecha de la gira."""
    if not old:
        return ["Fecha nueva en la lista: " + " · ".join(v for v in entry_fields(new, region).values() if v)]
    a, b = entry_fields(old, region), entry_fields(new, region)
    out = [f"{k}: {a[k]} → {b[k]}" for k in b if a[k] != b[k]]
    known = {"date", "city", "venue", "status", "url", "labelStatus", "saleDate"}
    out += [f"{k}: {old.get(k, '(nada)')} → {new.get(k, '(nada)')}"
            for k in sorted((set(old) | set(new)) - known) if old.get(k) != new.get(k)]
    return out


def report_caracas(src, st, region, old, d):
    status, url = d.get("status", ""), d.get("url", "")
    changes = entry_diff(old, d, region)
    head = f"{d.get('date')} · {d.get('city')} · {d.get('venue')}" + (
        f" ({REGION_NAMES.get(region, region)})" if region != "latam" else "")
    what = "Qué cambió:\n" + "\n".join("• " + c for c in changes)
    fired = st.setdefault("fired_on", [])
    if status in ("presale", "tickets") and url and f"{region}|{status}|{url}" not in fired:
        fired.append(f"{region}|{status}|{url}")
        kind = ("PREVENTA" if status == "presale" else "OUSI PASS (VIP)" if region == "ousipass"
                else "VENTA")
        send_go(f"🚨🚨 ¡YA! ENTRA AHORA 🚨🚨\nAbrió la {kind} de Caracas en la página oficial: el botón "
                f"«{tour_button(d, region)}» ya tiene enlace de compra.\n👉 {url}\n\n{head}\n{what}", url)
        return
    button_changed = not old or tour_button(old, region) != tour_button(d, region)
    if button_changed and status == "register":
        icon, summary = "📝", "abrieron el REGISTRO; todavía NO es la venta"
        meaning = ("Es un formulario para dejar tus datos (nombre, país, correo, teléfono). Suele servir para "
                   "avisar o dar acceso a la preventa, así que conviene registrarse. La alarma suena solo cuando "
                   "aparezca el botón de compra con enlace.")
    elif button_changed and status == "onsale":
        icon, summary = "📅", f"anunciaron la fecha de venta: {d.get('saleDate', '?')}"
        meaning = ("La venta abre ese día; la hora todavía no aparece. La alarma suena cuando el botón pase a "
                   "PRE-SALE o TICKETS con enlace. "
                   + ("Te lo recuerdo el día anterior (6 pm) y esa mañana (7 am)."
                      if parse_sale_date(d.get("saleDate", ""), now_ccs().date())
                      else "No entendí la fecha, así que no podré recordártela: anótala."))
    elif button_changed and status in ("presale", "tickets") and not url:
        icon, summary = "⏳", f"botón {tour_button(d, region).split(' (')[0]} visible, todavía sin enlace"
        meaning = "La venta está por abrir: ten la página a mano. La alarma suena en cuanto le pongan el enlace."
    elif button_changed and status in ("presale", "tickets"):
        icon, summary = "🔁", "cambió el enlace de compra"
        meaning = "Ya te avisé de esta venta; este es el enlace nuevo."
    elif button_changed and status == "soldout":
        icon, summary, meaning = "⛔", "AGOTADO", "La página oficial marca Caracas como agotado."
    elif button_changed and status in ("", "coming"):
        icon, summary = "🕓", "volvió a COMING SOON"
        meaning = "Quitaron el botón anterior; puede ser un ajuste antes de abrir la venta."
    elif button_changed:
        icon, summary = "❓", f"estado nuevo «{status}»"
        meaning = "La página usa un estado que no conocía: revísala."
    else:
        icon = "⚠️"
        fields = [c.split(":")[0].lower() for c in changes]
        summary = "cambió " + ", ".join(fields) if fields else "cambio menor"
        meaning = "La venta sigue igual: " + button_meaning(d, region) + "."
    send(f"{icon} CAMBIO en Caracas ({summary})\n{head}\n\n{what}\n\nQué significa: {meaning}\n"
         f"👉 {url or src['url']}", urgent=True, link=url or src["url"])


def other_line(region, old, d):
    """Una línea del resumen de las demás ciudades; None si solo cambió la etiqueta."""
    where = f"{d.get('city')} ({d.get('date')}" + (f", {REGION_NAMES.get(region, region)})" if region != "latam"
                                                   else ")")
    if not old:
        return f"• {where}: fecha nueva · {tour_button(d, region)}"
    parts = [c for c in entry_diff(old, d, region) if not c.startswith("Etiqueta:")]
    if not parts:
        return None
    return f"• {where}: " + " · ".join(parts)


def check_dates(src, st, state):
    """Página oficial: compara cada fecha tal como la muestra la página (botón, enlace, fecha, recinto)."""
    html, js = fetch_dates()
    regions = parse_dates_js(js)
    if not any(regions.values()):
        raise ValueError("cambió el formato del archivo de fechas")
    imgs = page_images(html, src["url"])
    if "imgs" in st:
        new_imgs = [u for u in imgs if u not in set(st["imgs"])]
        if new_imgs:
            send_photos(new_imgs, "🖼️ CAMBIO en la página oficial de la gira (imagen nueva: puede traer fechas, "
                                  f"precios o el mapa).\n👉 {src['url']}", referer=src["url"], link=src["url"])
    st["imgs"] = sorted(set(st.get("imgs", [])) | set(imgs))[-100:]
    visible = re.sub(r"(?s)<script.*?</script>|<style.*?</style>|<!--.*?-->", "", html)
    visible = re.sub(r"<[^>]+>", "\n", visible).replace("&amp;", "&").replace("&nbsp;", " ")
    lines = page_lines(visible)
    if "text" in st:
        new_text = [v for k, v in lines.items() if k not in set(st["text"])]
        if new_text:
            send("🆕 CAMBIO en la página oficial de la gira (texto nuevo)\n" + "\n".join("• " + v for v in new_text[:20])
                 + f"\n👉 {src['url']}", link=src["url"])
    st["text"] = sorted(set(st.get("text", [])) | set(lines))[-300:]
    flat = {f"{r}|{d.get('date')}|{d.get('city')}": d for r, items in regions.items() for d in items}
    prev = st.get("dates", {})
    st["dates"] = flat
    for d in flat.values():
        if PLACE.search(norm(d.get("city"))) and d.get("url") and st["baseline"]:
            track(state, d["url"], OFFICIAL_LINK)
    if not st["baseline"]:
        st["baseline"] = True
        log(f"{src['name']}: línea base; Caracas = "
            f"{[d for d in flat.values() if PLACE.search(norm(d.get('city')))]}")
        return
    removed = {k: prev[k] for k in set(prev) - set(flat)}
    caracas, others = [], []
    for key, d in flat.items():
        region, old = key.split("|")[0], prev.get(key)
        if old is None:     # ¿es la misma ciudad con otra fecha?
            rk = next((r for r in sorted(removed) if r.split("|")[0] == region
                       and removed[r].get("city") == d.get("city")), None)
            old = removed.pop(rk) if rk else None
        if old == d:
            continue
        if PLACE.search(norm(d.get("city"))):
            caracas.append((region, old, d))
        else:
            line = other_line(region, old, d)
            if line:
                others.append(line)
    for region, old, d in caracas:
        report_caracas(src, st, region, old, d)
    for key, old in sorted(removed.items()):
        region = key.split("|")[0]
        if PLACE.search(norm(old.get("city"))):
            send(f"⚠️ CAMBIO en Caracas (la fecha DESAPARECIÓ de la página oficial)\nEstaba: {old.get('date')} · "
                 f"{old.get('city')} · {old.get('venue')} · {tour_button(old, region)}\n\nQué significa: puede ser "
                 f"un cambio de fecha o de recinto, o que la quitaron. Revisa la página.\n👉 {src['url']}",
                 urgent=True, link=src["url"])
        else:
            others.append(f"• {old.get('city')} ({old.get('date')}): ya no aparece en la lista")
    if others:
        send("🔔 Movimiento en otras fechas de la gira (señal de lo que puede venir para Caracas):\n"
             + "\n".join(others[:25]) + f"\n👉 {src['url']}", link=src["url"])


# ---------------------------------------------------------------- día de la venta
MONTHS = {"ene": 1, "jan": 1, "feb": 2, "mar": 3, "abr": 4, "apr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8,
          "aug": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12, "dec": 12}
QUEUE = re.compile(r"fila virtual|sala de espera|queue-?it|(estas|lugar|turno|puesto) en la (fila|cola)|"
                   r"waiting room|you are (now )?in (line|the queue)")


def parse_sale_date(text, today):
    """«22 DIC», «DEC 22», «22 de diciembre 10 AM» → fecha (la más cercana a hoy), o None si no se entiende."""
    t, mon = norm(text), "(" + "|".join(MONTHS) + ")"
    a = re.search(r"\b(\d{1,2})\s*(?:de\s+)?" + mon, t)
    b = re.search(r"\b" + mon + r"[a-z]*\.?\s*(\d{1,2})\b", t)
    day, month = (a.group(1), a.group(2)) if a else (b.group(2), b.group(1)) if b else (None, None)
    options = []
    for year in (today.year - 1, today.year, today.year + 1) if day else ():
        try:
            options.append(datetime(year, MONTHS[month], int(day)).date())
        except ValueError:
            pass
    return min(options, key=lambda d: abs((d - today).days)) if options else None


def caracas_entry(state):
    dates = state["sources"].get(SOURCES[0]["name"], {}).get("dates", {})
    return next(((k.split("|")[0], d) for k, d in dates.items() if PLACE.search(norm(k))), None)


def sale_open(state):
    c = caracas_entry(state)
    return bool(c and c[1].get("status") in ("presale", "tickets") and c[1].get("url"))


def sale_today(state):
    """Hoy es el día anunciado y la página oficial todavía no tiene el enlace de compra."""
    return bool(state and state.get("sale_day") == now_ccs().strftime("%Y-%m-%d") and not sale_open(state))


def sale_reminders(state):
    """Recordatorio el día anterior (6 pm) y la mañana de la venta (7 am), según la fecha de la página oficial."""
    c, now = caracas_entry(state), now_ccs()
    if not c:
        return
    region, d = c
    if d.get("status") == "onsale":
        day = parse_sale_date(d.get("saleDate", ""), now.date())
        state["sale_day"] = day.isoformat() if day else None
    elif d.get("status") not in ("presale", "tickets"):     # sin fecha, agotado o vuelta atrás
        state["sale_day"] = None
    if not state.get("sale_day") or sale_open(state):
        return
    left = (datetime.strptime(state["sale_day"], "%Y-%m-%d").date() - now.date()).days
    kind = "antes" if left == 1 and now.hour >= 18 else "hoy" if left == 0 and now.hour >= 7 else None
    done = state.setdefault("reminded", [])
    if not kind or f"{state['sale_day']}|{kind}" in done:
        return
    done.append(f"{state['sale_day']}|{kind}")
    send(("⏰ MAÑANA abre la venta de Caracas" if kind == "antes" else "⏰ HOY abre la venta de Caracas")
         + f"\n{d.get('date')} · {d.get('venue')} · botón «{tour_button(d, region)}»\n\n"
         "La página oficial no dice la hora. Ten a mano la página, tu cuenta en la boletera y el método de pago, y el "
         "teléfono con volumen.\nLa alarma suena cuando aparezca el enlace de compra"
         + (", o si una boletera pone fila virtual." if kind == "hoy" else ".")
         + f"\n👉 {TOUR_PAGE}", urgent=True, link=TOUR_PAGE)


def queue_alarm(state, source, url, why):
    """El día de la venta, una fila virtual también suena (una vez por boletera)."""
    key, fired = f"{state['sale_day']}|{source}", state.setdefault("queue_fired", [])
    if key in fired:
        return
    fired.append(key)
    send_go(f"🚨🚨 ¡YA! ENTRA AHORA 🚨🚨\nHoy abre la venta de Caracas y {source} {why}.\n👉 {url}\n\n"
            "Todavía no veo el botón de compra, pero entra tú para tomar puesto.", url)


def watch_queue(state, holder, source, url, text):
    """holder guarda si la página ya hablaba de «fila virtual» antes de ese día (p. ej. en su ayuda): eso no cuenta."""
    found = bool(QUEUE.search(norm(text[:5000])))
    if not sale_today(state):
        holder["queue_text"] = found
    elif found and not holder.get("queue_text"):
        queue_alarm(state, source, url, "muestra una fila virtual")


# ---------------------------------------------------------------- boleteras y otras fuentes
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
    state = {} if state is None else state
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
    detail = "\n".join("• " + l for l in new_lines[:6])
    if new_links:
        detail += ("\n\n" if detail else "") + "Enlaces:\n" + "\n".join(
            f"{hits.get(h, '')[:80]} → {h}" for h in new_links[:4])
    if src["role"] != "ticket":
        link = new_links[0] if new_links else src["url"]
        send(f"🔔 CAMBIO en {src['name']} (algo nuevo sobre Omar Courtz)\n👉 {link}\n\n{detail}", link=link)
        return
    if not new_links:
        send(f"🟠 CAMBIO en {src['name']} (apareció Omar Courtz en la cartelera, todavía sin página propia)\n\n"
             f"{detail}\n\nLa alarma suena cuando haya una página con botón de compra.\n👉 {src['url']}",
             urgent=True, link=src["url"])
        return
    # Antes de sonar la alarma se abre la página del evento para ver si de verdad ya vende (eso pasa en esta
    # misma vuelta, en check_tracked).
    for h in new_links:
        if track(state, h, src["name"], verify=True):
            log(f"{src['name']}: apareció {h}; confirmando si ya vende")
        else:
            send(f"🟠 CAMBIO en {src['name']} (apareció Omar Courtz; no puedo seguir más páginas para confirmar "
                 f"si ya vende)\nÁbrela tú ya.\n👉 {h}\n\n{detail}", urgent=True, link=h)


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
            send(f"📰 CAMBIO en las noticias (nota con datos de venta en Venezuela; confírmalo en la página "
                 f"oficial)\n{title}\n👉 {link}", link=link)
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
            if src["role"] == "ticket":
                watch_queue(state, st, src["name"], src["url"], text)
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
    return json.dumps({n: [s.get("seen"), s.get("dates"), s.get("warned"), s.get("fired_on"), s.get("imgs"),
                           s.get("text")] for n, s in state["sources"].items()}, sort_keys=True) + \
        str(state.get("heartbeat")) + str(len(state.get("changes", []))) + \
        str([state.get("sale_day"), state.get("reminded"), state.get("queue_fired"), state.get("pending")]) + \
        json.dumps({u: [t["lines"], t["imgs"], t.get("warned"), t.get("fired"), t.get("buy"), t.get("verify")]
                    for u, t in state.get("tracked", {}).items()}, sort_keys=True)


def heartbeat(state):
    now = now_ccs()
    today = now.strftime("%Y-%m-%d")
    if now.hour < HEARTBEAT_HOUR or state.get("heartbeat") == today:
        return
    stats = state.get("stats", {})
    down = [n for n, s in state["sources"].items() if s.get("fails")]
    caracas = caracas_entry(state)
    changes = list(dict.fromkeys(state.get("changes", [])))
    day = f"{now.day}-{['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'][now.month - 1]}"
    if changes:
        msg = f"🟡 {day} · {len(changes)} cambio(s) desde el último resumen · sigo vigilando Omar Courtz\n" + \
            "\n".join("• " + c for c in changes[:15])
    else:
        msg = f"🟢 {day} · Sin cambios · sigo vigilando Omar Courtz"
    if caracas:
        region, d = caracas
        msg += (f"\n\nCaracas en la página oficial ({d.get('date')}, {d.get('venue')}): botón "
                f"«{tour_button(d, region)}» → {button_meaning(d, region)}.")
    msg += (f"\nRevisiones desde el último resumen: {stats.get('cycles', 0)} vueltas completas y "
            f"{stats.get('fast', 0)} rápidas de la página oficial.")
    if state.get("tracked"):
        msg += f"\nSiguiendo {len(state['tracked'])} página(s) del evento para avisarte de precios, mapa y fechas."
    if down:
        msg += "\nNo cargan ahora: " + ", ".join(down)
    for n, s in state["sources"].items():
        misses = s.pop("misses", 0)
        if misses:
            msg += f"\n{n} (secundaria) no cargó {misses} vez/veces desde el último resumen."
    if state.get("digest"):
        msg += "\n\nNoticias (sin datos de venta):\n" + "\n".join("• " + d for d in state["digest"][:8])
    send(msg)
    state["heartbeat"], state["stats"], state["digest"], state["changes"] = today, {}, [], []


def main():
    if "--test-alert" in ARGS:
        send_go("🚨🚨 ¡YA! ENTRA AHORA 🚨🚨\n(PRUEBA) Así se verá la alerta cuando salga la venta.\n"
                f"👉 {TOUR_PAGE}", TOUR_PAGE)
        return
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    state.setdefault("sources", {})
    brand_new = not state["sources"]
    PENDING[:] = state.get("pending", [])
    for a in sys.argv[1:]:              # python monitor.py https://...  = seguir esa página de evento a mano
        if a.startswith("http"):
            track(state, a, "agregada a mano")
    if brand_new:
        state["heartbeat"] = now_ccs().strftime("%Y-%m-%d")    # el primer "sigo vigilando" será mañana
    for tr in state.get("tracked", {}).values():   # páginas leídas con el lector viejo: releer sin avisar
        if tr.get("v") != 2:
            tr.update({"v": 2, "baseline": False, "quiet": True})
    off = state["sources"].get(SOURCES[0]["name"])
    if off and "fired" in off:      # el «fired» viejo se activó por error con el formulario de registro
        off.pop("fired")
        off.setdefault("fired_on", [])
    from playwright.sync_api import sync_playwright
    end = time.time() + MAX_MINUTES * 60
    fast = [s for s in SOURCES if s.get("fast")]
    last_full, first_cycle, saved = 0.0, True, fingerprint(state)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        while True:
            night = now_ccs().hour < 7
            started = time.time()
            retry_pending()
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
            state["changes"] = (state.get("changes", []) + CHANGES)[-60:]
            CHANGES.clear()
            sale_reminders(state)
            heartbeat(state)
            state["pending"] = list(PENDING)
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
