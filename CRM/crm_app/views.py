from django.http import HttpResponse
from django.utils import timezone
from datetime import timedelta
from rest_framework import status
from rest_framework.generics import get_object_or_404
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet
from rest_framework.response import Response
from rest_framework.decorators import action
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.filters import SearchFilter, OrderingFilter
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.exceptions import PermissionDenied, MethodNotAllowed
from tablib import Dataset
from rest_framework import mixins, viewsets
from django.db.models import Q, Prefetch

from CRM.permissions import IsSalesRep, IsManager
from auth_app.models import UserRole, User
from .models import (
    Company,
    Contact,
    Product,
    Deal,
    Pipeline,
    PipelineStage,
    DealStatus,
    Activity,
    Notification,
    ActivityScript,
    Archive,
    Note,
)
from .serializers import (
    CompanySerializer,
    ContactSerializer,
    ProductSerializer,
    PipelineSerializer,
    DealSerializer,
    ChangeStageSerializer,
    DealStageHistorySerializer,
    ActivitySerializer,
    ActivityLogSerializer,
    NotificationSerializer,
    ActivityScriptSerializer,
    ArchiveSerializer,
    NoteSerializer,
)
from .filters import (
    ContactFilter,
    CompanyFilter,
    DealFilter,
    ActivityFilter,
    ActivityScriptFilter,
    ArchiveFilter,
    NoteFilter,
)
from .resources import ContactResource, ContactReportResource, DealReportResource, ActivityReportResource
from .tasks import send_data_archiving_notification


class CompanyViewSet(ModelViewSet):
    """
        Управління компаніями.

        **Фільтрація:**
        - `industry` — фільтр за галуззю
        - `assigned_to` — фільтр за відповідальним

        **Пошук:** `?search=<name>`, `?search=<industry>`, `?search=<email>`, `?search=<website>`

        **Сортування:** `?ordering=name`, `?ordering=industry`, `?ordering=-created_at`

        **Створення:**
        - `created_by` встановлюється автоматично як поточний користувач
        """
    serializer_class = CompanySerializer
    permission_classes = [IsSalesRep]
    queryset = Company.objects.all()

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = CompanyFilter
    search_fields = [
        "name",
        "industry",
        "email",
        "website",
    ]
    ordering_fields = [
        "name",
        "industry",
        "created_at",
    ]

    def perform_create(self, serializer):
        """
                При створенні компанії `created_by` встановлюється автоматично
                як поточний користувач.
                """
        serializer.save(created_by=self.request.user)

    @action(detail=True, methods=["post"], url_path="add-contact")
    def add_contact(self, request, pk=None):
        """
                Додає контакт до компанії.

                **Обмеження:**
                - Контакт вже доданий до цієї компанії → 400
                - Контакт вже доданий до іншої компанії → 400
                """
        company = self.get_object()
        contact_id = request.data.get("contact")
        contact_obj = get_object_or_404(Contact, id=contact_id)

        if contact_obj.company == company:
            return Response({"detail": "Контакт вже доданий до цієї компанії."}, status=400)

        if contact_obj.company is not None:
            return Response({"detail": "Контакт вже доданий до іншої компанії."}, status=400)

        contact_obj.company = company
        contact_obj.save()
        return Response({"detail": "Контакт додано."})

    @action(detail=True, methods=["post"], url_path="remove-contact")
    def remove_contact(self, request, pk=None):
        """
                Видаляє контакт з компанії.

                **Обмеження:**
                - Контакт не належить до цієї компанії → 400
                """
        company = self.get_object()
        contact_id = request.data.get("contact")
        contact_obj = get_object_or_404(Contact, id=contact_id)

        if contact_obj.company != company:
            return Response({"detail": "Контакт не належить до цієї компанії."}, status=400)

        contact_obj.company = None
        contact_obj.save()
        return Response({"detail": "Контакт видалено."})


class ContactViewSet(ModelViewSet):
    """
        Управління контактами.

        **Фільтрація:**
        - `status` — фільтр за статусом контакту
        - `lead_source` — фільтр за джерелом ліда
        - `assigned_to` — фільтр за відповідальним
        - `company` — фільтр за компанією

        **Пошук:** `?search=<first_name>`, `?search=<last_name>`, `?search=<email>`,
        `?search=<phone>`, `?search=<city>`, `?search=<status>`

        **Сортування:** `?ordering=first_name`, `?ordering=last_name`, `?ordering=-created_at`

        **Створення:**
        - `created_by` встановлюється автоматично як поточний користувач
        """
    serializer_class = ContactSerializer
    permission_classes = [IsSalesRep]
    queryset = Contact.objects.all()

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = ContactFilter
    search_fields = [
        "first_name",
        "last_name",
        "email",
        "phone",
        "city",
        "status"
    ]
    # sorting
    ordering_fields = [
        "first_name",
        "last_name",
        "created_at",
    ]

    def perform_create(self, serializer):
        """
                При створенні контакту `created_by` встановлюється автоматично
                як поточний користувач.
                """
        serializer.save(created_by=self.request.user)


