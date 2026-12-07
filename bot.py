"""Recomendaciones de TMDB para Discord. Python 3.10+, sin dependencias."""
import argparse
import json
import logging
import os
import random
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
API = "https://api.themoviedb.org/3"
IMAGE = "https://image.tmdb.org/t/p/w500"
NOTICE = "This product uses the TMDB API but is not endorsed or certified by TMDB."


class BotError(Exception):
    pass


def load_env():
    """Carga opcional de .env local; las variables reales tienen prioridad."""
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.lstrip().startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def request_json(url, *, service, headers=None, payload=None):
    """No imprime URLs ni cabeceras: contienen credenciales."""
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Accept": "application/json", "User-Agent": "CineBot/1.0", **(headers or {})}
    if data is not None:
        headers["Content-Type"] = "application/json"
    for attempt in range(3):
        try:
            with urlopen(Request(url, data=data, headers=headers), timeout=30) as response:
                raw = response.read()
                return json.loads(raw) if raw else {}
        except HTTPError as exc:
            # En Discord solo se reintenta 429: un error 5xx puede haber publicado.
            if attempt < 2 and (exc.code == 429 or (payload is None and exc.code >= 500)):
                try:
                    delay = min(60, max(1, float(exc.headers.get("Retry-After", 2 ** attempt))))
                except ValueError:
                    delay = 2 ** attempt
                time.sleep(delay)
                continue
            raise BotError(f"{service}: HTTP {exc.code}. Revisa la configuración y los permisos.") from None
        except (URLError, TimeoutError):
            if payload is None and attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise BotError(f"{service}: error de conexión. Comprueba el servicio antes de repetir.") from None


class TMDB:
    def __init__(self, token, cfg):
        self.headers = {"Authorization": f"Bearer {token}"}
        self.cfg = cfg

    def get(self, path, **params):
        query = urlencode({"language": self.cfg["language"], **params})
        return request_json(f"{API}{path}?{query}", service="TMDB", headers=self.headers)

    def candidates(self, kind, mode):
        cfg = self.cfg
        results = []
        for page in range(1, cfg["pages"] + 1):
            if mode == "weekly":
                # Trending no garantiza soporte de paginación en todas las variantes.
                # La primera página conserva el orden oficial de tendencias.
                response = self.get(f"/trending/{kind}/week") if page == 1 else self.get(
                    f"/discover/{kind}", page=page-1, sort_by="popularity.desc",
                    include_adult="false", **{"vote_average.gte": cfg["min_rating"],
                    "vote_count.gte": cfg["min_votes"]})
            else:
                params = {"page": page, "include_adult": "false",
                          "sort_by": "popularity.desc" if mode == "releases" else "vote_average.desc",
                          "vote_average.gte": cfg["min_rating"], "vote_count.gte": cfg["min_votes"]}
                if cfg["genres"] and kind == "movie":
                    params["with_genres"] = "|".join(map(str, cfg["genres"]))
                if mode == "releases":
                    today = date.today()
                    field = "primary_release_date" if kind == "movie" else "first_air_date"
                    params[field + ".gte"] = (today - timedelta(days=90)).isoformat()
                    params[field + ".lte"] = today.isoformat()
                response = self.get(f"/discover/{kind}", **params)
            results.extend(response.get("results", []))
            if mode != "weekly" and page >= response.get("total_pages", 1):
                break
        return results

    def details(self, kind, item_id):
        return self.get(f"/{kind}/{item_id}", append_to_response="videos,watch/providers")


def eligible(item, cfg, kind, used):
    key = f"{kind}:{item.get('id')}"
    return (isinstance(item.get("id"), int) and key not in used
            and not item.get("adult")
            and (item.get("vote_average") or 0) >= cfg["min_rating"]
            and (item.get("vote_count") or 0) >= cfg["min_votes"]
            and (kind != "movie" or not cfg["genres"]
                 or bool(set(item.get("genre_ids", [])) & set(cfg["genres"]))))


