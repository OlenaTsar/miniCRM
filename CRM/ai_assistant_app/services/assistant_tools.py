from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.db.models import F

from auth_app.models import UserRole
from crm_app.models import (Contact, ContactStatus, LeadSource, Deal, PipelineStage, DealStatus, Activity, ActivityType,
                            Note, ActivityScript)

from .main_rag import get_notes, get_deals, get_activities

# кількість елементів на одній сторінці (пагінація)
PAGE_SIZE = 10


# Поля, які будуть повертати інструменти при пошуку
def get_contact_fields():
    exclude_fields = ["created_at", "created_by"]
    return [field.name for field in Contact._meta.fields if field.name not in exclude_fields]


def get_deals_fields():
    exclude_fields = ["company"]
    return [field.name for field in Deal._meta.fields if field.name not in exclude_fields]


def get_activities_fields():
    exclude_fields = []
    return [field.name for field in Activity._meta.fields if field.name not in exclude_fields]


def get_notes_fields():
    exclude_fields = ["created_by", 'created_at']
    return [field.name for field in Note._meta.fields if field.name not in exclude_fields]


# для валідації аргументів та генерації input_schema для API

class GetDateTimeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FindContactsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contact_id: str | None = Field(default=None, description="ID контакту. Якщо вказано, інші фільтри ігноруються")
    first_name: str | None = Field(default=None, description="Ім'я контакту")
    last_name: str | None = Field(default=None, description="Прізвище контакту")
    email: str | None = Field(default=None, description="Email контакту")
    phone: str | None = Field(default=None, description="Номер телефону контакту")
    city: str | None = Field(default=None, description="Місто, в якому знаходиться контакт")
    instagram_url: str | None = Field(default=None, description="Посилання на Instagram сторінку. "
                                                                "Починається з 'https://instagram.com/'")
    facebook_url: str | None = Field(default=None, description="Посилання на Facebook сторінку. "
                                                               "Починається з 'https://facebook.com/'")
    status: ContactStatus | None = Field(default=None, description="Статус контакту")
    lead_source: LeadSource | None = Field(default=None, description="Lead source")
    company__name: str | None = Field(default=None, description="Назва компанії контакту")
    offset: int = Field(default=0, ge=0, description="Скільки записів пропустити (пагінація). "
                                                     "Для наступної сторінки бери next_offset з попередньої відповіді")


class FindDealsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deal_id: str | None = Field(default=None, description="ID угоди")
    name: str = Field(default=None, description="Назва угоди")
    status: DealStatus = Field(default=None, description="Статус угоди")
    amount: float | None = Field(default=None, description="Точна сума угоди")
    amount__gte: float | None = Field(default=None, description="Мінімальна сума угоди")
    amount__lte: float | None = Field(default=None, description="Максимальна сума угоди")
    expected_close_date: datetime | None = Field(default=None, description="Очікувана дата закриття угоди")
    expected_close_date__gte: datetime | None = Field(default=None, description="Очікувана дата закриття угоди від")
    expected_close_date__lte: datetime | None = Field(default=None, description="Очікувана дата закриття угоди до")
    created_at: datetime = Field(default=None, description="Дата створення угоди")
    created_at__gte: datetime = Field(default=None, description="Дата створення угоди від")
    created_at__lte: datetime = Field(default=None, description="Дата створення угоди до")
    stage: PipelineStage = Field(default=None, description="Етап угоди у Pipeline")
    closed_at: datetime | None = Field(default=None, description="Дата закриття угоди")
    closed_at__gte: datetime | None = Field(default=None, description="Дата закриття угоди від")
    closed_at__lte: datetime | None = Field(default=None, description="Дата закриття угоди до")
    pipeline__name: str = Field(default=None, description="Назва Pipeline, у якій знаходиться угода")
    product__name: str | None = Field(default=None, description="Назва продукту угоди")
    contact: str = Field(default=None, description="ID контакту угоди")
    archived__isnull: bool = Field(default=True, description="Якщо угода заархівована передати False, якщо ні - True")
    query: str = Field(
        default=None,
        description="Запит, що уточнює, які саме угоди шукаємо. Запит може стосуватися назви угоди, продукту, клієнта. "
                    "Наприклад, 'автоматизація продажів', 'облік заявок агенції', 'комунікація з пацієнтами'"
    )
    offset: int = Field(default=0, ge=0, description="Скільки записів пропустити (пагінація). "
                                                     "Для наступної сторінки бери next_offset з попередньої відповіді")


class FindActivitiesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activity_id: str = Field(default=None, description="ID активності")
    title: str = Field(default=None, description="Назва активності")
    activity_type: ActivityType = Field(default=None, description="Тип активності")
    created_at: datetime = Field(default=None, description="Дата створення активності")
    created_at__gte: datetime = Field(default=None, description="Дата створення активності від")
    created_at__lte: datetime = Field(default=None, description="Дата створення активності до")
    due_date: datetime = Field(default=None, description="Дата запланованого виконання активності")
    due_date__gte: datetime = Field(default=None, description="Дата запланованого виконання активності від")
    due_date__lte: datetime = Field(default=None, description="Дата запланованого виконання активності до")
    completed_at_at: datetime | None = Field(default=None, description="Дата завершення активності")
    completed_at__gte: datetime | None = Field(default=None, description="Дата завершення активності від")
    completed_at__lte: datetime | None = Field(default=None, description="Дата завершення активності до")
    contact: str = Field(default=None, description="ID контакту активності")
    deal: str = Field(default=None, description="ID угоди, якої стосується активність")
    script__isnull: bool = Field(default=None, description="Якщо активність має скрипт передати False, якщо ні - True")
    archived__isnull: bool = Field(default=True,
                                   description="Якщо активність заархівована передати False, якщо ні - True")
    query: str = Field(
        default=None,
        description="Запит, що уточнює, які саме активності шукаємо. Запит може стосуватися назви активності, опису, "
                    "результату виконання. Наприклад, 'уточнення потреб замовника', 'затвердження нового б'юджету'."
    )
    offset: int = Field(default=0, ge=0, description="Скільки записів пропустити (пагінація). "
                                                     "Для наступної сторінки бери next_offset з попередньої відповіді")


class CreateActivityArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="Назва активності")
    activity_type: ActivityType = Field(description="Тип активності")
    deal_id: str = Field(description="ID угоди, якої стосується активність")
    due_date: datetime = Field(description="Дата запланованого виконання активності")
    description: str | None = Field(default=None, description="Текст активності")


class DeleteActivityArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activity_id: str = Field(description="ID активності")


class FindNotesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note_id: str = Field(default=None, description="ID нотатки")
    title: str = Field(default=None, description="Назва нотатки")
    contact: str | None = Field(default=None, description="ID контакту, якого стосується нотатка")
    deal: str | None = Field(default=None, description="ID угоди, якої стосується нотатка")
    query: str = Field(default=None, description="запит, який уточнює, які саме нотатки шукаємо, "
                                                 "наприклад, 'Чи потрібна додаткова консультація?'")
    offset: int = Field(default=0, ge=0, description="Скільки записів пропустити (пагінація). "
                                                     "Для наступної сторінки бери next_offset з попередньої відповіді")


class CreateNoteArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="Назва нотатки")
    text: str | None = Field(default=None, description="Текст нотатки")
    contact_id: str | None = Field(default=None, description="ID контакту, якого стосується нотатка")
    deal_id: str | None = Field(default=None, description="ID угоди, якої стосується нотатка")


class DeleteNoteArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note_id: str = Field(description="ID нотатки")


