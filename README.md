# Corporate IS — лабораторные работы

Учебный проект курса «Разработка корпоративных информационных систем»:
мини-ИС на Django + PostgreSQL, которая к концу курса превращается в интернет-магазин
с REST API, каталогом, корзиной, заказами и SPA на React.

Лабораторная №1: рабочее окружение (Git + Docker Compose + PostgreSQL),
первое приложение Django с моделью, доступной в admin panel.

## Стек

| Компонент | Версия |
|---|---|
| Python | 3.13 |
| Django | 6.1.2 |
| PostgreSQL | 16 (в Docker) |
| psycopg2-binary | 2.9.13 |

## Как запустить

1. Скопировать переменные окружения и при необходимости поправить значения:

   ```bash
   cp .env.example .env
   ```

   `.env` в репозиторий не коммитится — в нём пароли.

2. Поднять базу данных:

   ```bash
   docker compose up -d
   docker compose ps
   ```

   Если порт 5432 занят другой базой, поменяйте в `.env`
   `POSTGRES_HOST_PORT` и `POSTGRES_PORT` на 5433.

3. Создать виртуальное окружение и поставить зависимости:

   ```bash
   python -m venv venv
   source venv/bin/activate      # Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

4. Применить миграции и создать администратора:

   ```bash
   python manage.py migrate
   python manage.py createsuperuser
   ```

5. Запустить сервер разработки: <http://127.0.0.1:8000/admin/>.

   ```bash
   python manage.py runserver
   ```

6. Проверить, что данные лежат именно в Postgres:

   ```bash
   docker compose exec db psql -U corporate_is -d corporate_is -c "SELECT * FROM employees_employee;"
   ```

## Запуск в Docker (лабораторная №4)

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
```

Стек: сервис `db` (`postgres:16`) с healthcheck `pg_isready` и сервис `web` — свой образ,
приложение внутри работает **не от root** (`uid=1000(appuser)`).
`web` стартует только после того, как база стала `healthy` (`depends_on: condition: service_healthy`),
код примонтирован с хоста, поэтому правки видны в контейнере без пересборки.

**Почему внутри compose база доступна по имени `db`, а не по `localhost`.**
У каждого контейнера своя сетевая среда: `localhost` внутри `web` — это сам контейнер приложения,
а не хост и не соседний контейнер. Compose создаёт общую сеть и регистрирует в ней DNS-имена
сервисов, поэтому в `docker-compose.yml` переменная `DATABASE_URL` переопределяется на
`postgres://...@db:5432/...`. Когда Django запущен на хосте в venv, он находится вне этой сети,
и там адрес базы — `localhost:5432` из проброшенного порта.

### Полезные команды

| Команда | Что делает |
|---|---|
| `docker compose ps` | статус сервисов; у `db` должен быть `healthy` |
| `docker compose logs -f web` | логи приложения |
| `docker compose exec web python manage.py test` | тесты внутри контейнера |
| `docker compose exec web python manage.py migrate` | миграции в контейнерной базе |
| `docker compose up -d --build` | пересборка (нужна после правки зависимостей) |
| `docker compose down` (`-v`) | остановить стек (с `-v` — вместе с томом данных) |

Сервис `web` перезапускается сам (`restart: unless-stopped`), но healthcheck у приложения
появится в лабораторной №7 вместе с эндпоинтом `/healthz/`: пока «контейнер запущен» не
означает «приложение отвечает».

Код в контейнер приходит монтированием (`.:/app`), поэтому файлы принадлежат учётной записи
хоста, а не `appuser`. Для чтения это не мешает, но при записи (например, загруженные файлы
или собранная статика) стоит помнить о правах — в лабораторной №7 такие вещи выносятся в том.

### git-flow и проверки перед коммитом

Ветки: `main` (релизы), `develop` (основная разработка, ветка по умолчанию), `feature/*`.
Изменения попадают в `develop` через Pull Request, в `main` — слиянием релизных и hotfix-веток.
Обе ветки защищены правилами репозитория: без Pull Request и одобрения туда не записать.

