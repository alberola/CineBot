# 🎬 CineBot

Bot de Discord desarrollado en Python que publica recomendaciones
de películas y series utilizando la API de TMDB.

## 🚀 Características

- 5 películas y 5 series recomendadas cada viernes.
- Publicaciones en canales independientes.
- Póster, sinopsis, valoración y tráiler.
- Información sobre plataformas de streaming en España.
- Historial para evitar recomendaciones repetidas.
- Ejecución automática mediante GitHub Actions.

## ⚙️ Configuración

Añadir los siguientes secrets en GitHub Actions:

| Secret | Descripción |
|---|---|
| `TMDB_TOKEN` | Token de lectura de TMDB |
| `DISCORD_WEBHOOK_URL` | Webhook de películas |
| `DISCORD_SERIES_WEBHOOK_URL` | Webhook de series |

## 💻 Ejecución local

Requiere Python 3.10 o superior.

```bash
# Películas y series
python bot.py

# Solo películas
python bot.py --type movie

# Solo series
python bot.py --type tv
```

## 📅 Ejecución automática

Cada viernes a las 17:00 (Europe/Madrid), una tarea de Codex en la nube escribe la fecha en `.github/cinebot-run.txt` en `main` con el mensaje de commit `Codex - Publicar recomendaciones semanales`. GitHub Actions publica entonces las películas y series. La tarea usa el conector de GitHub y puede ejecutarse con el equipo apagado.

También se puede iniciar el workflow manualmente desde GitHub Actions.

Las preferencias pueden modificarse en `config.json`.

## 📚 Créditos

Datos e imágenes proporcionados por [TMDB](https://
