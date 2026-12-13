"""The same workflow runs inside ASI:One and in the local terminal."""

import re
from collections import Counter
from dataclasses import dataclass, replace

import application
import intake
from matching import Store, matches, parse_watch

EXAMPLE = "Set watch: small adult dog, cat-friendly, within 30 miles of San Francisco"
SOURCE_LABELS = {
    "demo": "fictional demo listings",
    "rescuegroups": "RescueGroups",
    "nokill": "The nØkill Network",
}
SEARCH_INTENT = re.compile(
    r"\b(?:find|looking for|search for|show me|i (?:want|need)|update (?:my )?(?:watch|search))\b"
    r"|帮我找|我想找|我想领养|找一只|找狗", re.I,
)
DIRECT_DOG_SEARCH = re.compile(
    r"\b(?:find|look(?:ing)? for|search for|show me)\b.*\b(?:dogs?|pupp(?:y|ies))\b"
    r"|帮我找.*狗|我想找.*狗|找一只.*狗|找狗", re.I,
)
SHELTER_LINKS = (
    "[Oakland Animal Services](https://www.oaklandca.gov/Community/Pets-Animals/Adopt-a-Pet/Adopt-a-Dog)",
    "[East Bay SPCA](https://eastbayspca.org/adopt)",
    "[Rocket Dog Rescue](https://www.rocketdogrescue.org/adopt/adoptees/)",
)
OTHER_SOURCES = "Browse other local adoption lists directly:\n\n" + "\n".join(f"- {link}" for link in SHELTER_LINKS)
HELP = (
    "**Find a dog to adopt in the Bay Area.** Tell me what you are looking for in your own words.\n\n"
    "**Try:** Find me an adult dog within 30 miles of Oakland.\n\n"
    "I'll ask a couple of follow-up questions, then show dogs with photos and links to their original listings. "
    "When you pick an Oakland Animal Services dog, its card shows how to start an editable application draft.\n\n"
    "Already picked a dog from Oakland Animal Services? Try `Prepare Oakland application: Dog name`. "
    "To revisit your search, say `preview`. Say `Delete watch` to clear your saved data."
)
GREETINGS = {
    "help", "start", "hi", "hello", "你好", "帮助", "告诉我你能做什么",
    "tell me what you were created to do", "what were you created to do",
    "what can you do", "how do i get started",
}


@dataclass(frozen=True)
class Reply:
    text: str
    shown: tuple[str, ...] = ()


def diverse_batch(rows, limit=6):
    groups = {}
    for row in rows:
        dog, _ = row
        groups.setdefault(dog.organization or dog.id.partition(":")[0], []).append(row)
    batch = []
    while groups and len(batch) < limit:
        for name in list(groups):
            batch.append(groups[name].pop(0))
            if not groups[name]:
                del groups[name]
            if len(batch) == limit:
                break
    return batch


def preview_digest(store, owner, watch, chinese=False, oakland_only=False):
    records = store.preview(owner, watch)
    if oakland_only:
        records = [row for row in records if application.shelter_for(row[0]) == "oakland"]
    new = [record for record in records if not record[1]]
    sources = Counter(
        dog.organization or SOURCE_LABELS.get(dog.id.partition(":")[0], SOURCE_LABELS[store.source])
        for dog, _ in records
    )
    summary = " · ".join(f"{label}: {count}" for label, count in sources.items())
    if chinese:
        blocks = ["**Good Home 领养摘要**", watch.summary(),
                  f"当前匹配 **{len(records)}** 条，其中 **{len(new)}** 条没看过。"]
        label, link, alt = "已看过", "查看领养原帖", "狗狗照片"
        footer = "发「新匹配」看下一批。预览不会把狗标为已看。"
    else:
        blocks = ["**Good Home adoption digest**", watch.summary(),
                  f"**{len(records)}** matching listings · **{len(new)}** unseen"]
        label, link, alt = "Previously shown", "Original adoption listing", "Photo of this dog"
        footer = "Say 'New matches' for the next batch. Preview does not mark listings as seen."
    if summary:
        blocks.append(summary)
    if oakland_only and not records:
        blocks.append("No current Oakland Animal Services listings match. If you already picked a dog on Oakland's website, use `Prepare Oakland application: Dog name`.")
    batch = diverse_batch(new or records, limit=3)
    application.store_listings(store, owner, [dog for dog, _ in batch])
    for index, (dog, viewed) in enumerate(batch, 1):
        details = " · ".join(part for part in (dog.city, dog.age, dog.organization, label if viewed else "") if part)
        card = f"**{index}. {dog.name}** · {details}"
        if dog.photo_url:
            card += f"\n\n![{alt}]({dog.photo_url})"
        if dog.listing_url:
            card += f"\n[{link}]({dog.listing_url})"
        if dog.source_note:
            card += f"\n{dog.source_note}"
        if application.shelter_for(dog) == "oakland":
            card += f"\n\nTo prefill the Oakland form, say `Prepare application {index}`."
        blocks.append(card)
    return Reply("\n\n".join([*blocks, footer]))


