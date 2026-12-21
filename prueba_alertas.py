"""
Prueba de las alertas sin internet ni envíos reales: simula cambios sobre el formato real de
cada fuente y comprueba qué mensaje saldría.  Uso:  python prueba_alertas.py
"""
import sys, re
sys.argv = [sys.argv[0], "--dry"]
import monitor as m

sent = []
m.send = lambda text, urgent=False, link=None: sent.append((urgent, text.splitlines()[0], link))
m.time.sleep = lambda s: None
m.send_photos = lambda imgs, caption, referer=None, link=None: imgs and sent.append(
    (False, f"[{len(imgs)} imagen(es)] " + caption.splitlines()[0], link))
S = {}          # estado general (páginas de evento que se siguen)
html = '<img src="assets/BannerTour_03.webp"><img src="assets/icon-x.svg"><img src="assets/cursor-tour.png">'

DATES = '''const tourDatesLATAM = [
  { "date": "FEB 12", "city": "BOGOTÁ, COLOMBIA", "venue": "El Corazón de Bogotá Arena", "status": "coming", labelStatus: "newdate" },
  { "date": "FEB 19", "city": "CARACAS, VENEZUELA", "venue": "Poliedro de Caracas", "status": "coming", labelStatus: "newdate" }
];
const tourDatesOUSIPASS = [
  { date: "SEP 11", city: "MIAMI, FL", url: "https://vip.porsimanananoestoy.com/event/x", labelStatus: "newtickets" }
];'''

def check(name, expected_urgent_count, expected_normal_count):
    urg = sum(1 for u, *_ in sent if u)
    nor = sum(1 for u, *_ in sent if not u)
    ok = (urg, nor) == (expected_urgent_count, expected_normal_count)
    print(("OK   " if ok else "FALLA") + f" {name}: {urg} urgentes, {nor} normales"
          + "".join(f"\n       {'!' if u else '-'} {t} | {l}" for u, t, l in sent))
    sent.clear()
    return ok

results = []
off = m.SOURCES[0]

# 1. Página oficial: línea base, sin cambios, luego Bogotá en preventa, luego Caracas en preventa
st = {"seen": [], "fails": 0, "warned": False, "baseline": False}
js = DATES
m.fetch_dates = lambda: (html, js)
m.check_dates(off, st, S); results.append(check("oficial: línea base no avisa", 0, 0))
m.check_dates(off, st, S); results.append(check("oficial: sin cambios no avisa", 0, 0))
js = DATES.replace('"BOGOTÁ, COLOMBIA", "venue": "El Corazón de Bogotá Arena", "status": "coming"',
                   '"BOGOTÁ, COLOMBIA", "venue": "El Corazón de Bogotá Arena", "status": "presale", "url": "https://x.co/bog"')
m.check_dates(off, st, S); results.append(check("oficial: Bogotá abre preventa = señal normal", 0, 1))
js = js.replace('"Poliedro de Caracas", "status": "coming"',
                '"Poliedro de Caracas", "status": "presale", "url": "https://maketicket.online/evento.html?id=omar"')
m.check_dates(off, st, S); results.append(check("oficial: Caracas en PREVENTA = ¡YA! x3", 3, 0))
js = js.replace('"Poliedro de Caracas"', '"Poliedro de Caracas (nuevo recinto)"')
m.check_dates(off, st, S); results.append(check("oficial: cambio posterior en Caracas = un aviso, no repite el ¡YA!", 1, 0))

st2 = {"seen": [], "fails": 0, "warned": False, "baseline": False}
js = DATES
m.check_dates(off, st2, S); sent.clear()
js = DATES.replace('"Poliedro de Caracas", "status": "coming", labelStatus: "newdate"',
                   '"Poliedro de Caracas", "status": "coming", labelStatus: "newvenue"')
m.check_dates(off, st2, S); results.append(check("oficial: Caracas cambia etiqueta sin enlace = aviso urgente único", 1, 0))
js = js.replace('"FEB 19", "city": "CARACAS, VENEZUELA"', '"FEB 20", "city": "CARACAS, VENEZUELA"')
m.check_dates(off, st2, S); results.append(check("oficial: Caracas cambia de día = un solo aviso urgente", 1, 0))

