function initPropertyLocationPicker() {
    const latitudeField = document.getElementById("id_latitude");
    const longitudeField = document.getElementById("id_longitude");
    const mapElement = document.getElementById("property-location-map");
    if (!latitudeField || !longitudeField || !mapElement) {
        return;
    }

    const initial = {
        lat: Number(latitudeField.value) || 19.7515,
        lng: Number(longitudeField.value) || 75.7139
    };
    const map = new google.maps.Map(mapElement, {
        center: initial,
        zoom: latitudeField.value ? 13 : 6
    });
    const marker = new google.maps.Marker({
        map: map,
        position: initial,
        draggable: true
    });
    function setCoordinates(position) {
        const point = position.toJSON ? position.toJSON() : position;
        latitudeField.value = point.lat.toFixed(7);
        longitudeField.value = point.lng.toFixed(7);
        marker.setPosition(point);
    }
    map.addListener("click", event => setCoordinates(event.latLng));
    marker.addListener("dragend", event => setCoordinates(event.latLng));

    const search = document.getElementById("property-location-search");
    if (search) {
        const autocomplete = new google.maps.places.Autocomplete(search, {
            componentRestrictions: {country: "in"},
            fields: ["geometry", "name"]
        });
        autocomplete.addListener("place_changed", () => {
            const place = autocomplete.getPlace();
            if (!place.geometry || !place.geometry.location) {
                return;
            }
            map.setCenter(place.geometry.location);
            map.setZoom(14);
            setCoordinates(place.geometry.location);
        });
    }
}
