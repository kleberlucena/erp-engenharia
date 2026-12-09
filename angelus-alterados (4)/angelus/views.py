import json
import uuid
from functools import wraps


from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.views import redirect_to_login
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .forms import Checkout, DeliveryZoneForm, ProductForm, SignupForm, StoreUserForm
from .models import DeliveryZone, Extra, Membership, Order, Product, Tenant
from .reports import sales_summary
from .tenancy import tenant_scope

def scoped(view):
    @wraps(view)
    def inner(request, slug, *args, **kwargs):
        tenant = get_object_or_404(Tenant, slug=slug, active=True)
        request.store_role = None
        if request.user.is_authenticated:
            request.store_role = Membership.objects.filter(tenant=tenant, user=request.user).values_list("role", flat=True).first()
        with tenant_scope(tenant):
            return view(request, tenant, *args, **kwargs)
    return inner

def staff_required(*roles):
    def decorator(view):
        @wraps(view)
        def inner(request, tenant, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), reverse("angelus:login"))
            if not (request.user.is_superuser or request.store_role in roles):
                return HttpResponseForbidden("Sua conta não tem acesso a esta área da loja.")
            return view(request, tenant, *args, **kwargs)
        return inner
    return decorator


def default_store():
    """Loja exibida na página inicial do Angelus (configurável por ANGELUS_DEFAULT_STORE)."""
    stores = Tenant.objects.filter(active=True)
    slug = getattr(settings, "ANGELUS_DEFAULT_STORE", "angelus-burguer")
    return stores.filter(slug=slug).first() or stores.order_by("name").first()


@require_safe
def index(request):
    """Página inicial: o site da loja (domínio próprio ou a loja padrão, o Angelus), já com o pedido."""
    tenant = Tenant.objects.filter(domain=request.get_host().split(":")[0].lower(), active=True).first() or default_store()
    if tenant is None:
        return render(request, "angelus/home.html", {"tenant": None})
    return shop(request, slug=tenant.slug)


@require_http_methods(["GET", "HEAD", "POST"])
def signup(request):
    """Cadastro de cliente (sem acesso à gestão: o vínculo com a loja é feito por um gestor)."""
    destination = request.POST.get("next") or request.GET.get("next") or ""
    if not url_has_allowed_host_and_scheme(destination, {request.get_host()}, request.is_secure()):
        destination = ""
    if request.user.is_authenticated:
        return redirect(destination or "angelus:home")
    form = SignupForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return redirect(destination or "angelus:home")
    return render(request, "angelus/signup.html", {"form": form, "next": destination})

def health(request):
    Tenant.objects.exists()
    return JsonResponse({"status": "ok"})

def order_items(tenant, payload):
    try:
        rows = json.loads(payload)
        if not isinstance(rows, list) or not 1 <= len(rows) <= 30:
            raise ValueError()
        products = Product.objects.filter(tenant=tenant, active=True).in_bulk()
        extras = Extra.objects.filter(tenant=tenant).in_bulk()
        items = []
        total = 0
        for row in rows:
            product = products[row["id"]]
            quantity = row["quantity"]
            selected_ids = row.get("extras", [])
            if (type(row["id"]) is not int or type(quantity) is not int
                    or not 1 <= quantity <= 20 or not isinstance(selected_ids, list)
                    or len(selected_ids) > 8 or any(type(pk) is not int for pk in selected_ids)):
                raise ValueError()
            extra_ids = set(selected_ids)
            if len(extra_ids) != len(selected_ids):
                raise ValueError()
            selected = [extras[pk] for pk in sorted(extra_ids)]
            price = product.price + sum(extra.price for extra in selected)
            total += quantity * price
            items.append({"name": product.name, "quantity": quantity,
                          "extras": [extra.name for extra in selected], "price": price})
        return items, total
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        raise ValueError("Revise os itens e adicionais do carrinho.") from None

