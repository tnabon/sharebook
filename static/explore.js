/* Carte d'exploration : les adresses de la zone affichée, avec filtres et liste par distance. */
(function () {
  var S = Sharebook;
  var VIEW_KEY = 'sharebook-view';
  var RATING_LABEL = {up: 'Recommandé', down: 'Déconseillé', mixed: 'Avis partagés'};
  var list = document.getElementById('place-list');
  var head = document.getElementById('results-head');
  var category = document.getElementById('f-category');
  var scope = document.getElementById('f-scope');
  var userPos = null, userMarker = null, markers = {}, pending = null, timer = null;

  var view = null;
  try { view = JSON.parse(localStorage.getItem(VIEW_KEY)); } catch (e) { view = null; }
  var map = S.map('map', {center: view ? view.center : [46.6, 2.4], zoom: view ? view.zoom : 6});
  // adresses proches regroupées en une pastille avec leur nombre
  var layer = L.markerClusterGroup({showCoverageOnHover: false, maxClusterRadius: 40,
    iconCreateFunction: function (cluster) {
      var n = cluster.getChildCount();
      return L.divIcon({html: '<span>' + n + '</span>', className: 'cluster', iconSize: [34, 34]});
    }}).addTo(map);

  function rating() { return document.querySelector('input[name=rating]:checked').value; }

  function load() {
    var b = map.getBounds(), c = userPos && b.contains(userPos) ? userPos : map.getCenter();
    var params = new URLSearchParams({south: b.getSouth(), west: b.getWest(), north: b.getNorth(), east: b.getEast(),
                                      lat: c.lat, lng: c.lng, category: category.value, rating: rating(),
                                      scope: scope ? scope.value : 'all'});
    if (pending) pending.abort();
    pending = new AbortController();
    fetch(SHAREBOOK.api + '?' + params, {signal: pending.signal})
      .then(function (r) { return r.json(); })
      .then(function (data) { render(data, c === userPos); })
      .catch(function (e) { if (e.name !== 'AbortError') head.textContent = 'Impossible de charger les adresses.'; });
    try { localStorage.setItem(VIEW_KEY, JSON.stringify({center: map.getCenter(), zoom: map.getZoom()})); } catch (e) {}
  }

  function scheduleLoad() { clearTimeout(timer); timer = setTimeout(load, 200); }

  function popup(p) {
    return '<strong>' + S.esc(p.name) + '</strong><br><span class="muted">' + S.esc(p.icon + ' ' + p.category) + '</span><br>' +
      '👍 ' + p.up + ' · 👎 ' + p.down + (p.contacts.length ? '<br>Avis de ' + S.esc(p.contacts.join(', ')) : '') +
      '<br><a href="' + p.url + '">Voir les avis →</a>';
  }

  function render(data, fromUser) {
    layer.clearLayers();
    markers = {};
    data.places.forEach(function (p) {
      markers[p.id] = S.marker([p.lat, p.lng], p.rating, p.icon).bindPopup(popup(p)).addTo(layer);
    });
    var n = data.total;
    head.textContent = n === 0 ? 'Aucune adresse dans cette zone. Dézoomez ou changez les filtres.'
      : n + ' adresse' + (n > 1 ? 's' : '') + ' dans cette zone' + (n > data.places.length ? ' (' + data.places.length + ' plus proches affichées)' : '')
        + ', triées par distance ' + (fromUser ? 'de vous' : 'du centre de la carte') + '.';
    list.innerHTML = data.places.map(function (p) {
      var who = p.mine ? 'Votre avis : ' + (p.mine > 0 ? '👍' : '👎') : '';
      if (p.contacts.length) who += (who ? ' · ' : '') + 'Avis de ' + p.contacts.join(', ');
      return '<li><a class="place-item" href="' + p.url + '" data-id="' + p.id + '">' +
        '<span class="place-icon place-icon-' + p.rating + '">' + S.esc(p.icon) + '</span>' +
        '<span class="place-item-body"><strong>' + S.esc(p.name) + '</strong>' +
        '<span class="muted small">' + S.esc(p.category) + ' · ' + S.distance(p.distance_m) + '</span>' +
        '<span class="small"><span class="rating rating-' + p.rating + '">' + RATING_LABEL[p.rating] + '</span> ' +
        '👍 ' + p.up + ' · 👎 ' + p.down + '</span>' +
        (who ? '<span class="muted small">' + S.esc(who) + '</span>' : '') + '</span></a></li>';
    }).join('');
  }

  // survol de la liste : ouvre le marqueur correspondant
  list.addEventListener('mouseover', function (e) {
    var item = e.target.closest('.place-item');
    var m = item && markers[item.dataset.id];
    if (m && layer.getVisibleParent(m) === m) m.openPopup();
  });

  function showUser(pos) {
    userPos = L.latLng(pos.lat, pos.lng);
    if (userMarker) userMarker.remove();
    userMarker = L.circleMarker(userPos, {radius: 8, color: '#fff', weight: 3, fillColor: S.COLORS.me, fillOpacity: 1})
      .bindTooltip('Vous êtes ici').addTo(map);
  }

  var locateButton = document.getElementById('locate');
  locateButton.addEventListener('click', function () {
    locateButton.disabled = true;
    S.locate(function (pos) {
      locateButton.disabled = false;
      showUser(pos);
      map.setView(userPos, 15);
    }, function (message) {
      locateButton.disabled = false;
      alert(message);
    });
  });

  S.autocomplete(document.getElementById('search-input'), document.getElementById('search-suggestions'),
    function (place) {
      if (place.extent) {      // [ouest, nord, est, sud]
        map.fitBounds([[place.extent[3], place.extent[0]], [place.extent[1], place.extent[2]]]);
      } else {
        map.setView([place.lat, place.lng], 16);
      }
    }, function () { return map.getCenter(); });
  document.getElementById('place-search').addEventListener('submit', function (e) { e.preventDefault(); });

  map.on('moveend', scheduleLoad);
  category.addEventListener('change', load);
  if (scope) scope.addEventListener('change', load);
  document.querySelectorAll('input[name=rating]').forEach(function (r) { r.addEventListener('change', load); });

  // déjà autorisé : on se place tout de suite autour de l'utilisateur
  if (!view && navigator.permissions) {
    navigator.permissions.query({name: 'geolocation'}).then(function (status) {
      if (status.state === 'granted') locateButton.click();
    }).catch(function () {});
  }
  load();
})();