class ContactImportView(APIView):
    """
        Імпорт контактів з CSV файлу.

        **Формат запиту:** `multipart/form-data`

        **Параметри:**
        - `file` — CSV файл з контактами (обов'язковий)

        **Формат CSV:**
            first_name,last_name,email,phone,city,status,lead_source
            Іванна,Коваль,ivanna@test.com,+380501234567,Lviv,lead,instagram

    **Поведінка:**
    - Спочатку виконується перевірка файлу без збереження (`dry_run`)
    - Якщо є помилки — повертає 400 з описом помилок
    - Якщо файл валідний — імпортує дані в БД
    - Якщо контакт з таким email вже існує — оновлює його
    - `created_by` встановлюється автоматично як поточний користувач

    **Відповідь:**
```json
    {
        "created": 5,
        "updated": 2,
        "skipped": 1
    }
```

    **Помилки:**
    - файл не передано → 400
    - файл містить невалідні дані → 400
    """
    permission_classes = [IsSalesRep]
    parser_classes = [MultiPartParser]

    def post(self, request):
        file = request.FILES.get("file")
        if not file:
            return Response({"detail": "Файл не надано."}, status=400)

        resource = ContactResource()
        resource.created_by = request.user

        dataset = Dataset()
        dataset.load(file.read().decode("utf-8"), format="csv")

        result = resource.import_data(dataset, dry_run=True)

        if result.has_errors():
            return Response({"detail": "Помилки в файлі.", "errors": str(result)}, status=400)

        resource.import_data(dataset, dry_run=False)
        return Response({
            "created": result.totals["new"],
            "updated": result.totals["update"],
            "skipped": result.totals["skip"],
        })


