import hashlib
import re

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.validators import MaxValueValidator, MinValueValidator

from .models import Ad, Merchant, Pick, Product


def normalize_phone(raw):
    """Return 0XXXXXXXXX for an Algerian mobile number, or None."""
    digits = re.sub(r"[\s.\-()]", "", raw or "")
    digits = re.sub(r"^(\+|00)213", "0", digits)
    return digits if re.fullmatch(r"0[567][0-9]{8}", digits) else None


PHONE_ATTRS = {"type": "tel", "dir": "ltr", "autocomplete": "username", "placeholder": "0550 00 00 00"}


class SignupForm(forms.Form):
    store_name = forms.CharField(label="اسم المتجر", max_length=80)
    phone = forms.CharField(label="رقم الهاتف", widget=forms.TextInput(attrs=PHONE_ATTRS))
    password = forms.CharField(
        label="كلمة السر", help_text="8 حروف ولا أكثر، وما تكونش غير أرقام.",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "dir": "ltr"}),
    )

    def clean_phone(self):
        phone = normalize_phone(self.cleaned_data["phone"])
        if not phone:
            raise forms.ValidationError("اكتب رقم جزائري صحيح، مثلا 0550123456.")
        if User.objects.filter(username=phone).exists():
            raise forms.ValidationError("هذا الرقم عندو حساب. ادخل بيه.")
        return phone

    def clean_password(self):
        validate_password(self.cleaned_data["password"])
        return self.cleaned_data["password"]


class LoginForm(AuthenticationForm):
    MAX_FAILURES = 10
    LOCK_SECONDS = 15 * 60

    username = forms.CharField(label="رقم الهاتف", widget=forms.TextInput(attrs=PHONE_ATTRS))
    error_messages = {
        "invalid_login": "رقم الهاتف ولا كلمة السر غالطين.",
        "inactive": "هذا الحساب موقوف.",
    }

    def clean_username(self):
        raw = self.cleaned_data["username"]
        return normalize_phone(raw) or raw.strip()

    def clean(self):
        key = f"login-failures:{self.cleaned_data.get('username', '')!r}"
        if cache.get(key, 0) >= self.MAX_FAILURES:
            raise forms.ValidationError("محاولات بزاف. عاود بعد ربع ساعة.")
        try:
            result = super().clean()
        except forms.ValidationError:
            cache.add(key, 0, self.LOCK_SECONDS)
            cache.incr(key)
            raise
        cache.delete(key)
        return result


class RatesForm(forms.ModelForm):
    class Meta:
        model = Merchant
        fields = ["store_name", *Merchant.RATE_FIELDS]


class PickForm(forms.ModelForm):
    class Meta:
        model = Pick
        fields = ["sell_price", "competitor_pages", "status", "note"]
        widgets = {"note": forms.Textarea(attrs={"rows": 2})}


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        exclude = ["updated_at"]
        widgets = {
            name: forms.Textarea(attrs={"rows": 2})
            for name in ["competitors", "other_suppliers", "angle", "private_notes"]
        }


class ImportForm(forms.Form):
    file = forms.FileField(label="ملف Excel", widget=forms.FileInput(attrs={"accept": ".xlsx"}))

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.size > 5 * 1024 * 1024:
            raise forms.ValidationError("الملف كبير بزاف (الحد 5 ميغا).")
        return file


class AdForm(forms.ModelForm):
    """An ad found by hand, such as a TikTok ad seen on a phone."""

    class Meta:
        model = Ad
        fields = ["platform", "url", "page_name", "title", "text", "landing_url",
                  "started", "last_seen", "product"]
        widgets = {
            "text": forms.Textarea(attrs={"rows": 3}),
            "started": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "last_seen": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def clean(self):
        data = super().clean()
        url = data.get("url")
        if url and not self.instance.pk:
            library_id = re.search(r"facebook\.com/ads/library/.*[?&]id=(\d+)", url)
            video_id = re.search(r"tiktok\.com/.*/video/(\d+)", url)
            found = library_id or video_id
            self.instance.external_id = found[1] if found else hashlib.sha256(url.encode()).hexdigest()
            if Ad.objects.filter(
                platform=data.get("platform"), external_id=self.instance.external_id
            ).exists():
                self.add_error("url", "هذا الإعلان كاين من قبل.")
        return data


class AdPasteForm(forms.Form):
    text = forms.CharField(
        label="لصق الصفحة هنا", max_length=2_000_000, widget=forms.Textarea(attrs={"rows": 8})
    )


class AdFileForm(forms.Form):
    file = forms.FileField(
        label="ملف JSON ولا CSV", widget=forms.FileInput(attrs={"accept": ".json,.csv"})
    )

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.size > 20 * 1024 * 1024:
            raise forms.ValidationError("الملف كبير بزاف (الحد 20 ميغا).")
        return file


class CalcForm(forms.Form):
    LIMITS = [MinValueValidator(1), MaxValueValidator(1_000_000)]
    wholesale = forms.IntegerField(label="سعر الجملة للقطعة (دج)", validators=LIMITS)
    sell = forms.IntegerField(label="سعر البيع (دج)", validators=LIMITS)
    units = forms.IntegerField(
        label="عدد القطع في الطلبية", initial=1,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
    )
