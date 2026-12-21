"""Coined names and the product list of a mid-size feed mill. No real company is named."""
from __future__ import annotations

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
]

# customer kinds: (category, name pattern, share, tonnes per invoice (min, max), feeds they buy)
CUSTOMER_KINDS = [
    ("Πτηνοτροφία", "Πτηνοτροφική {s} {f} Ο.Ε.", 0.22, (8, 26), ["BR1", "BR2", "BR3", "LAY"]),
    ("Χοιροτροφία", "Χοιροτροφική {p} {s} Α.Ε.", 0.12, (10, 28), ["SOW", "PIG"]),
    ("Βοοτροφία", "Βουστάσιο {s} {f}", 0.14, (4, 18), ["DAI", "BEF"]),
    ("Αιγοπροβατοτροφία", "{s} {f} - Κτηνοτροφική μονάδα", 0.30, (1, 6), ["SHE", "GOA", "LMB", "CON"]),
    ("Συνεταιρισμός", "Κτηνοτροφικός Συνεταιρισμός {p}", 0.07, (6, 24), ["SHE", "DAI", "CON", "LAY"]),
    ("Κατάστημα εφοδίων", "Γεωργικά Εφόδια {s} & ΣΙΑ Ε.Ε.", 0.15, (1, 5), ["CON", "LAY", "SHE", "ORG"]),
]
FOREIGN_CUSTOMERS = [
    ("Kyrenia Livestock Ltd", "CY", "Λευκωσία", "CY10234567X"),
    ("Struma Farm Supplies EOOD", "BG", "Petrich", "BG204512378"),
]

# finished feeds: code, Greek, English, price per tonne before VAT
FEEDS = [
    ("BR1", "Φύραμα κοτόπουλου πάχυνσης Starter", "Broiler starter mash", 520),
    ("BR2", "Φύραμα κοτόπουλου πάχυνσης Grower", "Broiler grower mash", 495),
    ("BR3", "Φύραμα κοτόπουλου πάχυνσης Finisher", "Broiler finisher mash", 480),
    ("LAY", "Φύραμα ωοτόκων ορνίθων", "Layer mash", 430),
    ("SOW", "Φύραμα χοιρομητέρων", "Sow feed", 455),
    ("PIG", "Φύραμα χοίρων πάχυνσης", "Finishing pig feed", 410),
    ("DAI", "Σύνθετη τροφή αγελάδων γαλακτοπαραγωγής 20%", "Dairy cow compound 20%", 385),
    ("BEF", "Σύνθετη τροφή μόσχων πάχυνσης", "Beef cattle compound", 360),
    ("SHE", "Σύνθετη τροφή προβάτων γαλακτοπαραγωγής", "Dairy sheep compound", 375),
    ("GOA", "Σύνθετη τροφή αιγών", "Goat compound", 370),
    ("LMB", "Τροφή αρνιών εκτροφής (pellet)", "Lamb rearing pellet", 445),
    ("CON", "Συμπυκνωμένη τροφή αιγοπροβάτων 40% σε σάκο 40 kg", "Sheep and goat concentrate 40%, 40 kg sacks", 560),
    ("ORG", "Βιολογική τροφή ωοτόκων", "Organic layer feed", 640),
]

# VAT: feed prepared for livestock and the by-products of the food industries are at 6 % (VAT code, Annex III par. 31, since
# 1.10.2021), feed maize too (par. 18); other cereals and oils at 13 %. Items not listed take their supplier's rate.
FEED_VAT = 6.0
ITEM_VAT = {"CRN": 6.0, "BAR": 13.0, "WHT": 13.0, "BRN": 6.0, "SUN": 6.0, "SOL": 13.0, "SOY": 6.0, "PMX": 6.0, "DCP": 24.0,
            "LIM": 24.0, "SAL": 13.0}

# further sample companies of an accounting office: Greek name, English name, tax number, city, size against the first
CLIENTS = [
    ("Θεσσαλικά Φυράματα Α.Ε.", "Thessaly Mash S.A.", "094431820", "Τρίκαλα", 0.45),
    ("Κτηνοτροφικά Εφόδια Πιερίας Ι.Κ.Ε.", "Pieria Livestock Supplies P.C.", "801227634", "Κατερίνη", 0.3),
    ("Μύλοι Ζωοτροφών Ηπείρου Α.Β.Ε.Ε.", "Epirus Feed Mills S.A.", "099367451", "Ιωάννινα", 0.6),
]

