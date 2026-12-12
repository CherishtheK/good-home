"""Oakland Animal Services application intake and editable PDF drafts."""

import json
import re
import secrets
import time
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, TextStringObject

TEMPLATE = Path(__file__).with_name("oakland-adoption-questionnaire.pdf")
FORM_URL = "https://www.oaklandca.gov/files/assets/city/v/1/animal-services/documents/dog-adoption-questionnaire.pdf"
OAKLAND_PROCESS = "https://www.oaklandca.gov/Community/Pets-Animals/Adopt-a-Pet/Adopt-a-Dog"
EAST_BAY_PROCESS = "https://eastbayspca.org/adopt/adoption-process"
DRAFT_TTL = 86_400
LINK_TTL = 900

# Question numbers and PDF field names match the City of Oakland's form.
QUESTIONS = (
    ("Why do you want to adopt a dog?", "Why do you want a dog 1", 100),
    ("What drew you to this particular dog?", "Why did you select this particular dog", 85),
    ("Where would the dog stay during the day?", "Where will the dog stay during the day Describe", 85),
    ("Where would the dog sleep at night?", "Where will the dog stay at night  Describe", 85),
    ("On a typical day, about how many hours would the dog be alone?", "On average how long will the dog be alone each day", 55),
    ("How would you exercise the dog?", "How will you exercise your dog", 95),
)
SKIP = {"skip", "unknown", "not sure", "跳过", "不确定"}


def shelter_for(dog):
    host = urlparse(dog.listing_url).hostname
    if host in {"oaklandanimalservices.org", "www.oaklandanimalservices.org"} or (
        dog.organization.casefold() == "oakland animal services"
    ):
        return "oakland"
    if host in {"eastbayspca.org", "www.eastbayspca.org"} or dog.organization.casefold() == "east bay spca":
        return "eastbay"
    return ""


def pdf_bytes(dog, answers):
    source = PdfReader(TEMPLATE)
    writer = PdfWriter(clone_from=source)
    values = {"Animal IDName": dog, "Animal IDName_2": dog}
    values.update({field: answers[str(index)] for index, (_, field, _) in enumerate(QUESTIONS)
                   if answers.get(str(index))})
    fields = writer.get_fields()
    if not set(values) <= fields.keys():
        raise ValueError("Oakland PDF template fields have changed")
    styled = {}
    for page in writer.pages:
        for reference in page.get("/Annots", []):
            widget = reference.get_object()
            name = widget.get("/T")
            if name not in values:
                continue
            width = float(widget["/Rect"][2]) - float(widget["/Rect"][0])
            font_size = round(min(9, (width - 6) / (0.8 * len(values[name]))), 1)
            widget[NameObject("/DA")] = TextStringObject(f"/Helv {font_size} Tf 0 g")
            styled[name] = (values[name], "/Helv", font_size)
    writer.update_page_form_field_values(None, styled, auto_regenerate=False)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def store_listings(store, owner, dogs):
    choices = [{"name": dog.name, "shelter": shelter_for(dog), "url": dog.listing_url} for dog in dogs]
    with closing(store.connect()) as db:
        db.execute("INSERT OR REPLACE INTO application_choices VALUES (?, ?)", (owner, json.dumps(choices)))
    return choices


def read_state(store, owner, table):
    now = int(time.time())
    with closing(store.connect()) as db:
        if table == "application_choices":
            row = db.execute("SELECT payload FROM application_choices WHERE owner=?", (owner,)).fetchone()
        else:
            db.execute("DELETE FROM application_drafts WHERE expires<=?", (now,))
            row = db.execute("SELECT payload FROM application_drafts WHERE owner=?", (owner,)).fetchone()
    return json.loads(row["payload"]) if row else None


def save_draft(store, owner, draft):
    with closing(store.connect()) as db:
        db.execute("INSERT OR REPLACE INTO application_drafts VALUES (?, ?, ?)",
                   (owner, json.dumps(draft), int(time.time()) + DRAFT_TTL))


def clear_draft(store, owner):
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM application_drafts WHERE owner=?", (owner,))
        db.execute("DELETE FROM application_downloads WHERE owner=?", (owner,))


def create_download(store, owner, draft):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM application_downloads WHERE expires<=? OR owner=?", (now, owner))
        db.execute("INSERT INTO application_downloads VALUES (?, ?, ?, ?)",
                   (sha256(token.encode()).hexdigest(), owner, json.dumps(draft), now + LINK_TTL))
    return token


