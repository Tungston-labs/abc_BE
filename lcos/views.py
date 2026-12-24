from rest_framework import generics,filters
from rest_framework.permissions import IsAuthenticated
from .models import LCO
from .serializers import LCOSerializer,PublicLCOSerializer
from shared.permissions import IsSuperAdmin
from shared.paginations import StandardResultsSetPagination
from shared.mixins import TrackCreatedUpdatedUserMixin


class LCOCreateListView(
    TrackCreatedUpdatedUserMixin,
    generics.ListCreateAPIView
):
    queryset = LCO.objects.all().order_by('id')
    serializer_class = LCOSerializer
    permission_classes = [IsAuthenticated, IsSuperAdmin]
    pagination_class = StandardResultsSetPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ['name']   


from rest_framework.response import Response
from rest_framework import status

class LCORetrieveUpdateDeleteView(
    TrackCreatedUpdatedUserMixin,
    generics.RetrieveUpdateDestroyAPIView
):
    queryset = LCO.objects.all()
    serializer_class = LCOSerializer
    permission_classes = [IsAuthenticated, IsSuperAdmin]

    def update(self, request, *args, **kwargs):
        try:
            return super().update(request, *args, **kwargs)
        except Exception as e:
            import traceback
            print("UPDATE ERROR:", str(e))
            traceback.print_exc()
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated
from .models import LCO
from .serializers import LCOSerializer
from shared.permissions import IsSuperAdmin
from shared.paginations import CustomerScrollPagination

class LCOScrollListView(TrackCreatedUpdatedUserMixin, generics.ListAPIView):
  
    queryset = LCO.objects.all().order_by("id")
    serializer_class = LCOSerializer
    permission_classes = [IsAuthenticated, IsSuperAdmin]
    pagination_class = CustomerScrollPagination  

    def get_queryset(self):
        queryset = super().get_queryset()
        search = self.request.query_params.get("search")
        if search:
            queryset = queryset.filter(name__icontains=search)
        return queryset


from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.core.mail import send_mail
from django.conf import settings
from django.db import transaction, IntegrityError
import pandas as pd
import random
import string

from accounts.models import User
from .models import LCO
from network.models import OLT

from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.core.mail import send_mail
from django.conf import settings
from django.db import transaction
from accounts.models import User
from .models import LCO
from network.models import OLT
import pandas as pd
import random
import string

