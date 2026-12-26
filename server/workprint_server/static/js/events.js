// Événements bruts : les cases cochées partent dans le corps d'une requête, et l'adresse ne porte qu'un code tiré
// au hasard. Le navigateur garde les adresses dans son historique : elles ne doivent rien dire du choix.
(function () {
  var ev = document.querySelector('.wp-ev'); if (!ev) return;
  function picked(kind) {
    return Array.prototype.map.call(ev.querySelectorAll('[data-pick="' + kind + '"]:checked'), function (b) { return b.value; });
  }
  ev.querySelectorAll('[data-go]').forEach(function (b) {
    b.addEventListener('click', function () {
      fetch('/api/evenements', { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
        body: JSON.stringify({ c: ev.dataset.c, jours: picked('jour'), logiciels: picked('logiciel') }) }).then(function (r) {
        // choix refusé : la page des événements dit pourquoi, et rien n'est enregistré
        var u = (r.ok ? b.dataset.go : '/evenements?c=') + ev.dataset.c;
        if (r.ok && 'tab' in b.dataset) window.open(u, '_blank', 'noopener'); else window.location.href = u;
      }, function () { ev.querySelector('.wp-everr').hidden = false; });
    });
  });
})();
