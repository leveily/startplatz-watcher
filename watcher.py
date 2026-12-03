#!/usr/bin/env python3
"""
Startplatz-Watcher (GitHub-Actions-Version) für mehrere Startplatzbörsen.

Wird von GitHub alle paar Minuten gestartet, prüft jede Seite einmal,
vergleicht mit dem letzten Stand (state_<name>.json) und schickt bei
neuen Einträgen eine Push-Nachricht über ntfy.sh.

Weitere Seiten einfach unten in WATCHES ergänzen.
"""

import json
import os
import re
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# Name -> (Anzeigename, URL)
WATCHES = {
    "triathlon": ("Köln Triathlon", "https://www.koeln-triathlon.com/startplatzboerse/"),
    "marathon": ("Köln Marathon", "https://generali-koeln-marathon.de/startplatzboerse/"),
}

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
HEADERS = {"User-Agent": "Mozilla/5.0 (privater Startplatz-Watcher)"}


def keywords_for(name: str) -> list[str]:
    """Suchbegriffe pro Seite, z. B. Variable KEYWORDS_MARATHON='Halbmarathon'."""
    raw = os.environ.get(f"KEYWORDS_{name.upper()}", "")
    return [k.strip() for k in raw.split(",") if k.strip()]


def fetch_lines(url: str) -> list[str]:
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    text = main.get_text("\n", strip=True)
    return [line for line in re.split(r"\n+", text) if line.strip()]


def notify(title: str, message: str, url: str, priority: int = 4) -> None:
    if not NTFY_TOPIC:
        print("Kein NTFY_TOPIC gesetzt – Benachrichtigung übersprungen.")
        return
    try:
        requests.post(
            "https://ntfy.sh/",
            data=json.dumps({
                "topic": NTFY_TOPIC,
                "title": title,
                "message": message[:3500],
                "priority": priority,
                "tags": ["runner", "bell"],
                "click": url,
            }),
            timeout=15,
        )
    except requests.RequestException as e:
        print(f"Benachrichtigung fehlgeschlagen: {e}")


def check(name: str, label: str, url: str) -> None:
    state_file = Path(f"state_{name}.json")

    try:
        current = fetch_lines(url)
    except requests.RequestException as e:
        # Kein Fehlschlag des Workflows, sonst gibt es bei jedem
        # Server-Schluckauf eine E-Mail von GitHub.
        print(f"[{label}] Abruf fehlgeschlagen: {e}")
        return

    if not state_file.exists():
        state_file.write_text(json.dumps(current, ensure_ascii=False, indent=0), encoding="utf-8")
        print(f"[{label}] Ausgangszustand gespeichert ({len(current)} Zeilen).")
        notify(f"Watcher läuft: {label}", "Test: Benachrichtigungen kommen an.", url, priority=2)
        return

    last = json.loads(state_file.read_text(encoding="utf-8"))
    if current == last:
        print(f"[{label}] Keine Änderung.")
        return

    old = set(last)
    new_lines = [l for l in current if l not in old]
    keywords = keywords_for(name)

    if new_lines:
        joined = "\n".join(new_lines)
        if not keywords or any(k.lower() in joined.lower() for k in keywords):
            print(f"[{label}] NEU:\n{joined}")
            notify(f"Neuer Startplatz: {label}!", joined, url, priority=5)
        else:
            print(f"[{label}] Änderung, aber kein Suchbegriff getroffen.")
    else:
        print(f"[{label}] Einträge entfernt (vermutlich vergeben).")

    state_file.write_text(json.dumps(current, ensure_ascii=False, indent=0), encoding="utf-8")


def main() -> None:
    for name, (label, url) in WATCHES.items():
        check(name, label, url)


if __name__ == "__main__":
    main()
