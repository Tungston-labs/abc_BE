# customers/views.py
from signal import signal
from rest_framework import generics, filters
from .models import Customer
from .serializers import CustomerSerializer
from rest_framework.pagination import PageNumberPagination
from shared.permissions import IsSuperAdmin,IsLCO
from rest_framework.permissions import IsAuthenticated
from shared.paginations import StandardResultsSetPagination
import pandas as pd
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from .models import Customer
from lcos.models import LCO
from network.models import OLT, ISP
from django.core.exceptions import ObjectDoesNotExist
from rest_framework.parsers import MultiPartParser, FormParser
from shared.mixins import TrackCreatedUpdatedUserMixin

import logging

logger = logging.getLogger(__name__)
class CustomerPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = 'page_size'


from rest_framework.response import Response

class CustomerListCreateView(TrackCreatedUpdatedUserMixin, generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = CustomerSerializer
    pagination_class = StandardResultsSetPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ['full_name', 'phone','username','ont_number']

    def get_search_fields(self, view, request):
        # Return all Customer model field names dynamically
        return [field.name for field in Customer._meta.get_fields() 
                if hasattr(field, "attname")]


    def get_queryset(self):
        user = self.request.user

        if user.is_super_admin:
            queryset = Customer.objects.all()
        elif hasattr(user, 'lco_profile'):
            lco = user.lco_profile
            queryset = Customer.objects.filter(lco=lco)
        else:
            return Customer.objects.none()

        # ISP-wise filter
        isp_id = self.request.query_params.get('isp')

        if isp_id:
            queryset = queryset.filter(isp_id=isp_id)

        return queryset.order_by('-last_updated')

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        if serializer.is_valid():
            self.perform_create(serializer)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def perform_create(self, serializer):
        user = self.request.user
        if hasattr(user, 'lco_profile') and not user.is_super_admin:
            serializer.save(lco=user.lco_profile)
        else:
            serializer.save()

    # ✅ Add this method
    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            paginated_data = self.get_paginated_response(serializer.data).data
            # ✅ Inject user role
            paginated_data['is_super_admin'] = request.user.is_super_admin
            return Response(paginated_data)

        serializer = self.get_serializer(queryset, many=True)
        return Response({
            "results": serializer.data,
            "is_super_admin": request.user.is_super_admin
        })



import logging
import requests

from django.conf import settings
from django.utils.dateparse import parse_datetime

from rest_framework import generics
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Customer
from .serializers import CustomerSerializer
from customers.management.commands.signal_health import mark_signal_recovered

logger = logging.getLogger(__name__)


class CustomerRetrieveUpdateDestroyView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = CustomerSerializer

    def get_queryset(self):
        user = self.request.user

        if user.is_super_admin:
            return Customer.objects.all()

        elif hasattr(user, "lco_profile"):
            return Customer.objects.filter(
                lco=user.lco_profile
            )

        return Customer.objects.none()

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()

        serial_number = instance.ont_number

        if serial_number:
            try:
                url = (
                    f"{settings.SIGNAL_API_BASE_URL}/signal/{serial_number}"
                )

                response = requests.get(
                    url,
                    timeout=15
                )

                if response.status_code == 200:
                    data = response.json()

                    instance.signal = (
                        str(data.get("rx_power"))
                        if data.get("rx_power") is not None
                        else None
                    )

                    # Update port only if it is currently empty
                    if not instance.port and data.get("port"):
                        instance.port = str(data.get("port"))

                    # Update last_updated from FastAPI response
                    updated_at = data.get("updated_at")

                    if updated_at:
                        parsed_dt = parse_datetime(
                            updated_at
                        )

                        Customer.objects.filter(
                            id=instance.id
                        ).update(
                            signal=instance.signal,
                            port=instance.port,
                            last_updated=parsed_dt
                        )
                    else:
                        Customer.objects.filter(
                            id=instance.id
                        ).update(
                            signal=instance.signal,
                            port=instance.port
                        )

                        

            except Exception as e:
                logger.error(
                    f"Signal API Error: {repr(e)}"
                )

        instance.refresh_from_db()

        serializer = self.get_serializer(instance)

        return Response(serializer.data)


class DropdownDataAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):

        user = request.user

        lco_id = request.query_params.get("lco_id", None)

        # ==========================================
        # SUPER ADMIN
        # ==========================================
        if user.is_super_admin:

            lcos = LCO.objects.all()

            lco_data = [
                {
                    "id": lco.id,
                    "label": f"{lco.name} ({lco.address})"
                }
                for lco in lcos
            ]

        # ==========================================
        # LCO USER
        # ==========================================
        elif hasattr(user, 'lco_profile'):

            lco = user.lco_profile

            lco_data = [
                {
                    "id": lco.id,
                    "label": f"{lco.name} ({lco.address})"
                }
            ]

            # Automatically use logged-in LCO id
            lco_id = lco.id

        else:

            return Response(
                {"error": "Invalid user"},
                status=status.HTTP_400_BAD_REQUEST
            )

        # ==========================================
        # ISP LIST
        # ==========================================
        isps = ISP.objects.all()

        isp_data = [
            {
                "id": isp.id,
                "name": isp.name
            }
            for isp in isps
        ]

        # ==========================================
        # OLT LIST
        # ==========================================
        if lco_id:

            olts = OLT.objects.filter(
                lco_id=lco_id
            )

        else:

            olts = OLT.objects.none()

        olt_data = [
            {
                "id": olt.id,
                "name": olt.name
            }
            for olt in olts
        ]

        # ==========================================
        # LCO REF
        # ==========================================
        lco_ref = None

        if lco_id:

            try:

                lco = LCO.objects.get(id=lco_id)

                lco_ref = lco.user.username

            except LCO.DoesNotExist:

                return Response(
                    {"error": "LCO not found"},
                    status=status.HTTP_404_NOT_FOUND
                )

        return Response({

            "lcos": lco_data,

            "isps": isp_data,

            "olts": olt_data,

            "lco_ref": lco_ref
        })

