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
