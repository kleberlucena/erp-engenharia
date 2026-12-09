# Angelus Burguer no AdminLTE

## Atualização local

Use Python 3.10 ou superior. Em uma instalação existente, mantenha o banco, as
configurações de implantação e o diretório de fotos. Aplique a atualização do
código e execute, com o ambiente virtual ativo, ao lado do `manage.py`:

```bash
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 127.0.0.1:8001
```

Entre em <http://127.0.0.1:8001/angelus/entrar/>. Na página de lojas, cada
usuário encontra um atalho de acordo com o perfil. O gestor encontra os outros
painéis no menu lateral.

Se estiver instalando do zero, use `python manage.py createsuperuser`. Em
`/admin/`, crie a loja no modelo **Tenants**. Com essa conta, abra
`/angelus/`, selecione **Gestão** da loja e crie as contas da equipe em
**Usuários**.

## Operação

- **Gestão** exibe valores em produtos por dia, pedidos por faixa de uma hora,
  ranking por quantidade, total de pedidos, ticket médio e unidades vendidas.
  Escolha 7, 30 ou 90 dias. Os indicadores usam pedidos concluídos, inclusive
  pedidos de teste, pela data e hora em que foram feitos na Paraíba. Os valores
  incluem os adicionais e excluem a taxa de entrega. O ranking usa o nome
  registrado no pedido.
- **Produtos** exige uma foto JPG, PNG ou WebP de até 8 MB e 25 megapixels no
  cadastro. A foto aparece no cardápio. Em produtos antigos sem foto, o painel
  mostra **Pendente** e pede a imagem ao salvar uma edição.
- **Áreas de entrega** permite cadastrar e editar bairros e taxas em centavos.
  Por exemplo, 650 equivale a R$ 6,50. As áreas aparecem no checkout quando a
  loja tem a modalidade de entrega habilitada.
- **Cozinha** recebe pedidos e controla o preparo. Quando um pedido de entrega
  fica pronto, ele entra na fila de **Entregas**. Ali a equipe registra a saída
  e depois confirma a entrega. A página do cliente exibe essas etapas. Pedidos
  de retirada são concluídos na cozinha.
- **Usuários** permite criar contas para a loja com os perfis Gestor, Cozinha e
  Entregas. O gestor acessa os três painéis. Cozinha e Entregas acessam seus
  respectivos painéis operacionais.

## Fotos no servidor

Em desenvolvimento, o Django serve as fotos em `/media/` a partir de
`media/`. Em produção, mantenha `MEDIA_ROOT` em um volume persistente,
gravável pelo Django, e configure o Nginx ou o servidor web para servir
`MEDIA_URL` a partir desse caminho. Inclua o volume no backup da implantação.
