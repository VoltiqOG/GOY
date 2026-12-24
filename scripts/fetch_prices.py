"""Filamentpreise aus dem Bambu Lab EU Store lesen und prices.json fortschreiben.

Läuft wöchentlich über .github/workflows/preise.yml, geht aber auch von Hand:

    python scripts/fetch_prices.py            abrufen und prices.json fortschreiben
    python scripts/fetch_prices.py --zeigen   nur anzeigen, nichts schreiben

Gelesen werden die strukturierten Daten (JSON-LD) der Produktseiten. Es zählt der reguläre
Einzelpreis (1 kg, Refill wo vorhanden), nicht der Mengen- oder Aktionspreis.

Der Shop leitet Besucher nach ihrem Standort um. Server in den USA landen im US-Shop; deren
Dollarpreise werden verworfen. Dann endet das Skript mit Fehler, statt still nichts zu tun, und
prices.json bleibt unverändert. Aus Deutschland gestartet liefert es Europreise.
"""

import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

ZIEL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prices.json")
SHOP = "https://eu.store.bambulab.com/products/"
KOPF = {"User-Agent": "Mozilla/5.0 (Preisabgleich Schulungsunterlage)", "Accept-Language": "de-DE,de;q=0.9"}

# Name in den Stammdaten -> Adresse der Produktseite, Spulengröße in kg, Anfang des Variantennamens im Shop
PRODUKTE = {
    "PLA Basic": ("pla-basic-filament", 1, "pla basic"),
    "PLA Matt": ("pla-matte", 1, "pla matte"),
    "PLA Silk+": ("pla-silk-upgrade", 1, "pla silk"),
    "PLA Metall": ("pla-metal", 1, "pla metal"),
    "PLA Tough+": ("pla-tough-upgrade", 1, "pla tough"),
    "PLA-CF": ("pla-cf", 1, "pla-cf"),
    "PETG Basic": ("petg-basic", 1, "petg basic"),
    "PETG Translucent": ("petg-translucent", 1, "petg translucent"),
    "PETG-CF": ("petg-cf", 1, "petg-cf"),
    "ABS": ("abs-filament", 1, "abs"),
    "ABS-GF": ("abs-gf", 1, "abs-gf"),
    "ASA": ("asa-filament", 1, "asa"),
    "ASA-CF": ("asa-cf", 0.75, "asa-cf"),
    "PC": ("pc-filament", 1, "pc"),
    "PC FR": ("pc-fr", 1, "pc fr"),
    "PA6-GF": ("pa6-gf", 1, "pa6-gf"),
    "PA6-CF": ("pa6-cf", 1, "pa6-cf"),
    "PAHT-CF": ("paht-cf", 1, "paht-cf"),
    "PET-CF": ("pet-cf", 1, "pet-cf"),
    "PPA-CF": ("ppa-cf", 0.75, "ppa-cf"),
    "PPS-CF": ("pps-cf", 0.75, "pps-cf"),
    "TPU 95A HF": ("tpu-95a-hf", 1, "tpu 95a"),
    "TPU 85A/90A": ("tpu-85a-tpu-90a", 1, "tpu 85a"),
    "TPU for AMS": ("tpu-for-ams", 1, "tpu for ams"),
    "Support for PLA": ("support-for-pla-new", 0.5, "support for pla"),
    "Support for ABS": ("support-for-abs", 0.5, "support for abs"),
    "PVA": ("pva", 0.5, "pva"),
}


def varianten(html):
    """Alle Varianten (Name, Währung, regulärer Preis) aus den JSON-LD-Blöcken einer Produktseite."""
    for block in re.findall(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        try:
            daten = json.loads(block)
        except ValueError:
            continue
        for produkt in daten if isinstance(daten, list) else [daten]:
            if not isinstance(produkt, dict):
                continue
            for v in produkt.get("hasVariant") or [produkt]:
                angebot = v.get("offers") or {}
                if isinstance(angebot, list):
                    angebot = angebot[0] if angebot else {}
                # Bei Aktionen steht der Normalpreis in priceSpecification
                regulaer = angebot.get("priceSpecification") or {}
                if isinstance(regulaer, list):
                    regulaer = regulaer[0] if regulaer else {}
                preis = regulaer.get("price") or angebot.get("price")
                waehrung = angebot.get("priceCurrency") or regulaer.get("priceCurrency")
                if preis:
                    yield str(v.get("name", "")).lower(), waehrung, float(preis)


def spulengroesse(name):
    treffer = re.search(r"(\d+(?:[.,]\d+)?)\s?kg\b", name)
    return float(treffer[1].replace(",", ".")) if treffer else None


def waehle(liste, kg):
    """Normalpreis der passenden Spulengröße; Refill, wenn es eins gibt."""
    passend = [v for v in liste if spulengroesse(v[0]) in (None, kg)]
    refill = [v for v in passend if "refill" in v[0]]
    preise = [preis for _, _, preis in refill or passend]
    return round(min(preise), 2) if preise else None


def lade(pfad):
    anfrage = urllib.request.Request(SHOP + pfad, headers=KOPF)
    with urllib.request.urlopen(anfrage, timeout=30) as antwort:
        return antwort.read().decode("utf-8", "replace")


def main():
    nur_zeigen = "--zeigen" in sys.argv[1:]
    daten = json.load(open(ZIEL, encoding="utf-8"))
    eintraege = daten.setdefault("items", {})
    gelesen, fremd, fehler = 0, 0, []

    for name, (pfad, kg, titel) in PRODUKTE.items():
        try:
            alle = list(varianten(lade(pfad)))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            fehler.append(f"{name}: {e}")
            continue
        alle = [v for v in alle if v[0].startswith(titel)]  # eingestellte Produkte leiten auf ein anderes um
        euro = [v for v in alle if v[1] == "EUR"]
        if alle and not euro:
            fremd += 1
            continue
        preis = waehle(euro, kg)
        if not preis:
            fehler.append(f"{name}: kein Preis auf der Seite gefunden")
            continue
        gelesen += 1
        alt = eintraege.get(name, {}).get("price")
        if alt and not 0.4 <= preis / alt <= 2.5:  # Schutz vor falsch gelesenen Seiten
            fehler.append(f"{name}: {alt} -> {preis} ist unplausibel, nicht übernommen")
            continue
        if alt != preis:
            print(f"{name}: {alt} -> {preis} €")
        eintraege[name] = {"price": preis, "kg": kg, "stand": datetime.date.today().isoformat()}
        time.sleep(0.5)

    for zeile in fehler:
        print("Nicht gelesen –", zeile)
    print(f"{gelesen} von {len(PRODUKTE)} Preisen gelesen.")
    if not gelesen:
        grund = "Der Shop hat auf eine andere Region umgeleitet (keine Europreise)." if fremd else "Shop nicht lesbar."
        sys.exit(grund + " prices.json bleibt unverändert – bitte aus Deutschland starten.")
    if not nur_zeigen:
        daten["updated"] = datetime.date.today().isoformat()
        with open(ZIEL, "w", encoding="utf-8") as datei:
            json.dump(daten, datei, ensure_ascii=False, indent=2)
            datei.write("\n")


if __name__ == "__main__":
    main()