# 2. Boletera renderizada (MakeTicket): línea base, ruido, aparece el evento, cambia la cuenta regresiva
mk = next(s for s in m.SOURCES if s["name"] == "MakeTicket")
st = {"seen": [], "fails": 0, "warned": False, "baseline": False}
base_text = "Cartelera\nEl Cascanueces\nGod Save The Queen"
base_links = [("El Cascanueces", "https://maketicket.online/el-cascanueces.html")]
m.check_page(mk, st, base_text, base_links, S); results.append(check("boletera: línea base sin artista no avisa", 0, 0))
m.check_page(mk, st, base_text + "\nCena de Navidad", base_links + [("Cena", "https://maketicket.online/evento.html?id=cena")], S)
results.append(check("boletera: evento ajeno nuevo no avisa", 0, 0))
ev = [("⏳ QUEDAN 9 DÍAS\n19 FEB 2027\nOmar Courtz · Por Si Mañana No Estoy\nPoliedro",
       "https://maketicket.online/evento.html?id=omar-courtz-psmne&utm_source=ig")]
m.check_page(mk, st, base_text + "\nOmar Courtz · Por Si Mañana No Estoy", base_links + ev, S)
results.append(check("boletera: aparece Omar Courtz = ¡YA! x3", 3, 0))
ev2 = [(ev[0][0].replace("9 DÍAS", "8 DÍAS"), ev[0][1].replace("utm_source=ig", "utm_source=fb"))]
m.check_page(mk, st, base_text + "\nOmar Courtz · Por Si Mañana No Estoy", base_links + ev2, S)
results.append(check("boletera: cambia la cuenta regresiva o el utm = no repite", 0, 0))
m.check_page(mk, st, base_text + "\nOmar Courtz · Por Si Mañana No Estoy\nOmar Courtz · SEGUNDA FECHA 20 FEB",
             base_links + ev2 + [("Omar Courtz 20 feb", "https://maketicket.online/evento.html?id=omar-courtz-2")])
results.append(check("boletera: segunda fecha después = aviso normal, no ¡YA!", 0, 1))

# 3. API JSON (Ticketplate)
tp = next(s for s in m.SOURCES if s["name"] == "Ticketplate")
st = {"seen": [], "fails": 0, "warned": False, "baseline": False}
api = [("Gabo Ruiz 2026-12-20 Barquisimeto ||| {}", "https://ticketplate.com/gabo-ruiz")]
m.check_page(tp, st, "", api, S); results.append(check("API: línea base no avisa", 0, 0))
m.check_page(tp, st, "", api + [('Omar Courtz - Por Si Mañana No Estoy 2027-02-19 Caracas ||| {"artists":[{"name":"Omar Courtz"}]}',
                                 "https://ticketplate.com/omar-courtz-2702192000")], S)
results.append(check("API: aparece Omar Courtz = ¡YA! x3", 3, 0))

# 4. Tienda VIP: un evento de otra ciudad no avisa; uno de Caracas sí
vip = next(s for s in m.SOURCES if s["name"].startswith("Tienda VIP"))
st = {"seen": [], "fails": 0, "warned": False, "baseline": False}
m.check_page(vip, st, "VIP Experiences " * 10, []); sent.clear()
m.check_page(vip, st, "VIP Experiences " * 10, [("Ousi Pass - Bogotá", "https://vip.porsimanananoestoy.com/event/bogota-1")])
results.append(check("VIP: Ousi Pass de otra ciudad no avisa", 0, 0))
m.check_page(vip, st, "VIP Experiences " * 10, [("Ousi Pass - Caracas, Venezuela", "https://vip.porsimanananoestoy.com/event/caracas-1")])
results.append(check("VIP: Ousi Pass de Caracas = ¡YA! x3", 3, 0))

# 5. Bloqueos: 5 fallas seguidas = un solo aviso; al volver = aviso de recuperación
st = {"seen": [], "fails": 0, "warned": False, "baseline": True}
for _ in range(7):
    m.mark_fail(mk, st, "HTTP 403", first_cycle=False)
results.append(check("bloqueo: 7 fallas = un solo aviso", 0, 1))
m.mark_ok(mk, st); results.append(check("bloqueo: vuelve a cargar = aviso de recuperación", 0, 1))