def show_matches(store, owner, history=False, unverified_age=False):
    source = store.source
    rows = (
        store.age_unverified(owner) if unverified_age
        else diverse_batch(store.results(owner, history=history))
    )
    if not rows:
        if unverified_age:
            return Reply("No unseen listings with unknown ages and photos match your other criteria.\n\n" + OTHER_SOURCES)
        if history:
            return Reply("No saved matches yet.")
        no_results = "No new matches. Your watch will check again each day."
        if source != "demo":
            watch_status = store.status(owner)
            if watch_status:
                previous = sum(matches(watch_status[0], dog) for dog, _ in store.results(owner, history=True))
                if previous:
                    no_results += f" {previous} still-listed matches were already shown. Say 'History' to revisit them."
                else:
                    no_results += " The current feed has no photographed listings that meet all your filters."
                if watch_status[0].age:
                    no_results += " Say 'Show age unverified' to see optional leads separately. Your saved age filter will stay in place."
            no_results += "\n\n" + OTHER_SOURCES
        return Reply(no_results)
    if unverified_age:
        heading = "Age unverified · ask the listing owner to confirm · saved watch stays the same"
    else:
        heading = "Match history" if history else f"{len(rows)} new {'match' if len(rows) == 1 else 'matches'}"
    source_label = "Bay Area adoption listings" if store.local_shelter else SOURCE_LABELS[source]
    lines = [f"{heading} · {source_label}"]
    application.store_listings(store, owner, [dog for dog, _ in rows])
    for index, (dog, found) in enumerate(rows, 1):
        cats = {True: "cat-friendly", False: "needs a cat-free home", None: "cat compatibility unknown"}
        details = " · ".join(item for item in (dog.city, dog.size, dog.age or "age unverified", cats[dog.cats]) if item)
        card = f"{index}. {dog.name} — {details}"
        if dog.description:
            card += f"\n  {dog.description}"
        if dog.organization:
            shelter = f"[{dog.organization}]({dog.organization_url})" if dog.organization_url else dog.organization
            card += f"\n  Shelter: {shelter}"
        if dog.listing_url:
            label = "nØkill Network listing" if dog.id.startswith("nokill:") else "Original adoption listing"
            card += f"\n  [{label}]({dog.listing_url})"
        if dog.photo_url:
            card += f"\n\n![Photo of this dog]({dog.photo_url})\n[Open original photo]({dog.photo_url})"
        if dog.source_note:
            card += f"\n  {dog.source_note}"
        if application.shelter_for(dog) == "oakland":
            card += f"\n\nTo prefill the Oakland form, say `Prepare application {index}`."
        if history:
            card += f"\n  Found {found}."
        lines.append(card)
    return Reply("\n\n".join(lines), () if history else tuple(dog.id for dog, _ in rows))


def finish_watch(store, owner, watch, chinese=False):
    store.save(owner, watch)
    results = show_matches(store, owner)
    if chinese:
        heading = f"已保存搜索条件：{watch.summary()}。我会按旧金山时间每天检查，回来发「新匹配」即可。"
        allergy = "资料无法确认是否适合过敏者，见面前请向发布方核实。"
    else:
        heading = f"Saved: {watch.summary()}\nI'll search daily in Pacific time. Ask for 'New matches' when you return."
        allergy = "Listings cannot verify allergy suitability. Ask the organization or listing owner before arranging a visit."
    if watch.allergy_note:
        heading += "\n" + allergy
    return Reply(heading + "\n\n" + results.text, results.shown)


def continue_intake(store, owner, draft):
    question = intake.prompt(draft)
    if question:
        store.save_intake(owner, draft)
        return Reply(question)
    # Keep the completed draft if the live feed fails and the user retries.
    store.save_intake(owner, draft)
    return finish_watch(store, owner, intake.final_watch(draft), draft["chinese"])


