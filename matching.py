"""Persistent daily adoption watches shared by the CLI and ASI:One agent."""

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
from zoneinfo import ZoneInfo

BAY_TIME = ZoneInfo("America/Los_Angeles")


class FeedUnavailable(RuntimeError):
    """A provider did not return a usable snapshot."""

CITIES = {
    "San Francisco": (37.7749, -122.4194, r"san francisco|\bsf\b|旧金山|三藩市"),
    "Oakland": (37.8044, -122.2712, r"\b(?:oakland|okland)\b|奥克兰"),
    "Berkeley": (37.8715, -122.2730, r"berkeley|伯克利"),
    "Alameda": (37.7652, -122.2416, r"alameda|阿拉米达"),
    "San Mateo": (37.5630, -122.3255, r"san mateo|圣马特奥"),
    "San Jose": (37.3382, -121.8863, r"san jos[eé]|圣何塞"),
    "Milpitas": (37.43314, -121.89093, r"\bmilpitas\b|苗必达|米尔皮塔斯"),
    "Palo Alto": (37.4419, -122.1430, r"palo alto|帕洛阿尔托"),
    "Fremont": (37.5483, -121.9886, r"fremont|弗里蒙特"),
    "Walnut Creek": (37.9101, -122.0652, r"walnut creek|核桃溪"),
    "San Rafael": (37.9735, -122.5311, r"san rafael|圣拉斐尔"),
}
SIZES = {
    "small": r"\bsmall\b|小型|小体型|小只",
    "medium": r"\bmedium\b|中型|中等体型",
    "large": r"\blarge\b|大型|大体型|大只",
}
AGES = {
    "puppy": r"\bpupp(?:y|ies)\b|幼犬|幼年",
    "adult": r"\badults?\b|成年|成犬",
    "senior": r"\bseniors?\b|老年|高龄",
}
CAT_FRIENDLY = r"\b(?:have|with|around|likes?|accepts?) (?:my |a )?cats?\b|\bcat[ -]friendly\b|家里有猫|能和猫|与猫相处|对猫友好|猫友好|能跟猫"
CAT_NOT_FRIENDLY = r"\b(?:not cat[ -]friendly|no cats?|can.t live with cats?)\b|不能和猫|不对猫友好"
NO_PUPPIES = r"\b(?:not (?:a )?|no |exclude |without )(?:puppy|puppies)\b|不要幼犬|排除幼犬"


@dataclass(frozen=True)
class Dog:
    id: str
    name: str
    city: str
    size: str
    age: str
    cats: bool | None
    description: str
    release: int = 0
    location: tuple[float, float] | None = None
    organization: str = ""
    organization_url: str = ""
    listing_url: str = ""
    posted_at: str = ""
    photo_url: str = ""
    source_note: str = ""


DOGS = (
    Dog("demo-miso", "Miso", "Oakland", "small", "adult", True, "A quiet terrier mix who likes short walks."),
    Dog("demo-pepper", "Pepper", "San Mateo", "small", "adult", True, "An easygoing lap dog who lived with a cat."),
    Dog("demo-juniper", "Juniper", "Berkeley", "medium", "adult", None, "A curious mixed breed who loves sniffing trails."),
    Dog("demo-basil", "Basil", "San Jose", "large", "puppy", None, "A bouncy young shepherd mix."),
    Dog("demo-winnie", "Winnie", "Alameda", "small", "senior", True, "A gentle senior with excellent nap manners."),
    Dog("demo-olive", "Olive", "Berkeley", "small", "adult", True, "A compact terrier mix who settled well around cats.", 1),
    Dog("demo-scout", "Scout", "Palo Alto", "medium", "adult", False, "A playful hiking companion who needs a cat-free home.", 1),
)


@dataclass(frozen=True)
class Watch:
    size: str = ""
    age: str = ""
    cats: bool = False
    city: str = ""
    radius: float | None = None
    allergy_note: bool = False

    def summary(self):
        area = "San Francisco Bay Area"
        if self.city:
            area = f"within {self.radius:g} miles of {self.city} (approx.)"
        age = "adult or senior" if self.age == "adult_or_senior" else self.age or "any age"
        parts = [area, self.size or "any size", age]
        if self.cats:
            parts.append("confirmed cat-friendly")
        if self.allergy_note:
            parts.append("allergy concern noted")
        return " · ".join(parts)


