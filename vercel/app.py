"""Public Good Home demo for Vercel. Searches and PDF downloads are stateless."""

from dataclasses import asdict
from io import BytesIO

from flask import Flask, jsonify, render_template, request, send_file

from application import QUESTIONS, pdf_bytes, shelter_for
from matching import FeedUnavailable, bay_day, matches, parse_watch
from shelter_feeds import LocalShelters

app = Flask(__name__, static_folder="public/assets", static_url_path="/assets")
app.config["MAX_CONTENT_LENGTH"] = 8192
shelters = LocalShelters()
AGENT = "https://asi1.ai/ai/agent1qwk7r0y85dhpm44jawy7mnkcf5unlgrl47vuvqfk84pc0pl47rnf7cz28dw"


@app.get("/")
def home():
    return render_template("index.html", agent=AGENT)


@app.get("/api/dogs")
def dogs():
    query = request.args.get("q", "").strip() or "adult dogs within 30 miles of Oakland"
    if len(query) > 180:
        return jsonify(error="Please enter a shorter search."), 400
    try:
        watch = parse_watch(query)
        available = shelters.snapshot(bay_day().isoformat())
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except FeedUnavailable:
        return jsonify(error="The shelter feed is temporarily unavailable. Please try again."), 503
    result = [
        asdict(dog) | {"oakland": shelter_for(dog) == "oakland"}
        for dog in sorted(available, key=lambda dog: dog.posted_at, reverse=True)
        if dog.photo_url and dog.listing_url and matches(watch, dog)
    ]
    return jsonify(dogs=result, summary=watch.summary())


@app.post("/api/application")
def draft_pdf():
    name = " ".join(request.form.get("dog", "").split())
    if not name or len(name) > 50 or not valid_pdf_text(name):
        return jsonify(error="Enter the dog's name as shown on the Oakland listing."), 400
    answers = {}
    for index, (_, _, limit) in enumerate(QUESTIONS):
        value = " ".join(request.form.get(str(index), "").split())
        if len(value) > limit or not valid_pdf_text(value):
            return jsonify(error="Please use short English answers that fit the form."), 400
        if value:
            answers[str(index)] = value
    response = send_file(BytesIO(pdf_bytes(name, answers)), mimetype="application/pdf", as_attachment=True,
                         download_name="oakland-adoption-draft.pdf")
    response.headers["Cache-Control"] = "private, no-store"
    return response


def valid_pdf_text(text):
    return all(32 <= ord(char) < 127 or char in "’‘“”–—éÉñÑ" for char in text)
