from decimal import Decimal


def to_paise(amount: str) -> int:
    return int(Decimal(amount) * 100)


def rupees(paise: int) -> str:
    """2000000 -> ₹20,000 and 1234567890 -> ₹1,23,45,678.90"""
    sign, paise = ("-" if paise < 0 else ""), abs(paise)
    whole, part = divmod(paise, 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join([*groups, tail])
    return f"{sign}₹{text}" + (f".{part:02d}" if part else "")


def units(micro: int) -> str:
    return f"{Decimal(micro) / 1_000_000:.6f}".rstrip("0").rstrip(".")