def reply(store: Store, owner: str, text: str, interpret_search=None):
    text = text.strip()
    command = text.casefold().rstrip(".?!。？！")
    status = store.status(owner)
    draft = store.get_intake(owner)
    if command in GREETINGS:
        return Reply(HELP)
    if command in ("more sources", "其他来源", "更多来源"):
        return Reply(OTHER_SOURCES)
    if command in ("show age unverified", "查看年龄待核实", "看年龄未知"):
        return show_matches(store, owner, unverified_age=True)
    if command in ("preview", "preview oakland", "digest", "email preview", "摘要", "预览", "邮件预览", "预览邮件"):
        if status is None:
            return Reply(intake.prompt(draft) if draft and intake.next_field(draft)
                         else f"Set up a watch first. Try: {EXAMPLE}")
        return preview_digest(store, owner, status[0], chinese=bool(re.search(r"[\u4e00-\u9fff]", command)),
                              oakland_only=command == "preview oakland")
    if command in ("delete watch", "删除订阅", "清除搜索"):
        store.remove(owner)
        return Reply("Your watch and match history have been deleted.")
    if command in intake.CANCEL:
        store.clear_intake(owner)
        return Reply("取消了这次新搜索。已有订阅仍然生效。" if draft and draft["chinese"] else
                     "Draft search cancelled. Any previously saved watch is still active.")
    if command in ("status", "状态", "查看条件"):
        if draft:
            return Reply(intake.prompt(draft) or "Your preferences are ready. Say 'Search now' to retry.")
        if status is None:
            return Reply(f"No watch yet. Try: {EXAMPLE}")
        watch, day = status
        source = SOURCE_LABELS[store.source] + (" + East Bay SPCA + Oakland demo snapshot (when current)" if store.local_shelter else "")
        return Reply(f"Saved watch: {watch.summary()}\nSource: {source}\nLast check: {day} (Pacific time).")
    if command in ("new matches", "show new matches", "check now", "history", "demo next day",
                   "新匹配", "看看新匹配", "现在检查", "历史", "演示下一天"):
        if status is None:
            return Reply(f"Set up a watch first. Try: {EXAMPLE}")
        if command in ("history", "历史"):
            return show_matches(store, owner, history=True)
        if store.source != "demo" and command in ("demo next day", "演示下一天"):
            return Reply("Real listings are active. Use 'Check now' or ask for 'New matches'.")
        if command in ("check now", "现在检查", "demo next day", "演示下一天"):
            store.search(owner, preview=command in ("demo next day", "演示下一天"))
        elif store.source != "demo":
            store.search(owner)
        return show_matches(store, owner)
    if len(text) > 500:
        return Reply("Use up to 500 characters to describe your search.")
    explicit = re.match(r"^(?:set watch|update watch|保存搜索|更新搜索)\s*[:：]\s*(.+)$", text, re.I)
    if not explicit and not draft and not DIRECT_DOG_SEARCH.search(text):
        application_reply = application.handle(store, owner, text)
        if application_reply is not None:
            return Reply(application_reply)
    previous_city = status[0].city if status else ""
    if explicit:
        try:
            if intake.TRAVEL_TIME.search(explicit[1]) and not intake.DISTANCE.search(explicit[1]):
                return continue_intake(store, owner, intake.begin(explicit[1], previous_city))
            watch = parse_watch(intake.CAT_NO.sub("", explicit[1]), previous_city)
        except ValueError as error:
            return Reply(f"{error}\n\nTry: {EXAMPLE}")
        if intake.allergy_mentioned(explicit[1]) is True:
            watch = replace(watch, allergy_note=True)
        return finish_watch(store, owner, watch)

    pending = intake.next_field(draft) if draft else None
    if draft and not DIRECT_DOG_SEARCH.search(text) and (not pending or intake.answer(draft, text)):
        return continue_intake(store, owner, draft)

    if interpret_search and (fields := interpret_search(text, pending)):
        travel_time = intake.TRAVEL_TIME.search(text)
        if travel_time and not intake.DISTANCE.search(text):
            fields = dict(fields, radius_miles=None, travel_minutes=float(travel_time[1]))
        if fields["intent"] == "search":
            new_draft = intake.begin("")
            new_draft["chinese"] = bool(re.search(r"[\u4e00-\u9fff]", text))
            intake.apply_model_preferences(new_draft, fields, previous_city)
            return continue_intake(store, owner, new_draft)
        if draft and fields["intent"] == "answer":
            intake.apply_model_preferences(draft, fields, previous_city)
            if fields["skip"] and intake.next_field(draft) == pending:
                intake.answer(draft, "skip")
            return continue_intake(store, owner, draft)

    if SEARCH_INTENT.search(text):
        try:
            new_draft = intake.begin(text, previous_city)
        except ValueError as error:
            return Reply(f"{error}\n\nTry: {EXAMPLE}")
        return continue_intake(store, owner, new_draft)
    if draft:
        if intake.next_field(draft) == "location" and not draft.get("travel_minutes"):
            if draft["chinese"]:
                return Reply("我没认出你输入的湾区城市。可以试「Milpitas，10 英里」，或输入「湾区」查看整个湾区。")
            return Reply("I couldn't recognize a supported Bay Area city. Try 'Milpitas, 10 miles', or say 'Bay Area' to search the whole area.")
        return Reply(intake.prompt(draft))
    if status is not None:
        return Reply("Tell me what dog you'd like to find, or say 'New matches' to check your existing watch.")
    try:
        watch = parse_watch(text, previous_city)
    except ValueError as error:
        return Reply(f"{error}\n\nTry: {EXAMPLE}")
    return finish_watch(store, owner, watch)
