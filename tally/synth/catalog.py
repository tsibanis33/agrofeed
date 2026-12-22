"""Coined names and what each sample company trades in. No real company is named.

Every company has a trade of its own (`Trade`): what it sells, to whom, what it buys and from whom. The generator reads all
of it from here and knows no item or customer by name."""
from __future__ import annotations

from dataclasses import dataclass

SURNAMES = [
    "Παπαδάκης", "Γεωργίου", "Νικολαΐδης", "Καραγιάννης", "Δημητρόπουλος", "Αθανασίου", "Ζαφειρίου", "Μπαλτάς",
    "Τσιρίγος", "Λαζαρίδης", "Κωστόπουλος", "Αναστασίου", "Χατζής", "Οικονόμου", "Σταμάτης", "Ρεντζής",
    "Βλαχογιάννης", "Πετρίδης", "Μαυρίδης", "Ζήσης", "Καλογεράκης", "Μουρτζής", "Φωτίου", "Τζιόλας", "Γκούμας",
    "Μπέλλος", "Σιώζος", "Ντάφος", "Καραμπάς", "Παλαιολόγος", "Ξανθόπουλος", "Ράπτης", "Κουτσός", "Σαρρής",
    "Τσακίρης", "Λιόλιος", "Μπακάλης", "Πλιάκας", "Γαλάνης", "Ζέρβας", "Κυρίτσης", "Αλεξίου", "Βασιλείου",
    "Δούκας", "Θεοχάρης", "Ιωαννίδης", "Μανωλάς", "Νάκος", "Πούλιος", "Σπανός",
]
FIRST = ["Γ.", "Δ.", "Κ.", "Ν.", "Α.", "Ι.", "Π.", "Χ.", "Ε.", "Σ.", "Θ.", "Β.", "Μ.", "Λ."]
PLACES = [
    ("Λάρισα", "Α' Λάρισας"), ("Τύρναβος", "Λάρισας"), ("Φάρσαλα", "Λάρισας"), ("Ελασσόνα", "Λάρισας"),
    ("Τρίκαλα", "Τρικάλων"), ("Καρδίτσα", "Καρδίτσας"), ("Βόλος", "Βόλου"), ("Αλμυρός", "Βόλου"),
    ("Κατερίνη", "Κατερίνης"), ("Βέροια", "Βέροιας"), ("Γιαννιτσά", "Γιαννιτσών"), ("Λαμία", "Λαμίας"),
    ("Δομοκός", "Λαμίας"), ("Ιωάννινα", "Ιωαννίνων"), ("Άρτα", "Άρτας"), ("Αγρίνιο", "Αγρινίου"),
    ("Κοζάνη", "Κοζάνης"), ("Θήβα", "Θηβών"), ("Χαλκίδα", "Χαλκίδας"), ("Σέρρες", "Σερρών"),
    ("Αθήνα", "Α' Αθηνών"), ("Θεσσαλονίκη", "Α' Θεσσαλονίκης"), ("Πάτρα", "Α' Πατρών"), ("Ηράκλειο", "Ηρακλείου"),
]


@dataclass(frozen=True)
class Item:
    code: str
    el: str
    en: str
    unit: str
    price: float  # before VAT: the selling price of a product, the purchase price of anything else
    vat: float
    group: str


@dataclass(frozen=True)
class Customers:
    category: str
    pattern: str  # {s} surname, {f} initial, {p} place
    share: float
    value: tuple[int, int]  # net value of an invoice line, EUR
    buys: tuple[str, ...]
    days: tuple[int, ...] = (30, 60, 60, 90)
    monthly: bool = False  # delivery notes through the month, one invoice at its end

    @property
    def large(self) -> bool:
        return self.value[1] > 5000


@dataclass(frozen=True)
class Supplier:
    key: str  # its part in the story: goods1-3 seasonal, eu1-2 intra-EU, the rest as named
    category: str
    pattern: str
    freq: str
    value: tuple[int, int]  # net value of an invoice line, EUR
    items: tuple[str, ...]  # codes of the trade's products or of OTHER_ITEMS / the trade's materials
    country: str = "GR"


@dataclass(frozen=True)
class Trade:
    products: tuple[Item, ...]
    customers: tuple[Customers, ...]
    suppliers: tuple[Supplier, ...]
    foreign_buys: tuple[str, ...]
    high: tuple[int, ...]  # months that sell more
    low: tuple[int, ...]
    stock_up: tuple[int, ...]  # months the seasonal suppliers deliver most
    materials: tuple[Item, ...] = ()
    cost: float = 0.72  # purchase price of a product against its selling price


