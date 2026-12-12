"""Ask only for missing adoption preferences, keeping a draft until the user finishes."""

import re
from dataclasses import asdict

from matching import Watch, parse_watch

BAY_AREA = re.compile(r"\bbay area\b|湾区", re.I)
CAT_NO = re.compile(r"\b(?:no cats?(?: at home)?|no cat requirement|no pets?)\b|家里没猫|家里没有猫|猫不限|不用考虑猫", re.I)
ALLERGY_NO = re.compile(
    r"\b(?:no allerg(?:y|ies)|not allergic|no allergy concerns?|(?:don['’]t|do not) have allergies)\b"
    r"|没有过敏|不过敏|不考虑过敏|对狗不过敏|没有人过敏", re.I,
)
ALLERGY_YES = re.compile(r"\b(?:allerg(?:y|ies|ic)|hypoallergenic|low[- ]shedding)\b|过敏|少掉毛|低掉毛", re.I)
SKIP = {"skip", "no preference", "不限", "跳过", "都行"}
FINISH = {"search now", "skip and search", "直接搜索", "跳过并搜索", "开始搜索"}
CANCEL = {"cancel search", "cancel", "取消搜索", "取消"}
YES = {"yes", "y", "有", "是", "需要", "要"}
NO = {"no", "n", "没有", "没", "无", "否", "不需要"}

PROMPTS = {
    "location": (
        "Which Bay Area city should I search around, and how far can you travel? For example: Oakland, 30 miles. You can also say 'Bay Area'.",
        "你想以湾区哪个城市为中心、找多远？例如「Oakland，30 英里」。不限城市也可以回答「湾区」。",
    ),
    "cats": (
        "Does the dog need to be able to live with cats? Yes, no, or skip. Say 'Search now' to skip the optional questions.",
        "这只狗需要能和猫相处吗？回答「需要」「不需要」或「跳过」。也可以说「直接搜索」跳过余下的可选问题。",
    ),
    "allergy": (
        "Any concerns about allergies or shedding? Yes, no, or skip. I can note this, but listings can't verify allergy suitability.",
        "需要考虑过敏或掉毛吗？回答「需要」「不需要」或「跳过」。我可以记下来，领养帖资料无法确认是否适合过敏者。",
    ),
}


def allergy_mentioned(text):
    if ALLERGY_NO.search(text):
        return False
    if ALLERGY_YES.search(text):
        return True
    return None


def begin(text, previous_city=""):
    parsed = parse_watch(CAT_NO.sub("", text), previous_city, allow_partial=True)
    watch = asdict(parsed)
    concern = allergy_mentioned(text)
    watch["allergy_note"] = concern is True
    return {
        "watch": watch,
        "location_set": bool(parsed.city or (parsed.radius is None and BAY_AREA.search(text))),
        "cats_set": parsed.cats or bool(CAT_NO.search(text)),
        "allergy_set": concern is not None,
        "chinese": bool(re.search(r"[\u4e00-\u9fff]", text)),
    }


def next_field(draft):
    return next((key for key in PROMPTS if not draft[f"{key}_set"]), None)


def prompt(draft):
    field = next_field(draft)
    return PROMPTS[field][int(draft["chinese"])] if field else ""


def answer(draft, text):
    field = next_field(draft)
    value = text.strip().casefold().rstrip(".?!。？！")
    watch = draft["watch"]
    if value in FINISH:
        if not draft["location_set"]:
            return False
        draft["cats_set"] = draft["allergy_set"] = True
        return True
    if field == "location":
        try:
            location = parse_watch(text, allow_partial=True)
        except ValueError:
            return False
        if location.city:
            watch["city"] = location.city
            # Retain a radius stated earlier if the user only answered with a city.
            explicit_distance = re.search(r"\d\s*(mi\b|miles?\b|km\b|公里|英里)", text, re.I)
            watch["radius"] = location.radius if explicit_distance else watch["radius"] or location.radius
        elif BAY_AREA.search(text) or value in SKIP:
            watch["city"], watch["radius"] = "", None
        else:
            return False
    elif field == "cats":
        if value in YES:
            watch["cats"] = True
        elif value not in NO | SKIP and not CAT_NO.search(text):
            try:
                if not parse_watch(text, allow_partial=True).cats:
                    return False
                watch["cats"] = True
            except ValueError:
                return False
    elif field == "allergy":
        concern = allergy_mentioned(text)
        if concern is None and value not in YES | NO | SKIP:
            return False
        watch["allergy_note"] = concern if concern is not None else value in YES
    draft[f"{field}_set"] = True
    return True


def final_watch(draft):
    watch = draft["watch"]
    if not watch["city"]:
        watch["radius"] = None
    return Watch(**watch)
