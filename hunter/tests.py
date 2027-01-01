import datetime
import io
import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook

from . import scoring
from .forms import normalize_phone
from .importer import COLUMNS, SHEET
from .models import Ad, Campaign, Merchant, Pick, Product


class ScoringTests(SimpleTestCase):
    def test_costs_match_the_december_workbook(self):
        # The workbook's 60% / 70% assumptions come to about 630 DA per delivered order.
        self.assertAlmostEqual(scoring.Rates(deliver_pct=70).total, 630, delta=1)

    def test_profit_at_default_rates(self):
        result = scoring.profit(scoring.Rates(), 1150, 3900)
        self.assertAlmostEqual(result.costs, 400 + 153.85 + 107.69 + 30, places=1)
        self.assertAlmostEqual(result.net, 2058.5, delta=0.1)

    def test_max_cpa_is_the_break_even_cpa(self):
        cap = scoring.profit(scoring.Rates(), 1150, 3900).max_cpa_usd
        at_cap = scoring.profit(scoring.Rates(cpa_usd=cap), 1150, 3900)
        self.assertAlmostEqual(at_cap.net, 0, places=6)

    def test_points_and_verdicts(self):
        self.assertEqual([scoring.margin_points(m) for m in (-1, 0.3, 0.9)], [0, 15, 25])
        points = [scoring.competition_points(n) for n in range(40)]
        self.assertEqual(points, sorted(points, reverse=True))
        self.assertEqual((points[0], points[7], points[39]), (20, 10, 0))
        self.assertEqual(scoring.verdict(90, 0.19), scoring.NO)
        self.assertEqual(scoring.verdict(75, 0.2), scoring.READY)
        self.assertEqual(scoring.verdict(74, 0.5), scoring.OK)
        self.assertEqual(scoring.verdict(59, 0.5), scoring.NO)

    def test_phone_numbers(self):
        for raw in ("0550123456", "+213 550 12 34 56", "00213550123456"):
            self.assertEqual(normalize_phone(raw), "0550123456")
        for raw in ("021123456", "055012345", "abc", ""):
            self.assertIsNone(normalize_phone(raw))


def make_product(**kw):
    data = dict(name="نشافة", wholesale=1150, sell_price=3900, demand=22, competition=19,
                season=15, delivery=7, private_notes="سر الإدارة")
    return Product.objects.create(**{**data, **kw})


class AppTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user("0660000000", password="pass-admin", is_staff=True)
        self.a = self.merchant("0550000001")
        self.b = self.merchant("0550000002")

    def merchant(self, phone, days=5):
        user = User.objects.create_user(phone, password="pass-merchant")
        return Merchant.objects.create(
            user=user, store_name=phone, active_until=timezone.localdate() + timedelta(days=days)
        )

    def test_signup_waits_until_admin_activates(self):
        make_product()
        r = self.client.post(reverse("signup"), {
            "store_name": "متجر", "phone": "+213 770 00 00 00", "password": "souk-2027-dz"})
        self.assertRedirects(r, reverse("waiting"))
        for name in ("products", "calculator", "rates"):
            self.assertRedirects(self.client.get(reverse(name)), reverse("waiting"))
        m = Merchant.objects.get(user__username="0770000000")
        self.assertEqual((m.confirm_pct, m.deliver_pct), (60, 65))
        staff = self.client_class()
        staff.force_login(self.admin)
        staff.post(reverse("panel_merchant_action", args=[m.pk, "extend"]))
        self.assertContains(self.client.get(reverse("products")), "نشافة")

    def test_subscription_ends_after_its_last_day(self):
        self.a.active_until = timezone.localdate()
        self.assertTrue(self.a.is_active)
        self.a.active_until -= timedelta(days=1)
        self.assertFalse(self.a.is_active)
        self.a.extend()
        self.assertEqual(self.a.active_until, timezone.localdate() + timedelta(days=30))

    def test_merchants_cannot_open_the_panel(self):
        self.client.force_login(self.a.user)
        for url in (reverse("panel_ads"), reverse("panel_ad_new"), reverse("panel_merchants"), reverse("panel_products"), reverse("panel_product_new")):
            self.assertEqual(self.client.get(url).status_code, 403)
        url = reverse("panel_merchant_action", args=[self.a.pk, "extend"])
        self.assertEqual(self.client.post(url).status_code, 403)

    def test_each_merchant_has_their_own_rates_and_picks(self):
        p = make_product()
        self.client.force_login(self.a.user)
        data = {f: getattr(self.a, f) for f in Merchant.RATE_FIELDS}
        self.client.post(reverse("rates"), {**data, "store_name": "A", "deliver_pct": 40})
        self.client.post(reverse("product", args=[p.pk]), {
            "sell_price": 4444, "competitor_pages": 9, "status": "test", "note": "ملاحظة A"})
        self.assertContains(self.client.get(reverse("product", args=[p.pk])), "4,444")
        self.b.refresh_from_db()
        self.assertEqual(self.b.deliver_pct, 65)
        self.client.force_login(self.b.user)
        page = self.client.get(reverse("product", args=[p.pk]))
        self.assertNotContains(page, "4,444")
        self.assertNotContains(page, "ملاحظة A")
        self.assertEqual(Pick.objects.count(), 1)

    def test_private_notes_and_hidden_products_stay_hidden(self):
        p = make_product()
        hidden = make_product(name="مخبي", published=False)
        self.client.force_login(self.a.user)
        self.assertNotContains(self.client.get(reverse("product", args=[p.pk])), "سر الإدارة")
        self.assertNotContains(self.client.get(reverse("products")), "مخبي")
        self.assertEqual(self.client.get(reverse("product", args=[hidden.pk])).status_code, 404)

    def test_calculator_handles_bad_input(self):
        self.client.force_login(self.a.user)
        url = reverse("calculator")
        self.assertContains(self.client.get(url, {"wholesale": 1150, "sell": 3900, "units": 1}), "2,058")
        self.assertIsNone(self.client.get(url, {"wholesale": 1, "sell": 0, "units": 1}).context["result"])

    def test_login_locks_after_repeated_failures(self):
        url = reverse("login")
        for _ in range(10):
            self.client.post(url, {"username": "0550000001", "password": "wrong"})
        r = self.client.post(url, {"username": "0550000001", "password": "pass-merchant"})
        self.assertContains(r, "محاولات بزاف")

    def test_workbook_import_creates_updates_and_reports_bad_rows(self):
        book = Workbook()
        sheet = book.active
        sheet.title = SHEET
        header = [*COLUMNS, "سعر الجملة", "عدد القطع", "العرض المقترح"]
        sheet.append(header)
        good = {"المنتج": "قربة", "المنشور": "https://t.me/x/1", "سعر البيع المقترح": 3500,
                "الطلب/30": 16, "المنافسة/20": 17, "التوقيت/15": 15, "التوصيل/10": 8,
                "سعر الجملة": 7800, "عدد القطع": 6, "العرض المقترح": "قطعة 3,500 / زوج 5,900"}
        for row in (good, {**good, "المنتج": "خطير", "المنشور": "javascript:alert(1)"},
                    {**good, "المنتج": "بلا سعر", "سعر الجملة": "?"}):
            sheet.append([row.get(h) for h in header])
        raw = io.BytesIO()
        book.save(raw)
        self.client.force_login(self.admin)
        for _ in range(2):
            r = self.client.post(reverse("panel_products"), {"file": SimpleUploadedFile("a.xlsx", raw.getvalue())})
        self.assertEqual(len(r.context["errors"]), 2)
        p = Product.objects.get()
        self.assertEqual((p.name, p.wholesale, p.bundle_price), ("قربة", 1300, 5900))
        r = self.client.post(reverse("panel_products"), {"file": SimpleUploadedFile("a.xlsx", b"junk")})
        self.assertTrue(r.context["form"].errors)

    def upload_ads(self, name, content):
        return self.client.post(reverse("panel_ads"), {"file": SimpleUploadedFile(name, content)})

    def test_ads_import_groups_copies_and_links_products(self):
        product = make_product(keywords="نشافة حوايج، séchoir")
        today = timezone.localdate()
        start = int((timezone.now() - timedelta(days=30)).timestamp())
        rows = [
            {"adArchiveId": "1", "pageName": "Shop", "title": "نشافة حوايج", "startDate": start, "isActive": True},
            {"ad_archive_id": "2", "page_name": "Shop", "title": "نشافة  حوايج", "start_date": str(today)},
            {"id": "3", "page_name": "TT", "text": "Montre", "url": "https://www.tiktok.com/@a/video/3",
             "start_date": str(today)},
            {"id": "4", "page_name": "X", "url": "javascript:alert(1)", "start_date": str(today)},
            {"page_name": "no id"}, "junk",
        ]
        self.client.force_login(self.admin)
        raw = json.dumps(rows).encode()
        r = self.upload_ads("a.json", raw)
        self.assertEqual(r.context["error_count"], 3)
        self.upload_ads("a.json", raw)
        self.assertEqual(Ad.objects.count(), 3)
        self.assertEqual(Ad.objects.filter(product=product).count(), 2)

        self.client.force_login(self.a.user)
        campaigns = self.client.get(reverse("ads")).context["page"].object_list
        self.assertEqual([(c.copies, c.days, c.signal) for c in campaigns], [(2, 30, "strong"), (1, 0, "new")])
        stores = self.client.get(reverse("stores")).context["page"].object_list
        self.assertEqual([(s.name, s.ads, s.strong) for s in stores], [("Shop", 2, 1), ("TT", 1, 0)])
        r = self.client.get(reverse("ads"), {"store": "TT"})
        self.assertEqual(len(r.context["page"]), 1)
        r = self.client.get(reverse("ads"), {"platform": "tiktok"})
        self.assertEqual([c.ad.page_name for c in r.context["page"]], ["TT"])
        self.assertContains(self.client.get(reverse("product", args=[product.pk])), "إعلانات هذا المنتج")

    def test_stopped_ad_counts_days_until_it_stopped(self):
        self.client.force_login(self.admin)
        self.upload_ads("a.csv", "id,page_name,title,start_date,end_date,is_active\n7,P,T,2026-12-01,2026-12-11,false\n".encode())
        self.assertEqual(Campaign.group(Ad.objects.all())[0].days, 10)
        self.assertTrue(self.upload_ads("a.json", b"{").context["form"].errors)

    def test_manual_tiktok_ad_is_not_added_twice(self):
        self.client.force_login(self.admin)
        data = {"platform": "tiktok", "url": "https://www.tiktok.com/@shop/video/99?x=1", "page_name": "shop",
                "started": "2026-12-20", "last_seen": "2026-12-31"}
        self.client.post(reverse("panel_ad_new"), data)
        r = self.client.post(reverse("panel_ad_new"), {**data, "url": "https://www.tiktok.com/@shop/video/99"})
        self.assertTrue(r.context["form"].errors["url"])
        self.assertEqual(Ad.objects.get().external_id, "99")
        r = self.client.post(reverse("panel_ad", args=[Ad.objects.get().pk]), {**data, "started": "2027-01-01"})
        self.assertTrue(r.context["form"].errors["started"])

    def test_paste_from_ad_library_in_three_languages(self):
        make_product()
        text = """Filters
Active
Library ID: 1738436031128565
Started running on Dec 1, 2026
Platforms
3 ads use this creative and text
See summary details
Shop A
Sponsored
نشافة بسومة هايلة
المكتبة تاعنا 00213550123456
0:00 / 0:30
SHOP-A.COM
نشافة
Shop now
Inactive
Library ID: 1738436031128566
Dec 1, 2026 - Dec 9, 2026
Shop B
Sponsored
Montre
Actif
ID dans la bibliothèque : 1738436031128567
Début de diffusion le 15 août 2026
Boutique
Sponsorisé
Lampe
\u200fنشط
معرف المكتبة: ١٧٣٨٤٣٦٠٣١١٢٨٥٦٨
بدأ العرض في ٣ كانون الأول ٢٠٢٦
متجر
مُموَّل
ساعة
Active
Library ID: 1738436031128569
Shop without a date
Sponsored
"""
        self.client.force_login(self.admin)
        r = self.client.post(reverse("panel_ads_paste"), {"text": text})
        self.assertEqual(r.context["error_count"], 1)
        today = timezone.localdate()
        d = datetime.date
        self.assertEqual(
            list(Ad.objects.order_by("external_id").values_list("page_name", "started", "last_seen", "copies")),
            [("Shop A", d(2026, 12, 1), today, 3), ("Shop B", d(2026, 12, 1), d(2026, 12, 9), 1),
             ("Boutique", d(2026, 8, 15), today, 1), ("متجر", d(2026, 12, 3), today, 1)],
        )
        first = Ad.objects.get(page_name="Shop A")
        self.assertEqual((first.title, first.landing_url, first.product.name), ("نشافة", "https://shop-a.com", "نشافة"))
        self.client.post(reverse("panel_ads_paste"), {"text": text})
        self.assertEqual(Ad.objects.count(), 4)
        r = self.client.post(reverse("panel_ads_paste"), {"text": "hello"})
        self.assertTrue(r.context["form"].errors)
