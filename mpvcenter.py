#!/usr/bin/env python3
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import webbrowser
from pathlib import Path
from urllib.parse import quote_plus, urlparse
from urllib.request import Request, urlopen

APP_DIR = Path.home() / ".mpvcenter"
PLAYLISTS_DIR = APP_DIR / "playlists"
CONFIG_FILE = APP_DIR / "config.json"
TIMEOUT = 20

VERSION = "0.6"
APP_NAME = "MPVCenter"

YOUTUBE_SEARCH_CACHE: dict[str, list[dict]] = {}

DEFAULT_CONFIG = {
    "player": "mpv",
    "youtube_format": "bestvideo*+bestaudio/best",
    "youtube_audio_format": "bestaudio",
    "youtube_search_limit": 5,
    "youtube_search_history": [],
    "recently_played": [],
    "history_limit": 30,
    "radios": [
        {
            "name": "Rock & Pop",
            "url": "https://streaming.radionomy.com/RockAndPop"
        }
    ]
}


def ensure_dirs() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    PLAYLISTS_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        with CONFIG_FILE.open("w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2, ensure_ascii=False)


def load_config() -> dict:
    ensure_dirs()
    try:
        with CONFIG_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = DEFAULT_CONFIG.copy()

    changed = False
    for key, value in DEFAULT_CONFIG.items():
        if key not in data:
            data[key] = value
            changed = True

    if changed:
        save_config(data)

    return data


def save_config(data: dict) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    PLAYLISTS_DIR.mkdir(parents=True, exist_ok=True)
    with CONFIG_FILE.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def add_youtube_search_history(query: str) -> None:
    query = query.strip()
    if not query:
        return

    cfg = load_config()
    history = cfg.get("youtube_search_history", [])
    limit = int(cfg.get("history_limit", 30))

    history = [item for item in history if item.lower() != query.lower()]
    history.insert(0, query)

    cfg["youtube_search_history"] = history[:limit]
    save_config(cfg)


def add_recently_played(title: str, url: str, kind: str) -> None:
    if not url.strip():
        return

    cfg = load_config()
    recent = cfg.get("recently_played", [])
    limit = int(cfg.get("history_limit", 30))

    item = {
        "title": title.strip() or "Sin título",
        "url": url.strip(),
        "kind": kind.strip() or "desconocido"
    }

    recent = [r for r in recent if r.get("url") != item["url"]]
    recent.insert(0, item)

    cfg["recently_played"] = recent[:limit]
    save_config(cfg)


def check_dependencies() -> list[str]:
    missing = []
    for cmd in ("mpv", "yt-dlp"):
        if shutil.which(cmd) is None:
            missing.append(cmd)
    return missing


def choose_from_list(items: list[str], title: str = "Elegí una opción") -> int | None:
    if not items:
        print("No hay elementos para mostrar.")
        return None

    print(f"\n== {title} ==")
    for i, item in enumerate(items, 1):
        print(f"{i}. {item}")
    print("0. Volver")

    while True:
        choice = input("\nNúmero: ").strip()
        if choice == "0":
            return None
        if choice.isdigit() and 1 <= int(choice) <= len(items):
            return int(choice) - 1
        print("Opción inválida.")


def choose_m3u_quality(url: str) -> str | None:
    if ".m3u8" not in url.lower():
        return None

    options = [
        ("Auto", None),
        ("Baja", "800000"),
        ("Media", "1500000"),
        ("Alta", "3000000"),
        ("Máxima", "max"),
    ]

    labels = [label for label, _ in options]
    idx = choose_from_list(labels, "Elegí calidad M3U")

    if idx is None:
        return None

    return options[idx][1]


def run_player(url: str, title: str | None = None, kind: str = "directo") -> None:
    cfg = load_config()
    player = cfg.get("player", "mpv")

    if shutil.which(player) is None:
        print(f"[ERROR] No encontré el reproductor: {player}")
        return

    cmd = [player]

    quality = choose_m3u_quality(url)
    if quality:
        cmd.append(f"--hls-bitrate={quality}")

    if title:
        cmd += [f"--force-media-title={title}"]

    cmd.append(url)

    add_recently_played(title or url, url, kind)

    print(f"\n▶ Reproduciendo: {title or url}\n")
    try:
        subprocess.run(cmd, check=False)
    except KeyboardInterrupt:
        print("\nDetenido por el usuario.")


def open_in_browser(url: str, title: str, kind: str = "web") -> bool:
    if webbrowser.open(url, new=2):
        add_recently_played(title, url, kind)
        return True

    if os.name == "nt":
        browser_cmds = [
            ["cmd", "/c", "start", "", url],
            ["powershell", "-NoProfile", "-Command", "Start-Process", url],
            ["explorer", url],
        ]
    else:
        browser_cmds = [
            ["xdg-open", url],
            ["sensible-browser", url],
            ["firefox", url],
            ["google-chrome", url],
            ["chromium", url],
            ["brave-browser", url],
        ]

    for cmd in browser_cmds:
        if shutil.which(cmd[0]) is None:
            continue
        try:
            subprocess.run(cmd, check=False)
            add_recently_played(title, url, kind)
            return True
        except Exception:
            continue

    print("[ERROR] No encontré un navegador para abrir este enlace.")
    print("Instalá un navegador (Chrome/Firefox/Edge) y probá de nuevo.")
    return False


def fetch_text(source: str) -> str:
    if source.startswith("http://") or source.startswith("https://"):
        req = Request(source, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=TIMEOUT) as resp:
            return resp.read().decode("utf-8", errors="replace")
    return Path(source).read_text(encoding="utf-8", errors="replace")


def parse_m3u(text: str) -> list[dict]:
    entries = []
    current = {}

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith("#EXTINF"):
            tvg_name = re.search(r'tvg-name="([^"]+)"', line)
            tvg_logo = re.search(r'tvg-logo="([^"]+)"', line)
            group = re.search(r'group-title="([^"]+)"', line)
            name = line.split(",", 1)[-1].strip() if "," in line else "Sin nombre"

            current = {
                "name": tvg_name.group(1) if tvg_name else name,
                "display_name": name,
                "logo": tvg_logo.group(1) if tvg_logo else "",
                "group": group.group(1) if group else "General",
                "url": ""
            }

        elif not line.startswith("#"):
            if not current:
                current = {
                    "name": "Sin nombre",
                    "display_name": "Sin nombre",
                    "logo": "",
                    "group": "General",
                    "url": line
                }
            else:
                current["url"] = line

            entries.append(current)
            current = {}

    return entries


def list_saved_playlists() -> list[Path]:
    ensure_dirs()
    return sorted(PLAYLISTS_DIR.glob("*.m3u*"))


def save_playlist_from_source(source: str, filename: str | None = None) -> Path:
    text = fetch_text(source)

    if filename is None:
        if source.startswith("http"):
            parsed = urlparse(source)
            name = Path(parsed.path).name or "playlist.m3u"
        else:
            name = Path(source).name or "playlist.m3u"
        filename = name

    filename = filename.strip()

    if not filename:
        filename = "playlist.m3u"

    if not filename.lower().endswith((".m3u", ".m3u8")):
        filename += ".m3u"

    target = PLAYLISTS_DIR / filename
    target.write_text(text, encoding="utf-8")
    return target


def menu_playlists() -> None:
    while True:
        print("\n=== LISTAS M3U ===")
        print("1. Importar M3U desde archivo o URL")
        print("2. Ver listas guardadas")
        print("3. Abrir M3U temporal sin guardar")
        print("0. Volver")
        op = input("\nElegí: ").strip()

        if op == "1":
            source = input("Ruta local o URL de la lista: ").strip()
            if not source:
                continue

            name = input("Nombre para guardar (ej: tv.m3u): ").strip() or None
            try:
                saved = save_playlist_from_source(source, name)
                print(f"Lista guardada en: {saved}")
            except Exception as e:
                print(f"[ERROR] No pude guardar la lista: {e}")

        elif op == "2":
            playlists = list_saved_playlists()
            idx = choose_from_list([p.name for p in playlists], "Listas guardadas")
            if idx is not None:
                browse_playlist(playlists[idx])

        elif op == "3":
            source = input("Ruta local o URL de la lista: ").strip()
            if not source:
                continue
            try:
                text = fetch_text(source)
                browse_playlist_text(text, source_name=source)
            except Exception as e:
                print(f"[ERROR] No pude abrir la lista: {e}")

        elif op == "0":
            return
        else:
            print("Opción inválida.")


def browse_playlist(path: Path) -> None:
    text = path.read_text(encoding="utf-8", errors="replace")
    browse_playlist_text(text, source_name=path.name)


def browse_playlist_text(text: str, source_name: str = "Lista") -> None:
    entries = parse_m3u(text)
    if not entries:
        print("No encontré canales o streams en esa lista.")
        return

    filtered = entries

    while True:
        print(f"\n=== {source_name} ===")
        print(f"Canales encontrados: {len(filtered)} / {len(entries)}")
        print("1. Listar canales")
        print("2. Buscar por nombre")
        print("3. Filtrar por grupo")
        print("0. Volver")
        op = input("\nElegí: ").strip()

        if op == "1":
            names = [f"{e['display_name']} [{e['group']}]" for e in filtered[:500]]
            idx = choose_from_list(names, "Canales")
            if idx is not None:
                item = filtered[idx]
                run_player(item["url"], item["display_name"], kind="m3u")

        elif op == "2":
            q = input("Texto a buscar: ").strip().lower()
            filtered = [
                e for e in entries
                if q in e["display_name"].lower() or q in e["name"].lower()
            ]
            if not filtered:
                print("No encontré coincidencias.")
                filtered = entries

        elif op == "3":
            groups = sorted(set(e["group"] for e in entries))
            idx = choose_from_list(groups, "Grupos")
            if idx is not None:
                chosen = groups[idx]
                filtered = [e for e in entries if e["group"] == chosen]

        elif op == "0":
            return
        else:
            print("Opción inválida.")


def menu_radios() -> None:
    while True:
        cfg = load_config()
        radios = cfg.get("radios", [])

        print("\n=== RADIOS ===")
        print("1. Ver radios guardadas")
        print("2. Agregar radio")
        print("3. Eliminar radio")
        print("0. Volver")
        op = input("\nElegí: ").strip()

        if op == "1":
            idx = choose_from_list([f"{r['name']} -> {r['url']}" for r in radios], "Radios")
            if idx is not None:
                run_player(radios[idx]["url"], radios[idx]["name"], kind="radio")

        elif op == "2":
            name = input("Nombre de la radio: ").strip()
            url = input("URL del stream: ").strip()
            if name and url:
                radios.append({"name": name, "url": url})
                cfg["radios"] = radios
                save_config(cfg)
                print("Radio agregada.")

        elif op == "3":
            idx = choose_from_list([r["name"] for r in radios], "Eliminar radio")
            if idx is not None:
                removed = radios.pop(idx)
                cfg["radios"] = radios
                save_config(cfg)
                print(f"Eliminada: {removed['name']}")

        elif op == "0":
            return
        else:
            print("Opción inválida.")


def yt_dlp_json(args: list[str], flat: bool = False) -> dict:
    cmd = [
        "yt-dlp",
        "-J",
        "--no-warnings",
        "--no-playlist",
    ]

    if flat:
        cmd.append("--flat-playlist")

    cmd.extend(args)

    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "yt-dlp falló")

    return json.loads(result.stdout)


