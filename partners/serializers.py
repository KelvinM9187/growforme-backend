"""
GrowForMe Management Suite - Module 2: Partner Management
Django REST Framework serializers.

Two shapes are exposed for Partner:
  * PartnerListSerializer  - lean, used by the dashboard grid (fast, indexed).
  * PartnerDetailSerializer - full nested profile, used by the detail drawer
    and by the registration form (writable nested services + coverage).
"""

from django.db import transaction
from rest_framework import serializers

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


# ---------------------------------------------------------------------------
# Master data
# ---------------------------------------------------------------------------

class RegionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Region
        fields = ["id", "name", "code"]


class DistrictSerializer(serializers.ModelSerializer):
    region_name = serializers.CharField(source="region.name", read_only=True)

    class Meta:
        model = District
        fields = ["id", "name", "code", "region", "region_name"]


class CommunitySerializer(serializers.ModelSerializer):
    district_name = serializers.CharField(source="district.name", read_only=True)
    region_name = serializers.CharField(source="district.region.name", read_only=True)
    registration_deviation = serializers.FloatField(read_only=True)

    class Meta:
        model = Community
        fields = [
            "id", "name", "district", "district_name", "region_name",
            "expected_farmers", "actual_registered_farmers", "registration_deviation",
        ]


class PartnerCategorySerializer(serializers.ModelSerializer):
    partner_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = PartnerCategory
        fields = ["id", "code", "name", "description", "is_active", "sort_order", "partner_count"]


class ServiceSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = Service
        fields = [
            "id", "name", "slug", "category", "category_name",
            "default_unit", "description", "is_active",
        ]
        read_only_fields = ["slug"]


# ---------------------------------------------------------------------------
# Partner sub-resources
# ---------------------------------------------------------------------------

class PartnerContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartnerContact
        fields = [
            "id", "full_name", "position", "phone",
            "alternate_phone", "email", "is_primary",
        ]


class PartnerServiceSerializer(serializers.ModelSerializer):
    service_name = serializers.CharField(source="service.name", read_only=True)
    unit_display = serializers.CharField(source="get_unit_display", read_only=True)

    class Meta:
        model = PartnerService
        fields = [
            "id", "service", "service_name", "unit", "unit_display", "unit_price",
            "currency", "minimum_quantity", "capacity_per_season",
            "price_valid_from", "price_valid_to", "is_active", "remarks",
        ]

    def validate_unit_price(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("Unit price cannot be negative.")
        return value


class PartnerCoverageSerializer(serializers.ModelSerializer):
    district_name = serializers.CharField(source="district.name", read_only=True)
    region_name = serializers.CharField(source="district.region.name", read_only=True)
    communities = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Community.objects.all(), required=False
    )

    class Meta:
        model = PartnerCoverage
        fields = [
            "id", "district", "district_name", "region_name",
            "communities", "is_primary_area", "travel_cost",
        ]


class ComplianceDocumentSerializer(serializers.ModelSerializer):
    doc_type_display = serializers.CharField(source="get_doc_type_display", read_only=True)
    is_expired = serializers.BooleanField(read_only=True)

    class Meta:
        model = ComplianceDocument
        fields = [
            "id", "doc_type", "doc_type_display", "document_number", "file",
            "issue_date", "expiry_date", "is_verified", "verified_at", "is_expired",
        ]
        read_only_fields = ["verified_at"]


class PartnerContractSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    is_expired = serializers.BooleanField(read_only=True)

    class Meta:
        model = PartnerContract
        fields = [
            "id", "partner", "reference", "title", "scope", "start_date", "end_date",
            "contract_value", "currency", "payment_terms", "status", "status_display",
            "document", "is_expired", "created_at",
        ]
        read_only_fields = ["created_at"]

    def validate(self, attrs):
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start and end and end < start:
            raise serializers.ValidationError({"end_date": "End date must be after the start date."})
        return attrs


class PerformanceReviewSerializer(serializers.ModelSerializer):
    reviewer_name = serializers.CharField(source="created_by.get_full_name", read_only=True)

    class Meta:
        model = PerformanceReview
        fields = [
            "id", "partner", "review_date", "season", "project_reference",
            "timeliness", "quality", "pricing", "communication", "compliance",
            "overall_score", "would_reengage", "comments", "reviewer_name", "created_at",
        ]
        read_only_fields = ["overall_score", "created_at"]