class ContactExportView(APIView):
    """
        Експорт контактів у CSV або Excel файл.

        **Параметри запиту:**
        - `file_format` — формат файлу: `csv` (за замовчуванням) або `excel`
        - `created_by` — фільтр за автором контакту (UUID користувача)
        - `status` — фільтр за статусом контакту

        **Приклади:**
        GET /api/contacts-export/                              → всі контакти у CSV
        GET /api/contacts-export/?file_format=excel            → всі контакти у Excel
        GET /api/contacts-export/?status=lead&file_format=csv  → leads у CSV

    **Відповідь:** файл для завантаження
    - CSV — `text/csv`
    - Excel — `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`
    """

    permission_classes = [IsSalesRep]

    def get(self, request):
        user = self.request.user

        export_format = request.query_params.get("file_format", "csv")

        queryset = Contact.objects.all()

        created_by = request.query_params.get("created_by")
        if created_by:
            queryset = queryset.filter(created_by=created_by)

        status = request.query_params.get("status")
        if status:
            queryset = queryset.filter(status=status)

        # експорт
        resource = ContactResource()
        dataset = resource.export(queryset)

        if export_format == "excel":
            content = dataset.xlsx
            content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            filename = "contacts.xlsx"
        else:
            content = dataset.csv.encode("utf-8")
            content_type = "text/csv"
            filename = "contacts.csv"

        response = HttpResponse(content, content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class ProductViewSet(ModelViewSet):
    """
        Управління продуктами.

        **Доступ:**
        - Sales Rep і вище — перегляд списку та деталей продукту
        - Manager і вище — створення, оновлення, видалення

        **Примітка:**
        - Sales Rep не бачить поле `teams` при перегляді продукту
        """
    serializer_class = ProductSerializer
    queryset = Product.objects.all()

    def get_permissions(self):
        if self.action in [
            "list",  # GET
            "retrieve",  # GET id
        ]:
            return [IsSalesRep()]
        return [IsManager()]


class PipelineViewSet(ModelViewSet):
    """
        Управління pipeline.

        **Доступ:**
        - Admin — всі pipeline
        - Manager — pipeline своєї команди
        - Sales Rep — тільки свої pipeline

        **Фільтрація:**
        - `display_archived=true` — включити архівовані pipeline (за замовчуванням не показуються)

        **Створення:**
        - якщо `assigned_to` не передано — встановлюється автоматично як поточний користувач
        - `product` — обов'язкове при створенні, не може бути змінене після створення
        """
    serializer_class = PipelineSerializer
    permission_classes = [IsSalesRep]

    def get_queryset(self):
        """
                Повертає queryset залежно від ролі користувача.
                Архівовані pipeline не включаються якщо не передано `display_archived=true`.
        """

        user = self.request.user
        display_archived = self.request.query_params.get("display_archived", "false")

        if user.role == UserRole.ADMIN:
            queryset = Pipeline.objects.all()
            if display_archived.lower() != "true":
                queryset = queryset.filter(archived__isnull=True)
            return queryset
        if user.role == UserRole.MANAGER:
            queryset = Pipeline.objects.filter(assigned_to__team=user.team)
            if display_archived.lower() != "true":
                queryset = queryset.filter(archived__isnull=True)
            return queryset
        if user.role == UserRole.SALES_REP:
            queryset = Pipeline.objects.filter(assigned_to=user)
            if display_archived.lower() != "true":
                queryset = queryset.filter(archived__isnull=True)
            return queryset

        return Pipeline.objects.none()

    def perform_create(self, serializer):
        """
                При створенні pipeline якщо `assigned_to` не передано —
                встановлюється автоматично як поточний користувач.
        """
        assigned_to = serializer.validated_data.get("assigned_to")

        if assigned_to:
            serializer.save()
        else:
            serializer.save(assigned_to=self.request.user)

    def perform_update(self, serializer):
        """
        Передає `_changed_by` в signal для логування змін в ActivityLog.
        Потрібно при зміні assigned_to
        """
        serializer.instance._changed_by = self.request.user
        serializer.save()


class DealViewSet(ModelViewSet):
    """
    Управління угодами.

    **Доступ:**
    - Admin — всі угоди
    - Manager — угоди своєї команди
    - Sales Rep — тільки свої угоди

    **Фільтрація:**
    - `status` — фільтр за статусом
    - `stage` — фільтр за етапом
    - `amount`, `amount_min`, `amount_max` — фільтр за сумою
    - `assigned_to` — фільтр за відповідальним
    - `pipeline` — фільтр за pipeline
    - `expected_close_date` — фільтр за датою закриття
    - `display_archived=true` — включити архівовані угоди (за замовчуванням не показуються)

    **Пошук:** `?search=<name>`

    **Сортування:** `?ordering=name`, `?ordering=-amount`, `?ordering=expected_close_date`, `?ordering=created_at`

    **Створення:**
    - `product` встановлюється автоматично з pipeline
    - `assigned_to` встановлюється автоматично з pipeline
    """
    serializer_class = DealSerializer
    permission_classes = [IsSalesRep]

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = DealFilter
    search_fields = [
        "name",
    ]
    # sorting
    ordering_fields = [
        "name",
        "expected_close_date",
        "amount",
        "created_at",
    ]

    def get_queryset(self):
        """
        Повертає queryset залежно від ролі користувача.
        Архівовані угоди не включаються якщо не передано `display_archived=true`.
        """

        user = self.request.user
        display_archived = self.request.query_params.get("display_archived", "false")

        if user.role == UserRole.ADMIN:
            queryset = Deal.objects.all()
            if display_archived.lower() != "true":
                queryset = queryset.filter(archived__isnull=True)
            return queryset
        if user.role == UserRole.MANAGER:
            queryset = Deal.objects.filter(assigned_to__team=user.team)
            if display_archived.lower() != "true":
                queryset = queryset.filter(archived__isnull=True)
            return queryset
        if user.role == UserRole.SALES_REP:
            queryset = Deal.objects.filter(assigned_to=user)
            if display_archived.lower() != "true":
                queryset = queryset.filter(archived__isnull=True)
            return queryset

        return Deal.objects.none()

    def perform_create(self, serializer):
        """
        При створенні угоди `product` і `assigned_to` встановлюються автоматично
        з pipeline до якої належить угода.
        """
        pipeline = serializer.validated_data.get('pipeline')

        # щоб product угоди був той, що і в pipeline, до якої вона належить
        product = pipeline.product

        # щоб угода належала користувачеві, якому належить pipeline
        assigned_to = pipeline.assigned_to

        serializer.save(assigned_to=assigned_to, product=product)

    def perform_update(self, serializer):
        """
        Передає `_changed_by` в signal для логування змін в ActivityLog.
        Потрібно при зміні assigned_to
        """
        serializer.instance._changed_by = self.request.user
        serializer.save()

    @action(detail=True, methods=["post"], url_path="change-stage")
    def change_stage(self, request, pk=None):
        """
            Змінює stage угоди.

            **Обмеження:**
            - Неможливо змінити stage завершеної угоди (`closed_at` не None)
            - Неможливо змінити stage угоди на паузі (`status=ON_HOLD`)
            - Якщо переданий stage збігається з поточним — зміни не вносяться

            **Автоматичні зміни:**
            - `status` встановлюється автоматично залежно від нового stage:
                - `NEW_LEAD` → `NEW`
                - `CLOSED_WON` / `CLOSED_LOST` → `CLOSED`
                - решта → `IN_PROGRESS`
            - `closed_at` встановлюється автоматично при `CLOSED_WON` або `CLOSED_LOST`
            """
        deal = self.get_object()

        if deal.closed_at:
            return Response({"detail": "Неможливо змінити stage завершеної угоди."}, status=400)

        if deal.status == DealStatus.ON_HOLD:
            return Response({"detail": "Неможливо змінити stage. Угода на паузі."}, status=400)

        # перевірка чи stage є в PipelineStage
        serializer = ChangeStageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        new_stage = serializer.validated_data["stage"]

        if deal.stage == new_stage:
            # якщо stage не змінився - не буде внесено змін до бд і не спрацює signal log_stage_change
            serializer = self.get_serializer(deal)
            return Response(serializer.data)

        deal.stage = new_stage

        if new_stage in (PipelineStage.CLOSED_WON, PipelineStage.CLOSED_LOST):
            deal.closed_at = timezone.now()

        # змінюємо статус угоди, відповідно до нового stage
        if new_stage == PipelineStage.NEW_LEAD:
            deal.status = DealStatus.NEW
        elif new_stage in (PipelineStage.CLOSED_WON, PipelineStage.CLOSED_LOST):
            deal.status = DealStatus.CLOSED
        else:
            deal.status = DealStatus.IN_PROGRESS

        deal._changed_by = request.user  # for signal log_stage_change
        # при збереженні спрацює signal
        deal.save()

        # повертає оновлений об'єкт
        serializer = self.get_serializer(deal)
        return Response(serializer.data)

    @action(detail=True, methods=["post"], url_path="hold")
    def hold(self, request, pk=None):
        """
            Ставить угоду на паузу або знімає з паузи.

            **Обмеження:**
            - Неможливо змінити статус завершеної угоди (`closed_at` не None)

            **Поведінка:**
            - Якщо угода активна → ставить на паузу (`status=ON_HOLD`):
                - скасовує всі ненадіслані сповіщення по активностях угоди
            - Якщо угода на паузі → знімає з паузи:
                - `status` встановлюється відповідно до поточного stage
                - відновлює сповіщення для незавершених і непрострочених активностей
            """
        deal = self.get_object()

        if deal.closed_at:
            return Response({"detail": "Неможливо змінити статус завершеної угоди."}, status=400)

        if deal.status == DealStatus.ON_HOLD:
            # якщо угода була на паузі - знімаємо з паузи
            if deal.stage == PipelineStage.NEW_LEAD:
                deal.status = DealStatus.NEW
            else:
                deal.status = DealStatus.IN_PROGRESS

            # відновлюємо сповіщення по угоді
            # якщо активність не завершена і не є простроченою
            now = timezone.now()
            for activity in deal.activities.filter(completed_at__isnull=True, due_date__gt=now + timedelta(minutes=1)):
                if activity.due_date <= now + timedelta(hours=1):
                    notify_at = now + timedelta(minutes=1)
                else:
                    notify_at = activity.due_date - timedelta(hours=1)

                Notification.objects.create(
                    notify_at=notify_at,
                    recipient=activity.assigned_to,
                    activity=activity
                )
        else:
            # якщо угода була активною - ставимо на паузу
            deal.status = DealStatus.ON_HOLD

            # скасовуємо сповіщення по угоді, якщо сповіщення ще не було надіслано
            notifications = Notification.objects.filter(activity__in=deal.activities.all(), sent_at__isnull=True)
            for notification in notifications:
                notification.delete()

        deal.save()

        # повертає оновлений об'єкт
        serializer = self.get_serializer(deal)
        return Response(serializer.data)

    @action(detail=True, methods=["get"], url_path="stage-history")
    def stage_history(self, request, pk=None):
        """
            Повертає історію змін stage угоди у зворотному хронологічному порядку.
            """
        deal = self.get_object()
        history = deal.stage_history.all().order_by("-changed_at")
        serializer = DealStageHistorySerializer(history, many=True)
        return Response(serializer.data)


class ActivityViewSet(ModelViewSet):
    """
        Управління активностями (дзвінки, зустрічі, завдання тощо).

        **Доступ:**
        - Admin — всі активності
        - Manager — активності своєї команди
        - Sales Rep — тільки свої активності

        **Фільтрація:**
        - `activity_type` — фільтр за типом активності
        - `completed_at` — фільтр за датою завершення
        - `due_date` — фільтр за датою дедлайну
        - `assigned_to` — фільтр за відповідальним
        - `display_archived=true` — включити архівовані активності (за замовчуванням не показуються)

        **Пошук:** `?search=<title>` або `?search=<activity_type>`

        **Сортування:** `?ordering=title`, `?ordering=-due_date`, `?ordering=created_at`, `?ordering=completed_at`

        **Створення:**
        - `contact` встановлюється автоматично з deal
        - `assigned_to` — Admin і Manager можуть вказати явно, Sales Rep не може
        - Manager може призначити активність тільки для членів своєї команди
        """
    serializer_class = ActivitySerializer
    permission_classes = [IsSalesRep]

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = ActivityFilter
    search_fields = [
        "title",
        'activity_type',
    ]
    # sorting
    ordering_fields = [
        "title",
        "created_at",
        "due_date",
        "completed_at",
    ]

    def get_queryset(self):
        """
                Повертає queryset залежно від ролі користувача.
                Архівовані активності не включаються якщо не передано `display_archived=true`.
                """

        user = self.request.user
        display_archived = self.request.query_params.get("display_archived", "false")

        if user.role == UserRole.ADMIN:
            queryset = Activity.objects.all()
            if display_archived.lower() != "true":
                queryset = queryset.filter(archived__isnull=True)
            return queryset
        if user.role == UserRole.MANAGER:
            queryset = Activity.objects.filter(assigned_to__team=user.team)
            if display_archived.lower() != "true":
                queryset = queryset.filter(archived__isnull=True)
            return queryset
        if user.role == UserRole.SALES_REP:
            queryset = Activity.objects.filter(assigned_to=user)
            if display_archived.lower() != "true":
                queryset = queryset.filter(archived__isnull=True)
            return queryset

        return Activity.objects.none()

    def perform_create(self, serializer):
        """
                При створенні активності:
                - `contact` встановлюється автоматично з deal
                - якщо `assigned_to` не передано — встановлюється поточний користувач
                - Manager може призначити активність тільки для членів своєї команди,
                  інакше повертається 403
                """
        # автоматичне заповнення поля contact, відповідно до deal
        deal_id = self.request.data.get("deal")
        # не перевіряю чи deal_id існує, бо помилка повернеться швидше
        deal = Deal.objects.get(id=deal_id)
        contact = deal.contact

        # дозволяє Manager і Admin вказувати assigned_to при створенні
        # для SALES_REP заборонено передавати при створенні assigned_to у serializer
        assigned_to_id = self.request.data.get("assigned_to")
        user = self.request.user

        if assigned_to_id:
            assigned_to = User.objects.get(id=assigned_to_id)
            if user.role == UserRole.ADMIN:
                serializer.save(assigned_to=assigned_to, contact=contact)
            elif user.team == assigned_to.team:
                # Manager може створити активність тільки для Sales Rep своєї команди
                serializer.save(assigned_to=assigned_to, contact=contact)
            else:
                raise PermissionDenied("You can create activities only for members of your own team.")

        else:
            # якщо не вказано assigned_to при створенні
            serializer.save(assigned_to=user, contact=contact)

    def perform_update(self, serializer):
        """
                Передає `_changed_by` в signal для логування змін в ActivityLog.
                """
        # для передавання _changed_by у signal (ActivityLog)
        serializer.instance._changed_by = self.request.user
        serializer.save()

    @action(detail=True, methods=["post"], url_path="mark-as-completed")
    def mark_as_completed(self, request, pk=None):
        """
                Позначає активність як завершену.

                Встановлює `completed_at` на поточний час.
                Якщо активність вже завершена — повертає 204 без змін.
                """
        activity = self.get_object()

        if activity.completed_at is None:
            activity._changed_by = request.user
            activity.completed_at = timezone.now()
            activity.save(update_fields=["completed_at"])

        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["get"], url_path="activity-log")
    def activity_log(self, request, pk=None):
        """
                Повертає історію змін активності у зворотному хронологічному порядку.
                """
        activity = self.get_object()
        activity_log = activity.activity_log.all().order_by("-timestamp")
        serializer = ActivityLogSerializer(activity_log, many=True)
        return Response(serializer.data)