from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from .models import Customer, ISP, OLT, LCO
from shared.mixins import TrackCreatedUpdatedUserMixin
from shared.permissions import IsSuperAdmin  # Make sure you import this

# customers/views.py
import pandas as pd
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Customer
from network.models import OLT, ISP
from lcos.models import LCO
from shared.mixins import TrackCreatedUpdatedUserMixin
from shared.permissions import IsSuperAdmin
import pandas as pd
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from django.db import transaction
import traceback
import pandas as pd
import traceback
from django.db import transaction
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser

from customers.models import Customer
from lcos.models import LCO
from network.models import ISP, OLT
from django.db.models.signals import post_save
from shared.signals import log_create_or_update


class BulkCustomerUpload(APIView):
    parser_classes = (MultiPartParser, FormParser)
    permission_classes = [IsAuthenticated]

    HEADER_ALIASES = {
        "full_name": ["Customer", "name", "Customer Name", "Name,", "Full Name", "FULL_NAME"],
        "phone": ["phone", "mobile", "contact number", "Mobile", "Mobile No.", "Phone", "MOBILE", "PHONE"],
        "email": ["email", "e-mail", "mail", "EMAIL_ID", "Email Address", "Email", "EMAIL ID"],
        "address": ["address", "residence", "Address", "ADDRESS", "Permanent Address"],
        "mac_id": ["mac", "mac id", "macid", "MACID", "MAC_ID"],
        "plan": ["plan", "internet plan", "Plan", "Plan Name"],
        "lco": ["lco", "LCO", "lco code", "LCO_CODE"],
        "lco_ref": ["lco_ref", "LCO_REF", "lco reference", "LCO Reference"],
        "isp": ["isp id", "isp", "ISP"],
        "olt": ["olt id", "olt", "OLT IP", "OLT Name", "OLT"],
        "v_lan": ["vlan", "v lan", "v_lan", "V_LAN"],
        "ont_number": ["ont number", "ont", "ont no", "ONT_NUMBER"],
        "expiry_date": ["expiry", "expiry date", "Expiry Date", "Validity End", "EXPIRY_DATE"],
        "signal": ["signal", "SIGNAL"],
        "kseb_post": ["kseb post", "post", "KSEB_POST"],
        "port": ["port", "PORT"],
        "distance": ["distance", "DISTANCE"],
        "username": ["username", "user name", "login name", "customer username", "USERNAME"],
    }

    def normalize_headers(self, df):
        header_map = {}
        lower_cols = [col.lower().strip() for col in df.columns]

        for field, aliases in self.HEADER_ALIASES.items():
            for alias in aliases:
                if alias.lower() in lower_cols:
                    original_col = df.columns[lower_cols.index(alias.lower())]
                    header_map[field] = original_col
                    break

        print(" HEADER MAP:", header_map)
        return header_map

    def post(self, request):
        file = request.FILES.get('file')
        request_isp_id = request.data.get("isp")
        request_lco_id = request.data.get("lco")

        # ---------------- VALIDATION ----------------
        if not file:
            return Response({"error": "No file uploaded"}, status=400)

        if not request_isp_id and not request_lco_id:
            return Response({"error": "Select ISP or LCO"}, status=400)

        if request_isp_id and request_lco_id:
            return Response({"error": "Select either ISP or LCO"}, status=400)

        # ---------------- PRELOAD ----------------
        selected_isp = None
        selected_lco = None

        if request_isp_id:
            try:
                selected_isp = ISP.objects.get(pk=request_isp_id)
            except ISP.DoesNotExist:
                return Response({"error": "Invalid ISP"}, status=400)

        if request_lco_id:
            try:
                selected_lco = LCO.objects.get(pk=request_lco_id)
            except LCO.DoesNotExist:
                return Response({"error": "Invalid LCO"}, status=400)

        # ---------------- READ EXCEL ----------------
        try:
            df = pd.read_excel(file)
        except Exception as e:
            return Response({"error": f"Invalid Excel: {str(e)}"}, status=400)

        header_map = self.normalize_headers(df)

        success_count = 0
        created_count = 0
        updated_count = 0
        errors = []
        seen_usernames = set()

        # Cache
        isp_cache = {isp.name.lower(): isp for isp in ISP.objects.all()}
        lco_cache = {lco.lco_code.lower(): lco for lco in LCO.objects.all()}
        olt_cache = {olt.name.lower(): olt for olt in OLT.objects.all()}

        # ✅ DISABLE SIGNALS
        post_save.disconnect(log_create_or_update, sender=Customer)

        try:

            # ✅ Process each Excel row separately 
            for index, row in df.iterrows():

                try:
                    # ✅ Each row gets its own transaction
                    with transaction.atomic():

                        data = {}

                        for field, excel_col in header_map.items():
                            val = row.get(excel_col)
                            data[field] = None if pd.isna(val) else val


                        # -------- USERNAME --------
                        username = str(data.get("username", "")).strip().lower()

                        if not username:
                            print(f"❌ SKIPPED Row {index+1}: Missing username")
                            errors.append(f"Row {index+1}: Missing username")
                            continue


                        if username in seen_usernames:
                            print(f"❌ SKIPPED Row {index+1}: Duplicate username in file")
                            errors.append(f"Row {index+1}: Duplicate username in file")
                            continue


                        seen_usernames.add(username)


                        # -------- ONT --------
                        ont_number = data.get("ont_number")

                        if ont_number:
                            ont_number = str(ont_number).strip()


                        # -------- ONT REASSIGN --------
                        if ont_number:

                            existing_ont = Customer.objects.filter(
                                ont_number=ont_number
                            ).exclude(
                                username=username
                            ).first()


                            if existing_ont:
                                print(
                                    f"⚠️ ONT reassigned "
                                    f"{existing_ont.username} → {username}"
                                )

                                existing_ont.username = username
                                existing_ont.save()


                        # -------- DEFAULTS --------
                        defaults = {}


                        text_fields = [
                            "full_name",
                            "email",
                            "address",
                            "plan",
                            "mac_id",
                            "v_lan",
                            "signal",
                            "kseb_post",
                            "port",
                            "lco_ref"
                        ]


                        for field in text_fields:

                            if data.get(field) not in (None, ""):
                                defaults[field] = str(
                                    data[field]
                                ).strip()



                        # -------- PHONE --------
                        if data.get("phone"):

                            defaults["phone"] = (
                                str(data["phone"])
                                .split('.')[0]
                                .strip()
                            )



                        # -------- DISTANCE --------
                        if data.get("distance") not in (None, ""):

                            try:
                                defaults["distance"] = float(
                                    data["distance"]
                                )

                            except:
                                errors.append(
                                    f"Row {index+1}: Invalid distance"
                                )



                        # -------- EXPIRY DATE --------
                        if data.get("expiry_date"):

                            try:
                                defaults["expiry_date"] = (
                                    pd.to_datetime(
                                        data["expiry_date"],
                                        errors="coerce"
                                    )
                                    .date()
                                )

                            except:
                                pass



                        if ont_number:
                            defaults["ont_number"] = ont_number



                        # -------- ISP --------
                        if selected_isp:

                            defaults["isp"] = selected_isp

                        elif data.get("isp"):

                            isp_name = str(
                                data["isp"]
                            ).strip().lower()


                            if isp_name in isp_cache:
                                defaults["isp"] = isp_cache[isp_name]



                        # -------- LCO --------
                        if selected_lco:

                            defaults["lco"] = selected_lco

                            if hasattr(selected_lco, "isp"):
                                defaults["isp"] = selected_lco.isp


                        elif data.get("lco"):

                            lco_code = str(
                                data["lco"]
                            ).strip().lower()


                            if lco_code in lco_cache:
                                defaults["lco"] = lco_cache[lco_code]



                        # -------- OLT --------
                        if data.get("olt"):

                            olt_val = str(
                                data["olt"]
                            ).strip()


                            try:

                                defaults["olt"] = OLT.objects.get(
                                    pk=int(olt_val)
                                )


                            except:

                                if olt_val.lower() in olt_cache:
                                    defaults["olt"] = olt_cache[
                                        olt_val.lower()
                                    ]



                        # -------- DEBUG --------
                        print(f"\n📌 Row {index+1}")
                        print("Username:", username)
                        print("Defaults:", defaults)



                        # -------- SAVE --------
                        defaults["updated_by"] = request.user

                        # -------- SAVE --------
                        obj, created = Customer.objects.update_or_create(
                            username=username,
                            defaults=defaults
                        )

                        # Set created_by only for newly created customers
                        if created and obj.created_by is None:
                            obj.created_by = request.user
                            obj.save(update_fields=["created_by"])

                        if created:
                            created_count += 1
                            print(f"✅ CREATED: {username}")
                        else:
                            updated_count += 1
                            print(f"🔄 UPDATED: {username}")

                        success_count += 1



                except Exception as e:

                    print("\n🔥 ROW ERROR:")
                    traceback.print_exc()

                    errors.append(
                        f"Row {index+1}: {str(e)}"
                    )



        finally:

            # ✅ RE-ENABLE SIGNALS
            post_save.connect(
                log_create_or_update,
                sender=Customer
            )

        return Response({
            "message": f"{success_count} processed",
            "created": created_count,
            "updated": updated_count,
            "errors": errors
        })



