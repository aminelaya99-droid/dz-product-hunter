# dz-product-hunter

منصة للتجار في الجزائر (الدفع عند الاستلام): قائمة منتجات بنقطة على 100، وربح محسوب بأرقام كل تاجر.

## واش فيها

- إعلانات فايسبوك وتيك توك اللي تخرج في الجزائر: شحال من يوم وهي خدامة، وشحال من نسخة، ومربوطة بالمنتجات بالكلمات.
- حساب لكل تاجر برقم الهاتف، وأرقامو وقراراتو ما يشوفهم حتى تاجر آخر.
- المتاجر والصفحات اللي تعلن، شحال من إعلان عندها وشحال طوّلو.
- المنتجات مرتبة حسب النقطة ولا الربح، وحاسبة ربح.
- لوحة إدارة: تفعيل الاشتراك 30 يوم، توقيفو، كلمة سر جديدة، وإدخال المنتجات بـ Excel ولا باليد.

## Run locally

```sh
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export DEBUG=1
python manage.py migrate
python manage.py createsuperuser   # username = the admin's phone, e.g. 0550123456
python manage.py runserver
```

Then sign in and load the supplier workbook from «إدارة المنتجات». Supplier workbooks are not kept in git.

Tests: `DEBUG=1 python manage.py test`

## Production settings

| Variable | Value |
|---|---|
| `SECRET_KEY` | long random string (required) |
| `ALLOWED_HOSTS` | domain names, comma separated |
| `CSRF_TRUSTED_ORIGINS` | `https://` + each domain, comma separated |
| `DATABASE_URL` | `postgres://…` (SQLite file when unset) |

Run `python manage.py migrate && python manage.py collectstatic --noinput`, then `gunicorn config.wsgi`, behind a proxy
that sets `X-Forwarded-Proto`.

## Ads data

Ads are added in «إدارة الإعلانات», by hand, from a JSON/CSV export, or by pasting a copied Meta Ad Library page (`hunter/ad_paste.py`). Accepted column names are in `hunter/ad_import.py`.
Nothing is collected automatically yet: Meta's public Ad Library API does not return commercial ads that ran only in
Algeria, and TikTok's Creative Center does not cover Algeria.

The profit formula and the score are in `hunter/scoring.py`.
