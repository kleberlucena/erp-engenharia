import json
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from angelus.models import DeliveryZone, Extra, Membership, Order, Product, Tenant
from angelus.tenancy import tenant_scope

pytestmark = pytest.mark.django_db

@pytest.fixture
def stores():
    shop = Tenant.objects.create(name="Angelus", slug="angelus")
    other = Tenant.objects.create(name="Outra", slug="outra")
    return shop, other

@pytest.fixture
def catalog(stores):
    shop, _ = stores
    with tenant_scope(shop):
        product = Product.objects.create(tenant=shop, name="Clássico", category="Lanches", price=1000)
        extra = Extra.objects.create(tenant=shop, name="Queijo extra", price=100)
        zone = DeliveryZone.objects.create(tenant=shop, name="Centro", fee=300)
    return product, extra, zone

def checkout_payload(catalog):
    product, extra, zone = catalog
    return {
        "customer": "Comprador", "mode": "delivery", "zone": zone.pk,
        "address": "Rua de teste 1", "method": "pix_demo", "checkout_key": uuid.uuid4(),
        "items": json.dumps([{"id": product.pk, "quantity": 2, "extras": [extra.pk], "price": 1}]),
    }

def test_checkout_and_idempotency(client, stores, catalog):
    shop, _ = stores
    payload = checkout_payload(catalog)
    url = reverse("angelus:shop", args=[shop.slug])
    first = client.post(url, payload)
    assert first.status_code == 302
    assert client.post(url, payload)["Location"] == first["Location"]
    with tenant_scope(shop):
        order = Order.objects.get()
        assert (order.total, order.delivery_fee, order.payment) == (2500, 300, "simulated")
    assert "Comprador" not in client.get(first["Location"]).content.decode()

def test_other_store_product_and_zone_rejected(client, stores, catalog):
    shop, other = stores
    payload = checkout_payload(catalog)
    with tenant_scope(other):
        private_product = Product.objects.create(tenant=other, name="Outro item", category="Lanches", price=2)
    payload["items"] = json.dumps([{"id": private_product.pk, "quantity": 1}])
    assert client.post(reverse("angelus:shop", args=[shop.slug]), payload).status_code == 400
    assert client.post(reverse("angelus:shop", args=[other.slug]), payload).status_code == 400
    assert b"Outro item" not in client.get(f"/angelus/api/lojas/{shop.slug}/catalogo/").content

def test_kitchen_roles_order_transition_and_store_isolation(client, stores, catalog):
    shop, other = stores
    result = client.post(reverse("angelus:shop", args=[shop.slug]), checkout_payload(catalog))
    with tenant_scope(shop):
        order = Order.objects.get()
    assert client.get(result["Location"].replace("/loja/angelus/", "/loja/outra/")).status_code == 404
    kitchen = get_user_model().objects.create_user(username="cozinha")
    Membership.objects.create(tenant=shop, user=kitchen, role="kitchen")
    client.force_login(kitchen)
    for name in ["dashboard", "products", "sales", "hours", "store_users"]:
        assert client.get(reverse(f"angelus:{name}", args=[shop.slug])).status_code == 403
    assert client.get(reverse("angelus:kitchen", args=[other.slug])).status_code == 403
    url = reverse("angelus:advance", args=[shop.slug, order.pk])
    assert client.get(url).status_code == 405
    assert client.post(url, {"expected": "new"}).status_code == 302
    assert client.post(url, {"expected": "new"}).status_code == 302
    with tenant_scope(shop):
        order.refresh_from_db()
        assert order.status == "accepted"

def test_database_rls_with_no_application_filter(stores):
    from django.db import connection
    if connection.vendor != "postgresql":
        pytest.skip("RLS requer PostgreSQL.")
    shop, other = stores
    with connection.cursor() as cursor:
        cursor.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        assert cursor.fetchone() == (False, False)
    with tenant_scope(shop):
        Product.objects.create(tenant=shop, name="Item do piloto", price=200)
        with tenant_scope(other):
            assert not Product.objects.exists()
        assert Product.objects.count() == 1
    assert not Product.objects.exists()


@pytest.fixture
def manager(client, stores):
    shop, _ = stores
    user = get_user_model().objects.create_user(username="gestor-test")
    Membership.objects.create(tenant=shop, user=user, role="manager")
    client.force_login(user)
    return user