TOOLS = [
    {
        "name": "get_datetime",
        "description": "Повертає поточну дату і час для часової зони України.",
        "input_schema": GetDateTimeArgs.model_json_schema(),
    },
    {
        "name": "find_contacts",
        "description":
            "Знаходить контакти в CRM за переданими полями. Щоб знайти контакти, у яких поле порожнє, "
            "передай для цього поля явне значення null. "
            "Якщо вказано contact_id, шукає лише за ним. "
            "Якщо фільтри не задані, шукає серед усіх контактів. "
            "Повертає не більше 10 контактів за виклик, відсортованих за last_name. "
            "Поле total містить загальну кількість знайдених, has_more показує, чи є ще записи. "
            "Якщо has_more=true, список неповний: повідом про це користувачу. "
            "Наступну сторінку отримуй через offset (next_offset з відповіді) лише коли це справді потрібно. "
            f"Кожен контакт містить поля: {', '.join(get_contact_fields())}.",
        "input_schema": FindContactsArgs.model_json_schema(),
    },
    {
        "name": "find_deals",
        "description": "Знаходить угоди в CRM за переданими полями. "
                       "Можна передавати значення поля або None, для пошуку угод, в яких відсутнє задане поле."
                       "Якщо вказати deal_id - шукає лише за ним. Якщо поля не задані - повертає усі угоди. "
                       "Якщо вказати query - повертає угоди, що відповідають запиту query (максимум 5 угод)."
                       "Наприклад, запит: 'автоматизація нових звернень' поверне угоди, які стосуються автоматизації."
                       "Повертає не більше 10 угод за виклик, відсортованих за датою створення (спочатку новіші). "
                       "Поле total містить загальну кількість знайдених, has_more показує, чи є ще записи. "
                       "Якщо has_more=true, список неповний: повідом про це користувачу. "
                       "Наступну сторінку отримуй через offset (next_offset з відповіді) лише коли це справді потрібно."
                       f" Повертає поля для кожної угоди {", ".join(get_deals_fields())}",
        "input_schema": FindDealsArgs.model_json_schema(),
    },
    {
        "name": "find_activities",
        "description": "Знаходить активності (завдання) в CRM за переданими полями. "
                       "Можна передавати значення поля або None, для пошуку активностей, в яких відсутнє задане поле."
                       "Якщо вказати activity_id - шукає лише за ним. Якщо поля не задані - повертає усі активності. "
                       "Якщо вказати query - повертає активності, що відповідають query (максимум 5 активностей)."
                       "Наприклад, запит: 'додаткова пропозиція' поверне активності, які стосуються надсилання клієнту"
                       "додаткової пропозиції. Повертає не більше 10 активностей за виклик, "
                       "відсортованих за датою створення (спочатку новіші). "
                       "Поле total містить загальну кількість знайдених, has_more показує, чи є ще записи. "
                       "Якщо has_more=true, список неповний: повідом про це користувачу. "
                       "Наступну сторінку отримуй через offset (next_offset з відповіді) лише коли це справді потрібно."
                       f"Повертає для кожної активності поля{", ".join(get_activities_fields())}",
        "input_schema": FindActivitiesArgs.model_json_schema(),
    },
    {
        "name": "create_activity",
        "description": "Створює активність з переданими полями. "
                       f"Повертає id створеної активності.",
        "input_schema": CreateActivityArgs.model_json_schema(),
    },
    {
        "name": "delete_activity",
        "description": "Видаляє активність, id якої передано. ",
        "input_schema": DeleteActivityArgs.model_json_schema(),
    },
    {
        "name": "find_notes",
        "description": "Знаходить нотатки в CRM за переданими полями. "
                       "Можна передавати значення поля або None, для пошуку нотаток, в яких відсутнє задане поле."
                       "Якщо вказати note_id - шукає лише за ним. Якщо вказати query - повертає список з нотатками, "
                       "що відповідають запиту query. "
                       "Наприклад, запит: 'Коли краще подзвонити?' поверне 'Попросив не телефонувати після 18:00'."
                       "Якщо поля не задані - повертає усі нотатки. "
                       "Повертає не більше 10 нотаток за виклик, відсортованих за датою створення (спочатку новіші). "
                       "Поле total містить загальну кількість знайдених, has_more показує, чи є ще записи. "
                       "Якщо has_more=true, список неповний: повідом про це користувачу. "
                       "Наступну сторінку отримуй через offset (next_offset з відповіді) лише коли це справді потрібно."
                       f"Повертає для кожної нотатки поля {", ".join(get_notes_fields())}",
        "input_schema": FindNotesArgs.model_json_schema(),
    },
    {
        "name": "create_note",
        "description": "Створює нотатку з переданими полями. "
                       f"Повертає id створеної нотатки.",
        "input_schema": CreateNoteArgs.model_json_schema(),
    },
    {
        "name": "delete_note",
        "description": "Видаляє нотатку, id якої передано. ",
        "input_schema": DeleteNoteArgs.model_json_schema(),
    },
]


