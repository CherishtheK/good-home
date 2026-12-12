"""Live shelter listings published by the East Bay SPCA adoption widget."""

import json
from pathlib import Path, PurePosixPath
from threading import Lock
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, build_opener

from matching import CITIES, Dog
from nokill import city_key
from rescuegroups import FeedUnavailable, NoRedirect, clean

EAST_BAY_LIST = "https://eastbayspca.org/wp-json/zuri-archiver/v1/get-animals"
EAST_BAY_ADOPT = "https://eastbayspca.org/adopt"
EAST_BAY_UPLOADS = "https://eastbayspca.org/wp-content/uploads/"
CENTERS = {"Oakland": CITIES["Oakland"][:2], "Dublin": (37.7044, -121.9026)}


def east_bay_page(page):
    url = EAST_BAY_LIST + "?" + urlencode({"species": "Dog", "sort": "date", "page": page})
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "GoodHome/1.0 (adoption search)"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=10) as response:
            data = json.load(response)
        if data.get("status") != "success" or not isinstance(data.get("animals"), list):
            raise ValueError("unexpected listing response")
        return data
    except HTTPError as error:
        raise FeedUnavailable(f"East Bay SPCA returned HTTP {error.code}.") from None
    except (URLError, TimeoutError, TypeError, ValueError, AttributeError):
        raise FeedUnavailable("East Bay SPCA's list could not be loaded.") from None


def choose_photo(photos):
    if not isinstance(photos, list):
        return ""
    candidates = sorted(photos, key=lambda photo: photo.get("is_default") != "1")
    for photo in candidates:
        raw = clean(photo.get("file"), 300)
        path = PurePosixPath(raw)
        if not raw or path.is_absolute() or ".." in path.parts or ":" in raw:
            continue
        medium = (photo.get("sizes") or {}).get("medium", {}).get("file")
        if isinstance(medium, str) and PurePosixPath(medium).name == medium:
            path = path.with_name(medium)
        return EAST_BAY_UPLOADS + quote(str(path), safe="/")
    return ""


def normalize_east_bay(animal):
    animal_id = str(animal.get("animal_id", ""))
    name = clean(animal.get("name"))
    if not animal_id.isdecimal() or not name or animal.get("species") != "Dog":
        return None
    location_code = city_key(clean(animal.get("location")))
    city = next((c for c in CENTERS if location_code == "eastbayspca" + city_key(c)), "")
    photo = choose_photo(animal.get("photos"))
    if not city or not photo:
        return None
    try:
        years = int(animal["age_years"])
        age = "senior" if years >= 8 else "adult" if years >= 1 else "puppy" if years == 0 else ""
    except (KeyError, ValueError, TypeError):
        age = ""
    return Dog(
        id=f"eastbay:{animal_id}", name=name, city=city, size="", age=age, cats=None,
        description=clean(animal.get("breed_primary")), organization="East Bay SPCA",
        organization_url=EAST_BAY_ADOPT, location=CENTERS[city],
        listing_url=f"{EAST_BAY_ADOPT}#{animal_id}", photo_url=photo,
        posted_at=clean(animal.get("intake_date")),
    )


class EastBaySPCA:
    def __init__(self, request=east_bay_page, clock=monotonic):
        self.request = request
        self.clock = clock
        self.lock = Lock()
        self.expires = -1
        self.dogs = ()

    def snapshot(self, day):
        with self.lock:
            now = self.clock()
            if now < self.expires:
                return self.dogs
            dogs = {}
            for page in range(1, 11):
                data = self.request(page)
                animals = data["animals"]
                try:
                    count = int(data["count"])
                except (KeyError, TypeError, ValueError):
                    raise FeedUnavailable("East Bay SPCA returned invalid pagination.") from None
                for entry in animals:
                    if dog := normalize_east_bay(entry):
                        dogs[dog.id] = dog
                if not animals or page * 20 >= count:
                    self.dogs = tuple(dogs.values())
                    self.expires = now + 60
                    return self.dogs
            raise FeedUnavailable("East Bay SPCA's list exceeded the expected page count.")


def oakland_demo(day):
    """Dated records checked on Oakland's official list in the browser."""
    document = json.loads(Path(__file__).with_name("oakland-demo.json").read_text())
    if day != document["checked_on"]:
        return ()
    return tuple(
        Dog(
            id=f"rescuegroups:{animal_id}", name=name, city="Oakland",
            size="", age="adult", cats=None, description=breed,
            organization="Oakland Animal Services", organization_url=document["source"],
            location=CENTERS["Oakland"],
            listing_url=f"https://www.oaklandanimalservices.org/adopt/animal?animalId={animal_id}",
            photo_url=f"https://cdn.rescuegroups.org/5970/pictures/animals/{animal_id[:5]}/{animal_id}/{image_id}.jpg?width=420",
            source_note=f"Official list checked {day}. Confirm availability on the original listing.",
        )
        for animal_id, name, breed, image_id in document["listings"]
    )


class LocalShelters:
    def __init__(self, east_bay=None):
        self.east_bay = east_bay or EastBaySPCA()

    def snapshot(self, day):
        oakland = oakland_demo(day)
        try:
            return (*self.east_bay.snapshot(day), *oakland)
        except FeedUnavailable:
            if oakland:
                return oakland
            raise