def test_product_requires_one_valid_photo_and_preserves_it_on_edit(client, stores, manager, settings, tmp_path):
    from io import BytesIO

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image

    shop, _ = stores
    settings.MEDIA_ROOT = tmp_path
    url = reverse("angelus:products", args=[shop.slug])
    data = {"name": "Hambúrguer", "category": "Lanches", "description": "Artesanal", "price": 1800, "active": "on"}
    assert "photo" in client.post(url, data).context["form"].errors
    invalid = SimpleUploadedFile("falsa.jpg", b"texto", content_type="image/jpeg")
    assert "photo" in client.post(url, {**data, "photo": invalid}).context["form"].errors
    source = BytesIO()
    Image.new("RGB", (20, 10), "green").save(source, format="PNG")
    upload = SimpleUploadedFile("lanche.png", source.getvalue(), content_type="image/png")
    assert client.post(url, {**data, "photo": upload}).status_code == 302
    with tenant_scope(shop):
        product = Product.objects.get(tenant=shop)
        assert product.photo.storage.exists(product.photo.name)
        with Image.open(product.photo) as image:
            assert image.format == "JPEG"
    assert product.photo.url.encode() in client.get(reverse("angelus:shop", args=[shop.slug])).content
    assert client.post(f"{url}?produto={product.pk}", {**data, "price": 2000}).status_code == 302
    with tenant_scope(shop):
        assert Product.objects.get(pk=product.pk).photo.name == product.photo.name


def test_delivery_queue_permissions_and_status(client, stores, manager, catalog):
    shop, other = stores
    tracking_url = client.post(reverse("angelus:shop", args=[shop.slug]), checkout_payload(catalog))["Location"]
    with tenant_scope(shop):
        order = Order.objects.get(tenant=shop)
    kitchen_url = reverse("angelus:advance", args=[shop.slug, order.pk])
    for status in ["new", "accepted", "cooking", "ready"]:
        assert client.post(kitchen_url, {"expected": status}).status_code == 302
    with tenant_scope(shop):
        order.refresh_from_db()
        assert order.status == "ready"
    delivery_url = reverse("angelus:deliveries", args=[shop.slug])
    staff = get_user_model().objects.create_user(username="entrega-test")
    Membership.objects.create(tenant=shop, user=staff, role="delivery")
    client.force_login(staff)
    assert client.get(delivery_url).context["current_orders"].get() == order
    assert client.get(reverse("angelus:deliveries", args=[other.slug])).status_code == 403
    assert client.post(kitchen_url, {"expected": "ready"}).status_code == 403
    advance_url = reverse("angelus:advance_delivery", args=[shop.slug, order.pk])
    assert client.post(advance_url, {"expected": "out"}).status_code == 302
    assert client.get(delivery_url).context["current_orders"].get().status == "ready"
    assert client.post(advance_url, {"expected": "ready"}).status_code == 302
    assert b"Saiu para entrega" in client.get(tracking_url).content
    assert client.post(advance_url, {"expected": "out"}).status_code == 302
    assert b"Entregue" in client.get(tracking_url).content
    assert client.get(delivery_url).context["completed_orders"].get().pk == order.pk


def test_manager_creates_user_and_zone_in_own_store(client, stores, manager):
    shop, other = stores
    users_url = reverse("angelus:store_users", args=[shop.slug])
    data = {"username": "equipe-entrega", "role": "delivery", "password1": "9D8_Sorgo-Forte", "password2": "9D8_Sorgo-Forte"}
    assert client.post(users_url, data).status_code == 302
    member = Membership.objects.select_related("user").get(tenant=shop, role="delivery")
    assert member.user.check_password(data["password1"])
    assert not member.user.is_staff
    assert "username" in client.post(users_url, data).context["form"].errors
    assert client.get(reverse("angelus:store_users", args=[other.slug])).status_code == 403
    zones_url = reverse("angelus:delivery_zones", args=[shop.slug])
    assert client.post(zones_url, {"name": "Centro", "fee": 500}).status_code == 302
    assert "name" in client.post(zones_url, {"name": "Centro", "fee": 600}).context["form"].errors
    assert b"Centro" in client.get(reverse("angelus:shop", args=[shop.slug])).content