def downloaded_pdf(store, token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    with closing(store.connect()) as db:
        row = db.execute("SELECT payload FROM application_downloads WHERE token=? AND expires>?",
                         (sha256(token.encode()).hexdigest(), int(time.time()))).fetchone()
    if row is None:
        return None
    draft = json.loads(row["payload"])
    return pdf_bytes(draft["dog"], draft["answers"])


def next_question(draft):
    pending = next((index for index in range(len(QUESTIONS)) if str(index) not in draft["answers"]), None)
    if pending is None:
        return None
    return pending


def prompt(index):
    question, _, limit = QUESTIONS[index]
    return f"**Question {index + 1} of {len(QUESTIONS)}**\n\n{question}\n\nUse a short English answer (up to {limit} characters), or say `skip` to leave it blank."


def review(draft):
    lines = [f"**Review application draft for {draft['dog']}**"]
    for index, (question, _, _) in enumerate(QUESTIONS):
        lines.append(f"{index + 1}. {question} **{draft['answers'][str(index)] or 'Left blank'}**")
    lines.append("Say `Confirm application` to create the editable PDF or `Edit answer 2: your correction` to revise an answer.")
    return "\n\n".join(lines)


def follow_up(draft):
    pending = next_question(draft)
    return review(draft) if pending is None else prompt(pending)


def start(store, owner, choice):
    choices = read_state(store, owner, "application_choices") or []
    oakland = [(index, dog["name"]) for index, dog in enumerate(choices, 1) if dog["shelter"] == "oakland"]
    next_step = (
        "To start an editable PDF, choose an Oakland Animal Services dog from these results: "
        + " · ".join(f"{name} — `Prepare application {index}`" for index, name in oakland)
        if oakland else
        f"Say `preview oakland`, or choose a dog on [Oakland's website]({OAKLAND_PROCESS}) "
        "and send `Prepare Oakland application: Dog name`."
    )
    if not choices:
        return next_step
    if not choice:
        return next_step
    if choice.isdecimal() and len(choice) <= 3:
        index = int(choice)
        selected = choices[index - 1:index] if index else []
    else:
        selected = [item for item in choices if item["name"].casefold() == choice.casefold()]
    if len(selected) != 1:
        return "I couldn't identify that dog in your latest results. " + next_step
    dog = selected[0]
    if not dog["shelter"]:
        return (
            f"**{dog['name']}** is outside the Oakland Animal Services PDF workflow. "
            f"See the [original listing]({dog['url']}) for its adoption instructions.\n\n{next_step}"
            if dog["url"] else next_step
        )
    if dog["shelter"] == "eastbay":
        return (
            f"{dog['name']} is listed by East Bay SPCA. Follow its [questionnaire and visit instructions]({EAST_BAY_PROCESS})."
            f"\n\n{next_step}"
        )
    return start_oakland(store, owner, dog["name"], dog["url"])


def start_oakland(store, owner, name, url=""):
    if not store.application_url:
        return f"The PDF download service is unavailable. You can open the [official Oakland form]({FORM_URL})."
    clear_draft(store, owner)
    draft = {"dog": name, "answers": {}}
    save_draft(store, owner, draft)
    listing = f"[Original listing]({url}) · " if url else "Check the dog's current availability with Oakland Animal Services.\n\n"
    return (
        f"**Oakland Animal Services application for {name}**\n\n"
        f"{listing}[Oakland application instructions]({OAKLAND_PROCESS})\n\n"
        "I'll ask six questions. Leave your address, contact details, and signature for your own copy of the PDF. "
        "Say `Cancel application` to clear the draft.\n\n" + prompt(0)
    )


def handle(store, owner, text):
    command = text.casefold().strip().rstrip(".?!。？！")
    if command == "prepare oakland application":
        return "Use `Prepare Oakland application: Dog name` for a dog you found through Oakland Animal Services."
    oakland = re.fullmatch(r"prepare oakland application\s*[:：]\s*([A-Za-z0-9][A-Za-z0-9 .'’\-]{0,29})", text.strip(), re.I)
    if oakland:
        return start_oakland(store, owner, oakland[1])
    prepare = re.fullmatch(r"(?:prepare application|准备申请)(?:(?:\s*[:：]\s*|\s+)(.*))?", text.strip(), re.I)
    if prepare:
        return start(store, owner, (prepare[1] or "").strip())
    if command in {"cancel application", "delete application", "取消申请", "删除申请"}:
        clear_draft(store, owner)
        return "Application draft and download link cleared."
    edit = re.fullmatch(r"edit answer\s+([1-6])\s*:\s*(.*)", text.strip(), re.I)
    confirm = command in {"confirm application", "确认申请"}
    draft = read_state(store, owner, "application_drafts")
    if draft is None:
        return "Say `Prepare application` to choose a dog first." if confirm or edit else None
    if confirm:
        if next_question(draft) is not None:
            return follow_up(draft)
        if not store.application_url:
            return f"The download service is unavailable. [Open the official form]({FORM_URL})."
        token = create_download(store, owner, draft)
        return (
            f"[Download editable Oakland PDF draft]({store.application_url}/application/{token})\n\n"
            "The private link expires in 15 minutes. Review the answers, complete the remaining fields, "
            f"and follow [Oakland's instructions]({OAKLAND_PROCESS}) to apply."
        )
    pending = next_question(draft)
    if pending is None and not edit:
        return review(draft)
    index = int(edit[1]) - 1 if edit else pending
    answer = (edit[2] if edit else text).strip()
    normal = " ".join(answer.split())
    if normal.casefold().rstrip(".?!。？！") in SKIP:
        normal = ""
    elif (not normal or len(normal) > QUESTIONS[index][2]
          or not all(32 <= ord(character) < 127 or character in "’‘“”–—éÉñÑ" for character in normal)
          or re.search(r"\b\S+@\S+\b|(?:\d[ .()\-]*){9,}", normal)):
        return "Use a short English answer without contact details, or say `skip`.\n\n" + prompt(index)
    draft["answers"][str(index)] = normal
    save_draft(store, owner, draft)
    return follow_up(draft)