def select_items(candidates, cfg, kind, history, mode):
    used = set(history)
    selected = []
    items = list(candidates)
    if mode == "random":
        random.shuffle(items)
    limit = 1 if mode == "random" else cfg["count"]
    for item in items:
        if eligible(item, cfg, kind, used):
            selected.append(item)
            used.add(f"{kind}:{item['id']}")
            if len(selected) == limit:
                break
    return selected


def trim(value, limit):
    value = str(value or "")
    return value if len(value) <= limit else value[:limit-1] + "…"


def embed(kind, item, cfg):
    title = item.get("title") or item.get("name") or "Sin título"
    day = item.get("release_date") or item.get("first_air_date") or ""
    year = day[:4] or "?"
    movie_url = f"https://www.themoviedb.org/{kind}/{item['id']}?language={cfg['language']}"
    fields = [{"name": "⭐ Puntuación TMDB", "value": f"{item.get('vote_average', 0):.1f}/10 · {item.get('vote_count', 0)} votos", "inline": True}]
    genres = ", ".join(g["name"] for g in item.get("genres", []) if g.get("name"))
    if genres:
        fields.append({"name": "🎭 Género", "value": trim(genres, 250), "inline": True})
    if kind == "movie" and item.get("runtime"):
        fields.append({"name": "⏱️ Duración", "value": f"{item['runtime']} min", "inline": True})
    if kind == "tv" and item.get("number_of_seasons"):
        fields.append({"name": "📺 Temporadas", "value": str(item["number_of_seasons"]), "inline": True})
    providers = []
    if cfg["show_providers"]:
        region = item.get("watch/providers", {}).get("results", {}).get(cfg["region"], {})
        for key, label in (("flatrate", "Suscripción"), ("free", "Gratis"), ("ads", "Con anuncios"), ("rent", "Alquiler"), ("buy", "Compra")):
            names = list(dict.fromkeys(p["provider_name"] for p in region.get(key, []) if p.get("provider_name")))
            if names:
                providers.append(f"**{label}:** {', '.join(names[:8])}")
        if providers:
            link = region.get("link")
            value = trim("\n".join(providers), 550)
            if link:
                value += f"\n[Consultar disponibilidad]({link})"
            fields.append({"name": f"📺 Dónde ver ({cfg['region']}) · JustWatch", "value": value, "inline": False})
        else:
            fields.append({"name": f"📺 Dónde ver ({cfg['region']})", "value": "Sin datos de disponibilidad.", "inline": False})
    videos = item.get("videos", {}).get("results", [])
    trailers = [v for v in videos if v.get("site") == "YouTube" and v.get("type") == "Trailer"
                and re.fullmatch(r"[A-Za-z0-9_-]+", v.get("key", ""))]
    if trailers:
        trailer = next((v for v in trailers if v.get("official")), trailers[0])
        fields.append({"name": "▶️ Tráiler", "value": f"[Ver en YouTube](https://www.youtube.com/watch?v={trailer['key']})", "inline": False})
    footer = {"text": NOTICE}
    if cfg.get("tmdb_logo_url"):
        footer["icon_url"] = cfg["tmdb_logo_url"]
    result = {"title": trim(f"{title} ({year})", 256), "url": movie_url,
              "description": trim(item.get("overview") or "Sin sinopsis disponible en español.", 850),
              "color": 0x01B4E4, "fields": fields, "footer": footer}
    if item.get("poster_path"):
        result["thumbnail"] = {"url": IMAGE + item["poster_path"]}
    return result