class BulkLCOUpload(APIView):
    parser_classes = (MultiPartParser, FormParser)
    permission_classes = [IsAuthenticated]

    HEADER_ALIASES = {
        "name": ["name", "lco name", "Name "],
        "email": ["email", "Email"],
        "aadhaar_number": [
            "aadhaar", "aadhaar number", "Aadhaar Number", "Aadhar",
            "aadhar", "aadhar number", "Aadhar Number"
        ],
        "phone": ["phone", "mobile", "Phone"],
        "address": [
            "address", "Address", "addr", "Addr", "ADDR", "ADDRESS",
            "residential address", "Residential Address",
            "home address", "Home Address",
            "full address", "Full Address",
            "current address", "Current Address",
            "present address", "Present Address",
            "house address", "House Address",
            "location", "Location",
            "address line", "Address Line", "addressline", "AddressLine",
            "street address", "Street Address",
            "addr_line", "addr_line1", "addr_line2", "address1", "address2",
            "line1", "line2", "Line 1", "Line 2",
            "house no", "House No", "house number", "House Number",
            "place", "Place", "village", "Village", "town", "Town",
            "building", "Building", "road", "Road", "area", "Area",
        ],
        "olt_uids": ["olt uids", "OLT UIDs", "olts", "OLT", "olt names", "OLT Names"],
        "lco_name": ["lco", "lco name", "lco_name", "LCO", "LCO Name"],
        "networking_name": ["networking name", "Networking Name", "network name", "Network Name","LCO NETWORK NAME","LCO NET WORK NAME"],
        "lco_code":["LCO CODE","Lco Code","lco_code","lco code"]
    }

    def normalize_headers(self, df):
        header_map = {}
        lower_cols = [col.lower().strip() for col in df.columns]
        for field, aliases in self.HEADER_ALIASES.items():
            for alias in aliases:
                alias_lower = alias.lower().strip()
                if alias_lower in lower_cols:
                    original_col = df.columns[lower_cols.index(alias_lower)]
                    header_map[field] = original_col
                    break
        return header_map

    def post(self, request, *args, **kwargs):
        file = request.FILES.get('file')
        if not file:
            return Response({'error': 'No file uploaded'}, status=400)

        try:
            df = pd.read_excel(file, skiprows=0)
            header_map = self.normalize_headers(df)

            success_count = 0
            update_count = 0
            errors = []
            emails_to_send = []   # ✅ collect emails + passwords here

            last_obj = LCO.objects.order_by('-id').first()
            if last_obj and last_obj.unique_id:
                try:
                    last_number = int(last_obj.unique_id.replace("LCO", ""))
                except ValueError:
                    last_number = 0
            else:
                last_number = 0
            current_unique_number = last_number + 1

            for index, row in df.iterrows():
                try:
                    with transaction.atomic():
                        name = row.get(header_map.get('name', ''))
                        email = row.get(header_map.get('email', ''))
                        aadhaar_number = str(row.get(header_map.get('aadhaar_number', '')) or "").strip()
                        phone = str(row.get(header_map.get('phone', '')) or "").split('.')[0]
                        address = row.get(header_map.get('address', ''))
                        olt_uids_str = row.get(header_map.get('olt_uids', ''))
                        networking_name = row.get(header_map.get('networking_name')) if 'networking_name' in header_map else None
                        lco_code = row.get(header_map.get('lco_code', ''))

                        if not email:
                            errors.append(f"Row {index + 2}: Missing email")
                            continue

                        if aadhaar_number:
                            existing_aadhaar_lco = LCO.objects.filter(aadhaar_number=aadhaar_number).first()
                            if existing_aadhaar_lco and existing_aadhaar_lco.user.email != email:
                                errors.append(f"Row {index + 2}: Aadhaar number {aadhaar_number} already exists for another LCO.")
                                continue

                        user = User.objects.filter(email=email).first()
                        if user:
                            user.username = email
                            user.phone = phone
                            user.is_lco = True
                            user.save()
                            user_updated = True
                        else:
                            password = ''.join(random.choices(string.ascii_letters + string.digits, k=8))
                            user = User.objects.create_user(
                                username=email,
                                email=email,
                                password=password,
                                phone=phone,
                                is_lco=True
                            )
                            emails_to_send.append((email, password))  # ✅ collect instead of send immediately
                            user_updated = False

                        lco = LCO.objects.filter(user=user).first()
                        if not lco:
                            unique_id = f"LCO{current_unique_number:03d}"
                            current_unique_number += 1
                            LCO.objects.create(
                                user=user,
                                name=name,
                                address=address,
                                aadhaar_number=aadhaar_number or None,
                                phone=phone,
                                unique_id=unique_id,
                                networking_name=networking_name,
                                lco_code=lco_code or None
                            )
                            lco_updated = False
                        else:
                            lco.name = name
                            lco.address = address
                            lco.aadhaar_number = aadhaar_number or lco.aadhaar_number
                            lco.phone = phone
                            lco.networking_name = networking_name
                            if lco_code:
                                lco.lco_code = lco_code
                            lco.updated_by = request.user
                            lco.save()
                            lco_updated = True

                        if olt_uids_str:
                            olt_inputs = [x.strip() for x in str(olt_uids_str).split(',') if x.strip()]
                            for olt_val in olt_inputs:
                                try:
                                    try:
                                        olt = OLT.objects.get(uid=olt_val, lco__isnull=True)
                                    except OLT.DoesNotExist:
                                        olt = OLT.objects.get(name__iexact=olt_val.strip(), lco__isnull=True)
                                    olt.lco = lco
                                    olt.save()
                                except OLT.DoesNotExist:
                                    errors.append(f"Row {index + 2}: OLT '{olt_val}' not found or already assigned")

                        if lco_updated:
                            update_count += 1
                        else:
                            success_count += 1

                except Exception as e:
                    errors.append(f"Row {index + 2}: {str(e)}")

            # ✅ Send all emails after processing loop
            for email, password in emails_to_send:
                try:
                    send_mail(
                        subject="LCO Account Created",
                        message=f"Username: {email}\nPassword: {password}",
                        from_email=settings.EMAIL_HOST_USER,
                        recipient_list=[email],
                        fail_silently=True
                    )
                except Exception:
                    errors.append(f"Email send failed for {email}")

            return Response({
                "message": f"{success_count} LCO(s) created, {update_count} updated.",
                "errors": errors
            }, status=200)

        except Exception as e:
            return Response({'error': str(e)}, status=500)


