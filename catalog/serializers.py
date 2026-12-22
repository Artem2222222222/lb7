from rest_framework import serializers

from .models import Category, Product, ProductVariant, Review


class CategorySerializer(serializers.ModelSerializer):
    parent = serializers.SlugRelatedField(slug_field="slug", read_only=True)

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "parent"]


class ProductVariantSerializer(serializers.ModelSerializer):
    """Вариант товара в API: id нужен клиенту, чтобы положить в корзину именно вариант."""

    in_stock = serializers.BooleanField(read_only=True)

    class Meta:
        model = ProductVariant
        fields = ["id", "name", "sku", "price", "stock", "in_stock", "is_active"]


class ProductSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)
    rating = serializers.SerializerMethodField()
    reviews_count = serializers.IntegerField(read_only=True)
    variants = ProductVariantSerializer(many=True, read_only=True)
    available_stock = serializers.IntegerField(read_only=True)
    has_variants = serializers.BooleanField(read_only=True)

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "slug",
            "sku",
            "category",
            "description",
            "price",
            "old_price",
            "discount_percent",
            "stock",
            "available_stock",
            "in_stock",
            "has_variants",
            "variants",
            "image",
            "rating",
            "reviews_count",
        ]

    def get_rating(self, product):
        return round(product.rating, 1) if product.rating is not None else None


class ReviewSerializer(serializers.ModelSerializer):
    author = serializers.CharField(source="author.username", read_only=True)

    class Meta:
        model = Review
        fields = ["id", "author", "rating", "text", "created_at"]
