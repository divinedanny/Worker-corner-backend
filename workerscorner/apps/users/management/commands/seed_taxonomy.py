"""
Management command to seed the 22-industry taxonomy tree.

Usage:
    python manage.py seed_taxonomy
    python manage.py seed_taxonomy --dry-run
    python manage.py seed_taxonomy --classification TERTIARY

Seeds the complete 22-industry taxonomy with classification tiers.
Each entry is a unique (classification, industry_type, profession_skill) tuple.
Safe to run multiple times (idempotent via get_or_create).
"""

import logging

from django.core.management.base import BaseCommand, CommandError

from apps.taxonomy.models import Classification, Taxonomy

logger = logging.getLogger(__name__)

# ── 22-Industry Taxonomy Data ──────────────────────────────────────────
TAXONOMY_DATA = {
    'Home Services': [
        'Emergency Plumbing', 'Pipe Installation', 'Drain Cleaning',
        'Water Heater Repair', 'Sewer Line Services', 'Leak Detection',
        'Bathroom Plumbing', 'Kitchen Plumbing', 'Residential Wiring',
        'Panel Upgrades', 'Lighting Installation', 'Emergency Electrical',
        'EV Charger Installation', 'Generator Installation', 'AC Installation',
        'AC Repair', 'Heating Installation', 'Furnace Repair',
        'Duct Cleaning', 'Thermostat Installation', 'HVAC Maintenance',
        'Custom Cabinets', 'Deck Building', 'Door Installation',
        'Trim Work', 'Furniture Building', 'Wood Flooring', 'Framing',
        'Interior Painting', 'Exterior Painting', 'Commercial Painting',
        'Cabinet Painting', 'Deck Staining', 'Roof Repair',
        'Roof Replacement', 'Gutter Installation', 'Shingle Installation',
        'Skylight Installation', 'Lawn Maintenance', 'Garden Design',
        'Tree Services', 'Irrigation Systems', 'Hardscaping',
        'House Cleaning', 'Deep Cleaning', 'Move-in/Move-out Cleaning',
        'Carpet Cleaning', 'Window Cleaning', 'Office Cleaning',
    ],
    'Automotive': [
        'Engine Repair', 'Brake Services', 'Transmission Repair',
        'Oil Change', 'Tire Services', 'Electrical Diagnostics',
        'Auto AC Repair', 'Collision Repair', 'Dent Removal',
        'Paintless Dent Repair', 'Frame Straightening', 'Bumper Repair',
        'Auto Painting', 'Interior Detailing', 'Exterior Detailing',
        'Ceramic Coating', 'Paint Correction', 'Mobile Oil Change',
        'On-Site Diagnostics', 'Battery Replacement', 'Starter Replacement',
    ],
    'Healthcare': [
        'Senior Care', 'Post-Surgery Care', 'Physical Therapy',
        'Occupational Therapy', 'Medication Management', 'Companionship Care',
        'Respite Care', 'Hospice Care', 'Non-Emergency Transport',
        'Wheelchair Transport', 'Stretcher Transport', 'Dialysis Transport',
        'Wheelchair Repair', 'Hospital Bed Assembly', 'Lift Chair Repair',
        'Oxygen Equipment Service', 'Prosthetic Fitting', 'Orthotic Services',
    ],
    'Technology': [
        'On-Site IT Support', 'Network Setup', 'Virus Removal',
        'Data Recovery', 'Hardware Installation', 'Cloud Migration',
        'Server Maintenance', 'Cybersecurity Audit', 'Smart Lock Installation',
        'Security Camera Setup', 'Smart Thermostat Install', 'Home Automation Setup',
        'Video Doorbell Install', 'Smart Lighting Setup', 'Phone Screen Repair',
        'Tablet Repair', 'Laptop Repair', 'Desktop Repair',
        'Gaming Console Repair', 'Battery Replacement',
    ],
    'Events & Entertainment': [
        'Wedding Planning', 'Corporate Events', 'Birthday Parties',
        'Fundraisers', 'Wedding Photography', 'Portrait Photography',
        'Event Photography', 'Real Estate Photography', 'Aerial Photography',
        'Wedding Catering', 'Corporate Catering', 'Private Chef Services',
        'BBQ Catering', 'DJ Services', 'Live Band', 'Magician',
        'Face Painting', 'Balloon Artist',
    ],
    'Fitness & Wellness': [
        'In-Home Training', 'Outdoor Training', 'Strength Training',
        'Weight Loss Programs', 'Sports Conditioning', 'Private Yoga Sessions',
        'Group Yoga Classes', 'Prenatal Yoga', 'Pilates Sessions',
        'Meditation Coaching', 'Swedish Massage', 'Deep Tissue Massage',
        'Sports Massage', 'Hot Stone Massage', 'Meal Planning',
        'Dietary Consulting', 'Weight Management', 'Sports Nutrition',
    ],
    'Pet Services': [
        'Dog Walking', 'Pet Sitting', 'Overnight Pet Care',
        'Pet Boarding', 'Pet Transportation', 'Dog Grooming',
        'Cat Grooming', 'Nail Trimming', 'Mobile Grooming',
        'Puppy Training', 'Obedience Training', 'Behavior Modification',
        'Service Dog Training', 'Potty Training',
    ],
    'Security Services': [
        'Security System Installation', 'Security Camera Install',
        'Smart Lock Install', 'Alarm System Monitoring', 'Security Assessment',
        'Safe Installation', 'Executive Protection', 'Event Security',
        'Personal Bodyguard', 'Security Driver', 'Home Network Security',
        'Penetration Testing', 'Security Awareness Training', 'VPN Setup',
    ],
    'Education & Tutoring': [
        'Math Tutoring', 'Science Tutoring', 'English Tutoring',
        'Test Prep (SAT/ACT)', 'Foreign Languages', 'Writing Coaching',
        'Reading Support', 'Piano Lessons', 'Guitar Lessons',
        'Voice Lessons', 'Resume Writing', 'Interview Coaching',
        'Career Counseling', 'Public Speaking Training', 'Painting Classes',
        'Pottery Classes', 'Drawing Lessons', 'Sewing Lessons',
    ],
    'Legal & Financial': [
        'Contract Review', 'Estate Planning', 'Notary Services',
        'Document Preparation', 'Tax Preparation', 'Bookkeeping',
        'Financial Planning', 'Debt Counseling', 'Business Accounting',
        'Small Claims Assistance', 'Intellectual Property Consultation',
        'Real Estate Law Consultation',
    ],
    'Transportation': [
        'Airport Transfers', 'Point-to-Point Rides', 'Hourly Chauffeur',
        'Corporate Transportation', 'Local Courier', 'Furniture Delivery',
        'Same-Day Delivery', 'White Glove Delivery', 'Local Moving',
        'Long Distance Moving', 'Packing Services', 'Office Moving',
        'Junk Removal', 'Piano Moving', 'RV Transport',
        'Boat Transport', 'Heavy Equipment Hauling', 'Towing Services',
    ],
    'Construction & Renovation': [
        'Home Renovation', 'Kitchen Remodeling', 'Bathroom Remodeling',
        'Basement Finishing', 'Room Additions', 'Garage Conversion',
        'Masonry', 'Tile Installation', 'Flooring Installation',
        'Window Installation', 'Insulation', 'Drywall Installation',
        'Deck Construction', 'Fence Installation', 'Patio Construction',
        'Pool Installation', 'Retaining Walls', 'Concrete Work',
    ],
    'Beauty & Personal Care': [
        'Haircut & Styling', 'Hair Coloring', 'Hair Extensions',
        'Keratin Treatment', 'Braiding', 'Barber Services',
        'Manicure', 'Pedicure', 'Gel Nails', 'Nail Art',
        'Facials', 'Chemical Peels', 'Microdermabrasion',
        'Lash Extensions', 'Makeup Application',
    ],
    'Childcare': [
        'Date Night Sitting', 'After School Care', 'Emergency Babysitting',
        'Special Needs Care', 'Infant Care', 'Toddler Care',
        'Full-Time Nanny', 'Part-Time Nanny', 'Newborn Care Specialist',
        'Early Childhood Education', 'Speech Therapy', 'Behavioral Therapy',
        'Art Classes for Kids', 'Music for Kids', 'Swim Lessons',
    ],
    'Real Estate Services': [
        'Home Staging', 'Property Photography', 'Open House Hosting',
        'Property Management', 'Mobile Notary', 'Document Delivery',
        'Signing Agent', 'Closing Coordination', 'Home Inspection Support',
        'Key Handover Services', 'Move-In Coordination',
    ],
    'Wedding Services': [
        'Engagement Photography', 'Bridal Hair & Makeup',
        'Rehearsal Dinner Planning', 'Day-of Coordination',
        'Ceremony Officiant', 'Wedding Videography', 'Florist',
        'Photo Editing & Album Design', 'Thank You Card Assembly',
        'Honeymoon Planning',
    ],
    'Senior Services': [
        'Companionship', 'Meal Preparation', 'Medication Reminders',
        'Light Housekeeping', 'Personal Care Assistance', 'Mobility Assistance',
        'Errand Services', 'Physical Therapy', 'Occupational Therapy',
        'Nursing Services', 'Doctor Appointment Transport',
        'Grab Bar Installation', 'Ramp Installation', 'Walk-in Tub Conversion',
    ],
    'Emergency Services': [
        'Emergency Locksmith', 'Emergency Plumbing', 'Emergency Electrical',
        'Emergency HVAC', 'Emergency Towing', 'Roadside Assistance',
        'Emergency Board-Up', 'Water Damage Restoration', 'Flood Cleanup',
        'Fire Damage Restoration', 'Mold Remediation', 'Temporary Repairs',
    ],
    'Office & Business': [
        'Office Cleaning', 'IT Support', 'Printer Repair',
        'Furniture Assembly', 'Office Moving', 'Document Shredding',
        'Virtual Assistant', 'Bookkeeping', 'Business Consulting',
        'Marketing Services', 'Graphic Design', 'Website Development',
        'Social Media Management', 'Mail Handling',
    ],
    'Agriculture & Gardening': [
        'Garden Design', 'Planting & Transplanting', 'Pruning & Trimming',
        'Pest Management', 'Organic Gardening', 'Garden Maintenance',
        'Soil Testing', 'Irrigation Installation', 'Livestock Care',
        'Farm Equipment Repair', 'Greenhouse Setup', 'Harvesting Services',
    ],
    'Marine Services': [
        'Boat Cleaning', 'Boat Repair', 'Engine Maintenance',
        'Bottom Painting', 'Boat Detailing', 'Winterization',
        'Fishing Charter', 'Scuba Diving Guide', 'Sailing Lessons',
        'Kayak/Canoe Rental', 'Jet Ski Rental', 'Marine Tour Guide',
    ],
    'Aviation Services': [
        'Aircraft Detailing', 'Aircraft Maintenance Support',
        'Hangar Cleaning', 'Aerial Photography', 'Drone Real Estate Tours',
        'Agricultural Surveying', 'Construction Monitoring',
        'Drone Inspection', 'Mapping & Surveying', 'Event Coverage',
    ],
}

