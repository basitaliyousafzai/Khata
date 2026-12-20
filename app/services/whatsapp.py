"""WhatsApp phone number normalization and share link generation."""
import re
from datetime import date
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.models import Setting
from app.services.formatting import format_date, format_number


def normalize_whatsapp_number(phone: str | None) -> str:
    """Convert Pakistani/local phone numbers to international WhatsApp format.

    Examples:
      '0300-1234567'  -> '923001234567'
      '0300 1234567'  -> '923001234567'
      '+92 300-1234567' -> '923001234567'
      '00923001234567'  -> '923001234567'
      '3001234567'    -> '923001234567'
    """
    if not phone:
        return ""
    digits = re.sub(r"\D", "", str(phone))
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("03") and len(digits) == 11:
        return "92" + digits[1:]
    if digits.startswith("0") and len(digits) == 11:
        return "92" + digits[1:]
    if digits.startswith("3") and len(digits) == 10:
        return "92" + digits
    return digits


def build_whatsapp_url(phone: str | None, message: str) -> str:
    """Return https://wa.me/<number>?text=<message> link."""
    wa_num = normalize_whatsapp_number(phone)
    encoded_msg = quote(message or "", safe="")
    if wa_num:
        return f"https://wa.me/{wa_num}?text={encoded_msg}"
    return f"https://wa.me/?text={encoded_msg}"


def get_template(db: Session, key: str, fallback: str = "") -> str:
    s = db.query(Setting).filter(Setting.key == key).first()
    if s and s.value:
        return s.value
    return fallback


def render_reminder_message(
    db: Session,
    name: str,
    amount: float,
    due_date_val: date | None = None,
    as_of_date: date | None = None,
    style: str = "south_asian",
    date_fmt: str = "DD-MM-YYYY",
) -> str:
    default_tpl = (
        "Assalam o Alaikum {name},\n"
        "Your pending balance with me as of {date} is Rs. {amount}.\n"
        "{due_text}\n"
        "Please arrange the payment. Statement is attached.\n"
        "Thank you."
    )
    tpl = get_template(db, "whatsapp_template_reminder", default_tpl)
    today_str = format_date(as_of_date or date.today(), date_fmt)
    due_text = f"Due date: {format_date(due_date_val, date_fmt)}." if due_date_val else ""
    try:
        msg = tpl.format(
            name=name,
            date=today_str,
            amount=format_number(abs(amount), style=style),
            due_text=due_text,
        )
    except Exception:
        msg = default_tpl.format(
            name=name,
            date=today_str,
            amount=format_number(abs(amount), style=style),
            due_text=due_text,
        )
    # Clean up extra blank line if due_text is empty
    msg = re.sub(r"\n{3,}", "\n\n", msg).replace("\n\nThank you.", "\nThank you.").strip()
    return msg


def render_payment_message(
    db: Session,
    entry_type: str,
    name: str,
    amount: float,
    entry_date: date,
    account_name: str,
    remaining_balance: float,
    style: str = "south_asian",
    date_fmt: str = "DD-MM-YYYY",
) -> str:
    if entry_type == "RECEIVED":
        tpl_key = "whatsapp_template_received"
        default_tpl = (
            "Dear {name}, I received Rs. {amount} on {date} via {account}. "
            "Your remaining balance is Rs. {balance}. Thank you."
        )
    else:
        tpl_key = "whatsapp_template_given"
        default_tpl = (
            "Dear {name}, I paid you Rs. {amount} on {date} via {account}. "
            "Remaining balance: Rs. {balance}."
        )
    tpl = get_template(db, tpl_key, default_tpl)
    date_str = format_date(entry_date, date_fmt)
    amt_str = format_number(abs(amount), style=style)
    bal_abs = format_number(abs(remaining_balance), style=style)
    if remaining_balance > 0.005:
        bal_str = f"{bal_abs} (receivable)"
    elif remaining_balance < -0.005:
        bal_str = f"{bal_abs} (payable)"
    else:
        bal_str = "0 (Settled)"

    try:
        return tpl.format(
            name=name,
            amount=amt_str,
            date=date_str,
            account=account_name or "Cash",
            balance=bal_str,
        )
    except Exception:
        return default_tpl.format(
            name=name,
            amount=amt_str,
            date=date_str,
            account=account_name or "Cash",
            balance=bal_str,
        )
