"""
GrowForMe Management Suite - Module 2: Partner Management
Django REST Framework views — full CRUD plus the operational actions the
Procurement and Field Monitoring modules consume.
"""

import csv

from django.db.models import Avg, Count, Prefetch, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import filters as drf_filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend

from .filters import PartnerFilter
from .models import (
    Community,
    ComplianceDocument,
    District,
    Partner,
    PartnerActivity,
    PartnerCategory,
    PartnerContract,
    PartnerService,
    PerformanceReview,
    Region,
    Service,
)
from .serializers import (
    CommunitySerializer,
    ComplianceDocumentSerializer,
    DistrictSerializer,
    PartnerActivitySerializer,
    PartnerCategorySerializer,
    PartnerContractSerializer,
    PartnerDetailSerializer,
    PartnerListSerializer,
    PartnerStatusSerializer,
    PerformanceReviewSerializer,
    RegionSerializer,
    ServiceSerializer,
)


# ---------------------------------------------------------------------------
# Master data (read-mostly)
# ---------------------------------------------------------------------------

class RegionViewSet(viewsets.ModelViewSet):
    queryset = Region.objects.all()
    serializer_class = RegionSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [drf_filters.SearchFilter, drf_filters.OrderingFilter]
    search_fields = ["name", "code"]
    pagination_class = None


class DistrictViewSet(viewsets.ModelViewSet):
    queryset = District.objects.select_related("region").all()
    serializer_class = DistrictSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [DjangoFilterBackend, drf_filters.SearchFilter]
    filterset_fields = ["region"]
    search_fields = ["name", "code", "region__name"]
    pagination_class = None


class CommunityViewSet(viewsets.ModelViewSet):
    queryset = Community.objects.select_related("district", "district__region").all()
    serializer_class = CommunitySerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [DjangoFilterBackend, drf_filters.SearchFilter]
    filterset_fields = ["district", "district__region"]
    search_fields = ["name", "district__name"]
    pagination_class = None


class PartnerCategoryViewSet(viewsets.ModelViewSet):
    serializer_class = PartnerCategorySerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    pagination_class = None

    def get_queryset(self):
        return PartnerCategory.objects.annotate(
            partner_count=Count("partners", distinct=True)
        ).order_by("sort_order", "name")


class ServiceViewSet(viewsets.ModelViewSet):
    queryset = Service.objects.select_related("category").all()
    serializer_class = ServiceSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [DjangoFilterBackend, drf_filters.SearchFilter]
    filterset_fields = ["category", "is_active"]
    search_fields = ["name"]
    pagination_class = None


# ---------------------------------------------------------------------------
# Partner CRUD
# ---------------------------------------------------------------------------

