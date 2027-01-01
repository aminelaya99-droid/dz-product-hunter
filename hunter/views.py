import datetime
import secrets
from functools import wraps
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import ad_paste, scoring
from .ad_import import AdFileError, import_ads, save_ads
from .forms import AdFileForm, AdForm, AdPasteForm, CalcForm, ImportForm, PickForm, ProductForm, RatesForm, SignupForm
from .importer import WorkbookError, import_workbook
from .models import Ad, Campaign, Evaluation, Merchant, Pick, Product, Store


def merchant_required(view):
    """Signed in, with an activated subscription. Sets request.merchant."""

    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        request.merchant, _ = Merchant.objects.get_or_create(user=request.user)
        if not request.merchant.is_active:
            return redirect("waiting")
        return view(request, *args, **kwargs)

    return wrapper


def staff_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper


def signup(request):
    if request.user.is_authenticated:
        return redirect("ads")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            with transaction.atomic():
                user = User.objects.create_user(data["phone"], password=data["password"])
                Merchant.objects.create(user=user, store_name=data["store_name"])
        except IntegrityError:
            form.add_error("phone", "هذا الرقم عندو حساب. ادخل بيه.")
        else:
            login(request, user)
            return redirect("waiting")
    return render(request, "hunter/signup.html", {"form": form})


@login_required
def waiting(request):
    merchant, _ = Merchant.objects.get_or_create(user=request.user)
    if merchant.is_active:
        return redirect("ads")
    return render(request, "hunter/waiting.html", {"merchant": merchant})


RECENT_DAYS = 30


def recent_campaigns():
    since = timezone.localdate() - datetime.timedelta(days=RECENT_DAYS)
    return Campaign.group(Ad.objects.filter(last_seen__gte=since).select_related("product"))


@merchant_required
def stores(request):
    found = Store.group(recent_campaigns())
    total = len(found)
    query = request.GET.get("q", "").strip()
    if query:
        q = query.casefold()
        found = [s for s in found if q in " ".join([s.name, *s.sites]).casefold()]
    page = Paginator(found, 50).get_page(request.GET.get("page"))
    return render(request, "hunter/stores.html", {
        "page": page, "total": total, "query": query, "params": urlencode({"q": query}),
    })


@merchant_required
def ads(request):
    campaigns = recent_campaigns()
    total = len(campaigns)
    query = request.GET.get("q", "").strip()
    platform = request.GET.get("platform", "")
    signal = request.GET.get("signal", "")
    if query:
        q = query.casefold()
        campaigns = [
            c for c in campaigns
            if q in f"{c.ad.page_name} {c.ad.title} {c.ad.text}".casefold()
        ]
    store = request.GET.get("store", "")
    if store:
        campaigns = [c for c in campaigns if c.ad.page_name == store]
    if platform in Ad.Platform.values:
        campaigns = [c for c in campaigns if c.ad.platform == platform]
    if signal in Campaign.SIGNALS:
        campaigns = [c for c in campaigns if c.signal == signal]
    page = Paginator(campaigns, 50).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "hunter/ads.html", {
        "page": page, "total": total, "query": query, "platform": platform, "signal": signal,
        "store": store, "platforms": Ad.Platform.choices, "signals": Campaign.SIGNALS.items(),
        "params": params.urlencode(), "recent_days": RECENT_DAYS,
    })


@merchant_required
def products(request):
    picks = {p.product_id: p for p in Pick.objects.filter(merchant=request.merchant)}
    rates = request.merchant.rates
    items = [Evaluation(p, rates, picks.get(p.id)) for p in Product.objects.filter(published=True)]
    total = len(items)

    query = request.GET.get("q", "").strip()
    wanted = request.GET.get("verdict", "")
    status = request.GET.get("status", "")
    if query:
        items = [i for i in items if query.casefold() in i.product.name.casefold()]
    if wanted in scoring.VERDICTS:
        items = [i for i in items if i.verdict == wanted]
    if status in Pick.Status.values and status:
        items = [i for i in items if i.pick and i.pick.status == status]
    by_profit = request.GET.get("sort") == "profit"
    items.sort(key=lambda i: i.profit.net if by_profit else i.score, reverse=True)
    return render(request, "hunter/products.html", {
        "items": items, "total": total, "query": query, "verdict": wanted, "status": status,
        "sort": "profit" if by_profit else "score", "verdicts": scoring.VERDICTS.items(),
        "statuses": [c for c in Pick.Status.choices if c[0]],
    })


@merchant_required
def product(request, pk):
    item = get_object_or_404(Product, pk=pk, published=True)
    pick = Pick.objects.filter(merchant=request.merchant, product=item).first()
    form = PickForm(
        request.POST or None, instance=pick or Pick(merchant=request.merchant, product=item)
    )
    if request.method == "POST" and form.is_valid():
        Pick.objects.update_or_create(
            merchant=request.merchant, product=item, defaults=form.cleaned_data
        )
        messages.success(request, "تسجّل.")
        return redirect("product", pk=pk)
    if form.errors and pick:
        pick.refresh_from_db()
    return render(request, "hunter/product.html", {
        "item": Evaluation(item, request.merchant.rates, pick), "form": form,
        "campaigns": Campaign.group(item.ads.all()), "rates": request.merchant.rates,
    })