# class BulkLCOUpload(APIView):
#     parser_classes = (MultiPartParser, FormParser)
#     permission_classes = [IsAuthenticated]

#     HEADER_ALIASES = {
#         "name": ["name", "lco name", "Name "],
#         "email": ["email", "Email"],
#         "aadhaar_number": [
#             "aadhaar", "aadhaar number", "Aadhaar Number", "Aadhar",
#             "aadhar", "aadhar number", "Aadhar Number"
#         ],
#         "phone": ["phone", "mobile", "Phone"],
#         "address": [
#             "address", "Address", "addr", "Addr", "ADDR", "ADDRESS",
#             "residential address", "Residential Address",
#             "home address", "Home Address",
#             "full address", "Full Address",
#             "current address", "Current Address",
#             "present address", "Present Address",
#             "house address", "House Address",
#             "location", "Location",
#             "address line", "Address Line", "addressline", "AddressLine",
#             "street address", "Street Address",
#             "addr_line", "addr_line1", "addr_line2", "address1", "address2",
#             "line1", "line2", "Line 1", "Line 2",
#             "house no", "House No", "house number", "House Number",
#             "place", "Place", "village", "Village", "town", "Town",
#             "building", "Building", "road", "Road", "area", "Area",
#         ],
#         "olt_uids": ["olt uids", "OLT UIDs", "olts", "OLT", "olt names", "OLT Names"],
#         "lco_name": ["lco", "lco name", "lco_name", "LCO", "LCO Name"],
#         "networking_name": ["networking name", "Networking Name", "network name", "Network Name","LCO NETWORK NAME","LCO NET WORK NAME"],
#         "lco_code":["LCO CODE","Lco Code","lco_code","lco code"]
#     }

#     def normalize_headers(self, df):
#         header_map = {}
#         lower_cols = [col.lower().strip() for col in df.columns]
#         for field, aliases in self.HEADER_ALIASES.items():
#             for alias in aliases:
#                 alias_lower = alias.lower().strip()
#                 if alias_lower in lower_cols:
#                     original_col = df.columns[lower_cols.index(alias_lower)]
#                     header_map[field] = original_col
#                     break
#         return header_map

#     def post(self, request, *args, **kwargs):
#         file = request.FILES.get('file')
#         if not file:
#             return Response({'error': 'No file uploaded'}, status=400)

#         try:
#             df = pd.read_excel(file, skiprows=0)
#             header_map = self.normalize_headers(df)

#             success_count = 0
#             update_count = 0
#             errors = []

#             # Fetch last unique_id number to start incrementing from
#             last_obj = LCO.objects.order_by('-id').first()
#             if last_obj and last_obj.unique_id:
#                 try:
#                     last_number = int(last_obj.unique_id.replace("LCO", ""))
#                 except ValueError:
#                     last_number = 0
#             else:
#                 last_number = 0

#             current_unique_number = last_number + 1

#             for index, row in df.iterrows():
#                 try:
#                     with transaction.atomic():
#                         name = row.get(header_map.get('name', ''))
#                         email = row.get(header_map.get('email', ''))
#                         aadhaar_number = str(row.get(header_map.get('aadhaar_number', '')) or "").strip()
#                         phone = str(row.get(header_map.get('phone', '')) or "").split('.')[0]
#                         address = row.get(header_map.get('address', ''))
#                         olt_uids_str = row.get(header_map.get('olt_uids', ''))
#                         networking_name = row.get(header_map.get('networking_name')) if 'networking_name' in header_map else None
#                         lco_code = row.get(header_map.get('lco_code', ''))


#                         if not email:
#                             errors.append(f"Row {index + 2}: Missing email")
#                             continue

#                         # Check Aadhaar uniqueness (if given)
#                         if aadhaar_number:
#                             existing_aadhaar_lco = LCO.objects.filter(aadhaar_number=aadhaar_number).first()
#                             if existing_aadhaar_lco:
#                                 # If LCO exists with this Aadhaar but different user, skip with error
#                                 if not existing_aadhaar_lco.user.email == email:
#                                     errors.append(f"Row {index + 2}: Aadhaar number {aadhaar_number} already exists for another LCO.")
#                                     continue

#                         print(f"Row {index+2} - name: {name}, address: {address}, aadhaar: {aadhaar_number}, phone: {phone}, networking_name: {networking_name}")

