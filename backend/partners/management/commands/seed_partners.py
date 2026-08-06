"""
GrowForMe Management Suite - Module 2: Partner Management
Database seeder.

Reads "GrowForMe Community Agent AND  List.xlsx" and loads the partner master
data into the centralised database.

Usage
-----
    python manage.py seed_partners --file "data/GrowForMe Community Agent AND  List.xlsx"
    python manage.py seed_partners --file "<path>" --flush     # wipe first
    python manage.py seed_partners --file "<path>" --dry-run   # parse only

Workbook structure handled
--------------------------
Sheet1  Community agent register (1008 data rows, merged S/N + DISTRICT cells)
          col A  S/N                    col K  TEL. NUMBER (tracker)
          col B  DISTRICT               col L  Fuel Supplier
          col C  COMMUNITY              col M  CONTACT (fuel)
          col D  GROUPS                 col N  Radio Name
          col E  EXPECTED FARMERS       col O  Radio Contact
          col F  ACTUAL REGISTERED      col P  Audience
          col G  DEVIATION              col Q  Name (radio contact person)
          col H  NAME OF CBA            col R  Price
          col I  NUMBER (CBA phone)     col S  Days
          col J  NAME OF TRACKER        col T-V Announcement / Jingle / LPM
          col X-Z English / Dagbani / Lakpakpa (Kokomba) broadcast languages

Sheet2  Ghana Productive Safety Net Programme - district radio stations,
        communication channels and average airtime cost per district.
          col B REGION  col C DISTRICT  col D LIPW COMMUNITY
          col F DISTRICT RADIO STATIONS (multi-line, numbered)
          col G CHANNELS OF COMMUNICATION
          col H AVERAGE COST  e.g. "30 Minutes - 200gh\n 1 hr - 400gh"

Sheet3  Two blocks of radio stations (Upper East, then North East) with
        frequency, location, manager and contact.
"""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from partners.models import (
    Community,
    District,
    Partner,
    PartnerActivity,
    PartnerCategory,
    PartnerCoverage,
    PartnerService,
    Region,
    Service,
)

try:
    from openpyxl import load_workbook
except ImportError:  # pragma: no cover
    raise CommandError("openpyxl is required. Install it with: pip install openpyxl")


# ---------------------------------------------------------------------------
# Cleaning helpers
# ---------------------------------------------------------------------------

DECLINED_MARKERS = ("declined", "decline")
NOISE_VALUES = {
    "", "-", "n/a", "na", "none", "nil", "radio name", "radio contact",
    "name", "price", "days", "number", "contact", "tel. number",
    "fuel supplier", "name of cba", "name of tracker", "audience",
}
INVISIBLE = dict.fromkeys(map(ord, "‪‬‎‏ "), " ")


