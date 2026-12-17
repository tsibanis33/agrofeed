"""Names that must never appear in a demo: George's employer and real companies named in the
research map. Demos use coined names only. Checked by tests/test_demos.py on every page and file."""
from __future__ import annotations

import re

FORBIDDEN = [
    # employer and earlier projects
    "Navios", "Safe Bulkers", "Tsakos", "entegrate", "NavMend", "SIYA",
    # shipping and services named in the map
    "Unity Ship", "VG Shipmanagement", "BSM Hellas", "Navilands", "V.Ships", "Arkas", "Premium Bunkering",
    "Kyklades Maritime", "Mare Supply", "Plexidas", "Vivar", "ACE Logistics", "Stamoulis", "Delpa", "Eurotrans",
    "Euromare", "Kekeris", "SailWays", "Vlamis", "OceanScore", "Hecla", "Bureau Veritas", "TÜV", "Verifavia",
    # professional services
    "Logistismou", "FinancialTeam", "Zepos", "Kyriakides", "Koutalidis", "Bernitsas", "Karatzas", "Mega Insurance",
    "Brokers Union", "Infotrust", "Moneymarket",
    # tourism and food
    "Grecotel", "Ikos", "Mitsis", "Lampsa", "Zeus International", "Knossians", "YESTAY", "UPSTREET", "Blueground",
    "Mideast", "Gassi", "Filos Holidays", "Metropolitan DMC", "Vista Events", "Autohellas", "Evergood", "Goody's",
    "Flocafé", "McDonald", "Premier Capital", "KFC", "Food Plus", "Pax Hospitality", "PHC Group", "Mailo's",
    # trade and industry
    "Inter Cars", "Toyota", "Βιακάρ", "Kosmocar", "Star Automotive", "Κορωπούλης", "Berlin Packaging", "Matrix Pack",
    "Βαλαβάνης", "Kleemann", "Sarantis", "Korres", "Apivita", "Κερκυραϊκή", "Ζηδιανάκης", "Χάρμα", "Septem",
    "Δωδώνη", "Κουκάκη", "Κρι Κρι", "ΜΕΒΓΑΛ", "Aktor", "ΓΕΚ ΤΕΡΝΑ", "GreenSpark", "Clockwork", "OK Group",
    "Cordia", "Unison", "Redex", "Sarp FM", "Cowa", "Hellenic Healthcare", "Ιατρικό Αθηνών", "ΗΜΙΘΕΑ", "Euromedica",
    "ΙΑΣΩ", "HealthSpot", "Fortunet",
]

_RX = re.compile(r"(?<![\w])(" + "|".join(re.escape(n) for n in FORBIDDEN) + r")(?![\w])", re.IGNORECASE)


def find(text: str) -> list[str]:
    return sorted(set(m.group(1) for m in _RX.finditer(text or "")))
