"""JSON API, read-only: what a client's IT would call from their own systems."""
from __future__ import annotations

import csv
import io
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import db
from ..domain import views
from ..domain.rules import RULES


def _need_data() -> None:
    if not db.has_data():
        raise HTTPException(503, "No data yet. Run `tally seed` first.")


router = APIRouter(prefix="/api/v1", tags=["tally"], dependencies=[Depends(_need_data)])
MAX_ID = 2**63 - 1  # what SQLite can hold
Area = Literal["sales", "purchases", "delivery", "bank", "compliance", "vat"]
Status = Literal["open", "waiting", "approved", "fixed", "explained"]
Month = Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")]


class AreaCount(BaseModel):
    area: str
    findings: int
    high: int
    amount_eur: float
    vat_at_risk_eur: float


class Summary(BaseModel):
    as_of: date
    sales_ytd_net: float
    purchases_ytd_net: float
    mydata_documents: int
    mydata_matched: int
    bank_lines: int
    bank_lines_matched: int
    findings: int
    findings_high: int
    vat_at_risk_eur: float
    receivables_eur: float
    overdue_eur: float
    payables_eur: float
    payables_due_14_days_eur: float
    cash_at_bank_eur: float
    areas: list[AreaCount]


class Finding(BaseModel):
    id: int
    area: str
    rule: str
    rule_title: str
    severity: Literal["high", "medium", "low"]
    date: date | None
    trader: str | None
    document: str | None
    findoc: int | None
    mydata_id: int | None
    bank_txn_id: int | None
    amount_eur: float | None
    vat_at_risk_eur: float
    message: str
    action: str


class Document(BaseModel):
    findoc: int
    code: str
    date: date
    trader: str | None
    trader_tax_number: str | None
    net: float
    vat: float
    total: float
    cancelled: bool
    mydata_type: str | None
    mydata_mark: str | None
    in_mydata: bool
    open_eur: float | None
    rules: list[str]


class DocumentDetail(Document):
    lines: list[dict]
    mydata: dict | None
    settled_by: list[dict]
    bank: list[dict]
    findings: list[Finding]


class BankLine(BaseModel):
    id: int
    account: str
    booked_on: date
    amount: float
    description: str | None
    counterparty: str | None
    reference: str | None
    matched_to: str | None
    how: str | None
    rules: list[str]


class VatMonth(BaseModel):
    month: str
    output_vat_books: float
    input_vat_books: float
    payable_books: float
    output_vat_mydata: float
    input_vat_mydata: float
    payable_mydata: float
    difference: float
    reverse_charge_books: float
    reverse_charge_mydata: float


def csv_text(v: str | None) -> str:
    """Names and descriptions come from outside; one that starts like a formula must stay text in Excel."""
    return "'" + v if v and v[0] in "=+-@\t\r" else v or ""


def _finding(f: dict, lang: str) -> Finding:
    return Finding(id=f["id"], area=f["area"], rule=f["rule"], rule_title=RULES[f["rule"]].el if lang == "el" else RULES[f["rule"]].en,
                   severity=f["severity"], date=f["ref_date"], trader=f["trader"], document=f["fincode"], findoc=f["findoc"],
                   mydata_id=f["mydata_id"], bank_txn_id=f["bank_txn_id"], amount_eur=f["amount"], vat_at_risk_eur=f["vat_at_risk"],
                   message=f[f"msg_{lang}"], action=f[f"action_{lang}"] or "")


def _doc(r: dict) -> Document:
    return Document(findoc=r["FINDOC"], code=r["FINCODE"], date=r["TRNDATE"], trader=r.get("trader"), trader_tax_number=r.get("afm"),
                    net=r["NETAMNT"], vat=r["VATAMNT"], total=r["SUMAMNT"], cancelled=bool(r["ISCANCEL"]), mydata_type=r["MYDATA_TYPE"],
                    mydata_mark=r["MYDATA_MARK"], in_mydata=bool(r.get("md_mark") or r.get("mydata")), open_eur=r.get("open"),
                    rules=(r.get("rules") or "").split(",") if r.get("rules") else [])