def youtube_search(query: str, limit: int | None = None) -> list[dict]:
    cfg = load_config()
    if limit is None:
        limit = int(cfg.get("youtube_search_limit", 5))

    cache_key = f"{query.strip().lower()}::{limit}"

    if cache_key in YOUTUBE_SEARCH_CACHE:
        return YOUTUBE_SEARCH_CACHE[cache_key]

    data = yt_dlp_json([f"ytsearch{limit}:{query}"], flat=True)
    entries = data.get("entries", []) or []

    YOUTUBE_SEARCH_CACHE[cache_key] = entries
    return entries


def get_available_resolutions(url: str) -> list[int]:
    data = yt_dlp_json([url])
    formats = data.get("formats", []) or []

    heights = set()
    for f in formats:
        height = f.get("height")
        vcodec = f.get("vcodec")
        if height and vcodec and vcodec != "none":
            heights.add(int(height))

    return sorted(heights)


def choose_youtube_resolution(url: str) -> str | None:
    try:
        resolutions = get_available_resolutions(url)
    except Exception as e:
        print(f"[ERROR] No pude obtener resoluciones: {e}")
        return None

    common_resolutions = [240, 360, 480, 720, 1080]
    available_choices = [r for r in common_resolutions if any(av >= r for av in resolutions)]

    if not available_choices:
        labels = ["Mejor disponible"]
        selectors = ["bestvideo*+bestaudio/best"]
    else:
        labels = [f"{r}p" for r in available_choices]
        selectors = [
            f"bestvideo[height<={r}]+bestaudio/best[height<={r}]"
            for r in available_choices
        ]
        labels.append("Mejor disponible")
        selectors.append("bestvideo*+bestaudio/best")

    idx = choose_from_list(labels, "Elegí resolución")
    if idx is None:
        return None

    return selectors[idx]


