import json
import uuid
from functools import wraps


from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .forms import Checkout, ProductForm
from .models import DeliveryZone, Extra, Membership, Order, Product, Tenant
from .tenancy import tenant_scope

def scoped(view):
    @wraps(view)
    def inner(request, slug, *args, **kwargs):
        tenant = get_object_or_404(Tenant, slug=slug, active=True)
        with tenant_scope(tenant):
            return view(request, tenant, *args, **kwargs)
    return inner

def index(request):
    tenant = Tenant.objects.filter(domain=request.get_host().split(":")[0].lower(), active=True).first()
    if tenant:
        return redirect("angelus:shop", slug=tenant.slug)
    return render(request, "angelus/home.html", {"tenants": Tenant.objects.filter(active=True).order_by("name")})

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
    return render(request, "angelus/shop.html", {
        "tenant": tenant, "form": form, "zones": zones, "extras": Extra.objects.filter(tenant=tenant),
        "products": Product.objects.filter(tenant=tenant, active=True).order_by("category", "id"),
    }, status=400 if request.method == "POST" else 200)

@require_safe
@scoped
def tracking(request, tenant, order_id):
    return render(request, "angelus/tracking.html", {"tenant": tenant, "order": get_object_or_404(Order, tenant=tenant, pk=order_id)})

def allowed(request, tenant, roles):
    return request.user.is_authenticated and (
        request.user.is_superuser or Membership.objects.filter(tenant=tenant, user=request.user, role__in=roles).exists()
    )

@require_safe
@scoped
def kitchen(request, tenant):
    if not allowed(request, tenant, ["manager", "kitchen"]):
        return HttpResponseForbidden("Entre com uma conta autorizada para esta loja.")
    orders = Order.objects.filter(tenant=tenant).exclude(status="done").order_by("created")[:100]
    return render(request, "angelus/kitchen.html", {"tenant": tenant, "orders": orders})

@require_POST
@scoped
def advance(request, tenant, order_id):
    if not allowed(request, tenant, ["manager", "kitchen"]):
        return HttpResponseForbidden()
    order = get_object_or_404(Order.objects.select_for_update(), tenant=tenant, pk=order_id)
    steps = {"new": "accepted", "accepted": "cooking", "cooking": "ready", "ready": "done"}
    if request.POST.get("expected") == order.status and order.status in steps:
        order.status = steps[order.status]
        order.save(update_fields=["status"])
    return redirect("angelus:kitchen", slug=tenant.slug)

@require_http_methods(["GET", "HEAD", "POST"])
@scoped
def dashboard(request, tenant):
    if not allowed(request, tenant, ["manager"]):
        return HttpResponseForbidden("Entre com uma conta de gestor desta loja.")
    products = Product.objects.filter(tenant=tenant).order_by("name")
    product = get_object_or_404(products, pk=request.GET["produto"]) if request.GET.get("produto", "").isdigit() else None
    form = ProductForm(request.POST or None, instance=product)
    if request.method == "POST" and form.is_valid():
        product = form.save(commit=False)
        product.tenant = tenant
        product.save()
        return redirect("angelus:dashboard", slug=tenant.slug)
    return render(request, "angelus/dashboard.html", {"tenant": tenant, "products": products, "form": form,
        "orders": Order.objects.filter(tenant=tenant).order_by("-created")[:30]})

@require_safe
def catalog(request, slug):
    tenant = get_object_or_404(Tenant, slug=slug, active=True)
    with tenant_scope(tenant):
        rows = list(Product.objects.filter(tenant=tenant, active=True).order_by("id")
                    .values("id", "name", "category", "description", "price"))
    return JsonResponse(rows, safe=False)
