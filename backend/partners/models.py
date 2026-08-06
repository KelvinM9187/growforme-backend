"""
GrowForMe Management Suite
Module 2: Partner Management (Identify Partners to Work With)

Centralised SQL schema for every organisation / service provider that supports
agricultural projects: tractor & harvester operators, input / fertilizer / seed
suppliers, transporters, warehouses, buyers, insurers, financial institutions,
extension officers, community based agents (CBAs), field trackers, fuel
suppliers and radio stations (community mobilisation partners).

The geography tables (Region / District / Community) are shared master data and
are consumed by the Farmer Registration, Budget and Field Monitoring modules as
well, which is why they live in a `core`-style shape but are declared here for a
self-contained module deliverable. If your team already has a `core` app, move
Region/District/Community there and update the ForeignKey strings.
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator, RegexValidator
from django.db import models
from django.db.models import Avg
from django.utils import timezone
from django.utils.text import slugify


# ---------------------------------------------------------------------------
# Validators / shared helpers
# ---------------------------------------------------------------------------

GHANA_PHONE_VALIDATOR = RegexValidator(
    regex=r"^(?:\+233|0)\d{9}$",
    message="Enter a valid Ghana phone number, e.g. 0549317113 or +233549317113.",
)


class TimeStampedModel(models.Model):
    """Adds audit columns required by the proposal's Audit Logging requirement."""

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(class)s_created",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(class)s_updated",
    )

    class Meta:
        abstract = True


# ---------------------------------------------------------------------------
# Shared geography master data
# ---------------------------------------------------------------------------

class Region(models.Model):
    name = models.CharField(max_length=120, unique=True)
    code = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class District(models.Model):
    region = models.ForeignKey(Region, on_delete=models.PROTECT, related_name="districts")
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["region__name", "name"]
        unique_together = ("region", "name")

    def __str__(self):
        return f"{self.name} ({self.region.name})"


class Community(models.Model):
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="communities")
    name = models.CharField(max_length=150)
    expected_farmers = models.PositiveIntegerField(null=True, blank=True)
    actual_registered_farmers = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["district__name", "name"]
        unique_together = ("district", "name")
        verbose_name_plural = "communities"

    def __str__(self):
        return f"{self.name} - {self.district.name}"

    @property
    def registration_deviation(self):
        """Deviation ratio used on the Field Monitoring dashboards."""
        if not self.expected_farmers:
            return None
        actual = self.actual_registered_farmers or 0
        return round((self.expected_farmers - actual) / self.expected_farmers, 4)


# ---------------------------------------------------------------------------
# Partner taxonomy
# ---------------------------------------------------------------------------

class PartnerCategory(models.Model):
    """
    Categories listed in the proposal (Module 2) plus the operational partner
    types found in the GrowForMe Community Agent list workbook.
    """

    TRACTOR_OPERATOR = "TRACTOR_OPERATOR"
    HARVESTER_OPERATOR = "HARVESTER_OPERATOR"
    INPUT_SUPPLIER = "INPUT_SUPPLIER"
    FERTILIZER_SUPPLIER = "FERTILIZER_SUPPLIER"
    SEED_SUPPLIER = "SEED_SUPPLIER"
    TRANSPORT_PROVIDER = "TRANSPORT_PROVIDER"
    WAREHOUSE = "WAREHOUSE"
    BUYER = "BUYER"
    INSURANCE_PROVIDER = "INSURANCE_PROVIDER"
    FINANCIAL_INSTITUTION = "FINANCIAL_INSTITUTION"
    EXTENSION_OFFICER = "EXTENSION_OFFICER"
    COMMUNITY_AGENT = "COMMUNITY_AGENT"          # CBA - Community Based Agent
    FIELD_TRACKER = "FIELD_TRACKER"              # Tracker capturing activities
    FUEL_SUPPLIER = "FUEL_SUPPLIER"
    RADIO_STATION = "RADIO_STATION"              # Community mobilisation / comms
    AGGREGATOR = "AGGREGATOR"
    OTHER = "OTHER"

    DEFAULT_CATEGORIES = [
        (TRACTOR_OPERATOR, "Tractor Operators"),
        (HARVESTER_OPERATOR, "Harvesting Machine Operators"),
        (INPUT_SUPPLIER, "Input Suppliers"),
        (FERTILIZER_SUPPLIER, "Fertilizer Suppliers"),
        (SEED_SUPPLIER, "Seed Suppliers"),
        (TRANSPORT_PROVIDER, "Transport Providers"),
        (WAREHOUSE, "Warehouses"),
        (BUYER, "Buyers"),
        (INSURANCE_PROVIDER, "Insurance Providers"),
        (FINANCIAL_INSTITUTION, "Financial Institutions"),
        (EXTENSION_OFFICER, "Extension Officers"),
        (COMMUNITY_AGENT, "Community Based Agents (CBA)"),
        (FIELD_TRACKER, "Field Trackers"),
        (FUEL_SUPPLIER, "Fuel Suppliers"),
        (RADIO_STATION, "Radio Stations"),
        (AGGREGATOR, "Aggregators"),
        (OTHER, "Other"),
    ]

    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "partner categories"

    def __str__(self):
        return self.name

    @classmethod
    def bootstrap(cls):
        """Idempotently create the canonical category list."""
        created = []
        for index, (code, name) in enumerate(cls.DEFAULT_CATEGORIES):
            obj, was_created = cls.objects.get_or_create(
                code=code, defaults={"name": name, "sort_order": index}
            )
            if was_created:
                created.append(obj)
        return created