# -------------------REPORT MODULE---------------------


from rest_framework.views import APIView
from rest_framework.response import Response
from .models import LCO,ISP
from .serializers import LCODropdownSerializer,ISPDropdownSerializer

class LCOByOLTView(TrackCreatedUpdatedUserMixin,APIView):
    permission_classes = [IsAuthenticated, IsSuperAdmin]

    def get(self, request, olt_id):
        lcos = LCO.objects.filter(olts__id=olt_id)
        serializer = LCODropdownSerializer(lcos, many=True)
        return Response(serializer.data)


class ISPByLCOView(TrackCreatedUpdatedUserMixin,APIView):
    def get(self, request, lco_id):
        isps = ISP.objects.filter(lco__id=lco_id)
        serializer = ISPDropdownSerializer(isps, many=True)
        return Response(serializer.data)


# customers/views.py
from rest_framework import generics, filters
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.permissions import IsAuthenticated
from shared.paginations import CustomerScrollPagination
from .serializers import CustomerSerializer
from .models import Customer

class CustomerSearchListView(generics.ListAPIView):
    queryset = Customer.objects.all().order_by('-last_updated')
    serializer_class = CustomerSerializer
    permission_classes = [IsAuthenticated]

    filter_backends = [filters.SearchFilter, DjangoFilterBackend]
    search_fields = [
        'full_name', 'phone', 'email', 'mac_id', 'ont_number', 'address',
        'v_lan', 'kseb_post', 'port', 'plan'
    ]
    filterset_fields = {
        'lco': ['exact'],
        'olt': ['exact'],
        'isp': ['exact'],
    }

    pagination_class = CustomerScrollPagination



