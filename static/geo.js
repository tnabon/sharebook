/* Outils partagés : carte Leaflet, marqueurs, recherche de lieux (Photon / OpenStreetMap). */
window.Sharebook = (function () {
  var PHOTON = 'https://photon.komoot.io';
  var COLORS = {up: '#1f8a5b', down: '#c2412d', mixed: '#7b8494', me: '#1e3d73'};

  function esc(text) {
    return String(text == null ? '' : text).replace(/[&<>"']/g, function (c) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }

  function map(el, options) {
    var m = L.map(el, options);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
    }).addTo(m);
    return m;
  }

  // épingle colorée selon l'avis, avec l'emoji de la catégorie
  function marker(latlng, rating, icon) {
    var html = '<div class="pin pin-' + (COLORS[rating] ? rating : 'mixed') + '"><span>' + esc(icon || '📍') + '</span></div>';
    return L.marker(latlng, {icon: L.divIcon({html: html, className: 'pin-icon', iconSize: [34, 34],
                                              iconAnchor: [17, 41], popupAnchor: [0, -38]})});
  }

  function distance(m) {
    if (m < 1000) return Math.round(m / 10) * 10 + ' m';
    return (m / 1000).toFixed(m < 10000 ? 1 : 0).replace('.', ',') + ' km';
  }

  // "Crêperie de la Fosse, 3 Quai de la Fosse, 44000 Nantes"
  function describe(feature) {
    var p = feature.properties;
    var street = [p.housenumber, p.street].filter(Boolean).join(' ');
    var city = [p.postcode, p.city || p.town || p.village].filter(Boolean).join(' ');
    var address = [street, city].filter(Boolean).join(', ');
    var isPoi = p.osm_key && ['place', 'highway', 'boundary', 'building', 'landuse'].indexOf(p.osm_key) < 0;
    return {
      name: isPoi ? p.name : '',
      address: address || p.name || '',
      label: [p.name, address !== p.name ? address : '', p.country].filter(Boolean).join(' · '),
      lat: feature.geometry.coordinates[1], lng: feature.geometry.coordinates[0],
      kind: p.osm_value, extent: p.extent
    };
  }

  function search(text, near) {
    var url = PHOTON + '/api/?limit=6&lang=fr&q=' + encodeURIComponent(text);
    if (near) url += '&lat=' + near.lat + '&lon=' + near.lng;
    return fetch(url).then(function (r) { return r.json(); })
      .then(function (data) { return (data.features || []).map(describe); });
  }

  function reverse(latlng) {
    return fetch(PHOTON + '/reverse?lang=fr&lat=' + latlng.lat + '&lon=' + latlng.lng)
      .then(function (r) { return r.json(); })
      .then(function (data) { return data.features && data.features.length ? describe(data.features[0]) : null; });
  }

  // Liste de suggestions sous un champ de recherche ; onPick(lieu) au choix
  function autocomplete(input, list, onPick, getNear) {
    var timer = null, results = [];
    function close() { list.hidden = true; list.innerHTML = ''; }
    input.addEventListener('input', function () {
      clearTimeout(timer);
      var text = input.value.trim();
      if (text.length < 3) { close(); return; }
      timer = setTimeout(function () {
        search(text, getNear && getNear()).then(function (found) {
          results = found;
          list.innerHTML = found.map(function (f, i) {
            return '<li><button type="button" data-i="' + i + '">' + esc(f.label) + '</button></li>';
          }).join('') || '<li class="muted">Aucun résultat</li>';
          list.hidden = false;
        }).catch(close);
      }, 300);
    });
    list.addEventListener('click', function (e) {
      var button = e.target.closest('button[data-i]');
      if (!button) return;
      onPick(results[Number(button.dataset.i)]);
      close();
    });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        if (results.length && !list.hidden) { onPick(results[0]); close(); }
      } else if (e.key === 'Escape') { close(); }
    });
    document.addEventListener('click', function (e) { if (!list.contains(e.target) && e.target !== input) close(); });
  }

  function locate(onFound, onError) {
    if (!navigator.geolocation) { onError('La géolocalisation n\'est pas disponible dans ce navigateur.'); return; }
    navigator.geolocation.getCurrentPosition(function (pos) {
      onFound({lat: pos.coords.latitude, lng: pos.coords.longitude});
    }, function (err) {
      onError(err.code === 1 ? 'Position refusée : autorisez la localisation pour ce site.'
                             : 'Position introuvable pour le moment.');
    }, {enableHighAccuracy: true, timeout: 10000, maximumAge: 60000});
  }

  // catégorie Sharebook d'après le type OpenStreetMap
  var KINDS = {
    'Restaurant': ['restaurant', 'fast_food', 'food_court', 'ice_cream'],
    'Bar / Café': ['cafe', 'bar', 'pub', 'biergarten', 'wine_bar'],
    'Boulangerie / Épicerie': ['bakery', 'pastry', 'convenience', 'supermarket', 'deli', 'greengrocer', 'butcher',
                               'cheese', 'wine', 'marketplace'],
    'Hébergement': ['hotel', 'guest_house', 'hostel', 'motel', 'apartment', 'camp_site'],
    'Santé / Bien-être': ['pharmacy', 'doctors', 'dentist', 'clinic', 'hospital', 'hairdresser', 'beauty',
                          'massage', 'optician', 'physiotherapist'],
    'Loisirs / Culture': ['museum', 'cinema', 'theatre', 'arts_centre', 'library', 'park', 'gallery', 'zoo',
                          'sports_centre', 'swimming_pool'],
    'Artisan / Services': ['car_repair', 'bicycle', 'shoe_repair', 'tailor', 'laundry', 'dry_cleaning', 'locksmith']
  };
  function categoryFor(kind) {
    for (var c in KINDS) if (KINDS[c].indexOf(kind) >= 0) return c;
    return '';
  }

  return {esc: esc, map: map, marker: marker, distance: distance, search: search, reverse: reverse,
          autocomplete: autocomplete, locate: locate, categoryFor: categoryFor, COLORS: COLORS};
})();
