"""Представления заказов: оформление, список и карточка заказа, отмена покупателем.

View остаются тонкими: расчёты, списание остатков и автомат статусов живут в services.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, FormView, ListView

from cart.services import get_cart

from .forms import CheckoutForm
from .models import Order
from .services import OrderError, cancel_by_customer, place_order


class CheckoutView(LoginRequiredMixin, FormView):
    """Оформление заказа из корзины. Пустую корзину оформлять нечем."""

    form_class = CheckoutForm
    template_name = "orders/checkout.html"

    def dispatch(self, request, *args, **kwargs):
        # Проверяем корзину только у вошедших: гостя LoginRequiredMixin в super().dispatch()
        # сначала отправит на страницу входа, и self.cart ему не нужен.
        if request.user.is_authenticated:
            self.cart = get_cart(request)
            if self.cart is None or not self.cart.items.exists():
                messages.info(request, "Корзина пуста.")
                return redirect("cart:detail")
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        user = self.request.user
        return {"full_name": user.get_full_name(), "email": user.email, "phone": user.phone}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["items"] = self.cart.items.select_related("product", "variant")
        return context

    def form_valid(self, form):
        # Ключи формы совпадают с именами параметров сервиса: несогласованность
        # проявилась бы сразу как TypeError, а не как молча потерянное поле.
        try:
            order = place_order(user=self.request.user, cart=self.cart, **form.cleaned_data)
        except OrderError as error:
            # Ошибка сервиса («товара осталось 1 шт.») показывается над формой,
            # введённые данные не теряются.
            form.add_error(None, str(error))
            return self.form_invalid(form)
        messages.success(self.request, f"Заказ №{order.pk} оформлен. Письмо отправлено на почту.")
        return redirect(order)


class OrderListView(LoginRequiredMixin, ListView):
    """Личный кабинет: только заказы текущего покупателя."""

    template_name = "orders/order_list.html"
    context_object_name = "orders"
    paginate_by = 10

    def get_queryset(self):
        return Order.objects.filter(user=self.request.user)


class OrderDetailView(LoginRequiredMixin, DetailView):
    """Карточка заказа с составом и историей статусов."""

    template_name = "orders/order_detail.html"
    context_object_name = "order"

    def get_queryset(self):
        # Чужой заказ просто «не существует»: /orders/5/ чужого покупателя даёт 404,
        # а не 403 — так мы не подтверждаем даже сам факт, что заказ №5 есть.
        return Order.objects.filter(user=self.request.user).prefetch_related(
            "items", "history", "payments"
        )


@login_required
@require_POST
def order_cancel(request, pk):
    """Отмена заказа покупателем. Кнопка в шаблоне — только интерфейс, защита в сервисе."""
    order = get_object_or_404(Order, pk=pk, user=request.user)
    try:
        cancel_by_customer(order, request.user)
    except OrderError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Заказ №{order.pk} отменён.")
    return redirect(order)