#                         user = User.objects.filter(email=email).first()

#                         if user:
#                             user.username = email
#                             user.phone = phone
#                             user.is_lco = True
#                             user.save()
#                             user_updated = True
#                         else:
#                             password = ''.join(random.choices(string.ascii_letters + string.digits, k=8))
#                             user = User.objects.create_user(
#                                 username=email,
#                                 email=email,
#                                 password=password,
#                                 phone=phone,
#                                 is_lco=True
#                             )
#                             # try:
#                             #     send_mail(
#                             #         subject="LCO Account Created",
#                             #         message=f"Username: {email}\nPassword: {password}",
#                             #         from_email=settings.EMAIL_HOST_USER,
#                             #         recipient_list=[email],
#                             #         fail_silently=True
#                             #     )
#                             # except Exception:
#                             #     errors.append(f"Row {index + 2}: Email send failed for {email}")
#                             # user_updated = False

#                         lco = LCO.objects.filter(user=user).first()

#                         if not lco:
#                             unique_id = f"LCO{current_unique_number:03d}"
#                             current_unique_number += 1

#                             lco = LCO.objects.create(
#                                 user=user,
#                                 name=name,
#                                 address=address,
#                                 aadhaar_number=aadhaar_number or None,
#                                 phone=phone,
#                                 unique_id=unique_id,
#                                 networking_name=networking_name,
#                                 lco_code=lco_code or None
#                             )
#                             lco_updated = False
#                         else:
#                             lco.name = name
#                             lco.address = address
#                             lco.aadhaar_number = aadhaar_number or lco.aadhaar_number
#                             lco.phone = phone
#                             lco.networking_name = networking_name
#                             if lco_code:   # only overwrite if provided
#                                 lco.lco_code = lco_code
#                             lco.updated_by = request.user
#                             lco.save()
#                             lco_updated = True

#                         # Assign OLTs to LCO
#                         if olt_uids_str:
#                             olt_inputs = [x.strip() for x in str(olt_uids_str).split(',') if x.strip()]
#                             for olt_val in olt_inputs:
#                                 try:
#                                     try:
#                                         olt = OLT.objects.get(uid=olt_val, lco__isnull=True)
#                                     except OLT.DoesNotExist:
#                                         olt = OLT.objects.get(name__iexact=olt_val.strip(), lco__isnull=True)

#                                     olt.lco = lco
#                                     olt.save()
#                                 except OLT.DoesNotExist:
#                                     errors.append(f"Row {index + 2}: OLT '{olt_val}' not found or already assigned")

#                         if lco_updated:
#                             update_count += 1
#                         else:
#                             success_count += 1

#                 except Exception as e:
#                     errors.append(f"Row {index + 2}: {str(e)}")

#             return Response({
#                 "message": f"{success_count} LCO(s) created, {update_count} updated.",
#                 "errors": errors
#             }, status=200)

#         except Exception as e:
#             return Response({'error': str(e)}, status=500)
# dashboard/views.py

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from customers.models import Customer
from tickets.models import Ticket
from lcos.models import LCO
from django.db import models


from django.utils import timezone
from django.db import models
from datetime import timedelta



from datetime import timedelta

from django.utils import timezone
from django.db import models
from django.db.models import Count, Q

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from customers.models import Customer
from lcos.models import LCO
from tickets.models import Ticket
from network.models import OLT, ISP


