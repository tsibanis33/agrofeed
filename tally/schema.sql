-- tally: one SQLite file.
-- 1. The copy of the ERP, in the ERP's own shape and names (read-only for everything but the seed).
-- 2. What the outside sources hold: the tax authority's myDATA lists and the bank statements.
-- 3. What the reconciliation derives; rebuilt by `tally run`.

DROP TABLE IF EXISTS finding_state; DROP TABLE IF EXISTS export_batch; DROP TABLE IF EXISTS delivery_receipt; DROP TABLE IF EXISTS finding; DROP TABLE IF EXISTS bank_match; DROP TABLE IF EXISTS mydata_match;
DROP TABLE IF EXISTS run_log; DROP TABLE IF EXISTS planted;
DROP TABLE IF EXISTS bank_txn; DROP TABLE IF EXISTS bank_account; DROP TABLE IF EXISTS mydata_doc;
DROP TABLE IF EXISTS TRDTRNMATCH; DROP TABLE IF EXISTS MTRLINES; DROP TABLE IF EXISTS FINDOC;
DROP TABLE IF EXISTS MTRL; DROP TABLE IF EXISTS TRDR; DROP TABLE IF EXISTS COMPANY;

-- ===== 1. ERP copy =====
CREATE TABLE COMPANY (COMPANY INTEGER PRIMARY KEY, NAME TEXT, NAME_EN TEXT, AFM TEXT, IRSDATA TEXT, CITY TEXT);

-- traders: SODTYPE 13 customer, 12 supplier
CREATE TABLE TRDR (
  TRDR INTEGER PRIMARY KEY, SODTYPE INTEGER NOT NULL, CODE TEXT NOT NULL, NAME TEXT NOT NULL,
  AFM TEXT, IRSDATA TEXT, COUNTRY TEXT NOT NULL DEFAULT 'GR', CITY TEXT, TRDCATEGORY TEXT,
  PAYMENTDAYS INTEGER, CRDLIMIT REAL, IBAN TEXT, PAYMODE TEXT, EMAIL TEXT, ISACTIVE INTEGER DEFAULT 1);
CREATE INDEX ix_trdr_afm ON TRDR(AFM);

-- items and services
CREATE TABLE MTRL (
  MTRL INTEGER PRIMARY KEY, CODE TEXT NOT NULL, NAME TEXT NOT NULL, NAME_EN TEXT, MTRUNIT TEXT, VATPRC REAL,
  MTRGROUP TEXT, SODTYPE INTEGER, PRICEW REAL, PURPRICE REAL);

-- documents. SOSOURCE: 1351 sales, 1251 purchases, 1381 collections, 1281 payments, 1151 delivery notes,
-- 1412 general ledger entries that touch a bank (payroll, social security, VAT, charges, interest): for these SUMAMNT is
-- signed, money in > 0, money out < 0. The MYDATA_* columns are the e-invoicing add-on's fields.
CREATE TABLE FINDOC (
  FINDOC INTEGER PRIMARY KEY, SOSOURCE INTEGER NOT NULL, FPRMS TEXT, SERIES TEXT, FINCODE TEXT NOT NULL,
  TRNDATE DATE NOT NULL, TRDR INTEGER REFERENCES TRDR(TRDR), NETAMNT REAL DEFAULT 0, VATAMNT REAL DEFAULT 0,
  SUMAMNT REAL DEFAULT 0, ISCANCEL INTEGER DEFAULT 0, FINDOCS INTEGER, DUEDATE DATE, PAYMODE TEXT,
  BANKACC INTEGER, CHEQUENO TEXT, CHEQUEDUE DATE, SUPINV TEXT, COMMENTS TEXT,
  MYDATA_TYPE TEXT, MYDATA_MARK TEXT, MYDATA_STATUS TEXT, MYDATA_CLASS TEXT, MYDATA_ERR TEXT);
CREATE INDEX ix_findoc_src ON FINDOC(SOSOURCE, TRNDATE);
CREATE INDEX ix_findoc_trdr ON FINDOC(TRDR);

CREATE TABLE MTRLINES (
  MTRLINES INTEGER PRIMARY KEY, FINDOC INTEGER NOT NULL REFERENCES FINDOC(FINDOC), LINENUM INTEGER,
  MTRL INTEGER REFERENCES MTRL(MTRL), QTY1 REAL, PRICE REAL, LINEVAL REAL, VATPRC REAL, VATAMNT REAL);
CREATE INDEX ix_lines_doc ON MTRLINES(FINDOC);

-- settlement: which collection or payment closed which invoice, and by how much
CREATE TABLE TRDTRNMATCH (
  ID INTEGER PRIMARY KEY, PAYDOC INTEGER NOT NULL REFERENCES FINDOC(FINDOC),
  INVDOC INTEGER NOT NULL REFERENCES FINDOC(FINDOC), AMOUNT REAL NOT NULL);
CREATE INDEX ix_match_inv ON TRDTRNMATCH(INVDOC);
CREATE INDEX ix_match_pay ON TRDTRNMATCH(PAYDOC);