`pre-commit` + `ruff` проверяют код до коммита: один раз выполняется `pre-commit install`,
дальше хук запускается сам при каждом `git commit`. Проверить весь проект вручную:
`pre-commit run --all-files`. Настройки ruff — в `pyproject.toml`, версия хука совпадает
с версией в `requirements/dev.txt`, чтобы IDE и хук форматировали одинаково.

### Зависимости

`requirements/base.txt` — то, что нужно приложению; `requirements/dev.txt` добавляет инструменты
разработки (`django-debug-toolbar`, `ruff`, `pre-commit`). Образ собирается с аргументом
`REQUIREMENTS`, поэтому прод-образ можно собрать из `base.txt` без инструментов разработки.

## REST API (лабораторная №2)

Модели `Department` и `Employee` (связь `ForeignKey`, `related_name="employees"`)
отдаются через Django REST Framework: `ModelViewSet` + `DefaultRouter`, префикс `api/`.

| Метод | Адрес | Что делает |
|---|---|---|
| GET | `/api/employees/` | список сотрудников |
| GET | `/api/employees/<id>/` | один сотрудник |
| POST | `/api/employees/` | создать сотрудника |
| PATCH / PUT | `/api/employees/<id>/` | изменить сотрудника |
| DELETE | `/api/employees/<id>/` | удалить сотрудника |
| GET / POST | `/api/departments/` | список и создание отделов |
| GET / PATCH / DELETE | `/api/departments/<id>/` | один отдел, изменение, удаление |

Пример запроса и ответа:

```bash
curl -X POST http://127.0.0.1:8000/api/employees/ \
  -H "Content-Type: application/json" \
  -d '{"full_name": "Иванова Анна", "position": "Менеджер", "hired_at": "2026-09-15", "department": 1}'
```

```json
{"id": 4, "full_name": "Иванова Анна", "position": "Менеджер",
 "hired_at": "2026-09-15", "department": 1, "department_name": "Отдел продаж"}
```

Те же адреса открываются в браузере как browsable API: DRF рисует HTML-форму,
через которую запросы можно отправлять без curl.

## Настройки и окружение (лабораторная №3)

Настройки разделены на пакет `config/settings/`:

- `base.py` — общее; значения читаются через `django-environ`;
- `dev.py` — `DEBUG = True`, `ALLOWED_HOSTS = ["localhost", "127.0.0.1"]`;
- `prod.py` — домены из окружения, HTTPS-редирект, secure-cookies, HSTS, боевая почта.

Точки входа: `manage.py` → `config.settings.dev`, `config/wsgi.py` и `config/asgi.py` → `config.settings.prod`.
Разово окружение переопределяется флагом: `python manage.py check --deploy --settings=config.settings.prod`.

| Переменная | Назначение |
|---|---|
| `SECRET_KEY` | ключ подписи сессий и CSRF-токенов |
| `DATABASE_URL` | строка подключения к Postgres |
| `ALLOWED_HOSTS` | домены, на которых работает система в проде |
| `CSRF_TRUSTED_ORIGINS` | домены, с которых разрешены POST-запросы из браузера |
| `DB_CONN_MAX_AGE` | сколько секунд держать соединение с базой |
| `LOG_LEVEL` | уровень логирования приложения (`INFO` по умолчанию) |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USER`, `EMAIL_PASSWORD`, `EMAIL_USE_TLS` | почта на стенде |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST_PORT` | нужны docker compose, а не Django |

Список переменных с примерами — в `.env.example`; сам `.env` в репозиторий не попадает.
`python manage.py check --deploy --settings=config.settings.prod` проходит без предупреждений.

## Логирование и отладка SQL (лабораторная №3)

`LOGGING` настроен в `config/settings/base.py`: формат `время [уровень] логгер: сообщение`,
вывод в консоль (в контейнерах логи собирает инфраструктура, а не файлы), уровень своего
приложения берётся из переменной `LOG_LEVEL`, у логгеров стоит `propagate: False`, чтобы
сообщение не печаталось дважды.