FOREIGN_CUSTOMERS = [
    ("Kyrenvale Trading Ltd", "CY", "Λευκωσία", "CY10234567X"),
    ("Strumavel Trade EOOD", "BG", "Petrich", "BG204512378"),
]
FOREIGN_CITY = {"NL": "Rotterdam", "IT": "Ravenna"}

# units that come in fractions; everything else is counted in whole pieces
FRACTIONAL = {"ΤΝ", "ΚΙΛ"}


def _products(vat: float, unit: str, group: str, *rows) -> tuple[Item, ...]:
    return tuple(Item(code, el, en, unit, price, vat, group) for code, el, en, price in rows)


# what every company buys whatever it trades in
OTHER_ITEMS = (
    Item("BOX", "Χαρτοκιβώτιο τυπωμένο", "Printed carton box", "ΤΕΜ", 0.62, 24.0, "Συσκευασία"),
    Item("TRN", "Οδική μεταφορά εμπορευμάτων", "Road haulage of goods", "ΔΡΟΜ", 260, 24.0, "Υπηρεσία"),
    Item("KWH", "Ηλεκτρική ενέργεια", "Electricity", "KWh", 0.142, 6.0, "Υπηρεσία"),
    Item("DSL", "Πετρέλαιο κίνησης", "Diesel", "ΛΙΤ", 1.38, 24.0, "Αναλώσιμο"),
    Item("SRV", "Συντήρηση εξοπλισμού και ανυψωτικών", "Equipment and forklift service", "ΤΕΜ", 1850, 24.0, "Υπηρεσία"),
    Item("LAB", "Ποιοτικός έλεγχος δειγμάτων", "Quality tests on samples", "ΤΕΜ", 38, 24.0, "Υπηρεσία"),
    Item("INS", "Ασφάλιστρα εγκαταστάσεων και αποθεμάτων", "Premises and stock insurance", "ΤΕΜ", 4200, 0.0, "Υπηρεσία"),
)
OTHER_SUPPLIERS = (
    Supplier("packaging", "Συσκευασία", "Κυτιοποιία {s} Α.Ε.", "monthly", (1600, 6400), ("BOX",)),
    Supplier("truck1", "Μεταφορές", "Μεταφορική {s} {f} Ο.Ε.", "weekly", (1000, 3600), ("TRN",)),
    Supplier("truck2", "Μεταφορές", "Διεθνείς Μεταφορές {s} Ι.Κ.Ε.", "weekly", (1000, 3600), ("TRN",)),
    Supplier("power", "Ενέργεια", "Ενεργειακή Θεσσαλίας Α.Ε.", "monthly", (9000, 16000), ("KWH",)),
    Supplier("diesel", "Καύσιμα", "Καύσιμα {s} Α.Ε.", "biweekly", (2000, 6200), ("DSL",)),
    Supplier("maint", "Συντήρηση", "Τεχνική Συντήρηση {s} {f}", "rare", (1850, 3700), ("SRV",)),
    Supplier("lab", "Ποιοτικός έλεγχος", "Εργαστήριο Ελέγχου {s}", "monthly", (760, 2300), ("LAB",)),
    Supplier("ins", "Ασφάλιστρα", "Ασφαλιστική Πεδιάδας Α.Ε.", "quarterly", (4200, 8400), ("INS",)),
)
# supplier categories that are expenses, not goods for resale or for production
EXPENSES = {s.category for s in OTHER_SUPPLIERS}