from django.http import HttpResponse
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from openpyxl import Workbook
from io import BytesIO
from .models import Customer
from datetime import datetime
from django.db.models import Q


class CustomerReportView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = None

    FIELD_MAP = {
        "olt_name": "olt__name",
        "isp_name": "isp__name",
        "lco_name": "lco__name",
    }

    def post(self, request):
        selected_fields = request.data.get("fields", [])
        mandatory_fields = ["full_name", "address", "phone"]
        all_fields = list(set(mandatory_fields + selected_fields))

        valid_fields = [f.name for f in Customer._meta.fields]
        for field in all_fields:
            if field not in valid_fields and field not in self.FIELD_MAP:
                return Response({"error": f"Invalid field: {field}"}, status=400)

        # Filters
        filters = request.data.get("filters", {})
        filters = {k: v for k, v in filters.items() if v not in [None, ""]}

        # Search term
        search_term = request.data.get("search", "").strip()

        # Build queryset
        queryset = Customer.objects.all()

        if filters:
            queryset = queryset.filter(**filters)

        if search_term:
            queryset = queryset.filter(
                Q(full_name__icontains=search_term)
                | Q(phone__icontains=search_term)
                | Q(address__icontains=search_term)
                | Q(username__icontains=search_term)
            )

        # ORM field resolution
        resolved_fields = [self.FIELD_MAP.get(f, f) for f in all_fields]

        queryset = queryset.values(*resolved_fields).iterator(chunk_size=2000)

        # Excel generation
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
        response["Content-Disposition"] = 'attachment; filename="customer_report.xlsx"'
        return response



