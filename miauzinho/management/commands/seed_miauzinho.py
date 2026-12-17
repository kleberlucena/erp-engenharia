"""Cria os departamentos iniciais do Miauzinho. Use --demo para incluir produtos de exemplo."""
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand
from django.utils.text import slugify

from miauzinho.admin import GRUPO_GESTAO
from miauzinho.models import Departamento, Produto

DEPARTAMENTOS = [
    ("Brinquedos", "brinquedos", "fas fa-puzzle-piece"),
    ("Roupas de bebê", "roupas-de-bebe", "fas fa-baby"),
    ("Perfumaria", "perfumaria", "fas fa-spray-can"),
    ("Casa e decoração", "casa", "fas fa-home"),
    ("Acessórios", "acessorios", "fas fa-glasses"),
    ("Pets", "pets", "fas fa-paw"),
]

DEMO = [
    ("brinquedos", "Carrinho de controle remoto", 4990, "seminovo", 1),
    ("brinquedos", "Quebra-cabeça 100 peças", 1990, "usado", 1),
    ("roupas-de-bebe", "Kit 3 bodies recém-nascido", 3990, "novo", 5),
    ("roupas-de-bebe", "Macacão de inverno 6 meses", 2990, "seminovo", 1),
    ("perfumaria", "Colônia infantil 120 ml", 3490, "novo", 8),
    ("perfumaria", "Hidratante corporal lavanda", 2490, "novo", 10),
]


class Command(BaseCommand):
    help = "Cria os departamentos do Miauzinho (e produtos de exemplo com --demo)."

    def add_arguments(self, parser):
        parser.add_argument("--demo", action="store_true", help="Cria também produtos de exemplo.")

    def handle(self, *args, demo=False, **options):
        for ordem, (nome, slug, icone) in enumerate(DEPARTAMENTOS):
            Departamento.objects.get_or_create(slug=slug, defaults={"nome": nome, "icone": icone, "ordem": ordem})
        self.stdout.write(self.style.SUCCESS(f"{len(DEPARTAMENTOS)} departamentos prontos."))
        Group.objects.get_or_create(name=GRUPO_GESTAO)
        self.stdout.write(self.style.SUCCESS(f"Grupo '{GRUPO_GESTAO}' pronto."))
        if demo:
            for depto, nome, preco, condicao, estoque in DEMO:
                slug = f"demo-{slugify(nome)}"[:140]
                Produto.objects.get_or_create(slug=slug, defaults={
                    "departamento": Departamento.objects.get(slug=depto), "nome": nome, "preco": preco,
                    "condicao": condicao, "estoque": estoque, "destaque": True,
                    "descricao": "Produto de exemplo. Edite ou apague no painel."})
            self.stdout.write(self.style.SUCCESS(f"{len(DEMO)} produtos de exemplo prontos."))
