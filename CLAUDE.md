# Monitor de preventa: Omar Courtz en Venezuela

Proyecto personal. Objetivo: enterarse **lo antes posible** de la
preventa o venta del concierto de Omar Courtz («Ousi») en Caracas, gira «Por Si Mañana No Estoy» 2027,
con aviso al teléfono **solo** cuando hay un cambio importante.

## Lo que se sabe (al 21-dic-2026, comprobado en vivo)
- **Página oficial** (ousioficial.com/tourdates): 19-feb-2027 · CARACAS, VENEZUELA · Poliedro de Caracas.
  Desde el 21-dic, 1 pm: botón **REGÍSTRATE** → `ousioficial.com/registro-tour` (formulario de Tally «Ousi -
  Registro Tour 2027»: nombre, apellido, país, correo, teléfono). **No es venta.**
  Las fechas salen de un archivo liviano, `tourdates/js/dates.js`; el mismo archivo trae la función que dibuja
  el botón (`createTourAction`), así que el monitor muestra exactamente lo que ve un visitante:
  | `status` | Botón en la página | Qué significa |
  |---|---|---|
  | `coming` | COMING SOON | nada todavía |
  | `register` + `url` | REGÍSTRATE | formulario de registro, no se compra |
  | `onsale` + `saleDate` | VENTA 22 DIC | anuncia el día en que abre la venta |
  | `presale` / `tickets` sin `url` | PRE-SALE / TICKETS (sin enlace) | la venta está por abrir |
  | `presale` / `tickets` con `url` | PRE-SALE / TICKETS / OUSI PASS | **venta abierta** |
  | `soldout` | SOLD OUT | agotado |
  Etiquetas (`labelStatus`): NEW DATE, NEW VENUE, NEW TICKETS, LOW TICKETS, SOLD OUT.
- **Ousi Pass (VIP)**: se vende en `vip.porsimanananoestoy.com` (tienda vivenu de TiX.BY LLC; contacto
  info@odentertainmentinc.com). O sea, porsimanananoestoy.com **sí es oficial** (la raíz está vacía; lo útil es `vip.`).
  El Ousi Pass es un complemento: también hace falta el boleto del concierto. Hoy no tiene eventos publicados.
- La prensa confirmó el 20-dic-2026 que Venezuela está en la segunda etapa de la gira. Sin precios, mapa ni enlace todavía.
- Gira 2025: productora PPP Music Venezuela (@pppmusicvzla), info en @blacklive.vzla; venta por MakeTicket,
  Kreatickets, Ticketplate y MDTicket. La primera preventa se agotó muy rápido.
- Antes de Caracas van CDMX (15-ene), Monterrey (22-ene), Bogotá (12-feb) y Medellín (13-feb). El 21-dic:
  CDMX pasó a TICKETS (Ticketmaster México); Monterrey, Bogotá y Medellín a «VENTA 22 DIC»; Santiago, Buenos
  Aires y Santo Domingo a REGÍSTRATE, igual que Caracas; Asunción salió de la lista.

## Fuentes que vigila el script
| Fuente | Cómo se lee | Cada cuánto | Qué dispara alerta |
|---|---|---|---|
| Página oficial (`dates.js` + su HTML) | HTTP directo, sin caché | 30 s de día · 60 s de madrugada | Caracas con botón PRE-SALE/TICKETS **con enlace** → **¡YA!**; cualquier otro cambio en Caracas → aviso con antes → ahora y qué significa; otras ciudades → 🔔 resumen; texto o imagen nueva → 🆕 / 🖼️ |
| **Páginas del evento** (se agregan solas) | Navegador, con imágenes e iframes | 2 min · 5 min | Ver «Seguimiento del evento» abajo |
| Tienda VIP (vip.porsimanananoestoy.com) | Navegador (Playwright) | 2 min · 5 min | Aparece un evento de Caracas/Venezuela → abre su página y confirma si vende |
| MakeTicket (maketicket.online) | Navegador | 2 min · 5 min | Aparece Omar Courtz / Ousi / «Por si mañana no estoy» → abre su página: **¡YA!** solo si tiene botón de compra |
| Kreatickets (ventas.kreatickets.com/venta/eventList) | Navegador | 2 min · 5 min | Igual |
| MDTicket (mdticket.com/tienda) | Navegador | 2 min · 5 min | Igual (estaba en 2025 y no lo vigilaba la versión anterior) |
| Ticketplate | API pública `get.ticketplate.com` (todas las páginas + destacados de VE) | 2 min · 5 min | Igual |
| MiTickera | API pública `portal.mitickera.com/shows/web-search` | 2 min · 5 min | Igual |
| Bandsintown | Navegador, solo enlaces de eventos | 10 min | Evento en Caracas/Venezuela → 🔔. Si no carga, no avisa: se cuenta en el resumen de las 8 am (`quiet_fails`) |
| Google News (2 búsquedas, últimos 7 días) | RSS | 10 min | Noticia de Venezuela con datos de venta → 🔔; el resto va al resumen de las 8 am |