def parse_watch(text, previous_city="", allow_partial=False):
    def pick(patterns):
        values = [key for key, pattern in patterns.items() if re.search(pattern, text, re.I)]
        if len(values) > 1:
            raise ValueError("Choose one size and one age per watch, or leave either out.")
        return next(iter(values), "")

    if re.search(CAT_NOT_FRIENDLY, text, re.I):
        raise ValueError("For cats, this demo supports 'cat-friendly' or leaving cats unspecified.")
    size = pick(SIZES)
    excludes_puppies = bool(re.search(NO_PUPPIES, text, re.I))
    age_text = re.sub(NO_PUPPIES, "", text, flags=re.I)
    ages = [key for key, pattern in AGES.items() if re.search(pattern, age_text, re.I)]
    if len(ages) > 1 and set(ages) != {"adult", "senior"}:
        raise ValueError("Choose puppy, adult, senior, or adult and senior.")
    if excludes_puppies and "puppy" in ages:
        raise ValueError("Should I include puppies or look only for adult and senior dogs?")
    age = "adult_or_senior" if len(ages) == 2 or (excludes_puppies and not ages) else next(iter(ages), "")
    cats = bool(re.search(CAT_FRIENDLY, text, re.I))
    city = pick({name: city[2] for name, city in CITIES.items()})
    distance = re.search(r"(\d+(?:\.\d+)?)\s*(miles?\b|mi\b|英里|km\b|kilometers?\b|公里)", text, re.I)
    if distance and not city:
        city = previous_city
    if distance and not city and not allow_partial:
        raise ValueError("Add a Bay Area city with the radius, such as 'within 30 miles of Oakland'.")
    radius = 30 if city else None
    if distance:
        radius = float(distance[1])
        if re.match(r"km|kilo|公里", distance[2], re.I):
            radius /= 1.609344
        if not 0 < radius <= 100:
            raise ValueError("Choose a radius greater than 0 and up to 100 miles.")
    if not allow_partial and not any((size, age, cats, city)) and not re.search(r"bay area|湾区|\bany\b|都行|不限", text, re.I):
        raise ValueError("Mention a Bay Area city, size, age or cat compatibility. Say 'any dog in the Bay Area' to browse broadly.")
    return Watch(size, age, cats, city, radius)


def distance_miles(city, dog):
    lat_a, lon_a, *_ = CITIES[city]
    lat_b, lon_b = dog.location or CITIES[dog.city][:2]
    a, b = radians(lat_a), radians(lat_b)
    haversine = sin((b - a) / 2) ** 2 + cos(a) * cos(b) * sin(radians(lon_b - lon_a) / 2) ** 2
    return 3958.76 * 2 * asin(sqrt(haversine))


def matches(watch, dog):
    ages = ("adult", "senior") if watch.age == "adult_or_senior" else (watch.age,)
    return (
        (not watch.size or watch.size == dog.size)
        and (not watch.age or dog.age in ages)
        and (not watch.cats or dog.cats is True)
        and (not watch.city or distance_miles(watch.city, dog) <= watch.radius)
    )


def bay_day():
    return datetime.now(BAY_TIME).date()


