/* Cardápio e carrinho da página da loja. Mantém o contrato com o servidor:
   o campo oculto #items recebe [{id, quantity, extras:[ids]}] e o preço é sempre recalculado no servidor. */
(() => {
  const form = document.querySelector('#checkout');
  if (!form) return;
  const payload = document.querySelector('#items');
  const lines = document.querySelector('#lines');
  const mode = document.querySelector('#id_mode');
  const zone = document.querySelector('#zone');
  const money = cents => (cents / 100).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
  const $ = selector => document.querySelector(selector);
  const buttons = new Map([...document.querySelectorAll('.add')].map(button => [Number(button.dataset.id), button]));
  let saved;
  try { saved = JSON.parse(payload.value); } catch { saved = []; }
  const rows = Array.isArray(saved) ? saved.filter(row => row && buttons.has(row.id) && Number.isInteger(row.quantity) && row.quantity >= 1 && row.quantity <= 20 && Array.isArray(row.extras)) : [];

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function redraw() {
    let subtotal = 0, items = 0;
    lines.replaceChildren();
    if (!rows.length) {
      const empty = el('div', 'ag-empty');
      empty.append(el('i', 'fas fa-shopping-bag'), el('span', '', 'Seu carrinho está vazio. Adicione itens do cardápio.'));
      lines.append(empty);
    }
    rows.forEach((row, index) => {
      const product = buttons.get(row.id).dataset;
      const line = el('div', 'ag-line');
      const head = el('div', 'ag-line-head');
      head.append(el('strong', '', product.name));
      const priceTag = el('span', 'ag-line-price');
      head.append(priceTag);

      const controls = el('div', 'ag-line-controls');
      const stepper = el('div', 'ag-stepper');
      const minus = el('button', '', '−'), plus = el('button', '', '+');
      minus.type = plus.type = 'button';
      minus.setAttribute('aria-label', 'Diminuir quantidade de ' + product.name);
      plus.setAttribute('aria-label', 'Aumentar quantidade de ' + product.name);
      const qty = el('span', 'ag-qty', String(row.quantity));
      minus.onclick = () => { row.quantity = Math.max(1, row.quantity - 1); redraw(); };
      plus.onclick = () => { row.quantity = Math.min(20, row.quantity + 1); redraw(); };
      stepper.append(minus, qty, plus);
      const remove = el('button', 'ag-remove');
      remove.type = 'button';
      remove.setAttribute('aria-label', 'Remover ' + product.name);
      remove.append(el('i', 'far fa-trash-alt'));
      remove.onclick = () => { rows.splice(index, 1); redraw(); };
      controls.append(stepper, remove);

      line.append(head, controls);
      const extrasBox = el('div', 'ag-extras');
      extrasBox.append($('#extras').content.cloneNode(true));
      let price = Number(product.price);
      extrasBox.querySelectorAll('input[type=checkbox]').forEach(extra => {
        const id = Number(extra.value);
        extra.checked = row.extras.includes(id);
        if (extra.checked) price += Number(extra.dataset.price);
        extra.onchange = () => {
          row.extras = [...extrasBox.querySelectorAll('input:checked')].map(input => Number(input.value));
          redraw();
        };
      });
      if (extrasBox.children.length) line.append(extrasBox);
      priceTag.textContent = money(price * row.quantity);
      subtotal += price * row.quantity;
      items += row.quantity;
      lines.append(line);
    });
    lines.querySelectorAll('.price').forEach(node => { node.textContent = '+ ' + money(Number(node.dataset.price)); });

    const delivery = mode.value === 'delivery';
    const fee = delivery ? Number(zone.selectedOptions[0]?.dataset.fee || 0) : 0;
    $('#delivery').hidden = !delivery;
    $('#fee-row').hidden = !delivery;
    $('#subtotal').textContent = money(subtotal);
    $('#fee').textContent = money(fee);
    $('#total').textContent = money(subtotal + fee);
    $('#cart-count').textContent = items;
    $('#cartbar-count').textContent = items;
    $('#cartbar-label').textContent = items === 1 ? 'item' : 'itens';
    $('#cartbar-total').textContent = money(subtotal + fee);
    $('#cartbar').hidden = !rows.length;
    payload.value = JSON.stringify(rows);
    form.querySelector('button[type=submit]').disabled = !rows.length;
  }

  function bump() {
    const badge = $('#cart-count');
    badge.classList.remove('bump');
    void badge.offsetWidth;
    badge.classList.add('bump');
  }

  buttons.forEach((button, id) => button.onclick = () => {
    const same = rows.find(row => row.id === id && !row.extras.length);
    if (same) same.quantity = Math.min(20, same.quantity + 1);
    else if (rows.length < 30) rows.push({ id, quantity: 1, extras: [] });
    redraw();
    bump();
    button.classList.add('added');
    const original = button.innerHTML;
    button.innerHTML = '<i class="fas fa-check"></i> Adicionado';
    setTimeout(() => { button.classList.remove('added'); button.innerHTML = original; }, 900);
  });

  // Busca e filtro por categoria, combinados.
  let category = '';
  function applyFilter() {
    const query = $('#search').value.trim().toLocaleLowerCase('pt-BR');
    let visible = 0;
    document.querySelectorAll('.product').forEach(card => {
      const match = (!category || card.dataset.category === category) && card.dataset.search.toLocaleLowerCase('pt-BR').includes(query);
      card.hidden = !match;
      if (match) visible += 1;
    });
    $('#nomatch').hidden = visible > 0 || !document.querySelector('.product');
  }
  $('#search').oninput = applyFilter;
  document.querySelectorAll('.ag-chip').forEach(chip => chip.onclick = () => {
    category = chip.dataset.cat;
    document.querySelectorAll('.ag-chip').forEach(other => other.classList.toggle('active', other === chip));
    applyFilter();
  });

  mode.onchange = zone.onchange = redraw;
  redraw();
})();
