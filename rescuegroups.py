"""Read-only RescueGroups v5 catalogue with a fresh snapshot each Pacific day."""

import json
import os
import re
from functools import cache
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from matching import CITIES, Dog, FeedUnavailable

ENDPOINT = "https://api.rescuegroups.org/v5/public/animals/search/available/dogs/"
PAGE_SIZE = 100
AGE_GROUPS = {
    "baby": "puppy", "young": "puppy", "adult": "adult",
    "young adult": "adult", "senior": "senior",
}
SIZE_GROUPS = {"small": "small", "medium": "medium", "large": "large", "x-large": "large"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@cache
def bay_polygons():
    path = Path(__file__).with_name("bay-counties.geojson")
    polygons = []
    for feature in json.loads(path.read_text())["features"]:
        geometry = feature["geometry"]
        areas = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
        for rings in areas:
            xs, ys = zip(*rings[0])
            polygons.append(((min(xs), min(ys), max(xs), max(ys)), rings))
    return tuple(polygons)


def inside_ring(x, y, ring):
    inside = False
    x1, y1 = ring[-1]
    for x2, y2 in ring:
        if (y1 > y) != (y2 > y) and x < x1 + (x2 - x1) * (y - y1) / (y2 - y1):
            inside = not inside
        x1, y1 = x2, y2
    return inside


def in_bay_area(lat, lon):
    return any(
        left <= lon <= right and bottom <= lat <= top
        and inside_ring(lon, lat, rings[0])
        and not any(inside_ring(lon, lat, ring) for ring in rings[1:])
        for (left, bottom, right, top), rings in bay_polygons()
    )


def coordinates(location):
    try:
        return float(location["lat"]), float(location["lon"])
    except (KeyError, ValueError, TypeError):
        value = location.get("coordinates")
        if isinstance(value, str):
            try:
                lat, lon = value.split(",")
                return float(lat), float(lon)
            except ValueError:
                pass
        city = clean(location.get("city"))
        if location.get("state") == "CA":
            return next((entry[:2] for name, entry in CITIES.items() if name.casefold() == city.casefold()), None)
    return None


def clean(value, limit=120):
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit]


def safe_url(value):
    value = clean(value, 1000)
    if not value or re.search(r'[\s<>()[\]\\]', value):
        return ""
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ("https", "http") and parsed.hostname and not parsed.username and not parsed.password:
            return value
    except ValueError:
        pass
    return ""


def related(animal, name, included):
    references = (animal.get("relationships", {}).get(name, {}) or {}).get("data") or []
    if isinstance(references, dict):
        references = [references]
    for item in references:
        entity_id = str(item["id"])
        if (item["type"], entity_id) in included:
            yield entity_id, included[(item["type"], entity_id)]


def normalize(data, excluded):
    included = {
        (item["type"], str(item["id"])): item.get("attributes", {})
        for item in data.get("included", [])
    }
    for animal in data["data"]:
        fields = animal.get("attributes", {})
        name = clean(fields.get("name"))
        if not name or fields.get("isAdoptionPending") is True:
            continue
        org_id, org = next(related(animal, "orgs", included), ("", {}))
        org_name = clean(org.get("name"))
        if not org_name or org_id in excluded:
            continue
        locations = [location for _, location in related(animal, "locations", included)]
        # A known animal location takes precedence over its shelter's office.
        possible_locations = locations or [org]
        for location in possible_locations:
            point = coordinates(location)
            if point and in_bay_area(*point):
                cats = fields.get("isCatsOk")
                yield Dog(
                    id=f"rescuegroups:{animal['id']}", name=name,
                    city=clean(location.get("city")) or "San Francisco Bay Area",
                    size=SIZE_GROUPS.get(clean(fields.get("sizeGroup")).lower(), ""),
                    age=AGE_GROUPS.get(clean(fields.get("ageGroup")).lower(), ""),
                    cats=cats if isinstance(cats, bool) else None,
                    description=clean(fields.get("breedString")),
                    location=point, organization=org_name,
                    organization_url=safe_url(org.get("url")),
                    listing_url=safe_url(fields.get("url")) or safe_url(org.get("adoptionUrl")),
                    photo_url=safe_url(fields.get("pictureThumbnailUrl")),
                )
                break


def fetch_page(key, page, postalcode="94612"):
    query = urlencode({
        "page": page, "limit": PAGE_SIZE, "include": "locations,orgs",
        "sort": "animals.id",
        "fields[animals]": "name,ageGroup,sizeGroup,isCatsOk,isAdoptionPending,breedString,url,pictureThumbnailUrl",
        "fields[locations]": "city,state,lat,lon,coordinates",
        "fields[orgs]": "name,url,adoptionUrl,city,state,lat,lon,coordinates",
    })
    body = {"data": {"filterRadius": {"postalcode": postalcode, "miles": 100}}}
    request = Request(
        ENDPOINT + "?" + query, data=json.dumps(body).encode(), method="POST",
        headers={
            "Authorization": key, "Content-Type": "application/vnd.api+json",
            "Accept": "application/vnd.api+json",
        },
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=12) as response:
            data = json.load(response)
        if not isinstance(data.get("data"), list) or data.get("errors"):
            raise ValueError("unexpected response")
        return data
    except HTTPError as error:
        raise FeedUnavailable(f"RescueGroups returned HTTP {error.code}.") from None
    except (URLError, TimeoutError, ValueError, AttributeError):
        raise FeedUnavailable("RescueGroups could not be reached or returned an invalid response.") from None


class RescueGroups:
    def __init__(self, key_path, request=fetch_page):
        self.key_path = Path(key_path)
        self.request = request
        self.lock = Lock()
        self.snapshot_key = None
        self.dogs = ()

    def key(self):
        configured = os.environ.get("RESCUEGROUPS_API_KEY", "").strip()
        if configured:
            return configured
        try:
            return self.key_path.read_text().strip()
        except FileNotFoundError:
            return ""

    def snapshot(self, day):
        key = self.key()
        if not key:
            return None
        excluded = frozenset(os.environ.get("GOOD_HOME_EXCLUDED_ORG_IDS", "").replace(",", " ").split())
        cache_id = (day, key, excluded)
        with self.lock:
            if cache_id == self.snapshot_key:
                return self.dogs
            first = self.request(key, 1)
            pages = first.get("meta", {}).get("pages")
            if not isinstance(pages, int) or not 0 <= pages <= 50:
                raise FeedUnavailable("Unexpected RescueGroups pagination; search will be retried.")
            dogs = {dog.id: dog for dog in normalize(first, excluded)}
            for page in range(2, pages + 1):
                result = self.request(key, page)
                if result.get("meta", {}).get("pageReturned") != page:
                    raise FeedUnavailable("RescueGroups returned an incomplete search.")
                dogs.update((dog.id, dog) for dog in normalize(result, excluded))
            self.dogs = tuple(dogs.values())
            self.snapshot_key = cache_id
            return self.dogs
