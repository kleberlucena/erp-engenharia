import re
from io import BytesIO

from django import forms
from django.core.files.base import ContentFile
from PIL import Image, ImageOps

from angelus.forms import BootstrapMixin, SignupForm

from .models import Cliente, Departamento, Pedido, Produto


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


# ---------------------------------------------------------------- Gestão da loja

class ReaisField(forms.CharField):
    """Campo de dinheiro digitado em reais ("25,90", "1.299,00" ou "25.9") e guardado em centavos."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.widget.attrs["maxlength"] = 14
        self.widget.attrs.update({"inputmode": "decimal", "placeholder": "0,00"})

    def prepare_value(self, value):
        if isinstance(value, int):
            reais, centavos = divmod(value, 100)
            return f"{reais},{centavos:02d}"
        return value

    def to_python(self, value):
        value = super().to_python(value).strip().replace("R$", "").replace(" ", "")
        if len(value) > 14:
            raise forms.ValidationError("Valor alto demais.")
        if not value:
            return None
        if "," in value:
            value = value.replace(".", "").replace(",", ".")
        try:
            reais, _, centavos = value.partition(".")
            if not reais.isdigit() or (centavos and not centavos.isdigit()) or len(centavos) > 2:
                raise ValueError
            total = int(reais) * 100 + int((centavos or "0").ljust(2, "0"))
        except ValueError:
            raise forms.ValidationError("Digite um valor como 25,90.") from None
        if total > 2_000_000_000:
            raise forms.ValidationError("Valor alto demais.")
        return total


class GestaoProdutoForm(BootstrapMixin, forms.ModelForm):
    preco = ReaisField(label="Preço (R$)")
    preco_antigo = ReaisField(label="Preço antigo (R$)", required=False, help_text="Opcional. Aparece riscado, como promoção.")
    foto = FotoProdutoField(required=False, widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
                            help_text="JPG, PNG ou WebP de até 8 MB.")

    class Meta:
        model = Produto
        fields = ["departamento", "nome", "slug", "descricao", "foto", "preco", "preco_antigo", "condicao",
                  "ativo", "destaque", "origem", "fornecedor"]
        widgets = {"descricao": forms.Textarea(attrs={"rows": 4})}
        labels = {"slug": "Endereço na loja", "ativo": "À venda", "destaque": "Destaque na página inicial"}
        help_texts = {"slug": "Parte final do link do produto. Só letras, números e hífen."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["slug"].required = False
        if self.instance.pk is None:
            self.fields["estoque_inicial"] = forms.IntegerField(label="Estoque inicial", min_value=0, initial=1,
                                                                widget=forms.NumberInput(attrs={"class": "form-control"}))

    def clean_slug(self):
        from django.utils.text import slugify
        slug = self.cleaned_data.get("slug") or slugify(self.cleaned_data.get("nome", ""))[:120]
        if not slug:
            raise forms.ValidationError("Informe o endereço do produto.")
        base, n = slug, 2
        while Produto.objects.filter(slug=slug).exclude(pk=self.instance.pk).exists():
            slug = f"{base}-{n}"
            n += 1
        return slug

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


class PrecoEstoqueRapidoForm(forms.Form):
    """Edição rápida na lista de produtos."""
    preco = ReaisField(label="Preço")
    estoque = forms.IntegerField(label="Estoque", min_value=0, max_value=1_000_000)
    ativo = forms.BooleanField(label="À venda", required=False)


class AjusteEstoqueForm(BootstrapMixin, forms.Form):
    TIPOS = [("entrada", "Entrada (chegou mercadoria)"), ("saida", "Saída / perda (quebrou, sumiu, doou)"),
             ("ajuste", "Contagem (o estoque certo é…)")]
    tipo = forms.ChoiceField(label="O que aconteceu?", choices=TIPOS)
    quantidade = forms.IntegerField(label="Quantidade", min_value=0, max_value=1_000_000)
    motivo = forms.CharField(label="Motivo (opcional)", required=False, max_length=150)


class DepartamentoForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Departamento
        fields = ["nome", "slug", "icone", "ordem", "ativo"]
        labels = {"slug": "Endereço na loja", "ativo": "Aparece na loja"}


class PedidoStatusForm(BootstrapMixin, forms.Form):
    status = forms.ChoiceField(label="Status", choices=[c for c in Pedido.Status.choices if c[0] != Pedido.Status.CANCELADO])
    frete = ReaisField(label="Frete (R$)", required=False)
    nota_interna = forms.CharField(label="Anotação interna", required=False, max_length=250,
                                   help_text="Só a equipe vê. Ex.: código de rastreio.")


class GestaoClienteForm(BootstrapMixin, forms.ModelForm):
    """Cadastro de cliente pela loja (venda no balcão, WhatsApp etc.)."""
    nome = forms.CharField(max_length=150)
    email = forms.EmailField(label="E-mail", required=False,
                             help_text="Se ficar vazio, o cliente não consegue entrar no site (só a loja usa o cadastro).")

    class Meta:
        model = Cliente
        fields = ["nome", "email", "telefone", "cep", "endereco", "numero", "complemento", "bairro", "cidade", "uf"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["nome"].initial = self.instance.usuario.first_name
            self.fields["email"].initial = self.instance.usuario.email

    def clean_email(self):
        from django.contrib.auth import get_user_model
        from django.db.models import Q
        email = self.cleaned_data["email"].strip().lower()
        if email:
            outros = get_user_model().objects.filter(Q(username__iexact=email) | Q(email__iexact=email))
            if self.instance.pk:
                outros = outros.exclude(pk=self.instance.usuario_id)
            if outros.exists():
                raise forms.ValidationError("Já existe uma conta com este e-mail.")
        return email

    clean_cep = ClienteForm.clean_cep
    clean_uf = ClienteForm.clean_uf

    def save(self, commit=True):
        import uuid as _uuid
        from django.contrib.auth import get_user_model
        dados = self.cleaned_data
        if self.instance.pk:
            user = self.instance.usuario
        else:
            user = get_user_model()(username=dados["email"] or f"cliente-{_uuid.uuid4().hex[:12]}")
            user.set_unusable_password()  # o cliente cria a senha em "esqueci minha senha" ou a loja define depois
        user.first_name = dados["nome"][:150]
        if dados["email"]:
            if user.username == user.email or user.username.startswith("cliente-"):
                user.username = dados["email"]
            user.email = dados["email"]
        user.save()
        cliente = super().save(commit=False)
        cliente.usuario = user
        cliente.save()
        return cliente
