# Cobrança do Pró PRF (Pix direto, R$ 29,90 por 30 dias)

Desde a versão 22 o pagamento é **só por Pix, direto na sua chave** (por exemplo, a do C6). O Mercado Pago está desligado.

## Como funciona o pagamento
1. A pessoa cria a conta, usa o plano grátis e toca em **Assinar**. A tela **Planos** mostra o QR code, o Pix copia e cola (com o valor preenchido) e a sua chave.
2. Ela paga no banco dela, volta, escreve o nome de quem fez o Pix e toca em **Já paguei**. Isso **não libera nada**: só cria um aviso.
3. Quando você abre o app como administrador, aparece "1 pagamento Pix para conferir". Toque em **Conferir** (ou abra `/prf/usuarios/`).
4. Confira no **extrato do banco** se o valor caiu, com o mesmo nome. Print de comprovante não serve como prova.
   - **Caiu, liberar 30 dias**: o acesso é liberado na hora. Renovar antes de vencer soma os dias.
   - **Não caiu**: a pessoa vê "não localizado" e pode avisar de novo.
- O site não avisa por e-mail nem por celular: é preciso abrir o app para ver os avisos.
- Reembolso: devolva o Pix pelo app do banco e use **Gerenciar > Encerrar acesso** em `/prf/usuarios/`. Encerrar corta todo o acesso da pessoa. Se ela ainda tinha dias de um pagamento anterior, devolva esses dias com **+ dias**.
- Venceu: a pessoa volta para o plano grátis e os dados de estudo continuam guardados. Faltando 5 dias ou menos, aparece "Renovar" no app.
- Administradores (staff) sempre têm acesso. Tudo fica registrado em Admin > Pagamentos.
- Enquanto `PRF_COBRANCA_ATIVA` não for `1`, ninguém é cobrado e os usuários logados usam o app livremente.

## Ligar o Pix
1. No app do seu banco, crie uma **chave Pix aleatória**. Ela aparece para quem vai pagar; usar CPF, celular ou e-mail mostraria esse dado a qualquer pessoa com conta no site.
2. No servidor (ou no seu computador), coloque no arquivo de variáveis, por exemplo `~/django-site/.env-prf`:
```
export PRF_COBRANCA_ATIVA=1
export PRF_PIX_CHAVE='sua-chave-pix'
export PRF_PIX_NOME='Seu nome como aparece no banco'
export PRF_PIX_CIDADE='Sua cidade'
export PRF_CADASTRO_ABERTO=1
# opcionais:
# export PRF_PIX_PRAZO='até 24 horas'      (prazo de conferência mostrado na tela)
# export PRF_PLANO_PRECO=29.90  PRF_PLANO_DIAS=30  PRF_PLANO_NOME='Pró PRF - 30 dias'
```
3. Rode `source ~/django-site/.env-prf` antes de iniciar o site e reinicie. Se o site roda como serviço, as variáveis precisam estar na configuração do serviço.
4. **Teste antes de divulgar**: entre com uma conta de aluno, leia o QR code com o app de outro banco e veja se aparecem o seu nome e R$ 29,90. Não há modo de teste no Pix direto: se confirmar, é um Pix de verdade.
- Chave de celular precisa do +55: `+5583999998888`. CPF e CNPJ podem ir com ou sem pontuação.

## Mudar o preço (versão 25)
Entre como administrador, abra o menu > **Usuários e preço do plano** (`/prf/usuarios/`), escreva o preço e os dias e toque em **Salvar preço**. Muda na hora na página pública, em Planos e no QR code do Pix, sem mexer no servidor nem reiniciar.
- Depois de salvar uma vez, o valor da tela vale sempre; `PRF_PLANO_PRECO`, `PRF_PLANO_DIAS` e `PRF_PLANO_NOME` deixam de ser usados.
- Quem já pagou continua com os dias que comprou. Quem estava com o QR code antigo aberto quando o preço mudou aparece para você com o valor que viu.

