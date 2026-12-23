"""
Prueba de las alertas sin internet ni envíos reales: simula cambios sobre el formato real de
cada fuente y comprueba qué mensaje saldría.  Uso:  python prueba_alertas.py
Cuenta aparte las ALARMAS (mensajes con «ENTRA AHORA», los que hacen sonar MacroDroid) y los demás avisos.
"""
import sys
sys.argv = [sys.argv[0], "--dry"]
import monitor as m

sent = []
real_send = m.send
m.send = lambda text, urgent=False, link=None: sent.append(("ENTRA AHORA" in text, text, link)) or True
m.time.sleep = lambda s: None
m.send_photos = lambda imgs, caption, referer=None, link=None: imgs and sent.append(
    (False, f"[{len(imgs)} imagen(es)] " + caption, link))
S = {}          # estado general (páginas de evento que se siguen)
html = '<img src="assets/BannerTour_03.webp"><img src="assets/icon-x.svg"><img src="assets/cursor-tour.png">'
results = []


def check(name, alarms, others, must=(), must_not=()):
    a = sum(1 for al, *_ in sent if al)
    o = sum(1 for al, *_ in sent if not al)
    allt = "\n".join(t for _, t, _ in sent)
    miss = [w for w in must if w not in allt]
    bad = [w for w in must_not if w in allt]
    ok = (a, o) == (alarms, others) and not miss and not bad
    print(("OK   " if ok else "FALLA") + f" {name}: {a} alarmas, {o} avisos"
          + (f"\n       falta: {miss}" if miss else "") + (f"\n       sobra: {bad}" if bad else "")
          + "".join(f"\n       {'!' if al else '-'} " + t.replace("\n", "\n         ") for al, t, _ in sent))
    sent.clear()
    results.append(ok)


def entry(date, city, venue, status="coming", label="newdate", **extra):
    more = "".join(f', {k}: "{v}"' for k, v in extra.items())
    return f'  {{ date: "{date}", city: "{city}", venue: "{venue}", status: "{status}"{more}, labelStatus: "{label}" }}'


def js_of(*latam, ousi=()):
    return ("const tourDatesLATAM = [\n" + ",\n".join(latam) + "\n];\nconst tourDatesOUSIPASS = [\n"
            + ",\n".join(ousi or [entry("SEP 11", "MIAMI, FL", "Kaseya Center", "soldout", "soldout")]) + "\n];")


BOG = lambda **k: entry("FEB 12", "BOGOTÁ, COLOMBIA", "El Corazón de Bogotá Arena", **k)
CDMX = lambda **k: entry("JAN 15", "CDMX, MÉXICO", "Palacio de los Deportes", **k)
ASU = entry("APR 03", "ASUNCIÓN, PARAGUAY", "Arena Asunción")
CCS = lambda **k: entry("FEB 19", "CARACAS, VENEZUELA", "Poliedro de Caracas", **k)
REG = "http://ousioficial.com/registro-tour"
off = m.SOURCES[0]

# 1. EL CASO REAL DEL 21-DIC: Caracas pasa a REGÍSTRATE, otras ciudades a «VENTA 22 DIC» y a TICKETS
st = {"seen": [], "fails": 0, "warned": False, "baseline": False}
js = js_of(BOG(), CDMX(), ASU, CCS())
m.fetch_dates = lambda: (html, js)
m.check_dates(off, st, S); check("oficial: línea base no avisa", 0, 0)
m.check_dates(off, st, S); check("oficial: sin cambios no avisa", 0, 0)
js = js_of(BOG(status="onsale", saleDate="22 DIC"),
           CDMX(status="tickets", label="newtickets", url="https://www.ticketmaster.com.mx/event/1400658BC7CFBA06"),
           CCS(status="register", url=REG))
m.check_dates(off, st, S)
check("REAL 21-dic: registro en Caracas = aviso claro SIN alarma + resumen de otras ciudades", 0, 2,
      must=["CAMBIO en Caracas (abrieron el REGISTRO; todavía NO es la venta)",
            "Botón: COMING SOON → REGÍSTRATE", f"Enlace: (ninguno) → {REG}",
            "BOGOTÁ, COLOMBIA (FEB 12): Botón: COMING SOON → VENTA 22 DIC",
            "CDMX, MÉXICO (JAN 15): Botón: COMING SOON → TICKETS",
            "ASUNCIÓN, PARAGUAY (APR 03): ya no aparece"],
      must_not=["Etiqueta"])