class PartnerViewSet(viewsets.ModelViewSet):
    """
    list      GET    /api/partners/
    create    POST   /api/partners/
    retrieve  GET    /api/partners/{id}/
    update    PUT    /api/partners/{id}/
    partial   PATCH  /api/partners/{id}/
    destroy   DELETE /api/partners/{id}/      (soft delete -> INACTIVE)

    Extra actions:
      GET   /api/partners/stats/
      GET   /api/partners/export/
      GET   /api/partners/{id}/activities/
      POST  /api/partners/{id}/activities/
      POST  /api/partners/{id}/reviews/
      PATCH /api/partners/{id}/set_status/
      POST  /api/partners/{id}/verify_compliance/
    """

    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [DjangoFilterBackend, drf_filters.SearchFilter, drf_filters.OrderingFilter]
    filterset_class = PartnerFilter
    search_fields = [
        "name", "trading_name", "partner_code", "phone_primary", "phone_secondary",
        "email", "primary_contact_name", "district__name", "community__name",
        "region__name", "partner_services__service__name",
    ]
    ordering_fields = ["name", "rating", "created_at", "onboarding_date", "total_engagements"]
    ordering = ["name"]

    def get_queryset(self):
        qs = (
            Partner.objects.select_related("category", "region", "district", "community")
            .prefetch_related(
                Prefetch(
                    "partner_services",
                    queryset=PartnerService.objects.select_related("service"),
                ),
                "coverage__district",
                "contacts",
            )
            .distinct()
        )
        if self.action in ("retrieve", "update", "partial_update"):
            qs = qs.prefetch_related(
                "compliance_documents", "contracts", "performance_reviews", "activities"
            )
        # Hide archived partners from the default list unless explicitly asked.
        if self.action == "list" and not self.request.query_params.get("include_inactive"):
            qs = qs.exclude(status=Partner.Status.INACTIVE)
        return qs

    def get_serializer_class(self):
        if self.action == "list":
            return PartnerListSerializer
        return PartnerDetailSerializer

    # -- DELETE: archive instead of hard delete to preserve financial history
    def destroy(self, request, *args, **kwargs):
        partner = self.get_object()
        if request.query_params.get("hard") == "true" and request.user.is_superuser:
            partner.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)

        partner.status = Partner.Status.INACTIVE
        partner.save(update_fields=["status", "updated_at"])
        PartnerActivity.objects.create(
            partner=partner,
            activity_type=PartnerActivity.ActivityType.STATUS_CHANGE,
            description="Partner archived (soft deleted).",
            performed_by=request.user if request.user.is_authenticated else None,
        )
        return Response(
            {"detail": "Partner archived.", "status": partner.status},
            status=status.HTTP_200_OK,
        )

    # -- Dashboard summary cards -------------------------------------------
    @action(detail=False, methods=["get"])
    def stats(self, request):
        qs = self.filter_queryset(self.get_queryset())
        by_category = (
            qs.values("category__code", "category__name")
            .annotate(count=Count("id", distinct=True))
            .order_by("-count")
        )
        by_region = (
            qs.exclude(region__isnull=True)
            .values("region__name")
            .annotate(count=Count("id", distinct=True))
            .order_by("-count")
        )
        return Response(
            {
                "total_partners": qs.count(),
                "active_partners": qs.filter(status=Partner.Status.ACTIVE).count(),
                "pending_verification": qs.filter(status=Partner.Status.PENDING).count(),
                "compliant_partners": qs.filter(is_compliant=True).count(),
                "average_rating": round(qs.aggregate(v=Avg("rating"))["v"] or 0, 2),
                "with_active_contract": qs.filter(
                    contracts__status=PartnerContract.Status.ACTIVE,
                    contracts__end_date__gte=timezone.localdate(),
                ).distinct().count(),
                "by_category": [
                    {"code": r["category__code"], "name": r["category__name"], "count": r["count"]}
                    for r in by_category
                ],
                "by_region": [
                    {"name": r["region__name"], "count": r["count"]} for r in by_region
                ],
            }
        )

    # -- CSV export --------------------------------------------------------
    @action(detail=False, methods=["get"])
    def export(self, request):
        qs = self.filter_queryset(self.get_queryset())
        response = HttpResponse(content_type="text/csv")
        stamp = timezone.now().strftime("%Y%m%d-%H%M")
        response["Content-Disposition"] = f'attachment; filename="partners-{stamp}.csv"'
        writer = csv.writer(response)
        writer.writerow(
            ["Partner Code", "Name", "Category", "Type", "Status", "Contact Person",
             "Phone", "Email", "Region", "District", "Community", "Rating",
             "Compliant", "Onboarded"]
        )
        for p in qs:
            writer.writerow([
                p.partner_code, p.name, p.category.name, p.get_partner_type_display(),
                p.get_status_display(), p.primary_contact_name, p.phone_primary, p.email,
                p.region.name if p.region else "", p.district.name if p.district else "",
                p.community.name if p.community else "", p.rating,
                "Yes" if p.is_compliant else "No", p.onboarding_date,
            ])
        return response

    # -- Activity history --------------------------------------------------
    @action(detail=True, methods=["get", "post"])
    def activities(self, request, pk=None):
        partner = self.get_object()
        if request.method == "GET":
            page = self.paginate_queryset(partner.activities.all())
            serializer = PartnerActivitySerializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = PartnerActivitySerializer(data={**request.data, "partner": partner.id})
        serializer.is_valid(raise_exception=True)
        serializer.save(
            partner=partner,
            performed_by=request.user if request.user.is_authenticated else None,
        )
        if serializer.data.get("activity_type") == PartnerActivity.ActivityType.ENGAGEMENT:
            Partner.objects.filter(pk=partner.pk).update(
                total_engagements=partner.total_engagements + 1
            )
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    # -- Performance reviews ----------------------------------------------
    @action(detail=True, methods=["get", "post"])
    def reviews(self, request, pk=None):
        partner = self.get_object()
        if request.method == "GET":
            serializer = PerformanceReviewSerializer(partner.performance_reviews.all(), many=True)
            return Response(serializer.data)

        serializer = PerformanceReviewSerializer(data={**request.data, "partner": partner.id})
        serializer.is_valid(raise_exception=True)
        review = serializer.save(
            partner=partner,
            created_by=request.user if request.user.is_authenticated else None,
        )
        PartnerActivity.objects.create(
            partner=partner,
            activity_type=PartnerActivity.ActivityType.REVIEW,
            description=f"Performance review recorded: {review.overall_score}/5.",
            performed_by=request.user if request.user.is_authenticated else None,
        )
        return Response(
            PerformanceReviewSerializer(review).data, status=status.HTTP_201_CREATED
        )

    # -- Status workflow ---------------------------------------------------
    @action(detail=True, methods=["patch"], url_path="set_status")
    def set_status(self, request, pk=None):
        partner = self.get_object()
        serializer = PartnerStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        previous = partner.status
        partner.status = serializer.validated_data["status"]
        partner.updated_by = request.user if request.user.is_authenticated else None
        partner.save(update_fields=["status", "updated_by", "updated_at"])

        reason = serializer.validated_data.get("reason", "")
        PartnerActivity.objects.create(
            partner=partner,
            activity_type=PartnerActivity.ActivityType.STATUS_CHANGE,
            description=f"Status changed {previous} -> {partner.status}. {reason}".strip(),
            performed_by=request.user if request.user.is_authenticated else None,
        )
        return Response(PartnerDetailSerializer(partner, context={"request": request}).data)

    # -- Compliance --------------------------------------------------------
    @action(detail=True, methods=["post"], url_path="verify_compliance")
    def verify_compliance(self, request, pk=None):
        partner = self.get_object()
        today = timezone.localdate()
        docs = partner.compliance_documents.all()
        unexpired_verified = docs.filter(is_verified=True).filter(
            Q(expiry_date__isnull=True) | Q(expiry_date__gte=today)
        )
        partner.is_compliant = docs.exists() and unexpired_verified.count() == docs.count()
        partner.save(update_fields=["is_compliant", "updated_at"])
        return Response(
            {
                "partner": partner.partner_code,
                "is_compliant": partner.is_compliant,
                "documents": docs.count(),
                "valid_documents": unexpired_verified.count(),
            }
        )