def get_visible_data(user, model):
    # повертає дані, які може переглядати користувач
    # для Deals, Activities
    if user.role == UserRole.ADMIN:
        return model.objects.all()
    if user.role == UserRole.MANAGER:
        return model.objects.filter(assigned_to__team=user.team)
    if user.role == UserRole.SALES_REP:
        return model.objects.filter(assigned_to=user)

    return model.objects.none()


def user_confirms(message: str) -> bool:
    # отримання підтвердження від користувача на виконання дій, що змінюють дані
    confirm = input(f'{message}\n? [Y/N]').upper()
    if confirm == 'Y':
        return True
    elif confirm == 'N':
        return False
    else:
        return user_confirms(message)


# Tools


def get_datetime():
    return datetime.now(ZoneInfo("Europe/Kyiv")).strftime("%Y-%m-%d %H:%M:%S")


def find_contacts(contact_id: str = None, offset: int = 0, **kwargs) -> dict:
    col_names = get_contact_fields()

    filters = {"id": contact_id} if contact_id else kwargs

    try:
        qs = (
            Contact.objects.filter(**filters)
            .order_by(F("last_name").asc(nulls_last=True), "id")   # id: стабільний порядок сторінок
            .values(*col_names, "company__name")
        )
        total = qs.count()
        page = list(qs[offset:offset + PAGE_SIZE])
    except ValidationError as e:
        raise ValueError(str(e)) from e

    contacts = []
    for row in page:
        item = {**row, "id": str(row["id"]), "company": row["company__name"]}
        item.pop("company__name")
        contacts.append(item)

    returned = len(contacts)
    has_more = offset + returned < total

    if total == 0:
        info = "Контактів за цими критеріями не знайдено."
    elif returned == 0:
        info = f"offset={offset} виходить за межі: усього знайдено {total} записів."
    elif has_more:
        info = (
            f"Показано записи {offset + 1}-{offset + returned} із {total}, "
            f"відсортовані за last_name. Це НЕ всі результати. Щоб отримати наступні, "
            f"виклич інструмент із offset={offset + returned}, або уточни фільтри."
        )
    else:
        info = f"Показано записи {offset + 1}-{offset + returned} із {total}: це всі результати."

    return {
        "total": total,
        "returned": returned,
        "offset": offset,
        "has_more": has_more,
        "next_offset": offset + returned if has_more else None,
        "sorted_by": "last_name",
        "info": info,
        "contacts": contacts,
    }


