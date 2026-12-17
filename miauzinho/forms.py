import re
from io import BytesIO

from django import forms
from django.core.files.base import ContentFile
from PIL import Image, ImageOps

from angelus.forms import BootstrapMixin, SignupForm

from .models import Cliente, Pedido, Produto


class CadastroForm(SignupForm):
    """Cadastro de cliente do Miauzinho: o e-mail é o login (mesmo padrão do Angelus)."""
    telefone = forms.CharField(label="WhatsApp", max_length=20, required=False,
                               widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "tel",
                                                             "placeholder": "(83) 99999-9999"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_fields(["first_name", "email", "telefone", "password1", "password2"])

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            Cliente.objects.update_or_create(usuario=user, defaults={"telefone": self.cleaned_data.get("telefone", "")})
        return user


class ClienteForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ["telefone", "cep", "endereco", "numero", "complemento", "bairro", "cidade", "uf"]

    def clean_cep(self):
        cep = re.sub(r"\D", "", self.cleaned_data["cep"])
        if cep and len(cep) != 8:
            raise forms.ValidationError("O CEP tem 8 números.")
        return f"{cep[:5]}-{cep[5:]}" if cep else ""

    def clean_uf(self):
        return self.cleaned_data["uf"].strip().upper()


class CheckoutForm(BootstrapMixin, forms.Form):
    entrega = forms.ChoiceField(label="Como quer receber?", choices=Pedido.Entrega.choices, widget=forms.RadioSelect)
    observacao = forms.CharField(label="Observações", required=False, max_length=250)
    checkout_key = forms.UUIDField(widget=forms.HiddenInput)


class FotoProdutoField(forms.ImageField):
    def to_python(self, data):
        if data and data.size > 8 * 1024 * 1024:
            raise forms.ValidationError("Envie uma foto de até 8 MB.")
        return super().to_python(data)


def normalizar_foto(foto):
    """Converte para JPEG de até 1200 px, corrige a rotação do celular e tira o fundo transparente."""
    try:
        with Image.open(foto) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > 25_000_000:
                raise forms.ValidationError("Use JPG, PNG ou WebP com até 25 megapixels.")
            corrigida = ImageOps.exif_transpose(image).convert("RGBA")
            corrigida.thumbnail((1200, 1200))
            fundo = Image.new("RGB", corrigida.size, "white")
            fundo.paste(corrigida, mask=corrigida.getchannel("A"))
            saida = BytesIO()
            fundo.save(saida, format="JPEG", quality=88)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise forms.ValidationError("Não foi possível abrir a foto.") from exc
    return ContentFile(saida.getvalue(), name="produto.jpg")


class ProdutoAdminForm(forms.ModelForm):
    foto = FotoProdutoField(required=False, widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
                            help_text="JPG, PNG ou WebP de até 8 MB.")

    class Meta:
        model = Produto
        fields = "__all__"

    def clean_foto(self):
        foto = self.cleaned_data["foto"]
        if self.files.get(self.add_prefix("foto")):
            return normalizar_foto(foto)
        return foto

    def clean(self):
        dados = super().clean()
        antigo, preco = dados.get("preco_antigo"), dados.get("preco")
        if antigo is not None and preco is not None and antigo <= preco:
            self.add_error("preco_antigo", "O preço antigo precisa ser maior que o preço atual.")
        return dados
