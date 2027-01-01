"""Read ads from text copied off the Meta Ad Library page (Ctrl+A, Ctrl+C).

Each ad on that page starts with its library ID and start date, then the page name, a
"Sponsored" line and the ad itself. The labels are recognised in English, French and Arabic.
"""

import datetime
import re
import unicodedata

from django.utils import timezone

from .models import Ad

ID_LABEL = re.compile(r"(?:library id|biblioth[eè]que|المكتبة)\s*:\s*(\d{10,20})?$", re.I)
SPONSORED = {"sponsored", "sponsorise", "sponsorisee", "commandite", "ممول", "اعلان ممول", "برعاية"}
ACTIVE = {"active", "actif", "active ad", "نشط", "نشطة"}
INACTIVE = {"inactive", "inactif", "غير نشط", "غير نشطة"}
COPIES = re.compile(r"(\d+)\s+(?:من\s+)?(?:ads\b|publicit|اعلان|الاعلان)", re.I)
DOMAIN = re.compile(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", re.I)
PLAYER = re.compile(r"\d+:\d\d(\s*/\s*\d+:\d\d)?")
MONTHS = [
    ["jan", "يناير", "جانفي", "كانون الثاني"], ["feb", "fev", "فبراير", "فيفري", "شباط"],
    ["mar", "مارس", "اذار"], ["apr", "avr", "ابريل", "افريل", "نيسان"],
    ["may", "mai", "مايو", "ماي", "ايار"], ["jun", "juin", "يونيو", "جوان", "حزيران"],
    ["jul", "juil", "يوليو", "جويلية", "تموز"], ["aug", "aou", "اغسطس", "اوت", "اب"],
    ["sep", "سبتمبر", "ايلول"], ["oct", "اكتوبر", "تشرين الاول"],
    ["nov", "نوفمبر", "تشرين الثاني"], ["dec", "ديسمبر", "كانون الاول"],
]
MONTH_OF = {name: n for n, names in enumerate(MONTHS, start=1) for name in names}
WORD = r"([^\W\d_]+(?: (?:الثاني|الاول))?)\.?"
DATE = re.compile(rf"(\d{{1,2}}) {WORD},? (\d{{4}})|{WORD} (\d{{1,2}}), (\d{{4}})")


def parse(text):
    """Return (ads ready to save, [problems])."""
    lines = [clean for line in text.splitlines() if (clean := _clean(line))]
    starts = []
    for i, line in enumerate(lines):
        label = ID_LABEL.search(line)
        if not label:
            continue
        # The number can be copied onto its own line.
        ad_id = label[1] or (lines[i + 1] if i + 1 < len(lines) else "")
        if re.fullmatch(r"\d{10,20}", ad_id):
            starts.append((i, ad_id))

    ads, problems = [], []
    for n, (start, ad_id) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        block = lines[start + 1:end]
        before = _plain(lines[start - 1]) if start else ""
        # The line just above the next ID is that next ad's status.
        if block and _plain(block[-1]) in ACTIVE | INACTIVE:
            block.pop()
        try:
            ads.append(_read(ad_id, block, active=before not in INACTIVE))
        except ValueError as e:
            problems.append(f"الإعلان {ad_id}: {e}")
    return ads, problems


def _read(ad_id, block, active):
    mark = next((i for i, line in enumerate(block) if _plain(line) in SPONSORED), None)
    if not mark:
        raise ValueError("ما لقيناش اسم الصفحة")
    header, body = block[:mark - 1], block[mark + 1:]
    dates = [d for line in header for d in _dates(line)]
    if not dates:
        raise ValueError("ما لقيناش تاريخ البداية")
    copies = next((int(m[1]) for line in header if (m := COPIES.search(_plain(line)))), 1)

    body = [line for line in body if not PLAYER.fullmatch(line)]
    site = next((i for i, line in enumerate(body) if DOMAIN.fullmatch(line)), None)
    domain = body[site].lower() if site is not None else ""
    after = body[site + 1:] if site is not None else []
    return {
        "platform": Ad.Platform.FACEBOOK,
        "external_id": ad_id,
        "page_name": block[mark - 1][:200],
        "title": after[0][:300] if after else "",
        "text": "\n".join(body[:site])[:5000],
        "url": f"https://www.facebook.com/ads/library/?id={ad_id}",
        "landing_url": f"https://{domain}" if domain and domain != "fb.me" else "",
        "started": dates[0],
        "last_seen": timezone.localdate() if active else dates[-1],
        "copies": max(1, min(copies, 1000)),
    }


def _clean(line):
    """Drop invisible characters and turn Arabic digits into 0-9."""
    line = "".join(c for c in line if unicodedata.category(c) != "Cf")
    line = "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in line)
    return " ".join(line.split())


def _plain(line):
    """Lowercase without accents, Arabic vowel marks or hamza."""
    decomposed = unicodedata.normalize("NFD", line.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c)).strip()


def _dates(line):
    for m in DATE.finditer(_plain(line).replace("،", ",")):
        day, word, year = (m[1], m[2], m[3]) if m[1] else (m[5], m[4], m[6])
        month = MONTH_OF.get(word) or MONTH_OF.get(word[:4]) or MONTH_OF.get(word[:3])
        if month:
            try:
                yield datetime.date(int(year), month, int(day))
            except ValueError:
                continue