**Vigilancia manual** (no se pueden automatizar o no conviene):
- **Ticketmundo** y **Passline**: tienen la verificación anti-bots de Cloudflare; el monitor no intenta
  saltársela. Ticketmundo también vende por la app Yummy Rides (con fila virtual).
- Instagram: @omarcourtz, @pppmusicvzla, @blacklive.vzla, @maketicket.ve, @casacreativave (activar notificaciones).
- Registro de fans en fans.ousioficial.com (ahí suelen llegar los códigos de preventa) y grupos de fans.

## Alertas
Formato (como el registro diario de Gemini de Rumbo a la U): primera línea «CAMBIO en [qué] ([resumen])»,
luego **Qué cambió** (`Botón: COMING SOON → REGÍSTRATE`, `ROYALTY: REF165 → REF170`, «Nuevo: …»,
«Ya no aparece: …»), **Qué significa** y el enlace.
- **🚨🚨 ¡YA! ENTRA AHORA** (3 veces seguidas; es lo único que hace sonar la alarma de MacroDroid):
  solo cuando **se puede comprar**: Caracas con botón PRE-SALE/TICKETS/OUSI PASS **con enlace** en la página
  oficial (una vez la preventa y otra la venta general), o una página de evento con **botón de compra**
  («Comprar», «Añadir al carrito», «Seleccionar asientos»…) sin «Próximamente» ni «Ventas en pausa».
  **El día de la venta** suena también, una vez por boletera, si muestra una fila virtual o si la página del evento
  deja de abrir (2 fallas seguidas), mientras la página oficial no tenga el enlace. Lo que ya decía «fila virtual»
  antes de ese día (p. ej. en la ayuda) no cuenta.
- **Si Telegram falla**, el mensaje queda en `pending` (`state.json`) y se reintenta en cada vuelta, primero las
  alarmas, hasta que llegue; dice a qué hora era.
- **⏰ Recordatorios** el día anterior a las 6 pm y la mañana de la venta a las 7 am. La fecha sale solo del botón
  «VENTA …» de Caracas en la página oficial (`sale_day`); si la anuncian solo en Instagram, no hay recordatorio.
- **Aviso importante sin alarma** (prioridad alta en ntfy): 📝 registro abierto · 📅 anunciaron la fecha de venta ·
  ⏳ botón de venta sin enlace (está por abrir) · ⛔ agotado · ⚠️ cambió fecha, recinto o etiqueta, o desapareció ·
  🟠 Omar Courtz apareció en una boletera pero sin botón de compra, con señales mezcladas o sin poder abrir la página.
- **🆕 / 🖼️** Cambios en la página del evento (precios, zonas, mapa, fechas) y texto o imágenes nuevas en la oficial.
- **🔔** Resumen de las demás ciudades de la gira (señal de lo que viene), Bandsintown; **📰** noticia con datos de venta.
- **⚠️ / ✅** Una fuente lleva 5 revisiones seguidas sin cargar (aviso único) y cuando vuelve.
- **🟢 / 🟡 Todos los días a las 8 am** (Caracas): «21-dic · Sin cambios» o «N cambio(s)» con la lista, el botón
  actual de Caracas y qué significa, revisiones hechas, fuentes que no cargan y noticias sin datos de venta.
  **Si un día no llega, algo falló**: revisar la pestaña Actions del repositorio.
- La primera vuelta solo guarda la línea base y manda «✅ Monitor activo» con el estado de cada fuente.
  Si alguna boletera ya muestra algo de Omar Courtz al empezar (p. ej. un evento de 2025), lo dice con ℹ️.