# 2. Lo que puede venir para Caracas, paso a paso
js = js_of(BOG(status="onsale", saleDate="22 DIC"), CCS(status="onsale", saleDate="15 ENE", url=REG))
m.check_dates(off, st, S)
check("Caracas: anuncian fecha de venta (y quitan CDMX) = aviso con la fecha, sin alarma", 0, 2,
      must=["CAMBIO en Caracas (anunciaron la fecha de venta: 15 ENE)", "Botón: REGÍSTRATE → VENTA 15 ENE"])
js = js_of(BOG(status="onsale", saleDate="22 DIC"), CCS(status="presale"))
m.check_dates(off, st, S)
check("Caracas: botón PRE-SALE sin enlace = aviso «por abrir», sin alarma", 0, 1,
      must=["botón PRE-SALE visible, todavía sin enlace", "VENTA 15 ENE → PRE-SALE (sin enlace todavía)"])
js = js_of(BOG(status="onsale", saleDate="22 DIC"), CCS(status="presale", url="https://maketicket.online/omar"))
m.check_dates(off, st, S)
check("Caracas: PRE-SALE con enlace = ¡YA! x3", 3, 0,
      must=["Abrió la PREVENTA de Caracas", "Botón: PRE-SALE (sin enlace todavía) → PRE-SALE"])
js = js_of(BOG(status="onsale", saleDate="22 DIC"), CCS(status="presale", url="https://maketicket.online/omar",
                                                       label="lowtickets"))
m.check_dates(off, st, S)
check("Caracas: solo cambia la etiqueta después = aviso, no repite la alarma", 0, 1,
      must=["CAMBIO en Caracas (cambió etiqueta)", "Etiqueta: NEW DATE → LOW TICKETS"])
js = js_of(BOG(status="onsale", saleDate="22 DIC"), CCS(status="tickets", url="https://maketicket.online/omar"))
m.check_dates(off, st, S)
check("Caracas: después de la preventa abre la venta general = ¡YA! x3", 3, 0, must=["Abrió la VENTA de Caracas"])
js = js_of(BOG(status="onsale", saleDate="22 DIC"), CCS(status="soldout", label="soldout"))
m.check_dates(off, st, S)
check("Caracas: se agota = aviso", 0, 1, must=["CAMBIO en Caracas (AGOTADO)"])

st2 = {"seen": [], "fails": 0, "warned": False, "baseline": False}
js = js_of(BOG(), CCS())
m.check_dates(off, st2, S); sent.clear()
js = js_of(BOG(), entry("FEB 20", "CARACAS, VENEZUELA", "Poliedro de Caracas"))
m.check_dates(off, st2, S)
check("Caracas: cambia de día = un solo aviso con antes → ahora", 0, 1, must=["Fecha: FEB 19 → FEB 20"],
      must_not=["DESAPARECIÓ"])
js = js_of(BOG())
m.check_dates(off, st2, S)
check("Caracas: desaparece de la lista = aviso", 0, 1, must=["DESAPARECIÓ"])
js = js_of(BOG(), CCS(status="vip"))
m.check_dates(off, st2, S)
check("Caracas: estado que la página no conoce = aviso para revisar", 0, 1, must=["estado nuevo «vip»"])

# 3. Imagen y texto nuevos en la página oficial
html2 = html + '<img src="assets/Caracas-preventa.webp">'
m.fetch_dates = lambda: (html2, js)
m.check_dates(off, st2, S)
check("oficial: imagen nueva = se manda la imagen", 0, 1)
html3 = html2 + "<section><h2>VENEZUELA: PREVENTA EXCLUSIVA PARA OUSI FANS</h2></section>"
m.fetch_dates = lambda: (html3, js)
m.check_dates(off, st2, S)
check("oficial: texto nuevo = aviso con el texto", 0, 1, must=["PREVENTA EXCLUSIVA PARA OUSI FANS"])

# 4. Boletera (MakeTicket): aparecer en la cartelera NO suena; primero se abre la página del evento
mk = next(s for s in m.SOURCES if s["name"] == "MakeTicket")
st = {"seen": [], "fails": 0, "warned": False, "baseline": False}
base_text = "Cartelera\nEl Cascanueces\nGod Save The Queen"
base_links = [("El Cascanueces", "https://maketicket.online/el-cascanueces.html")]
m.check_page(mk, st, base_text, base_links, S); check("boletera: línea base sin artista no avisa", 0, 0)
m.check_page(mk, st, base_text + "\nCena", base_links + [("Cena", "https://maketicket.online/evento.html?id=cena")], S)
check("boletera: evento ajeno nuevo no avisa", 0, 0)
ev = [("⏳ QUEDAN 9 DÍAS\n19 FEB 2027\nOmar Courtz · Por Si Mañana No Estoy\nPoliedro",
       "https://maketicket.online/evento.html?id=omar-courtz-psmne&utm_source=ig")]