Действия в API пишутся в лог (`employees/views.py`):

| Событие | Уровень | Пример записи |
|---|---|---|
| создание сотрудника | INFO | `2026-12-22 06:35:29,178 [INFO] employees.views: Создан сотрудник Логирование Тестович (id=15), пользователь: AnonymousUser` |
| удаление сотрудника | WARNING | `2026-12-22 06:35:29,252 [WARNING] employees.views: Удалён сотрудник Логирование Тестович (id=15), пользователь: AnonymousUser` |

С `LOG_LEVEL=WARNING` запись о создании пропадает, а предупреждение об удалении остаётся —
уровень меняется без правки кода. Пользователь в логе — `AnonymousUser`: аутентификации в API
пока нет.

`django-debug-toolbar` подключён только в `dev.py` (приложение, middleware и адреса `/__debug__/`
из `config/urls.py`). В `prod.py` панели нет.

### N+1 в списке сотрудников

Поле `department_name` в сериализаторе обращается к связанному отделу, поэтому без оптимизации
получается один запрос за списком плюс по одному запросу на каждого сотрудника. Замер на 13
сотрудниках (скрипт `tools/lab3-n1.py`, счётчик `connection.queries`):

| Вариант запроса | SQL-запросов |
|---|---|
| `Employee.objects.all()` | 14 |
| `Employee.objects.select_related("department")` | 1 |

`select_related` делает один запрос с JOIN и подходит для `ForeignKey` и `OneToOneField`.
Для обратных связей и `ManyToManyField` нужен `prefetch_related`: он выполняет второй запрос
`WHERE id IN (...)` и объединяет объекты на стороне Python. Для списка отделов с сотрудниками
каждого отдела, то есть обратной связи `Department.employees`, нужен именно `prefetch_related`.

## Своя модель пользователя (лабораторная №3)

> Учётные записи `admin` и `petrova` и их пароли — **учебные демонстрационные данные** локального
> стенда. На реальном сервере такие пароли недопустимы и меняются сразу после развёртывания.

`accounts.User` наследует `AbstractUser` и добавляет телефон и карточку сотрудника:

```python
phone = models.CharField("Телефон", max_length=20, blank=True)
employee = models.OneToOneField(
    "employees.Employee", on_delete=models.SET_NULL, null=True, blank=True, related_name="user"
)
```

Подключена через `AUTH_USER_MODEL = "accounts.User"`, зарегистрирована в админке
с сохранением штатной формы смены пароля и прав.

**Почему переход на своего пользователя потребовал пересоздания базы.**
`AUTH_USER_MODEL` подменяет таблицу, на которую ссылаются миграции встроенных приложений:
`admin.0001_initial` создаёт `django_admin_log` со ссылкой на пользователя и зависит от
`accounts.0001_initial`. В базе, где миграции уже применены со стандартным `auth_user`,
`python manage.py migrate` падает с
`InconsistentMigrationHistory: Migration admin.0001_initial is applied before its dependency accounts.0001_initial`.
Django не станет перестраивать уже существующую схему, и в живом проекте с данными это
превратилось бы в ручную миграцию с переносом ссылок. Поэтому документация Django и советует
заводить свою модель пользователя до первого `migrate`. Здесь база была пересоздана
(`docker compose down -v`), данные сотрудников и отделов восстановлены из фикстуры,
выгруженной до пересоздания; суперпользователь заведён заново. В базе теперь `accounts_user`,
таблицы `auth_group` и `auth_permission` остались — права и группы по-прежнему из `auth`.

## Каталог магазина (лабораторная №5)

### Модели и целостность

| Модель | Что важно |
|---|---|
| `Category` | дерево любой глубины (`parent` → `self`, `on_delete=PROTECT`), `get_descendant_ids()` собирает подкатегории |
| `Product` | `DecimalField` для цен, `old_price` для скидки, `GeneratedField search_vector` (tsvector: название с весом A, описание с весом B, `config="russian"`) |
| `Review` | один отзыв от покупателя на товар (`UniqueConstraint`), оценка 1–5 (`CheckConstraint`) |

