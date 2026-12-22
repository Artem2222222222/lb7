from django.urls import path
from django.views.generic import RedirectView

from .views import SignUpView

urlpatterns = [
    path("signup/", SignUpView.as_view(), name="signup"),
    # Страховка на случай, если LOGIN_REDIRECT_URL не задан: по умолчанию Django
    # отправляет после входа на /accounts/profile/, которого в проекте нет.
    path(
        "profile/",
        RedirectView.as_view(pattern_name="catalog:product_list", permanent=False),
    ),
]