def play_youtube(
    url_or_id: str,
    audio_only: bool = False,
    format_selector: str | None = None,
    title: str | None = None
) -> None:
    cfg = load_config()
    player = cfg.get("player", "mpv")

    if shutil.which(player) is None:
        print(f"[ERROR] No encontré el reproductor: {player}")
        return

    if audio_only:
        fmt = cfg.get("youtube_audio_format", "bestaudio")
        kind = "youtube_audio"
    else:
        fmt = format_selector or cfg.get("youtube_format", "bestvideo*+bestaudio/best")
        kind = "youtube_video"

    cmd = [player, f"--ytdl-format={fmt}", url_or_id]

    add_recently_played(title or url_or_id, url_or_id, kind)

    print("\n▶ Abriendo YouTube...\n")
    try:
        subprocess.run(cmd, check=False)
    except KeyboardInterrupt:
        print("\nDetenido por el usuario.")


def build_youtube_result_lists(results: list[dict]) -> tuple[list[str], list[str]]:
    labels = []
    urls = []

    for item in results:
        title = item.get("title", "Sin título")
        uploader = item.get("uploader", "Canal desconocido")
        url = item.get("webpage_url") or item.get("url")

        if url and not str(url).startswith("http"):
            url = f"https://www.youtube.com/watch?v={url}"

        labels.append(f"{title} | {uploader}")
        urls.append(url)

    return labels, urls


