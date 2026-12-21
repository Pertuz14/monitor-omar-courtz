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
m.fetch_dates = lambda: js
m.check_dates(off, st); results.append(check("oficial: línea base no avisa", 0, 0))
m.check_dates(off, st); results.append(check("oficial: sin cambios no avisa", 0, 0))
js = DATES.replace('"BOGOTÁ, COLOMBIA", "venue": "El Corazón de Bogotá Arena", "status": "coming"',
                   '"BOGOTÁ, COLOMBIA", "venue": "El Corazón de Bogotá Arena", "status": "presale", "url": "https://x.co/bog"')
m.check_dates(off, st); results.append(check("oficial: Bogotá abre preventa = señal normal", 0, 1))
js = js.replace('"Poliedro de Caracas", "status": "coming"',
                '"Poliedro de Caracas", "status": "presale", "url": "https://maketicket.online/evento.html?id=omar"')
m.check_dates(off, st); results.append(check("oficial: Caracas en PREVENTA = ¡YA! x3", 3, 0))
js = js.replace('"Poliedro de Caracas"', '"Poliedro de Caracas (nuevo recinto)"')
m.check_dates(off, st); results.append(check("oficial: cambio posterior en Caracas = un aviso, no repite el ¡YA!", 1, 0))

st2 = {"seen": [], "fails": 0, "warned": False, "baseline": False}
js = DATES
m.check_dates(off, st2); sent.clear()
js = DATES.replace('"Poliedro de Caracas", "status": "coming", labelStatus: "newdate"',
                   '"Poliedro de Caracas", "status": "coming", labelStatus: "newvenue"')
m.check_dates(off, st2); results.append(check("oficial: Caracas cambia etiqueta sin enlace = aviso urgente único", 1, 0))
js = js.replace('"FEB 19", "city": "CARACAS, VENEZUELA"', '"FEB 20", "city": "CARACAS, VENEZUELA"')
m.check_dates(off, st2); results.append(check("oficial: Caracas cambia de día = un solo aviso urgente", 1, 0))

# 2. Boletera renderizada (MakeTicket): línea base, ruido, aparece el evento, cambia la cuenta regresiva
mk = next(s for s in m.SOURCES if s["name"] == "MakeTicket")
st = {"seen": [], "fails": 0, "warned": False, "baseline": False}
base_text = "Cartelera\nEl Cascanueces\nGod Save The Queen"
base_links = [("El Cascanueces", "https://maketicket.online/el-cascanueces.html")]
m.check_page(mk, st, base_text, base_links); results.append(check("boletera: línea base sin artista no avisa", 0, 0))
m.check_page(mk, st, base_text + "\nCena de Navidad", base_links + [("Cena", "https://maketicket.online/evento.html?id=cena")])
results.append(check("boletera: evento ajeno nuevo no avisa", 0, 0))
ev = [("⏳ QUEDAN 9 DÍAS\n19 FEB 2027\nOmar Courtz · Por Si Mañana No Estoy\nPoliedro",
       "https://maketicket.online/evento.html?id=omar-courtz-psmne&utm_source=ig")]
m.check_page(mk, st, base_text + "\nOmar Courtz · Por Si Mañana No Estoy", base_links + ev)
results.append(check("boletera: aparece Omar Courtz = ¡YA! x3", 3, 0))
ev2 = [(ev[0][0].replace("9 DÍAS", "8 DÍAS"), ev[0][1].replace("utm_source=ig", "utm_source=fb"))]
m.check_page(mk, st, base_text + "\nOmar Courtz · Por Si Mañana No Estoy", base_links + ev2)
results.append(check("boletera: cambia la cuenta regresiva o el utm = no repite", 0, 0))
m.check_page(mk, st, base_text + "\nOmar Courtz · Por Si Mañana No Estoy\nOmar Courtz · SEGUNDA FECHA 20 FEB",
             base_links + ev2 + [("Omar Courtz 20 feb", "https://maketicket.online/evento.html?id=omar-courtz-2")])
results.append(check("boletera: segunda fecha después = aviso normal, no ¡YA!", 0, 1))

# 3. API JSON (Ticketplate)
tp = next(s for s in m.SOURCES if s["name"] == "Ticketplate")
st = {"seen": [], "fails": 0, "warned": False, "baseline": False}
api = [("Gabo Ruiz 2026-12-20 Barquisimeto ||| {}", "https://ticketplate.com/gabo-ruiz")]
m.check_page(tp, st, "", api); results.append(check("API: línea base no avisa", 0, 0))
m.check_page(tp, st, "", api + [('Omar Courtz - Por Si Mañana No Estoy 2027-02-19 Caracas ||| {"artists":[{"name":"Omar Courtz"}]}',
                                 "https://ticketplate.com/omar-courtz-2702192000")])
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

print(f"\n{sum(results)}/{len(results)} pruebas bien")
sys.exit(0 if all(results) else 1)
