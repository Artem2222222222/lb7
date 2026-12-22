from django.urls import path

from . import views

app_name = "payments"

urlpatterns = [
    # Адрес из методички: шлюз сообщает результат именно сюда.
    path("webhook/", views.payment_webhook, name="webhook"),
    path("gateway/<int:pk>/", views.gateway, name="gateway"),
]