# VAT: basic foods at 13 %, electricity at 6 %, everything else here at 24 %; insurance carries none.
CONSUMER = Trade(  # makes cleaning products, trades paper goods and basic foods
    products=(
        *_products(24.0, "ΚΙΒ", "Έτοιμο προϊόν",
                   ("DET", "Απορρυπαντικό πλυντηρίου ρούχων 4 lt", "Laundry detergent 4 l", 38.0),
                   ("DIS", "Υγρό πιάτων 750 ml", "Dishwashing liquid 750 ml", 16.5),
                   ("CLN", "Καθαριστικό γενικής χρήσης 1 lt", "All-purpose cleaner 1 l", 18.2),
                   ("SOP", "Κρεμοσάπουνο 5 lt", "Liquid hand soap 5 l", 21.0)),
        *_products(24.0, "ΚΙΒ", "Εμπόρευμα",
                   ("TOI", "Χαρτί υγείας επαγγελματικό", "Professional toilet paper", 24.0),
                   ("KIT", "Χαρτί κουζίνας", "Kitchen paper rolls", 19.5),
                   ("NAP", "Χαρτοπετσέτες εστίασης", "Catering napkins", 14.8),
                   ("BAG", "Σακούλες απορριμμάτων", "Refuse bags", 22.4),
                   ("CUP", "Ποτήρια μιας χρήσης χάρτινα", "Disposable paper cups", 31.0)),
        *_products(13.0, "ΚΙΒ", "Εμπόρευμα",
                   ("PAS", "Ζυμαρικά 500 g", "Pasta 500 g", 17.6),
                   ("RIC", "Ρύζι 1 kg", "Rice 1 kg", 19.8),
                   ("SUG", "Ζάχαρη 1 kg", "Sugar 1 kg", 11.9))),
    customers=(
        Customers("Αλυσίδα καταστημάτων", "Σούπερ Μάρκετ {p} {s} Α.Ε.", 0.12, (4500, 12500), ("DET", "TOI", "PAS", "KIT")),
        Customers("Χονδρεμπόριο", "Χονδρεμπορική {s} {f} Ο.Ε.", 0.22, (3600, 11700), ("DET", "DIS", "CLN", "RIC")),
        Customers("Ξενοδοχεία", "Ξενοδοχειακή {p} {s} Α.Ε.", 0.14, (1800, 8000), ("SOP", "TOI", "CLN", "NAP")),
        Customers("Λιανική", "{s} {f} - Παντοπωλείο", 0.30, (450, 2600), ("DIS", "PAS", "SUG", "KIT"), (30, 60)),
        Customers("Κοινοπραξία αγορών", "Κοινοπραξία Καταστημάτων {p}", 0.07, (2700, 10800), ("DET", "TOI", "RIC", "BAG"), monthly=True),
        Customers("Εστίαση", "Εστίαση {s} & ΣΙΑ Ε.Ε.", 0.15, (450, 2200), ("NAP", "CUP", "DIS", "BAG"), (30, 60))),
    suppliers=(
        Supplier("goods1", "Χαρτικά", "Χαρτοβιομηχανική {s} Α.Ε.", "seasonal", (8000, 36000), ("TOI", "KIT")),
        Supplier("goods2", "Τρόφιμα", "Τρόφιμα {s} Ο.Ε.", "seasonal", (8000, 36000), ("PAS", "RIC")),
        Supplier("goods3", "Τρόφιμα", "Εμπορική Τροφίμων {s} Α.Ε.", "seasonal", (8000, 36000), ("SUG", "RIC")),
        Supplier("goods4", "Χαρτικά", "Χάρτινα Είδη {p} Α.Ε.", "weekly", (6000, 28000), ("NAP", "CUP")),
        Supplier("goods5", "Πλαστικά", "Πλαστική {s} Α.Β.Ε.Ε.", "biweekly", (6000, 30000), ("BAG",)),
        Supplier("eu1", "Πρώτες ύλες", "Nordhaven Ingredients B.V.", "bulk", (49000, 106000), ("SRF",), "NL"),
        Supplier("eu2", "Πρώτες ύλες", "Valtero Chimica S.r.l.", "bulk", (49000, 106000), ("SRF",), "IT"),
        Supplier("mat1", "Πρώτες ύλες", "Χημικά {s} Α.Ε.", "monthly", (4000, 20000), ("PRF", "SLT")),
        Supplier("mat2", "Πρώτες ύλες", "Φιάλες & Πώματα {p} Ε.Π.Ε.", "monthly", (1200, 6000), ("BTL",)),
        *OTHER_SUPPLIERS),
    materials=(
        Item("SRF", "Τασιενεργά για απορρυπαντικά", "Surfactants for detergents", "ΤΝ", 1450, 24.0, "Πρώτη ύλη"),
        Item("PRF", "Άρωμα απορρυπαντικών", "Detergent fragrance", "ΚΙΛ", 14.5, 24.0, "Πρώτη ύλη"),
        Item("SLT", "Ανθρακικό νάτριο", "Sodium carbonate", "ΤΝ", 420, 24.0, "Πρώτη ύλη"),
        Item("BTL", "Φιάλη πλαστική με πώμα", "Plastic bottle with cap", "ΤΕΜ", 0.18, 24.0, "Πρώτη ύλη")),
    foreign_buys=("DET", "CLN", "TOI"), high=(5, 6, 7, 11, 12), low=(1, 2), stock_up=(4, 5, 6, 10, 11))