def find_deals(user, deal_id: str = None, query: str = None, offset: int = 0, **kwargs) -> dict:
    deals = get_visible_data(user, Deal)
    col_names = get_deals_fields()

    # перевіряє чи містить value часовий пояс, якщо ні - додає його
    datetime_fields = ['expected_close_date', 'expected_close_date__gte', 'expected_close_date__lte', 'created_at',
                       'created_at__gte', 'created_at__lte', 'closed_at', 'closed_at__gte', 'closed_at__lte']
    for el in kwargs:
        if el in datetime_fields and kwargs[el] is not None:
            dt = datetime.fromisoformat(kwargs[el])
            if timezone.is_naive(dt):
                kwargs[el] = timezone.make_aware(dt)

    filters = {"id": deal_id} if deal_id else kwargs

    try:
        qs = (
            deals.filter(**filters)
            .order_by(F("created_at").desc(), "id")
            .values(*col_names, 'pipeline__name', 'product__name', 'assigned_to__email')
        )
        total = qs.count()
        page = list(qs[offset:offset + PAGE_SIZE])
    except ValidationError as e:
        raise ValueError(str(e)) from e

    if query and not deal_id:
        # отримуємо угоди (їх id), які відповідають запиту
        res = get_deals(qs, query)
        deals_id, all_deals_embedded = res["deals"], res["all_deals_embedded"]
        page = qs.filter(id__in=deals_id)
        total = page.count()

    res_deals = []
    for row in page:
        item = {
            **row,
            'id': str(row['id']),
            'amount': float(row['amount']),
            'expected_close_date': (row['expected_close_date'].strftime("%Y-%m-%d %H:%M:%S")
                                    if row['expected_close_date'] else None),
            'created_at': (row['created_at'].strftime("%Y-%m-%d %H:%M:%S") if row['created_at'] else None),
            'closed_at': (row['closed_at'].strftime("%Y-%m-%d %H:%M:%S") if row['closed_at'] else None),
            'contact': str(row['contact']),
            'assigned_to': row['assigned_to__email'],
            'pipeline': row['pipeline__name'],
            'product': row['product__name'],
            'archived': True if row['archived'] else False,
        }
        item.pop('pipeline__name')
        item.pop('product__name')
        item.pop('assigned_to__email')
        res_deals.append(item)

    returned = len(res_deals)
    has_more = offset + returned < total

    if total == 0:
        info = "Угод за цими критеріями не знайдено."
    elif returned == 0:
        info = f"offset={offset} виходить за межі: усього знайдено {total} записів."
    elif has_more:
        info = (
            f"Показано записи {offset + 1}-{offset + returned} із {total}, "
            f"відсортовані за датою створення (спочатку новіші). Це НЕ всі результати. Щоб отримати наступні, "
            f"виклич інструмент із offset={offset + returned}, або уточни фільтри."
        )
    else:
        info = f"Показано записи {offset + 1}-{offset + returned} із {total}: це всі результати."

    if query and not deal_id and not all_deals_embedded:
        info += (f" Для пошуку за запитом були враховані не всі угоди, результат може бути не точним "
                 f"(пошук вийшов за рамки б'юджету)."
                 f" Спробуй повторити запит пізніше, або вкажи більше параметрів пошуку.")

    return {
        "total": total,
        "returned": returned,
        "offset": offset,
        "has_more": has_more,
        "next_offset": offset + returned if has_more else None,
        "sorted_by": "created_at",
        "info": info,
        "deals": res_deals,
    }


def find_activities(user, activity_id: str = None, query: str = None, offset: int = 0, **kwargs) -> dict:
    activities = get_visible_data(user, Activity)
    col_names = get_activities_fields()

    # перевіряє чи містить value часовий пояс, якщо ні - додає його
    datetime_fields = ['due_date', 'due_date__gte', 'due_date__lte', 'created_at', 'created_at__gte',
                       'created_at__lte', 'completed_at', 'completed_at__gte', 'completed_at__lte']
    for el in kwargs:
        if el in datetime_fields and kwargs[el] is not None:
            dt = datetime.fromisoformat(kwargs[el])
            if timezone.is_naive(dt):
                kwargs[el] = timezone.make_aware(dt)

    filters = {"id": activity_id} if activity_id else kwargs

    try:
        qs = (
            activities.filter(**filters)
            .order_by(F("created_at").desc(), "id")
            .values(*col_names, 'script__title', 'assigned_to__email')
        )
        total = qs.count()
        page = list(qs[offset:offset + PAGE_SIZE])
    except ValidationError as e:
        raise ValueError(str(e)) from e

    if query and not activity_id:
        # отримуємо activities (їх id), які відповідають запиту
        res = get_activities(qs, query)
        activities_id, all_activities_embedded = res["activities"], res["all_activities_embedded"]
        page = qs.filter(id__in=activities_id)
        total = page.count()

    res_activities = []
    for row in page:
        item = {
            **row,
            'id': str(row['id']),
            'due_date': (row['due_date'].strftime("%Y-%m-%d %H:%M:%S") if row['due_date'] else None),
            'created_at': (row['created_at'].strftime("%Y-%m-%d %H:%M:%S") if row['created_at'] else None),
            'completed_at': (row['completed_at'].strftime("%Y-%m-%d %H:%M:%S") if row['completed_at'] else None),
            'contact': str(row['contact']),
            'deal': str(row['deal']),
            'assigned_to': row['assigned_to__email'],
            'script': row['script__title'],
            'archived': True if row['archived'] else False,
        }
        item.pop('script__title')
        item.pop('assigned_to__email')
        res_activities.append(item)

    returned = len(res_activities)
    has_more = offset + returned < total

    if total == 0:
        info = "Активностей за цими критеріями не знайдено."
    elif returned == 0:
        info = f"offset={offset} виходить за межі: усього знайдено {total} записів."
    elif has_more:
        info = (
            f"Показано записи {offset + 1}-{offset + returned} із {total}, "
            f"відсортовані за датою створення (спочатку новіші). Це НЕ всі результати. Щоб отримати наступні, "
            f"виклич інструмент із offset={offset + returned}, або уточни фільтри."
        )
    else:
        info = f"Показано записи {offset + 1}-{offset + returned} із {total}: це всі результати."

    if query and not activity_id and not all_activities_embedded:
        info += (f" Для пошуку за запитом були враховані не всі активності, результат може бути не точним "
                 f"(пошук вийшов за рамки б'юджету)."
                 f" Спробуй повторити запит пізніше, або вкажи більше параметрів пошуку.")

    return {
        "total": total,
        "returned": returned,
        "offset": offset,
        "has_more": has_more,
        "next_offset": offset + returned if has_more else None,
        "sorted_by": "created_at",
        "info": info,
        "activities": res_activities,
    }