@merchant_required
def calculator(request):
    form = CalcForm(request.GET or None, initial={"units": 1})
    result = None
    rates = request.merchant.rates
    if form.is_valid():
        d = form.cleaned_data
        result = scoring.profit(rates, d["wholesale"], d["sell"], d["units"])
    return render(request, "hunter/calculator.html", {"form": form, "result": result, "rates": rates})


@merchant_required
def rates(request):
    form = RatesForm(request.POST or None, instance=request.merchant)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "تسجّلو الأرقام، وكل المنتجات تعاود حسابهم.")
        return redirect("rates")
    return render(request, "hunter/rates.html", {"form": form})


# --- Admin panel ---


@staff_required
def panel_merchants(request):
    merchants = Merchant.objects.select_related("user").filter(user__is_staff=False)
    merchants = sorted(merchants, key=lambda m: (m.is_active, -m.created_at.timestamp()))
    return render(request, "hunter/panel_merchants.html", {"merchants": merchants})


@staff_required
@require_POST
def panel_merchant_action(request, pk, action):
    merchant = get_object_or_404(Merchant, pk=pk, user__is_staff=False)
    who = merchant.store_name or merchant.user.username
    if action == "extend":
        merchant.extend()
        messages.success(request, f"{who}: مفعّل حتى {merchant.active_until:%d/%m/%Y}.")
    elif action == "stop":
        merchant.active_until = None
        merchant.save(update_fields=["active_until"])
        messages.success(request, f"{who}: توقف.")
    elif action == "password":
        password = secrets.token_urlsafe(8)
        merchant.user.set_password(password)
        merchant.user.save(update_fields=["password"])
        messages.success(request, f"{who}: كلمة السر الجديدة {password} . ابعثهالو دروك، ما تبانش مرة أخرى.")
    return redirect("panel_merchants")


@staff_required
def panel_ads(request):
    form = AdFileForm(request.POST or None, request.FILES or None)
    errors = []
    if request.method == "POST" and form.is_valid():
        try:
            created, updated, errors = import_ads(form.cleaned_data["file"])
        except AdFileError as e:
            form.add_error("file", str(e))
        else:
            messages.success(request, f"زدنا {created} إعلان، وبدّلنا {updated}.")
            if not errors:
                return redirect("panel_ads")
    latest = Ad.objects.select_related("product").order_by("-id")
    return render(request, "hunter/panel_ads.html", {
        "form": form, "errors": errors[:50], "error_count": len(errors),
        "ads": latest[:100], "total": latest.count(),
    })


@staff_required
def panel_ads_paste(request):
    form = AdPasteForm(request.POST or None)
    errors = []
    if request.method == "POST" and form.is_valid():
        rows, errors = ad_paste.parse(form.cleaned_data["text"])
        if rows or errors:
            created, updated, refused = save_ads(rows)
            errors += refused
            messages.success(request, f"زدنا {created} إعلان، وبدّلنا {updated}.")
            if not errors:
                return redirect("panel_ads_paste")
        else:
            form.add_error("text", "ما لقينا حتى إعلان في هذا النص. لازم تنسخ الصفحة كاملة تاع مكتبة الإعلانات.")
    return render(request, "hunter/panel_ads_paste.html", {
        "form": form, "errors": errors[:50], "error_count": len(errors),
        "products": Product.objects.all(),
    })


@staff_required
def panel_ad(request, pk=None):
    instance = get_object_or_404(Ad, pk=pk) if pk else None
    form = AdForm(
        request.POST or None, instance=instance, initial={"last_seen": timezone.localdate()}
    )
    if request.method == "POST" and form.is_valid():
        ad = form.save(commit=False)
        if ad.product is None and not pk:
            ad.product = ad.match_product()
        ad.save()
        messages.success(request, "تسجّل الإعلان.")
        return redirect("panel_ads")
    return render(request, "hunter/panel_ad.html", {"form": form, "ad": instance})


@staff_required
def panel_products(request):
    form = ImportForm(request.POST or None, request.FILES or None)
    errors = []
    if request.method == "POST" and form.is_valid():
        try:
            created, updated, errors = import_workbook(form.cleaned_data["file"])
        except WorkbookError as e:
            form.add_error("file", str(e))
        else:
            messages.success(request, f"زدنا {created} منتج، وبدّلنا {updated}.")
            if not errors:
                return redirect("panel_products")
    return render(request, "hunter/panel_products.html", {
        "products": Product.objects.all(), "form": form, "errors": errors,
    })


@staff_required
def panel_product(request, pk=None):
    instance = get_object_or_404(Product, pk=pk) if pk else None
    form = ProductForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "تسجّل المنتج.")
        return redirect("panel_products")
    return render(request, "hunter/panel_product.html", {"form": form, "product": instance})
