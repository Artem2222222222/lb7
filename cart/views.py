from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from catalog.models import Product

from .services import add_to_cart, get_cart, set_quantity


def cart_detail(request):
    """Страница корзины: работает и для гостя, и для вошедшего покупателя."""
    cart = get_cart(request)
    items = cart.items.select_related("product") if cart else []
    total = sum((item.total for item in items), start=0)
    return render(request, "cart/cart_detail.html", {"items": items, "total": total})


def _quantity(request):
    """Количество из формы: отрицательное значение означает «удалить», мусор — «одна штука»."""
    try:
        return max(int(request.POST.get("quantity", 1)), 0)
    except (TypeError, ValueError):
        return 1


def _redirect_back(request):
    """Возвращает покупателя туда, откуда он пришёл; чужие домены отбрасываются."""
    next_url = request.POST.get("next")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts=None):
        return redirect(next_url)
    return redirect("cart:detail")


@require_POST
def cart_add(request, product_id):
    product = get_object_or_404(Product, pk=product_id)
    try:
        added = add_to_cart(get_cart(request, create=True), product, _quantity(request))
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        if added:
            messages.success(request, f"«{product.name}» в корзине: {added} шт.")
        else:
            messages.error(request, f"«{product.name}» нет в наличии.")
    return _redirect_back(request)


@require_POST
def cart_update(request, product_id):
    product = get_object_or_404(Product, pk=product_id)
    cart = get_cart(request)
    if cart:
        try:
            set_quantity(cart, product, _quantity(request))
        except ValidationError as error:
            messages.error(request, error.messages[0])
    return redirect("cart:detail")
