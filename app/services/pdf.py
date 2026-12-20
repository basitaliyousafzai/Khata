"""PDF generation service using ReportLab with Urdu/Unicode shaping support."""
import io
import os
import re
from datetime import datetime
from typing import Any, Dict, List

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy.orm import Session

from app.models import Setting
from app.services.formatting import format_date, format_number

try:
    import arabic_reshaper
    from bidi.algorithm import get_display

    HAS_BIDI = True
except Exception:
    HAS_BIDI = False

_FONT_REGULAR = "Helvetica"
_FONT_BOLD = "Helvetica-Bold"
_FONTS_REGISTERED = False


def _register_unicode_fonts():
    global _FONT_REGULAR, _FONT_BOLD, _FONTS_REGISTERED
    if _FONTS_REGISTERED:
        return
    _FONTS_REGISTERED = True

    candidates = [
        (r"C:\Windows\Fonts\tahoma.ttf", r"C:\Windows\Fonts\tahomabd.ttf"),
        (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]
    for reg_path, bold_path in candidates:
        if os.path.exists(reg_path):
            try:
                pdfmetrics.registerFont(TTFont("KhataUnicode", reg_path))
                _FONT_REGULAR = "KhataUnicode"
                if os.path.exists(bold_path):
                    pdfmetrics.registerFont(TTFont("KhataUnicodeBold", bold_path))
                    _FONT_BOLD = "KhataUnicodeBold"
                else:
                    _FONT_BOLD = "KhataUnicode"
                return
            except Exception:
                continue


def _has_rtl(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]", text))


def shape_text(value: Any) -> str:
    """Prepare English + Urdu/Unicode strings safely for ReportLab."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    if _has_rtl(text) and HAS_BIDI:
        try:
            reshaped = arabic_reshaper.reshape(text)
            return get_display(reshaped)
        except Exception:
            return text
    return text


def _get_header_info(db: Session | None) -> Dict[str, str]:
    info = {
        "business_name": "My Khata",
        "business_phone": "",
        "business_address": "",
        "currency_symbol": "Rs.",
        "number_format": "south_asian",
        "date_format": "DD-MM-YYYY",
    }
    if db is None:
        return info
    for s in db.query(Setting).all():
        if s.key in info and s.value:
            info[s.key] = s.value
    return info


def _footer_callback(canvas, doc):
    canvas.saveState()
    _register_unicode_fonts()
    canvas.setFont(_FONT_REGULAR, 8)
    canvas.setFillColor(colors.HexColor("#64748b"))
    generated = datetime.now().strftime("%d-%m-%Y %I:%M %p")
    canvas.drawString(14 * mm, 10 * mm, f"Generated on {generated}  |  Khata Ledger App")
    canvas.drawRightString(A4[0] - 14 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def _build_pdf_doc(
    title: str,
    subtitle: str,
    biz_info: Dict[str, str],
    meta_lines: List[str],
    headers: List[str],
    rows: List[List[str]],
    col_widths: List[float],
    closing_banner: str = "",
    closing_color: str = "#0f766e",
    summary_pairs: List[tuple[str, str]] | None = None,
) -> bytes:
    _register_unicode_fonts()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=title,
    )

    styles = getSampleStyleSheet()
    st_biz = ParagraphStyle(
        "BizTitle",
        parent=styles["Title"],
        fontName=_FONT_BOLD,
        fontSize=16,
        textColor=colors.HexColor("#0f172a"),
        alignment=0,
        spaceAfter=2,
    )
    st_title = ParagraphStyle(
        "DocTitle",
        parent=styles["Heading2"],
        fontName=_FONT_BOLD,
        fontSize=12,
        textColor=colors.HexColor("#0f766e"),
        spaceAfter=2,
    )
    st_meta = ParagraphStyle(
        "Meta",
        parent=styles["Normal"],
        fontName=_FONT_REGULAR,
        fontSize=8.5,
        textColor=colors.HexColor("#334155"),
        leading=12,
    )
    st_cell = ParagraphStyle(
        "Cell",
        parent=styles["Normal"],
        fontName=_FONT_REGULAR,
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#0f172a"),
    )
    st_cell_bold = ParagraphStyle(
        "CellBold",
        parent=st_cell,
        fontName=_FONT_BOLD,
    )
    st_hdr = ParagraphStyle(
        "Hdr",
        parent=st_cell_bold,
        textColor=colors.white,
        fontSize=8,
    )
    st_banner = ParagraphStyle(
        "Banner",
        parent=styles["Normal"],
        fontName=_FONT_BOLD,
        fontSize=10.5,
        textColor=colors.white,
        alignment=1,
    )

    elements = []

    # Header block
    biz_name = shape_text(biz_info["business_name"])
    right_bits = []
    if biz_info.get("business_phone"):
        right_bits.append(f"Phone: {shape_text(biz_info['business_phone'])}")
    if biz_info.get("business_address"):
        right_bits.append(shape_text(biz_info["business_address"]))

    hdr_table = Table(
        [
            [
                Paragraph(biz_name, st_biz),
                Paragraph("<br/>".join(right_bits), ParagraphStyle("R", parent=st_meta, alignment=2)),
            ]
        ],
        colWidths=[110 * mm, 72 * mm],
    )
    hdr_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), 1.5, colors.HexColor("#0f766e")),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    elements.append(hdr_table)
    elements.append(Spacer(1, 6))

    elements.append(Paragraph(shape_text(title), st_title))
    if subtitle:
        elements.append(Paragraph(shape_text(subtitle), st_meta))
    for ml in meta_lines:
        if ml:
            elements.append(Paragraph(shape_text(ml), st_meta))
    elements.append(Spacer(1, 6))

    if summary_pairs:
        s_row = []
        for k, v in summary_pairs:
            s_row.append(
                Paragraph(
                    f"<font size='7' color='#64748b'>{shape_text(k)}</font><br/>"
                    f"<font size='10'><b>{shape_text(v)}</b></font>",
                    st_cell,
                )
            )
        sw = 182 * mm / max(1, len(s_row))
        st_tbl = Table([s_row], colWidths=[sw] * len(s_row))
        st_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f1f5f9")),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        elements.append(st_tbl)
        elements.append(Spacer(1, 8))

    # Main table
    table_data = [[Paragraph(shape_text(h), st_hdr) for h in headers]]
    for idx, r in enumerate(rows):
        is_total = idx == len(rows) - 1 and r and str(r[0]).lower().startswith("total")
        row_style = st_cell_bold if is_total else st_cell
        table_data.append([Paragraph(shape_text(c), row_style) for c in r])

    tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
    t_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if rows and str(rows[-1][0]).lower().startswith("total"):
        t_style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e2e8f0")))
    tbl.setStyle(TableStyle(t_style))
    elements.append(tbl)

    if closing_banner:
        elements.append(Spacer(1, 10))
        b_tbl = Table([[Paragraph(shape_text(closing_banner), st_banner)]], colWidths=[182 * mm])
        b_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(closing_color)),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                    ("ROUNDEDCORNERS", [4, 4, 4, 4]),
                ]
            )
        )
        elements.append(b_tbl)

    doc.build(elements, onFirstPage=_footer_callback, onLaterPages=_footer_callback)
    return buf.getvalue()


def generate_person_ledger_pdf(db: Session | None, ledger_data: Dict[str, Any]) -> bytes:
    info = _get_header_info(db)
    sym = info["currency_symbol"]
    style = info["number_format"]
    dfmt = info["date_format"]
    c = ledger_data["contact"]

    period = "All Dates"
    if ledger_data.get("date_from") or ledger_data.get("date_to"):
        period = (
            f"From: {format_date(ledger_data.get('date_from'), dfmt) or 'Beginning'}  "
            f"To: {format_date(ledger_data.get('date_to'), dfmt) or 'Today'}"
        )

    meta = [
        f"Party Name: {c['name']}",
        f"Phone: {c['phone'] or '-'}" + (f"  |  Address: {c['address']}" if c.get("address") else ""),
        f"Period: {period}",
    ]

    headers = ["Date", "Particulars / Description", "Ref", "Debit (Gave)", "Credit (Recv)", "Running Bal"]
    rows = []
    for r in ledger_data["rows"]:
        rows.append(
            [
                format_date(r["date"], dfmt) if r["date"] else "-",
                r["particulars"],
                r.get("ref_no") or "",
                format_number(r["debit"], style) if r["debit"] > 0 else "",
                format_number(r["credit"], style) if r["credit"] > 0 else "",
                r["running_label"],
            ]
        )
    rows.append(
        [
            "Totals",
            "",
            "",
            format_number(ledger_data["total_debit"], style),
            format_number(ledger_data["total_credit"], style),
            ledger_data["closing_label"],
        ]
    )

    cl = ledger_data["closing_balance"]
    if cl > 0.005:
        banner = f"Closing Balance: {sym} {format_number(cl, style)} receivable (You will GET)"
        bcol = "#059669"
    elif cl < -0.005:
        banner = f"Closing Balance: {sym} {format_number(abs(cl), style)} payable (You will GIVE)"
        bcol = "#dc2626"
    else:
        banner = "Closing Balance: Settled (Rs. 0)"
        bcol = "#475569"

    return _build_pdf_doc(
        title="Person Khata Statement",
        subtitle="",
        biz_info=info,
        meta_lines=meta,
        headers=headers,
        rows=rows,
        col_widths=[21 * mm, 67 * mm, 16 * mm, 24 * mm, 24 * mm, 30 * mm],
        closing_banner=banner,
        closing_color=bcol,
    )


def generate_account_ledger_pdf(db: Session | None, ledger_data: Dict[str, Any]) -> bytes:
    info = _get_header_info(db)
    sym = info["currency_symbol"]
    style = info["number_format"]
    dfmt = info["date_format"]
    a = ledger_data["account"]

    period = "All Dates"
    if ledger_data.get("date_from") or ledger_data.get("date_to"):
        period = (
            f"From: {format_date(ledger_data.get('date_from'), dfmt) or 'Beginning'}  "
            f"To: {format_date(ledger_data.get('date_to'), dfmt) or 'Today'}"
        )
    meta = [
        f"Account: {a['name']} ({a['type'].title()})" + (f"  |  No: {a['account_number']}" if a.get("account_number") else ""),
        f"Period: {period}",
    ]
    headers = ["Date", "Particulars / Description", "Ref", "Debit (Out)", "Credit (In)", "Running Bal"]
    rows = []
    for r in ledger_data["rows"]:
        rows.append(
            [
                format_date(r["date"], dfmt) if r["date"] else "-",
                r["particulars"],
                r.get("ref_no") or "",
                format_number(r["debit"], style) if r["debit"] > 0 else "",
                format_number(r["credit"], style) if r["credit"] > 0 else "",
                r["running_label"],
            ]
        )
    rows.append(
        [
            "Totals",
            "",
            "",
            format_number(ledger_data["total_debit"], style),
            format_number(ledger_data["total_credit"], style),
            ledger_data["closing_label"],
        ]
    )
    cl = ledger_data["closing_balance"]
    banner = f"Closing Balance: {sym} {format_number(cl, style)}"
    return _build_pdf_doc(
        title="Account Statement",
        subtitle="",
        biz_info=info,
        meta_lines=meta,
        headers=headers,
        rows=rows,
        col_widths=[21 * mm, 67 * mm, 16 * mm, 24 * mm, 24 * mm, 30 * mm],
        closing_banner=banner,
        closing_color="#0f766e" if cl >= 0 else "#dc2626",
    )


def generate_payment_receipt_pdf(
    db: Session | None,
    entry: Dict[str, Any],
    contact_name: str,
    contact_phone: str,
    account_name: str,
    remaining_balance: float,
) -> bytes:
    info = _get_header_info(db)
    sym = info["currency_symbol"]
    style = info["number_format"]
    dfmt = info["date_format"]

    rec_no = entry.get("reference_no") or f"RCP-{entry['id']:04d}"
    etitle = "Payment Received Receipt" if entry["entry_type"] == "RECEIVED" else "Payment Voucher"
    if remaining_balance > 0.005:
        rem_txt = f"{sym} {format_number(remaining_balance, style)} receivable"
    elif remaining_balance < -0.005:
        rem_txt = f"{sym} {format_number(abs(remaining_balance), style)} payable"
    else:
        rem_txt = f"{sym} 0 (Settled)"

    rows = [
        ["Receipt No", rec_no],
        ["Date", format_date(entry["date"], dfmt)],
        ["Party Name", contact_name],
        ["Phone", contact_phone or "-"],
        ["Transaction Type", entry["entry_type"]],
        ["Account", account_name or "N/A (Adjustment)"],
        ["Amount", f"{sym} {format_number(entry['amount'], style)}"],
        ["Description / Note", entry.get("description") or "-"],
        ["Remaining Balance", rem_txt],
    ]
    return _build_pdf_doc(
        title=etitle,
        subtitle=f"Official Payment Receipt #{rec_no}",
        biz_info=info,
        meta_lines=[],
        headers=["Field", "Details"],
        rows=rows,
        col_widths=[60 * mm, 122 * mm],
        closing_banner=f"Amount: {sym} {format_number(entry['amount'], style)}  |  Balance: {rem_txt}",
        closing_color="#059669" if entry["entry_type"] == "RECEIVED" else "#0f766e",
    )


def generate_report_pdf(db: Session | None, report: Dict[str, Any]) -> bytes:
    info = _get_header_info(db)
    sym = info["currency_symbol"]
    style = info["number_format"]
    dfmt = info["date_format"]
    rt = report["report_type"]

    if rt == "account" and "rows" in report:
        return generate_account_ledger_pdf(db, report)

    period = ""
    if report.get("date_from") or report.get("date_to"):
        period = (
            f"Period: {format_date(report.get('date_from'), dfmt) or 'Beginning'} "
            f"to {format_date(report.get('date_to'), dfmt) or 'Today'}"
        )

    summary = report.get("summary", {})
    summary_pairs = []
    if rt in ("daily", "day_book", "weekly", "monthly", "custom", "category"):
        summary_pairs = [
            ("Income", f"{sym} {format_number(summary.get('total_income', 0), style)}"),
            ("Expense", f"{sym} {format_number(summary.get('total_expense', 0), style)}"),
            ("Savings", f"{sym} {format_number(summary.get('savings', 0), style)}"),
            ("Khata In/Out", f"{format_number(summary.get('khata_received', 0) + summary.get('khata_taken', 0), style)} / {format_number(summary.get('khata_given', 0) + summary.get('khata_paid', 0), style)}"),
        ]
        headers = ["Date", "Type", "Account", "Particulars", "In", "Out"]
        rows = [
            [
                format_date(i["date"], dfmt),
                i["type"],
                i["account"],
                i["particulars"],
                format_number(i["money_in"], style) if i["money_in"] else "",
                format_number(i["money_out"], style) if i["money_out"] else "",
            ]
            for i in report.get("items", [])
        ]
        if not rows:
            rows = [["-", "-", "-", "No records for this period.", "", ""]]
        rows.append(
            [
                "Totals",
                "",
                "",
                "",
                format_number(summary.get("total_cash_in", 0), style),
                format_number(summary.get("total_cash_out", 0), style),
            ]
        )
        widths = [21 * mm, 22 * mm, 24 * mm, 71 * mm, 22 * mm, 22 * mm]
        return _build_pdf_doc(
            title=report["title"],
            subtitle=period,
            biz_info=info,
            meta_lines=[],
            headers=headers,
            rows=rows,
            col_widths=widths,
            summary_pairs=summary_pairs,
        )

    if rt == "yearly":
        headers = ["Month", "Income", "Expense", "Savings"]
        rows = [
            [
                m["month"],
                format_number(m["income"], style),
                format_number(m["expense"], style),
                format_number(m["savings"], style),
            ]
            for m in report.get("months", [])
        ]
        rows.append(
            [
                "Totals",
                format_number(summary.get("total_income", 0), style),
                format_number(summary.get("total_expense", 0), style),
                format_number(summary.get("savings", 0), style),
            ]
        )
        return _build_pdf_doc(
            title=report["title"],
            subtitle=period,
            biz_info=info,
            meta_lines=[],
            headers=headers,
            rows=rows,
            col_widths=[50 * mm, 44 * mm, 44 * mm, 44 * mm],
        )

    if rt == "person_khata":
        headers = ["Name", "Opening", "Given", "Received", "Taken", "Paid", "Adj", "Closing"]
        rows = [
            [
                r["name"],
                format_number(r["opening"], style),
                format_number(r["given"], style),
                format_number(r["received"], style),
                format_number(r["taken"], style),
                format_number(r["paid"], style),
                format_number(r["adj_plus"] - r["adj_minus"], style),
                r["closing_label"],
            ]
            for r in report.get("rows", [])
        ]
        rows.append(
            [
                "Totals",
                format_number(summary.get("opening", 0), style),
                format_number(summary.get("given", 0), style),
                format_number(summary.get("received", 0), style),
                format_number(summary.get("taken", 0), style),
                format_number(summary.get("paid", 0), style),
                format_number(summary.get("adj_plus", 0) - summary.get("adj_minus", 0), style),
                format_number(summary.get("closing", 0), style),
            ]
        )
        return _build_pdf_doc(
            title=report["title"],
            subtitle=period,
            biz_info=info,
            meta_lines=[],
            headers=headers,
            rows=rows,
            col_widths=[36 * mm, 20 * mm, 20 * mm, 20 * mm, 19 * mm, 19 * mm, 18 * mm, 30 * mm],
        )

    if rt in ("receivable", "payable"):
        headers = ["Name", "Phone", "Address", "Balance"]
        rows = [
            [r["name"], r["phone"] or "-", r["address"] or "-", f"{sym} {format_number(r['abs_balance'], style)}"]
            for r in report.get("rows", [])
        ]
        if not rows:
            rows = [["No pending entries", "", "", ""]]
        rows.append(["Totals", "", f"{summary.get('count', 0)} people", f"{sym} {format_number(summary.get('total', 0), style)}"])
        return _build_pdf_doc(
            title=report["title"],
            subtitle=period,
            biz_info=info,
            meta_lines=[],
            headers=headers,
            rows=rows,
            col_widths=[50 * mm, 35 * mm, 62 * mm, 35 * mm],
            closing_banner=f"Total {'Receivable' if rt == 'receivable' else 'Payable'}: {sym} {format_number(summary.get('total', 0), style)}",
            closing_color="#059669" if rt == "receivable" else "#dc2626",
        )

    if rt in ("payments_received", "payments_given"):
        headers = ["Date", "Party", "Type", "Account", "Ref", "Amount"]
        rows = [
            [
                format_date(r["date"], dfmt),
                r["contact_name"],
                r["entry_type"],
                r["account_name"],
                r["ref_no"],
                format_number(r["amount"], style),
            ]
            for r in report.get("rows", [])
        ]
        if not rows:
            rows = [["-", "No entries found.", "", "", "", ""]]
        rows.append(["Totals", "", "", "", f"{summary.get('count', 0)} items", format_number(summary.get("total", 0), style)])
        return _build_pdf_doc(
            title=report["title"],
            subtitle=period,
            biz_info=info,
            meta_lines=[],
            headers=headers,
            rows=rows,
            col_widths=[22 * mm, 46 * mm, 24 * mm, 28 * mm, 26 * mm, 36 * mm],
        )

    if rt == "overdue":
        headers = ["Party", "Phone", "Due Date", "Days Over", "Pending Amt"]
        rows = [
            [
                r["contact_name"],
                r["phone"] or "-",
                format_date(r["due_date"], dfmt),
                str(r["days_overdue"]),
                f"{sym} {format_number(r['pending_amount'], style)}",
            ]
            for r in report.get("rows", [])
        ]
        if not rows:
            rows = [["No overdue entries", "", "", "", ""]]
        rows.append(["Totals", "", "", "", f"{sym} {format_number(summary.get('total_overdue', 0), style)}"])
        return _build_pdf_doc(
            title=report["title"],
            subtitle=period,
            biz_info=info,
            meta_lines=[],
            headers=headers,
            rows=rows,
            col_widths=[52 * mm, 36 * mm, 28 * mm, 26 * mm, 40 * mm],
        )

    if rt == "trial_balance":
        headers = ["Group", "Account / Person", "Debit (Dr)", "Credit (Cr)", "Status"]
        rows = [
            [
                r["group"],
                r["name"],
                format_number(r["debit"], style) if r["debit"] else "",
                format_number(r["credit"], style) if r["credit"] else "",
                r["closing_label"],
            ]
            for r in report.get("rows", [])
        ]
        rows.append(
            [
                "Totals",
                "",
                format_number(summary.get("total_debit", 0), style),
                format_number(summary.get("total_credit", 0), style),
                format_number(summary.get("net_position", 0), style),
            ]
        )
        return _build_pdf_doc(
            title=report["title"],
            subtitle=period,
            biz_info=info,
            meta_lines=[],
            headers=headers,
            rows=rows,
            col_widths=[36 * mm, 52 * mm, 30 * mm, 30 * mm, 34 * mm],
        )

    # Fallback account summary
    headers = ["Account", "Type", "Account No", "Balance"]
    rows = [
        [a["name"], a["type"].title(), a["account_number"] or "-", format_number(a["balance"], style)]
        for a in report.get("accounts", [])
    ]
    rows.append(["Totals", "", "", format_number(summary.get("total_balance", 0), style)])
    return _build_pdf_doc(
        title=report.get("title", "Report"),
        subtitle=period,
        biz_info=info,
        meta_lines=[],
        headers=headers,
        rows=rows,
        col_widths=[52 * mm, 36 * mm, 50 * mm, 44 * mm],
    )
