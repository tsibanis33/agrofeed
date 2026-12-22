from __future__ import annotations

import contextvars
import hashlib
import math
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi import Path as PathParam
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, BeforeValidator, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import db
from ..config import settings
from ..domain import views, work
from ..domain.rules import AREAS, OWNER, OWNERS, RULES
from ..i18n import T
from . import howitworks
from .api import router as api_router
from .tips import TIPS

HERE = Path(__file__).parent
MAX_ID = 2**63 - 1  # what SQLite can hold
Id = Annotated[int, PathParam(ge=0, le=MAX_ID)]
# a <select> on "all" submits an empty string
OptionalId = Annotated[Annotated[int, Field(ge=0, le=MAX_ID)] | None, BeforeValidator(lambda v: None if v == "" else v)]
LANG: contextvars.ContextVar[str] = contextvars.ContextVar("lang", default=settings.default_lang)

API_DESCRIPTION = """The books of a feed mill reconciled with the tax authority's myDATA and with the bank, read-only.

* **Summary**: the headline figures and the findings per area.
* **Findings**: every difference found, with the rule, the money and the VAT at stake, and what to do.
* **Documents**: sales, purchases, receipts and payments from the ERP, each with its myDATA status and bank match.
* **Bank**: statement lines with what each one was matched to.
* **VAT**: output and input VAT per month, books against myDATA.
* **Receivables / payables**: ageing per customer, what falls due per supplier.

Runs on synthetic data; no real company is named."""


@asynccontextmanager
async def lifespan(_app):
    from ..assistant.server import mcp_lifespan
    async with mcp_lifespan():
        yield


