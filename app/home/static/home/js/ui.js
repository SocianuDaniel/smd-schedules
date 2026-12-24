/* Piccole azioni delle pagine, senza script scritti nell'HTML
   (la Content-Security-Policy non li ammette). */
document.addEventListener('click', function (event) {
  var button = event.target.closest('[data-print]');
  if (button) window.print();
});
document.addEventListener('change', function (event) {
  var select = event.target.closest('select[data-autosubmit]');
  if (select && select.form) select.form.submit();
});
document.addEventListener('submit', function (event) {
  var form = event.target.closest('form[data-confirm]');
  if (form && !window.confirm(form.dataset.confirm)) event.preventDefault();
});

/* Interruttori "Nella stampa": una casella tolta mette la classe
   print-<nome> sul contenitore, che nasconde quella parte solo in stampa.
   La scelta resta nel browser (se disponibile). */
(function () {
  function remember(key, value) {
    try { window.localStorage.setItem(key, value ? '1' : '0'); } catch (e) {}
  }
  function recall(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }
  function apply(box) {
    var target = document.querySelector(box.dataset.printTarget);
    if (target) target.classList.toggle('print-' + box.dataset.printToggle, !box.checked);
  }
  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('input[data-print-toggle]').forEach(function (box) {
      var saved = recall('print-' + box.dataset.printToggle);
      if (saved !== null) box.checked = saved === '1';
      apply(box);
    });
  });
  document.addEventListener('change', function (event) {
    var box = event.target.closest('input[data-print-toggle]');
    if (!box) return;
    remember('print-' + box.dataset.printToggle, box.checked);
    apply(box);
  });
})();
