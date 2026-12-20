"""Currency, date, and number formatting helpers."""
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP


def round_money(value: float | int | Decimal | None) -> float:
    if value is None:
        return 0.0
    d = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(d)


def format_number(value: float | int | None, style: str = "south_asian") -> str:
    """Format number with thousands separators (South Asian 1,25,000 or standard 125,000)."""
    val = round_money(value)
    negative = val < 0
    val = abs(val)
    is_whole = abs(val - int(val)) < 1e-9

    int_part = str(int(val))
    frac_part = "" if is_whole else f"{val:.2f}".split(".")[1]

    if style == "south_asian" and len(int_part) > 3:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        formatted_int = ",".join(groups) + "," + last3
    else:
        formatted_int = f"{int(val):,}"

    result = f"{formatted_int}.{frac_part}" if frac_part else formatted_int
    return f"-{result}" if negative else result


def format_money(value: float | int | None, symbol: str = "Rs.", style: str = "south_asian") -> str:
    val = round_money(value)
    prefix = f"-{symbol} " if val < 0 else f"{symbol} "
    return f"{prefix}{format_number(abs(val), style=style)}"


def format_date(d: date | datetime | str | None, fmt: str = "DD-MM-YYYY") -> str:
    if not d:
        return ""
    if isinstance(d, str):
        try:
            d = datetime.fromisoformat(d[:10]).date()
        except Exception:
            return d
    if isinstance(d, datetime):
        d = d.date()
    if fmt == "YYYY-MM-DD":
        return d.strftime("%Y-%m-%d")
    if fmt == "MM-DD-YYYY":
        return d.strftime("%m-%d-%Y")
    return d.strftime("%d-%m-%Y")


def balance_dr_cr(balance: float, style: str = "south_asian") -> str:
    """Format running balance with Dr (receivable) or Cr (payable)."""
    b = round_money(balance)
    if abs(b) < 0.005:
        return "0 Settled"
    if b > 0:
        return f"{format_number(b, style=style)} Dr"
    return f"{format_number(abs(b), style=style)} Cr"
