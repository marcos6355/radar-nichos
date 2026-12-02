# Radar de nichos (vídeos de más de 4 minutos)

Buscador y rastreador de canales outlier: web local sobre SQLite.

**Arrancar:** doble clic en `iniciar.bat` (instala lo que falte y abre http://127.0.0.1:8765). Cerrar la ventana lo para.

## El panel
- **Inicio:** nichos con más oportunidad, mejores outliers de la semana y lo que más rápido sube.
- **Nichos:** ranking de 0 a 100 (50 % canales nuevos que consiguen un outlier, 30 % visitas medianas, 20 % visitas por
  hora de lo publicado en el último mes; solo nichos con 5 canales o más).
- **Vídeos outlier** y **Canales:** con selector de nicho arriba y "Más filtros".
- **Buscar** (manual o con IA) y **Ajustes** (reglas, etiquetas, IA, descartados antiguos).

El acceso directo "Radar de nichos" del escritorio lo abre en Google Chrome. Si abres la dirección desde un enlace,
Windows usa tu navegador predeterminado.

## Qué hace
- **Descubrir (sin cuota):** `yt-dlp` en modo plano busca tus keywords (`ytsearch50:`) y revisa la pestaña `/videos` de
  los canales en seguimiento. Nunca descarga vídeo ni audio. Pausas de 1,5-3 s y caché de 24 h.
- **Verificar (API oficial):** `videos.list` y `channels.list` en lotes de 50. Solo se guardan vídeos de **más de 240 s**.
  No se usa `search.list`. Contador de cuota arriba (compartido con `niche_finder.py`; se reservan 1.000 unidades).
- **Actualizar:** al abrir el panel si han pasado más de 24 h, o con "Actualizar radar". Se puede detener.

## Nichos
Una lista general de unos 30 nichos (Finanzas y negocios, Ciencia y espacio, Psicología y desarrollo, Historia…, más
"Otros"). La frase con la que buscas **nunca** se convierte en nombre de nicho. Con el Modo IA, Gemini elige también
de esa lista y pone el detalle en el subnicho. Al arrancar, los canales con un nombre que no sea de la lista se
reclasifican (lo editado a mano no se toca). El desplegable solo muestra nichos con vídeos y cuántos canales tienen.
Para añadir un nicho: una entrada en `NICHES` de `radar/niches.py`.

## Filtros y RPM estimado
- **Visitas del vídeo ≥** (por defecto 20.000; "Limpiar" vuelve a ese valor, vacío = sin mínimo) y **Edad del canal**
  con mínimo y máximo en días o en meses, siempre a la vista arriba.
- **RPM estimado** = dólares por cada 1.000 visitas con anuncios. Es **orientativo**: sale de la IA o de lo que pongas a
  mano y, si no hay, del típico de su nicho (`RPM_BY_NICHE` en `radar/niches.py`: Bajo $1-3, Medio $3-8, Alto $8-20,
  pensado para vídeos largos con público de países de renta alta; en español sale menos).
- **Ingresos est.** de cada vídeo = visitas / 1.000 x RPM (un rango). No son datos reales de ningún canal.

## Estados automáticos (reglas editables en el panel)
- **En seguimiento:** canal de <= 180 días con un outlier o un vídeo de >= 25.000 visitas, o un pico de crecimiento.
- **Outlier:** al menos **10.000 visitas** y >= 3x la media del canal **o** >= 3x sus suscriptores.
- **Archivados:** más de 500.000 suscriptores, más de 2 años sin outliers, o 14 días en radar sin crecer.
- Lo que fijes o descartes a mano (📌) no cambia solo. Un canal que ya está en seguimiento se queda aunque endurezcas
  las reglas de entrada (sí sale si supera los límites de archivo).

## Métricas
"+24h / +48h / +7d", "+Subs" y el VPH necesitan mediciones separadas en el tiempo: salen vacías (VPH en gris = media
desde la publicación) hasta que haya historial. YouTube redondea los suscriptores a 3 cifras.

## IA (opcional)
Interruptor "Modo IA", apagado por defecto. Usa `GEMINI_API_KEY` de `.env`; modelo en `GEMINI_MODEL`
(por defecto `gemini-3.5-flash-lite`). Clasifica en lotes de 25 con 4 s de pausa. A Gemini se envían nombre,
250 caracteres de descripción y 5 títulos por canal. Lo editado a mano queda bloqueado.

## Datos
- `data/radar.db`. La primera vez importa `data/channels_long.json` (y `channels.json` como "Archivados: solo Shorts")
  sin modificar esos archivos. Copia previa en `backups/`.
- Cambios de esquema: añadir un script al final de `MIGRATIONS` en `radar/db.py`.
- Pruebas: `python -m unittest discover -s tests -t .` (sin red).

---

# Herramienta anterior (`niche_finder.py`, sigue funcionando)

## New Channel Finder: viral faceless Shorts niches

Finds **new channels** (created within the last 30 days) whose Shorts **uploaded in the last 7 days have 10M+ views
combined**, checks whether they're **faceless**, and groups them by niche.

## How it gets more results every day
The free YouTube key allows only ~100 searches a day, so the tool doesn't try to search everything at once:

1. **Every new channel it finds is saved** in `data/channels.json`, even ones that don't hit 10M yet.
2. **Each run searches the next batch** of niches × countries (66 niches × 10 countries = 660 combinations).
   It picks up where it left off, and searches that failed are retried first on the next run.
3. **Every run re-measures ALL saved channels.** That's cheap (~2 quota units per channel), so a channel with 3M today
   shows up as soon as it passes 10M.

Run it once a day and the list grows, after a week you're tracking hundreds of new channels.

## Setup (already done on this PC)
1. YouTube API key in a file named `.env`: `YT_API_KEY=...`
2. Face check: `pip install "opencv-python<5"` (OpenCV 5 removed the face detector)

## Two finders: Shorts and long videos
| | Shorts (default) | Long videos (`--format long`) |
|---|---|---|
| Counts | videos of 3 min or less | videos longer than 3 min |
| Needs in 7 days | 10M+ views | 500K+ views |
| "Rising" from | 1M | 100K |
| Niches | `niches.txt` | `niches_long.txt` (each searched for 4–20 min and 20+ min videos) |
| Saved channels | `data/channels.json` | `data/channels_long.json` |
| Page | `reports/new-channels.html` | `reports/long-channels.html` |

Both pages link to each other at the top.

**Daily task** (`run_daily.bat`, 10:00 or as soon as the PC is on): Shorts first with half of the usable quota,
then long videos with what is left. Both share the same quota counter (`data/quota.json`).

## Run it by hand
| Command | What it does | Quota |
|---|---|---|
| `python niche_finder.py` | Shorts: search + measure + report | all usable quota left |
| `python niche_finder.py --format long` | same for long videos | all usable quota left |
| `python niche_finder.py measure` (add `--format long` for long) | only re-measure saved channels | ~2 per channel |
| `python niche_finder.py report` (add `--format long` for long) | rebuild the page, no internet | 0 |

The page opens when the run finishes. It has one tab per niche, view buttons (e.g. 1M+ rising / 10M+ / 25M+ … for
Shorts, 100K+ / 500K+ / 1M+ … for long videos), channel age ≤ 7 / 14 / 30 days, and faceless only.
The `.csv` next to each page has the channels above the minimum as a spreadsheet.

Useful options: `--searches 20` (fewer searches, less quota), `--min-views 5000000`, `--max-channel-age 60`,
`--regions ,US,GB` (rotation countries; the empty first entry = worldwide).
Add niches at the **end** of `niches.txt` so the rotation keeps its place.

## Quota
10,000 units/day per key, reset at midnight Pacific time (09:00 Spain). A search costs 100; everything else costs 1.
If the quota runs out mid-run, what was found so far is kept. YouTube sometimes answers "too many requests"
(HTTP 429); the tool waits, skips, and retries those searches next run.

## How it decides
- **New channel** = the channel's creation date on YouTube is within the last 30 days.
- **10M in 7 days** = total current views of the channel's Shorts (videos of 3 minutes or less) **uploaded** in the
  last 7 days. YouTube's API has no per-day views, so views that older uploads got this week aren't counted.
- **Faceless** = faces in at most 20% of the top Shorts thumbnails → "yes", at most 50% → "maybe". It's an estimate,
  so check the channel yourself.
- **Niche** = the search that first found the channel, plus the most common words in its titles.

## En Linux
1. Descarga el repo (ZIP desde GitHub o `git clone`) y entra en la carpeta.
2. Crea el archivo `.env` con tus claves (`YT_API_KEY=...` y `GEMINI_API_KEY=...`); no va en git.
3. Si quieres tus datos de siempre, copia a mano la carpeta `data/` (la base de datos `radar.db`); si no, empieza de cero.
4. `bash setup.sh` (una vez) y luego `bash iniciar.sh` cada vez que lo quieras abrir.
5. Pasada diaria automática: `run_daily.sh` con `crontab -e` (ver el propio archivo).
