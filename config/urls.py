"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from config.health import healthz

urlpatterns = [
    # Проверка живости: её дёргает healthcheck контейнера и балансировщик.
    path("healthz/", healthz, name="healthz"),
    path("admin/", admin.site.urls),
    path("api/", include("employees.urls")),
    path("api/catalog/", include("catalog.api")),
    # Вход по логину и паролю с выдачей пары токенов и их обновление.
    path("api/auth/token/", TokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("api/auth/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("api/", include("cart.api")),
    path("api/", include("orders.api")),
    path("accounts/", include("accounts.urls")),
    path("accounts/", include("django.contrib.auth.urls")),
    path("cart/", include("cart.urls")),
    path("orders/", include("orders.urls")),
    # Платёжный шлюз: /payments/webhook/ принимает результат оплаты, /payments/gateway/
    # отдаёт страницу-заглушку, с которой покупатель платит.
    path("payments/", include("payments.urls")),
    # Витрина — главная страница сайта, поэтому она стоит последней.
    path("", include("catalog.urls")),
]

# В разработке runserver сам раздаёт загруженные фото; в продакшене это делает nginx.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

# Адреса панели отладки подключаются только когда активны dev-настройки.
if "debug_toolbar" in settings.INSTALLED_APPS:
    from debug_toolbar.toolbar import debug_toolbar_urls

    urlpatterns += debug_toolbar_urls()
