# Tally

Sales, purchases, myDATA and the bank in one daily reconciliation, for a company that sells on credit and
collects by transfer and cheque. Reads a copy of the ERP (documents, lines, traders, items, settlements), the
myDATA income and expense lists and the bank statements, matches them, and lists every difference with the
document behind it and what to do about it. The same data is served to an AI assistant through an MCP server.

Runs on a **fictional maker and wholesaler of consumer goods**: a year and a half of books (about 70 customers, 17 suppliers, 3,500 documents),
the matching myDATA records, 1,500 statement lines on three bank accounts, and about 60 planted mistakes. The
ERP tables follow the shape of a common Greek ERP (`FINDOC`, `MTRLINES`, `TRDR`, `MTRL`, `TRDTRNMATCH`). No real
company, person, tax ID or IBAN appears.

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
source .venv/bin/activate
tally seed                         # generate the data and reconcile; prints "planted mistakes found: N of N"
tally serve                        # http://127.0.0.1:8005  (Greek; ?lang=en for English)
```

`tally seed --seed 7` gives another
data set with other mistakes; "New data" in the footer does the same from the browser.

To show a client's name instead of the fictional one on screen, set it locally and never commit it:
`TALLY_COMPANY_NAME="…" tally serve`.

## Working in it

The menu groups the pages by daily work, books, tax and reports, with the findings and entries still open next to them.

- **Search everything** (`Ctrl K`): a page, a name, a tax number, a document, a MARK or an exact amount.
- **Decide beside the list**: a finding opens in a panel; "Save and next" goes through the list. Tick several rows to assign,
  explain or mark them fixed together. Every decision made in a list can be undone (`U`).
- **Decisions**: waiting, approved (only for findings with an entry), fixed (shown as "found again" if the next run still finds
  it), explained. One mistake that shows on many invoices, such as a supplier's wrong tax number, is one finding.
- **Entries** (`/entries`): an entry for a supplier's invoice cannot be approved before the invoice is received, nor one for an
  unknown deposit before its customer is chosen. An export takes the approved entries once; its file can be downloaded again,
  or the export cancelled when the file never reached the ERP.
- **Several companies**: the address names the company (`/c/2/entries`), so two tabs can work on two companies.
- **Tables**: click a heading to sort, tick rows to add up their amounts, point at an amount to copy it. Rows can be compact.
- **Month close** (`/month/2026-11`): what must be true before the VAT return is filed, and what is worth closing too. A
  difference that has been explained no longer holds the month. The amounts are also shown under the codes of form Φ2.
- **Keyboard**: `J`/`K` between rows, `Enter` to open, `A` approve, `D` fixed, `W` waiting, `E` explained, `G` then a letter for a page, `?` for the list.
  The shortcuts go by the place of the key, so they work with the Greek layout, and can be turned off.

## Pages

| Page | What |
|---|---|
| `/` Today | What needs action, per area, with the money and VAT at stake. |
| `/overview` | For management: VAT at risk, money with no match, finance hours a month by hand against automated. |
| `/sales`, `/purchases` | Every document with its myDATA status; filters for issues and documents with no MARK. |
| `/doc/{id}` | One document: lines, myDATA record, settlement, bank line and findings. |
| `/triple` | Books, myDATA and bank side by side for every invoice: which place is missing it, which differs, what is only not due yet. Also what myDATA or the bank holds and the books do not. |
| `/bank` | Balances, statement lines and what each matched; transfers with no reference, with the invoices that add up to them. |
| `/receivables` | Ageing per customer, what falls due per supplier. |
| `/vat` | Output and input VAT per month, books against myDATA. |
| `/findings` | Every difference, by area, rule, month and decision; CSV for Excel. |
| `/month/{month}` | The month's checklist, what makes the difference with myDATA, its findings; CSV for the file. |
| `/assistant` | The MCP tools, run by hand, and how to connect an assistant. |
| `/how-it-works`, `/assumptions`, `/made-to-fit`, `/api/docs` | For technical teams and for the "what would change for us" question. |

Docker: `docker build -t tally . && docker run -p 8005:8000 tally` (fresh data on every start).

## Checks

| Area | Rules |
|---|---|
| Sales vs myDATA | S01–S10: no MARK, amount or VAT differs, cancelled in one side only, credit note without its invoice, delivery notes not invoiced, … |
| Purchases vs myDATA | P01–P08: expense in myDATA but not in the books (VAT not deducted), amounts differ, duplicates, wrong supplier tax ID, … |
| Bank | B01–B07: money in with no booking (with invoice suggestions), receipt booked but not at the bank, fee kept by the payer's bank, fees not booked, returned cheque, double payment, … |
| Compliance | C01–C04: cash paid or received above the limit, invalid tax ID, invalid EU VAT number. |
| VAT | V01: the month's VAT in the books differs from myDATA. |

## Assistant (MCP)

The web server also serves MCP at `http://127.0.0.1:8005/mcp/` (streamable HTTP). For a desktop assistant that
starts the server itself:

```json
{"mcpServers": {"tally": {"command": "/path/to/.venv/bin/tally", "args": ["mcp"], "cwd": "/path/to/agrofeed"}}}
```

15 read-only tools: `daily_brief`, `findings`, `sales`, `purchases`, `mydata_status`, `bank`, `receivables`,
`payables`, `partner_card`, `document`, `vat_return`, `obligations`, `find_partner`, `schema`, `run_sql` (SELECT only,
enforced by the database authorizer). Every call is written to `tally-assistant.jsonl`.

## Tests

```bash
.venv/bin/pytest -q
```

Every planted mistake is found on the default data set and on four other seeds; every page answers in both
languages; every template string has its Greek; the API has no write routes; `run_sql` refuses writes; no real
company name appears in the code or the rendered pages.

The browser tests (`tests/test_ui.py`) are skipped unless Playwright is installed:
`.venv/bin/pip install -e ".[ui]" && .venv/bin/playwright install chromium`.