@router.get("/summary", response_model=Summary, summary="Headline figures and findings per area")
def summary():
    k = views.kpis()
    areas = [AreaCount(area=a, findings=v["n"], high=v["high"], amount_eur=round(v["amount"], 2), vat_at_risk_eur=round(v["vat"], 2))
             for a, v in views.by_area().items()]
    return Summary(as_of=k["as_of"], sales_ytd_net=k["sales_ytd"], purchases_ytd_net=k["purchases_ytd"], mydata_documents=k["mydata_docs"],
                   mydata_matched=k["mydata_matched"], bank_lines=k["bank_lines"], bank_lines_matched=k["bank_matched"], findings=k["findings"],
                   findings_high=k["findings_high"], vat_at_risk_eur=k["vat_at_risk"], receivables_eur=k["receivables"], overdue_eur=k["overdue"],
                   payables_eur=k["payables"], payables_due_14_days_eur=k["due_14"], cash_at_bank_eur=k["cash"], areas=areas)


@router.get("/findings", response_model=list[Finding], summary="Every difference found, with what to do")
def findings(area: Area | None = None, rule: str | None = None, month: Month = None, lang: Literal["el", "en"] = "en"):
    return [_finding(f, lang) for f in views.findings(area=area, rule=rule.upper() if rule else None, month=month)]


