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
    assert client.get(reverse("angelus:dashboard", args=[shop.slug])).status_code == 403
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