app = FastAPI(title="Tally API", version="1.0.0", description=API_DESCRIPTION, docs_url="/api/docs", redoc_url=None,
              openapi_url="/api/openapi.json", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.include_router(api_router)


def _mount_mcp():
    from ..assistant.server import http_app
    app.mount("/mcp", http_app())


_mount_mcp()
templates = Jinja2Templates(directory=HERE / "templates")


def _asset_version() -> str:
    h = hashlib.sha256()
    for f in sorted((HERE / "static").rglob("*")):
        if f.is_file():
            h.update(f.read_bytes())
    return h.hexdigest()[:10]


templates.env.globals["v"] = _asset_version()


def prefix_of(request: Request) -> str:
    return request.scope.get("root_path", "").rstrip("/")


def route_path(request: Request) -> str:
    p, rp = request.url.path, prefix_of(request)
    return (p[len(rp):] or "/") if rp and (p == rp or p.startswith(rp + "/")) else p


@app.middleware("http")
async def keep_prefix_on_redirects(request: Request, call_next):
    lang = request.query_params.get("lang") or request.cookies.get("lang") or settings.default_lang
    LANG.set(lang if lang in ("el", "en") else "el")
    db.set_client(request.query_params.get("client") or request.cookies.get("client"))
    if request.method in ("GET", "HEAD") and not route_path(request).startswith("/mcp"):
        with db.snapshot():  # a page makes many queries: all of them see the same data
            resp = await call_next(request)
    else:
        resp = await call_next(request)
    loc, rp = resp.headers.get("location"), prefix_of(request)
    if rp and loc and loc.startswith("/") and not loc.startswith("//") and loc != rp and not loc.startswith(rp + "/"):
        resp.headers["location"] = rp + loc
    return resp


# ---- formatting -------------------------------------------------------------------------------------------------------
def _(s: str) -> str:
    return T.get(s, s) if LANG.get() == "el" else s


def num(v, d: int = 2) -> str:
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return "—"
    s = f"{v:,.{d}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".") if LANG.get() == "el" else s


def money(v, d: int = 2) -> str:
    if v is None:
        return "—"
    return f"{num(v, d)} €" if LANG.get() == "el" else ("-" if v < 0 else "") + f"€{num(abs(v), d)}"


def kmoney(v) -> str:
    """Compact: 1,2 εκ. € / 845 χιλ. €."""
    if v is None:
        return "—"
    a = abs(v)
    minus = "-" if v < 0 else ""
    if a >= 999_500:  # rounds to 1.00m, not to 1,000k
        return (f"{num(v / 1e6, 2)} εκ. €" if LANG.get() == "el" else f"{minus}€{num(a / 1e6, 2)}m")
    if a >= 10_000:
        return (f"{num(v / 1e3, 0)} χιλ. €" if LANG.get() == "el" else f"{minus}€{num(a / 1e3, 0)}k")
    return money(v, 0)


def dt(v) -> str:
    if not v:
        return "—"
    v = v if isinstance(v, date) else date.fromisoformat(str(v)[:10])
    return v.strftime("%d/%m/%Y")


def month_label(m: str) -> str:
    y, _sep, mm = m.partition("-")
    if not (y.isdigit() and mm.isdigit() and 1 <= int(mm) <= 12):
        return m
    el = ["Ιαν", "Φεβ", "Μαρ", "Απρ", "Μαΐ", "Ιουν", "Ιουλ", "Αυγ", "Σεπ", "Οκτ", "Νοε", "Δεκ"]
    en = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return f"{(el if LANG.get() == 'el' else en)[int(mm) - 1]} {y}"


def loc(row, key: str) -> str:
    """Pick the language column: msg -> msg_el / msg_en; el/en tuples too."""
    if isinstance(row, (tuple, list)):
        return row[0] if LANG.get() == "el" else row[1]
    return row.get(f"{key}_{LANG.get()}") or row.get(f"{key}_el") or ""


def rule_title(code: str) -> str:
    r = RULES[code]
    return r.el if LANG.get() == "el" else r.en


def severities(rules: str | None) -> set[str]:
    """The severities behind a list of rule codes such as "S01,S05"."""
    return {RULES[r].severity for r in rules.split(",")} if rules else set()


HOW = {"mark": ("MARK", "MARK"), "number": ("αριθμό", "number"), "afm+number": ("ΑΦΜ και αριθμό", "tax number and number"),
       "number+amount": ("αριθμό και ποσό", "number and amount"), "amount+date": ("ποσό και ημερομηνία", "amount and date"),
       "amount+date+evidence": ("ποσό, ημερομηνία και στοιχεία πληρωτή", "amount, date and payer details"),
       "amount-fee": ("ποσό μείον έξοδα τράπεζας", "amount less a bank fee"), "cheque": ("αριθμό επιταγής", "cheque number"),
       "cheque_returned": ("επιστροφή επιταγής", "returned cheque"), "own_transfer": ("μεταφορά μεταξύ λογαριασμών", "own transfer"),
       "charges": ("έξοδα μήνα", "the month's charges"), "charges_current_month": ("έξοδα, ο μήνας δεν έκλεισε", "charges, month not closed"),
       "charges_unbooked": ("έξοδα χωρίς καταχώρηση", "charges, not booked")}


def how_label(how: str) -> str:
    return loc(HOW.get(how, (how, how)), "")


def tip(key: str) -> str:
    """The description of an area, figure or column."""
    return loc(TIPS[key], "")


def tape(rows, total=None) -> str:
    """How a total adds up, one amount a line like an adding machine's tape: (label, amount) rows, then the total."""
    lines = [f"{'−' if v < 0 else '+' if i else ''} {money(abs(v))}  {label}".strip() for i, (label, v) in enumerate(rows)]
    return "\n".join(lines + ([f"= {money(total)}"] if total is not None else []))


def company_name() -> str:
    try:
        co = views.company()
    except Exception:  # no schema yet
        return settings.company_name if LANG.get() == "el" else settings.company_name_en
    return co["NAME"] if LANG.get() == "el" else co.get("NAME_EN") or co["NAME"]


def status_label(s: str) -> str:
    return loc(work.STATUSES.get(s, work.STATUSES["open"]), "")


def owner_label(o: str) -> str:
    return loc(OWNERS[o], "")


def qty(v) -> str:
    return "" if v is None else num(v, 2).rstrip("0").rstrip(",.")


def kind_label(k: str) -> str:
    return loc(views.KIND_LABEL[k], "")


def qs(request: Request, **kw) -> str:
    p = dict(request.query_params)
    p.update({k: v for k, v in kw.items() if v is not None})
    for k, v in kw.items():
        if v is None:
            p.pop(k, None)
    return "?" + urlencode(p) if p else ""


templates.env.filters.update({"num": num, "money": money, "kmoney": kmoney, "dt": dt, "month": month_label, "qty": qty,
                              "basis": lambda r: (r.basis_el, r.basis_en), "owner": lambda r: OWNER.get(r.code, "us")})
templates.env.globals.update({"_": _, "loc": loc, "rule_title": rule_title, "RULES": RULES, "AREAS": AREAS, "settings": settings,
                              "kind_label": kind_label, "severities": severities, "how_label": how_label, "qs": qs, "tip": tip, "tape": tape,
                              "status_label": status_label, "owner_label": owner_label, "STATUSES": work.STATUSES})


def render(request: Request, name: str, status_code: int = 200, **ctx):
    ctx.update(request=request, path=route_path(request), prefix=prefix_of(request), DEMO_MODE=settings.demo_mode, lang=LANG.get(),
               company=company_name(), as_of=settings.as_of, several=len(db.client_ids()) > 1, nav=nav_state())
    resp = templates.TemplateResponse(request, name, ctx, status_code=status_code)
    if request.query_params.get("client") in db.client_ids():
        resp.set_cookie("client", request.query_params["client"], max_age=3600 * 24 * 365, samesite="lax")
    if request.query_params.get("lang") in ("el", "en"):
        resp.set_cookie("lang", request.query_params["lang"], max_age=3600 * 24 * 365, samesite="lax")
    return resp


def nav_state() -> dict:
    """What the menu shows on every page: open items, and the month being closed."""
    try:
        return dict(work.open_counts(), month=work.closing_month())
    except Exception:  # no schema yet
        return {"findings": 0, "entries": 0, "month": work.closing_month()}


def views_verified() -> dict | None:
    try:
        from ..domain.recon import verify
        v = verify()
        return {"planted": v["planted"], "found": v["planted_found"]}
    except Exception:  # no data yet; the page says so
        return None


def need_data(request: Request):
    if not db.has_data():
        return render(request, "error.html", status_code=503, code=503, message=_("No data yet. Run `tally seed` first."))
    return None


# ---- errors ------------------------------------------------------------------------------------------------------------
@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if route_path(request).startswith("/api/") or route_path(request).startswith("/mcp"):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    resp = render(request, "error.html", code=exc.status_code, message=_("Not found") if exc.status_code == 404 else str(exc.detail))
    resp.status_code = exc.status_code
    return resp


@app.exception_handler(RequestValidationError)
async def bad_input(request: Request, exc: RequestValidationError):
    if route_path(request).startswith("/api/"):
        return await request_validation_exception_handler(request, exc)
    # /doc/abc is a page that does not exist; a wrong filter is a bad request
    code = 404 if any(e["loc"][0] == "path" for e in exc.errors()) else 400
    return render(request, "error.html", status_code=code, code=code, message=_("Not found") if code == 404 else _("This address has a wrong value."))


# ---- pages -------------------------------------------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def today(request: Request):
    if (r := need_data(request)):
        return r
    return render(request, "today.html", k=views.kpis(), areas=views.by_area(), top=views.findings(limit=10, status="open"),
                  cal=views.obligations(), accounts=views.bank_accounts(), close=work.month_file(work.closing_month()))


@app.get("/overview", response_class=HTMLResponse, include_in_schema=False)
def overview(request: Request):
    if (r := need_data(request)):
        return r
    from ..domain.overview import overview as ov
    return render(request, "overview.html", ov=ov(), flows=views.sales_by_month()[-12:])


@app.get("/sales", response_class=HTMLResponse, include_in_schema=False)
def sales(request: Request, q: str | None = None, status: str | None = None, month: str | None = None):
    if (r := need_data(request)):
        return r
    return render(request, "documents.html", kind="sales", rows=views.documents("sales", q, status, month), q=q, status=status, month=month,
                  counts=views.doc_counts("sales"), months=views.months_available())


@app.get("/purchases", response_class=HTMLResponse, include_in_schema=False)
def purchases(request: Request, q: str | None = None, status: str | None = None, month: str | None = None):
    if (r := need_data(request)):
        return r
    return render(request, "documents.html", kind="purchases", rows=views.documents("purchases", q, status, month), q=q, status=status,
                  month=month, counts=views.doc_counts("purchases"), months=views.months_available())


@app.get("/doc/{findoc}", response_class=HTMLResponse, include_in_schema=False)
def doc(request: Request, findoc: Id):
    if (r := need_data(request)):
        return r
    d = views.document(findoc)
    if not d:
        raise HTTPException(404)
    return render(request, "document.html", d=d)


@app.get("/partner/{trdr}", response_class=HTMLResponse, include_in_schema=False)
def partner(request: Request, trdr: Id):
    if (r := need_data(request)):
        return r
    t = views.partner(trdr)
    if not t:
        raise HTTPException(404)
    return render(request, "partner.html", t=t)


@app.get("/bank", response_class=HTMLResponse, include_in_schema=False)
def bank(request: Request, account: OptionalId = None, status: str | None = None, q: str | None = None, month: str | None = None):
    if (r := need_data(request)):
        return r
    return render(request, "bank.html", accounts=views.bank_accounts(), rows=views.bank_lines(account, status, q, month), account=account,
                  status=status, q=q, month=month, months=views.months_available(),
                  issues=views.findings(area="bank"))


@app.get("/receivables", response_class=HTMLResponse, include_in_schema=False)
def receivables(request: Request, tab: str = "customers"):
    if (r := need_data(request)):
        return r
    tab = tab if tab in ("customers", "suppliers") else "customers"
    return render(request, "receivables.html", tab=tab, rec=views.receivables(), pay=views.payables(), k=views.kpis())


@app.get("/vat", response_class=HTMLResponse, include_in_schema=False)
def vat(request: Request):
    if (r := need_data(request)):
        return r
    return render(request, "vat.html", rows=views.vat(12), cal=views.obligations(), issues=views.findings(area="vat") + views.findings(area="compliance"))


@app.get("/findings", response_class=HTMLResponse, include_in_schema=False)
def findings_page(request: Request, area: str | None = None, rule: str | None = None, month: str | None = None, status: str | None = None):
    if (r := need_data(request)):
        return r
    rule = rule.upper() if rule else None
    if (area and area not in AREAS) or (rule and rule not in RULES):
        raise HTTPException(404)
    status = status if status in work.STATUSES else None
    return render(request, "findings.html", rows=views.findings(area=area or None, rule=rule or None, month=month or None, status=status),
                  area=area, rule=rule, month=month, status=status, summary=views.finding_summary(), areas=views.by_area(), months=views.months_available())


@app.get("/search", response_class=HTMLResponse, include_in_schema=False)
def search(request: Request, q: str = ""):
    if (r := need_data(request)):
        return r
    traders = views.find_traders(q) if q else []
    docs = (views.documents("sales", q, limit=30) + views.documents("purchases", q, limit=30)) if q else []
    if len(traders) == 1 and not docs:
        return RedirectResponse(f"/partner/{traders[0]['TRDR']}", status_code=303)
    return render(request, "search.html", q=q, traders=traders, docs=docs)


@app.get("/assistant", response_class=HTMLResponse, include_in_schema=False)
def assistant(request: Request, tool: str | None = None, arg: str | None = None):
    if (r := need_data(request)):
        return r
    from ..assistant import tools as at
    out = None
    if tool:
        out = at.run_tool(tool, arg)
    base = str(request.base_url).rstrip("/")  # carries the prefix already
    return render(request, "assistant.html", tools=at.TOOL_CARDS, tool=tool, arg=arg or "", out=out, mcp_url=base + "/mcp/",
                  examples=at.EXAMPLES)


@app.get("/how-it-works", response_class=HTMLResponse, include_in_schema=False)
def how_it_works(request: Request):
    if (r := need_data(request)):
        return r
    return render(request, "how_it_works.html", tables=views.table_counts(), tests=howitworks.test_modules(), arch=howitworks.arch_svg(LANG.get()),
                  verified=views_verified())


@app.get("/assumptions", response_class=HTMLResponse, include_in_schema=False)
def assumptions(request: Request):
    return render(request, "assumptions.html")


@app.get("/made-to-fit", response_class=HTMLResponse, include_in_schema=False)
def made_to_fit(request: Request):
    if (r := need_data(request)):
        return r
    n = {t["name"]: t["rows"] for t in views.table_counts()}
    n["customers"] = db.scalar("SELECT count(*) FROM TRDR WHERE SODTYPE = 13")
    n["suppliers"] = db.scalar("SELECT count(*) FROM TRDR WHERE SODTYPE = 12")
    return render(request, "made_to_fit.html", n=n)


MonthPath = Annotated[str, PathParam(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")]
KeyPath = Annotated[str, PathParam(pattern=r"^[A-Z]\d\d-[a-z0-9-]{1,40}$")]


def back(request: Request, default: str) -> RedirectResponse:
    """After a button: return to the page it was on, when that page is ours."""
    ref = request.headers.get("referer") or ""
    here = str(request.base_url).rstrip("/")
    return RedirectResponse(ref[len(here):] if ref.startswith(here + "/") else default, status_code=303)


class Decision(BaseModel):
    key: Annotated[str, Field(pattern=r"^[A-Z]\d\d-[a-z0-9-]{1,40}$")]
    status: Literal["open", "approved", "explained"] | None = None
    assignee: Annotated[str, Field(max_length=60)] | None = None
    note: Annotated[str, Field(max_length=1000)] | None = None


class Decisions(BaseModel):
    items: Annotated[list[Decision], Field(min_length=1, max_length=1000)]


@app.post("/findings/decide", include_in_schema=False)
def findings_decide(body: Decisions):
    """Decisions made in the list, one or many. `before` undoes them when sent back."""
    try:
        before = work.change_states([i.model_dump() for i in body.items])
    except KeyError:
        raise HTTPException(404)
    keys = {i.key for i in body.items}
    after = [dict(key=f["key"], status=f["status"], label=status_label(f["status"]), assignee=f["assignee"] or "", note=f["note"] or "")
             for f in views.findings() if f["key"] in keys]
    return JSONResponse({"before": before, "after": after, "open": work.open_counts()})


@app.get("/quick", include_in_schema=False)
def quick(request: Request, q: Annotated[str, Query(max_length=100)] = ""):
    """The search box over every page: names, tax numbers, document numbers, MARKs and exact amounts."""
    if not db.has_data() or len(q.strip()) < 2:
        return JSONResponse([])
    p = prefix_of(request)
    amount = views.parse_amount(q)
    by_amount, lines = views.find_amount(amount) if amount else ([], [])
    docs = {d["FINDOC"]: d for d in by_amount + views.documents("sales", q, limit=5) + views.documents("purchases", q, limit=5)}
    out = [dict(group=_("Customers and suppliers"), label=t["NAME"], hint=f"{_('Customer') if t['SODTYPE'] == 13 else _('Supplier')} · {t['AFM']}",
                href=f"{p}/partner/{t['TRDR']}") for t in views.find_traders(q, limit=6)]
    out += [dict(group=_("Documents"), label=d["FINCODE"], hint=f"{d['trader'] or ''} · {dt(d['TRNDATE'])} · {money(d['SUMAMNT'])}",
                 href=f"{p}/doc/{d['FINDOC']}") for d in docs.values()]
    out += [dict(group=_("Bank"), label=b["description"], hint=f"{dt(b['booked_on'])} · {money(b['amount'])}",
                 href=f"{p}/bank?{urlencode({'q': num(abs(b['amount'])), 'account': b['account_id']})}#t{b['id']}") for b in lines]
    return JSONResponse(out)


@app.get("/finding/{key}", response_class=HTMLResponse, include_in_schema=False)
def finding_page(request: Request, key: KeyPath, panel: bool = False):
    if (r := need_data(request)):
        return r
    fs = views.findings(key=key)
    if not fs:
        raise HTTPException(404)
    f = fs[0]
    letter = next((g for g in work.chase() if g["trdr"] == f["trdr"]), None) if f["rule"] in work.CHASE else None
    return render(request, "partials/finding_panel.html" if panel else "finding.html", f=f, assignees=work.assignees(), entry=next(iter(work.entries(key=key)), None), letter=letter,
                  deadline=work.vat_deadline(str(f["ref_date"])[:7]) if f["ref_date"] and f["area"] in ("sales", "purchases", "vat") else None)


@app.post("/finding/{key}", include_in_schema=False)
def finding_decide(request: Request, key: KeyPath, status: str = Form("open"), assignee: str = Form(""), note: str = Form("")):
    if not views.findings(key=key):
        raise HTTPException(404)
    work.set_state(key, status, assignee, note)
    return RedirectResponse(f"/finding/{key}", status_code=303)


@app.get("/month/{month}", response_class=HTMLResponse, include_in_schema=False)
def month_page(request: Request, month: MonthPath):
    if (r := need_data(request)):
        return r
    return render(request, "month.html", m=work.month_file(month), months=[r["month"] for r in views.vat(12)])


@app.get("/chase", response_class=HTMLResponse, include_in_schema=False)
def chase_page(request: Request):
    if (r := need_data(request)):
        return r
    return render(request, "chase.html", groups=work.chase())


@app.get("/entries", response_class=HTMLResponse, include_in_schema=False)
def entries_page(request: Request):
    if (r := need_data(request)):
        return r
    return render(request, "entries.html", rows=work.entries())


@app.post("/entries/approve", include_in_schema=False)
def entries_approve(request: Request, key: str = Form("")):
    """One entry, or with no key every complete one that nobody has decided yet."""
    for e in work.entries(key=key or None):
        if e["complete"] and (key or e["status"] == "open"):
            work.set_state(e["key"], "approved", e["assignee"], e["note"])
    return back(request, "/entries")


@app.get("/deliveries", response_class=HTMLResponse, include_in_schema=False)
def deliveries_page(request: Request):
    if (r := need_data(request)):
        return r
    return render(request, "deliveries.html", d=work.deliveries(), issues=views.findings(area="delivery"))


@app.get("/partner/{trdr}/statement.csv", include_in_schema=False)
def statement_sample(trdr: Id):
    if not views.partner(trdr):
        raise HTTPException(404)
    return Response("\ufeff" + work.sample_statement(trdr, LANG.get()), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=statement-{trdr}.csv"})


@app.post("/partner/{trdr}/statement", response_class=HTMLResponse, include_in_schema=False)
async def statement_compare(request: Request, trdr: Id, file: UploadFile | None = File(None), sample: str = Form("")):
    t = views.partner(trdr)
    if not t or t["role"] != "supplier":
        raise HTTPException(404)
    data = work.sample_statement(trdr, LANG.get()).encode() if sample else await file.read(2_000_001) if file else b""
    try:
        res = work.compare_statement(trdr, work.parse_statement(data))
    except work.StatementError as e:
        why = {"too large": _("The file is larger than 2 MB."), "encoding": _("The file is not text. Save the statement as CSV."),
               "columns": _("No date and amount columns found. The first row must name them."),
               "empty": _("No statement lines found in the file.")}[str(e)]
        return render(request, "statement.html", status_code=400, t=t, res=None, error=why)
    return render(request, "statement.html", t=t, res=res, error=None)


@app.get("/clients", response_class=HTMLResponse, include_in_schema=False)
def clients_page(request: Request):
    return render(request, "clients.html", rows=work.clients(), current=db.current_client())


@app.post("/run", include_in_schema=False)
def rerun(request: Request):
    from ..domain.recon import run
    run()
    return back(request, "/")


@app.post("/new-data", include_in_schema=False)
def new_data(request: Request, seed: int | None = Form(None)):
    import random

    from ..domain.recon import run
    from ..synth.generate import generate
    with db.write():  # the new books and their findings appear together
        from ..synth import catalog
        generate(seed=seed if seed is not None else random.randint(1, 10_000_000), **catalog.client(db.current_client()))
        run()
    return RedirectResponse("/", status_code=303)