class DashboardCountView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):

        user = request.user

        # Get LCO instance for logged-in user
        try:
            lco = LCO.objects.get(user=user)

        except LCO.DoesNotExist:
            return Response({
                "error": "LCO not found for this user"
            }, status=400)

        today = timezone.now().date()
        five_days_from_now = today + timedelta(days=5)

        # Customer queryset for this LCO
        customers = Customer.objects.filter(lco=lco)

        # Overall customer counts
        customer_count = customers.count()

        active_customer_count = customers.filter(
            expiry_date__gte=today
        ).count()

        inactive_customer_count = customers.filter(
            expiry_date__lt=today
        ).count()

        # ISP-wise customer counts for this LCO
        isp_wise_customers = ISP.objects.filter(
            customer__lco=lco
        ).annotate(
            total_customers=Count(
                'customer',
                filter=Q(customer__lco=lco),
                distinct=True
            ),
            active_customers=Count(
                'customer',
                filter=Q(
                    customer__lco=lco,
                    customer__expiry_date__gte=today
                ),
                distinct=True
            ),
            inactive_customers=Count(
                'customer',
                filter=Q(
                    customer__lco=lco,
                    customer__expiry_date__lt=today
                ),
                distinct=True
            )
        ).values(
            'id',
            'name',
            'unique_id',
            'total_customers',
            'active_customers',
            'inactive_customers'
        )

        # Ticket count
        ticket_count = Ticket.objects.filter(
            lco=user
        ).count()

        # Status-wise ticket counts
        ticket_status_counts = (
            Ticket.objects.filter(lco=user)
            .values('status')
            .annotate(count=models.Count('id'))
        )

        # Expiring customer count (today to next 5 days)
        expiring_customer_count = customers.filter(
            expiry_date__range=(today, five_days_from_now)
        ).count()

        # OLT count
        olt_count = OLT.objects.filter(
            lco=lco
        ).count()

        return Response({

            "customer_count": customer_count,

            "active_customer_count": active_customer_count,

            "inactive_customer_count": inactive_customer_count,

            "olt_count": olt_count,

            "ticket_count": ticket_count,

            "ticket_status_counts": ticket_status_counts,

            "expiring_customer_count": expiring_customer_count,

            "isp_wise_customers": list(isp_wise_customers)
        })



from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.filters import SearchFilter

class PublicLCOSearchView(ListAPIView):
    serializer_class = PublicLCOSerializer
    permission_classes = [AllowAny]
    queryset = LCO.objects.all()
    filter_backends = [SearchFilter]
    search_fields = ['pincode', 'address', 'name','pincode2','pincode3']
from math import radians, cos, sin, asin, sqrt
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny

def haversine(lat1, lon1, lat2, lon2):
    R = 6371  # Earth radius in KM
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat/2)**2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon/2)**2
    c = 2 * asin(sqrt(a))
    return R * c


from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django.core.paginator import Paginator
from math import radians, cos, sin, asin, sqrt

class NearbyLCOView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        lat = request.GET.get('lat')
        lon = request.GET.get('lon')
        radius = float(request.GET.get('radius', 10))  # km
        page_number = int(request.GET.get('page', 1))
        page_size = int(request.GET.get('page_size', 10))

        if not lat or not lon:
            return Response({"error": "lat and lon required"}, status=400)

        lat = float(lat)
        lon = float(lon)

        nearby_lcos = []
        for lco in LCO.objects.exclude(latitude=None, longitude=None):
            distance = haversine(
                lat, lon,
                float(lco.latitude),
                float(lco.longitude)
            )
            if distance <= radius:
                nearby_lcos.append(lco)

        paginator = Paginator(nearby_lcos, page_size)
        page = paginator.get_page(page_number)

        serializer = PublicLCOSerializer(page.object_list, many=True)

        return Response({
            "count": paginator.count,
            "total_pages": paginator.num_pages,
            "current_page": page.number,
            "next": page.next_page_number() if page.has_next() else None,
            "previous": page.previous_page_number() if page.has_previous() else None,
            "results": serializer.data
        })



from django.http import HttpResponse
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from openpyxl import Workbook
from io import BytesIO
from customers.models import Customer
from datetime import datetime
from django.db.models import Q