@require_http_methods(["GET", "HEAD", "POST"])
@scoped
def shop(request, tenant):
    zones = DeliveryZone.objects.filter(tenant=tenant).order_by("name")
    form = Checkout(request.POST or None, initial={"checkout_key": uuid.uuid4()})
    form.fields["mode"].choices = [
        (key, label) for key, label in form.fields["mode"].choices
        if (key == "pickup" and tenant.pickup_enabled) or (key == "delivery" and tenant.delivery_enabled)
    ]
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        zone = zones.filter(pk=data["zone"]).first() if data["mode"] == "delivery" else None
        if data["mode"] == "delivery" and (zone is None or not data["address"]):
            form.add_error("address", "Informe uma área atendida e seu endereço.")
        else:
            try:
                items, subtotal = order_items(tenant, request.POST.get("items", ""))
            except ValueError as exc:
                form.add_error(None, str(exc))
            else:
                fee = zone.fee if zone else 0
                if subtotal + fee > 2_147_483_647:
                    form.add_error(None, "O total excede o limite permitido por pedido.")
                    return render_shop(request, tenant, form, zones)
                order, _ = Order.objects.get_or_create(
                    tenant=tenant, checkout_key=data["checkout_key"], defaults={
                        "customer": data["customer"], "address": f"{data['address']} — {zone.name}" if zone else "",
                        "mode": data["mode"], "method": data["method"], "note": data["note"],
                        "payment": "simulated" if data["method"].endswith("_demo") else "pending",
                        "items": items, "delivery_fee": fee, "total": subtotal + fee,
                    },
                )
                return redirect("angelus:tracking", slug=tenant.slug, order_id=order.pk)
    return render_shop(request, tenant, form, zones)

def render_shop(request, tenant, form, zones):
    products = list(Product.objects.filter(tenant=tenant, active=True).order_by("category", "id"))
    return render(request, "angelus/shop.html", {
        "tenant": tenant, "form": form, "zones": zones, "extras": Extra.objects.filter(tenant=tenant),
        "products": products, "categories": list(dict.fromkeys(product.category for product in products)),
    }, status=400 if request.method == "POST" else 200)

@require_safe
@scoped
def tracking(request, tenant, order_id):
    return render(request, "angelus/tracking.html", {"tenant": tenant, "order": get_object_or_404(Order, tenant=tenant, pk=order_id)})

@require_safe
@scoped
@staff_required("manager", "kitchen")
def kitchen(request, tenant):
    orders = Order.objects.filter(tenant=tenant).exclude(status__in=["done", "out"]).exclude(
        mode="delivery", status="ready",
    ).order_by("created")[:100]
    return render(request, "angelus/kitchen.html", {"tenant": tenant, "orders": orders})


@require_POST
@scoped
@staff_required("manager", "kitchen")
def advance(request, tenant, order_id):
    order = get_object_or_404(Order, tenant=tenant, pk=order_id)
    steps = {"new": "accepted", "accepted": "cooking", "cooking": "ready"}
    if order.mode == "pickup":
        steps["ready"] = "done"
    expected = request.POST.get("expected")
    if expected in steps:
        Order.objects.filter(tenant=tenant, pk=order_id, status=expected).update(status=steps[expected])
    return redirect("angelus:kitchen", slug=tenant.slug)


@require_safe
@scoped
@staff_required("manager")
def dashboard(request, tenant):
    """Gestão da loja · visão geral."""
    orders = Order.objects.filter(tenant=tenant)
    sales = sales_summary(orders, "30")
    products = Product.objects.filter(tenant=tenant)
    return render(request, "angelus/dashboard.html", {
        "tenant": tenant, "sales": sales,
        "open_orders": orders.exclude(status="done").count(),
        "active_products": products.filter(active=True).count(),
        "paused_products": products.filter(active=False).count(),
        "zones": DeliveryZone.objects.filter(tenant=tenant).count(),
        "team": Membership.objects.filter(tenant=tenant).count(),
        "orders": orders.order_by("-created")[:6],
        "top_products": sales["products"][:5],
    })


