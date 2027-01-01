"""Load ads from a JSON or CSV export.

Every export names its columns differently, so each field lists the names it accepts.
"""

import csv
import datetime
import io
import json
import re

from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import Ad

ALIASES = {
    "external_id": ["adArchiveId", "ad_archive_id", "adArchiveID", "ad_id", "id"],
    "page_name": ["pageName", "page_name", "advertiserName", "advertiser_name", "brand_name"],
    "title": ["title", "ad_creative_link_title", "ad_title"],
    "text": ["bodyText", "text", "body", "ad_text"],
    "url": ["adLibraryUrl", "ad_snapshot_url", "url", "ad_url"],
    "landing_url": ["linkUrl", "link_url", "landing_page", "landing_url"],
    "started": ["startDate", "start_date", "ad_delivery_start_time", "first_seen"],
    "last_seen": ["last_seen", "scraped_at", "scrapedAt"],
    "ended": ["endDate", "end_date"],
    "active": ["isActive", "is_active"],
}


class AdFileError(Exception):
    pass


def import_ads(file):
    """Create or refresh ads. Returns (created, updated, [row errors])."""
    rows, errors = [], []
    for number, row in enumerate(_rows(file), start=1):
        try:
            if not isinstance(row, dict):
                raise ValueError
            rows.append(_normalize(row))
        except (ValueError, TypeError, OverflowError, OSError):
            errors.append(f"الإعلان {number}: ناقص الرقم ولا التاريخ ولا الشكل غالط")
    created, updated, refused = save_ads(rows)
    return created, updated, errors + refused


def save_ads(rows):
    """Save normalized ads, matching existing ones by platform and ID."""
    created = updated = 0
    errors = []
    for data in rows:
        key = {"platform": data["platform"], "external_id": data["external_id"]}
        ad = Ad.objects.filter(**key).first() or Ad(**key)
        is_new = ad.pk is None
        last_seen = ad.last_seen
        for field, value in data.items():
            setattr(ad, field, value)
        if last_seen:
            # An older export must not move an ad back in time.
            ad.last_seen = max(last_seen, ad.last_seen)
        try:
            ad.full_clean(exclude=["product"])
        except ValidationError as e:
            errors.append(f"الإعلان {ad.external_id}: " + "، ".join(e.messages))
            continue
        if ad.product is None:
            ad.product = ad.match_product()
        ad.save()
        created += is_new
        updated += not is_new
    return created, updated, errors


def _rows(file):
    try:
        text = file.read().decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise AdFileError("الملف لازم يكون UTF-8.") from e
    if file.name.lower().endswith(".csv"):
        return list(csv.DictReader(io.StringIO(text)))
    try:
        rows = json.loads(text)
    except ValueError as e:
        raise AdFileError("الملف ماشي JSON صحيح.") from e
    if isinstance(rows, dict):
        rows = rows.get("ads") or rows.get("items") or rows.get("results")
    if not isinstance(rows, list):
        raise AdFileError("ما لقيناش قائمة إعلانات في الملف.")
    return rows


def _normalize(row):
    def get(field):
        return next((row[k] for k in ALIASES[field] if row.get(k) not in (None, "")), None)

    external_id = str(get("external_id") or "").strip()
    if not external_id:
        raise ValueError("no id")
    url = str(get("url") or "")
    is_tiktok = "tiktok" in f"{row.get('platform', '')} {url}".lower()
    started = _date(get("started"))
    ended = get("ended")
    active = str(get("active")).lower() not in ("false", "0", "inactive")
    last_seen = _date(get("last_seen")) if get("last_seen") else timezone.localdate()
    if not active:
        last_seen = _date(ended) if ended else started
    if not url and not is_tiktok:
        url = f"https://www.facebook.com/ads/library/?id={external_id}"
    return {
        "platform": Ad.Platform.TIKTOK if is_tiktok else Ad.Platform.FACEBOOK,
        "external_id": external_id,
        "page_name": str(get("page_name") or "").strip()[:200],
        "title": str(get("title") or "").strip()[:300],
        "text": str(get("text") or "").strip(),
        "url": url,
        "landing_url": str(get("landing_url") or ""),
        "started": started,
        "last_seen": last_seen,
    }


def _date(value):
    """Accept a unix time in seconds or milliseconds, or an ISO date."""
    text = str(value).strip()
    if re.fullmatch(r"\d{10}(\.\d+)?|\d{13}", text):
        seconds = float(text) / (1000 if len(text) == 13 else 1)
        return datetime.datetime.fromtimestamp(seconds, timezone.get_current_timezone()).date()
    return datetime.date.fromisoformat(text[:10])
