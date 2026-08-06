"""
GrowForMe Management Suite - Module 2: Partner Management
URL routing.

Mounted in the project urls.py as:

    path("api/", include("partners.urls")),

Resulting endpoints:
    /api/regions/
    /api/districts/                 ?region=<id>
    /api/communities/               ?district=<id>
    /api/partner-categories/
    /api/services/
    /api/partners/
    /api/partners/stats/
    /api/partners/export/
    /api/partners/<pk>/
    /api/partners/<pk>/activities/
    /api/partners/<pk>/reviews/
    /api/partners/<pk>/set_status/
    /api/partners/<pk>/verify_compliance/
    /api/partner-contracts/
    /api/compliance-documents/
    /api/performance-reviews/
"""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    CommunityViewSet,
    ComplianceDocumentViewSet,
    DistrictViewSet,
    PartnerCategoryViewSet,
    PartnerContractViewSet,
    PartnerViewSet,
    PerformanceReviewViewSet,
    RegionViewSet,
    ServiceViewSet,
)

app_name = "partners"

router = DefaultRouter()
router.register(r"regions", RegionViewSet, basename="region")
router.register(r"districts", DistrictViewSet, basename="district")
router.register(r"communities", CommunityViewSet, basename="community")
router.register(r"partner-categories", PartnerCategoryViewSet, basename="partner-category")
router.register(r"services", ServiceViewSet, basename="service")
router.register(r"partners", PartnerViewSet, basename="partner")
router.register(r"partner-contracts", PartnerContractViewSet, basename="partner-contract")
router.register(r"compliance-documents", ComplianceDocumentViewSet, basename="compliance-document")
router.register(r"performance-reviews", PerformanceReviewViewSet, basename="performance-review")

urlpatterns = [
    path("", include(router.urls)),
]
