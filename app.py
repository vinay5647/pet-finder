import base64
import io
import math
import numpy as np
import uuid
from datetime import datetime

from flask import Flask, render_template, request, jsonify, session, redirect, url_for, flash
from PIL import Image
import torch
import open_clip

app = Flask(__name__)
# Simple development secret key for sessions (change for production)
app.secret_key = "dev"

# -------------------------------
# Load CLIP Model (ONLY ONCE)
# -------------------------------

device = "cuda" if torch.cuda.is_available() else "cpu"

# Matching threshold (lower to be more permissive). Tune if you get false positives.
MATCH_THRESHOLD = 0.70  # set to 0.7 so matches >=70% are considered

# Bonus to add when species (or breed) matches. Tune as needed.
SPECIES_BONUS = 0.2

model, _, preprocess = open_clip.create_model_and_transforms(
    "ViT-B-32", pretrained="openai"
)
model = model.to(device)
model.eval()

# -------------------------------
# In-memory storage
# -------------------------------

lost_reports = []
found_reports = []
chat_rooms = {}
notifications = {}
subscriptions = {}

# VAPID keys location (optional). Generate with `npx web-push generate-vapid-keys` and save
# a JSON file with {"publicKey": "...", "privateKey": "..."} as `vapid.json` in project root.
VAPID_PATH = "vapid.json"

