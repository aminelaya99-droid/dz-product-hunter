from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path, re_path

from . import views
from .forms import LoginForm

urlpatterns = [
    path("", views.ads, name="ads"),
    path("stores/", views.stores, name="stores"),
    path("products/", views.products, name="products"),
    path("product/<int:pk>/", views.product, name="product"),
    path("calculator/", views.calculator, name="calculator"),
    path("rates/", views.rates, name="rates"),
    path("signup/", views.signup, name="signup"),
    path("waiting/", views.waiting, name="waiting"),
    path(
        "login/",
        LoginView.as_view(
            template_name="hunter/login.html", authentication_form=LoginForm,
            redirect_authenticated_user=True,
        ),
        name="login",
    ),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("panel/", views.panel_merchants, name="panel_merchants"),
    re_path(
        r"^panel/merchant/(?P<pk>\d+)/(?P<action>extend|stop|password)/$",
        views.panel_merchant_action, name="panel_merchant_action",
    ),
    path("panel/ads/", views.panel_ads, name="panel_ads"),
    path("panel/ads/paste/", views.panel_ads_paste, name="panel_ads_paste"),
    path("panel/ads/new/", views.panel_ad, name="panel_ad_new"),
    path("panel/ads/<int:pk>/", views.panel_ad, name="panel_ad"),
    path("panel/products/", views.panel_products, name="panel_products"),
    path("panel/products/new/", views.panel_product, name="panel_product_new"),
    path("panel/products/<int:pk>/", views.panel_product, name="panel_product"),
]