@require_http_methods(["GET", "HEAD", "POST"])
@scoped
@staff_required("manager")
def products(request, tenant):
    """Gestão da loja · cadastro de produtos."""
    items = Product.objects.filter(tenant=tenant).order_by("name")
    editable = items.select_for_update() if request.method == "POST" else items
    product = get_object_or_404(editable, pk=request.GET["produto"]) if request.GET.get("produto", "").isdigit() else None
    form = ProductForm(
        request.POST if request.method == "POST" else None, request.FILES if request.method == "POST" else None, instance=product,
    )
    old_photo = product.photo.name if product else ""
    if request.method == "POST" and form.is_valid():
        product = form.save(commit=False)
        product.tenant = tenant
        product.save()
        if old_photo and old_photo != product.photo.name:
            storage = product.photo.storage
            transaction.on_commit(lambda: storage.delete(old_photo), robust=True)
        messages.success(request, f"Produto “{product.name}” salvo.", fail_silently=True)
        return redirect("angelus:products", slug=tenant.slug)
    return render(request, "angelus/products.html", {"tenant": tenant, "products": items, "form": form})


@require_safe
@scoped
@staff_required("manager")
def sales(request, tenant):
    """Controle de vendas."""
    orders = Order.objects.filter(tenant=tenant)
    return render(request, "angelus/sales_control.html", {
        "tenant": tenant, "sales": sales_summary(orders, request.GET.get("dias")),
        "orders": orders.order_by("-created")[:30],
    })


@require_safe
@scoped
@staff_required("manager")
def hours(request, tenant):
    """Análise de horários."""
    return render(request, "angelus/hours.html", {
        "tenant": tenant, "sales": sales_summary(Order.objects.filter(tenant=tenant), request.GET.get("dias")),
    })


@require_safe
@scoped
@staff_required("manager", "delivery")
def deliveries(request, tenant):
    orders = Order.objects.filter(tenant=tenant, mode="delivery").order_by("created")
    return render(request, "angelus/deliveries.html", {
        "tenant": tenant,
        "current_orders": orders.filter(status__in=["ready", "out"]),
        "completed_orders": orders.filter(status="done").order_by("-created")[:20],
    })


@require_POST
@scoped
@staff_required("manager", "delivery")
def advance_delivery(request, tenant, order_id):
    orders = Order.objects.filter(tenant=tenant, mode="delivery")
    get_object_or_404(orders, pk=order_id)
    steps = {"ready": "out", "out": "done"}
    expected = request.POST.get("expected")
    if expected in steps:
        orders.filter(pk=order_id, status=expected).update(status=steps[expected])
    return redirect("angelus:deliveries", slug=tenant.slug)


@require_http_methods(["GET", "HEAD", "POST"])
@scoped
@staff_required("manager")
def delivery_zones(request, tenant):
    zones = DeliveryZone.objects.filter(tenant=tenant).order_by("name")
    zone = get_object_or_404(zones, pk=request.GET["area"]) if request.GET.get("area", "").isdigit() else None
    form = DeliveryZoneForm(request.POST if request.method == "POST" else None, tenant=tenant, instance=zone)
    if request.method == "POST" and form.is_valid():
        zone = form.save(commit=False)
        zone.tenant = tenant
        try:
            with transaction.atomic():
                zone.save()
        except IntegrityError:
            form.add_error("name", "Já existe uma área com esse nome.")
        else:
            return redirect("angelus:delivery_zones", slug=tenant.slug)
    return render(request, "angelus/delivery_zones.html", {"tenant": tenant, "zones": zones, "form": form})


ROLE_INFO = {
    "manager": "Acesso total: gestão, vendas, horários, equipe, cozinha e entregas.",
    "kitchen": "Vê e avança a fila de pedidos da cozinha.",
    "delivery": "Vê a fila de entregas, registra saída e confirmação.",
}


def display_name(user):
    return user.get_full_name().strip() or user.get_username()


def initials(user):
    parts = display_name(user).replace("@", " ").replace(".", " ").replace("_", " ").split()
    return ("".join(part[0] for part in parts[:2]) or "?").upper()


