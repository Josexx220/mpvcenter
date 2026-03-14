#!/usr/bin/env python3
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

APP_DIR = Path.home() / ".mpvcenter"
PLAYLISTS_DIR = APP_DIR / "playlists"
CONFIG_FILE = APP_DIR / "config.json"
TIMEOUT = 20

VERSION = "0.2"
APP_NAME = "MPVCenter"

DEFAULT_CONFIG = {
    "player": "mpv",
    "youtube_format": "bestvideo+bestaudio/best",
    "youtube_audio_format": "bestaudio",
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
            return json.load(f)
    except Exception:
        return DEFAULT_CONFIG.copy()



def save_config(data: dict) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    PLAYLISTS_DIR.mkdir(parents=True, exist_ok=True)
    with CONFIG_FILE.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)



def check_dependencies() -> list[str]:
    missing = []
    for cmd in ("mpv", "yt-dlp"):
        if shutil.which(cmd) is None:
            missing.append(cmd)
    return missing



def run_player(url: str, title: str | None = None) -> None:
    cfg = load_config()
    player = cfg.get("player", "mpv")
    if shutil.which(player) is None:
        print(f"[ERROR] No encontré el reproductor: {player}")
        return

    cmd = [player]
    if title:
        cmd += [f"--force-media-title={title}"]
    cmd.append(url)

    print(f"\n▶ Reproduciendo: {title or url}\n")
    try:
        subprocess.run(cmd, check=False)
    except KeyboardInterrupt:
        print("\nDetenido por el usuario.")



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
            name = Path(source).name
        filename = name
    target = PLAYLISTS_DIR / filename
    target.write_text(text, encoding="utf-8")
    return target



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
                run_player(item["url"], item["display_name"])
        elif op == "2":
            q = input("Texto a buscar: ").strip().lower()
            filtered = [e for e in entries if q in e["display_name"].lower() or q in e["name"].lower()]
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
                run_player(radios[idx]["url"], radios[idx]["name"])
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



def yt_dlp_json(args: list[str]) -> dict:
    cmd = ["yt-dlp", "-J", *args]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "yt-dlp falló")
    return json.loads(result.stdout)



def youtube_search(query: str, limit: int = 10) -> list[dict]:
    data = yt_dlp_json([f"ytsearch{limit}:{query}"])
    return data.get("entries", []) or []



def play_youtube(url_or_id: str, audio_only: bool = False) -> None:
    cfg = load_config()
    fmt = cfg.get("youtube_audio_format" if audio_only else "youtube_format")
    cmd = ["mpv", f"--ytdl-format={fmt}", url_or_id]
    try:
        subprocess.run(cmd, check=False)
    except KeyboardInterrupt:
        print("\nDetenido por el usuario.")



def menu_youtube() -> None:
    while True:
        print("\n=== YOUTUBE ===")
        print("1. Buscar video")
        print("2. Reproducir URL directa")
        print("3. Reproducir solo audio desde URL")
        print("0. Volver")
        op = input("\nElegí: ").strip()

        if op == "1":
            query = input("Buscar en YouTube: ").strip()
            if not query:
                continue
            try:
                results = youtube_search(query)
                if not results:
                    print("No encontré resultados.")
                    continue
                labels = []
                urls = []
                for item in results:
                    title = item.get("title", "Sin título")
                    duration = item.get("duration_string", "?")
                    uploader = item.get("uploader", "?")
                    url = item.get("webpage_url") or item.get("url")
                    labels.append(f"{title} | {uploader} | {duration}")
                    urls.append(url)
                idx = choose_from_list(labels, "Resultados")
                if idx is None:
                    continue
                mode = input("[V]ideo o [A]udio: ").strip().lower()
                play_youtube(urls[idx], audio_only=(mode == "a"))
            except Exception as e:
                print(f"[ERROR] {e}")
        elif op == "2":
            url = input("Pegá la URL de YouTube: ").strip()
            if url:
                play_youtube(url, audio_only=False)
        elif op == "3":
            url = input("Pegá la URL de YouTube: ").strip()
            if url:
                play_youtube(url, audio_only=True)
        elif op == "0":
            return
        else:
            print("Opción inválida.")



def show_help() -> None:
    help_text = """
    MPVCenter - reproductor simple en terminal para listas M3U, radios y YouTube

    Dependencias recomendadas:
      - mpv
      - yt-dlp

    Ideas para la versión 2:
      - favoritos
      - historial
      - categorías para IPTV
      - exportar radios a JSON
      - buscador más rápido
      - vista tipo TUI con curses o textual
    """
    print(textwrap.dedent(help_text).strip())


def show_banner():
    print()
    print("========================================")
    print(f" {APP_NAME} v{VERSION}")
    print(" M3U • Radio • YouTube • MPV")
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
        print("5. Ayuda")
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
                run_player(url)
        elif op == "5":
            show_help()
        elif op == "0":
            print("Hasta luego.")
            break



if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\nSaliendo...")
        sys.exit(0)