Индексы: GIN по `search_vector` и триграммный GIN по `name` (`gin_trgm_ops`).
Ограничения базы: цена больше нуля и старая цена больше текущей — попытка сохранить
нарушение возвращает `IntegrityError ... violates check constraint "product_old_price_gt_price"`,
правило держит сама база, а не форма.
Расширение `pg_trgm` ставится миграцией `0001_postgres_extensions`, которая идёт раньше
миграции моделей (иначе индекс `gin_trgm_ops` создать нельзя).

### Поиск и подсказки

- полнотекстовый поиск с русской морфологией: `Product.objects.search("ноутбуки")` находит
  «Ноутбук Lenovo», потому что словарь `russian` приводит слова к основе;
- подсказки при опечатках: `Product.objects.similar_to("наушнеки")` через `TrigramWordSimilarity`
  (порог 0.4 подобран на этом каталоге — при 0.3 подсказываются уже все смартфоны);
- синтаксис `websearch` понимает кавычки и минус-слова.

### Витрина

`/` — каталог: меню категорий, карточки со скидкой, фильтры (`q`, `category`, `price_min`,
`price_max`, `in_stock`, `on_sale`), сортировка и пагинация с сохранением фильтров в ссылке.
`/product/<slug>/` — карточка товара с отзывами; отзыв оставляет только вошедший покупатель
и только один на товар. Регистрация — `/accounts/signup/`, вход — `/accounts/login/`,
выход — POST-запросом (ссылка дала бы 405).

### API каталога

| Адрес | Что отдаёт |
|---|---|
| `/api/catalog/categories/` | все категории одним списком (без пагинации) |
| `/api/catalog/products/` | товары с теми же фильтрами, что у витрины (общий `ProductFilter`) |
| `/api/catalog/products/<slug>/reviews/` | GET — опубликованные отзывы, POST — только для вошедших |

Включена глобальная пагинация (`REST_FRAMEWORK["PAGE_SIZE"] = 12`), поэтому **ответ
`/api/employees/` изменился**: вместо простого массива теперь объект с `count`, `next`,
`previous` и `results`. Для клиентов, которые уже пользуются этим API, это ломающее
изменение: в реальном проекте его согласуют с потребителями и отражают в версии API.

### Тесты

12 тестов в `catalog/tests/`: морфология поиска, подсказки при опечатке, вложенные категории,
скрытие неактивных товаров, фильтры наличия и скидки, рейтинг только по опубликованным
отзывам, один отзыв на товар от покупателя, ограничение на старую цену, фильтры и права API
и `assertNumQueries(4)` для страницы каталога (страховка от N+1).

```bash
docker compose exec web python manage.py test catalog
```

### Наполнение каталога

```bash
docker compose exec web python manage.py seed_catalog --images
```

Команда создаёт 10 категорий и 30 товаров (фото рисуются Pillow), повторный запуск не
создаёт дублей и сообщает «новых 0».

## Доработка №8: имитация онлайн-оплаты (КТ-1)

Оплата ненастоящая: страница-заглушка «шлюза» `/payments/gateway/<номер заказа>/` показывает
сумму и даёт две кнопки — «Оплатить» и «Отменить». Нажатие отправляет подписанный POST на наш
webhook `/payments/webhook/`, то есть шлюз ведёт себя как внешняя система.

Правила, которые важно знать:

- статус `paid` стоит между `new` и `confirmed`: цепочка `new → paid → confirmed`. Оплатить можно
  только новый заказ, подтвердить — только оплаченный;
- **статус «Оплачен» ставит только платёжный шлюз**: сервис `change_status` такой переход
  запрещает, иначе менеджер мог бы подтвердить неоплаченный заказ, не оставив записи о платеже.
  Остальные переходы менеджеру доступны;