FOOD = Trade(  # wholesale of food and drinks
    products=(
        *_products(13.0, "ΚΙΒ", "Εμπόρευμα",
                   ("OIL", "Ελαιόλαδο εξαιρετικό παρθένο 5 lt", "Extra virgin olive oil 5 l", 142.0),
                   ("PAS", "Ζυμαρικά 500 g", "Pasta 500 g", 17.6),
                   ("RIC", "Ρύζι 1 kg", "Rice 1 kg", 19.8),
                   ("FLR", "Αλεύρι για όλες τις χρήσεις 1 kg", "All-purpose flour 1 kg", 9.8),
                   ("TOM", "Τοματοπολτός 410 g", "Tomato paste 410 g", 21.5),
                   ("LEG", "Φακές 500 g", "Lentils 500 g", 26.0),
                   ("CHE", "Φέτα σε άλμη 1 kg", "Feta in brine 1 kg", 88.0),
                   ("HON", "Μέλι 1 kg", "Honey 1 kg", 96.0)),
        *_products(24.0, "ΚΙΒ", "Εμπόρευμα",
                   ("WIN", "Οίνος λευκός 750 ml", "White wine 750 ml", 46.0),
                   ("BEE", "Μπίρα 500 ml", "Beer 500 ml", 23.5))),
    customers=(
        Customers("Αλυσίδα καταστημάτων", "Σούπερ Μάρκετ {p} {s} Α.Ε.", 0.18, (4500, 12500), ("OIL", "PAS", "CHE", "BEE")),
        Customers("Ξενοδοχεία", "Ξενοδοχειακή {p} {s} Α.Ε.", 0.18, (2500, 9000), ("OIL", "CHE", "WIN", "BEE")),
        Customers("Εστίαση", "Εστιατόριο {s} {f}", 0.27, (450, 2600), ("OIL", "CHE", "WIN", "TOM"), (30, 60)),
        Customers("Λιανική", "{s} {f} - Παντοπωλείο", 0.22, (450, 2200), ("PAS", "RIC", "LEG", "HON"), (30, 60)),
        Customers("Κοινοπραξία αγορών", "Κοινοπραξία Καταστημάτων {p}", 0.15, (2700, 10000), ("PAS", "FLR", "OIL", "LEG"), monthly=True)),
    suppliers=(
        Supplier("goods1", "Τρόφιμα", "Ελαιουργική {s} Α.Ε.", "seasonal", (5000, 25000), ("OIL",)),
        Supplier("goods2", "Τρόφιμα", "Όσπρια & Ρύζι {s} Ο.Ε.", "seasonal", (5000, 25000), ("LEG", "RIC")),
        Supplier("goods3", "Τρόφιμα", "Κονσερβοποιία {s} Α.Ε.", "seasonal", (5000, 25000), ("TOM",)),
        Supplier("goods4", "Τρόφιμα", "Αλευρόμυλοι {p} {s} Α.Ε.", "weekly", (4500, 22000), ("FLR",)),
        Supplier("goods5", "Τρόφιμα", "Τυροκομική {s} Α.Β.Ε.Ε.", "biweekly", (6000, 30000), ("CHE",)),
        Supplier("eu1", "Ποτά", "Nordhaven Brewers B.V.", "bulk", (49000, 106000), ("BEE",), "NL"),
        Supplier("eu2", "Τρόφιμα", "Pastificio Valtero S.r.l.", "bulk", (49000, 106000), ("PAS",), "IT"),
        Supplier("mat1", "Ποτά", "Οινοποιία {s} Α.Ε.", "monthly", (4000, 20000), ("WIN",)),
        Supplier("mat2", "Τρόφιμα", "Μελισσοκομική {p} {s} Ε.Π.Ε.", "monthly", (1200, 6000), ("HON",)),
        *OTHER_SUPPLIERS),
    foreign_buys=("OIL", "CHE", "HON"), high=(6, 7, 8, 12), low=(1, 2), stock_up=(5, 6, 9, 10, 11))

