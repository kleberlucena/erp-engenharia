/* Animações da página inicial: revelar ao rolar e carrossel de destaques. */
(function () {
  "use strict";
  var items = document.querySelectorAll("[data-reveal]");
  if (!("IntersectionObserver" in window)) {
    items.forEach(function (el) { el.classList.add("in"); });
  } else {
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) { entry.target.classList.add("in"); observer.unobserve(entry.target); }
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -40px 0px" });
    items.forEach(function (el, index) {
      el.style.transitionDelay = (index % 4) * 70 + "ms";
      observer.observe(el);
    });
  }

  var rail = document.querySelector("[data-rail]");
  if (rail) {
    document.querySelectorAll("[data-scroll]").forEach(function (button) {
      button.addEventListener("click", function () {
        rail.scrollBy({ left: Number(button.getAttribute("data-scroll")) * rail.clientWidth * 0.8, behavior: "smooth" });
      });
    });
  }
})();