m.check_page(mk, st, base_text + "\nOmar Courtz · Por Si Mañana No Estoy", base_links + ev, S)
check("boletera: aparece Omar Courtz = todavía no avisa (va a confirmar la página)", 0, 0)
url = "https://maketicket.online/evento.html?id=omar-courtz-psmne"
tr = S["tracked"][url]
page = ("Omar Courtz · Por Si Mañana No Estoy\nViernes 19 de febrero 2027 · Puertas 6:00 pm\nPoliedro de Caracas\n"
        "PRECIOS\nROYALTY\nREF165\nBOHEMIAN\nREF132\nVENTAS EN PAUSA\nQuedan 9 días\n09 : 12 : 33")
m.check_tracked_page(url, tr, page, ["https://cdn.x/afiche.jpg"], S, ["Inicio", "Nosotros"])
check("evento: página sin botón de compra = aviso «todavía sin venta», SIN alarma", 0, 2,
      must=["apareció el evento de Omar Courtz, todavía SIN venta abierta", "ventas en pausa"])
m.check_tracked_page(url, tr, page.replace("9 días", "8 días").replace("09 : 12", "08 : 59"),
                     ["https://cdn.x/afiche.jpg"], S, ["Inicio"])
check("evento: solo cambia la cuenta regresiva = no avisa", 0, 0)
m.check_tracked_page(url, tr, page.replace("REF165", "REF170") + "\nZona Pista: $45",
                     ["https://cdn.x/afiche.jpg", "https://cdn.x/mapa-poliedro.png"], S, ["Inicio"])
check("evento: cambia un precio, sale otra zona y el mapa = aviso con antes → ahora + imagen", 0, 2,
      must=["ROYALTY: REF165 → REF170", "Nuevo: Zona Pista: $45", "parece el MAPA", "precios"])
m.check_tracked_page(url, tr, page.replace("REF165", "REF170").replace("VENTAS EN PAUSA", "COMPRAR")
                     + "\nZona Pista: $45", [], S, ["Inicio", "COMPRAR"])
check("evento: aparece el botón COMPRAR = ¡YA! x3 con lo que cambió", 3, 0,
      must=["botón de compra («COMPRAR»)", "VENTAS EN PAUSA → COMPRAR"])
m.check_tracked_page(url, tr, page.replace("VENTAS EN PAUSA", "COMPRAR") + "\nROYALTY: AGOTADO", [], S, ["COMPRAR"])
check("evento: se agota una zona = aviso, no repite la alarma", 0, 1, must=["⛔"])

# 5. Boletera cuyo evento ya sale con botón de compra = ¡YA!; con «próximamente» y botón = aviso fuerte
tp = next(s for s in m.SOURCES if s["name"] == "Ticketplate")
st = {"seen": [], "fails": 0, "warned": False, "baseline": False}
api = [("Gabo Ruiz 2026-12-20 Barquisimeto ||| {}", "https://ticketplate.com/gabo-ruiz")]
m.check_page(tp, st, "", api, S); check("API: línea base no avisa", 0, 0)
m.check_page(tp, st, "", api + [('Omar Courtz - Por Si Mañana No Estoy 2027-02-19 Caracas ||| {}',
                                 "https://ticketplate.com/omar-courtz-2702192000")], S)
check("API: aparece Omar Courtz = espera a confirmar", 0, 0)
u2 = "https://ticketplate.com/omar-courtz-2702192000"
m.check_tracked_page(u2, S["tracked"][u2], "Omar Courtz\nPoliedro\nGeneral $40", [], S, ["Comprar entradas"])
check("API: su página ya tiene «Comprar entradas» = ¡YA! x3", 3, 0)
m.track(S, "https://ticketplate.com/otro-omar", "Ticketplate", verify=True)
m.check_tracked_page("https://ticketplate.com/otro-omar", S["tracked"]["https://ticketplate.com/otro-omar"],
                     "Omar Courtz\nPróximamente", [], S, ["Comprar"])
check("API: botón Comprar pero dice «próximamente» = aviso fuerte sin alarma", 0, 1, must=["No puedo confirmar"])