class Service(models.Model):
    """Catalogue of services a partner can render (shared with Procurement)."""

    UNIT_CHOICES = [
        ("ACRE", "Per Acre"),
        ("HECTARE", "Per Hectare"),
        ("BAG", "Per Bag"),
        ("TONNE", "Per Tonne"),
        ("TRIP", "Per Trip"),
        ("HOUR", "Per Hour"),
        ("DAY", "Per Day"),
        ("MINUTE", "Per Minute"),
        ("SPOT", "Per Spot / Announcement"),
        ("LITRE", "Per Litre"),
        ("UNIT", "Per Unit"),
        ("MONTH", "Per Month"),
        ("PERCENT", "Percentage"),
    ]

    name = models.CharField(max_length=150, unique=True)
    slug = models.SlugField(max_length=170, unique=True, blank=True)
    category = models.ForeignKey(
        PartnerCategory, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="services",
    )
    default_unit = models.CharField(max_length=20, choices=UNIT_CHOICES, default="UNIT")
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)[:170]
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


# ---------------------------------------------------------------------------
# Core partner record
# ---------------------------------------------------------------------------

class Partner(TimeStampedModel):
    """
    Master record for every organisation or individual service provider.
    A partner is uniquely identified system-wide by `partner_code`
    (e.g. PTN-RADIO-0007) which is auto generated on first save.
    """

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        PENDING = "PENDING", "Pending Verification"
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspended"
        BLACKLISTED = "BLACKLISTED", "Blacklisted"
        INACTIVE = "INACTIVE", "Inactive"

    class PartnerType(models.TextChoices):
        INDIVIDUAL = "INDIVIDUAL", "Individual"
        SOLE_PROPRIETOR = "SOLE_PROPRIETOR", "Sole Proprietorship"
        COMPANY = "COMPANY", "Limited Liability Company"
        COOPERATIVE = "COOPERATIVE", "Cooperative / FBO"
        NGO = "NGO", "NGO"
        GOVERNMENT = "GOVERNMENT", "Government Agency"
        MEDIA = "MEDIA", "Media House"

    class Ownership(models.TextChoices):
        MALE = "MALE", "Male Owned"
        FEMALE = "FEMALE", "Female Owned"
        YOUTH = "YOUTH", "Youth Owned"
        MIXED = "MIXED", "Mixed"
        NOT_STATED = "NOT_STATED", "Not Stated"

    # --- Identity -----------------------------------------------------------
    partner_code = models.CharField(max_length=32, unique=True, editable=False, db_index=True)
    name = models.CharField(max_length=200, db_index=True)
    trading_name = models.CharField(max_length=200, blank=True)
    category = models.ForeignKey(
        PartnerCategory, on_delete=models.PROTECT, related_name="partners"
    )
    partner_type = models.CharField(
        max_length=20, choices=PartnerType.choices, default=PartnerType.INDIVIDUAL
    )
    ownership = models.CharField(
        max_length=15, choices=Ownership.choices, default=Ownership.NOT_STATED
    )
    status = models.CharField(
        max_length=15, choices=Status.choices, default=Status.PENDING, db_index=True
    )

    # --- Contact ------------------------------------------------------------
    primary_contact_name = models.CharField(max_length=150, blank=True)
    phone_primary = models.CharField(
        max_length=20, validators=[GHANA_PHONE_VALIDATOR], db_index=True
    )
    phone_secondary = models.CharField(
        max_length=20, blank=True, validators=[GHANA_PHONE_VALIDATOR]
    )
    email = models.EmailField(blank=True)
    website = models.URLField(blank=True)

    # --- Location -----------------------------------------------------------
    region = models.ForeignKey(
        Region, on_delete=models.SET_NULL, null=True, blank=True, related_name="partners"
    )
    district = models.ForeignKey(
        District, on_delete=models.SET_NULL, null=True, blank=True, related_name="partners"
    )
    community = models.ForeignKey(
        Community, on_delete=models.SET_NULL, null=True, blank=True, related_name="partners"
    )
    physical_address = models.CharField(max_length=255, blank=True)
    gps_address = models.CharField(
        max_length=30, blank=True,
        help_text="Ghana Post GPS digital address, e.g. NT-0123-4567",
    )
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    # --- Compliance / legal -------------------------------------------------
    registration_number = models.CharField(
        max_length=60, blank=True, help_text="RGD / business registration number"
    )
    tin_number = models.CharField(max_length=40, blank=True, help_text="Tax Identification Number")
    ghana_card_number = models.CharField(max_length=30, blank=True)
    vat_registered = models.BooleanField(default=False)
    is_compliant = models.BooleanField(
        default=False, help_text="All mandatory compliance documents present and unexpired."
    )

    # --- Banking / payment (feeds the Payments module) ----------------------
    class PaymentMethod(models.TextChoices):
        BANK = "BANK", "Bank Transfer"
        MOMO = "MOMO", "Mobile Money"
        CASH = "CASH", "Cash"
        CHEQUE = "CHEQUE", "Cheque"

    preferred_payment_method = models.CharField(
        max_length=10, choices=PaymentMethod.choices, default=PaymentMethod.MOMO
    )
    bank_name = models.CharField(max_length=120, blank=True)
    bank_branch = models.CharField(max_length=120, blank=True)
    bank_account_name = models.CharField(max_length=150, blank=True)
    bank_account_number = models.CharField(max_length=40, blank=True)
    momo_network = models.CharField(max_length=40, blank=True)
    momo_number = models.CharField(max_length=20, blank=True)

    # --- Radio / media specific (Sheet2 & Sheet3 of the workbook) -----------
    broadcast_frequency = models.CharField(
        max_length=20, blank=True, help_text="FM frequency in MHz for radio partners."
    )
    broadcast_languages = models.CharField(
        max_length=255, blank=True,
        help_text="Comma separated, e.g. English, Dagbani, Lakpakpa (Kokomba)",
    )
    listenership = models.PositiveIntegerField(
        null=True, blank=True, help_text="Estimated audience reach."
    )

    # --- Commercial ---------------------------------------------------------
    onboarding_date = models.DateField(default=timezone.localdate)
    years_in_operation = models.PositiveSmallIntegerField(null=True, blank=True)
    capacity_notes = models.TextField(
        blank=True, help_text="Equipment owned, fleet size, storage tonnage, staff strength, etc."
    )
    notes = models.TextField(blank=True)

    # --- Denormalised performance (kept in sync by PerformanceReview) -------
    rating = models.DecimalField(
        max_digits=3, decimal_places=2, default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("5"))],
        help_text="Rolling average of all performance reviews (0-5).",
    )
    total_reviews = models.PositiveIntegerField(default=0)
    total_engagements = models.PositiveIntegerField(default=0)

    services = models.ManyToManyField(
        Service, through="PartnerService", related_name="partners", blank=True
    )
    coverage_districts = models.ManyToManyField(
        District, through="PartnerCoverage", related_name="covering_partners", blank=True
    )

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["category", "status"]),
            models.Index(fields=["region", "district"]),
            models.Index(fields=["-rating"]),
        ]
        constraints = [
            # The same individual can legitimately appear as both a Community
            # Based Agent and a Field Tracker, so category is part of the key.
            models.UniqueConstraint(
                fields=["name", "category", "phone_primary"],
                name="uniq_partner_name_category_phone",
            )
        ]

    def __str__(self):
        return f"{self.partner_code} - {self.name}"

    # -- code generation ----------------------------------------------------
    CODE_PREFIX_MAP = {
        PartnerCategory.TRACTOR_OPERATOR: "TRC",
        PartnerCategory.HARVESTER_OPERATOR: "HRV",
        PartnerCategory.INPUT_SUPPLIER: "INP",
        PartnerCategory.FERTILIZER_SUPPLIER: "FRT",
        PartnerCategory.SEED_SUPPLIER: "SED",
        PartnerCategory.TRANSPORT_PROVIDER: "TRN",
        PartnerCategory.WAREHOUSE: "WHS",
        PartnerCategory.BUYER: "BUY",
        PartnerCategory.INSURANCE_PROVIDER: "INS",
        PartnerCategory.FINANCIAL_INSTITUTION: "FIN",
        PartnerCategory.EXTENSION_OFFICER: "EXT",
        PartnerCategory.COMMUNITY_AGENT: "CBA",
        PartnerCategory.FIELD_TRACKER: "TRK",
        PartnerCategory.FUEL_SUPPLIER: "FUL",
        PartnerCategory.RADIO_STATION: "RAD",
        PartnerCategory.AGGREGATOR: "AGG",
        PartnerCategory.OTHER: "GEN",
    }

    def _generate_code(self):
        prefix = self.CODE_PREFIX_MAP.get(self.category.code, "GEN")
        last = (
            Partner.objects.filter(partner_code__startswith=f"PTN-{prefix}-")
            .order_by("-partner_code")
            .values_list("partner_code", flat=True)
            .first()
        )
        nxt = int(last.rsplit("-", 1)[1]) + 1 if last else 1
        return f"PTN-{prefix}-{nxt:05d}"

    def save(self, *args, **kwargs):
        if not self.partner_code:
            self.partner_code = self._generate_code()
        if self.district and not self.region_id:
            self.region = self.district.region
        if self.community and not self.district_id:
            self.district = self.community.district
            self.region = self.community.district.region
        super().save(*args, **kwargs)

    # -- derived ------------------------------------------------------------
    def recalculate_rating(self):
        agg = self.performance_reviews.aggregate(avg=Avg("overall_score"))
        self.rating = Decimal(str(round(agg["avg"] or 0, 2)))
        self.total_reviews = self.performance_reviews.count()
        self.save(update_fields=["rating", "total_reviews", "updated_at"])
        return self.rating

    @property
    def has_active_contract(self):
        today = timezone.localdate()
        return self.contracts.filter(
            status=PartnerContract.Status.ACTIVE, end_date__gte=today
        ).exists()

    @property
    def is_engageable(self):
        """Business rule used by Procurement before raising a purchase order."""
        return self.status == self.Status.ACTIVE and self.is_compliant


