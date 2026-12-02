import os
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from angelus.models import DeliveryZone, Extra, Membership, Product, Tenant
from angelus.tenancy import tenant_scope

class Command(BaseCommand):
    help = "Cria dois estabelecimentos fictícios e contas para validação local."

    @transaction.atomic
    def handle(self, *args, **options):
        if os.getenv("ALLOW_DEMO_SEED") != "1":
            raise CommandError("Habilite ALLOW_DEMO_SEED=1 exclusivamente no ambiente de testes.")
        password = os.getenv("DEMO_PASSWORD", "")
        if len(password) < 12:
            raise CommandError("Defina DEMO_PASSWORD com pelo menos 12 caracteres.")
        user_model = get_user_model()
        admin, created = user_model.objects.get_or_create(
            username="plataforma", defaults={"is_superuser": True, "is_staff": True}
        )
        if created:
            admin.set_password(password)
            admin.save(update_fields=["password"])
        for slug, name, whatsapp in [
            ("angelus-burguer", "Angelus Burguer", "5583999565508"),
            ("segunda-loja", "Balcão de Teste", ""),
        ]:
            tenant, _ = Tenant.objects.get_or_create(slug=slug, defaults={"name": name, "whatsapp": whatsapp})
            for role in ["manager", "kitchen"]:
                user, created = user_model.objects.get_or_create(username=f"{role}-{slug}")
                if created:
                    user.set_password(password)
                    user.save(update_fields=["password"])
                Membership.objects.get_or_create(tenant=tenant, user=user, defaults={"role": role})
            with tenant_scope(tenant):
                for product, category, description, price in [
                    ("Clássico da Casa", "Hambúrgueres", "Pão brioche, hambúrguer, queijo e molho da casa.", 2590),
                    ("Duplo Crocante", "Hambúrgueres", "Dois hambúrgueres, cheddar e cebola crocante.", 3490),
                    ("Combo Individual", "Combos", "Hambúrguer clássico, batata e bebida.", 3990),
                    ("Refrigerante em lata", "Bebidas", "Lata de 350 ml.", 690),
                ]:
                    Product.objects.get_or_create(tenant=tenant, name=product, defaults={
                        "category": category, "description": description, "price": price,
                    })
                Extra.objects.get_or_create(tenant=tenant, name="Queijo extra", defaults={"price": 350})
                DeliveryZone.objects.get_or_create(tenant=tenant, name="Bairro demonstrativo", defaults={"fee": 650})
        self.stdout.write(self.style.SUCCESS("Empresas e contas de teste cadastradas."))