# 6. Tienda VIP: un evento de otra ciudad no avisa; uno de Caracas se confirma
vip = next(s for s in m.SOURCES if s["name"].startswith("Tienda VIP"))
st = {"seen": [], "fails": 0, "warned": False, "baseline": False}
m.check_page(vip, st, "VIP Experiences " * 10, [], S); sent.clear()
m.check_page(vip, st, "VIP Experiences " * 10, [("Ousi Pass - Bogotá", "https://vip.porsimanananoestoy.com/event/bog")], S)
check("VIP: Ousi Pass de otra ciudad no avisa", 0, 0)
m.check_page(vip, st, "VIP Experiences " * 10, [("Ousi Pass - Caracas", "https://vip.porsimanananoestoy.com/event/ccs")], S)
check("VIP: Ousi Pass de Caracas = se sigue para confirmar", 0, 0)
results.append("https://vip.porsimanananoestoy.com/event/ccs" in S["tracked"])

# 7. Bloqueos: 5 fallas seguidas = un solo aviso; al volver = aviso de recuperación
st = {"seen": [], "fails": 0, "warned": False, "baseline": True}
for _ in range(7):
    m.mark_fail(mk, st, "HTTP 403", first_cycle=False)
check("bloqueo: 7 fallas = un solo aviso", 0, 1)
m.mark_ok(mk, st); check("bloqueo: vuelve a cargar = aviso de recuperación", 0, 1)

# Bandsintown falla a ratos: sin avisos sueltos, solo el conteo en el resumen de las 8 am; un evento sí avisa
bt = next(s for s in m.SOURCES if s["name"] == "Bandsintown")
st = {"seen": [], "fails": 5, "warned": True, "baseline": True}      # venía avisado con la versión anterior
m.mark_ok(bt, st)
for _ in range(7):
    m.mark_fail(bt, st, "HTTP 403", first_cycle=False)
m.mark_ok(bt, st)
check("Bandsintown: 7 fallas y vuelve = ningún aviso", 0, 0)
now = m.now_ccs
m.now_ccs = lambda: now().replace(hour=9)
hb = {"sources": {"Bandsintown": st}, "heartbeat": "2000-01-01"}
m.heartbeat(hb)
check("Bandsintown: sus fallas salen en el resumen de las 8 am", 0, 1, must=["Bandsintown (secundaria) no cargó 7"])
hb["heartbeat"] = "2000-01-01"
m.heartbeat(hb)
check("Bandsintown: el conteo empieza de cero cada día", 0, 1, must_not=["no cargó"])
m.now_ccs = now
m.check_page(bt, st, "", [("Omar Courtz Poliedro de Caracas", "https://www.bandsintown.com/e/1")], S)
check("Bandsintown: concierto en Caracas = sí avisa", 0, 1, must=["CAMBIO en Bandsintown"])

# 7b. Telegram caído: la alarma queda pendiente, insiste y al llegar suena 3 veces; ningún envío real (urlopen simulado)
import os
patched, urlopen, dry = m.send, m.urllib.request.urlopen, m.DRY
got, down = [], [True]


def fake_urlopen(req, data=None, timeout=0):
    if down[0]:
        raise OSError("sin conexión")
    got.append(m.urllib.parse.parse_qs(data.decode())["text"][0])


m.send, m.DRY, m.urllib.request.urlopen = real_send, False, fake_urlopen
os.environ.update(TELEGRAM_TOKEN="x", TELEGRAM_CHAT_ID="1")
os.environ.pop("NTFY_TOPIC", None)
m.send("aviso normal")
m.send_go("🚨🚨 ¡YA! ENTRA AHORA 🚨🚨\nprueba", "https://x")
m.retry_pending()
a = (len(m.PENDING), len(got))
down[0] = False
m.retry_pending()
b = (len(m.PENDING), len(got))
results.append(a == (2, 0) and b == (0, 4) and all("ENTRA AHORA" in t for t in got[:3]) and "con retraso" in got[0])
print(("OK   " if results[-1] else "FALLA") + f" Telegram caído: insiste hasta que llega, primero la alarma x3 {a} {b}")
got.clear()
m.send_go("🚨🚨 ¡YA! ENTRA AHORA 🚨🚨\nprueba", "https://x")
results.append(len(got) == 3 and not m.PENDING)
print(("OK   " if results[-1] else "FALLA") + " Telegram normal: la alarma sale 3 veces y no queda nada pendiente")
m.send, m.DRY, m.urllib.request.urlopen = patched, dry, urlopen
os.environ.pop("TELEGRAM_TOKEN"); os.environ.pop("TELEGRAM_CHAT_ID")

# 7c. Fecha de venta: recordatorios y fila virtual ese día
from datetime import date, datetime
D = date(2026, 12, 23)
results.append([m.parse_sale_date(t, D) for t in ("28 DIC", "DEC 28", "28 de diciembre 10 AM", "5 ENE", "PRONTO", "")]
               == [date(2026, 12, 28)] * 3 + [date(2027, 1, 5), None, None])
