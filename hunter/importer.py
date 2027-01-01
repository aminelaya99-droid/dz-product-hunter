"""Load products from the «أفضل 20 منتج» tab of the supplier analysis workbook."""

import re
import zipfile

from django.core.exceptions import ValidationError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from .models import Product

SHEET = "أفضل 20 منتج"
COLUMNS = {
    "المنتج": "name", "أرخص مورد": "supplier", "المنشور": "source_url",
    "سعر البيع المقترح": "sell_price", "مصادر أخرى وأسعارها": "other_suppliers",
    "عدد الصفحات المنافسة": "competitor_pages", "أبرز المنافسين وإعلاناتهم": "competitors",
    "الطلب/30": "demand", "المنافسة/20": "competition", "التوقيت/15": "season",
    "التوصيل/10": "delivery", "زاوية الإعلان بالدارجة": "angle", "الجمهور": "audience",
    "ملاحظات": "private_notes",
}
NUMBERS = {"sell_price", "competitor_pages", "demand", "competition", "season", "delivery"}
REQUIRED = {"المنتج", "سعر الجملة", "سعر البيع المقترح", "الطلب/30", "المنافسة/20", "التوقيت/15", "التوصيل/10"}


class WorkbookError(Exception):
    pass


def import_workbook(file):
    """Create or update products by name. Returns (created, updated, [row errors])."""
    try:
        book = load_workbook(file, read_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, ValueError, OSError) as e:
        raise WorkbookError("الملف ماشي Excel صحيح (.xlsx).") from e
    if SHEET not in book.sheetnames:
        raise WorkbookError(f"ما لقيناش الورقة «{SHEET}» في الملف.")
    rows = book[SHEET].iter_rows(values_only=True)
    header = [str(h).strip() if h else "" for h in next(rows, ())]
    missing = REQUIRED - set(header)
    if missing:
        raise WorkbookError("ناقص أعمدة: " + "، ".join(sorted(missing)))

    created = updated = 0
    errors = []
    for number, values in enumerate(rows, start=2):
        row = dict(zip(header, values))
        if not row.get("المنتج"):
            continue
        name = str(row["المنتج"]).strip()
        try:
            data = _row_data(row)
            product = Product.objects.filter(name=name).first() or Product()
            is_new = product.pk is None
            for field, value in data.items():
                setattr(product, field, value)
            product.full_clean()
        except (ValidationError, ValueError, TypeError, ArithmeticError) as e:
            detail = "، ".join(e.messages) if isinstance(e, ValidationError) else "رقم ناقص ولا غالط"
            errors.append(f"السطر {number} ({name}): {detail}")
            continue
        product.save()
        created += is_new
        updated += not is_new
    return created, updated, errors


def _row_data(row):
    data = {}
    for column, field in COLUMNS.items():
        value = row.get(column)
        if field in NUMBERS:
            data[field] = None if value in (None, "") else int(value)
        else:
            data[field] = "" if value is None else str(value).strip()
    # The sheet's wholesale price may be for a carton of several units.
    data["wholesale"] = round(float(row["سعر الجملة"]) / float(row.get("عدد القطع") or 1))
    bundle = re.search(r"زوج\s*([\d,]+)", str(row.get("العرض المقترح") or ""))
    data["bundle_price"] = int(bundle[1].replace(",", "")) if bundle else None
    return data
