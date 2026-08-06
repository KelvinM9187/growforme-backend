"""GrowForMe Management Suite - Module 2: Partner Management (Django admin)."""

from django.contrib import admin

from .models import (
    Community,
    ComplianceDocument,
    District,
    Partner,
    PartnerActivity,
    PartnerCategory,
    PartnerContact,
    PartnerContract,
    PartnerCoverage,
    PartnerService,
    PerformanceReview,
    Region,
    Service,
)


class PartnerServiceInline(admin.TabularInline):
    model = PartnerService
    extra = 0
    autocomplete_fields = ["service"]


class PartnerCoverageInline(admin.TabularInline):
    model = PartnerCoverage
    extra = 0
    autocomplete_fields = ["district"]
    filter_horizontal = ["communities"]


class PartnerContactInline(admin.TabularInline):
    model = PartnerContact
    extra = 0


class ComplianceDocumentInline(admin.TabularInline):
    model = ComplianceDocument
    extra = 0
    fk_name = "partner"


@admin.register(Partner)
class PartnerAdmin(admin.ModelAdmin):
    list_display = [
        "partner_code", "name", "category", "status",
        "phone_primary", "district", "rating", "is_compliant",
    ]
    list_filter = ["category", "status", "partner_type", "is_compliant", "region"]
    search_fields = ["partner_code", "name", "trading_name", "phone_primary", "email"]
    autocomplete_fields = ["region", "district", "community"]
    readonly_fields = ["partner_code", "rating", "total_reviews", "created_at", "updated_at"]
    inlines = [
        PartnerServiceInline, PartnerCoverageInline,
        PartnerContactInline, ComplianceDocumentInline,
    ]
    list_per_page = 50


@admin.register(PartnerCategory)
class PartnerCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "code", "sort_order", "is_active"]
    search_fields = ["name", "code"]


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ["name", "category", "default_unit", "is_active"]
    list_filter = ["category", "default_unit", "is_active"]
    search_fields = ["name"]


@admin.register(Region)
class RegionAdmin(admin.ModelAdmin):
    list_display = ["name", "code"]
    search_fields = ["name", "code"]


@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ["name", "region", "code"]
    list_filter = ["region"]
    search_fields = ["name", "region__name"]


@admin.register(Community)
class CommunityAdmin(admin.ModelAdmin):
    list_display = ["name", "district", "expected_farmers", "actual_registered_farmers"]
    list_filter = ["district__region", "district"]
    search_fields = ["name", "district__name"]


@admin.register(PartnerContract)
class PartnerContractAdmin(admin.ModelAdmin):
    list_display = ["reference", "partner", "status", "start_date", "end_date", "contract_value"]
    list_filter = ["status"]
    search_fields = ["reference", "title", "partner__name"]


@admin.register(PerformanceReview)
class PerformanceReviewAdmin(admin.ModelAdmin):
    list_display = ["partner", "review_date", "overall_score", "would_reengage", "season"]
    list_filter = ["would_reengage", "season"]
    search_fields = ["partner__name"]


@admin.register(PartnerActivity)
class PartnerActivityAdmin(admin.ModelAdmin):
    list_display = ["partner", "activity_type", "occurred_at", "reference", "amount"]
    list_filter = ["activity_type"]
    search_fields = ["partner__name", "description", "reference"]
    date_hierarchy = "occurred_at"
