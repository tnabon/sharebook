/* Formulaire « Partager une adresse » : recherche du lieu, position sur la carte. */
(function () {
  var S = Sharebook;
  var lat = document.getElementById('lat'), lng = document.getElementById('lng');
  var name = document.getElementById('name'), address = document.getElementById('address');
  var category = document.getElementById('category'), status = document.getElementById('pick-status');
  // sans position choisie, on part de la dernière zone regardée sur la carte d'exploration
  var view = null;
  try { view = JSON.parse(localStorage.getItem('sharebook-view')); } catch (e) { view = null; }
  var start = lat.value ? [Number(lat.value), Number(lng.value)] : view ? view.center : [46.6, 2.4];
  var map = S.map('pick-map', {center: start, zoom: lat.value ? 17 : view ? Math.min(view.zoom, 13) : 5});
  var pin = lat.value ? S.marker(start, 'mixed').addTo(map) : null;

  function place(latlng, zoom) {
    lat.value = latlng.lat.toFixed(6);
    lng.value = latlng.lng.toFixed(6);
    if (pin) pin.setLatLng(latlng); else pin = S.marker(latlng, 'mixed').addTo(map);
    if (zoom) map.setView(latlng, zoom);
    status.textContent = 'Position choisie. Cliquez ailleurs sur la carte pour la corriger.';
  }

  function fillFrom(found, keepName) {
    if (!found) return;
    if (found.name && !keepName) name.value = found.name;
    if (found.address) address.value = found.address;
    var guess = S.categoryFor(found.kind);
    if (guess && !category.value) category.value = guess;
  }

  S.autocomplete(document.getElementById('lookup'), document.getElementById('lookup-suggestions'), function (found) {
    place(L.latLng(found.lat, found.lng), 17);
    fillFrom(found, false);
  }, function () { return pin ? pin.getLatLng() : view ? map.getCenter() : null; });

  // clic sur la carte : la position est corrigée, l'adresse retrouvée, le nom gardé
  map.on('click', function (e) {
    place(e.latlng);
    S.reverse(e.latlng).then(function (found) { fillFrom(found, true); }).catch(function () {});
  });

  document.getElementById('here').addEventListener('click', function () {
    S.locate(function (pos) {
      var latlng = L.latLng(pos.lat, pos.lng);
      place(latlng, 18);
      S.reverse(latlng).then(function (found) { fillFrom(found, Boolean(name.value)); }).catch(function () {});
    }, function (message) { alert(message); });
  });
})();
