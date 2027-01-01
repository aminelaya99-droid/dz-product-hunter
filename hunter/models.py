import datetime
import re
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from . import scoring


def _max(n):
    return [MaxValueValidator(n)]


PERCENT = [MinValueValidator(1), MaxValueValidator(100)]
MONEY = _max(1_000_000)


class Merchant(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    store_name = models.CharField("اسم المتجر", max_length=80, blank=True)
    active_until = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    confirm_pct = models.PositiveSmallIntegerField("نسبة التأكيد %", default=60, validators=PERCENT)
    deliver_pct = models.PositiveSmallIntegerField("نسبة التوصيل %", default=65, validators=PERCENT)
    cpa_usd = models.DecimalField(
        "تكلفة الطلبية في الإشهار ($)", max_digits=6, decimal_places=2, default=0.60,
        validators=[MinValueValidator(0)],
    )
    usd_rate = models.PositiveIntegerField(
        "سعر الدولار (دج)", default=260, validators=[MinValueValidator(1), *_max(10_000)]
    )
    confirm_cost = models.PositiveIntegerField("تكلفة تأكيد الطلبية (دج)", default=100, validators=MONEY)
    packaging = models.PositiveIntegerField("التغليف (دج)", default=30, validators=MONEY)
    return_cost = models.PositiveIntegerField("تكلفة الروتور (دج)", default=200, validators=MONEY)
    other_cost = models.PositiveIntegerField(
        "مصاريف أخرى لكل طلبية موصّلة (دج)", default=0, validators=MONEY,
        help_text="مثلا فرق التوصيل إذا تخلصو انت.",
    )

    RATE_FIELDS = [
        "confirm_pct", "deliver_pct", "cpa_usd", "usd_rate",
        "confirm_cost", "packaging", "return_cost", "other_cost",
    ]

    @property
    def is_active(self):
        return self.user.is_staff or bool(
            self.active_until and self.active_until >= timezone.localdate()
        )

    @property
    def rates(self):
        return scoring.Rates(**{f: float(getattr(self, f)) for f in self.RATE_FIELDS})

    def extend(self, days=30):
        today = timezone.localdate()
        start = self.active_until if self.active_until and self.active_until >= today else today
        self.active_until = start + datetime.timedelta(days=days)
        self.save(update_fields=["active_until"])


class Product(models.Model):
    name = models.CharField("المنتج", max_length=150, unique=True)
    supplier = models.CharField("المورد", max_length=100, blank=True)
    source_url = models.URLField("رابط المورد", max_length=500, blank=True)
    wholesale = models.PositiveIntegerField(
        "سعر الجملة للقطعة (دج)", validators=[MinValueValidator(1), *MONEY]
    )
    sell_price = models.PositiveIntegerField(
        "سعر البيع المقترح (دج)", validators=[MinValueValidator(1), *MONEY]
    )
    bundle_price = models.PositiveIntegerField(
        "سعر زوج قطع (دج)", null=True, blank=True, validators=[MinValueValidator(1), *MONEY]
    )
    demand = models.PositiveSmallIntegerField("الطلب / 30", validators=_max(30))
    competition = models.PositiveSmallIntegerField("المنافسة / 20", validators=_max(20))
    season = models.PositiveSmallIntegerField("التوقيت / 15", validators=_max(15))
    delivery = models.PositiveSmallIntegerField("سهولة التوصيل / 10", validators=_max(10))
    competitor_pages = models.PositiveSmallIntegerField("عدد الصفحات المنافسة", null=True, blank=True)
    competitors = models.TextField("أبرز المنافسين", blank=True)
    other_suppliers = models.TextField("موردين آخرين", blank=True)
    angle = models.TextField("زاوية الإعلان", blank=True)
    audience = models.CharField("الجمهور", max_length=200, blank=True)
    keywords = models.CharField(
        "كلمات الإعلانات", max_length=300, blank=True,
        help_text="كلمات بالعربية والفرنسية مفصولين بفاصلة. الإعلان اللي فيه وحدة منهم ولا اسم المنتج يتربط بالمنتج.",
    )
    private_notes = models.TextField("ملاحظات خاصة بيك (التجار ما يشوفوهاش)", blank=True)
    published = models.BooleanField("يبان للتجار", default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def ad_library_url(self):
        """Meta's public page with every active Algerian ad for this product."""
        return "https://www.facebook.com/ads/library/?" + urlencode({
            "active_status": "active", "ad_type": "all", "country": "DZ",
            "q": re.split("[,،]", self.keywords)[0].strip() or self.name,
            "search_type": "keyword_unordered",
        })


class Ad(models.Model):
    """One ad seen running in Algeria."""

    class Platform(models.TextChoices):
        FACEBOOK = "facebook", "فايسبوك"
        TIKTOK = "tiktok", "تيك توك"

    platform = models.CharField("المنصة", max_length=10, choices=Platform)
    external_id = models.CharField(max_length=200)
    page_name = models.CharField("الصفحة ولا الحساب", max_length=200)
    title = models.CharField("العنوان", max_length=300, blank=True)
    text = models.TextField("نص الإعلان", blank=True)
    url = models.URLField("رابط الإعلان", max_length=500)
    landing_url = models.URLField("رابط صفحة البيع", max_length=2000, blank=True)
    started = models.DateField("بدا نهار")
    last_seen = models.DateField("آخر مرة شفناه خدام")
    copies = models.PositiveSmallIntegerField("عدد النسخ", default=1, validators=[MinValueValidator(1)])
    product = models.ForeignKey(
        Product, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="المنتج",
        related_name="ads",
    )

    class Meta:
        ordering = ["started", "id"]
        constraints = [
            models.UniqueConstraint(fields=["platform", "external_id"], name="one_row_per_ad")
        ]

    def clean(self):
        if self.started and self.last_seen and self.started > self.last_seen:
            raise ValidationError({"started": "تاريخ البداية لازم يكون قبل آخر مرة شفناه."})

    def match_product(self):
        haystack = " ".join(f"{self.title} {self.text}".casefold().split())
        for product in Product.objects.all():
            keywords = [product.name, *re.split("[,،]", product.keywords)]
            words = [" ".join(w.casefold().split()) for w in keywords]
            if any(w and w in haystack for w in words):
                return product
        return None


class Campaign:
    """Copies of the same ad from one page, with the signals that it is selling."""

    LONG_RUN_DAYS = 21
    MANY_COPIES = 5
    SIGNALS = {"strong": "خدام من 3 سمانات ولا أكثر", "scaling": "نسخ بزاف", "new": "جديد"}

    def __init__(self, ads):
        self.ads = ads
        self.ad = ads[0]
        self.copies = sum(a.copies for a in ads)
        self.started = min(a.started for a in ads)
        self.last_seen = max(a.last_seen for a in ads)
        self.days = max((a.last_seen - a.started).days for a in ads)
        if self.days >= self.LONG_RUN_DAYS:
            self.signal = "strong"
        else:
            self.signal = "scaling" if self.copies >= self.MANY_COPIES else "new"
        self.signal_label = self.SIGNALS[self.signal]

    @classmethod
    def group(cls, ads):
        groups = {}
        for ad in ads:
            wording = " ".join((ad.title or ad.text).casefold().split()) or ad.external_id
            groups.setdefault((ad.platform, ad.page_name, wording), []).append(ad)
        return sorted(
            (cls(g) for g in groups.values()), key=lambda c: (c.days, c.copies), reverse=True
        )


class Store:
    """One advertising page, summed over its campaigns."""

    def __init__(self, campaigns):
        self.name = campaigns[0].ad.page_name
        self.platform = campaigns[0].ad.platform
        self.platform_label = campaigns[0].ad.get_platform_display()
        self.campaigns = len(campaigns)
        self.ads = sum(c.copies for c in campaigns)
        self.days = max(c.days for c in campaigns)
        self.strong = sum(c.signal == "strong" for c in campaigns)
        hosts = {urlsplit(a.landing_url).hostname for c in campaigns for a in c.ads}
        self.sites = sorted(h.removeprefix("www.") for h in hosts if h)

    @classmethod
    def group(cls, campaigns):
        groups = {}
        for c in campaigns:
            groups.setdefault((c.ad.platform, c.ad.page_name), []).append(c)
        return sorted(
            (cls(g) for g in groups.values()), key=lambda s: (s.strong, s.ads), reverse=True
        )


class Pick(models.Model):
    """One merchant's own numbers and decision for one product."""

    class Status(models.TextChoices):
        NONE = "", "بلا قرار"
        WATCH = "watch", "نتبعو"
        TEST = "test", "نجربو"
        REJECT = "reject", "ما يصلحش"

    merchant = models.ForeignKey(Merchant, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    status = models.CharField("القرار تاعك", max_length=10, choices=Status, blank=True, default="")
    sell_price = models.PositiveIntegerField(
        "سعر البيع تاعك (دج)", null=True, blank=True, validators=[MinValueValidator(1), *MONEY]
    )
    competitor_pages = models.PositiveSmallIntegerField(
        "شحال من صفحة منافسة لقيت؟", null=True, blank=True, validators=_max(1000)
    )
    note = models.TextField("ملاحظة", blank=True, max_length=1000)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["merchant", "product"], name="one_pick_per_product")
        ]


class Evaluation:
    """A product seen with one merchant's rates and, when saved, their own price and count."""

    def __init__(self, product, rates, pick=None):
        self.product = product
        self.pick = pick
        self.sell = (pick and pick.sell_price) or product.sell_price
        self.profit = scoring.profit(rates, product.wholesale, self.sell)
        self.bundle = (
            scoring.profit(rates, product.wholesale, product.bundle_price, units=2)
            if product.bundle_price else None
        )
        pages = pick.competitor_pages if pick else None
        self.competition = (
            product.competition if pages is None else scoring.competition_points(pages)
        )
        self.margin_points = scoring.margin_points(self.profit.margin)
        self.score = (
            product.demand + self.margin_points + self.competition
            + product.season + product.delivery
        )
        self.verdict = scoring.verdict(self.score, self.profit.margin)
        self.verdict_label = scoring.VERDICTS[self.verdict]

    @property
    def breakdown(self):
        p = self.product
        return [
            ("الطلب", p.demand, 30), ("الهامش", self.margin_points, 25),
            ("المنافسة", self.competition, 20), ("التوقيت", p.season, 15),
            ("سهولة التوصيل", p.delivery, 10),
        ]