class Store:
    def __init__(self, path, clock=bay_day, feed=None, fallback=None, local_shelter=None, application_url=""):
        self.path = Path(path)
        self.clock = clock
        self.feed = feed
        self.fallback = fallback
        self.local_shelter = local_shelter
        self.application_url = application_url.rstrip("/")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS watches (
                    owner TEXT PRIMARY KEY, size TEXT NOT NULL, age TEXT NOT NULL,
                    cats INT NOT NULL, city TEXT NOT NULL, radius REAL,
                    started TEXT NOT NULL, last_run TEXT, demo_release INT NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS matches (
                    owner TEXT NOT NULL REFERENCES watches(owner) ON DELETE CASCADE,
                    dog TEXT NOT NULL, found TEXT NOT NULL, shown INT NOT NULL DEFAULT 0,
                    PRIMARY KEY (owner, dog)
                );
                CREATE TABLE IF NOT EXISTS intake (owner TEXT PRIMARY KEY, draft TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS application_choices (owner TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS application_drafts (
                    owner TEXT PRIMARY KEY, payload TEXT NOT NULL, expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS application_downloads (
                    token TEXT PRIMARY KEY, owner TEXT NOT NULL, payload TEXT NOT NULL, expires INTEGER NOT NULL
                );
            """)
            with db:
                db.execute("BEGIN IMMEDIATE")
                columns = {row["name"] for row in db.execute("PRAGMA table_info(watches)")}
                if "last_source" not in columns:
                    db.execute("ALTER TABLE watches ADD COLUMN last_source TEXT NOT NULL DEFAULT 'demo'")
                if "allergy_note" not in columns:
                    db.execute("ALTER TABLE watches ADD COLUMN allergy_note INT NOT NULL DEFAULT 0")

    @property
    def source(self):
        if self.feed and self.feed.key():
            return "rescuegroups"
        return "nokill" if self.fallback else "demo"

    def catalogue(self, day, source):
        if source == "demo":
            return DOGS
        provider = self.feed if source == "rescuegroups" else self.fallback
        local, local_error = (), None
        if self.local_shelter:
            try:
                local = self.local_shelter.snapshot(day)
            except FeedUnavailable as error:
                local_error = error
        try:
            dogs = provider.snapshot(day)
        except FeedUnavailable:
            if local:
                return local
            raise
        if dogs is None:
            raise RuntimeError("RescueGroups configuration changed; retry search.")
        if local_error and not dogs:
            raise local_error
        # Oakland's original listing shares the RescueGroups animal ID, when that provider is enabled.
        return tuple({dog.id: dog for dog in (*local, *dogs)}.values())

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def save(self, owner, watch):
        today = self.clock().isoformat()
        source = self.source
        dogs = self.catalogue(today, source)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                INSERT INTO watches (owner, size, age, cats, city, radius, started, allergy_note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner) DO UPDATE SET size=excluded.size, age=excluded.age,
                    cats=excluded.cats, city=excluded.city, radius=excluded.radius, allergy_note=excluded.allergy_note
            """, (owner, watch.size, watch.age, watch.cats, watch.city, watch.radius, today, watch.allergy_note))
            db.execute("DELETE FROM intake WHERE owner=?", (owner,))
            return self._search(db, owner, today, source, dogs, force=True)

    def _search(self, db, owner, today, source, dogs, force=False):
        row = db.execute("SELECT * FROM watches WHERE owner=?", (owner,)).fetchone()
        if row is None:
            return None
        if not force and row["last_run"] == today and row["last_source"] == source:
            return 0
        available = max(row["demo_release"], int(today > row["started"]))
        watch = Watch(row["size"], row["age"], bool(row["cats"]), row["city"], row["radius"])
        before = db.total_changes
        db.executemany("""
            INSERT INTO matches (owner, dog, found) VALUES (?, ?, ?)
            ON CONFLICT (owner, dog) DO NOTHING
        """, [
            (owner, dog.id, today) for dog in dogs
            if dog.release <= available and (source == "demo" or dog.photo_url) and matches(watch, dog)
        ])
        added = db.total_changes - before
        db.execute("UPDATE watches SET last_run=?, last_source=? WHERE owner=?", (today, source, owner))
        return added

    def search(self, owner, preview=False):
        today = self.clock().isoformat()
        source = self.source
        dogs = self.catalogue(today, source)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if preview and source == "demo":
                db.execute("UPDATE watches SET demo_release=1 WHERE owner=?", (owner,))
            return self._search(db, owner, today, source, dogs, force=True)

    def run_due(self):
        today = self.clock().isoformat()
        source = self.source
        query = "SELECT owner FROM watches WHERE last_run IS NULL OR last_run < ? OR last_source != ?"
        with closing(self.connect()) as db:
            if not db.execute(query + " LIMIT 1", (today, source)).fetchone():
                return 0
        dogs = self.catalogue(today, source)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            owners = db.execute(query, (today, source)).fetchall()
            return sum(self._search(db, row["owner"], today, source, dogs) for row in owners)

    def results(self, owner, history=False):
        condition = "" if history else " AND shown=0"
        status = self.status(owner)
        if not status:
            return []
        active_watch, _ = status
        source = self.source
        dogs = {
            dog.id: dog for dog in self.catalogue(self.clock().isoformat(), source)
            if source == "demo" or dog.photo_url
        }
        with closing(self.connect()) as db:
            rows = [
                (dogs[row["dog"]], row["found"])
                for row in db.execute(
                    "SELECT dog, found FROM matches WHERE owner=?" + condition + " ORDER BY found DESC, dog",
                    (owner,),
                ) if row["dog"] in dogs and (history or matches(active_watch, dogs[row["dog"]]))
            ]
        return sorted(rows, key=lambda item: (item[1], item[0].posted_at), reverse=True)

    def mark_shown(self, owner, dogs):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.executemany("UPDATE matches SET shown=1 WHERE owner=? AND dog=?", [(owner, dog) for dog in dogs])

    def preview(self, owner, watch):
        source = self.source
        today = self.clock().isoformat()
        if source == "demo":
            candidates = [dog for dog, _ in self.results(owner, history=True) if matches(watch, dog)]
        else:
            candidates = [
                dog for dog in self.catalogue(today, source)
                if dog.photo_url and dog.listing_url and matches(watch, dog)
            ]
        with closing(self.connect()) as db:
            viewed = {row["dog"] for row in db.execute("SELECT dog FROM matches WHERE owner=? AND shown=1", (owner,))}
        ranked = sorted(candidates, key=lambda dog: dog.posted_at, reverse=True)
        return [(dog, dog.id in viewed) for dog in ranked]

    def age_unverified(self, owner, limit=3):
        status = self.status(owner)
        source = self.source
        if not status or not status[0].age or source == "demo":
            return []
        today = self.clock().isoformat()
        watch = replace(status[0], age="")
        candidates = sorted(
            (dog for dog in self.catalogue(today, source) if dog.photo_url and not dog.age and matches(watch, dog)),
            key=lambda dog: dog.posted_at, reverse=True,
        )
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            shown = {row["dog"] for row in db.execute("SELECT dog FROM matches WHERE owner=? AND shown=1", (owner,))}
            rows = [(dog, today) for dog in candidates if dog.id not in shown][:limit]
            db.executemany(
                "INSERT INTO matches (owner, dog, found) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                [(owner, dog.id, found) for dog, found in rows],
            )
            return rows

    def status(self, owner):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM watches WHERE owner=?", (owner,)).fetchone()
        if row:
            return Watch(
                row["size"], row["age"], bool(row["cats"]), row["city"], row["radius"], bool(row["allergy_note"])
            ), row["last_run"]
        return None

    def get_intake(self, owner):
        with closing(self.connect()) as db:
            row = db.execute("SELECT draft FROM intake WHERE owner=?", (owner,)).fetchone()
            return json.loads(row["draft"]) if row else None

    def save_intake(self, owner, draft):
        with closing(self.connect()) as db:
            db.execute("""
                INSERT INTO intake (owner, draft) VALUES (?, ?)
                ON CONFLICT(owner) DO UPDATE SET draft=excluded.draft
            """, (owner, json.dumps(draft)))

    def clear_intake(self, owner):
        with closing(self.connect()) as db:
            db.execute("DELETE FROM intake WHERE owner=?", (owner,))

    def remove(self, owner):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM watches WHERE owner=?", (owner,))
            db.execute("DELETE FROM intake WHERE owner=?", (owner,))
            db.execute("DELETE FROM application_choices WHERE owner=?", (owner,))
            db.execute("DELETE FROM application_drafts WHERE owner=?", (owner,))
            db.execute("DELETE FROM application_downloads WHERE owner=?", (owner,))