def _load_vapid_keys():
    try:
        with open(VAPID_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

_VAPID = _load_vapid_keys()

# -------------------------------
# Helpers
# -------------------------------

def _decode_image(data_url: str) -> bytes:
    if "," in data_url:
        data_url = data_url.split(",", 1)[1]
    try:
        return base64.b64decode(data_url)
    except Exception:
        return b""


def _generate_embedding(image_bytes: bytes) -> list[float]:
    try:
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        image = preprocess(image).unsqueeze(0).to(device)

        with torch.no_grad():
            embedding = model.encode_image(image)
            embedding /= embedding.norm(dim=-1, keepdim=True)

        return embedding[0].cpu().tolist()
    except Exception:
        return [0.0] * 512


def _cosine(a, b):
    # Use numpy for a stable, efficient dot product. Accepts lists.
    try:
        a_np = np.array(a, dtype=float)
        b_np = np.array(b, dtype=float)
        # safe fallback if zero-norm
        na = np.linalg.norm(a_np)
        nb = np.linalg.norm(b_np)
        if na == 0 or nb == 0:
            return 0.0
        return float(np.dot(a_np, b_np) / (na * nb))
    except Exception:
        # fallback to simple python dot
        try:
            return sum(x * y for x, y in zip(a, b))
        except Exception:
            return 0.0


def _store_report(kind: str, payload: dict) -> dict:
    report_id = str(uuid.uuid4())

    embedding = _generate_embedding(payload["raw_bytes"])

    record = {
        "id": report_id,
        "kind": kind,
        "pet_name": payload.get("petName", ""),
        "reward": payload.get("reward", ""),
        "species": payload.get("species", "unknown").lower(),
        "color": payload.get("color", "").lower(),
        "location": payload.get("location", ""),
        "notes": payload.get("notes", ""),
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "image_data": payload.get("imageData", ""),
        "embedding": embedding,
        # reporter info (from session)
        "reporter": payload.get("reporter", None),
        "reporter_phone": payload.get("reporter_phone", None),
        "reporter_location": payload.get("reporter_location", None),
    }

    if kind == "lost":
        lost_reports.append(record)
    else:
        found_reports.append(record)

    return record


def _match_report(kind: str, record: dict, top_k: int = 3):
    counterpart = found_reports if kind == "lost" else lost_reports
    scored = []

    for report in counterpart:

        # 1️⃣ Species must match
        if report["species"] != record["species"]:
            continue

        similarity = _cosine(record["embedding"], report["embedding"])

        # log debug similarity for troubleshooting
        app.logger.debug("Matching %s vs %s -> sim=%s", record.get('id'), report.get('id'), similarity)

        # 2️⃣ Color bonus boost
        color_bonus = 0
        if record["color"] and report["color"]:
            if record["color"] in report["color"] or report["color"] in record["color"]:
                color_bonus = 0.03

        # 2.1️⃣ Species/Breed bonus (user requested). Adds a small boost when the
        # reported species/breed match. This is additive but capped at 1.0.
        species_bonus = SPECIES_BONUS if record.get("species") and report.get("species") and record["species"] == report["species"] else 0

        similarity = min(1.0, similarity + color_bonus + species_bonus)

        scored.append((similarity, report))

    scored.sort(key=lambda x: x[0], reverse=True)

    # 3️⃣ Strict threshold (VERY IMPORTANT)
    return [
        {"score": round(sim, 3), "report": rep}
        for sim, rep in scored[:top_k]
        if sim > MATCH_THRESHOLD
    ]


def _get_or_create_chat(lost_id: str, found_id: str) -> str:
    key = "|".join(sorted([lost_id, found_id]))
    if key not in chat_rooms:
        chat_rooms[key] = {"id": key, "messages": []}
    return key


def _try_send_push(owner: str, payload: dict):
    # Send a Web Push to the owner's saved subscription if available and VAPID configured
    if not _VAPID:
        app.logger.debug("VAPID keys not configured; skipping push")
        return False
    sub = subscriptions.get(owner)
    if not sub:
        app.logger.debug("No subscription for owner %s", owner)
        return False
    try:
        from pywebpush import webpush, WebPushException

        webpush(
            subscription_info=sub,
            data=json.dumps(payload),
            vapid_private_key=_VAPID.get("privateKey"),
            vapid_claims={"sub": "mailto:admin@example.com"},
        )
        return True
    except Exception as e:
        app.logger.exception("Failed sending web push: %s", e)
        return False


# -------------------------------
# Routes
# -------------------------------

@app.route("/")
def home():
    # Always redirect root to the login page so opening the link starts at login
    return redirect(url_for("login"))


@app.route('/app')
def app_home():
    user = session.get("user")
    if not user:
        return redirect(url_for("login"))
    phone = session.get("phone")
    location = session.get("location")
    return render_template("index.html", user=user, phone=phone, location=location)


@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        phone = request.form.get("phone", "").strip()
        location = request.form.get("location", "").strip()

        if not username or not phone or not location:
            flash("Please enter name, phone and location")
            return render_template("login.html")

        # Demo: store username, phone, and location in session
        session["user"] = username
        session["phone"] = phone
        session["location"] = location
        # Redirect to the authenticated app page
        return redirect(url_for("app_home"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.pop("user", None)
    return redirect(url_for("login"))


@app.route("/report", methods=["POST"])
def report():
    data = request.json or {}
    kind = data.get("kind")
    image_data = data.get("imageData", "")

    if kind not in {"lost", "found"}:
        return jsonify({"error": "kind must be 'lost' or 'found'"}), 400

    raw_bytes = _decode_image(image_data)
    if not raw_bytes:
        return jsonify({"error": "Invalid image data"}), 400

    data["raw_bytes"] = raw_bytes

    # attach reporter info from session so we can notify them later
    reporter = session.get("user")
    reporter_phone = session.get("phone")
    reporter_location = session.get("location")

    data["reporter"] = reporter
    data["reporter_phone"] = reporter_phone
    data["reporter_location"] = reporter_location

    record = _store_report(kind, data)

    matches = _match_report(kind, record, top_k=3)

    chat_room_id = None

    if matches:
        best = matches[0]

        # 4️⃣ Create chat room for any good match (>0.88)
        counter_id = best["report"]["id"]

        if kind == "lost":
            chat_room_id = _get_or_create_chat(record["id"], counter_id)
            # notify the owner of the found report (counterpart)
            counterpart_report = best["report"]
            owner = counterpart_report.get("reporter")
        else:
            chat_room_id = _get_or_create_chat(counter_id, record["id"])
            # notify the owner of the lost report (counterpart)
            counterpart_report = best["report"]
            owner = counterpart_report.get("reporter")

        # create notification for the owner of the counterpart report
        try:
                if owner:
                    reward_val = counterpart_report.get('reward')
                    reward_text = ""
                    try:
                        if reward_val is not None and reward_val != "":
                            reward_num = float(reward_val)
                            reward_text = f" Reward: ₹{reward_num:,.2f}"
                    except Exception:
                        reward_text = f" Reward: ₹{reward_val}"
                    note = {
                        "id": str(uuid.uuid4()),
                        "message": f"Possible match for your reported pet '{counterpart_report.get('pet_name') or 'unknown'}' (score: {best.get('score')}){reward_text}",
                        "chatRoom": chat_room_id,
                        "timestamp": datetime.utcnow().isoformat() + "Z",
                        "seen": False,
                    }
                notifications.setdefault(owner, []).append(note)
                # Attempt to send web push to owner if they subscribed
                try:
                    _try_send_push(owner, {"title": "Possible pet match", "body": note["message"], "chatRoom": note["chatRoom"]})
                except Exception:
                    app.logger.exception("Error attempting push")
        except Exception:
            app.logger.exception("Failed creating notification")

    return jsonify({
        "created": record,
        "matches": matches,
        "chatRoom": chat_room_id
    })


@app.route("/chat/send", methods=["POST"])
def chat_send():
    data = request.json or {}
    room_id = data.get("roomId")
    sender = data.get("sender", "user")
    message = data.get("message", "").strip()

    if not room_id or room_id not in chat_rooms:
        return jsonify({"error": "Unknown chat room"}), 404

    if not message:
        return jsonify({"error": "Empty message"}), 400

    chat_rooms[room_id]["messages"].append({
        "sender": sender,
        "message": message,
        "timestamp": datetime.utcnow().isoformat() + "Z",
    })

    return jsonify({"status": "ok"})


@app.route("/chat/history")
def chat_history():
    room_id = request.args.get("roomId")
    if not room_id or room_id not in chat_rooms:
        return jsonify({"messages": []})
    return jsonify(chat_rooms[room_id])


@app.route("/notifications")
def get_notifications():
    user = session.get("user")
    if not user:
        return jsonify({"notifications": []})
    # return notifications for this user (do not mark seen automatically)
    return jsonify({"notifications": notifications.get(user, [])})


@app.route("/notifications/mark_read", methods=["POST"])
def mark_notifications_read():
    user = session.get("user")
    if not user:
        return jsonify({"status": "no-user"}), 401
    for n in notifications.get(user, []):
        n["seen"] = True
    return jsonify({"status": "ok"})


@app.route('/vapid_public_key')
def vapid_public_key():
    if not _VAPID:
        return jsonify({"publicKey": None})
    return jsonify({"publicKey": _VAPID.get('publicKey')})


@app.route('/subscribe', methods=['POST'])
def subscribe():
    user = session.get('user')
    if not user:
        return jsonify({'status': 'no-user'}), 401
    data = request.json or {}
    if not data:
        return jsonify({'status': 'no-data'}), 400
    # Store the subscription JSON for this user
    subscriptions[user] = data
    return jsonify({'status': 'ok'})


if __name__ == "__main__":
    app.run(debug=True)