class PartnerActivitySerializer(serializers.ModelSerializer):
    activity_type_display = serializers.CharField(
        source="get_activity_type_display", read_only=True
    )
    performed_by_name = serializers.CharField(
        source="performed_by.get_full_name", read_only=True, default=""
    )

    class Meta:
        model = PartnerActivity
        fields = [
            "id", "partner", "activity_type", "activity_type_display", "description",
            "reference", "amount", "occurred_at", "performed_by_name",
        ]


# ---------------------------------------------------------------------------
# Partner
# ---------------------------------------------------------------------------

class PartnerListSerializer(serializers.ModelSerializer):
    """Lean payload for the dashboard table / card grid."""

    category_name = serializers.CharField(source="category.name", read_only=True)
    category_code = serializers.CharField(source="category.code", read_only=True)
    region_name = serializers.CharField(source="region.name", read_only=True, default="")
    district_name = serializers.CharField(source="district.name", read_only=True, default="")
    community_name = serializers.CharField(source="community.name", read_only=True, default="")
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    service_names = serializers.SerializerMethodField()
    has_active_contract = serializers.BooleanField(read_only=True)

    class Meta:
        model = Partner
        fields = [
            "id", "partner_code", "name", "trading_name",
            "category", "category_name", "category_code",
            "partner_type", "status", "status_display",
            "primary_contact_name", "phone_primary", "email",
            "region", "region_name", "district", "district_name",
            "community", "community_name",
            "rating", "total_reviews", "total_engagements",
            "is_compliant", "has_active_contract", "service_names",
            "onboarding_date", "created_at",
        ]

    def get_service_names(self, obj):
        return [ps.service.name for ps in obj.partner_services.all() if ps.is_active]