print(("OK   " if results[-1] else "FALLA") + " fecha de venta: se entiende en español e inglés, y enero es de 2027")
real_now = m.now_ccs
at = lambda *a: setattr(m, "now_ccs", lambda: datetime(*a, tzinfo=m.CARACAS))
ccs = {"date": "FEB 19", "city": "CARACAS, VENEZUELA", "venue": "Poliedro de Caracas", "status": "onsale", "saleDate": "28 DIC"}
V = {"sources": {off["name"]: {"dates": {"latam|FEB 19|CARACAS, VENEZUELA": ccs}}}}
at(2026, 12, 26, 19); m.sale_reminders(V); at(2026, 12, 27, 12); m.sale_reminders(V)
check("recordatorio: ni dos días antes ni al mediodía anterior", 0, 0)
at(2026, 12, 27, 18); m.sale_reminders(V); m.sale_reminders(V)
check("recordatorio: el día anterior a las 6 pm, una sola vez", 0, 1, must=["MAÑANA abre la venta de Caracas", "VENTA 28 DIC"])
page = {"MakeTicket": {"source": "MakeTicket"}}
m.watch_queue(V, page["MakeTicket"], "MakeTicket", "https://x", "Estás en la fila virtual")
check("fila virtual fuera del día de venta: no suena", 0, 0)
at(2026, 12, 28, 7); m.sale_reminders(V); m.sale_reminders(V)
check("recordatorio: la mañana de la venta, una sola vez", 0, 1, must=["HOY abre la venta de Caracas"])
m.watch_queue(V, page["MakeTicket"], "MakeTicket", "https://x", "Estás en la fila virtual")
check("fila virtual: si la página ya la mencionaba antes, no suena", 0, 0)
for _ in range(2):
    m.watch_queue(V, {}, "Kreatickets", "https://x", "Estás en la fila virtual")
check("fila virtual el día de venta = ¡YA! x3, una vez por boletera", 3, 0, must=["Kreatickets muestra una fila virtual"])


def blocked(context, url):
    raise RuntimeError("HTTP 403")


fetch, m.fetch_event_page = m.fetch_event_page, blocked
V["tracked"] = {"https://maketicket.online/omar": {"source": "MakeTicket", "lines": [], "imgs": [], "baseline": True, "fails": 0},
                "https://viejo": {"source": "MDTicket", "lines": [], "imgs": [], "baseline": True, "fails": 9, "warned": True},
                m.clean_href(REG): {"source": m.OFFICIAL_LINK, "lines": [], "imgs": [], "baseline": True, "fails": 0}}
m.check_tracked(None, V); check("día de venta: una sola falla no suena", 0, 0)
m.check_tracked(None, V)
check("día de venta: la página del evento deja de abrir = ¡YA! x3 (ni el registro ni una ya bloqueada)", 3, 0,
      must=["MakeTicket no me deja abrir"], must_not=["MDTicket", "registro"])
ccs.update(status="tickets", url="https://x"); m.sale_reminders(V)
results.append(not m.sale_today(V))
print(("OK   " if results[-1] else "FALLA") + " venta ya abierta: la fila virtual no vuelve a sonar")
ccs.update(status="soldout"); m.sale_reminders(V)
results.append(V["sale_day"] is None)
print(("OK   " if results[-1] else "FALLA") + " agotado: se borra el día de venta")
sent.clear()
m.fetch_event_page, m.now_ccs = fetch, real_now

# 8. Detalles del lector
fl = m.page_lines("ROYALTY\nREF170\n2 FECHAS DISPONIBLES")
results.append("ROYALTY → REF170" in fl.values() and not any("FECHAS" in v for v in fl.values()))
print(("OK   " if results[-1] else "FALLA") + " lector: precio con su etiqueta y sin cupos")
results.append(m.buy_signals("Cómo comprar\nPreguntas", ["¿Cómo comprar?", "Iniciar sesión"])[0] == [])
print(("OK   " if results[-1] else "FALLA") + " lector: «Cómo comprar» del menú no cuenta como botón de compra")
results.append(m.tour_button({"status": "register", "url": REG}) == "REGÍSTRATE"
               and m.tour_button({"status": "onsale", "saleDate": "22 DIC"}) == "VENTA 22 DIC"
               and m.tour_button({"status": "tickets", "url": "x"}, "ousipass") == "OUSI PASS")
print(("OK   " if results[-1] else "FALLA") + " lector: botones como los muestra la página oficial")

print(f"\n{sum(results)}/{len(results)} pruebas bien")
sys.exit(0 if all(results) else 1)
