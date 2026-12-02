const form = document.querySelector('#checkout');
const payload = document.querySelector('#items');
const lines = document.querySelector('#lines');
const mode = document.querySelector('#id_mode');
const zone = document.querySelector('#zone');
const money = cents => (cents / 100).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
const buttons = new Map([...document.querySelectorAll('.add')].map(button => [Number(button.dataset.id), button]));
let saved;
try { saved = JSON.parse(payload.value); } catch { saved = []; }
const rows = Array.isArray(saved) ? saved.filter(row => row && buttons.has(row.id) && Number.isInteger(row.quantity) && row.quantity >= 1 && row.quantity <= 20 && Array.isArray(row.extras)) : [];

function redraw() {
  let subtotal = 0;
  lines.replaceChildren();
  if (!rows.length) lines.textContent = 'Seu carrinho está vazio.';
  rows.forEach((row, index) => {
    const product = buttons.get(row.id).dataset;
    const line = document.createElement('div');
    line.className = 'line';
    const label = document.createElement('strong');
    label.textContent = product.name;
    const quantity = document.createElement('input');
    quantity.type = 'number';
    quantity.className = 'form-control form-control-sm';
    quantity.min = 1;
    quantity.max = 20;
    quantity.value = row.quantity;
    quantity.setAttribute('aria-label', 'Quantidade de ' + product.name);
    quantity.onchange = () => {
      row.quantity = Math.min(20, Math.max(1, Math.trunc(Number(quantity.value)) || 1));
      redraw();
    };
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'btn btn-sm btn-outline-danger';
    remove.textContent = 'Remover';
    remove.onclick = () => { rows.splice(index, 1); redraw(); };
    line.append(label, quantity, remove);
    line.append(document.querySelector('#extras').content.cloneNode(true));
    let price = Number(product.price);
    line.querySelectorAll('input[type=checkbox]').forEach(extra => {
      const id = Number(extra.value);
      extra.checked = row.extras.includes(id);
      if (extra.checked) price += Number(extra.dataset.price);
      extra.onchange = () => {
        row.extras = [...line.querySelectorAll('input:checked')].map(input => Number(input.value));
        redraw();
      };
    });
    subtotal += price * row.quantity;
    lines.append(line);
  });
  lines.querySelectorAll('.price').forEach(el => { el.textContent = money(Number(el.dataset.price)); });
  const delivery = mode.value === 'delivery';
  document.querySelector('#delivery').hidden = !delivery;
  document.querySelector('#total').textContent = money(subtotal + (delivery ? Number(zone.selectedOptions[0]?.dataset.fee || 0) : 0));
  payload.value = JSON.stringify(rows);
  form.querySelector('button[type=submit]').disabled = !rows.length;
}

buttons.forEach((button, id) => button.onclick = () => {
  if (rows.length < 30) rows.push({ id, quantity: 1, extras: [] });
  redraw();
});
document.querySelectorAll('.price').forEach(el => { el.textContent = money(Number(el.dataset.price)); });
document.querySelector('#search').oninput = event => {
  const query = event.target.value.trim().toLocaleLowerCase('pt-BR');
  document.querySelectorAll('.product').forEach(card => { card.hidden = !card.dataset.search.toLocaleLowerCase('pt-BR').includes(query); });
};
mode.onchange = zone.onchange = redraw;
redraw();