@require_http_methods(["GET", "HEAD", "POST"])
@scoped
@staff_required("manager")
def store_users(request, tenant):
    form = StoreUserForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                Membership.objects.create(tenant=tenant, user=user, role=form.cleaned_data["role"])
        except IntegrityError:
            form.add_error("username", "Este nome de usuário já está em uso.")
        else:
            messages.success(request, f"{display_name(user)} foi adicionado à equipe.", fail_silently=True)
            return redirect("angelus:store_users", slug=tenant.slug)
    everyone = Membership.objects.filter(tenant=tenant)
    counts = {row["role"]: row["n"] for row in everyone.values("role").annotate(n=Count("id"))}
    query = request.GET.get("q", "").strip()[:100]
    role_filter = request.GET.get("perfil", "")
    members = everyone.select_related("user").order_by("user__first_name", "user__username")
    if query:
        members = members.filter(
            Q(user__username__icontains=query) | Q(user__first_name__icontains=query) | Q(user__email__icontains=query),
        )
    if role_filter in Membership.Role.values:
        members = members.filter(role=role_filter)
    members = list(members)
    shared = set(
        Membership.objects.filter(user_id__in=[m.user_id for m in members]).exclude(tenant=tenant).values_list("user_id", flat=True),
    )
    for member in members:
        user = member.user
        member.name, member.initials = display_name(user), initials(user)
        member.is_self = user.pk == request.user.pk
        member.platform = user.is_superuser or user.is_staff
        member.shared = user.pk in shared
        # Senha e ativação são globais: só podem ser alteradas se a conta pertence apenas a esta loja.
        member.can_secure = not (member.is_self or member.platform or member.shared)
    return render(request, "angelus/store_users.html", {
        "tenant": tenant, "members": members, "form": form, "query": query, "role_filter": role_filter,
        "open_modal": request.method == "POST" and bool(form.errors),
        "counts": {"all": sum(counts.values()), **{role: counts.get(role, 0) for role in Membership.Role.values}},
        "roles": [{"value": value, "label": label, "info": ROLE_INFO[value], "count": counts.get(value, 0)}
                  for value, label in Membership.Role.choices],
    })


@require_POST
@scoped
@staff_required("manager")
def store_user_update(request, tenant, member_id):
    member = get_object_or_404(Membership.objects.select_related("user"), tenant=tenant, pk=member_id)
    user, action = member.user, request.POST.get("action")
    name = display_name(user)
    is_self = user.pk == request.user.pk
    managers = list(Membership.objects.select_for_update().filter(tenant=tenant, role="manager").values_list("pk", flat=True))
    last_manager = member.role == "manager" and managers == [member.pk]
    shared = Membership.objects.filter(user=user).exclude(tenant=tenant).exists()
    secure_ok = not (is_self or user.is_superuser or user.is_staff or shared)

    def fail(text):
        messages.error(request, text, fail_silently=True)

    if action == "role":
        role = request.POST.get("role")
        if role not in Membership.Role.values:
            fail("Perfil inválido.")
        elif is_self:
            fail("Você não pode alterar o seu próprio perfil.")
        elif last_manager and role != "manager":
            fail("A loja precisa de ao menos um gestor.")
        else:
            Membership.objects.filter(pk=member.pk).update(role=role)
            messages.success(request, f"Perfil de {name} alterado para {Membership.Role(role).label}.", fail_silently=True)
    elif action == "toggle":
        if not secure_ok:
            fail("Esta conta não pode ser ativada ou desativada por aqui.")
        else:
            user.is_active = not user.is_active
            user.save(update_fields=["is_active"])
            messages.success(request, f"Acesso de {name} {'reativado' if user.is_active else 'desativado'}.", fail_silently=True)
    elif action == "password":
        form = SetPasswordForm(user, request.POST)
        if not secure_ok:
            fail("A senha desta conta não pode ser redefinida por aqui.")
        elif not form.is_valid():
            fail("Senha não alterada: " + " ".join(message for errors in form.errors.values() for message in errors))
        else:
            form.save()
            messages.success(request, f"Senha de {name} redefinida.", fail_silently=True)
    elif action == "remove":
        if is_self:
            fail("Você não pode remover a si mesmo da loja.")
        elif last_manager:
            fail("A loja precisa de ao menos um gestor.")
        else:
            member.delete()
            messages.success(request, f"{name} foi removido da equipe.", fail_silently=True)
    else:
        fail("Ação desconhecida.")
    return redirect("angelus:store_users", slug=tenant.slug)


@require_safe
def catalog(request, slug):
    tenant = get_object_or_404(Tenant, slug=slug, active=True)
    with tenant_scope(tenant):
        rows = list(Product.objects.filter(tenant=tenant, active=True).order_by("id")
                    .values("id", "name", "category", "description", "price"))
    return JsonResponse(rows, safe=False)