def create_activity(user, title: str, activity_type: ActivityType,
                    deal_id: str, due_date: str, description=None) -> str:
    # manager і admin можуть створювати активності для угод інших користувачів
    # тому перевіряємо, чи deal належить до тих угод, для яких користувач може створювати активність
    try:
        deal = get_visible_data(user, Deal).filter(id=deal_id)
    except ValidationError as e:
        raise ValueError(e)
    if not deal.exists():
        raise ValueError('incorrect deal id or you can not create activity for this deal')
    deal = deal[0]

    due_date = datetime.fromisoformat(due_date)

    # перевіряє чи містить due_date часовий пояс, якщо ні - додає його
    if timezone.is_naive(due_date):
        due_date = timezone.make_aware(due_date)

    # `due_date` повинен бути більше ніж 5 хвилин від поточного часу
    if due_date < timezone.now() + timedelta(minutes=5):
        raise ValueError("Activity due date must be more than 5 minutes from the current time.")

    # для уникнення створення дублікатів
    if Activity.objects.filter(
            assigned_to=deal.assigned_to,
            title=title,
            activity_type=activity_type,
            deal=deal,
            description=description,
            due_date=due_date,
            contact=deal.contact,
    ).exists():
        raise ValueError('Activity already exists')

    if user_confirms(f'Create activity with title: {title}\n'
                     f'description: {description}\n'
                     f'activity_type: {activity_type}\n'
                     f'due_date: {due_date}\n'
                     f'contact: {deal.contact.first_name} {deal.contact.last_name}\n'
                     f'deal: {deal.name}'):
        activity = Activity.objects.create(
            assigned_to=deal.assigned_to,
            title=title,
            activity_type=activity_type,
            deal=deal,
            description=description,
            due_date=due_date,
            contact=deal.contact,
        )
    else:
        raise ValueError('The user did not confirm the action.')

    return str(activity.id)


def delete_activity(user, activity_id: str) -> True:
    try:
        activity = get_visible_data(user, Activity).filter(id=activity_id)
    except ValidationError as e:
        raise ValueError(e)

    if not activity.exists():
        raise ValueError('Incorrect activity id or you can not delete this activity')

    if user_confirms(f'Delete activity {activity[0].title}'):
        activity.delete()
    else:
        raise ValueError('The user did not confirm the action.')

    return True


