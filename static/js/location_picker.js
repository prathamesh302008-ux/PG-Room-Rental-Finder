document.addEventListener('DOMContentLoaded', () => {
  const mapElement = document.getElementById('locationMap');
  const latitudeInput = document.getElementById('id_latitude');
  const longitudeInput = document.getElementById('id_longitude');
  const locateButton = document.getElementById('locatePropertyButton');
  const mapMessage = document.getElementById('locationMapMessage');
  if (!mapElement || !latitudeInput || !longitudeInput || !window.L) return;

  let map;
  let marker;
  const hasCoordinates = latitudeInput.value && longitudeInput.value;

  const showMap = (latitude, longitude) => {
    if (!map) {
      map = L.map(mapElement).setView([latitude, longitude], 14);
      const tileLayer = L.tileLayer(window.PG_MAP_TILE_URL || 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '&copy; OpenStreetMap contributors',
        maxZoom: 19,
      }).addTo(map);
      tileLayer.on('tileerror', () => {
        mapMessage.textContent = 'Map tiles are unavailable right now. Coordinates are still saved and the listing remains usable.';
      });
      map.on('click', (event) => setLocation(event.latlng.lat, event.latlng.lng));
    } else {
      map.setView([latitude, longitude], 14);
    }
    setLocation(latitude, longitude);
    mapMessage.textContent = 'Click the map to adjust the approximate public location.';
  };

  const setLocation = (latitude, longitude) => {
    latitudeInput.value = latitude.toFixed(6);
    longitudeInput.value = longitude.toFixed(6);
    if (marker) marker.setLatLng([latitude, longitude]);
    else marker = L.marker([latitude, longitude]).addTo(map);
  };

  if (hasCoordinates) showMap(Number(latitudeInput.value), Number(longitudeInput.value));
  else mapMessage.textContent = 'Use your browser location to start the map, or enter coordinates manually. No location is assumed.';

  locateButton?.addEventListener('click', () => {
    if (!navigator.geolocation) {
      mapMessage.textContent = 'Geolocation is unavailable. Enter Maharashtra coordinates manually.';
      return;
    }
    mapMessage.textContent = 'Requesting your browser location...';
    navigator.geolocation.getCurrentPosition(
      (position) => showMap(position.coords.latitude, position.coords.longitude),
      () => { mapMessage.textContent = 'Location permission was unavailable. Enter coordinates manually.'; },
      { enableHighAccuracy: false, timeout: 10000 },
    );
  });
});