# supplier kinds: key, category, name, country, VAT %, items (code, Greek, English, unit, price), how often
SUPPLIERS = [
    ("grain1", "Σιτηρά", "Σιτεμπορική {s} Α.Ε.", "GR", 13, [("CRN", "Καλαμπόκι κτηνοτροφικό", "Feed maize", "ΤΝ", 215)], "harvest"),
    ("grain2", "Σιτηρά", "Δημητριακά {s} Ο.Ε.", "GR", 13, [("BAR", "Κριθάρι κτηνοτροφικό", "Feed barley", "ΤΝ", 205), ("WHT", "Σιτάρι κτηνοτροφικό", "Feed wheat", "ΤΝ", 225)], "harvest"),
    ("grain3", "Σιτηρά", "Αγροτικά Προϊόντα {s} Α.Ε.", "GR", 13, [("CRN", "Καλαμπόκι κτηνοτροφικό", "Feed maize", "ΤΝ", 218)], "harvest"),
    ("bran", "Υποπροϊόντα", "Αλευρόμυλοι {p} Α.Ε.", "GR", 13, [("BRN", "Πίτυρα σίτου", "Wheat bran", "ΤΝ", 190)], "weekly"),
    ("sun", "Πρωτεϊνούχα", "Ελαιουργική {s} Α.Β.Ε.Ε.", "GR", 13, [("SUN", "Ηλιάλευρο 34%", "Sunflower meal 34%", "ΤΝ", 265), ("SOL", "Σογιέλαιο", "Soybean oil", "ΤΝ", 1150)], "biweekly"),
    ("soyNL", "Πρωτεϊνούχα", "Nordhaven Proteins B.V.", "NL", 0, [("SOY", "Σογιάλευρο 47%", "Soybean meal 47%", "ΤΝ", 410)], "soy"),
    ("soyIT", "Πρωτεϊνούχα", "Agricola Valtero S.r.l.", "IT", 0, [("SOY", "Σογιάλευρο 47%", "Soybean meal 47%", "ΤΝ", 405)], "soy"),
    ("premix", "Βιταμίνες & premix", "Βιοχημική {s} Α.Ε.", "GR", 24, [("PMX", "Premix βιταμινών-ιχνοστοιχείων", "Vitamin and trace mineral premix", "ΚΙΛ", 2.9), ("DCP", "Φωσφορικό διασβέστιο", "Dicalcium phosphate", "ΤΝ", 690)], "monthly"),
    ("lime", "Ορυκτά", "Λατομεία {p} Ε.Π.Ε.", "GR", 24, [("LIM", "Ασβεστόλιθος κοκκώδης", "Limestone grit", "ΤΝ", 48), ("SAL", "Αλάτι κτηνοτροφικό", "Feed salt", "ΤΝ", 95)], "monthly"),
    ("sacks", "Συσκευασία", "Πλαστικά Σάκων {s} Α.Ε.", "GR", 24, [("BAG", "Σάκος πολυπροπυλενίου 40 kg τυπωμένος", "Printed PP sack 40 kg", "ΤΕΜ", 0.32)], "monthly"),
    ("truck1", "Μεταφορές", "Μεταφορική {s} {f} Ο.Ε.", "GR", 24, [("TRN", "Οδική μεταφορά χύδην", "Bulk road haulage", "ΔΡΟΜ", 260)], "weekly"),
    ("truck2", "Μεταφορές", "Διεθνείς Μεταφορές {s} Ι.Κ.Ε.", "GR", 24, [("TRN", "Οδική μεταφορά χύδην", "Bulk road haulage", "ΔΡΟΜ", 240)], "weekly"),
    ("power", "Ενέργεια", "Ενεργειακή Θεσσαλίας Α.Ε.", "GR", 6, [("KWH", "Ηλεκτρική ενέργεια μέσης τάσης", "Medium-voltage electricity", "KWh", 0.142)], "monthly"),
    ("diesel", "Καύσιμα", "Καύσιμα {s} Α.Ε.", "GR", 24, [("DSL", "Πετρέλαιο κίνησης", "Diesel", "ΛΙΤ", 1.38)], "biweekly"),
    ("maint", "Συντήρηση", "Μηχανουργική {s} {f}", "GR", 24, [("SRV", "Συντήρηση σφυρόμυλου και πελλετοποιητή", "Hammer mill and pellet press service", "ΤΕΜ", 1850)], "rare"),
    ("lab", "Αναλύσεις", "Εργαστήριο Αναλύσεων {s}", "GR", 24, [("LAB", "Χημικές αναλύσεις πρώτων υλών", "Raw material lab analyses", "ΤΕΜ", 38)], "monthly"),
    ("ins", "Ασφάλιστρα", "Ασφαλιστική Πεδιάδας Α.Ε.", "GR", 0, [("INS", "Ασφάλιστρα εγκαταστάσεων και αποθεμάτων", "Plant and stock insurance", "ΤΕΜ", 4200)], "quarterly"),
]


def client(cid: str) -> dict:
    """What `generate` needs to make sample company number `cid`; the first is the configured one."""
    if cid == "1":
        return {}
    el, en, afm, city, size = CLIENTS[(int(cid) - 2) % len(CLIENTS)]
    return dict(company=dict(NAME=el, NAME_EN=en, AFM=afm, CITY=city), size=size)