def test_sales_metrics_only_count_completed_orders_and_use_local_hour(client, stores, manager, catalog):
    from datetime import datetime
    from datetime import timezone as utc

    shop, _ = stores
    payload = checkout_payload(catalog)
    shop_url = reverse("angelus:shop", args=[shop.slug])
    assert client.post(shop_url, payload).status_code == 302
    payload["checkout_key"] = uuid.uuid4()
    assert client.post(shop_url, payload).status_code == 302
    with tenant_scope(shop):
        first = Order.objects.exclude(checkout_key=payload["checkout_key"])
        first.update(status="done", created=datetime(2026, 12, 2, 2, 0, tzinfo=utc.utc))
    from unittest.mock import patch
    with patch("angelus.reports.timezone.now", return_value=datetime(2026, 12, 2, 12, 0, tzinfo=utc.utc)):
        sales = client.get(reverse("angelus:sales", args=[shop.slug]), {"dias": "7"}).context["sales"]
    assert (sales["days"], sales["count"], sales["units"], sales["revenue"], sales["ticket"]) == (7, 1, 2, 2200, 2200)
    assert sales["hourly"][23]["value"] == 1
    assert sales["daily"][1]["value"] == 2200
    assert sales["products"][0]["label"] == "Clássico"


def test_management_pages_and_back_links_point_to_angelus(client, stores, manager, catalog):
    shop, _ = stores
    home = reverse("angelus:home")
    for name in ["dashboard", "products", "sales", "hours", "store_users", "delivery_zones", "kitchen", "deliveries"]:
        response = client.get(reverse(f"angelus:{name}", args=[shop.slug]))
        assert response.status_code == 200, name
        html = response.content.decode()
        assert f'href="{home}"' in html and 'href="/"' not in html, name
    assert "Horários de pico" in client.get(reverse("angelus:hours", args=[shop.slug])).content.decode()


def test_hours_analysis_heatmap_and_dayparts(client, stores, manager, catalog):
    from datetime import datetime
    from datetime import timezone as utc
    from unittest.mock import patch

    shop, _ = stores
    payload = checkout_payload(catalog)
    assert client.post(reverse("angelus:shop", args=[shop.slug]), payload).status_code == 302
    with tenant_scope(shop):
        # 2026-12-02 é quarta-feira; 22:00 UTC = 19h em Fortaleza (faixa Jantar).
        Order.objects.update(status="done", created=datetime(2026, 12, 2, 22, 0, tzinfo=utc.utc))
    with patch("angelus.reports.timezone.now", return_value=datetime(2026, 12, 3, 12, 0, tzinfo=utc.utc)):
        sales = client.get(reverse("angelus:hours", args=[shop.slug]), {"dias": "7"}).context["sales"]
    assert (sales["peak_hour"], sales["peak_weekday"], sales["busiest_part"]) == (19, "Quarta", "Jantar")
    assert sales["heatmap"][2]["cells"][19]["value"] == 1 and sales["heatmap"][2]["cells"][19]["level"] == 4
    assert next(part for part in sales["dayparts"] if part["name"] == "Jantar")["share"] == 100


def test_user_management_roles_password_and_safeguards(client, stores, manager):
    shop, other = stores
    users_url = reverse("angelus:store_users", args=[shop.slug])
    data = {"first_name": "Maria Souza", "username": "maria", "email": "maria@exemplo.com", "role": "kitchen",
            "password1": "9D8_Sorgo-Forte", "password2": "9D8_Sorgo-Forte"}
    assert client.post(users_url, data).status_code == 302
    maria = Membership.objects.get(tenant=shop, user__username="maria")
    assert maria.user.first_name == "Maria Souza"
    found = client.get(users_url, {"q": "souza"}).context["members"]
    assert [m.user.username for m in found] == ["maria"]
    assert [m.user.username for m in client.get(users_url, {"perfil": "manager"}).context["members"]] == ["gestor-test"]
    update = reverse("angelus:store_user_update", args=[shop.slug, maria.pk])
    assert client.get(update).status_code == 405
    client.post(update, {"action": "role", "role": "delivery"})
    maria.refresh_from_db()
    assert maria.role == "delivery"
    client.post(update, {"action": "password", "new_password1": "Outra_Senha-123x", "new_password2": "Outra_Senha-123x"})
    maria.user.refresh_from_db()
    assert maria.user.check_password("Outra_Senha-123x")
    client.post(update, {"action": "toggle"})
    maria.user.refresh_from_db()
    assert not maria.user.is_active
    # O gestor não altera o próprio perfil nem se remove; a loja mantém ao menos um gestor.
    own = Membership.objects.get(tenant=shop, user=manager)
    own_url = reverse("angelus:store_user_update", args=[shop.slug, own.pk])
    client.post(own_url, {"action": "role", "role": "kitchen"})
    client.post(own_url, {"action": "remove"})
    own.refresh_from_db()
    assert own.role == "manager"
    # Conta compartilhada com outra loja: senha e ativação não podem ser alteradas por este gestor.
    Membership.objects.create(tenant=other, user=maria.user, role="kitchen")
    maria.user.is_active = True
    maria.user.save()
    client.post(update, {"action": "password", "new_password1": "Invasao_Senha-9z", "new_password2": "Invasao_Senha-9z"})
    client.post(update, {"action": "toggle"})
    maria.user.refresh_from_db()
    assert maria.user.is_active and maria.user.check_password("Outra_Senha-123x")
    client.post(update, {"action": "remove"})
    assert not Membership.objects.filter(pk=maria.pk).exists()


