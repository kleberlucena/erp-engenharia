"""Contagem de visitas: Google Tag Manager (PRF_GTM_ID, v30) ou Google Analytics direto (PRF_GA_ID, v29).

Com PRF_GTM_ID (GTM-XXXXXXX) só o Tag Manager é carregado, e a tag do Analytics é criada lá dentro; o PRF_GA_ID é
ignorado para não contar em dobro. Sem ID válido, nada do Google é carregado. A tela /prf/usuarios/ fica de fora de
propósito: a busca dela põe nome e e-mail de aluno no endereço da página, e isso não pode ir para o Google.
"""
import re

from django.utils.safestring import mark_safe

from .cobranca import conf

# Quem toca em "Não contar minhas visitas", nos termos, fica com esta marca no navegador e o Google não é carregado.
RECUSA = "prf-sem-analytics"
INICIO = """<script>
(function(){try{if(localStorage.getItem('%(recusa)s')==='1')return}catch(e){}
var s=document.createElement('script');s.async=true;s.src='https://www.googletagmanager.com/%(arquivo)s?id=%(id)s';
window.dataLayer=window.dataLayer||[];window.gtag=function(){dataLayer.push(arguments)};
"""
FIM = """document.head.appendChild(s);
})();
</script>"""
GA = INICIO + """gtag('js',new Date());
gtag('config','%(id)s',{allow_google_signals:false,allow_ad_personalization_signals:false});
""" + FIM
# O consentimento vem antes do contêiner: mede audiência, mas anúncios ficam negados mesmo que alguém crie tags deles.
GTM = INICIO + """gtag('consent','default',{analytics_storage:'granted',ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied'});
dataLayer.push({'gtm.start':new Date().getTime(),event:'gtm.js'});
""" + FIM
GTM_CORPO = ('<noscript><iframe src="https://www.googletagmanager.com/ns.html?id=%s" height="0" width="0" '
             'style="display:none;visibility:hidden"></iframe></noscript>')


def _id(nome, formato):
    v = str(conf(nome) or "").strip().upper()
    return v if re.fullmatch(formato, v) else ""


def ga_id():
    """O ID configurado, ou "" se não houver ou estiver escrito errado."""
    return _id("PRF_GA_ID", r"G-[A-Z0-9]{4,20}")


def gtm_id():
    return _id("PRF_GTM_ID", r"GTM-[A-Z0-9]{4,12}")


def ligado():
    return bool(gtm_id() or ga_id())


def codigo():
    """Vai no <head>. Só IDs já validados entram no HTML."""
    if v := gtm_id():
        return mark_safe(GTM % {"id": v, "recusa": RECUSA, "arquivo": "gtm.js"})
    if v := ga_id():
        return mark_safe(GA % {"id": v, "recusa": RECUSA, "arquivo": "gtag/js"})
    return ""


def codigo_corpo():
    """Vai logo depois do <body> (só o Tag Manager usa, para navegador sem JavaScript)."""
    v = gtm_id()
    return mark_safe(GTM_CORPO % v) if v else ""
