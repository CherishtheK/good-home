"""Read-only nØkill Network adoption search via its public MCP endpoint."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from matching import CITIES, Dog
from rescuegroups import AGE_GROUPS, SIZE_GROUPS, FeedUnavailable, NoRedirect, clean, safe_url

ENDPOINT = "https://www.nokillnetwork.org/mcp"
SEARCH_AREAS = (
    ("94103", 19),  # San Francisco and northern Peninsula
    ("94612", 21),  # Oakland and inner East Bay
    ("94509", 24),  # Eastern Contra Costa
    ("94550", 23),  # Tri-Valley
    ("94063", 21),  # Redwood City and southern Peninsula
    ("95113", 32),  # San Jose and Santa Clara County
    ("94901", 27),  # San Rafael and Marin
    ("94558", 34),  # Napa and Solano
    ("95401", 30),  # Sonoma County
)
AGE_NUMBER = r"(\d{1,2}(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)"
AGE_WORDS = dict(zip("one two three four five six seven eight nine ten".split(), range(1, 11)))


def age_from_listing(pet):
    provided = AGE_GROUPS.get(clean(pet.get("age")).lower())
    if provided:
        return provided
    description = clean(pet.get("description"), 1600)
    # Accept an explicit age attached to the dog, rather than any number in a bio.
    patterns = (
        rf"\b{AGE_NUMBER}[- ](year|month)[- ]old (?:dog|puppy|pup|boy|girl)\b",
        rf"\b(?:he|she|(?:{re.escape(clean(pet.get('name')))})) (?:is|was) (?:about |around |approximately )?{AGE_NUMBER} (years?|months?) old\b",
    )
    groups = set()
    for pattern in patterns:
        for raw_age, unit in re.findall(pattern, description, re.I):
            number = AGE_WORDS[raw_age.lower()] if raw_age.lower() in AGE_WORDS else float(raw_age)
            months = number if unit.lower().startswith("month") else number * 12
            if 0 < months <= 25 * 12:
                groups.add("senior" if months >= 96 else "adult" if months >= 12 else "puppy")
    return next(iter(groups)) if len(groups) == 1 else ""


def city_key(city):
    return re.sub(r"[^a-z0-9]", "", city.lower())


@cache
def locations():
    data = json.loads(Path(__file__).with_name("bay-places.json").read_text())
    data.update({city_key(name): value[:2] for name, value in CITIES.items()})
    data["greenbrae"] = [37.9499, -122.5338]  # Postal locality in central Marin.
    return data


def search_adoptable(zip_code, radius, good_with_cats):
    arguments = {"zip": zip_code, "radius": radius, "species": "dog", "limit": 25}
    if good_with_cats:
        arguments["goodWith"] = "cats"
    message = {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "search_adoptable_pets", "arguments": arguments},
    }
    request = Request(ENDPOINT, data=json.dumps(message).encode(), headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "User-Agent": "GoodHome/1.0 (Bay Area adoption watch)",
    })
    try:
        with build_opener(NoRedirect()).open(request, timeout=12) as response:
            result = json.load(response)["result"]
        if result.get("isError"):
            raise ValueError("upstream tool error")
        pets = result["structuredContent"]["pets"]
        if not isinstance(pets, list):
            raise ValueError("unexpected result")
        return pets
    except HTTPError as error:
        raise FeedUnavailable(f"nØkill Network returned HTTP {error.code}.") from None
    except (URLError, TimeoutError, ValueError, KeyError, TypeError):
        raise FeedUnavailable("nØkill Network search is unavailable.") from None


def normalize(pet, cat_filtered):
    city = clean(pet.get("city"))
    point = locations().get(city_key(city))
    url = safe_url(pet.get("url"))
    photos = pet.get("photos") or []
    photo = next((
        link for item in photos if (link := safe_url(item))
        and urlsplit(link).hostname == "media.nokillnetwork.org"
    ), "")
    name = clean(pet.get("name"))
    pet_id = str(pet.get("id", ""))
    if (
        pet.get("species") != "dog" or pet.get("section") != "adoption"
        or pet.get("state") != "CA" or not point or not name or not pet_id.isdigit()
        or not url or urlsplit(url).hostname != "www.nokillnetwork.org"
    ):
        return None
    return Dog(
        id=f"nokill:{pet_id}", name=name, city=city.title(),
        size=SIZE_GROUPS.get(clean(pet.get("size")).lower().replace("xlarge", "x-large"), ""),
        age=age_from_listing(pet),
        cats=True if cat_filtered else None,
        description=clean(pet.get("breed")), location=point, listing_url=url,
        posted_at=clean(pet.get("postedAt")), photo_url=photo,
    )


class NoKillNetwork:
    def __init__(self, request=search_adoptable, areas=SEARCH_AREAS):
        self.request = request
        self.areas = areas
        self.lock = Lock()
        self.day = None
        self.dogs = ()
        self.retry_after = 0

    def snapshot(self, day):
        with self.lock:
            if day == self.day:
                return self.dogs
            if monotonic() < self.retry_after:
                raise FeedUnavailable("nØkill Network search will retry shortly.")
            # The tool confirms cat compatibility by filtering, even when the field
            # is omitted in the returned listing. Process those matches last.
            queries = [(zip_code, radius, cats) for cats in (False, True) for zip_code, radius in self.areas]
            dogs = {}
            try:
                with ThreadPoolExecutor(max_workers=3) as workers:
                    pages = workers.map(lambda query: self.request(*query), queries)
                    for query, pets in zip(queries, pages):
                        for pet in pets:
                            dog = normalize(pet, query[2])
                            if dog:
                                dogs[dog.id] = dog
            except FeedUnavailable:
                self.retry_after = monotonic() + 65
                raise
            self.dogs = tuple(dogs.values())
            self.day = day
            return self.dogs