BUILDING = Trade(  # building materials
    products=(
        *_products(24.0, "ΤΕΜ", "Εμπόρευμα",
                   ("CEM", "Τσιμέντο 25 kg", "Cement 25 kg", 4.6),
                   ("ADH", "Κόλλα πλακιδίων 25 kg", "Tile adhesive 25 kg", 9.4),
                   ("PLA", "Σοβάς έτοιμος 25 kg", "Ready-mixed plaster 25 kg", 6.2),
                   ("PNT", "Πλαστικό χρώμα 9 lt", "Emulsion paint 9 l", 38.0),
                   ("EPS", "Θερμομονωτική πλάκα 5 cm", "Thermal insulation board 5 cm", 5.8),
                   ("GYP", "Γυψοσανίδα 12,5 mm", "Plasterboard 12.5 mm", 8.9),
                   ("SEA", "Στεγανωτικό ταρατσών 13 kg", "Roof sealant 13 kg", 44.0),
                   ("TUB", "Σωλήνας PVC 3 m", "PVC pipe 3 m", 7.3)),
        *_products(24.0, "Μ2", "Εμπόρευμα", ("TIL", "Πλακάκι δαπέδου 60×60", "Floor tile 60×60", 14.5))),
    customers=(
        Customers("Τεχνικές εταιρείες", "Τεχνική {p} {s} Α.Ε.", 0.24, (4000, 12500), ("CEM", "EPS", "GYP", "TIL")),
        Customers("Εργολάβοι", "Κατασκευές {s} {f}", 0.30, (700, 4200), ("ADH", "PLA", "PNT", "SEA")),
        Customers("Καταστήματα δομικών", "Οικοδομικά Υλικά {s} & ΣΙΑ Ε.Ε.", 0.31, (450, 2800), ("CEM", "ADH", "PNT", "TUB"), (30, 60)),
        Customers("Κοινοπραξία έργων", "Κοινοπραξία Έργων {p}", 0.15, (2700, 10800), ("CEM", "PLA", "EPS", "TUB"), monthly=True)),
    suppliers=(
        Supplier("goods1", "Κονιάματα", "Τσιμέντα {s} Α.Ε.", "seasonal", (5000, 25000), ("CEM",)),
        Supplier("goods2", "Κονιάματα", "Κονιάματα {s} Ο.Ε.", "seasonal", (5000, 25000), ("ADH", "PLA")),
        Supplier("goods3", "Μονωτικά", "Μονωτικά Υλικά {s} Α.Ε.", "seasonal", (5000, 25000), ("EPS", "SEA")),
        Supplier("goods4", "Ξηρά δόμηση", "Γυψοσανίδες {p} {s} Α.Ε.", "weekly", (4500, 22000), ("GYP",)),
        Supplier("goods5", "Χρώματα", "Χρωματουργία {s} Α.Β.Ε.Ε.", "biweekly", (6000, 30000), ("PNT",)),
        Supplier("eu1", "Μονωτικά", "Nordhaven Insulation B.V.", "bulk", (49000, 106000), ("EPS",), "NL"),
        Supplier("eu2", "Πλακάκια", "Ceramiche Valtero S.r.l.", "bulk", (49000, 106000), ("TIL",), "IT"),
        Supplier("mat1", "Υδραυλικά", "Πλαστικοί Σωλήνες {s} Α.Ε.", "monthly", (4000, 20000), ("TUB",)),
        Supplier("mat2", "Χρώματα", "Στεγανωτικά {p} {s} Ε.Π.Ε.", "monthly", (1200, 6000), ("SEA",)),
        *OTHER_SUPPLIERS),
    foreign_buys=("TIL", "PNT", "SEA"), high=(4, 5, 6, 9, 10), low=(1, 8, 12), stock_up=(3, 4, 5, 9, 10))