class NotificationViewSet(ModelViewSet):
    """
        Управління сповіщеннями користувача.

        **Доступ:** тільки власні сповіщення поточного користувача.

        **Обмеження:**
        - POST, PUT, PATCH — недоступні (сповіщення створюються автоматично системою)
        - Повертаються тільки надіслані сповіщення (`sent_at` не None)

        **Сортування:** `?ordering=notify_at`, `?ordering=-sent_at`, `?ordering=read_at`
        """
    serializer_class = NotificationSerializer
    permission_classes = [IsSalesRep]

    filter_backends = [OrderingFilter]
    # sorting
    ordering_fields = [
        "notify_at",
        "sent_at",
        "read_at",
    ]

    def get_queryset(self):
        """
                Повертає тільки надіслані сповіщення поточного користувача.
                Ненадіслані сповіщення не показуються.
                """
        user = self.request.user

        return Notification.objects.filter(recipient=user, sent_at__isnull=False)

    def create(self, request, *args, **kwargs):
        raise MethodNotAllowed("POST")

    def update(self, request, *args, **kwargs):
        raise MethodNotAllowed("PUT")

    def partial_update(self, request, *args, **kwargs):
        raise MethodNotAllowed("PATCH")

    @action(detail=True, methods=["post"], url_path="mark-as-read")
    def mark_as_read(self, request, pk=None):
        """
                Позначає сповіщення як прочитане.

                Встановлює `read_at` на поточний час.
                Якщо сповіщення вже прочитане — повертає 204 без змін.
                """
        notification = self.get_object()

        if notification.read_at is None:
            notification.read_at = timezone.now()
            notification.save(update_fields=["read_at"])

        return Response(status=status.HTTP_204_NO_CONTENT)