-- ===== 2. outside sources =====
-- myDATA as the tax authority holds it. direction 'income': the company issued it; 'expense': issued to the company, or its own
-- transmission of an expense (intra-EU acquisitions).
CREATE TABLE mydata_doc (
  id INTEGER PRIMARY KEY, direction TEXT NOT NULL, mark TEXT NOT NULL UNIQUE, inv_type TEXT NOT NULL,
  issuer_afm TEXT, issuer_name TEXT, counter_afm TEXT, counter_name TEXT, counter_country TEXT,
  series TEXT, aa TEXT, issue_date DATE NOT NULL, net REAL, vat REAL, total REAL,
  classified INTEGER DEFAULT 0, classification TEXT, cancelled INTEGER DEFAULT 0, related_mark TEXT,
  channel TEXT);  -- how an income document was issued: provider, timologio (the tax authority's own application) or erp
CREATE INDEX ix_md_dir ON mydata_doc(direction, issue_date);

-- what the receiver confirmed for each line of a digital delivery note (loading and receipt, phase B of the delivery note)
CREATE TABLE delivery_receipt (id INTEGER PRIMARY KEY, mark TEXT NOT NULL, linenum INTEGER NOT NULL, qty REAL NOT NULL, received_on DATE);
CREATE INDEX ix_receipt_mark ON delivery_receipt(mark);

CREATE TABLE bank_account (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, iban TEXT NOT NULL, currency TEXT DEFAULT 'EUR',
  opening_balance REAL NOT NULL, opening_date DATE NOT NULL);

-- statement lines (camt.053 / MT940 shape): amount > 0 money in, < 0 money out
CREATE TABLE bank_txn (
  id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES bank_account(id), booked_on DATE NOT NULL,
  amount REAL NOT NULL, description TEXT, counterparty TEXT, counterparty_iban TEXT, reference TEXT,
  bank_ref TEXT, kind TEXT);
CREATE INDEX ix_bank_acc ON bank_txn(account_id, booked_on);

-- ===== 3. derived =====
CREATE TABLE bank_match (
  bank_txn_id INTEGER NOT NULL REFERENCES bank_txn(id), findoc INTEGER REFERENCES FINDOC(FINDOC),
  how TEXT NOT NULL, diff REAL DEFAULT 0, score REAL DEFAULT 1);
CREATE INDEX ix_bm_txn ON bank_match(bank_txn_id);
CREATE INDEX ix_bm_doc ON bank_match(findoc);

CREATE TABLE mydata_match (
  findoc INTEGER REFERENCES FINDOC(FINDOC), mydata_id INTEGER REFERENCES mydata_doc(id), how TEXT NOT NULL);
CREATE INDEX ix_mm_doc ON mydata_match(findoc);
CREATE INDEX ix_mm_md ON mydata_match(mydata_id);

-- area: sales, purchases, delivery, bank, vat, compliance. cause: the key of the finding this one comes from (one wrong tax
-- number shows on every invoice of the supplier); the lists and the counts show the cause only, and its decision covers both.
CREATE TABLE finding (
  id INTEGER PRIMARY KEY, key TEXT NOT NULL, area TEXT NOT NULL, rule TEXT NOT NULL, severity TEXT NOT NULL,
  ref_date DATE, trdr INTEGER, findoc INTEGER, mydata_id INTEGER, bank_txn_id INTEGER,
  amount REAL, vat_at_risk REAL DEFAULT 0, msg_el TEXT NOT NULL, msg_en TEXT NOT NULL,
  action_el TEXT, action_en TEXT, cause TEXT);
CREATE INDEX ix_finding_area ON finding(area, rule);

-- what people decided about a finding. The key names the same finding across runs (rule and what it points at), so the
-- decision stays when the reconciliation runs again; new books start clean.
-- partner: the customer or supplier chosen for an entry the bank line does not name. received: the document behind the entry is
-- in our hands. exported: the export the entry went out with. again: marked fixed, yet the next reconciliation found it. Columns added later are also in db.UPGRADES.
CREATE TABLE finding_state (key TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'open', assignee TEXT, note TEXT, updated TEXT,
                            partner INTEGER, received INTEGER, exported TEXT, again INTEGER);

-- every file of entries handed to the ERP, as it was: the entries leave the list once they are booked, the file stays
CREATE TABLE export_batch (id TEXT PRIMARY KEY, entries INTEGER NOT NULL, content TEXT NOT NULL);

CREATE TABLE run_log (id INTEGER PRIMARY KEY, started TEXT, finished TEXT, findings INTEGER, matched_bank INTEGER,
                      matched_mydata INTEGER);

-- what the generator planted, so tests (and the "verified" badge) can check that every one was found
CREATE TABLE planted (id INTEGER PRIMARY KEY, rule TEXT NOT NULL, findoc INTEGER, mydata_id INTEGER,
                      bank_txn_id INTEGER, trdr INTEGER, note TEXT);