@router.get("/findings.csv", summary="The findings as CSV, for Excel")
def findings_csv(area: Area | None = None, rule: str | None = None, month: Month = None, status: Status | None = None,
                 lang: Literal["el", "en"] = "el"):
    """Greek Excel splits columns at ";" and reads a decimal comma; English Excel "," and a decimal point."""
    def amount(v) -> str:
        return "" if v is None else f"{v:.2f}".replace(".", "," if lang == "el" else ".")

    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";" if lang == "el" else ",")
    w.writerow(["rule", "severity", "date", "trader", "document", "amount", "vat_at_risk", "message", "action"])
    for f in views.findings(area=area, rule=rule.upper() if rule else None, month=month, status=status):
        w.writerow([f["rule"], f["severity"], f["ref_date"], csv_text(f["trader"]), csv_text(f["fincode"]), amount(f["amount"]),
                    amount(f["vat_at_risk"]), csv_text(f[f"msg_{lang}"]), csv_text(f[f"action_{lang}"])])
    return StreamingResponse(iter(["﻿" + buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": "attachment; filename=findings.csv"})


@router.get("/documents", response_model=list[Document], summary="Sales or purchase documents with their myDATA status")
def documents(kind: Literal["sales", "purchases"] = "sales", q: str | None = None,
              status: Literal["issues", "nomark", "open"] | None = None, month: Month = None,
              limit: int = Query(200, ge=1, le=2000)):
    return [_doc(r) for r in views.documents(kind, q, status, month, limit=limit)]


@router.get("/documents/{findoc}", response_model=DocumentDetail, summary="One document: lines, myDATA, settlement, bank, findings")
def document(findoc: Annotated[int, Path(ge=0, le=MAX_ID)], lang: Literal["el", "en"] = "en"):
    d = views.document(findoc)
    if not d:
        raise HTTPException(404, "document not found")
    base = _doc(d).model_dump()
    return DocumentDetail(**base, lines=d["lines"], mydata=d["mydata"], settled_by=d["settled_by"], bank=d["bank"],
                          findings=[_finding(f, lang) for f in d["findings"]])


@router.get("/bank/lines", response_model=list[BankLine], summary="Bank statement lines and what each was matched to")
def bank_lines(account: Annotated[int | None, Query(ge=0, le=MAX_ID)] = None, status: Literal["issues", "matched"] | None = None,
               month: Month = None, limit: int = Query(300, ge=1, le=5000)):
    return [BankLine(id=r["id"], account=r["account"], booked_on=r["booked_on"], amount=r["amount"], description=r["description"],
                     counterparty=r["counterparty"], reference=r["reference"], matched_to=r["fincode"], how=r["how"],
                     rules=(r["rules"] or "").split(",") if r["rules"] else [])
            for r in views.bank_lines(account, status, None, month, limit)]


@router.get("/vat", response_model=list[VatMonth], summary="Output and input VAT per month, books against myDATA")
def vat(months: int = Query(12, ge=1, le=24)):
    return [VatMonth(month=r["month"], output_vat_books=r["out_books"], input_vat_books=r["in_books"], payable_books=r["payable_books"],
                     output_vat_mydata=r["out_md"], input_vat_mydata=r["in_md"], payable_mydata=r["payable_md"], difference=r["diff"],
                     reverse_charge_books=r["rc_books"], reverse_charge_mydata=r["rc_md"]) for r in views.vat(months)]


@router.get("/receivables", summary="Ageing per customer")
def receivables() -> list[dict]:
    return views.receivables()


@router.get("/payables", summary="What falls due per supplier")
def payables() -> list[dict]:
    return views.payables()


def _download(text: str, name: str) -> StreamingResponse:
    return StreamingResponse(iter(["\ufeff" + text]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f"attachment; filename={name}"})


@router.get("/entries.csv", summary="Entries for the ERP: approved and not exported yet; every proposed one (all=true); or the file of one export (batch)")
def entries_csv(lang: Literal["el", "en"] = "el", all: bool = False, batch: Annotated[str | None, Query(pattern=r"^\d{14}(-\d+)?$")] = None):
    from ..domain import work
    try:
        text = work.entries_csv(lang, only_approved=not all, batch=batch)
    except KeyError:
        raise HTTPException(404, "No such export.")
    return _download(text, f"entries-{batch}.csv" if batch else "entries.csv")


@router.get("/month/{month}.csv", summary="The month file: VAT, what makes the difference with myDATA, every finding and its decision")
def month_csv(month: Annotated[str, Path(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")], lang: Literal["el", "en"] = "el"):
    from ..domain import work
    m = work.month_file(month)
    v = m["vat"]
    num = lambda x: "" if x is None else f"{x:.2f}".replace(".", "," if lang == "el" else ".")  # noqa: E731
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";" if lang == "el" else ",")
    w.writerow(["month", "return_due", "ready", "output_vat_books", "input_vat_books", "payable_books", "output_vat_mydata", "input_vat_mydata",
                "payable_mydata", "difference", "difference_not_explained"])
    w.writerow([month, m["deadline"], "yes" if m["ready"] else "no", num(v["out_books"]), num(v["in_books"]), num(v["payable_books"]),
                num(v["out_md"]), num(v["in_md"]), num(v["payable_md"]), num(v["diff"]), num(m["left"])])
    if m["form"]:
        w.writerow([])
        w.writerow(["form_code", "amount"])
        for code in sorted(k for k, x in m["form"].items() if x):
            w.writerow([code, num(m["form"][code])])
    w.writerow([])
    w.writerow(["document", "trader", "side", "vat_books", "vat_mydata", "effect_on_payable", "who_acts", "rules"])
    for r in m["rows"] + m["rc_rows"]:
        w.writerow([csv_text(r["code"]), csv_text(r["trader"]), {"out": "output", "in": "input", "rc": "reverse charge"}[r["side"]], num(r["books"]),
                    num(r["mydata"]), num(r["effect"]), r["owner"], " ".join(r["rules"])])
    w.writerow([])
    w.writerow(["rule", "severity", "date", "trader", "document", "amount", "vat_at_risk", "status", "assigned_to", "note", "decided", "message"])
    for f in m["findings"]:
        w.writerow([f["rule"], f["severity"], f["ref_date"], csv_text(f["trader"]), csv_text(f["fincode"]), num(f["amount"]), num(f["vat_at_risk"]),
                    f["status"], csv_text(f["assignee"]), csv_text(f["note"]), f["updated"] or "", csv_text(f[f"msg_{lang}"])])
    return _download(buf.getvalue(), f"month-{month}.csv")
