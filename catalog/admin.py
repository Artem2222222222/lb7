from django.contrib import admin
from django.utils.html import format_html

from .models import Category, Product, ProductVariant, Review


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "parent", "slug")
    list_select_related = ("parent",)
    list_filter = ("parent",)
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}


class ProductVariantInline(admin.TabularInline):
    """Варианты редактируются прямо в карточке товара.

    Табличный inline, а не отдельная страница: варианты бессмысленны без товара,
    а менеджер заполняет их пачкой — «размер/цвет/цена/остаток».

    Права inline наследуются от товара: вариант — часть карточки товара, поэтому
    «Менеджеры магазина» (у них есть catalog.change_product) правят варианты, не получая
    новых прав в матрице лабы №6. Отдельная модель в матрице прав не появляется.
    """

    model = ProductVariant
    extra = 1
    fields = ("name", "sku", "price", "stock", "is_active", "position")
    ordering = ("position", "pk")

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm("catalog.view_product")

    def has_add_permission(self, request, obj=None):
        return request.user.has_perm("catalog.change_product")

    def has_change_permission(self, request, obj=None):
        return request.user.has_perm("catalog.change_product")

    def has_delete_permission(self, request, obj=None):
        # Вариант, попавший в заказ, защищён PROTECT: удалять его из карточки нельзя.
        return False


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "sku", "category", "price", "old_price", "stock", "is_active")
    list_editable = ("price", "stock", "is_active")
    list_filter = ("is_active", "category")
    list_select_related = ("category",)
    search_fields = ("name", "sku")
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ("image_preview", "created_at", "updated_at")
    autocomplete_fields = ("category",)
    inlines = (ProductVariantInline,)

    @admin.display(description="Превью")
    def image_preview(self, product):
        if not product.image:
            return "—"
        return format_html('<img src="{}" style="max-height:150px">', product.image.url)


@admin.register(ProductVariant)
class ProductVariantAdmin(admin.ModelAdmin):
    list_display = ("name", "product", "sku", "price", "stock", "is_active")
    list_editable = ("price", "stock", "is_active")
    list_filter = ("is_active", "product__category")
    list_select_related = ("product",)
    search_fields = ("name", "sku", "product__name")
    autocomplete_fields = ("product",)


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("product", "author", "rating", "is_published", "created_at")
    list_filter = ("is_published", "rating")
    list_select_related = ("product", "author")
    search_fields = ("product__name", "author__username", "text")
    actions = ("publish", "hide")

    @admin.action(description="Опубликовать выбранные отзывы")
    def publish(self, request, queryset):
        queryset.update(is_published=True)

    @admin.action(description="Скрыть выбранные отзывы")
    def hide(self, request, queryset):
        queryset.update(is_published=False)