ALL_CLASSIFICATIONS = [
    Classification.TERTIARY,
    Classification.SECONDARY,
    Classification.PRIMARY,
]


class Command(BaseCommand):
    help = 'Seed the 22-industry taxonomy tree across all classification tiers'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show what would be created without making changes',
        )
        parser.add_argument(
            '--classification',
            type=str,
            choices=['TERTIARY', 'SECONDARY', 'PRIMARY'],
            help='Seed only a specific classification tier',
        )
        parser.add_argument(
            '--industry',
            type=str,
            help='Seed only a specific industry',
        )

    def handle(self, *args, **options):
        dry_run = options.get('dry_run', False)
        target_classification = options.get('classification')
        target_industry = options.get('industry')

        if dry_run:
            self.stdout.write(self.style.WARNING('DRY RUN - No changes will be made'))

        classifications = ALL_CLASSIFICATIONS
        if target_classification:
            classifications = [target_classification]

        industries = list(TAXONOMY_DATA.keys())
        if target_industry:
            if target_industry not in TAXONOMY_DATA:
                available = ', '.join(sorted(TAXONOMY_DATA.keys()))
                raise CommandError(
                    f'Industry "{target_industry}" not found. '
                    f'Available: {available}'
                )
            industries = [target_industry]

        created_count = 0
        skipped_count = 0

        self.stdout.write(
            f'Seeding {len(industries)} industries '
            f'across {len(classifications)} classification tiers...\n'
        )

        for classification in classifications:
            self.stdout.write(
                self.style.MIGRATE_HEADING(f'Classification: {classification}')
            )

            for industry in industries:
                professions = TAXONOMY_DATA[industry]
                self.stdout.write(f'  Industry: {industry} ({len(professions)} professions)')

                for profession in professions:
                    if dry_run:
                        created_count += 1
                        self.stdout.write(f'    Would create: {profession}')
                        continue

                    try:
                        _, created = Taxonomy.objects.get_or_create(
                            classification=classification,
                            industry_type=industry,
                            profession_skill=profession,
                        )
                        if created:
                            created_count += 1
                            self.stdout.write(f'    Created: {profession}')
                        else:
                            skipped_count += 1
                            self.stdout.write(f'    Exists: {profession}')
                    except Exception as e:
                        self.stdout.write(
                            self.style.ERROR(f'    Error creating {profession}: {e}')
                        )
                        logger.error(
                            f'Failed to create taxonomy entry: '
                            f'{classification}/{industry}/{profession}: {e}'
                        )

        self.stdout.write('\n' + '=' * 50)
        if dry_run:
            self.stdout.write(
                self.style.WARNING(
                    f'DRY RUN - Would create {created_count} entries '
                    f'({len(classifications)} tiers x {len(industries)} industries)'
                )
            )
        else:
            total = created_count + skipped_count
            self.stdout.write(
                self.style.SUCCESS(
                    f'Taxonomy seeded: {created_count} created, '
                    f'{skipped_count} already existed (total: {total})'
                )
            )