## Instalar a versão nova
1. `python manage.py dumpdata prf -o ~/prf-antes.json` (cópia de segurança)
2. Troque a pasta `prf/` inteira pela do zip.
3. `python manage.py migrate`
4. Reinicie o site.
Opcional: `python manage.py test prf`.

## Três níveis de acesso (versão 25)
| Quem | O que vê |
|---|---|
| **Visitante sem login** | Em `/prf/`, a página pública: o que o site oferece, o **plano grátis**, o preço e os botões **Criar conta grátis** e **Já tenho conta**. Nada do sistema abre sem login (as APIs respondem 401). `/prf/planos/` sem login leva aos preços dessa página. |
| **Logado sem pagar (plano grátis)** | Início, **10 questões por dia de qualquer matéria**, com gabarito comentado, e **até 10 flashcards**. O resto aparece com cadeado 🔒 e, ao tocar, abre o convite para assinar. O progresso continua quando a pessoa assina. |
| **Logado com plano ativo** (ou staff) | Acesso total, sem limites. |

- **Questões**: o limite é contado **no servidor** (tabela "uso da amostra grátis", uma linha por pessoa e por dia). O servidor sorteia no banco, dando preferência às que a pessoa nunca respondeu, e só manda o gabarito depois que ela responde. Refazer a mesma questão no mesmo dia não gasta outra. Vira o dia, zera.
- **Flashcards**: o limite é de cards guardados ao mesmo tempo (10 no total, não por dia). Excluir um abre vaga. Esse limite é conferido só na tela do app, não no servidor.
- Plano vencido: a pessoa volta para o plano grátis e nada é apagado. Se ela tinha mais de 10 flashcards, os excedentes ficam guardados com cadeado e reabrem quando ela renovar.
- Limitação: as 85 questões mais antigas ainda vão junto com a página do app, com gabarito. As outras não.
- Variáveis (opcionais):
  - `PRF_AMOSTRA_QUESTOES` questões por dia (padrão `10`). `0` desliga o plano grátis: quem não pagou vai direto para Planos.
  - `PRF_AMOSTRA_FLASHCARDS` flashcards no plano grátis (padrão `10`).
  - `PRF_AMOSTRA_MATERIA` não é mais usada: o plano grátis vale para todas as matérias.
- Com `PRF_COBRANCA_ATIVA` desligada, não há plano grátis nem limite. A página pública aparece mesmo assim (desde a versão 23), com o preço e o aviso "As assinaturas abrem em breve".
- O botão **Criar conta grátis** só aparece com `PRF_CADASTRO_ABERTO=1`. Antes de ligar, coloque a proteção `prf.seguranca.SomentePRF` (LEIA-ME, versão 23). Ligue sempre junto com `PRF_COBRANCA_ATIVA=1`: com a cobrança desligada, quem se cadastra usa tudo de graça.

## Antes de vender
- Site num servidor com https e endereço fixo, com `DEBUG = False`.
- Coloque o contato e revise o texto em `prf/templates/prf/termos.html`.
- **Atenção:** quem se cadastra sozinho vira usuário do mesmo Django dos apps angelus, dashboard e obras. Se esses apps só pedem login, essas pessoas conseguiriam entrar neles. Confira se eles exigem permissão de staff antes de ligar `PRF_CADASTRO_ABERTO=1`. Os novos usuários ficam no grupo "PRF assinantes".
- Confirme com um contador como declarar a renda (CPF/carnê-leão ou MEI) e a nota fiscal.

## Mercado Pago (desligado)
O código continua no app, mas não é usado. Ele só volta a funcionar com `PRF_MP_ATIVO=1`, as credenciais `PRF_MP_ACCESS_TOKEN` e `PRF_MP_WEBHOOK_SECRET`, e **sem** `PRF_PIX_CHAVE` (se a chave Pix estiver preenchida, ela tem preferência).
