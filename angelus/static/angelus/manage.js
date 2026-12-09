/* Comportamentos das telas de gestão (sem dependências além de jQuery/Bootstrap já carregados). */
(function () {
  "use strict";

  // Busca instantânea em tabelas: <input data-filter="#id-do-tbody">
  document.querySelectorAll("[data-filter]").forEach(function (input) {
    var rows = document.querySelectorAll(input.getAttribute("data-filter") + " tr");
    input.addEventListener("input", function () {
      var term = input.value.trim().toLowerCase();
      rows.forEach(function (row) {
        row.style.display = !term || row.textContent.toLowerCase().indexOf(term) !== -1 ? "" : "none";
      });
    });
  });

  // Envia o formulário ao trocar o <select data-autosubmit>.
  document.querySelectorAll("[data-autosubmit]").forEach(function (select) {
    select.addEventListener("change", function () { select.form.submit(); });
  });

  // Confirmação antes de ações sensíveis: <button data-confirm="texto">
  document.querySelectorAll("[data-confirm]").forEach(function (button) {
    button.addEventListener("click", function (event) {
      if (!window.confirm(button.getAttribute("data-confirm"))) { event.preventDefault(); }
    });
  });

  // Modal de redefinição de senha: preenche a ação e o nome do usuário.
  var reset = document.getElementById("reset-password");
  if (reset && window.jQuery) {
    window.jQuery(reset).on("show.bs.modal", function (event) {
      var trigger = event.relatedTarget;
      if (!trigger) { return; }
      reset.querySelector("form").setAttribute("action", trigger.getAttribute("data-action"));
      reset.querySelector("[data-fill=name]").textContent = trigger.getAttribute("data-name");
      reset.querySelectorAll("input[type=password]").forEach(function (field) { field.value = ""; });
    });
  }

  // Reabre o modal quando o servidor devolveu erros de validação.
  var pending = document.querySelector("[data-open-on-load]");
  if (pending && window.jQuery) { window.jQuery(pending).modal("show"); }
})();