class PartnerContact(models.Model):
    """Additional contact persons — Module 2 'Contact Management'."""

    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="contacts")
    full_name = models.CharField(max_length=150)
    position = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=20, validators=[GHANA_PHONE_VALIDATOR])
    alternate_phone = models.CharField(
        max_length=20, blank=True, validators=[GHANA_PHONE_VALIDATOR]
    )
    email = models.EmailField(blank=True)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_primary", "full_name"]

    def __str__(self):
        return f"{self.full_name} ({self.partner.name})"


class PartnerService(models.Model):
    """
    Through model: the service a partner offers plus its pricing.
    Directly models the radio pricing columns in Sheet1 (price / days / LPM /
    announcements / jingles) and the 'AVEARAGE COST' column in Sheet2.
    """

    CURRENCY_CHOICES = [("GHS", "Ghana Cedi"), ("USD", "US Dollar")]

    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="partner_services")
    service = models.ForeignKey(Service, on_delete=models.PROTECT, related_name="service_partners")
    unit = models.CharField(max_length=20, choices=Service.UNIT_CHOICES, default="UNIT")
    unit_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default="GHS")
    minimum_quantity = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    capacity_per_season = models.CharField(
        max_length=120, blank=True, help_text="e.g. 300 acres, 40 trips, 500 MT"
    )
    price_valid_from = models.DateField(default=timezone.localdate)
    price_valid_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    remarks = models.TextField(blank=True)

    class Meta:
        ordering = ["service__name"]
        unique_together = ("partner", "service", "price_valid_from")

    def __str__(self):
        price = f"{self.currency} {self.unit_price}" if self.unit_price else "quote on request"
        return f"{self.partner.name} - {self.service.name} @ {price}"


