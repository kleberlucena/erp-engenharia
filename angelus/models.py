import uuid
from django.conf import settings
from django.db import models

class Tenant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField("nome", max_length=120)
    slug = models.SlugField(unique=True)
    domain = models.CharField("domínio", max_length=253, unique=True, null=True, blank=True)
    active = models.BooleanField("ativo", default=True)
    delivery_enabled = models.BooleanField("delivery", default=True)
    pickup_enabled = models.BooleanField("retirada", default=True)
    whatsapp = models.CharField(max_length=20, blank=True)

    def __str__(self):
        return self.name

class Membership(models.Model):
    class Role(models.TextChoices):
        MANAGER = "manager", "Gestor"
        KITCHEN = "kitchen", "Cozinha"
        DELIVERY = "delivery", "Entregas"

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(max_length=12, choices=Role.choices)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "user"], name="one_role_per_tenant")]

class Scoped(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)

    class Meta:
        abstract = True

def product_photo_path(product, filename):
    return f"angelus/products/{product.tenant_id}/{uuid.uuid4().hex}.jpg"


class Product(Scoped):
    name = models.CharField(max_length=100)
    category = models.CharField(max_length=50)
    description = models.CharField(max_length=300)
    price = models.PositiveIntegerField()
    active = models.BooleanField(default=True)
    photo = models.ImageField(upload_to=product_photo_path, blank=True)

class Extra(Scoped):
    name = models.CharField(max_length=100)
    price = models.PositiveIntegerField()

class DeliveryZone(Scoped):
    name = models.CharField(max_length=100)
    fee = models.PositiveIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "name"], name="unique_delivery_zone")]

class Order(Scoped):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    customer = models.CharField(max_length=100)
    address = models.CharField(max_length=250, blank=True)
    mode = models.CharField(max_length=10, choices=[("pickup", "Retirada"), ("delivery", "Entrega")])
    method = models.CharField(max_length=12, choices=[("pix_demo", "Pix simulado"), ("card_demo", "Cartão simulado"), ("cash", "Dinheiro no atendimento"), ("terminal", "Cartão no atendimento")])
    payment = models.CharField(max_length=12, choices=[("pending", "Pendente"), ("simulated", "Simulado"), ("received", "Recebido")], default="pending")
    status = models.CharField(max_length=12, choices=[("new", "Recebido"), ("accepted", "Aceito"), ("cooking", "Em preparo"), ("ready", "Pronto"), ("out", "Saiu para entrega"), ("done", "Concluído")], default="new")
    items = models.JSONField()
    total = models.PositiveIntegerField()
    delivery_fee = models.PositiveIntegerField()
    checkout_key = models.UUIDField()
    note = models.CharField(max_length=250, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "checkout_key"], name="order_idempotency")]
        indexes = [models.Index(fields=["tenant", "status", "-created"], name="angelus_order_tenant_status_ix")]