from datetime import timedelta

from django.utils import timezone
from django.db.models import Count, Q

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from customers.models import Customer
from lcos.models import LCO
from network.models import OLT, ISP, Switch
from tickets.models import Ticket


class DashboardCountsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        today = timezone.now().date()
        five_days_from_now = today + timedelta(days=5)

        # ISP-wise customer counts
        isp_wise_customers = ISP.objects.annotate(
            total_customers=Count('customer'),
            active_customers=Count(
                'customer',
                filter=Q(customer__expiry_date__gte=today)
            ),
            inactive_customers=Count(
                'customer',
                filter=Q(customer__expiry_date__lt=today)
            )
        ).values(
            'id',
            'name',
            'unique_id',
            'total_customers',
            'active_customers',
            'inactive_customers'
        )

        # Global customer counts
        customers = Customer.objects.all()

        data = {
            # Overall customer counts
            "total_customers": customers.count(),

            "active_customers": customers.filter(
                expiry_date__gte=today
            ).count(),

            "inactive_customers": customers.filter(
                expiry_date__lt=today
            ).count(),

            # Customers whose plans are expiring within the next 5 days
            "expired_plan_customers": customers.filter(
                expiry_date__range=(today, five_days_from_now)
            ).order_by('expiry_date').count(),

            # Other dashboard counts
            "total_lcos": LCO.objects.count(),
            "total_olts": OLT.objects.count(),
            "total_isps": ISP.objects.count(),
            "total_switches": Switch.objects.count(),
            "total_tickets": Ticket.objects.filter(
                status="open"
            ).count(),

            # ISP-wise customer breakdown
            "isp_wise_customers": list(isp_wise_customers),
        }

        return Response(data)








# LCO VIEW FOR LISTING CUSTMERS UNDER THAT LCO

class LCOCustomerSearchListView(generics.ListAPIView):
    serializer_class = CustomerSerializer
    permission_classes = [IsAuthenticated, IsLCO]
    pagination_class = StandardResultsSetPagination
    filter_backends = [filters.SearchFilter, DjangoFilterBackend]
    search_fields = [
        'full_name', 'phone', 'email', 'mac_id', 'ont_number', 'address',
        'v_lan', 'kseb_post', 'port', 'plan','username'
    ]
    filterset_fields = ['olt', 'isp']  

    def get_queryset(self):
        return Customer.objects.filter(lco__user=self.request.user).order_by('-last_updated')

from datetime import timedelta

