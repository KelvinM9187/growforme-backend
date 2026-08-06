"""
GrowForMe Management Suite - Module 2: Partner Management
django-filter FilterSets powering the dashboard filter bar.
"""

import django_filters as filters

from .models import Partner, PartnerContract


class PartnerFilter(filters.FilterSet):
    category = filters.CharFilter(field_name="category__code", lookup_expr="iexact")
    category_id = filters.NumberFilter(field_name="category_id")
    region = filters.NumberFilter(field_name="region_id")
    district = filters.NumberFilter(field_name="district_id")
    community = filters.NumberFilter(field_name="community_id")
    status = filters.CharFilter(field_name="status", lookup_expr="iexact")
    partner_type = filters.CharFilter(field_name="partner_type", lookup_expr="iexact")
    service = filters.NumberFilter(field_name="partner_services__service_id", distinct=True)
    min_rating = filters.NumberFilter(field_name="rating", lookup_expr="gte")
    max_rating = filters.NumberFilter(field_name="rating", lookup_expr="lte")
    is_compliant = filters.BooleanFilter(field_name="is_compliant")
    onboarded_after = filters.DateFilter(field_name="onboarding_date", lookup_expr="gte")
    onboarded_before = filters.DateFilter(field_name="onboarding_date", lookup_expr="lte")
    max_price = filters.NumberFilter(
        field_name="partner_services__unit_price", lookup_expr="lte", distinct=True
    )
    has_contract = filters.BooleanFilter(method="filter_has_contract")

    class Meta:
        model = Partner
        fields = [
            "category", "category_id", "region", "district", "community",
            "status", "partner_type", "service", "is_compliant",
        ]

    def filter_has_contract(self, queryset, name, value):
        qs = queryset.filter(contracts__status=PartnerContract.Status.ACTIVE)
        return (qs if value else queryset.exclude(pk__in=qs.values("pk"))).distinct()