- отменить оплаченный заказ покупатель не может — для него доступна отмена только нового заказа;
  менеджер может, и тогда остатки возвращаются на склад;
- подпись обязательна: HMAC-SHA256 от тела запроса в заголовке `X-Payment-Signature`, секрет —
  переменная окружения `PAYMENT_SECRET`. Неверная подпись → 403 и ни одной записи в базе;
- повторный webhook идемпотентен: ключ — идентификатор платежа шлюза, повтор отвечает
  `200 {"status": "duplicate"}` и ничего не меняет, а уникальный индекс в базе закрывает гонку
  двух одновременных запросов;
- каждый запрос шлюза пишется в `Payment` вместе с телом (аудит попыток); неуспешная оплата
  сохраняется как `failed` и не меняет статус заказа.

Модель `Payment`: сумма, способ (карта или СБП), статус, внешний идентификатор, связь с заказом.
В API заказ отдаёт `payment_status`, `payment_url` и список `payments`, панель менеджера —
колонку «Оплачен» и попытки оплаты.

## Доработка №3: варианты товара (КТ-1)

У товара могут быть варианты (`catalog.ProductVariant`): свой артикул, своя цена, свой остаток
и признак активности. Варианты правятся inline на странице товара в админке; права inline
наследуются от прав на товар, поэтому состав прав группы «Менеджеры магазина» не изменился.

Правила, которые важно знать:

- у товара **без вариантов** цена и остаток берутся из самого товара (`Product.price`,
  `Product.stock`) — так работали корзина и заказы до этой доработки;
- у товара **с вариантами** в продаже участвуют только варианты: количество в корзине ограничено
  остатком выбранного варианта, при оформлении списывается остаток варианта, при отмене —
  возвращается. `Product.stock` и `Product.price` у таких товаров не синхронизируются с суммой
  вариантов: иначе появились бы два источника правды и они разошлись бы при первой же правке;
- в позиции заказа сохраняется снимок названия варианта, поэтому переименование варианта
  в каталоге не меняет уже оформленные заказы;
- купить больше остатка конкретного варианта нельзя, даже если у соседнего варианта остаток есть:
  сервис возвращает ошибку, заказ не создаётся, остатки откатываются;
- если у товара позже появились варианты, а в корзине осталась старая позиция без варианта,
  при оформлении покупатель увидит «Выберите вариант товара» и сможет обновить корзину.

В API варианты отдаются вложенно у товара (`variants`, `has_variants`, `available_stock`),
а у позиций корзины и заказа есть `variant_id` и `variant_name`. Для товаров без вариантов ответы
не изменились. `seed_catalog` создаёт 14 вариантов у 7 товаров.

## Прод-стенд, релизы и восстановление (лабораторная №7)

### Развёртывание стенда

```bash
cp .env.prod.example .env.prod     # заполнить POSTGRES_PASSWORD и SECRET_KEY

# Самоподписанный сертификат: ключи в репозиторий не коммитим.
# openssl из Git for Windows; в Git Bash путь к нему — /usr/bin/openssl
"/c/Program Files/Git/usr/bin/openssl.exe" req -x509 -nodes -newkey rsa:2048 -days 365 \
  -keyout nginx/certs/localhost.key -out nginx/certs/localhost.crt \
  -subj "//CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"

docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
docker compose -f docker-compose.prod.yml --env-file .env.prod ps -a
curl -k https://localhost/healthz/        # {"status": "ok", "version": "1.0.1"}
```

Цепочка запуска: `db` (healthy) → `migrate` (одноразовый контейнер применяет миграции) →
`web` (gunicorn, healthcheck по `/healthz/`) → `nginx` (80 и 443, редирект HTTP → HTTPS).
Статика и медиа живут в томах `static_data` и `media_data`, поэтому `nginx` раздаёт их сам.

Образ тегируется `shop-web:${APP_VERSION}`, поэтому откат на предыдущую версию — это
`APP_VERSION=1.0.0 … up -d --no-build` (образ предыдущего релиза уже собран).

