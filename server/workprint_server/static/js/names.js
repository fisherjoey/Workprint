// Noms à masquer (Démarrage et Paramètres). La page ne contient jamais la liste : elle est demandée par « Voir la liste ».
(function () {
  var card = document.querySelector('.wp-names');
  if (!card) return;
  function $(sel) { return card.querySelector(sel); }
  var add = $('.wp-nadd'), see = $('.wp-nsee'), form = $('#wp-nform'), list = $('#wp-nlist'), text = $('.wp-ntext'), go = $('.wp-ngo');
  var msg = $('.wp-nmsg'), err = $('.wp-nerr'), file = $('.wp-nfile input');
  var SHOWN = 200, busy = false;
  function call(url, data) {
    var o = { credentials: 'same-origin' };
    if (data) { o.method = 'POST'; o.headers = { 'Content-Type': 'application/json' }; o.body = JSON.stringify(data); }
    return fetch(url, o).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (r.ok) return j;
        throw new Error(typeof j.detail === 'string' ? j.detail : 'La demande a échoué (' + r.status + ').');
      });
    }, function () { throw new Error('Workprint ne répond pas. Vérifie que son icône est toujours près de l’horloge.'); });
  }
  function plural(n, one, many) { return n.toLocaleString('fr-FR') + ' ' + (n < 2 ? one : many); }
  function flat(t) { return t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(); }
  function say(t) { msg.textContent = t || ''; msg.hidden = !t; }
  function ready() { go.disabled = busy || !text.value.trim(); }
  function wait(on) { busy = text.readOnly = file.disabled = on; ready(); }  // un second envoi remplacerait la réponse du premier
  function fail(e) { err.textContent = e ? e.message : ''; err.hidden = !e; ready(); }
  function button(label, cls, run) {
    var b = document.createElement('button'); b.type = 'button'; b.className = cls; b.textContent = label;
    b.addEventListener('click', function () { run(b); }); return b;
  }
  function open(panel, by, on) { panel.hidden = !on; by.setAttribute('aria-expanded', on ? 'true' : 'false'); }
  function count(n) {
    $('.wp-ncount').textContent = (n ? plural(n, 'nom', 'noms') : 'Aucun nom') + ' dans la liste';
    see.hidden = !n;
    if (!n) open(list, see, false); else if (!list.hidden) show();
  }

  function quoted(t) { return t.map(function (n) { return '« ' + n + ' »'; }).join(', '); }
  function ask(question, label, run) {
    var p = document.createElement('span'); p.className = 'wp-naside'; p.textContent = question + ' ';
    p.appendChild(button(label, 'cp', run)); msg.hidden = false; msg.appendChild(p);
  }
  function send(names, sure) {
    wait(true); fail(); say('Masquage en cours…');
    return call('/api/names', Object.assign({ text: names }, sure)).then(function (r) {
      wait(false);
      if (r.pairs.length) {
        // « Nordet ; Laval » : gardé tel quel, il ne masquerait jamais « Nordet »
        say(' ');
        ask('Rien n’est encore ajouté. ' + quoted(r.pairs) + '\u202f: est-ce le nom puis le prénom d’une même personne\u202f? Sinon, corrige la liste\u202f: un seul nom par ligne, sans la ville ni les autres colonnes.',
          'Oui, nom et prénom', function () { send(text.value, { pairs: text.value === names }); });  // liste corrigée entre-temps : on redemande
        return;
      }
      text.value = ''; ready();
      var t = r.added ? plural(r.added, 'nom ajouté', 'noms ajoutés') + (r.added < 2 ? '\u202f: « ' : ', par exemple « ') + r.example + ' ». Ce qui a déjà été noté est masqué aussi.' : r.aside.length ? '' : 'Ces noms étaient déjà dans la liste.';
      if (r.ignored) t += ' ' + plural(r.ignored, 'ligne sans nom ignorée.', 'lignes sans nom ignorées.');
      if (r.left.length) t += ' Colonnes lues\u202f: ' + quoted(r.read) + '. Colonnes laissées de côté, donc pas masquées\u202f: ' + quoted(r.left) + '.';
      say(t.trim() || ' ');
      if (r.aside.length) {
        // trop courts ou trop courants : ils masqueraient presque tous les titres, la personne décide
        ask(plural(r.aside.length, 'nom mis de côté, pas encore masqué', 'noms mis de côté, pas encore masqués') + '\u202f: ' +
          r.aside.slice(0, 12).map(function (a) { return '« ' + a.name + ' » (' + a.why + ')'; }).join(', ') + (r.aside.length > 12 ? '…' : '.') +
          ' Un nom si court ou si courant serait masqué partout où ce mot apparaît.',
          r.aside.length < 2 ? 'Le masquer quand même' : 'Les masquer quand même', function () {
          send(r.aside.map(function (a) { return '"' + a.name.replace(/"/g, '""') + '"'; }).join('\n'), { force: true });
        });
      }
      count(r.total);
    }).catch(function (e) { wait(false); say(''); fail(e); });
  }
  add.addEventListener('click', function () { open(form, add, form.hidden); if (!form.hidden) text.focus(); });
  $('.wp-ncancel').addEventListener('click', function () { text.value = ''; fail(); open(form, add, false); add.focus(); });
  text.addEventListener('input', ready);
  go.addEventListener('click', function () { send(text.value); });
  // Excel enregistre ses CSV en Windows-1252 et son « texte Unicode » en UTF-16 : les accents doivent rester justes
  function decode(buf) {
    var b = new Uint8Array(buf);
    if (b[0] === 0xFF && b[1] === 0xFE) return new TextDecoder('utf-16le').decode(buf);
    try { return new TextDecoder('utf-8', { fatal: true }).decode(buf); } catch (e) { return new TextDecoder('windows-1252').decode(buf); }
  }
  file.addEventListener('change', function () {
    var f = file.files[0]; file.value = '';
    if (!f) return;
    f.arrayBuffer().then(function (buf) { text.value = decode(buf); ready(); go.focus(); say('Vérifie la liste, puis masque ces noms.'); fail(); },
      function () { fail(new Error('Ce fichier n’a pas pu être lu.')); });
  });

  function show() {
    call('/api/names').then(function (r) {
      list.textContent = '';
      var find = document.createElement('input'), rows = document.createElement('div'), foot = document.createElement('div');
      find.type = 'search'; find.className = 'wp-text wp-find'; find.placeholder = 'Chercher'; find.autocomplete = 'off'; find.spellcheck = false;
      find.setAttribute('aria-label', 'Chercher un nom de la liste');
      rows.className = 'wp-picks'; foot.className = 'wp-pf';
      function draw() {
        var q = flat(find.value.trim());
        var hits = r.names.filter(function (n) { return flat(n).indexOf(q) >= 0; });
        rows.textContent = '';
        hits.slice(0, SHOWN).forEach(function (n) {
          var row = document.createElement('div'), name = document.createElement('span'); row.className = 'wp-nrow'; name.textContent = n; row.appendChild(name);
          var b = button('Retirer', 'h wp-unex', function () { remove({ names: [n] }); });
          b.setAttribute('aria-label', 'Retirer ' + n); row.appendChild(b); rows.appendChild(row);
        });
        if (hits.length > SHOWN) { var more = document.createElement('p'); more.className = 'wp-none'; more.textContent = 'Et ' + plural(hits.length - SHOWN, 'autre', 'autres') + '. Cherche un nom pour le trouver.'; rows.appendChild(more); }
      }
      find.addEventListener('input', draw);
      if (r.names.length > 8) list.appendChild(find);
      foot.appendChild(button('Vider la liste', 'h wp-excancel', function (b) {
        if (b.dataset.sure) { remove({ all: true }); return; }
        b.dataset.sure = '1'; b.textContent = 'Confirmer\u202f: plus aucun nom ne sera masqué';
      }));
      foot.appendChild(button('Fermer', 'h wp-excancel', function () { open(list, see, false); see.focus(); }));
      list.appendChild(rows); list.appendChild(foot); draw();
    }).catch(fail);
  }
  function remove(what) {
    call('/api/names/remove', what).then(function (r) { fail(); say('Retiré. Ce qui a déjà été masqué le reste.'); count(r.total); }).catch(fail);
  }
  see.addEventListener('click', function () { open(list, see, list.hidden); if (!list.hidden) show(); });
})();