class PartnerCoverage(models.Model):
    """Geographic Coverage — which districts / communities a partner serves."""

    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="coverage")
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="partner_coverage")
    communities = models.ManyToManyField(Community, blank=True, related_name="partner_coverage")
    is_primary_area = models.BooleanField(default=False)
    travel_cost = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Mobilisation / travel cost to reach this district (GHS).",
    )

    class Meta:
        unique_together = ("partner", "district")
        ordering = ["-is_primary_area", "district__name"]

    def __str__(self):
        return f"{self.partner.name} -> {self.district.name}"


class PartnerContract(TimeStampedModel):
    """Contract Management."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        PENDING = "PENDING", "Pending Approval"
        ACTIVE = "ACTIVE", "Active"
        EXPIRED = "EXPIRED", "Expired"
        TERMINATED = "TERMINATED", "Terminated"

    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="contracts")
    reference = models.CharField(max_length=60, unique=True)
    title = models.CharField(max_length=200)
    scope = models.TextField(blank=True)
    start_date = models.DateField()
    end_date = models.DateField()
    contract_value = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    currency = models.CharField(max_length=3, default="GHS")
    payment_terms = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    document = models.FileField(upload_to="partners/contracts/", null=True, blank=True)

    class Meta:
        ordering = ["-start_date"]

    def __str__(self):
        return f"{self.reference} - {self.partner.name}"

    @property
    def is_expired(self):
        return self.end_date < timezone.localdate()


class ComplianceDocument(TimeStampedModel):
    """Compliance Documentation."""

    class DocType(models.TextChoices):
        BUSINESS_REG = "BUSINESS_REG", "Business Registration Certificate"
        TAX_CLEARANCE = "TAX_CLEARANCE", "Tax Clearance Certificate"
        VAT_CERT = "VAT_CERT", "VAT Certificate"
        SSNIT = "SSNIT", "SSNIT Clearance"
        GHANA_CARD = "GHANA_CARD", "Ghana Card"
        OPERATING_LICENCE = "OPERATING_LICENCE", "Operating Licence"
        NCA_LICENCE = "NCA_LICENCE", "NCA Broadcast Licence"
        INSURANCE = "INSURANCE", "Insurance Certificate"
        BANK_LETTER = "BANK_LETTER", "Bank Confirmation Letter"
        OTHER = "OTHER", "Other"

    partner = models.ForeignKey(
        Partner, on_delete=models.CASCADE, related_name="compliance_documents"
    )
    doc_type = models.CharField(max_length=25, choices=DocType.choices)
    document_number = models.CharField(max_length=80, blank=True)
    file = models.FileField(upload_to="partners/compliance/", null=True, blank=True)
    issue_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    is_verified = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["doc_type"]
        unique_together = ("partner", "doc_type", "document_number")

    def __str__(self):
        return f"{self.get_doc_type_display()} - {self.partner.name}"

    @property
    def is_expired(self):
        return bool(self.expiry_date and self.expiry_date < timezone.localdate())


class PerformanceReview(TimeStampedModel):
    """Performance Rating — scored after each engagement."""

    partner = models.ForeignKey(
        Partner, on_delete=models.CASCADE, related_name="performance_reviews"
    )
    review_date = models.DateField(default=timezone.localdate)
    season = models.CharField(max_length=40, blank=True, help_text="e.g. 2026 Major Season")
    project_reference = models.CharField(max_length=80, blank=True)

    timeliness = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    quality = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    pricing = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    communication = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    compliance = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    overall_score = models.DecimalField(max_digits=3, decimal_places=2, editable=False, default=0)
    would_reengage = models.BooleanField(default=True)
    comments = models.TextField(blank=True)

    class Meta:
        ordering = ["-review_date"]

    def __str__(self):
        return f"{self.partner.name} - {self.overall_score}/5 ({self.review_date})"

    def save(self, *args, **kwargs):
        scores = [self.timeliness, self.quality, self.pricing, self.communication, self.compliance]
        self.overall_score = Decimal(str(round(sum(scores) / len(scores), 2)))
        super().save(*args, **kwargs)
        self.partner.recalculate_rating()


class PartnerActivity(models.Model):
    """
    Activity History — an immutable audit trail of every interaction with the
    partner (engagements, payments, status changes, document uploads).
    """

    class ActivityType(models.TextChoices):
        REGISTERED = "REGISTERED", "Registered"
        UPDATED = "UPDATED", "Profile Updated"
        STATUS_CHANGE = "STATUS_CHANGE", "Status Changed"
        ENGAGEMENT = "ENGAGEMENT", "Engaged on Project"
        DELIVERY = "DELIVERY", "Delivery / Service Rendered"
        PAYMENT = "PAYMENT", "Payment Made"
        REVIEW = "REVIEW", "Performance Reviewed"
        DOCUMENT = "DOCUMENT", "Document Uploaded"
        CONTRACT = "CONTRACT", "Contract Event"
        NOTE = "NOTE", "Note"

    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="activities")
    activity_type = models.CharField(max_length=20, choices=ActivityType.choices)
    description = models.TextField()
    reference = models.CharField(max_length=80, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="partner_activities",
    )

    class Meta:
        ordering = ["-occurred_at"]
        verbose_name_plural = "partner activities"

    def __str__(self):
        return f"{self.get_activity_type_display()} - {self.partner.name}"