### Seguimiento del evento (cualquier información nueva, con imágenes)
Apenas aparece la página del evento (un enlace nuevo de Omar Courtz en una boletera, un evento VIP de Caracas o el
enlace de compra de la página oficial), el monitor la **sigue** en cada vuelta:
- **📋 Primera visita**: manda lo que trae (fecha, hora, puertas, recinto, zonas y precios) y sus imágenes grandes
  (afiche, mapa del recinto, tabla de precios) como fotos en Telegram.
- **🟠 / 🚨 Si llegó desde una boletera**, esa primera visita decide: con botón de compra → ¡YA!; sin él → 🟠
  «todavía SIN venta abierta» (y la alarma suena cuando aparezca el botón).
- **🆕 Después**: qué cambió, con antes → ahora (`💲 ROYALTY: REF165 → REF170`, `🎟️ VENTAS EN PAUSA → COMPRAR`,
  `⛔ Nuevo: ROYALTY: AGOTADO`, `✖️ Ya no aparece: …`) y el tema en la primera línea (precios, zonas o mapa,
  fechas u horas, venta, agotado). Cada imagen nueva va como foto (si el archivo se llama «mapa» o «precios», lo dice).
- Lee también el texto de los iframes (el formulario de registro está dentro de uno).
- Ignora lo que cambia solo: cuentas regresivas, cupos y «N fechas disponibles».
- Si la página deja de cargar 5 veces (fila virtual, bloqueo), avisa para revisarla a mano.
- Para seguir una página a mano: `python monitor.py https://…` (se guarda en `state.json`).
- Probado con una página real de MakeTicket: trae el afiche, el mapa y los precios por zona.

### Cómo evita falsas alarmas
- Guarda solo las líneas y enlaces que mencionan al artista (o Caracas, según la fuente), no la página entera.
- Los enlaces se comparan sin parámetros de seguimiento (`utm_…`), y las cuentas regresivas («quedan 3 días»)
  no cuentan como novedad.
- Cada fuente tiene su propia línea base: agregar una fuente nueva no dispara alertas viejas.
- Bandsintown y la tienda VIP se leen solo por enlaces de eventos (Bandsintown muestra la ciudad del visitante).
- Las noticias viejas que Google vuelve a mostrar se ignoran (solo cuentan las de las últimas 72 h).

## Archivos
- `monitor.py`: el monitor. `python monitor.py --once --dry` hace una vuelta sin enviar nada;
  `--test-alert` manda una alerta de prueba de ¡YA!.
- `prueba_alertas.py`: 51 pruebas sin internet que cuentan aparte las alarmas y los avisos y revisan el texto
  (el caso real del 21-dic, fecha de venta, PRE-SALE sin y con enlace, boletera sin y con botón de compra,
  precios con antes → ahora, bloqueos…). Correr después de cualquier cambio: `python prueba_alertas.py`.
- `.github/workflows/monitor.yml`: GitHub Actions. Turnos de ~5h40m en cadena: al terminar, cada turno lanza
  el siguiente (`gh workflow run`, permiso `actions: write`). El cron cada 30 min queda solo de respaldo
  (el 21-dic GitHub tardó unas 9 horas en empezar a correrlo). Si un turno se cae en menos de 20 min no encadena (evita un bucle
  de errores) y avisa por Telegram. Hueco de 1-3 min cada ~6 h mientras arranca el siguiente turno.
  Para apagarlo: Actions → Monitor Omar Courtz → «…» → Disable workflow.
  «Run workflow» con la casilla «prueba» marcada manda solo la alerta de prueba.
- `state.json`: lo crea el monitor; se guarda en el repo solo cuando cambia algo importante (no cada 2 min).
- `macrodroid.md`: la macro del teléfono.

## Estado (21-dic-2026, 3:07 am)
**En marcha en GitHub Actions** (repo público `Pertuz14/monitor-omar-courtz`). Avisa por el bot de siempre en un
**grupo de Telegram aparte** («Omar Courtz alertas», solo con el bot), para no mezclar con el chat del negocio.
Alerta de prueba enviada sin errores. Primera vuelta desde GitHub: cargan 8 de 9 fuentes; Bandsintown no cargó
la primera vez (si sigue, llegará un ⚠️ y es la de menos valor). Macros de MacroDroid (alarma y detener) instaladas en la tablet y en el teléfono, y probadas con la alerta
de prueba el 21-dic: suena, habla y se apaga con bajar volumen. 