class PartnerDetailSerializer(serializers.ModelSerializer):
    """
    Full profile. Writable nested `partner_services`, `coverage` and `contacts`
    so the React registration form can post everything in one request.
    """

    category_name = serializers.CharField(source="category.name", read_only=True)
    category_code = serializers.CharField(source="category.code", read_only=True)
    region_name = serializers.CharField(source="region.name", read_only=True, default="")
    district_name = serializers.CharField(source="district.name", read_only=True, default="")
    community_name = serializers.CharField(source="community.name", read_only=True, default="")
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    partner_type_display = serializers.CharField(source="get_partner_type_display", read_only=True)

    partner_services = PartnerServiceSerializer(many=True, required=False)
    coverage = PartnerCoverageSerializer(many=True, required=False)
    contacts = PartnerContactSerializer(many=True, required=False)

    compliance_documents = ComplianceDocumentSerializer(many=True, read_only=True)
    contracts = PartnerContractSerializer(many=True, read_only=True)
    performance_reviews = PerformanceReviewSerializer(many=True, read_only=True)
    recent_activities = serializers.SerializerMethodField()

    has_active_contract = serializers.BooleanField(read_only=True)
    is_engageable = serializers.BooleanField(read_only=True)

    class Meta:
        model = Partner
        fields = [
            # identity
            "id", "partner_code", "name", "trading_name",
            "category", "category_name", "category_code",
            "partner_type", "partner_type_display", "ownership",
            "status", "status_display",
            # contact
            "primary_contact_name", "phone_primary", "phone_secondary", "email", "website",
            # location
            "region", "region_name", "district", "district_name",
            "community", "community_name",
            "physical_address", "gps_address", "latitude", "longitude",
            # compliance
            "registration_number", "tin_number", "ghana_card_number",
            "vat_registered", "is_compliant",
            # payment
            "preferred_payment_method", "bank_name", "bank_branch",
            "bank_account_name", "bank_account_number", "momo_network", "momo_number",
            # media
            "broadcast_frequency", "broadcast_languages", "listenership",
            # commercial
            "onboarding_date", "years_in_operation", "capacity_notes", "notes",
            # performance
            "rating", "total_reviews", "total_engagements",
            "has_active_contract", "is_engageable",
            # nested
            "partner_services", "coverage", "contacts",
            "compliance_documents", "contracts", "performance_reviews", "recent_activities",
            # audit
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "partner_code", "rating", "total_reviews", "total_engagements",
            "created_at", "updated_at",
        ]

    def get_recent_activities(self, obj):
        qs = obj.activities.all()[:20]
        return PartnerActivitySerializer(qs, many=True).data

    # -- validation ---------------------------------------------------------
    def validate_phone_primary(self, value):
        value = (value or "").replace(" ", "")
        qs = Partner.objects.filter(phone_primary=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(
                "A partner with this phone number is already registered."
            )
        return value

    def validate(self, attrs):
        district = attrs.get("district", getattr(self.instance, "district", None))
        region = attrs.get("region", getattr(self.instance, "region", None))
        community = attrs.get("community", getattr(self.instance, "community", None))

        if district and region and district.region_id != region.id:
            raise serializers.ValidationError(
                {"district": "Selected district does not belong to the selected region."}
            )
        if community and district and community.district_id != district.id:
            raise serializers.ValidationError(
                {"community": "Selected community does not belong to the selected district."}
            )

        category = attrs.get("category", getattr(self.instance, "category", None))
        if category and category.code == PartnerCategory.RADIO_STATION:
            freq = attrs.get(
                "broadcast_frequency", getattr(self.instance, "broadcast_frequency", "")
            )
            if not freq:
                raise serializers.ValidationError(
                    {"broadcast_frequency": "Frequency is required for radio station partners."}
                )

        method = attrs.get(
            "preferred_payment_method", getattr(self.instance, "preferred_payment_method", None)
        )
        if method == Partner.PaymentMethod.BANK:
            acct = attrs.get(
                "bank_account_number", getattr(self.instance, "bank_account_number", "")
            )
            if not acct:
                raise serializers.ValidationError(
                    {"bank_account_number": "Account number is required for bank transfers."}
                )
        if method == Partner.PaymentMethod.MOMO:
            momo = attrs.get("momo_number", getattr(self.instance, "momo_number", ""))
            phone = attrs.get("phone_primary", getattr(self.instance, "phone_primary", ""))
            if not momo and not phone:
                raise serializers.ValidationError(
                    {"momo_number": "Mobile money number is required."}
                )
        return attrs

    # -- writable nested ----------------------------------------------------
    @transaction.atomic
    def create(self, validated_data):
        services_data = validated_data.pop("partner_services", [])
        coverage_data = validated_data.pop("coverage", [])
        contacts_data = validated_data.pop("contacts", [])

        request = self.context.get("request")
        if request and request.user.is_authenticated:
            validated_data["created_by"] = request.user
            validated_data["updated_by"] = request.user

        partner = Partner.objects.create(**validated_data)
        self._sync_children(partner, services_data, coverage_data, contacts_data)

        PartnerActivity.objects.create(
            partner=partner,
            activity_type=PartnerActivity.ActivityType.REGISTERED,
            description=f"{partner.name} onboarded as {partner.category.name}.",
            performed_by=request.user if request and request.user.is_authenticated else None,
        )
        return partner

    @transaction.atomic
    def update(self, instance, validated_data):
        services_data = validated_data.pop("partner_services", None)
        coverage_data = validated_data.pop("coverage", None)
        contacts_data = validated_data.pop("contacts", None)

        request = self.context.get("request")
        previous_status = instance.status

        if request and request.user.is_authenticated:
            validated_data["updated_by"] = request.user

        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()

        self._sync_children(instance, services_data, coverage_data, contacts_data, replace=True)

        if "status" in validated_data and validated_data["status"] != previous_status:
            PartnerActivity.objects.create(
                partner=instance,
                activity_type=PartnerActivity.ActivityType.STATUS_CHANGE,
                description=f"Status changed from {previous_status} to {instance.status}.",
                performed_by=request.user if request and request.user.is_authenticated else None,
            )
        else:
            PartnerActivity.objects.create(
                partner=instance,
                activity_type=PartnerActivity.ActivityType.UPDATED,
                description="Partner profile updated.",
                performed_by=request.user if request and request.user.is_authenticated else None,
            )
        return instance

    @staticmethod
    def _sync_children(partner, services_data, coverage_data, contacts_data, replace=False):
        if services_data is not None:
            if replace:
                partner.partner_services.all().delete()
            for row in services_data:
                PartnerService.objects.create(partner=partner, **row)

        if coverage_data is not None:
            if replace:
                partner.coverage.all().delete()
            for row in coverage_data:
                communities = row.pop("communities", [])
                cov = PartnerCoverage.objects.create(partner=partner, **row)
                if communities:
                    cov.communities.set(communities)

        if contacts_data is not None:
            if replace:
                partner.contacts.all().delete()
            for row in contacts_data:
                PartnerContact.objects.create(partner=partner, **row)


class PartnerStatusSerializer(serializers.Serializer):
    """Payload for the PATCH /partners/{id}/set-status/ action."""

    status = serializers.ChoiceField(choices=Partner.Status.choices)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500)
