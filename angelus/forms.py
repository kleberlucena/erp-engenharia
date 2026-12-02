from django import forms
from .models import Order, Product


class BootstrapMixin:
    """Aplica as classes do AdminLTE/Bootstrap em todos os campos."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            kind = getattr(field.widget, "input_type", "")
            if kind == "checkbox":
                field.widget.attrs["class"] = "form-check-input"
            elif kind != "hidden":
                field.widget.attrs["class"] = "form-control"


class Checkout(BootstrapMixin, forms.Form):
    customer = forms.CharField(label="Seu nome", max_length=100)
    mode = forms.ChoiceField(label="Atendimento", choices=Order._meta.get_field("mode").choices)
    zone = forms.IntegerField(label="Área de entrega", required=False)
    address = forms.CharField(label="Endereço com número", required=False, max_length=145)
    method = forms.ChoiceField(label="Pagamento", choices=Order._meta.get_field("method").choices)
    note = forms.CharField(label="Observações", required=False, max_length=250)
    checkout_key = forms.UUIDField(widget=forms.HiddenInput)


class ProductForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Product
        fields = ["name", "category", "description", "price", "active"]
        labels = {"name": "Nome", "category": "Categoria", "description": "Ingredientes / descrição", "price": "Preço em centavos", "active": "Disponível"}
