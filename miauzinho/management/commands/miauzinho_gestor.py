"""Dá (ou tira, com --remover) o acesso ao painel /miauzinho/admin/ para uma conta existente."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from miauzinho.admin import GRUPO_GESTAO


class Command(BaseCommand):
    help = "Dá acesso à gestão do Miauzinho para um usuário (e-mail ou nome de usuário)."

    def add_arguments(self, parser):
        parser.add_argument("usuario", help="E-mail ou nome de usuário da conta.")
        parser.add_argument("--remover", action="store_true", help="Tira o acesso em vez de dar.")

    def handle(self, *args, usuario, remover=False, **options):
        contas = list(get_user_model().objects.filter(Q(username__iexact=usuario) | Q(email__iexact=usuario))[:2])
        if len(contas) != 1:
            raise CommandError("Nenhuma conta encontrada." if not contas else "Mais de uma conta com esse e-mail; use o nome de usuário.")
        grupo, _ = Group.objects.get_or_create(name=GRUPO_GESTAO)
        if remover:
            contas[0].groups.remove(grupo)
            self.stdout.write(self.style.SUCCESS(f"{contas[0]} não acessa mais /miauzinho/admin/."))
        else:
            contas[0].groups.add(grupo)
            self.stdout.write(self.style.SUCCESS(f"{contas[0]} agora acessa /miauzinho/admin/."))