def save_history(path, history, cfg):
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(history[-cfg["history_size"]:], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def validate_webhook(webhook):
    parts = urlsplit(webhook)
    if parts.scheme != "https" or parts.hostname != "discord.com" or not re.fullmatch(r"/api(?:/v\d+)?/webhooks/\d+/[A-Za-z0-9_.-]+/?", parts.path) or parts.query or parts.fragment:
        raise BotError("La URL del webhook debe ser una URL válida de discord.com.")
    return parts.path.rstrip("/")


def publish(webhook, payload):
    validate_webhook(webhook)
    return request_json(webhook.rstrip("/") + "?wait=true", service="Discord", payload=payload)


def run(cfg, history_path, client, webhooks, mode, dry_run, kinds=None):
    history = read_json(history_path) if history_path.exists() else []
    if not isinstance(history, list) or not all(isinstance(x, str) for x in history):
        raise BotError("history.json debe contener una lista de identificadores.")
    label = {"weekly": "Tendencias y recomendaciones de la semana", "random": "Recomendación del día",
             "releases": "Estrenos recientes"}[mode]
    kinds = kinds or (["movie", "tv"] if cfg["include_series"] else ["movie"])
    if not dry_run:
        paths = []
        for kind in kinds:
            name = "DISCORD_WEBHOOK_URL" if kind == "movie" else "DISCORD_SERIES_WEBHOOK_URL"
            if not webhooks.get(kind):
                raise BotError(f"Falta configurar {name}. Puedes usar --type movie o --type tv para publicar solo un tipo.")
            paths.append(validate_webhook(webhooks[kind]))
        # Comparamos los IDs de los webhooks, sin permitir publicar ambos en el mismo webhook.
        if len(set(path.split("/")[-2] for path in paths)) != len(paths):
            raise BotError("Las películas y las series necesitan dos webhooks de Discord distintos.")
    for kind in kinds:
        items = select_items(client.candidates(kind, mode), cfg, kind, history, mode)
        if not items:
            logging.info("No hay sugerencias nuevas de %s con estos filtros.", kind)
            continue
        cards = [embed(kind, client.details(kind, item["id"]), cfg) for item in items]
        # Un embed por mensaje para respetar el máximo combinado de 6000 caracteres de Discord.
        heading = "🎬 Películas" if kind == "movie" else "📺 Series"
        for index, (item, card) in enumerate(zip(items, cards), start=1):
            payload = {"username": cfg["bot_name"], "content": f"**{heading} · {label} ({index}/{len(cards)})**",
                       "embeds": [card], "allowed_mentions": {"parse": []}}
            if dry_run:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                publish(webhooks[kind], payload)
                history.append(f"{kind}:{item['id']}")
                save_history(history_path, history, cfg)
                logging.info("Publicado %s (ID %s)", kind, item["id"])


def validate(cfg):
    if not 1 <= cfg["count"] <= 10 or not 1 <= cfg["pages"] <= 10:
        raise BotError("count y pages deben estar entre 1 y 10.")
    if not 0 <= cfg["min_rating"] <= 10 or cfg["min_votes"] < 0:
        raise BotError("Puntuación o votos mínimos no válidos.")
    if cfg["history_size"] < 1:
        raise BotError("history_size debe ser positivo.")
    if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", cfg["language"]) or not re.fullmatch(r"[A-Z]{2}", cfg["region"]):
        raise BotError("Formato de idioma o región no válido.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["weekly", "random", "releases"], default="weekly")
    parser.add_argument("--type", choices=["all", "movie", "tv"], default="all", help="Publicar ambos tipos o solo películas/series.")
    parser.add_argument("--dry-run", action="store_true", help="Consulta TMDB sin publicar ni modificar el historial.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        load_env()
        cfg = read_json(ROOT / "config.json")
        validate(cfg)
        token = os.environ.get("TMDB_TOKEN", "").strip()
        webhooks = {
            "movie": os.environ.get("DISCORD_WEBHOOK_URL", "").strip(),
            "tv": os.environ.get("DISCORD_SERIES_WEBHOOK_URL", "").strip(),
        }
        if not token:
            raise BotError("Configura TMDB_TOKEN.")
        kinds = None if args.type == "all" else [args.type]
        run(cfg, ROOT / "history.json", TMDB(token, cfg), webhooks, args.mode, args.dry_run, kinds)
    except (BotError, OSError, ValueError, KeyError, TypeError) as exc:
        # Evita imprimir detalles de errores inesperados que puedan incluir secretos.
        logging.error("%s", str(exc) if isinstance(exc, BotError) else f"Error de datos o archivos ({type(exc).__name__}).")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