## Puesta en marcha
1. **Telegram**: el bot (token) va en `TELEGRAM_TOKEN` y el número del grupo en `TELEGRAM_CHAT_ID`. El bot tiene
   que estar agregado como **miembro del grupo** (no basta como contacto). `poner-secretos.ps1` (fuera del repo)
   pide los dos, prueba que el bot pueda escribir en el grupo y los guarda en GitHub.
2. **(Opcional, recomendado) ntfy**: instalar la app ntfy, suscribirse a un tema con nombre raro
   (p. ej. `ousi-k3v9-7x92`) y permitirle saltarse «No molestar» para prioridad máxima.
3. **Repositorio PÚBLICO en GitHub** (los minutos de Actions son gratis e ilimitados solo en repos públicos;
   en uno privado 24/7 gastaría ~43.000 min/mes y el plan gratis trae 2.000). No contiene secretos.
4. Settings → Secrets and variables → Actions: `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` (uno o varios separados por
   coma) y, si se usa, `NTFY_TOPIC`.
5. Actions → «Monitor Omar Courtz» → Run workflow con «prueba» marcada: debe sonar el ¡YA! de prueba.
   Luego Run workflow sin marcar: debe llegar «✅ Monitor activo».
6. **MacroDroid**: importar la macro (ver `macrodroid.md`) para que la alerta suene como alarma.

## Riesgos conocidos
- **Desde GitHub las páginas se ven desde EE. UU.** (IP de centro de datos). En la PC cargaron las 9
  fuentes automáticas; en GitHub alguna podría bloquear. El mensaje «✅ Monitor activo» dice cuáles cargan.
- **Reglas de GitHub Actions**: prohíben usos que carguen sus servidores de forma desproporcionada. Un monitor
  liviano por ~2 meses es un uso común, pero si GitHub desactivara el workflow, el plan B es correrlo en la
  PC: `.venv\Scripts\python monitor.py` (mismas variables de entorno).
- GitHub desactiva los cron tras 60 días sin actividad en el repo; los commits del propio monitor cuentan
  como actividad y el concierto es en 60 días.
- Si la página oficial cambia de formato (deja de usar `dates.js`), el monitor avisa tras 5 fallas seguidas.

## Historial
- 20/21-dic-2026: primera versión (en otra conversación), probada solo con páginas simuladas.
- 21-dic-2026: revisión completa contra los sitios reales. Cambios: página oficial leída desde `dates.js`
  (estado exacto y enlace, cada 30 s); tienda VIP oficial agregada; MDTicket agregado; Ticketplate y MiTickera
  por su API; Passline y Ticketmundo pasan a manual (Cloudflare); noticias filtradas por fecha y resumen
  diario; línea base por fuente; ¡YA! una sola vez por fuente; commits solo cuando cambia algo; ntfy abre
  el enlace al tocar; varios chats de Telegram; alerta de prueba; 18 pruebas automáticas; macro de MacroDroid.
- 21-dic-2026 (2): seguimiento de la página del evento con cualquier dato nuevo e imágenes (fotos en Telegram);
  texto e imágenes nuevas de la página oficial; 28 pruebas. Avisos a un grupo de Telegram aparte con el bot de
  siempre (`poner-secretos.ps1`, fuera del repo, guarda el token y el número del grupo como secretos).
- 21-dic-2026 (3): el primer turno terminó a las 8:47 am y no siguió ninguno: GitHub nunca disparó el cron.
  Hueco sin vigilancia de 8:47 a 11:16 am (Caracas). Arreglo: cada turno lanza el siguiente; aviso si se cae.
  El «Sigo vigilando» de ese día salió a las 11:20 am al relanzarlo.
- 21-dic-2026 (4): **falsa alarma a la 1 pm**: Caracas pasó a REGÍSTRATE (formulario) y el monitor sonó el ¡YA!
  porque trataba cualquier enlace como venta. Arreglo: el botón se interpreta igual que la página
  (`createTourAction`); alarma solo con botón de compra con enlace; las boleteras se confirman abriendo la página
  del evento; todos los avisos dicen qué cambió (antes → ahora) y qué significa; resumen diario con los cambios.
- 23-dic-2026: Bandsintown ya no manda «no carga» / «volvió a cargar» (fallaba a ratos); sus fallas salen en
  el resumen de las 8 am. Reintento de mensajes si Telegram falla, recordatorios de la fecha de venta y alarma por
  fila virtual ese día. 51 pruebas.