def clean(value):
    """Normalise any cell into a trimmed string (or '')."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).translate(INVISIBLE)
    text = re.sub(r"\s+", " ", text).strip()
    if text.lower() in NOISE_VALUES or text.startswith("#"):
        return ""
    return text


def clean_name(value):
    """Strip the '**', '***' and 'Declined' annotations used in the workbook."""
    text = clean(value)
    if not text:
        return "", False
    declined = any(m in text.lower() for m in DECLINED_MARKERS)
    text = re.sub(r"\*+", "", text)
    text = re.sub(r"(?i)declined", "", text).strip(" -*")
    return text.title() if text.isupper() or text.islower() else text, declined


def clean_phone(value):
    """
    Normalise Ghanaian phone numbers. The workbook stores them inconsistently:
    '0549317113', '542861575.0', '024 684 3669', '+233 24 256 9363'.
    Output is always the local 10-digit form: 0XXXXXXXXX.
    """
    text = clean(value)
    if not text:
        return ""
    digits = re.sub(r"\D", "", text)
    if digits.startswith("233"):
        digits = digits[3:]
    digits = digits.lstrip("0")
    if len(digits) == 9:
        return "0" + digits
    if len(digits) == 10 and digits.startswith("0"):
        return digits
    return ""


def to_int(value):
    text = clean(value)
    if not text:
        return None
    try:
        return int(float(re.sub(r"[^\d.\-]", "", text)))
    except (ValueError, TypeError):
        return None


def to_decimal(value):
    text = clean(value)
    if not text:
        return None
    match = re.search(r"[\d,]+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return Decimal(match.group(0).replace(",", ""))
    except InvalidOperation:
        return None


def parse_repeat_count(value):
    """'2 times' / '3 Times' / '5 times' -> 2 / 3 / 5"""
    text = clean(value)
    match = re.search(r"(\d+)", text)
    return int(match.group(1)) if match else None


def split_radio_names(value):
    """
    '1. Yagbon FM \n\n 2. Nkilgi FM- 103.7'  ->
        [('Yagbon FM', ''), ('Nkilgi FM', '103.7')]
    'Radio Wa (92.1) / Radio Progress (98.1)' ->
        [('Radio Wa', '92.1'), ('Radio Progress', '98.1')]
    """
    text = clean(value)
    if not text:
        return []
    parts = re.split(r"\s*(?:\d+\s*[.)]\s*|[/,;]|\band\b)\s*", text, flags=re.IGNORECASE)
    results = []
    for part in parts:
        part = part.strip(" -.–")
        if not part or len(part) < 3:
            continue
        freq = ""
        freq_match = re.search(r"(\d{2,3}\.\d)", part)
        if freq_match:
            freq = freq_match.group(1)
            part = part.replace(freq_match.group(0), "")
        part = part.replace("(", " ").replace(")", " ").strip(" -.–")
        part = re.sub(r"\s+", " ", part)
        if part:
            results.append((part.title(), freq))
    return results


def parse_cost_lines(value):
    """
    '30 Minutes - 200gh\n 1 hr - 400gh' ->
        [(Decimal('200'), 'MINUTE', 30), (Decimal('400'), 'HOUR', 60)]
    Returns a list of (amount, unit, duration_minutes).
    """
    text = clean(value)
    if not text:
        return []
    out = []
    for chunk in re.split(r"[\n,;]|(?<=gh)\s+(?=\d)", str(value or "")):
        chunk = clean(chunk)
        if not chunk:
            continue
        amount_match = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(?:gh|ghs|cedis)", chunk, re.I)
        if not amount_match:
            nums = re.findall(r"\d[\d,]*(?:\.\d+)?", chunk)
            if len(nums) < 2:
                continue
            amount = Decimal(nums[-1].replace(",", ""))
        else:
            amount = Decimal(amount_match.group(1).replace(",", ""))
        if re.search(r"\bhr|hour", chunk, re.I):
            out.append((amount, "HOUR", 60))
        elif re.search(r"min", chunk, re.I):
            duration = re.search(r"(\d+)\s*min", chunk, re.I)
            out.append((amount, "MINUTE", int(duration.group(1)) if duration else None))
        else:
            out.append((amount, "SPOT", None))
    return out


def split_channels(value):
    """'- Community Focal Person\n - Gongon Beaters' -> list of channels."""
    text = str(value or "")
    parts = [clean(p).lstrip("-– ").strip() for p in re.split(r"[\n;]", text)]
    return [p for p in parts if p and len(p) > 2]


# ---------------------------------------------------------------------------
# Service catalogue bootstrapped alongside the partners
# ---------------------------------------------------------------------------

SERVICE_CATALOGUE = [
    ("Farmer Mobilisation & Registration", PartnerCategory.COMMUNITY_AGENT, "DAY"),
    ("Community Liaison", PartnerCategory.COMMUNITY_AGENT, "MONTH"),
    ("Input Distribution (Last Mile)", PartnerCategory.COMMUNITY_AGENT, "BAG"),
    ("Field Activity Tracking", PartnerCategory.FIELD_TRACKER, "DAY"),
    ("Farm Data Capture", PartnerCategory.FIELD_TRACKER, "ACRE"),
    ("Diesel Supply", PartnerCategory.FUEL_SUPPLIER, "LITRE"),
    ("Petrol Supply", PartnerCategory.FUEL_SUPPLIER, "LITRE"),
    ("Radio Airtime", PartnerCategory.RADIO_STATION, "MINUTE"),
    ("Radio Announcement", PartnerCategory.RADIO_STATION, "SPOT"),
    ("Radio Jingle", PartnerCategory.RADIO_STATION, "SPOT"),
    ("Live Presenter Mention (LPM)", PartnerCategory.RADIO_STATION, "SPOT"),
    ("Ploughing", PartnerCategory.TRACTOR_OPERATOR, "ACRE"),
    ("Harrowing", PartnerCategory.TRACTOR_OPERATOR, "ACRE"),
    ("Threshing / Shelling", PartnerCategory.HARVESTER_OPERATOR, "BAG"),
    ("Combine Harvesting", PartnerCategory.HARVESTER_OPERATOR, "ACRE"),
    ("Certified Seed Supply", PartnerCategory.SEED_SUPPLIER, "BAG"),
    ("Fertilizer Supply", PartnerCategory.FERTILIZER_SUPPLIER, "BAG"),
    ("Agrochemical Supply", PartnerCategory.INPUT_SUPPLIER, "UNIT"),
    ("Produce Haulage", PartnerCategory.TRANSPORT_PROVIDER, "TRIP"),
    ("Tricycle Services", PartnerCategory.TRANSPORT_PROVIDER, "TRIP"),
    ("Warehousing & Storage", PartnerCategory.WAREHOUSE, "TONNE"),
    ("Produce Off-take", PartnerCategory.BUYER, "TONNE"),
    ("Crop Insurance", PartnerCategory.INSURANCE_PROVIDER, "PERCENT"),
    ("Agricultural Credit", PartnerCategory.FINANCIAL_INSTITUTION, "PERCENT"),
    ("Extension & GAP Training", PartnerCategory.EXTENSION_OFFICER, "DAY"),
]

# Districts in Sheet1 have no region column; this maps them to their region.
DISTRICT_REGION_MAP = {
    "MION": "NORTHERN REGION",
    "YENDI": "NORTHERN REGION",
    "NANUMBA SOUTH": "NORTHERN REGION",
    "NANUMBA NORTH": "NORTHERN REGION",
    "GUSHEGU": "NORTHERN REGION",
    "KARAGA": "NORTHERN REGION",
    "SAGNARIGU": "NORTHERN REGION",
    "TAMALE": "NORTHERN REGION",
    "TOLON": "NORTHERN REGION",
    "KUMBUNGU": "NORTHERN REGION",
    "SAVELUGU": "NORTHERN REGION",
    "ZABZUGU": "NORTHERN REGION",
    "TATALE": "NORTHERN REGION",
    "SABOBA": "NORTHERN REGION",
    "CHEREPONI": "NORTH EAST REGION",
    "EAST GONJA": "SAVANNAH REGION",
    "NORTH EAST GONJA": "SAVANNAH REGION",
    "WEST GONJA": "SAVANNAH REGION",
    "CENTRAL GONJA": "SAVANNAH REGION",
    "NORTH GONJA": "SAVANNAH REGION",
    "BOLE": "SAVANNAH REGION",
    "SAWLA TUNA KALBA": "SAVANNAH REGION",
    "DAFFIAMA-BUSSIE-ISSA": "UPPER WEST REGION",
    "NORTH EAST REGION": "NORTH EAST REGION",
}
DEFAULT_REGION = "NORTHERN REGION"


class Command(BaseCommand):
    help = "Seed the Partner Management module from the GrowForMe community agent workbook."

    # -- CLI ---------------------------------------------------------------
    def add_arguments(self, parser):
        parser.add_argument(
            "--file", required=True,
            help="Path to 'GrowForMe Community Agent AND  List.xlsx'.",
        )
        parser.add_argument(
            "--flush", action="store_true",
            help="Delete existing partner data before seeding.",
        )
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Parse and report without writing to the database.",
        )

    # -- entry point -------------------------------------------------------
    def handle(self, *args, **options):
        path = options["file"]
        self.dry_run = options["dry_run"]
        self.stats = {
            "regions": 0, "districts": 0, "communities": 0,
            "partners": 0, "skipped": 0, "services_linked": 0, "coverage": 0,
        }

        try:
            wb = load_workbook(path, data_only=True)
        except FileNotFoundError:
            raise CommandError(f"Workbook not found: {path}")

        with transaction.atomic():
            if options["flush"] and not self.dry_run:
                self.stdout.write(self.style.WARNING("Flushing existing partner data..."))
                PartnerActivity.objects.all().delete()
                PartnerService.objects.all().delete()
                PartnerCoverage.objects.all().delete()
                Partner.objects.all().delete()

            self._bootstrap_reference_data()

            self.categories = {c.code: c for c in PartnerCategory.objects.all()}
            self.services = {s.name: s for s in Service.objects.all()}

            if "Sheet1" in wb.sheetnames:
                self._load_sheet1(wb["Sheet1"])
            if "Sheet2" in wb.sheetnames:
                self._load_sheet2(wb["Sheet2"])
            if "Sheet3" in wb.sheetnames:
                self._load_sheet3(wb["Sheet3"])

            if self.dry_run:
                transaction.set_rollback(True)

        self._report()

    # -- reference data ----------------------------------------------------
    def _bootstrap_reference_data(self):
        PartnerCategory.bootstrap()
        categories = {c.code: c for c in PartnerCategory.objects.all()}
        for name, category_code, unit in SERVICE_CATALOGUE:
            Service.objects.get_or_create(
                name=name,
                defaults={"category": categories.get(category_code), "default_unit": unit},
            )

    # -- geography helpers -------------------------------------------------
    def _get_region(self, name):
        name = (clean(name) or DEFAULT_REGION).upper()
        if "REGION" not in name:
            name = f"{name} REGION"
        region, created = Region.objects.get_or_create(name=name.title())
        self.stats["regions"] += int(created)
        return region

    def _get_district(self, district_name, region_name=None):
        district_name = clean(district_name)
        if not district_name:
            return None
        region_name = region_name or DISTRICT_REGION_MAP.get(
            district_name.upper(), DEFAULT_REGION
        )
        region = self._get_region(region_name)
        district, created = District.objects.get_or_create(
            region=region, name=district_name.title()
        )
        self.stats["districts"] += int(created)
        return district

    def _get_community(self, community_name, district, expected=None, actual=None):
        community_name = clean(community_name)
        if not community_name or district is None:
            return None
        community, created = Community.objects.get_or_create(
            district=district,
            name=community_name.title(),
            defaults={"expected_farmers": expected, "actual_registered_farmers": actual},
        )
        if not created and (expected or actual):
            community.expected_farmers = community.expected_farmers or expected
            community.actual_registered_farmers = community.actual_registered_farmers or actual
            community.save(update_fields=["expected_farmers", "actual_registered_farmers"])
        self.stats["communities"] += int(created)
        return community

    # -- partner helpers ---------------------------------------------------
    def _upsert_partner(self, *, name, category_code, phone="", declined=False, **extra):
        name = clean(name)
        if not name or len(name) < 2:
            self.stats["skipped"] += 1
            return None

        category = self.categories.get(category_code)
        if category is None:
            self.stats["skipped"] += 1
            return None

        # Dedupe on (name, category) then fall back to phone.
        partner = Partner.objects.filter(name__iexact=name, category=category).first()
        if partner is None and phone:
            partner = Partner.objects.filter(phone_primary=phone, category=category).first()

        defaults = {
            "category": category,
            "phone_primary": phone,
            "status": Partner.Status.SUSPENDED if declined else Partner.Status.ACTIVE,
            "onboarding_date": date.today(),
            "notes": "Imported from GrowForMe Community Agent AND List workbook."
                     + (" Declined engagement at import time." if declined else ""),
        }
        defaults.update({k: v for k, v in extra.items() if v not in (None, "")})

        if partner is None:
            partner = Partner(name=name, **defaults)
            partner.save()
            self.stats["partners"] += 1
            PartnerActivity.objects.create(
                partner=partner,
                activity_type=PartnerActivity.ActivityType.REGISTERED,
                description=f"Seeded from workbook as {category.name}.",
            )
        else:
            changed = []
            for field, value in defaults.items():
                if field in ("status", "notes", "onboarding_date"):
                    continue
                if value not in (None, "") and not getattr(partner, field, None):
                    setattr(partner, field, value)
                    changed.append(field)
            if changed:
                partner.save(update_fields=changed + ["updated_at"])
        return partner

    def _link_service(self, partner, service_name, *, unit=None, price=None,
                      capacity="", remarks=""):
        service = self.services.get(service_name)
        if service is None or partner is None:
            return
        obj, created = PartnerService.objects.get_or_create(
            partner=partner,
            service=service,
            price_valid_from=date.today(),
            defaults={
                "unit": unit or service.default_unit,
                "unit_price": price,
                "capacity_per_season": capacity,
                "remarks": remarks,
            },
        )
        if created:
            self.stats["services_linked"] += 1

    def _link_coverage(self, partner, district, community=None, primary=True):
        if partner is None or district is None:
            return
        coverage, created = PartnerCoverage.objects.get_or_create(
            partner=partner, district=district, defaults={"is_primary_area": primary}
        )
        if community:
            coverage.communities.add(community)
        if created:
            self.stats["coverage"] += 1

    # -- Sheet1 ------------------------------------------------------------
    def _load_sheet1(self, ws):
        self.stdout.write("Reading Sheet1 (community agent register)...")
        current_district = None

        for row in ws.iter_rows(min_row=3, values_only=True):
            if row is None or not any(clean(c) for c in row[:22]):
                continue

            # Merged cells: DISTRICT only appears on the first row of a block.
            district_cell = clean(row[1])
            if district_cell:
                current_district = self._get_district(district_cell)
            district = current_district
            if district is None:
                continue

            community = self._get_community(
                row[2], district, expected=to_int(row[4]), actual=to_int(row[5])
            )

            # --- Community Based Agent (CBA) -----------------------------
            cba_name, cba_declined = clean_name(row[7])
            cba_phone = clean_phone(row[8])
            if cba_name:
                cba = self._upsert_partner(
                    name=cba_name,
                    category_code=PartnerCategory.COMMUNITY_AGENT,
                    phone=cba_phone,
                    declined=cba_declined,
                    partner_type=Partner.PartnerType.INDIVIDUAL,
                    primary_contact_name=cba_name,
                    region=district.region,
                    district=district,
                    community=community,
                    preferred_payment_method=Partner.PaymentMethod.MOMO,
                    momo_number=cba_phone,
                )
                self._link_service(cba, "Farmer Mobilisation & Registration")
                self._link_service(cba, "Community Liaison")
                self._link_coverage(cba, district, community)

            # --- Field Tracker -------------------------------------------
            tracker_name, tracker_declined = clean_name(row[9])
            tracker_phone = clean_phone(row[10])
            if tracker_name:
                tracker = self._upsert_partner(
                    name=tracker_name,
                    category_code=PartnerCategory.FIELD_TRACKER,
                    phone=tracker_phone,
                    declined=tracker_declined,
                    partner_type=Partner.PartnerType.INDIVIDUAL,
                    primary_contact_name=tracker_name,
                    region=district.region,
                    district=district,
                    community=community,
                    preferred_payment_method=Partner.PaymentMethod.MOMO,
                    momo_number=tracker_phone,
                )
                self._link_service(tracker, "Field Activity Tracking")
                self._link_service(tracker, "Farm Data Capture")
                self._link_coverage(tracker, district, community)

            # --- Fuel Supplier -------------------------------------------
            fuel_name, _ = clean_name(row[11])
            fuel_phone = clean_phone(row[12])
            if fuel_name:
                fuel = self._upsert_partner(
                    name=fuel_name,
                    category_code=PartnerCategory.FUEL_SUPPLIER,
                    phone=fuel_phone,
                    partner_type=Partner.PartnerType.COMPANY,
                    region=district.region,
                    district=district,
                    physical_address=district.name,
                    preferred_payment_method=Partner.PaymentMethod.BANK,
                )
                self._link_service(fuel, "Diesel Supply")
                self._link_service(fuel, "Petrol Supply")
                self._link_coverage(fuel, district)

            # --- Radio Station -------------------------------------------
            radio_name, _ = clean_name(row[13])
            radio_phone = clean_phone(row[14])
            if radio_name:
                languages = [
                    label
                    for label, col in (("English", 23), ("Dagbani", 24),
                                       ("Lakpakpa (Kokomba)", 25))
                    if len(row) > col and clean(row[col])
                ]
                radio = self._upsert_partner(
                    name=radio_name,
                    category_code=PartnerCategory.RADIO_STATION,
                    phone=radio_phone,
                    partner_type=Partner.PartnerType.MEDIA,
                    primary_contact_name=clean(row[16]),
                    region=district.region,
                    district=district,
                    listenership=to_int(row[15]),
                    broadcast_languages=", ".join(languages),
                    broadcast_frequency="",
                    preferred_payment_method=Partner.PaymentMethod.BANK,
                )
                airtime_price = to_decimal(row[17])   # R: Price
                duration = to_int(row[18])            # S: Days
                if airtime_price:
                    self._link_service(
                        radio, "Radio Airtime",
                        unit="DAY", price=airtime_price,
                        capacity=f"{duration} day campaign" if duration else "",
                        remarks="Rate quoted in the community agent workbook.",
                    )
                lpm = parse_repeat_count(row[19] if len(row) > 19 else None)
                announcements = parse_repeat_count(row[20] if len(row) > 20 else None)
                jingles = parse_repeat_count(row[21] if len(row) > 21 else None)
                if lpm:
                    self._link_service(radio, "Live Presenter Mention (LPM)",
                                       unit="SPOT", remarks=f"{lpm} times per day")
                if announcements:
                    self._link_service(radio, "Radio Announcement",
                                       unit="SPOT", remarks=f"{announcements} times per day")
                if jingles:
                    self._link_service(radio, "Radio Jingle",
                                       unit="SPOT", remarks=f"{jingles} times per day")
                self._link_coverage(radio, district)

    # -- Sheet2 ------------------------------------------------------------
    def _load_sheet2(self, ws):
        self.stdout.write("Reading Sheet2 (district radio stations & airtime costs)...")
        current_region = None
        current_district = None

        for row in ws.iter_rows(min_row=5, values_only=True):
            if row is None or not any(clean(c) for c in row[:8]):
                continue

            if clean(row[1]):
                current_region = clean(row[1])
            if clean(row[2]):
                current_district = self._get_district(clean(row[2]), current_region)
            district = current_district
            if district is None:
                continue

            community = self._get_community(row[3], district)

            stations = split_radio_names(row[5])
            costs = parse_cost_lines(row[7])
            channels = split_channels(row[6])

            for station_name, frequency in stations:
                radio = self._upsert_partner(
                    name=station_name,
                    category_code=PartnerCategory.RADIO_STATION,
                    partner_type=Partner.PartnerType.MEDIA,
                    region=district.region,
                    district=district,
                    broadcast_frequency=frequency,
                    capacity_notes=(
                        "Community channels: " + "; ".join(channels) if channels else ""
                    ),
                    preferred_payment_method=Partner.PaymentMethod.BANK,
                )
                for amount, unit, minutes in costs:
                    self._link_service(
                        radio, "Radio Airtime",
                        unit=unit, price=amount,
                        remarks=f"{minutes} minute block" if minutes else "Standard rate",
                    )
                self._link_coverage(radio, district, community)

    # -- Sheet3 ------------------------------------------------------------
    def _load_sheet3(self, ws):
        self.stdout.write("Reading Sheet3 (Upper East & North East radio stations)...")
        current_region = "UPPER EAST REGION"

        for row in ws.iter_rows(values_only=True):
            if row is None:
                continue
            first = clean(row[0])
            if not first:
                continue

            upper = first.upper()
            if "RADIO STATIONS IN UPPER EAST" in upper:
                current_region = "UPPER EAST REGION"
                continue
            if "NORTH-EAST" in upper or "NORTH EAST REGION" in upper:
                current_region = "NORTH EAST REGION"
                continue
            if upper == "RADIO STATION":          # header row
                continue

            location = clean(row[1])
            frequency = clean(row[2])
            manager = clean(row[3]) if len(row) > 3 else ""
            contact = clean_phone(row[4]) if len(row) > 4 else ""

            # Location is "TOWN, DISTRICT", "TOWN, ACRONYM" or just "TOWN".
            parts = [p.strip() for p in location.split(",") if p.strip()] if location else []
            district_name = parts[-1] if parts else ""
            district_name = re.sub(
                r"(?i)\b(municipal|district|municipality)\b", "", district_name
            ).strip()
            # Discard assembly acronyms (BMA, KNMA) and region names as districts.
            if (len(district_name) <= 4 and district_name.isupper()) or \
                    "REGION" in district_name.upper():
                district_name = parts[0] if parts else ""
            district = self._get_district(district_name or location, current_region)

            manager_clean = "" if manager.strip('" .') == "" else manager.title()

            radio = self._upsert_partner(
                name=first.title(),
                category_code=PartnerCategory.RADIO_STATION,
                phone=contact,
                partner_type=Partner.PartnerType.MEDIA,
                primary_contact_name=manager_clean,
                region=district.region if district else None,
                district=district,
                physical_address=location.title(),
                broadcast_frequency=frequency if re.match(r"^\d", frequency) else "",
                preferred_payment_method=Partner.PaymentMethod.BANK,
            )
            self._link_service(radio, "Radio Airtime")
            self._link_service(radio, "Radio Announcement")
            self._link_coverage(radio, district)

    # -- reporting ---------------------------------------------------------
    def _report(self):
        mode = "DRY RUN - nothing written" if self.dry_run else "Seed complete"
        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(f"=== {mode} ==="))
        for key, value in self.stats.items():
            self.stdout.write(f"  {key.replace('_', ' ').title():<20} {value}")
        if not self.dry_run:
            self.stdout.write("")
            self.stdout.write("Partners by category:")
            for category in PartnerCategory.objects.all():
                count = category.partners.count()
                if count:
                    self.stdout.write(f"  {category.name:<35} {count}")