# 6. Páginas de evento que se siguen: precios, mapa, fechas e imágenes
tracked = S.get("tracked", {})
results.append(check("seguimiento: se siguen el enlace oficial y los eventos nuevos de las boleteras", 0, 0)
               if {"https://maketicket.online/evento.html?id=omar",
                   "https://maketicket.online/evento.html?id=omar-courtz-psmne",
                   "https://ticketplate.com/omar-courtz-2702192000"} <= set(tracked) else
               (print("FALLA seguimiento:", sorted(tracked)) or False))
url = "https://maketicket.online/evento.html?id=omar-courtz-psmne"
tr = {"source": "MakeTicket", "lines": [], "imgs": [], "baseline": False, "fails": 0}
page = ("Omar Courtz · Por Si Mañana No Estoy\nViernes 19 de febrero 2027 · Puertas 6:00 pm\nPoliedro de Caracas\n"
        "PREVENTA PRÓXIMAMENTE\nQuedan 9 días\n09 : 12 : 33\nInicio\nNosotros")
m.check_tracked_page(url, tr, page, ["https://cdn.x/afiche.jpg"])
results.append(check("evento: primera visita = resumen + afiche", 0, 2))
m.check_tracked_page(url, tr, page.replace("Quedan 9 días", "Quedan 8 días").replace("09 : 12 : 33", "08 : 59 : 01"),
                     ["https://cdn.x/afiche.jpg"])
results.append(check("evento: solo cambia la cuenta regresiva = no avisa", 0, 0))
page2 = page + "\nZona VIP: $120\nZona General: $45\nPreventa: lunes 5 de enero 10:00 am"
m.check_tracked_page(url, tr, page2, ["https://cdn.x/afiche.jpg", "https://cdn.x/mapa-poliedro.png"])
results.append(check("evento: salen precios, fecha de preventa y mapa = texto nuevo + imagen nueva", 0, 2))
m.check_tracked_page(url, tr, page2 + "\nZona VIP: AGOTADO", ["https://cdn.x/afiche.jpg", "https://cdn.x/mapa-poliedro.png"])
results.append(check("evento: se agota una zona = aviso", 0, 1))

# 7. Imagen nueva en la página oficial de la gira (afiche con fecha de venta, por ejemplo)
html = html + '<img src="assets/Caracas-preventa.webp">'
m.check_dates(off, st2, S)
results.append(check("oficial: imagen nueva en la página = se manda la imagen", 0, 1))
html = html + "<section><h2>VENEZUELA: PREVENTA EXCLUSIVA PARA OUSI FANS</h2></section>"
m.check_dates(off, st2, S)
results.append(check("oficial: texto nuevo en la página (no solo fechas) = aviso", 0, 1))

# 8. Formato real de MakeTicket: la etiqueta en una línea y el precio en la siguiente
tr = {"source": "MakeTicket", "lines": [], "imgs": [], "baseline": False, "fails": 0}
real = ("PRECIOS\nCategorías y precios\nROYALTY\nREF165\nBOHEMIAN\nREF132\n2 FECHAS DISPONIBLES\n"
        "Caracas\n19 FEB 2027 · POLIEDRO DE CARACAS · 8:00 PM\nVENTAS EN PAUSA")
m.check_tracked_page(url, tr, real, []); sent.clear()
m.check_tracked_page(url, tr, real.replace("REF165", "REF170").replace("VENTAS EN PAUSA", "COMPRAR"), [])
nuevo = [t for _, t, _ in sent]
results.append(check("evento real: cambia un precio y se abre la venta = un aviso", 0, 1))
m.check_tracked_page(url, tr, real.replace("2 FECHAS", "3 FECHAS"), [])
results.append(check("evento real: el número de fechas disponibles no cuenta como novedad", 0, 0))
fl = m.page_lines(real.replace("REF165", "REF170"))
results.append(check("evento real: el precio llega con su etiqueta (ROYALTY → REF170)", 0, 0)
               if "ROYALTY → REF170" in fl.values() else (print("FALLA etiqueta:", list(fl.values())) or False))

print(f"\n{sum(results)}/{len(results)} pruebas bien")
sys.exit(0 if all(results) else 1)