# ---------------------------------------------------------------------------
# Sub-resource viewsets (nested under /api/partners/{partner_pk}/ via router)
# ---------------------------------------------------------------------------

class PartnerContractViewSet(viewsets.ModelViewSet):
    queryset = PartnerContract.objects.select_related("partner").all()
    serializer_class = PartnerContractSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [DjangoFilterBackend, drf_filters.SearchFilter]
    filterset_fields = ["partner", "status"]
    search_fields = ["reference", "title", "partner__name"]

    def perform_create(self, serializer):
        contract = serializer.save(
            created_by=self.request.user if self.request.user.is_authenticated else None
        )
        PartnerActivity.objects.create(
            partner=contract.partner,
            activity_type=PartnerActivity.ActivityType.CONTRACT,
            description=f"Contract {contract.reference} created ({contract.get_status_display()}).",
            reference=contract.reference,
            amount=contract.contract_value,
            performed_by=self.request.user if self.request.user.is_authenticated else None,
        )


class ComplianceDocumentViewSet(viewsets.ModelViewSet):
    queryset = ComplianceDocument.objects.select_related("partner").all()
    serializer_class = ComplianceDocumentSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["partner", "doc_type", "is_verified"]

    def perform_create(self, serializer):
        doc = serializer.save(
            created_by=self.request.user if self.request.user.is_authenticated else None
        )
        PartnerActivity.objects.create(
            partner=doc.partner,
            activity_type=PartnerActivity.ActivityType.DOCUMENT,
            description=f"{doc.get_doc_type_display()} uploaded.",
            performed_by=self.request.user if self.request.user.is_authenticated else None,
        )

    def perform_update(self, serializer):
        doc = serializer.save()
        if doc.is_verified and not doc.verified_at:
            doc.verified_at = timezone.now()
            doc.save(update_fields=["verified_at"])


class PerformanceReviewViewSet(viewsets.ModelViewSet):
    queryset = PerformanceReview.objects.select_related("partner").all()
    serializer_class = PerformanceReviewSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    filter_backends = [DjangoFilterBackend, drf_filters.OrderingFilter]
    filterset_fields = ["partner", "season", "would_reengage"]
    ordering = ["-review_date"]

    def perform_create(self, serializer):
        serializer.save(
            created_by=self.request.user if self.request.user.is_authenticated else None
        )
