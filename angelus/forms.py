from io import BytesIO

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.core.files.base import ContentFile
from django.db.models import Q
from PIL import Image, ImageOps

from .models import DeliveryZone, Membership, Order, Product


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


class ProductPhotoField(forms.ImageField):
    def to_python(self, data):
        if data and data.size > 8 * 1024 * 1024:
            raise forms.ValidationError("Envie uma foto de até 8 MB.")
        return super().to_python(data)


class ProductForm(BootstrapMixin, forms.ModelForm):
    photo = ProductPhotoField(
        label="Foto do produto", widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
        help_text="Uma imagem JPG, PNG ou WebP de até 8 MB.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["photo"].required = not bool(self.instance.photo)

    def clean_photo(self):
        photo = self.cleaned_data["photo"]
        if not self.files.get(self.add_prefix("photo")):
            return photo
        try:
            with Image.open(photo) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > 25_000_000:
                    raise forms.ValidationError("Use JPG, PNG ou WebP com até 25 megapixels.")
                corrected = ImageOps.exif_transpose(image).convert("RGBA")
                corrected.thumbnail((1200, 1200))
                background = Image.new("RGB", corrected.size, "white")
                background.paste(corrected, mask=corrected.getchannel("A"))
                output = BytesIO()
                background.save(output, format="JPEG", quality=88)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise forms.ValidationError("Não foi possível abrir a foto.") from exc
        return ContentFile(output.getvalue(), name="produto.jpg")

    class Meta:
        model = Product
        fields = ["name", "category", "description", "price", "photo", "active"]
        labels = {"name": "Nome", "category": "Categoria", "description": "Ingredientes / descrição", "price": "Preço em centavos", "active": "Disponível"}
        help_texts = {"price": "Em centavos: 2590 = R$ 25,90."}



class DeliveryZoneForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = DeliveryZone
        fields = ["name", "fee"]
        labels = {"name": "Bairro ou área", "fee": "Taxa em centavos"}
        help_texts = {"fee": "Em centavos: 650 = R$ 6,50."}

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant

    def clean_name(self):
        name = self.cleaned_data["name"]
        if DeliveryZone.objects.filter(tenant=self.tenant, name=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Já existe uma área com esse nome.")
        return name


class StoreUserForm(BootstrapMixin, UserCreationForm):
    role = forms.ChoiceField(label="Perfil na loja", choices=Membership.Role.choices, widget=forms.RadioSelect)

    class Meta(UserCreationForm.Meta):
        fields = ("first_name", "username", "email")
        labels = {"first_name": "Nome", "email": "E-mail"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_fields(["first_name", "username", "email", "role", "password1", "password2"])
        self.fields["first_name"].label = "Nome"
        self.fields["first_name"].widget.attrs["autocomplete"] = "name"
        self.fields["email"].label = "E-mail (opcional)"
        self.fields["username"].label = "Nome de usuário"
        self.fields["username"].help_text = "Usado para entrar. Letras, números ou @ . + - _."
        self.fields["password1"].label = "Senha"
        self.fields["password1"].help_text = "Pelo menos 8 caracteres, sem senhas comuns."
        self.fields["password2"].label = "Confirme a senha"
        self.fields["password2"].help_text = ""
        self.fields["role"].widget.attrs["class"] = "role-radio"


class SignupForm(BootstrapMixin, UserCreationForm):
    """Cadastro de cliente: o e-mail é o login."""

    class Meta(UserCreationForm.Meta):
        fields = ("first_name", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_fields(["first_name", "email", "password1", "password2"])
        self.fields["first_name"].required = self.fields["email"].required = True
        self.fields["first_name"].label = "Nome"
        self.fields["email"].label = "E-mail"
        self.fields["password1"].label = "Senha"
        self.fields["password1"].help_text = "Pelo menos 8 caracteres, sem senhas comuns."
        self.fields["password2"].label = "Confirme a senha"
        self.fields["password2"].help_text = ""

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if len(email) > 150:
            raise forms.ValidationError("Use um e-mail com até 150 caracteres.")
        if get_user_model().objects.filter(Q(username__iexact=email) | Q(email__iexact=email)).exists():
            raise forms.ValidationError("Já existe uma conta com este e-mail.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = user.email
        if commit:
            user.save()
        return user