class CustomersExpiringSoonFilteredView(generics.ListAPIView):

    permission_classes = [IsAuthenticated]

    serializer_class = CustomerSerializer

    pagination_class = StandardResultsSetPagination

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter
    ]

    search_fields = [
        "full_name",
        "phone",
        "plan",
        "username"
    ]

    def get_queryset(self):

        user = self.request.user

        queryset = Customer.objects.all().order_by(
            "expiry_date"
        )

        # -----------------------------
        # Query Params
        # -----------------------------
        lco = self.request.GET.get("lco")
        isp = self.request.GET.get("isp")

        from_date = self.request.GET.get(
            "from_date"
        )

        to_date = self.request.GET.get(
            "to_date"
        )

        # -----------------------------
        # Default Expiring in 5 days
        # -----------------------------
        if not from_date and not to_date:

            today = timezone.now().date()

            five_days_from_now = (
                today + timedelta(days=5)
            )

            queryset = queryset.filter(
                expiry_date__range=(
                    today,
                    five_days_from_now
                )
            )

        # -----------------------------
        # Custom Date Range
        # -----------------------------
        if from_date and to_date:

            queryset = queryset.filter(
                expiry_date__range=[
                    from_date,
                    to_date
                ]
            )

        elif from_date:

            queryset = queryset.filter(
                expiry_date__gte=from_date
            )

        elif to_date:

            queryset = queryset.filter(
                expiry_date__lte=to_date
            )

        # -----------------------------
        # LCO Filter
        # -----------------------------
        if lco:

            queryset = queryset.filter(
                lco_id=lco
            )

        # -----------------------------
        # ISP Filter
        # -----------------------------
        if isp:

            queryset = queryset.filter(
                isp_id=isp
            )

        # -----------------------------
        # Super Admin
        # -----------------------------
        if user.is_super_admin:

            return queryset

        # -----------------------------
        # LCO User
        # -----------------------------
        if hasattr(user, "lco_profile"):

            return queryset.filter(
                lco=user.lco_profile
            )

        return Customer.objects.none()

    def list(self, request, *args, **kwargs):

        if request.GET.get("download") == "true":

            queryset = self.filter_queryset(
                self.get_queryset()
            )

            serializer = self.get_serializer(
                queryset,
                many=True
            )

            return Response(serializer.data)

        response = super().list(
            request,
            *args,
            **kwargs
        )

        response.data["is_super_admin"] = (
            request.user.is_super_admin
        )

        return response


from rest_framework.permissions import AllowAny


class CustomerSignalListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        limit = int(request.query_params.get("limit", 5000))  # default 5k
        offset = int(request.query_params.get("offset", 0))

        queryset = Customer.objects.exclude(ont_number__isnull=True)\
                                   .exclude(ont_number="")\
                                   .values("id", "ont_number", "signal")[offset:offset+limit]

        return Response({
            "count": Customer.objects.count(),
            "limit": limit,
            "offset": offset,
            "results": list(queryset)
        })
    

# BATCH WISE SIGNALS

from django.db import transaction
from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from customers.models import (
    Customer,
    SignalBatch
)

from customers.serializers import (
    SignalBatchSerializer
)

from customers.permissions import (
    IsSignalServer
)



from django.db import transaction
from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from customers.models import (
    Customer,
    SignalBatch
)

from customers.serializers import (
    SignalBatchSerializer
)

from customers.permissions import (
    IsSignalServer
)
def has_valid_value(value):
    """
    Return False for None, empty strings, whitespace,
    and string representations of null.
    Preserve valid numeric values including 0.
    """
    if value is None:
        return False

    if isinstance(value, str):
        value = value.strip()

        if value.lower() in ("", "none", "null", "nan"):
            return False

    return True