def show_youtube_search_history() -> None:
    cfg = load_config()
    history = cfg.get("youtube_search_history", [])

    if not history:
        print("No hay búsquedas guardadas.")
        return

    while True:
        idx = choose_from_list(history, "Historial de búsquedas de YouTube")
        if idx is None:
            return

        query = history[idx]
        print(f"\nBuscando de nuevo: {query}")

        try:
            results = youtube_search(query)
            if not results:
                print("No encontré resultados.")
                continue

            labels, urls = build_youtube_result_lists(results)

            r_idx = choose_from_list(labels, f"Resultados para: {query}")
            if r_idx is None:
                continue

            mode = input("[V]ideo o [A]udio: ").strip().lower()

            if mode == "a":
                play_youtube(urls[r_idx], audio_only=True, title=labels[r_idx])
            else:
                fmt = choose_youtube_resolution(urls[r_idx])
                if fmt:
                    play_youtube(
                        urls[r_idx],
                        audio_only=False,
                        format_selector=fmt,
                        title=labels[r_idx]
                    )

        except Exception as e:
            print(f"[ERROR] {e}")


def show_recently_played() -> None:
    cfg = load_config()
    recent = cfg.get("recently_played", [])

    if not recent:
        print("No hay reproducidos recientes.")
        return

    while True:
        labels = [
            f"{item.get('title', 'Sin título')} [{item.get('kind', 'desconocido')}]"
            for item in recent
        ]

        idx = choose_from_list(labels, "Últimos reproducidos")
        if idx is None:
            return

        item = recent[idx]
        url = item.get("url", "")
        kind = item.get("kind", "")

        if not url:
            print("Ese elemento no tiene URL válida.")
            continue

        if kind == "youtube_audio":
            play_youtube(url, audio_only=True, title=item.get("title", "Sin título"))
        elif kind == "youtube_video":
            fmt = choose_youtube_resolution(url)
            if fmt:
                play_youtube(
                    url,
                    audio_only=False,
                    format_selector=fmt,
                    title=item.get("title", "Sin título")
                )
        else:
            run_player(url, item.get("title", "Sin título"), kind=kind)


def clear_youtube_search_history() -> None:
    cfg = load_config()
    cfg["youtube_search_history"] = []
    save_config(cfg)
    print("Historial de búsquedas borrado.")


def clear_recently_played() -> None:
    cfg = load_config()
    cfg["recently_played"] = []
    save_config(cfg)
    print("Últimos reproducidos borrados.")