def test_home_is_the_store_site_without_store_picker(client, stores):
    shop, other = stores
    html = client.get(reverse("angelus:home")).content.decode()
    assert "Fazer pedido" in html and reverse("angelus:shop", args=[shop.slug]) in html
    assert "Escolha sua loja" not in html and "Outra" not in html
    assert "Entre ou cadastre-se" in html and "Continuar com Google" in html and "Continuar com Facebook" in html
    own_site = client.get(reverse("angelus:store_home", args=[other.slug])).content.decode()
    assert "Outra" in own_site and reverse("angelus:shop", args=[other.slug]) in own_site


def test_home_without_stores_shows_empty_state(client, db):
    assert "Nenhuma loja cadastrada" in client.get(reverse("angelus:home")).content.decode()


def test_signup_creates_customer_without_store_access(client, stores, settings):
    shop, _ = stores
    url = reverse("angelus:signup")
    data = {"first_name": "Ana", "email": "Ana@Exemplo.com", "password1": "9D8_Sorgo-Forte", "password2": "9D8_Sorgo-Forte"}
    assert client.post(url, data).status_code == 302
    user = get_user_model().objects.get(email="ana@exemplo.com")
    assert user.username == "ana@exemplo.com" and not (user.is_staff or user.is_superuser)
    assert not Membership.objects.filter(user=user).exists()
    assert client.get(reverse("angelus:dashboard", args=[shop.slug])).status_code == 403
    assert client.get(url)["Location"] == reverse("angelus:home")  # já logado
    client.logout()
    assert "email" in client.post(url, data).context["form"].errors
    assert client.post(url + "?next=https://evil.example/", {**data, "email": "b@exemplo.com"})["Location"] == reverse("angelus:home")
    client.logout()
    login = client.post(reverse("angelus:login"), {"username": "ana@exemplo.com", "password": "9D8_Sorgo-Forte"})
    assert login.status_code == 302


def test_social_login_buttons_are_links_when_configured(client, stores, settings):
    settings.ANGELUS_SOCIAL_LOGIN = {"google": "/accounts/google/login/", "facebook": "/accounts/facebook/login/"}
    html = client.get(reverse("angelus:login")).content.decode()
    assert 'href="/accounts/google/login/' in html and 'href="/accounts/facebook/login/' in html


def test_user_menu_lists_staff_areas_of_the_users_stores(client, stores, manager):
    html = client.get(reverse("angelus:home")).content.decode()
    shop, _ = stores
    assert reverse("angelus:dashboard", args=[shop.slug]) in html and "Entre ou cadastre-se" not in html


def test_home_has_menu_and_checkout_form_to_order_directly(client, stores, catalog):
    shop, _ = stores
    html = client.get(reverse("angelus:home")).content.decode()
    assert 'id="cardapio"' in html and 'id="checkout"' in html and "Clássico" in html
    assert f'action="{reverse("angelus:shop", args=[shop.slug])}#cart"' in html
    assert client.get(reverse("angelus:home")).context["categories"] == ["Lanches"]
    invalid = client.post(reverse("angelus:shop", args=[shop.slug]), {"customer": ""})
    assert invalid.status_code == 400 and 'id="cardapio"' in invalid.content.decode()