class LCOCustomerReportView(APIView):
    permission_classes = [IsAuthenticated]

    FIELD_MAP = {
        "olt_name": "olt__name",
        "isp_name": "isp__name",
        "lco_name": "lco__name",
    }

    def post(self, request):
        user = request.user

        # ❌ Only allow LCO users
        if not hasattr(user, "lco_profile"):
            return Response({"error": "Only LCO users allowed"}, status=403)

        lco = user.lco_profile

        # 📥 Fields
        selected_fields = request.data.get("fields", [])
        mandatory_fields = ["full_name", "address", "phone"]
        all_fields = list(set(mandatory_fields + selected_fields))

        valid_fields = [f.name for f in Customer._meta.fields]

        for field in all_fields:
            if field not in valid_fields and field not in self.FIELD_MAP:
                return Response({"error": f"Invalid field: {field}"}, status=400)

        # 📥 Filters
        filters = request.data.get("filters", {})
        filters = {k: v for k, v in filters.items() if v not in [None, ""]}

        # 🚫 Prevent LCO override
        filters.pop("lco", None)

        # 🔍 Search
        search_term = request.data.get("search", "").strip()

        # ✅ BASE QUERY (LCO RESTRICTED)
        queryset = Customer.objects.filter(lco=lco).order_by("id")

        # 🔍 Apply filters
        if filters:
            queryset = queryset.filter(**filters)

        # 🔎 Apply search
        if search_term:
            queryset = queryset.filter(
                Q(full_name__icontains=search_term)
                | Q(phone__icontains=search_term)
                | Q(address__icontains=search_term)
                | Q(username__icontains=search_term)
            )

        # 🚀 Resolve fields
        resolved_fields = [self.FIELD_MAP.get(f, f) for f in all_fields]

        # ⚡ PERFORMANCE OPTIMIZATION
        queryset = queryset.values(*resolved_fields)

        # 🛑 HARD LIMIT (avoid DB crash)
        queryset = queryset[:50000]

        # 📦 Use iterator (safe memory usage)
        queryset = queryset.iterator(chunk_size=500)

        # 📊 Excel generation
        wb = Workbook(write_only=True)
        ws = wb.create_sheet(title="Customers")

        # Header
        ws.append(all_fields)

        # Data rows
        for customer in queryset:
            row = []
            for field in all_fields:
                value = customer.get(self.FIELD_MAP.get(field, field), "")

                # Remove timezone (Excel fix)
                if isinstance(value, datetime) and value.tzinfo is not None:
                    value = value.replace(tzinfo=None)

                row.append(value)

            ws.append(row)

        # 💾 Save file
        virtual_workbook = BytesIO()
        wb.save(virtual_workbook)
        virtual_workbook.seek(0)

        # 📤 Response
        response = HttpResponse(
            virtual_workbook.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = 'attachment; filename="lco_customer_report.xlsx"'

        return response
    permission_classes = [IsAuthenticated]

    FIELD_MAP = {
        "olt_name": "olt__name",
        "isp_name": "isp__name",
        "lco_name": "lco__name",
    }

    def post(self, request):
        user = request.user

        # ❌ Block non-LCO users
        if not hasattr(user, "lco_profile"):
            return Response({"error": "Only LCO users allowed"}, status=403)

        lco = user.lco_profile

        selected_fields = request.data.get("fields", [])
        mandatory_fields = ["full_name", "address", "phone"]
        all_fields = list(set(mandatory_fields + selected_fields))

        valid_fields = [f.name for f in Customer._meta.fields]
        for field in all_fields:
            if field not in valid_fields and field not in self.FIELD_MAP:
                return Response({"error": f"Invalid field: {field}"}, status=400)

        filters = request.data.get("filters", {})
        filters = {k: v for k, v in filters.items() if v not in [None, ""]}

        search_term = request.data.get("search", "").strip()

        # ✅ FORCE LCO FILTER (IMPORTANT 🔥)
        queryset = Customer.objects.filter(lco=lco)

        # Apply filters (but NEVER override lco)
        if filters:
            filters.pop("lco", None)  # prevent misuse
            queryset = queryset.filter(**filters)

        # Apply search
        if search_term:
            queryset = queryset.filter(
                Q(full_name__icontains=search_term)
                | Q(phone__icontains=search_term)
                | Q(address__icontains=search_term)
                | Q(username__icontains=search_term)
            )

        resolved_fields = [self.FIELD_MAP.get(f, f) for f in all_fields]

        queryset = queryset.values(*resolved_fields).iterator(chunk_size=2000)

        # 📊 Excel generation
        wb = Workbook(write_only=True)
        ws = wb.create_sheet(title="Customers")
        ws.append(all_fields)

        for customer in queryset:
            row = []
            for field in all_fields:
                value = customer.get(self.FIELD_MAP.get(field, field), "")
                if isinstance(value, datetime) and value.tzinfo is not None:
                    value = value.replace(tzinfo=None)
                row.append(value)
            ws.append(row)

        virtual_workbook = BytesIO()
        wb.save(virtual_workbook)
        virtual_workbook.seek(0)

        response = HttpResponse(
            virtual_workbook.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = 'attachment; filename="lco_customer_report.xlsx"'
        return response
    



# lco mapping view for isp api call

from .models import LCOISPMapping
from .serializers import LCOISPMappingSerializer


class LCOISPMappingCreateView(generics.CreateAPIView):
    queryset = LCOISPMapping.objects.all()
    serializer_class = LCOISPMappingSerializer