class ActivityScriptViewSet(ModelViewSet):
    """
        Управління скриптами активностей.

        **Доступ:**
        - Перегляд (list, retrieve) — всі ролі
        - Створення — всі ролі
        - Оновлення та видалення:
            - Sales Rep — тільки свої скрипти
            - Manager — скрипти членів своєї команди
            - Admin — всі скрипти

        **Фільтрація:**
        - `activity_type` — фільтр за типом активності
        - `stage` — фільтр за етапом pipeline
        - `product` — фільтр за продуктом

        **Пошук:** `?search=<title>`, `?search=<activity_type>`, `?search=<stage>`, `?search=<product>`

        **Сортування:** `?ordering=title`, `?ordering=activity_type`, `?ordering=stage`, `?ordering=product`

        **Створення:**
        - `created_by` встановлюється автоматично як поточний користувач
        - `attachment` — необов'язковий PDF файл
        """
    serializer_class = ActivityScriptSerializer
    permission_classes = [IsSalesRep]

    # для attachment
    parser_classes = [MultiPartParser, FormParser]

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = ActivityScriptFilter
    search_fields = [
        "title",
        'activity_type',
        'stage',
        'product',
    ]
    # sorting
    ordering_fields = [
        "title",
        "activity_type",
        "stage",
        "product",
    ]

    def get_queryset(self):
        user = self.request.user

        if user.role == UserRole.SALES_REP:
            if self.action in ["update", "partial_update", "destroy"]:
                return ActivityScript.objects.filter(created_by=user)
            return ActivityScript.objects.all()
        elif user.role == UserRole.MANAGER:
            if self.action in ["update", "partial_update", "destroy"]:
                return ActivityScript.objects.filter(created_by__team=user.team)
            return ActivityScript.objects.all()
        else:
            return ActivityScript.objects.all()

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class ContactReportView(APIView):
    """
        Звіт по контактах у CSV або Excel файлі.

        **Параметри запиту:**
        - `file_format` — формат файлу: `csv` (за замовчуванням) або `excel`
        - `created_by` — фільтр за автором контакту (UUID користувача)
        - `status` — фільтр за статусом контакту

        **Відповідь:** файл для завантаження з датою і часом експорту в назві
        - CSV — `contacts_report_DD.MM.YYYY_HH-MM.csv`
        - Excel — `contacts_report_DD.MM.YYYY_HH-MM.xlsx`
        """
    permission_classes = [IsSalesRep]

    def get(self, request):
        user = self.request.user

        export_format = request.query_params.get("file_format", "csv")
        queryset = Contact.objects.all()

        created_by = request.query_params.get("created_by")
        if created_by:
            queryset = queryset.filter(created_by=created_by)

        status = request.query_params.get("status")
        if status:
            queryset = queryset.filter(status=status)

        # експорт
        resource = ContactReportResource()
        dataset = resource.export(queryset)
        now = timezone.now().strftime("%d.%m.%Y_%H-%M")

        if export_format == "excel":
            content = dataset.xlsx
            content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            filename = f"contacts_report_{now}.xlsx"
        else:
            content = dataset.csv.encode("utf-8")
            content_type = "text/csv"
            filename = f"contacts_report_{now}.csv"

        response = HttpResponse(content, content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class DealReportView(APIView):
    """
        Звіт по угодах у CSV або Excel файлі.

        **Доступ:**
        - Admin — всі угоди
        - Manager — угоди своєї команди
        - Sales Rep — тільки свої угоди

        **Параметри запиту:**
        - `file_format` — формат файлу: `csv` (за замовчуванням) або `excel`
        - `assigned_to` — фільтр за відповідальним (UUID користувача)
        - `status` — фільтр за статусом угоди

        **Відповідь:** файл для завантаження з датою і часом експорту в назві
        - CSV — `deals_report_DD.MM.YYYY_HH-MM.csv`
        - Excel — `deals_report_DD.MM.YYYY_HH-MM.xlsx`
        """
    permission_classes = [IsSalesRep]

    def get(self, request):
        user = self.request.user

        export_format = request.query_params.get("file_format", "csv")

        if user.role == UserRole.ADMIN:
            queryset = Deal.objects.all()
        elif user.role == UserRole.MANAGER:
            queryset = Deal.objects.filter(assigned_to__team=user.team)
        elif user.role == UserRole.SALES_REP:
            queryset = Deal.objects.filter(assigned_to=user)
        else:
            queryset = Deal.objects.none()

        assigned_to = request.query_params.get("assigned_to")
        if assigned_to:
            queryset = queryset.filter(assigned_to=assigned_to)

        status = request.query_params.get("status")
        if status:
            queryset = queryset.filter(status=status)

        # експорт
        resource = DealReportResource()
        dataset = resource.export(queryset)
        now = timezone.now().strftime("%d.%m.%Y_%H-%M")

        if export_format == "excel":
            content = dataset.xlsx
            content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            filename = f"deals_report_{now}.xlsx"
        else:
            content = dataset.csv.encode("utf-8")
            content_type = "text/csv"
            filename = f"deals_report_{now}.csv"

        response = HttpResponse(content, content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class ActivityReportView(APIView):
    """
        Звіт по активностях у CSV або Excel файлі.

        **Доступ:**
        - Admin — всі активності
        - Manager — активності своєї команди
        - Sales Rep — тільки свої активності

        **Параметри запиту:**
        - `file_format` — формат файлу: `csv` (за замовчуванням) або `excel`
        - `assigned_to` — фільтр за відповідальним (UUID користувача)
        - `status` — фільтр за статусом активності

        **Відповідь:** файл для завантаження з датою і часом експорту в назві
        - CSV — `activities_report_DD.MM.YYYY_HH-MM.csv`
        - Excel — `activities_report_DD.MM.YYYY_HH-MM.xlsx`
        """
    permission_classes = [IsSalesRep]

    def get(self, request):
        user = self.request.user

        export_format = request.query_params.get("file_format", "csv")

        if user.role == UserRole.ADMIN:
            queryset = Activity.objects.all()
        elif user.role == UserRole.MANAGER:
            queryset = Activity.objects.filter(assigned_to__team=user.team)
        elif user.role == UserRole.SALES_REP:
            queryset = Activity.objects.filter(assigned_to=user)
        else:
            queryset = Activity.objects.none()

        assigned_to = request.query_params.get("assigned_to")
        if assigned_to:
            queryset = queryset.filter(assigned_to=assigned_to)

        status = request.query_params.get("status")
        if status:
            queryset = queryset.filter(status=status)

        # експорт
        resource = ActivityReportResource()
        dataset = resource.export(queryset)
        now = timezone.now().strftime("%d.%m.%Y_%H-%M")

        if export_format == "excel":
            content = dataset.xlsx
            content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            filename = f"activities_report_{now}.xlsx"
        else:
            content = dataset.csv.encode("utf-8")
            content_type = "text/csv"
            filename = f"activities_report_{now}.csv"

        response = HttpResponse(content, content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class ArchiveViewSet(
    mixins.ListModelMixin,      # GET /api/archive/
    mixins.RetrieveModelMixin,  # GET /api/archive/{id}/
    mixins.DestroyModelMixin,   # DELETE /api/archive/{id}/
    mixins.CreateModelMixin,    # POST /api/archive/
    viewsets.GenericViewSet,
):
    """
        Управління архівами.

        **Доступні методи:** GET (list, retrieve), POST (create), DELETE

        **Доступ:**
        - Admin — всі архіви
        - Manager — архіви що містять дані своєї команди
        - Sales Rep — архіви що містять свої дані

        **Примітка:** Manager і Sales Rep бачать тільки свої дані всередині архіву
        (відфільтровані pipelines, deals, activities)

        **Фільтрація:**
        - `archiving_type` — фільтр за типом архівації
        - `timestamp` — фільтр за датою архівації
        - `archived_by` — фільтр за автором архівації

        **Сортування:** `?ordering=archiving_type`, `?ordering=-timestamp`, `?ordering=archived_by`

        **Створення:**
        - `archived_by` встановлюється автоматично як поточний користувач
            (якщо архівація автоматична, то `archived_by` встановлюється як None)
        - Передаються списки id для архівації: `pipelines`, `deals`, `activities`
        - Вже заархівовані об'єкти ігноруються
        - При архівації pipeline автоматично архівуються всі його deals і activities
        - Notification для архівованих activities видаляються
        - При архівації deal автоматично архівуються всі його activities
        - Після архівації надсилаються сповіщення всім причетним користувачам

        **Видалення:**
        - Manager не може видалити архів, що містить дані користувачів з іншої команди → 403
        - Sales Rep не може видалити архів що містить дані інших користувачів → 403

        **Розархівація** (`POST /api/archive/unarchive/`):
        - Передаються списки id для розархівації: `pipelines`, `deals`, `activities`
        - Вже розархівовані об'єкти ігноруються
        - При розархівації pipeline автоматично розархівовуються пов'язані deals і activities
        - При розархівації deal автоматично розархівовуються пов'язані activities
        - Notification для розархівованих activities відновлюються
        - Користувач може розархівувати тільки свої дані
        """

    serializer_class = ArchiveSerializer
    permission_classes = [IsSalesRep]

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = ArchiveFilter
    search_fields = [
        "archiving_type",
        'timestamp',
        'archived_by',
    ]
    # sorting
    ordering_fields = [
        "archiving_type",
        'timestamp',
        'archived_by',
    ]

    def get_queryset(self):
        """
                Повертає queryset залежно від ролі користувача.
                Manager і Sales Rep бачать тільки відфільтровані дані всередині архіву.
                """

        user = self.request.user

        if user.role == UserRole.ADMIN:
            return Archive.objects.all()
        elif user.role == UserRole.MANAGER:
            return Archive.objects.filter(
                Q(deals__assigned_to__team=user.team) |
                Q(activities__assigned_to__team=user.team) |
                Q(pipelines__assigned_to__team=user.team) |
                Q(archived_by__team=user.team)
            ).prefetch_related(
                Prefetch(
                    "deals",
                    queryset=Deal.objects.filter(assigned_to__team=user.team),
                ),
                Prefetch(
                    "activities",
                    queryset=Activity.objects.filter(assigned_to__team=user.team),
                ),
                Prefetch(
                    "pipelines",
                    queryset=Pipeline.objects.filter(assigned_to__team=user.team),
                ),
            ).distinct()
        elif user.role == UserRole.SALES_REP:
            return Archive.objects.filter(
                Q(deals__assigned_to=user) |
                Q(activities__assigned_to=user) |
                Q(pipelines__assigned_to=user) |
                Q(archived_by=user)
            ).prefetch_related(
                Prefetch(
                    "deals",
                    queryset=Deal.objects.filter(assigned_to=user),
                ),
                Prefetch(
                    "activities",
                    queryset=Activity.objects.filter(assigned_to=user),
                ),
                Prefetch(
                    "pipelines",
                    queryset=Pipeline.objects.filter(assigned_to=user),
                ),
            ).distinct()
        else:
            return Archive.objects.none()

    def perform_create(self, serializer):
        """
                Створює архів і прив'язує до нього передані pipelines, deals, activities.
                Надсилає сповіщення всім причетним користувачам через Celery.
                """
        archive = serializer.save(archived_by=self.request.user)

        # встановлюємо зв'язок з архівом через Pipeline, Deal, Activity
        pipelines_id = self.request.data.get("pipelines", [])
        deals_id = self.request.data.get("deals", [])
        activities_id = self.request.data.get("activities", [])

        if self.request.user.role == UserRole.ADMIN:
            # перевіряє чи дані не є вже заархівованими
            pipelines = Pipeline.objects.filter(id__in=pipelines_id, archived__isnull=True)
            for pipeline in pipelines:
                pipeline.archived = archive
                pipeline.save()
            # спрацює сигнал на архівацію pipelines і всі deals і activities,
            # що належать цим pipelines будуть також архівовані

            deals = Deal.objects.filter(id__in=deals_id, archived__isnull=True)
            for deal in deals:
                deal.archived = archive
                deal.save()
            # спрацює сигнал на архівацію deals і всі activities,
            # що належать цим deals будуть також архівовані

            activities = Activity.objects.filter(id__in=activities_id, archived__isnull=True)
            for activity in activities:
                activity.archived = archive
                activity.save()

        elif self.request.user.role == UserRole.MANAGER:
            pipelines = Pipeline.objects.filter(
                id__in=pipelines_id,
                archived__isnull=True,
                assigned_to__team=self.request.user.team
            )
            for pipeline in pipelines:
                pipeline.archived = archive
                pipeline.save()

            deals = Deal.objects.filter(
                id__in=deals_id,
                archived__isnull=True,
                assigned_to__team=self.request.user.team
            )
            for deal in deals:
                deal.archived = archive
                deal.save()

            activities = Activity.objects.filter(
                id__in=activities_id,
                archived__isnull=True,
                assigned_to__team=self.request.user.team
            )
            for activity in activities:
                activity.archived = archive
                activity.save()

        elif self.request.user.role == UserRole.SALES_REP:
            pipelines = Pipeline.objects.filter(
                id__in=pipelines_id,
                archived__isnull=True,
                assigned_to=self.request.user
            )
            for pipeline in pipelines:
                pipeline.archived = archive
                pipeline.save()

            deals = Deal.objects.filter(
                id__in=deals_id,
                archived__isnull=True,
                assigned_to=self.request.user
            )
            for deal in deals:
                deal.archived = archive
                deal.save()

            activities = Activity.objects.filter(
                id__in=activities_id,
                archived__isnull=True,
                assigned_to=self.request.user
            )
            for activity in activities:
                activity.archived = archive
                activity.save()

        # надсилання користувачам сповіщення про архівацію
        users = User.objects.filter(
            Q(pipelines__archived=archive) |
            Q(deals__archived=archive) |
            Q(activities__archived=archive)
        ).distinct()

        for user in users:
            send_data_archiving_notification.delay(str(user.id), str(archive.id))

    def destroy(self, request, *args, **kwargs):
        """
                Видаляє архів.

                **Обмеження:**
                - Manager не може видалити архів що містить дані користувачів з іншої команди → 403
                - Sales Rep не може видалити архів що містить дані інших користувачів → 403
                """
        archive_id = self.get_object().id
        archive = Archive.objects.get(id=archive_id)

        if self.request.user.role == UserRole.MANAGER:
            # забороняє manager видаляти архів, якщо в ньому є дані користувачів з іншої команди

            # тут порівнюємо об'єкти з get_queryset (self.get_object()) і з бд (archive)
            # get_queryset відфільтровує pipelines/deals/activities, відображаючи лише ті,
            # що належать користувачам з команди менеджера
            # таким чином, якщо ці набори pipelines/deals/activities не будуть однаковими -
            # виходить, що архів містить дані, які належать користувачам з іншої команди
            if (list(self.get_object().pipelines.all()) != list(archive.pipelines.all())
                    or list(self.get_object().deals.all()) != list(archive.deals.all())
                    or list(self.get_object().activities.all()) != list(archive.activities.all())):
                raise PermissionDenied("You cannot delete an archive containing data of users from other teams.")

        if self.request.user.role == UserRole.SALES_REP:
            # забороняє sales_rep видаляти архів, якщо в ньому є дані інших користувачів
            if (list(archive.pipelines.all()) != list(self.request.user.pipelines.all())
                    or list(archive.deals.all()) != list(self.request.user.deals.all())
                    or list(archive.activities.all()) != list(self.request.user.activities.all())):
                raise PermissionDenied("You cannot delete an archive containing data of another user.")

        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=["post"], url_path="unarchive")
    def unarchive(self, request, pk=None):
        """
                Розархівовує передані pipelines, deals, activities.

                Передаються списки id: `pipelines`, `deals`, `activities`.
                Користувач може розархівувати тільки свої дані відповідно до ролі.
                При розархівації pipeline автоматично розархівовуються пов'язані deals і activities
                що знаходяться в тому самому архіві.
                """
        # розархівовує дані, які були передані

        pipelines_id = self.request.data.get("pipelines", [])
        deals_id = self.request.data.get("deals", [])
        activities_id = self.request.data.get("activities", [])

        if self.request.user.role == UserRole.ADMIN:
            # перевіряє чи дані є заархівованими
            pipelines = Pipeline.objects.filter(id__in=pipelines_id, archived__isnull=False)
            for pipeline in pipelines:
                pipeline.archived = None
                pipeline.save()
            # спрацює сигнал на деархівацію pipelines і всі deals і activities,
            # що належать цим pipelines, і є з ними в одному архіві, будуть також архівовані

            deals = Deal.objects.filter(id__in=deals_id, archived__isnull=False)
            for deal in deals:
                deal.archived = None
                deal.save()
            # спрацює сигнал на деархівацію deals і всі activities,
            # що належать цим deals, і є з ними в одному архіві, будуть також деархівовані

            activities = Activity.objects.filter(id__in=activities_id, archived__isnull=False)
            for activity in activities:
                activity.archived = None
                activity.save()

        elif self.request.user.role == UserRole.MANAGER:
            pipelines = Pipeline.objects.filter(
                id__in=pipelines_id,
                archived__isnull=False,
                assigned_to__team=self.request.user.team
            )
            for pipeline in pipelines:
                pipeline.archived = None
                pipeline.save()

            deals = Deal.objects.filter(
                id__in=deals_id,
                archived__isnull=False,
                assigned_to__team=self.request.user.team
            )
            for deal in deals:
                deal.archived = None
                deal.save()

            activities = Activity.objects.filter(
                id__in=activities_id,
                archived__isnull=False,
                assigned_to__team=self.request.user.team
            )
            for activity in activities:
                activity.archived = None
                activity.save()

        elif self.request.user.role == UserRole.SALES_REP:
            pipelines = Pipeline.objects.filter(
                id__in=pipelines_id,
                archived__isnull=False,
                assigned_to=self.request.user
            )
            for pipeline in pipelines:
                pipeline.archived = None
                pipeline.save()

            deals = Deal.objects.filter(
                id__in=deals_id,
                archived__isnull=False,
                assigned_to=self.request.user
            )
            for deal in deals:
                deal.archived = None
                deal.save()

            activities = Activity.objects.filter(
                id__in=activities_id,
                archived__isnull=False,
                assigned_to=self.request.user
            )
            for activity in activities:
                activity.archived = None
                activity.save()

        return Response(status=status.HTTP_204_NO_CONTENT)


class NoteViewSet(ModelViewSet):
    """
        Управління нотатками.

        **Доступ:** тільки власні нотатки поточного користувача.

        **Фільтрація:**
        - `deal` — фільтр за угодою
        - `contact` — фільтр за контактом
        - `created_at` — фільтр за часом створення

        **Пошук:** `?search=<title>`, `?search=<deal>`, `?search=<contact>`

        **Сортування:** `?ordering=title`, `?ordering=created_at`

        **Створення:**
        - `created_by` встановлюється автоматично як поточний користувач
        - якщо вказано 'deal', але не вказано 'contact', то 'contact' автоматично заповнюється значенням 'deal.contact'
        """
    serializer_class = NoteSerializer
    permission_classes = [IsSalesRep]

    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = NoteFilter
    search_fields = [
        "title",
        'deal',
        'contact',
    ]
    # sorting
    ordering_fields = [
        "title",
        "created_at",
    ]

    def get_queryset(self):
        user = self.request.user
        return Note.objects.filter(created_by=user)

    def perform_create(self, serializer):
        # заповнення поля contact, відповідно до deal, якщо передано deal але не передано contact
        deal = serializer.validated_data.get('deal')
        contact = serializer.validated_data.get('contact')

        if deal and not contact:
            contact = deal.contact

        serializer.save(
            created_by=self.request.user,
            contact=contact,
        )