ELECTRICAL = Trade(  # electrical goods, tools and spare parts
    products=_products(24.0, "ΤΕΜ", "Εμπόρευμα",
                   ("CAB", "Καλώδιο NYM 3×1,5 κουλούρα 100 m", "NYM cable 3×1.5, 100 m coil", 58.0),
                   ("LED", "Φωτιστικό LED οροφής 36 W", "LED ceiling light 36 W", 27.5),
                   ("SWI", "Διακόπτης τοίχου", "Wall switch", 3.9),
                   ("BRK", "Μικροαυτόματος 16 A", "Circuit breaker 16 A", 4.8),
                   ("PAN", "Ηλεκτρικός πίνακας 24 θέσεων", "Distribution board, 24-way", 41.0),
                   ("DRL", "Δραπανοκατσάβιδο 18 V", "Cordless drill driver 18 V", 118.0),
                   ("MOT", "Ηλεκτροκινητήρας 1,5 kW", "Electric motor 1.5 kW", 164.0),
                   ("BRG", "Ρουλεμάν 6205", "Ball bearing 6205", 5.6),
                   ("BLT", "Ιμάντας μετάδοσης", "Drive belt", 8.7)),
    customers=(
        Customers("Βιομηχανία", "Βιομηχανική {p} {s} Α.Ε.", 0.20, (4000, 12000), ("MOT", "BRG", "BLT", "CAB")),
        Customers("Ηλεκτρολόγοι", "Ηλεκτρολογικές Εγκαταστάσεις {s} {f}", 0.32, (450, 2800), ("CAB", "SWI", "BRK", "PAN"), (30, 60)),
        Customers("Καταστήματα", "Ηλεκτρολογικό Υλικό {s} & ΣΙΑ Ε.Ε.", 0.33, (500, 3600), ("LED", "SWI", "CAB", "DRL"), (30, 60)),
        Customers("Τεχνικές εταιρείες", "Κοινοπραξία Έργων {p}", 0.15, (2700, 10800), ("CAB", "PAN", "LED", "BRK"), monthly=True)),
    suppliers=(
        Supplier("goods1", "Καλώδια", "Καλωδιουργία {s} Α.Ε.", "seasonal", (5000, 25000), ("CAB",)),
        Supplier("goods2", "Φωτισμός", "Φωτιστικά {s} Ο.Ε.", "seasonal", (5000, 25000), ("LED",)),
        Supplier("goods3", "Ηλεκτρολογικό υλικό", "Ηλεκτρολογικά Είδη {s} Α.Ε.", "seasonal", (5000, 25000), ("SWI", "BRK")),
        Supplier("goods4", "Ηλεκτρολογικό υλικό", "Πίνακες {p} {s} Α.Ε.", "weekly", (4500, 22000), ("PAN",)),
        Supplier("goods5", "Εργαλεία", "Εργαλεία {s} Α.Β.Ε.Ε.", "biweekly", (6000, 30000), ("DRL",)),
        Supplier("eu1", "Εργαλεία", "Nordhaven Tools B.V.", "bulk", (49000, 106000), ("DRL",), "NL"),
        Supplier("eu2", "Ανταλλακτικά", "Motori Valtero S.r.l.", "bulk", (49000, 106000), ("MOT",), "IT"),
        Supplier("mat1", "Ανταλλακτικά", "Ρουλεμάν {s} Α.Ε.", "monthly", (4000, 20000), ("BRG",)),
        Supplier("mat2", "Ανταλλακτικά", "Ιμάντες {p} {s} Ε.Π.Ε.", "monthly", (1200, 6000), ("BLT",)),
        *OTHER_SUPPLIERS),
    foreign_buys=("CAB", "LED", "DRL"), high=(3, 4, 10, 11), low=(1, 8), stock_up=(2, 3, 9, 10, 11))

# further sample companies of an accounting office: Greek name, English name, tax number, city, size against the first, trade
CLIENTS = [
    ("Αλμυρέντα Τρόφιμα Α.Ε.", "Almyrenta Foods S.A.", "094431820", "Τρίκαλα", 0.45, FOOD),
    ("Πετρολίθη Δομικά Υλικά Ι.Κ.Ε.", "Petrolithi Building Materials P.C.", "801227634", "Κατερίνη", 0.3, BUILDING),
    ("Βολταρέμα Ηλεκτρολογικά Α.Β.Ε.Ε.", "Voltarema Electrical S.A.", "099367451", "Ιωάννινα", 0.6, ELECTRICAL),
]


def client(cid: str) -> dict:
    """What `generate` needs to make sample company number `cid`; the first is the configured one."""
    if cid == "1":
        return {}
    el, en, afm, city, size, trade = CLIENTS[(int(cid) - 2) % len(CLIENTS)]
    return dict(company=dict(NAME=el, NAME_EN=en, AFM=afm, CITY=city), size=size, trade=trade)
