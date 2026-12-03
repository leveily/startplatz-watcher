#!/usr/bin/env python3
"""
Startplatz-Watcher (GitHub-Actions-Version) für mehrere Startplatzbörsen.

Liest die Angebotstabelle jeder Börse Zeile für Zeile aus. Jede Zeile
bekommt den Namen ihres Abschnitts (z. B. "Generali Köln Halbmarathon")
vorangestellt, damit Suchbegriffe auch dann greifen, wenn die Distanz
nur in der Abschnittsüberschrift steht.

Bei neuen Angeboten kommt eine Push-Nachricht über ntfy.sh. Gibt es genau
ein neues passendes Angebot, öffnet ein Tipp auf die Nachricht direkt
dessen "Kaufen"-Link.
"""

import json
import os
import re
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# Name -> (Anzeigename, URL)
WATCHES = {
    "triathlon": ("Köln Triathlon", "https://www.koeln-triathlon.com/startplatzboerse/"),
    "marathon": ("Köln Marathon", "https://generali-koeln-marathon.de/startplatzboerse/"),
}

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
HEADERS = {"User-Agent": "Mozilla/5.0 (privater Startplatz-Watcher)"}
STATE_FORMAT = 2


def keywords_for(name: str) -> list[str]:
    """Suchbegriffe pro Seite, z. B. Variable KEYWORDS_MARATHON='Halbmarathon'."""
    raw = os.environ.get(f"KEYWORDS_{name.upper()}", "")
    return [k.strip() for k in raw.split(",") if k.strip()]


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def parse_entries(html: str, base_url: str) -> dict[str, str]:
    """Gibt {Angebotstext: Kaufen-Link} zurück."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()

    tables = soup.find_all("table")
    entries: dict[str, str] = {}

    if tables:
        for table in tables:
            section = ""
            for tr in table.find_all("tr"):
                cells = [clean(c.get_text(" ")) for c in tr.find_all(["td", "th"])]
                cells = [c for c in cells if c]
                if not cells:
                    continue
                if "Startnummer" in cells and "Vorname" in cells:
                    continue  # Kopfzeile der Tabelle
                if len(cells) == 1:
                    section = cells[0]  # Abschnitt, z. B. "Generali Köln Halbmarathon"
                    continue
                key = " | ".join(([section] if section else []) + cells)
                link = tr.find("a", href=True)
                entries[key] = urljoin(base_url, link["href"]) if link else base_url
        return entries

    # Fallback, falls die Seite keine echte Tabelle verwendet: Textzeilen
    main = soup.find("main") or soup.find("article") or soup.body or soup
    for line in main.get_text("\n", strip=True).split("\n"):
        line = clean(line)
        if line:
            entries[line] = base_url
    return entries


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


def save(state_file: Path, entries: dict[str, str]) -> None:
    state_file.write_text(
        json.dumps({"format": STATE_FORMAT, "entries": sorted(entries)}, ensure_ascii=False, indent=0),
        encoding="utf-8",
    )


def check(name: str, label: str, url: str) -> None:
    state_file = Path(f"state_{name}.json")

    try:
        r = requests.get(url, headers=HEADERS, timeout=30)
        r.raise_for_status()
    except requests.RequestException as e:
        # Kein Fehlschlag des Workflows, sonst gibt es bei jedem
        # Server-Schluckauf eine E-Mail von GitHub.
        print(f"[{label}] Abruf fehlgeschlagen: {e}")
        return

    current = parse_entries(r.text, url)
    print(f"[{label}] {len(current)} Angebote gefunden:")
    for key in current:
        print(f"    {key}")

    old_state = None
    if state_file.exists():
        try:
            old_state = json.loads(state_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            old_state = None

    if not old_state:
        save(state_file, current)
        print(f"[{label}] Ausgangszustand gespeichert.")
        notify(f"Watcher läuft: {label}", "Test: Benachrichtigungen kommen an.", url, priority=2)
        return

    if not isinstance(old_state, dict) or old_state.get("format") != STATE_FORMAT:
        # Gespeicherter Stand stammt von der alten Programmversion: still neu anlegen.
        save(state_file, current)
        print(f"[{label}] Gespeicherten Stand auf neues Format umgestellt.")
        return

    old = set(old_state.get("entries", []))
    new = [k for k in current if k not in old]
    keywords = keywords_for(name)
    matching = [k for k in new if not keywords or any(w.lower() in k.lower() for w in keywords)]

    if matching:
        print(f"[{label}] NEU:\n" + "\n".join(matching))
        click = current[matching[0]] if len(matching) == 1 else url
        title = f"Neuer Startplatz: {label}!" if len(matching) == 1 else f"{len(matching)} neue Startplätze: {label}!"
        notify(title, "\n".join(matching), click, priority=5)
    elif new:
        print(f"[{label}] {len(new)} neue Angebote, aber keines passt zu den Suchbegriffen.")
    else:
        print(f"[{label}] Nichts Neues.")

    save(state_file, current)


def main() -> None:
    for name, (label, url) in WATCHES.items():
        check(name, label, url)


if __name__ == "__main__":
    main()
