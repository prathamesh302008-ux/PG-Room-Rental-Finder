import os
from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from accounts.models import UserProfile
from properties.models import District, City, Amenity, Property, PropertyImage, Favorite, Inquiry
from django.core.files.base import ContentFile
import urllib.request


class Command(BaseCommand):
    help = 'Seeds initial Maharashtra districts, cities, amenities, demo users, and sample PG listings.'

    def handle(self, *args, **options):
        self.stdout.write("Starting database seeding...")

        # 1. Superuser
        admin_user, created = User.objects.get_or_create(
            username='admin',
            defaults={'email': 'admin@pgfinder.in', 'is_staff': True, 'is_superuser': True}
        )
        if created:
            admin_user.set_password('admin123')
            admin_user.save()
            self.stdout.write(self.style.SUCCESS("Superuser created: admin / admin123"))

        # 2. Owners
        owners_data = [
            ('owner_mumbai', 'owner1@mumbai.com', 'Rajesh Sharma', '9876543210'),
            ('owner_pune', 'owner2@pune.com', 'Suresh Patil', '9876543211'),
            ('owner_nagpur', 'owner3@nagpur.com', 'Anil Deshmukh', '9876543212'),
        ]
        owners = []
        for username, email, full_name, phone in owners_data:
            user, u_created = User.objects.get_or_create(username=username, defaults={'email': email, 'first_name': full_name.split()[0], 'last_name': full_name.split()[-1]})
            if u_created:
                user.set_password('owner123')
                user.save()
            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.role = 'owner'
            profile.phone = phone
            profile.save()
            owners.append(user)
        self.stdout.write(self.style.SUCCESS("Demo property owners created (password: owner123)"))

        # 3. Normal Seekers
        seekers_data = [
            ('seeker_rahul', 'rahul@gmail.com', 'Rahul Verma', '9123456789'),
            ('seeker_priya', 'priya@gmail.com', 'Priya Kulkarni', '9123456788'),
        ]
        for username, email, full_name, phone in seekers_data:
            user, u_created = User.objects.get_or_create(username=username, defaults={'email': email, 'first_name': full_name.split()[0], 'last_name': full_name.split()[-1]})
            if u_created:
                user.set_password('user123')
                user.save()
            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.role = 'user'
            profile.phone = phone
            profile.save()
        self.stdout.write(self.style.SUCCESS("Demo room seekers created (password: user123)"))

        # 4. Amenities
        amenities_list = [
            ('Wi-Fi', 'wifi'),
            ('Air Conditioning', 'snowflake'),
            ('Food Included', 'utensils'),
            ('Parking', 'car'),
            ('Attached Bathroom', 'bath'),
            ('Laundry Facility', 'shirt'),
            ('Power Backup', 'bolt'),
            ('24/7 Security', 'shield'),
            ('Refrigerator', 'box'),
            ('TV', 'tv'),
        ]
        amenity_objs = {}
        for name, icon in amenities_list:
            amenity, _ = Amenity.objects.get_or_create(name=name, defaults={'icon_code': icon})
            amenity_objs[name] = amenity
        self.stdout.write(self.style.SUCCESS("Amenities created."))

        # 5. Maharashtra Districts and Cities
        districts_cities = {
            'Mumbai Suburban': ['Mumbai', 'Bandra', 'Andheri', 'Borivali', 'Kurla'],
            'Thane': ['Thane', 'Navi Mumbai', 'Panvel', 'Kalyan', 'Dombivli'],
            'Pune': ['Pune', 'Pimpri-Chinchwad'],
            'Nashik': ['Nashik'],
            'Nagpur': ['Nagpur'],
            'Chhatrapati Sambhajinagar': ['Chhatrapati Sambhajinagar'],
            'Kolhapur': ['Kolhapur'],
            'Sangli': ['Sangli'],
            'Satara': ['Satara'],
            'Solapur': ['Solapur'],
            'Amravati': ['Amravati'],
            'Akola': ['Akola'],
            'Latur': ['Latur'],
            'Jalgaon': ['Jalgaon'],
            'Dhule': ['Dhule'],
            'Ahilyanagar': ['Ahilyanagar'],
            'Nanded': ['Nanded'],
            'Ratnagiri': ['Ratnagiri'],
        }

        city_objs = {}
        for d_name, c_names in districts_cities.items():
            district, _ = District.objects.get_or_create(name=d_name, defaults={'state': 'Maharashtra'})
            for c_name in c_names:
                city, _ = City.objects.get_or_create(name=c_name, district=district, defaults={'is_active': True})
                city_objs[c_name] = (city, district)

        self.stdout.write(self.style.SUCCESS("Maharashtra Districts and Cities populated."))

        # 6. Sample Properties
        sample_properties = [
            {
                'owner': owners[1], # Pune owner
                'name': 'Executive Boys PG in Kothrud',
                'property_type': 'pg',
                'description': 'Modern PG for students and working professionals near MIT World Peace University. Fully furnished rooms with high-speed Wi-Fi, daily housekeeping, and delicious home-style meals.',
                'address': 'Plot 45, Ideal Colony, Near MIT College Road',
                'area': 'Kothrud',
                'city': city_objs['Pune'][0],
                'district': city_objs['Pune'][1],
                'pincode': '411038',
                'monthly_rent': 8500.00,
                'security_deposit': 15000.00,
                'room_type': 'double',
                'gender': 'male',
                'total_rooms': 12,
                'available_rooms': 4,
                'furnished': True,
                'food_available': True,
                'ac': True,
                'wifi': True,
                'parking': True,
                'attached_bathroom': True,
                'laundry': True,
                'power_backup': True,
                'security': True,
                'house_rules': 'No smoking. Gate closes at 10:30 PM. Guests allowed in common room until 8 PM.',
                'status': 'approved',
                'is_approved': True,
                'amenities': ['Wi-Fi', 'Air Conditioning', 'Food Included', 'Parking', 'Attached Bathroom', 'Laundry Facility', 'Power Backup', '24/7 Security'],
            },
            {
                'owner': owners[1],
                'name': 'Viman Nagar Luxury Girls Hostel',
                'property_type': 'hostel',
                'description': 'Safe and peaceful premium hostel for working women and female students in Viman Nagar near Phoenix Marketcity. 24/7 CCTV surveillance, biometric access, nutritious meals included.',
                'address': 'Behind Symbiosis Campus, Viman Nagar',
                'area': 'Viman Nagar',
                'city': city_objs['Pune'][0],
                'district': city_objs['Pune'][1],
                'pincode': '411014',
                'monthly_rent': 11000.00,
                'security_deposit': 20000.00,
                'room_type': 'single',
                'gender': 'female',
                'total_rooms': 8,
                'available_rooms': 2,
                'furnished': True,
                'food_available': True,
                'ac': True,
                'wifi': True,
                'parking': True,
                'attached_bathroom': True,
                'laundry': True,
                'power_backup': True,
                'security': True,
                'house_rules': 'Female visitors allowed. Strict 10 PM entry time.',
                'status': 'approved',
                'is_approved': True,
                'amenities': ['Wi-Fi', 'Air Conditioning', 'Food Included', 'Attached Bathroom', 'Laundry Facility', 'Power Backup', '24/7 Security', 'Refrigerator'],
            },
            {
                'owner': owners[0], # Mumbai owner
                'name': 'Cozy Private Room in Andheri West',
                'property_type': 'room',
                'description': 'Spacious private room in a 3BHK high-rise apartment near Andheri Metro Station. Ideal for IT professionals and working individuals. Walking distance from Lokhandwala market.',
                'address': 'Flat 902, Evershine Tower, Veera Desai Road',
                'area': 'Andheri West',
                'city': city_objs['Andheri'][0],
                'district': city_objs['Andheri'][1],
                'pincode': '400053',
                'monthly_rent': 16500.00,
                'security_deposit': 30000.00,
                'room_type': 'private',
                'gender': 'any',
                'total_rooms': 3,
                'available_rooms': 1,
                'furnished': True,
                'food_available': False,
                'ac': True,
                'wifi': True,
                'parking': True,
                'attached_bathroom': True,
                'laundry': True,
                'power_backup': True,
                'security': True,
                'house_rules': 'Maintain cleanliness. No loud music after 11 PM.',
                'status': 'approved',
                'is_approved': True,
                'amenities': ['Wi-Fi', 'Air Conditioning', 'Parking', 'Attached Bathroom', 'Laundry Facility', 'Power Backup', '24/7 Security'],
            },
            {
                'owner': owners[0],
                'name': 'Bandra Sea Breeze Co-living PG',
                'property_type': 'pg',
                'description': 'Premium co-living space near Carter Road, Bandra. Fully serviced non-smoking PG with high speed fiber internet, laundry services, and lounge area.',
                'address': '12 Hill Road, Near St. Andrews Church',
                'area': 'Bandra West',
                'city': city_objs['Bandra'][0],
                'district': city_objs['Bandra'][1],
                'pincode': '400050',
                'monthly_rent': 19000.00,
                'security_deposit': 35000.00,
                'room_type': 'double',
                'gender': 'any',
                'total_rooms': 10,
                'available_rooms': 3,
                'furnished': True,
                'food_available': True,
                'ac': True,
                'wifi': True,
                'parking': False,
                'attached_bathroom': True,
                'laundry': True,
                'power_backup': True,
                'security': True,
                'house_rules': 'Non-smoking property. Maintain peaceful environment.',
                'status': 'approved',
                'is_approved': True,
                'amenities': ['Wi-Fi', 'Air Conditioning', 'Food Included', 'Attached Bathroom', 'Laundry Facility', '24/7 Security', 'TV'],
            },
            {
                'owner': owners[0],
                'name': 'Affordable Flat Sharing in Vashi',
                'property_type': 'flat_share',
                'description': 'Budget room sharing available in Sector 17, Vashi, Navi Mumbai. Close to train station, software parks, and shopping hubs.',
                'address': 'Sector 17, Near Vashi Railway Station',
                'area': 'Vashi',
                'city': city_objs['Navi Mumbai'][0],
                'district': city_objs['Navi Mumbai'][1],
                'pincode': '400703',
                'monthly_rent': 6500.00,
                'security_deposit': 10000.00,
                'room_type': 'triple',
                'gender': 'male',
                'total_rooms': 6,
                'available_rooms': 2,
                'furnished': True,
                'food_available': False,
                'ac': False,
                'wifi': True,
                'parking': True,
                'attached_bathroom': False,
                'laundry': False,
                'power_backup': True,
                'security': True,
                'house_rules': 'Keep common areas clean.',
                'status': 'approved',
                'is_approved': True,
                'amenities': ['Wi-Fi', 'Parking', 'Power Backup', '24/7 Security'],
            },
            {
                'owner': owners[2], # Nagpur owner
                'name': 'Dharampeth Students PG Nagpur',
                'property_type': 'pg',
                'description': 'Clean and affordable PG for college students in Dharampeth, Nagpur. Breakfast and dinner served daily, quiet study environment.',
                'address': 'West High Court Road, Dharampeth',
                'area': 'Dharampeth',
                'city': city_objs['Nagpur'][0],
                'district': city_objs['Nagpur'][1],
                'pincode': '440010',
                'monthly_rent': 5500.00,
                'security_deposit': 8000.00,
                'room_type': 'double',
                'gender': 'male',
                'total_rooms': 15,
                'available_rooms': 5,
                'furnished': True,
                'food_available': True,
                'ac': False,
                'wifi': True,
                'parking': True,
                'attached_bathroom': True,
                'laundry': True,
                'power_backup': True,
                'security': True,
                'house_rules': 'Study hours from 9 PM to 11 PM.',
                'status': 'approved',
                'is_approved': True,
                'amenities': ['Wi-Fi', 'Food Included', 'Parking', 'Attached Bathroom', 'Laundry Facility', 'Power Backup'],
            },
            {
                'owner': owners[1],
                'name': 'College Road Girls PG Nashik',
                'property_type': 'pg',
                'description': 'Safe, home-like PG accommodation for female students on College Road, Nashik. Modern amenities, RO water, solar hot water.',
                'address': 'Near BYK College, College Road',
                'area': 'College Road',
                'city': city_objs['Nashik'][0],
                'district': city_objs['Nashik'][1],
                'pincode': '422005',
                'monthly_rent': 6000.00,
                'security_deposit': 10000.00,
                'room_type': 'double',
                'gender': 'female',
                'total_rooms': 10,
                'available_rooms': 3,
                'furnished': True,
                'food_available': True,
                'ac': True,
                'wifi': True,
                'parking': True,
                'attached_bathroom': True,
                'laundry': True,
                'power_backup': True,
                'security': True,
                'house_rules': 'Gated security, strictly female residents only.',
                'status': 'approved',
                'is_approved': True,
                'amenities': ['Wi-Fi', 'Air Conditioning', 'Food Included', 'Parking', 'Attached Bathroom', 'Laundry Facility', '24/7 Security'],
            },
            {
                'owner': owners[1],
                'name': 'Rajarampuri Boys PG Kolhapur',
                'property_type': 'pg',
                'description': 'Well-maintained PG facility located in 4th Lane Rajarampuri, Kolhapur. Close to Shivaji University and local markets.',
                'address': '4th Lane, Rajarampuri',
                'area': 'Rajarampuri',
                'city': city_objs['Kolhapur'][0],
                'district': city_objs['Kolhapur'][1],
                'pincode': '416008',
                'monthly_rent': 4800.00,
                'security_deposit': 7000.00,
                'room_type': 'triple',
                'gender': 'male',
                'total_rooms': 8,
                'available_rooms': 4,
                'furnished': True,
                'food_available': True,
                'ac': False,
                'wifi': True,
                'parking': True,
                'attached_bathroom': False,
                'laundry': True,
                'power_backup': False,
                'security': True,
                'house_rules': 'Keep premises tidy.',
                'status': 'approved',
                'is_approved': True,
                'amenities': ['Wi-Fi', 'Food Included', 'Parking', 'Laundry Facility'],
            }
        ]

        for p_data in sample_properties:
            amenity_names = p_data.pop('amenities')
            prop, created = Property.objects.get_or_create(
                name=p_data['name'],
                owner=p_data['owner'],
                defaults=p_data
            )
            if created:
                for a_name in amenity_names:
                    if a_name in amenity_objs:
                        prop.amenities.add(amenity_objs[a_name])
                prop.save()

        self.stdout.write(self.style.SUCCESS("Sample Maharashtra PG properties seeded successfully!"))
        self.stdout.write(self.style.SUCCESS("Seeding completed successfully."))