class SignalBatchAPIView(APIView):

    authentication_classes = []
    permission_classes = [IsSignalServer]

    def post(self, request):

        # ============================================
        # VALIDATE REQUEST
        # ============================================

        serializer = SignalBatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        batch_id = serializer.validated_data["batch_id"]
        batch_number = serializer.validated_data["batch_number"]
        signals = serializer.validated_data["signals"]

        batch = None

        try:

            # ========================================
            # CREATE SERIAL MAP
            # ========================================

            customer_map = {}

            for item in signals:

                serial = item.get("serial_number")

                if not serial:
                    continue

                serial = str(serial).strip()
                customer_map[serial] = item

            incoming_serials = set(customer_map.keys())

            # ========================================
            # GET OR CREATE BATCH
            # ========================================

            with transaction.atomic():

                batch, created = SignalBatch.objects.get_or_create(
                    batch_id=batch_id,
                    defaults={
                        "batch_number": batch_number,
                        "record_count": len(signals),
                        "status": "PROCESSING"
                    }
                )

                if not created:

                    batch.batch_number = batch_number
                    batch.record_count = len(signals)
                    batch.status = "PROCESSING"
                    batch.error_message = None

                    batch.save(
                        update_fields=[
                            "batch_number",
                            "record_count",
                            "status",
                            "error_message"
                        ]
                    )

            # ========================================
            # FIND MISSING SERIALS
            # ========================================

            existing_serials = set(
                Customer.objects.filter(
                    ont_number__in=incoming_serials
                ).values_list("ont_number", flat=True)
            )

            normalized_existing_serials = {
                str(serial).strip()
                for serial in existing_serials
                if serial
            }

            missing_serials = sorted(
                incoming_serials - normalized_existing_serials
            )

            print(f"Batch ID: {batch_id}")
            print(f"Incoming serials: {len(incoming_serials)}")
            print(f"Matching customers: {len(normalized_existing_serials)}")
            print(f"Missing serials: {len(missing_serials)}")

            if missing_serials:
                print("Serial numbers not found in Django:")
                for serial in missing_serials:
                    print(f"   {serial}")

            # ========================================
            # GET CUSTOMERS
            # ========================================

            customers = Customer.objects.filter(
                ont_number__in=incoming_serials
            )

            update_list = []
            sync_time = timezone.now()

            # ========================================
            # PREPARE CUSTOMER UPDATES
            # ========================================

            for customer in customers:

                serial = str(customer.ont_number).strip()
                data = customer_map.get(serial)

                if not data:
                    continue

                # RX POWER
                signal = data.get("rx_power")

                if has_valid_value(signal):
                    customer.signal = str(signal).strip()

                # TX POWER
                tx_power = data.get("tx_power")

                if has_valid_value(tx_power):
                    customer.tx_power = tx_power

                # PORT
                port = data.get("port")

                if has_valid_value(port):
                    customer.port = str(port).strip()

                # WAN MAC / ONU MAC FALLBACK
                wan_mac = data.get("wan_mac_address")
                onu_mac = data.get("mac_address")

                if has_valid_value(wan_mac):
                    customer.mac_id = str(wan_mac).strip()

                elif has_valid_value(onu_mac):
                    customer.mac_id = str(onu_mac).strip()

                # VLAN
                vlan_id = data.get("vlan_id")

                if has_valid_value(vlan_id):
                    customer.v_lan = str(vlan_id).strip()

                # DISTANCE
                distance = data.get("distance")

                if has_valid_value(distance):
                    customer.distance = distance

                # LAST UPDATED
                customer.last_updated = sync_time

                update_list.append(customer)

            # ========================================
            # UPDATE CUSTOMERS + MARK BATCH
            # ========================================

            with transaction.atomic():

                for i in range(0, len(update_list), 1000):

                    chunk = update_list[i:i + 1000]

                    Customer.objects.bulk_update(
                        chunk,
                        [
                            "signal",
                            "tx_power",
                            "port",
                            "mac_id",
                            "v_lan",
                            "distance",
                            "last_updated"
                        ],
                        batch_size=1000
                    )

                batch.status = "PROCESSED"
                batch.processed_at = timezone.now()
                batch.error_message = None

                batch.save(
                    update_fields=[
                        "status",
                        "processed_at",
                        "error_message"
                    ]
                )

            # ========================================
            # SUCCESS RESPONSE
            # ========================================

            return Response({

                "status": "success",
                "batch_id": batch_id,
                "batch_number": batch_number,
                "received": len(signals),
                "matched_customers": len(update_list),
                "updated": len(update_list),
                "missing_serials": missing_serials,
                "missing_count": len(missing_serials),

            }, status=status.HTTP_200_OK)

        except Exception as e:

            if batch:

                try:
                    batch.status = "FAILED"
                    batch.error_message = str(e)

                    batch.save(
                        update_fields=[
                            "status",
                            "error_message"
                        ]
                    )

                except Exception:
                    pass

            print(f"Signal batch processing failed: {str(e)}")

            return Response({

                "status": "failed",
                "batch_id": batch_id,
                "error": str(e)

            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