### git-flow: релиз и hotfix

- разработка идёт в `develop`; релиз — ветка `release/x.y.z` → Pull Request в `main`
  **merge-коммитом** (не squash, чтобы коммиты релиза остались в истории `main`) → тег `vX.Y.Z` →
  слияние релиза обратно в `develop` и удаление ветки;
- hotfix — ветка от `main`, после мёржа — тег `vX.Y.Z` и слияние в `develop`;
- ветка по умолчанию — `develop`; `main` и `develop` защищены: без Pull Request туда не записать,
  force-push и удаление веток запрещены.

Версия приложения живёт в `config/__init__.py` и обязана совпадать с тегом: её отдаёт `/healthz/`,
по ней видно, что именно развёрнуто.

### Телефоны покупателей

Форма оформления заказа и API приводят номер к единому виду `+7XXXXXXXXXX`
(`orders/validators.py`): `8 (913) 123-45-67`, `+7 913 123 45 67`, `89131234567`, `9131234567`
дают `+79131234567`. Поддерживаются только российские номера: всё остальное отклоняется
сообщением «Введите российский номер телефона…» — в форме под полем, в API ответом 400.

### Резервная копия и восстановление

```bash
mkdir -p backups      # папка в .gitignore и .dockerignore: тут персональные данные покупателей

docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T db \
  pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > backups/shop-$(date +%F).dump

docker compose -f docker-compose.prod.yml --env-file .env.prod cp backups/shop-2026-12-22.dump db:/tmp/restore.dump
docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T db \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists /tmp/restore.dump'
```

`--clean` удаляет объекты перед созданием заново, `--if-exists` не даёт ругаться на то, чего нет.

## Корзина, заказы и письма (лабораторная №6)

### Как устроено

- корзина живёт в базе: `cart.Cart` — одна на пользователя, `cart.CartItem` — уникальная пара
  «корзина + товар», количество всегда больше нуля (ограничение базы);
- у гостя корзина привязана к ключу сессии и при входе **сливается** с корзиной пользователя:
  количества складываются и обрезаются по остатку, гостевая корзина удаляется;
- оформление заказа — `orders.services.place_order` внутри `transaction.atomic`: заказ и остатки
  берутся `select_for_update`, остаток уменьшается через `F("stock") - …`, позиции сохраняют
  снимок названия и цены, позиции пишутся одним `bulk_create`;
- статусы заказа — конечный автомат (`Order.TRANSITIONS`): `new → confirmed|cancelled`,
  `confirmed → shipped|cancelled`, `shipped → delivered`, `delivered` и `cancelled` — терминальные.
  Покупатель отменяет заказ только в статусе «Новый», и решение принимается по строке,
  перечитанной под блокировкой, а не по объекту в памяти;
- каждая смена статуса попадает в журнал `OrderStatusLog`: кто, когда, из какого в какой
  статус и с каким комментарием;
- письма отправляются **после COMMIT** (`transaction.on_commit` → `orders/notifications.py`),
  ошибка SMTP логируется и не ломает уже оформленный заказ. В разработке письма видны в Mailpit:
  <http://localhost:8025>.

### Почему счётчик промокода не возвращается при отмене

`PromoCode.used_count` увеличивается при оформлении и **не уменьшается** при отмене заказа.
Промокод ограничивает число оформлений, а не число успешных покупок: если возвращать счётчик,
покупатель сможет оформлять и отменять заказы сколько угодно, обходя лимит «100 использований».
Если бизнесу нужно считать только завершённые заказы, лимит проверяют не по полю, а по агрегату
заказов в статусе `delivered`.

### Доставка

Курьер — 500 ₽ и бесплатно от 5000 ₽, самовывоз бесплатный. Для курьера адрес обязателен:
за этим следит ограничение базы `courier_order_has_address` (видно в
`python manage.py sqlmigrate orders 0001 | grep courier`).

### Права ролей

