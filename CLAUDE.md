# Buscador de canales nuevos de YouTube (`niche_finder.py`)

Busca canales faceless **nuevos** (creados hace menos de 30 días) con la YouTube Data API v3 y los agrupa por nicho.
Se movió aquí desde `Desktop\analizadordecanales` (01-12-2026). Más detalle en `README.md`.

## Estado: PAUSADA
El 01-12-2026 el usuario pidió que dejara de buscar. La tarea de Windows **"Analizador de canales"** (10:00, lanza
`run_daily.bat`) está **desactivada**. No ejecutes búsquedas ni la reactives sin que el usuario lo pida.
Para reactivarla: `Enable-ScheduledTask -TaskName "Analizador de canales"`.

## Lo que quiere el usuario
- Solo **vídeos largos** (`--format long`): mínimo **500K vistas en 7 días**; "subiendo" a partir de **100K**.
- Shorts (`--format shorts`, `niches.txt`, `data/channels.json`) están en pausa.

## Uso
- Comandos: `run` (por defecto: buscar + medir + informe), `measure` (solo re-medir, ~2 unidades/canal),
  `report` (rehacer el informe, sin internet, 0 unidades).
- Opciones útiles: `--format long|shorts`, `--share`, `--reserve`, `--daily-budget`, `--abandoned-days`, `--no-open`,
  `--searches N`.
- Ejemplo: `python niche_finder.py --format long`

## Funcionamiento
- Rota las búsquedas de `niches_long.txt` (añadir nichos siempre **al final** para no perder la rotación).
- Canales guardados en `data/channels_long.json`; cuota en `data/quota.json`.
- Quita los canales que llevan 7 días sin subir (`--abandoned-days`).
- Gasta ~10.000 unidades/día menos **1.000 de reserva** para la extensión de Chrome CanalStats.
- Informe: `reports/long-channels.html` y `.csv`. Lanzado a mano, se abre en Chrome.
- En el escritorio, el acceso directo "Canales nuevos (vídeos largos)" abre el informe.

## Cuota de la API
10.000 unidades/día. `search` = 100; `channels`, `videos`, `playlistItems` = 1. Se resetea a las **09:00 (España)**.

## Archivos
- `.env` → `YT_API_KEY`. **Nunca muestres la clave.**
- `run_daily.bat` → ejecución diaria (solo vídeos largos). `run.bat` → ejecución manual.
- `logs/daily.log` → registro de la tarea diaria.
- `die-before-floor-5/` → **copia antigua** de la serie del usuario. La buena está en `Desktop\floor5` (tiene su
  propio chat): no la toques.
- `noentierros.mp4` → vídeo del usuario, no tocar.

## Límites del PC
Máximo 2 procesos pesados a la vez, siempre a prioridad baja (ver el CLAUDE.md global).