def menu_youtube() -> None:
    while True:
        print("\n=== YOUTUBE ===")
        print("1. Buscar video")
        print("2. Reproducir URL directa")
        print("3. Reproducir solo audio desde URL")
        print("4. Ver historial de búsquedas")
        print("5. Ver últimos reproducidos")
        print("6. Borrar historial de búsquedas")
        print("7. Borrar últimos reproducidos")
        print("0. Volver")
        op = input("\nElegí: ").strip()

        if op == "1":
            query = input("Buscar en YouTube: ").strip()
            if not query:
                continue

            add_youtube_search_history(query)

            try:
                results = youtube_search(query)
                if not results:
                    print("No encontré resultados.")
                    continue

                labels, urls = build_youtube_result_lists(results)

                idx = choose_from_list(labels, "Resultados")
                if idx is None:
                    continue

                mode = input("[V]ideo o [A]udio: ").strip().lower()

                if mode == "a":
                    play_youtube(urls[idx], audio_only=True, title=labels[idx])
                else:
                    fmt = choose_youtube_resolution(urls[idx])
                    if fmt:
                        play_youtube(
                            urls[idx],
                            audio_only=False,
                            format_selector=fmt,
                            title=labels[idx]
                        )

            except Exception as e:
                print(f"[ERROR] {e}")

        elif op == "2":
            url = input("Pegá la URL de YouTube: ").strip()
            if url:
                fmt = choose_youtube_resolution(url)
                if fmt:
                    play_youtube(url, audio_only=False, format_selector=fmt, title=url)

        elif op == "3":
            url = input("Pegá la URL de YouTube: ").strip()
            if url:
                play_youtube(url, audio_only=True, title=url)

        elif op == "4":
            show_youtube_search_history()

        elif op == "5":
            show_recently_played()

        elif op == "6":
            clear_youtube_search_history()

        elif op == "7":
            clear_recently_played()

        elif op == "0":
            return
        else:
            print("Opción inválida.")


def menu_netflix() -> None:
    print("\n=== NETFLIX ===")
    print("Nota: Netflix usa DRM (Widevine), por eso se abre en navegador.")

    while True:
        print("\n1. Abrir inicio de Netflix")
        print("2. Buscar título en Netflix")
        print("3. Abrir Mi lista")
        print("0. Volver")
        op = input("\nElegí: ").strip()

        if op == "1":
            open_in_browser("https://www.netflix.com/", "Netflix - Inicio", kind="netflix")
        elif op == "2":
            query = input("Título a buscar: ").strip()
            if not query:
                continue
            url = f"https://www.netflix.com/search?q={quote_plus(query)}"
            open_in_browser(url, f"Netflix búsqueda: {query}", kind="netflix")
        elif op == "3":
            open_in_browser("https://www.netflix.com/browse/my-list", "Netflix - Mi lista", kind="netflix")
        elif op == "0":
            return
        else:
            print("Opción inválida.")


def show_help() -> None:
    help_text = """
    MPVCenter - reproductor simple en terminal para listas M3U, radios, YouTube y Netflix (web)

    Dependencias recomendadas:
      - mpv
      - yt-dlp

    Novedades:
      - búsqueda rápida en YouTube
      - caché de búsquedas en memoria
      - elección de resolución en YouTube
      - elección de calidad en M3U/HLS (.m3u8)
      - reproducción solo audio
      - historial de búsquedas
      - últimos reproducidos
      - soporte para listas M3U y radios
      - accesos rápidos para Netflix en navegador

    Ideas para próximas versiones:
      - favoritos IPTV
      - historial por fecha
      - categorías para IPTV
      - exportar radios a JSON
      - buscador más rápido en M3U
      - vista tipo TUI con curses o textual
    """
    print(textwrap.dedent(help_text).strip())


def show_banner() -> None:
    print()
    print("========================================")
    print(f" {APP_NAME} v{VERSION}")
    print(" M3U • Radio • YouTube • Netflix • MPV")
    print("========================================")
    print()


def main() -> None:
    ensure_dirs()
    show_banner()

    missing = check_dependencies()
    if missing:
        print("[AVISO] Faltan dependencias: " + ", ".join(missing))
        print("Instalalas para que todo funcione bien.\n")

    while True:
        print("\n============================")
        print(" MPVCenter ")
        print("============================")
        print("1. Listas M3U")
        print("2. Radios")
        print("3. YouTube")
        print("4. Reproducir URL")
        print("5. Netflix")
        print("6. Ayuda")
        print("0. Salir")
        op = input("\nElegí una opción: ").strip()

        if op == "1":
            menu_playlists()
        elif op == "2":
            menu_radios()
        elif op == "3":
            menu_youtube()
        elif op == "4":
            url = input("Pegá la URL: ").strip()
            if url:
                run_player(url, title=url, kind="url_directa")
        elif op == "5":
            menu_netflix()
        elif op == "6":
            show_help()
        elif op == "0":
            print("Hasta luego.")
            break
        else:
            print("Opción inválida.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\nSaliendo...")
        sys.exit(0)