Команда `setup_groups` создаёт группу «Менеджеры магазина» с 12 правами (заказы, позиции заказов,
история статусов, промокоды, просмотр и правка товаров и отзывов) и идемпотентна.
Панель заказов в admin доступна только персоналу с этими правами: смена статуса идёт через
сервис (недопустимый переход не выполняется и объясняется), удаление заказов запрещено,
суммы и статус — только для чтения. Покупатель видит только свои заказы: чужой заказ даёт 404.

### Тесты и покрытие

```bash
docker compose exec web python manage.py test --settings=config.settings.test
docker compose exec web coverage run manage.py test --settings=config.settings.test
docker compose exec web coverage report
```

Быстрые настройки (`config/settings/test.py`) подменяют хешер паролей на MD5: в тестах
медленный PBKDF2 бесполезен, а прогон ускоряется в разы. Настройки `coverage` лежат в
`pyproject.toml`, миграции и сами тесты в процент не входят.

### API корзины и заказов, JWT и права (лабораторная №6)

| Адрес | Требуемые права |
|---|---|
| `POST /api/auth/token/`, `POST /api/auth/token/refresh/` | без аутентификации |
| `GET /api/cart/`, `POST /api/cart/items/`, `PATCH|DELETE /api/cart/items/<product_id>/` | вход обязателен, корзина только своя |
| `GET|POST /api/orders/`, `GET /api/orders/<pk>/` | покупатель видит свои заказы, менеджер с `orders.view_order` — все; чужой заказ → 404 |
| `POST /api/orders/<pk>/cancel/` | только свой заказ и только из статуса «Новый» |
| `POST /api/orders/<pk>/status/` | только менеджер (`orders.change_order`), недопустимый переход → 400 |
| `GET /api/employees/…`, `/api/departments/…` | `StrictDjangoModelPermissions`: чтение требует `view_…`, запись — `add_/change_/delete_…` |
| `/api/catalog/…` | публично (`AllowAny`); отзыв — только вошедшему |

Токен получается одним запросом (`POST /api/auth/token/` с логином и паролем), прикладывается
как `Authorization: Bearer <access>`, обновляется через `token/refresh/`.

**Что изменилось в поведении API (важно для тех, кто уже им пользуется):**

1. Анонимные запросы теперь получают **401 вместо 403**: `JWTAuthentication` стоит первым в
   списке аутентификации и отдаёт заголовок `WWW-Authenticate: Bearer`, поэтому клиент понимает,
   что нужен токен, а не что не хватает прав.
2. `/api/employees/` перестал быть открытым: стандартные права DRF не проверяли чтение, и список
   сотрудников отдавался любому. Теперь чтение требует `view_employee`: аноним → 401,
   покупатель с токеном → 403.
3. Списки приходят объектом с `count`, `next`, `previous`, `results` — из-за глобальной
   пагинации, включённой в лабораторной №5.
4. Заказ курьером без адреса через API отвечает 400 с понятным текстом, а не 500 от ограничения
   базы: проверка добавлена в сервис `place_order`.

### Покрытие

```bash
docker compose exec web coverage run manage.py test --settings=config.settings.test
docker compose exec web coverage report
```

Текущий результат: **122 теста**, покрытие **94 %** (миграции, тесты и настройки в процент не
входят). `seed_catalog` намеренно не покрыт — это команда наполнения демо-данными.
Отдельно покрыта ветка «SMTP недоступен»: письмо не уходит, ошибка попадает в лог, а заказ
остаётся созданным (`orders/tests/test_notifications.py`).

## Структура

```
config/       настройки проекта (settings.py читает .env)
accounts/     своя модель пользователя, регистрация и вход
employees/    приложение «Сотрудники»: модели Employee и Department,
              admin, serializers.py, views.py (ViewSet'ы), urls.py (роутер)
catalog/      магазин: Category, Product, Review, поиск, фильтры, витрина и API
docker-compose.yml   сервис db (postgres:16)
requirements/        base.txt и dev.txt
templates/           общие шаблоны (если появятся); шаблоны магазина — в catalog/templates/
```