def find_notes(user, note_id: str = None, query: str = None, offset: int = 0, **kwargs) -> dict:
    all_notes = Note.objects.filter(created_by=user)
    col_names = get_notes_fields()

    filters = {"id": note_id} if note_id else kwargs

    try:
        qs = (
            all_notes.filter(**filters)
            .order_by(F("created_at").desc(), "id")
            .values(*col_names)
        )
        total = qs.count()
        page = list(qs[offset:offset + PAGE_SIZE])
    except ValidationError as e:
        raise ValueError(str(e)) from e

    if query and not note_id:
        # отримуємо нотатки (їх id), які відповідають запиту
        res = get_notes(qs, query)
        notes_id, all_notes_embedded = res["notes"], res["all_notes_embedded"]
        page = qs.filter(id__in=notes_id)
        total = page.count()

    res_notes = []
    for row in page:
        item = {
            **row,
            'id': str(row['id']),
            'contact': str(row['contact']),
            'deal': str(row['deal']),
        }
        res_notes.append(item)

    returned = len(res_notes)
    has_more = offset + returned < total

    if total == 0:
        info = "Нотаток за цими критеріями не знайдено."
    elif returned == 0:
        info = f"offset={offset} виходить за межі: усього знайдено {total} записів."
    elif has_more:
        info = (
            f"Показано записи {offset + 1}-{offset + returned} із {total}, "
            f"відсортовані за датою створення (спочатку новіші). Це НЕ всі результати. Щоб отримати наступні, "
            f"виклич інструмент із offset={offset + returned}, або уточни фільтри."
        )
    else:
        info = f"Показано записи {offset + 1}-{offset + returned} із {total}: це всі результати."

    if query and not note_id and not all_notes_embedded:
        info += (f" Для пошуку за запитом були враховані не всі нотатки, результат може бути не точним "
                 f"(пошук вийшов за рамки б'юджету)."
                 f" Спробуй повторити запит пізніше, або вкажи більше параметрів пошуку.")

    return {
        "total": total,
        "returned": returned,
        "offset": offset,
        "has_more": has_more,
        "next_offset": offset + returned if has_more else None,
        "sorted_by": "created_at",
        "info": info,
        "notes": res_notes,
    }


def create_note(user, title: str, text: str = None, contact_id: str = None, deal_id: str = None) -> str:
    contact = deal = None

    try:
        if deal_id:
            deal = get_visible_data(user, Deal).filter(id=deal_id)
            if not deal.exists():
                raise ValueError('incorrect deal id')
            deal = deal[0]
        if contact_id:
            contact = Contact.objects.filter(id=contact_id)
            if not contact.exists():
                raise ValueError('incorrect contact id')
            contact = contact[0]
        elif deal_id:
            # заповнення поля contact, відповідно до deal, якщо передано deal але не передано contact
            contact = deal.contact
    except ValidationError as e:
        raise ValueError(e)

    # для уникнення створення дублікатів
    if Note.objects.filter(
            created_by=user,
            title=title,
            text=text,
            contact=contact,
            deal=deal,
    ).exists():
        raise ValueError('Note already exists')

    if user_confirms(f'Create note with title: {title}\n'
                     f'text: {text}\n' +
                     (f'contact: {contact.first_name} {contact.last_name}\n' if contact else '') +
                     (f'deal: {deal.name}' if deal else f'')):
        note = Note.objects.create(
            created_by=user,
            title=title,
            text=text,
            contact=contact,
            deal=deal,
        )
    else:
        raise ValueError('The user did not confirm the action.')

    return str(note.id)


def delete_note(user, note_id: str) -> True:
    all_notes = Note.objects.filter(created_by=user)

    try:
        note = all_notes.filter(id=note_id)
    except ValidationError as e:
        raise ValueError(e)

    if not note.exists():
        raise ValueError('incorrect note id or you can not delete this note')

    if user_confirms(f'Delete note {note[0].title}'):
        note.delete()
    else:
        raise ValueError('The user did not confirm the action.')

    return True


TOOLS_MAP = {
    "get_datetime": {
        "function": get_datetime,
        "validation": GetDateTimeArgs,
        "need_user_info": False,
    },
    "find_contacts": {
        "function": find_contacts,
        "validation": FindContactsArgs,
        "need_user_info": False,
    },
    "find_deals": {
        "function": find_deals,
        "validation": FindDealsArgs,
        "need_user_info": True,
    },
    "find_activities": {
        "function": find_activities,
        "validation": FindActivitiesArgs,
        "need_user_info": True,
    },
    "create_activity": {
        "function": create_activity,
        "validation": CreateActivityArgs,
        "need_user_info": True,
    },
    "delete_activity": {
        "function": delete_activity,
        "validation": DeleteActivityArgs,
        "need_user_info": True,
    },
    "find_notes": {
        "function": find_notes,
        "validation": FindNotesArgs,
        "need_user_info": True,
    },
    "create_note": {
        "function": create_note,
        "validation": CreateNoteArgs,
        "need_user_info": True,
    },
    "delete_note": {
        "function": delete_note,
        "validation": DeleteNoteArgs,
        "need_user_info": True,
    },
}
