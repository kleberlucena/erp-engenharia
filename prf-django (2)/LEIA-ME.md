# PRF 2027 com login (app Django)

1. Guarde a pasta antiga: `mv ~/django-site/prf ~/django-site/prf_antigo`
2. Descompacte este zip dentro de `~/django-site` (vai criar a pasta `prf/`).
3. Em `config/settings.py`, acrescente `"prf",` em `INSTALLED_APPS`.
4. Em `config/urls.py`: apague o bloco `prf_app` / `re_path(r"^prf/...")` que foi colocado antes e acrescente
   `path("prf/", include("prf.urls")),` dentro de `urlpatterns` (importe `include` de `django.urls`).
5. `python manage.py migrate`
6. `python manage.py createsuperuser --username kleber`
7. `python manage.py runserver 127.0.0.1:8001` e abra http://127.0.0.1:8001/prf/

Outras pessoas: entre como kleber > Ajustes > Gerenciar usuários (ou /prf/usuarios/).
Os usuários são os mesmos do resto do site Django.

## Atualizar uma versão já instalada
Substitua só a pasta `~/django-site/prf/app/` pela do zip (ou a pasta `prf/` inteira). Não precisa rodar migrate de novo, os dados continuam.
