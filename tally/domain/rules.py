"""Every check the reconciliation runs: code, area, severity, the title in both languages and what to do about it.
The same list feeds the pages, the API, the assistant server and the tests."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    code: str
    area: str  # sales, purchases, bank, compliance, vat
    severity: str  # high, medium, low
    el: str
    en: str
    action_el: str
    action_en: str
    basis_el: str = ""
    basis_en: str = ""


RULES: dict[str, Rule] = {r.code: r for r in [
    # --- sales against myDATA ---
    Rule("S01", "sales", "high", "Τιμολόγιο πώλησης χωρίς MARK", "Sales invoice without a MARK",
         "Διορθώστε την αιτία (π.χ. ΑΦΜ πελάτη) και εκδώστε το ξανά μέσω του παρόχου ηλεκτρονικής τιμολόγησης.",
         "Fix the cause (e.g. the customer's tax number) and issue it again through the e-invoicing provider.",
         "Κάθε παραστατικό εσόδων διαβιβάζεται στο myDATA (ν. 4308/2014, Α.1138/2020).",
         "Every income document is transmitted to myDATA (Law 4308/2014, decision A.1138/2020)."),
    Rule("S02", "sales", "high", "Ποσά διαφέρουν από το myDATA", "Amounts differ from myDATA",
         "Το παραστατικό άλλαξε μετά τη διαβίβαση: ακυρώστε και επαναεκδώστε ή εκδώστε πιστωτικό.",
         "The document was changed after it was sent: cancel and reissue, or issue a credit note."),
    Rule("S03", "sales", "high", "Ακυρωμένο στα βιβλία, ενεργό στο myDATA", "Cancelled in the books, live in myDATA",
         "Στείλτε ακύρωση του MARK, αλλιώς το έσοδο και ο ΦΠΑ μετρούν στη δήλωση.",
         "Send the cancellation of the MARK, or the income and its VAT count in the return."),
    Rule("S04", "sales", "high", "Στο myDATA, όχι στα βιβλία", "In myDATA, not in the books",
         "Βρείτε γιατί λείπει από το ERP (διαγραφή μετά τη διαβίβαση;) και καταχωρήστε ή ακυρώστε.",
         "Find out why it is missing from the ERP (deleted after sending?) and book it or cancel it."),
    Rule("S05", "sales", "low", "Ο MARK δεν γράφτηκε στο ERP", "MARK not written back to the ERP",
         "Το παραστατικό είναι στο myDATA· ενημερώστε το ERP με τον MARK.", "The document is in myDATA; update the ERP with its MARK."),
    Rule("S06", "sales", "medium", "Λείπει ο χαρακτηρισμός εσόδου", "Income classification missing",
         "Στείλτε τον χαρακτηρισμό (π.χ. E3_561_001) πριν τη δήλωση ΦΠΑ.", "Send the classification (e.g. E3_561_001) before the VAT return."),
    Rule("S07", "sales", "medium", "Δελτίο αποστολής χωρίς διαβίβαση", "Delivery note not transmitted",
         "Το ψηφιακό δελτίο αποστολής διαβιβάζεται πριν ξεκινήσει η μεταφορά.", "A digital delivery note is transmitted before the goods move."),
    Rule("S08", "sales", "high", "Δελτίο αποστολής χωρίς τιμολόγιο μετά τις 15 του επόμενου μήνα",
         "Delivery note not invoiced by the 15th of the next month",
         "Εκδώστε τιμολόγιο για τα δελτία του μήνα.", "Invoice the month's delivery notes.",
         "Το τιμολόγιο εκδίδεται έως τη 15η του επόμενου μήνα (ν. 4308/2014, άρθρο 11).",
         "The invoice is issued by the 15th of the following month (Law 4308/2014, art. 11)."),
    Rule("S09", "sales", "medium", "Πιστωτικό χωρίς συσχέτιση", "Credit note not linked to an invoice",
         "Συνδέστε το πιστωτικό με το τιμολόγιο που διορθώνει.", "Link the credit note to the invoice it corrects."),
    Rule("S10", "sales", "high", "Ενεργό στα βιβλία, ακυρωμένο στο myDATA", "Live in the books, cancelled in myDATA",
         "Αν η πώληση ισχύει, εκδώστε και διαβιβάστε νέο παραστατικό· αλλιώς ακυρώστε το και στο ERP.",
         "If the sale stands, issue and transmit a new document; otherwise cancel it in the ERP too."),
    Rule("S11", "sales", "high", "Τιμολόγιο εκτός παρόχου ηλεκτρονικής τιμολόγησης", "Invoice issued outside the e-invoicing provider",
         "Εκδώστε το ξανά μέσω του παρόχου (ή του timologio) και ακυρώστε τη διαβίβαση από το ERP.",
         "Issue it again through the provider (or timologio) and cancel what the ERP sent.",
         "Υποχρεωτική ηλεκτρονική τιμολόγηση B2B· η έκδοση με άλλο τρόπο θεωρείται μη έκδοση, πρόστιμο 50 % του ΦΠΑ (Ε.2004/2026, ν. 5104/2024).",
         "Mandatory B2B e-invoicing; issuing any other way counts as not issuing, fine 50 % of the VAT (E.2004/2026, Law 5104/2024)."),
    # --- delivery notes: loaded, received, invoiced ---
    Rule("D01", "delivery", "high", "Ο πελάτης παρέλαβε άλλη ποσότητα", "The customer received another quantity",
         "Αν έχει τιμολογηθεί, εκδώστε πιστωτικό για τη διαφορά· αλλιώς τιμολογήστε την ποσότητα που παραλήφθηκε.",
         "If it is invoiced, issue a credit note for the difference; otherwise invoice the quantity received.",
         "Η παραλαβή και οι ποσοτικές διαφορές καταγράφονται ψηφιακά, υποχρεωτικά από 1.1.2027 (Α.1123/2024, όπως ισχύει).",
         "Receipt and quantity differences are recorded digitally, mandatory from 1.1.2027 (decision A.1123/2024, as amended)."),
    Rule("D02", "delivery", "high", "Τιμολογήθηκε άλλη ποσότητα από των δελτίων", "Invoiced quantity differs from the delivery notes",
         "Συγκρίνετε με τα δελτία· διορθώστε με πιστωτικό ή συμπληρωματικό τιμολόγιο.",
         "Compare with the notes; correct with a credit note or an additional invoice."),
    Rule("D03", "delivery", "low", "Δελτίο χωρίς επιβεβαίωση παραλαβής", "Delivery note with no receipt confirmed",
         "Ζητήστε από τον πελάτη να επιβεβαιώσει την παραλαβή.", "Ask the customer to confirm the receipt.",
         "Υποχρεωτικό από 1.1.2027.", "Mandatory from 1.1.2027."),
    # --- purchases against myDATA ---
    Rule("P01", "purchases", "high", "Τιμολόγιο αγοράς στο myDATA, όχι στα βιβλία", "Purchase invoice in myDATA, not in the books",
         "Ζητήστε το τιμολόγιο και καταχωρήστε το· αλλιώς χάνεται ο ΦΠΑ εισροών και η ΑΑΔΕ βλέπει απόκλιση.",
         "Get the invoice and book it; otherwise the input VAT is lost and the tax authority sees a gap."),
    Rule("P02", "purchases", "high", "Στα βιβλία, ο προμηθευτής δεν το διαβίβασε", "In the books, the supplier did not transmit it",
         "Ζητήστε από τον προμηθευτή να το στείλει ή διαβιβάστε την παράλειψη ως λήπτης.",
         "Ask the supplier to send it, or report the omission yourself as the receiver."),
    Rule("P03", "purchases", "high", "Ποσά διαφέρουν από του προμηθευτή", "Amounts differ from the supplier's",
         "Συγκρίνετε με το έντυπο· ζητήστε διόρθωση από τον προμηθευτή ή διορθώστε την καταχώρηση.",
         "Compare with the paper invoice; ask the supplier to correct, or correct the entry."),
    Rule("P04", "purchases", "medium", "Δεν έχει χαρακτηριστεί στο myDATA", "Not classified in myDATA",
         "Στείλτε τον χαρακτηρισμό εξόδου και ΦΠΑ (E3_102 / VAT_361).", "Send the expense and VAT classification (E3_102 / VAT_361)."),
    Rule("P05", "purchases", "high", "Διπλή καταχώρηση τιμολογίου αγοράς", "Purchase invoice booked twice",
         "Ακυρώστε τη δεύτερη καταχώρηση πριν πληρωθεί.", "Cancel the second entry before it is paid."),
    Rule("P06", "purchases", "high", "Ενδοκοινοτική απόκτηση χωρίς διαβίβαση (14.1)", "Intra-EU acquisition not transmitted (14.1)",
         "Διαβιβάστε το 14.1· ο ΦΠΑ αυτοπαράδοσης δηλώνεται και στις εκροές και στις εισροές.",
         "Transmit the 14.1; the reverse-charge VAT is declared as both output and input."),
    Rule("P07", "purchases", "medium", "Πιστωτικό προμηθευτή στο myDATA, όχι στα βιβλία", "Supplier credit note in myDATA, not in the books",
         "Καταχωρήστε το πιστωτικό· μειώνει το υπόλοιπο του προμηθευτή.", "Book the credit note; it reduces what is owed to the supplier."),
    Rule("P08", "purchases", "medium", "ΑΦΜ προμηθευτή στο ERP διαφέρει από το myDATA", "Supplier tax number in the ERP differs from myDATA",
         "Διορθώστε τον ΑΦΜ στην καρτέλα του προμηθευτή.", "Correct the tax number on the supplier's record."),
    # --- bank ---
    Rule("B01", "bank", "high", "Είσπραξη στην τράπεζα χωρίς καταχώρηση", "Money received, not in the books",
         "Καταχωρήστε την είσπραξη· η πρόταση δείχνει πελάτη και τιμολόγια.", "Book the receipt; the suggestion shows the customer and the invoices."),
    Rule("B02", "bank", "high", "Καταχώρηση χωρίς κίνηση στην τράπεζα", "In the books, not at the bank",
         "Ελέγξτε αν ήρθαν τα χρήματα ή αν καταχωρήθηκε σε λάθος λογαριασμό.", "Check whether the money arrived, or was booked to another account."),
    Rule("B03", "bank", "medium", "Ήρθαν λιγότερα από όσα καταχωρήθηκαν", "Less arrived than was booked",
         "Η τράπεζα του πελάτη κράτησε έξοδα· χρεώστε τα στον πελάτη ή καταχωρήστε ως έξοδο.",
         "The customer's bank kept a fee; charge it back or book it as an expense."),
    Rule("B04", "bank", "low", "Τραπεζικά έξοδα χωρίς καταχώρηση", "Bank charges not booked",
         "Καταχωρήστε τα έξοδα του μήνα από το αντίγραφο κίνησης.", "Book the month's charges from the statement."),
    Rule("B05", "bank", "high", "Διπλή πληρωμή προμηθευτή", "Supplier paid twice",
         "Ζητήστε επιστροφή ή συμψηφισμό με το επόμενο τιμολόγιο.", "Ask for a refund or offset it against the next invoice."),
    Rule("B06", "bank", "high", "Επιταγή επέστρεψε απλήρωτη", "Cheque returned unpaid",
         "Αντιλογίστε την είσπραξη· ο πελάτης χρωστά ξανά το ποσό.", "Reverse the receipt; the customer owes the amount again."),
    Rule("B07", "bank", "high", "Πληρωμή από την τράπεζα χωρίς καταχώρηση", "Paid from the bank, not in the books",
         "Καταχωρήστε την πληρωμή (π.χ. προκαταβολή) στον προμηθευτή.", "Book the payment (e.g. an advance) to the supplier."),
    # --- compliance ---
    Rule("C01", "compliance", "high", "Πληρωμή άνω των 500 € με μετρητά", "Payment above €500 in cash",
         "Αγορά άνω των 500 € που δεν εξοφλήθηκε με τραπεζικό μέσο δεν εκπίπτει: αναμορφώστε τη δαπάνη ή εξοφλήστε μέσω τράπεζας.",
         "A purchase above €500 not settled through a bank is not deductible: add the expense back, or settle it through a bank.",
         "ν. 4172/2013, άρθρο 23 (β).", "Law 4172/2013, art. 23 (b)."),
    Rule("C02", "compliance", "high", "Μη έγκυρος ΑΦΜ", "Invalid Greek tax number",
         "Ο ΑΦΜ αποτυγχάνει στο ψηφίο ελέγχου· διορθώστε από το ΓΕΜΗ ή τη βεβαίωση του πελάτη.",
         "The tax number fails its check digit; correct it from the registry or the customer's certificate."),
    Rule("C03", "compliance", "high", "Ενδοκοινοτικός πελάτης χωρίς έγκυρο ΑΦΜ ΕΕ", "Intra-EU customer without a valid EU VAT number",
         "Χωρίς έγκυρο ΑΦΜ στο VIES η πώληση δεν απαλλάσσεται από ΦΠΑ.", "Without a valid VIES number the sale is not VAT-exempt."),
    Rule("C04", "compliance", "medium", "Είσπραξη άνω των 500 € με μετρητά", "Receipt above €500 in cash",
         "Η δική μας δαπάνη δεν επηρεάζεται· ο πελάτης χάνει την έκπτωση της δικής του. Ζητήστε του να πληρώνει μέσω τράπεζας.",
         "No expense of ours is affected; the customer loses the deduction of theirs. Ask them to pay through a bank.",
         "Για τον πελάτη: ν. 4172/2013, άρθρο 23 (β).", "For the customer: Law 4172/2013, art. 23 (b)."),
    # --- VAT ---
    Rule("V01", "vat", "high", "ΦΠΑ μήνα: βιβλία και myDATA διαφέρουν", "Monthly VAT: books and myDATA differ",
         "Εξηγήστε τη διαφορά πριν υποβάλετε την περιοδική δήλωση.", "Explain the difference before filing the periodic return."),
]}

AREAS = {
    "sales": ("Πωλήσεις · myDATA", "Sales · myDATA"),
    "purchases": ("Αγορές · myDATA", "Purchases · myDATA"),
    "delivery": ("Διακίνηση", "Deliveries"),
    "bank": ("Τράπεζα", "Bank"),
    "compliance": ("Κανονιστικοί έλεγχοι", "Compliance"),
    "vat": ("ΦΠΑ", "VAT"),
}

# who has to move for a finding to close: the company's own accounts office unless named here
OWNER = {"P02": "supplier", "P03": "supplier", "D03": "customer", "C03": "customer"}
OWNERS = {"us": ("Λογιστήριο", "Accounts office"), "supplier": ("Προμηθευτής", "Supplier"), "customer": ("Πελάτης", "Customer")}


def owner(rule: str) -> str:
    return OWNER.get(rule, "us")
