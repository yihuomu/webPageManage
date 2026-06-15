import json
import os
import uuid
import re
import shutil
from datetime import datetime
from pathlib import Path

import jieba
from flask import Flask, request, jsonify, send_from_directory

app = Flask(__name__, static_folder="static")

CONFIG_PATH = Path(__file__).parent / "config.json"


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=4)


def get_storage_dir():
    return Path(load_config()["storage_dir"])


def get_month_file():
    name = datetime.now().strftime("questions-%Y-%m.json")
    d = get_storage_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / name


def get_ungrouped_file():
    d = get_storage_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / "ungrouped.json"


def load_questions(filepath=None):
    if filepath is None:
        filepath = get_month_file()
    if filepath.exists():
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_questions(questions, filepath=None):
    if filepath is None:
        filepath = get_month_file()
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(questions, f, ensure_ascii=False, indent=2)


def load_ungrouped():
    fp = get_ungrouped_file()
    if fp.exists():
        with open(fp, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_ungrouped(tabs):
    fp = get_ungrouped_file()
    with open(fp, "w", encoding="utf-8") as f:
        json.dump(tabs, f, ensure_ascii=False, indent=2)


def extract_keywords(text):
    """Extract meaningful keywords from text using jieba."""
    words = jieba.lcut(text)
    # Filter out short words, punctuation, digits-only
    return [w.strip().lower() for w in words
            if len(w.strip()) >= 2
            and not w.isdigit()
            and re.search(r'[一-鿿\w]', w)]


def keywords_overlap(kw1, kw2):
    """Calculate overlap ratio between two keyword sets."""
    if not kw1 or not kw2:
        return 0.0
    set1, set2 = set(kw1), set(kw2)
    intersection = set1 & set2
    return len(intersection) / min(len(set1), len(set2))


SIMILARITY_THRESHOLD = 0.25


def group_tabs(tabs):
    """
    Group tabs by adjacent-position + title keyword similarity.
    Input: list of {url, title, windowIndex, tabIndex}
    Returns: list of groups, each group is a list of tabs.
    """
    if not tabs:
        return []

    # Sort tabs by window, then by tab index
    tabs = sorted(tabs, key=lambda t: (t.get("windowIndex", 0), t.get("tabIndex", 0)))

    # Pre-compute keywords for each tab
    keywords = [extract_keywords(t.get("title", "")) for t in tabs]

    groups = []
    current_group = [tabs[0]]
    current_kw = keywords[0]

    for i in range(1, len(tabs)):
        overlap = keywords_overlap(current_kw, keywords[i])
        if overlap >= SIMILARITY_THRESHOLD:
            current_group.append(tabs[i])
            # Merge keywords for better matching with subsequent tabs
            current_kw = list(set(current_kw + keywords[i]))
        else:
            groups.append(current_group)
            current_group = [tabs[i]]
            current_kw = keywords[i]

    groups.append(current_group)
    return groups


def make_question_title(tabs):
    """Generate a question title from the most informative tab title."""
    best = max(tabs, key=lambda t: len(t.get("title", "")))
    title = best.get("title", "未命名问题").strip()
    # Limit length
    return title[:80] if len(title) > 80 else title


# --- API Routes ---

@app.route("/api/tabs", methods=["POST"])
def receive_tabs():
    data = request.get_json()
    if not data or "tabs" not in data:
        return jsonify({"error": "Missing tabs"}), 400

    tabs = data["tabs"]
    ungrouped = load_ungrouped()
    added = []
    for t in tabs:
        entry = {
            "url": t["url"],
            "title": t.get("title", ""),
            "favicon": t.get("favicon", ""),
            "addedAt": datetime.now().isoformat()
        }
        ungrouped.append(entry)
        added.append(entry)

    save_ungrouped(ungrouped)
    return jsonify({"ok": True, "added": len(added), "tabs": added})


@app.route("/api/ungrouped", methods=["GET"])
def list_ungrouped():
    return jsonify(load_ungrouped())


@app.route("/api/ungrouped/move", methods=["POST"])
def move_from_ungrouped():
    """Move tabs from ungrouped to a question group."""
    body = request.get_json()
    target_id = body.get("targetId", "")
    indices = body.get("indices", [])

    if not target_id or not indices:
        return jsonify({"error": "Missing targetId or indices"}), 400

    ungrouped = load_ungrouped()
    questions = load_questions()
    target = next((q for q in questions if q["id"] == target_id), None)
    if not target:
        return jsonify({"error": "Target not found"}), 404

    moved = []
    for i in sorted(indices, reverse=True):
        if 0 <= i < len(ungrouped):
            t = ungrouped.pop(i)
            moved.append({"url": t["url"], "title": t.get("title", ""),
                          "favicon": t.get("favicon", "")})

    moved.reverse()
    target["tabs"].extend(moved)
    save_ungrouped(ungrouped)
    save_questions(questions)
    return jsonify({"ok": True, "moved": len(moved)})


@app.route("/api/ungrouped/<int:idx>", methods=["DELETE"])
def delete_ungrouped(idx):
    ungrouped = load_ungrouped()
    if 0 <= idx < len(ungrouped):
        ungrouped.pop(idx)
        save_ungrouped(ungrouped)
        return jsonify({"ok": True})
    return jsonify({"error": "Index out of range"}), 404


@app.route("/api/questions", methods=["POST"])
def create_question():
    body = request.get_json()
    title = (body.get("title") or "").strip()
    if not title:
        return jsonify({"error": "Title required"}), 400
    questions = load_questions()
    q = {
        "id": uuid.uuid4().hex[:12],
        "title": title,
        "status": "unsolved",
        "createdAt": datetime.now().isoformat(),
        "tabs": []
    }
    questions.append(q)
    save_questions(questions)
    return jsonify({"ok": True, "question": q})


@app.route("/api/tabs/move", methods=["POST"])
def move_tabs():
    """Move tabs from one question to another."""
    body = request.get_json()
    source_id = body.get("sourceId", "")
    target_id = body.get("targetId", "")
    tab_indices = body.get("tabIndices", [])

    if not source_id or not target_id or source_id == target_id:
        return jsonify({"error": "Invalid source or target"}), 400

    questions = load_questions()
    source = next((q for q in questions if q["id"] == source_id), None)
    target = next((q for q in questions if q["id"] == target_id), None)
    if not source or not target:
        return jsonify({"error": "Source or target not found"}), 404

    # Sort indices descending to remove without shifting
    moved = []
    for i in sorted(tab_indices, reverse=True):
        if 0 <= i < len(source["tabs"]):
            moved.append(source["tabs"].pop(i))

    moved.reverse()
    target["tabs"].extend(moved)

    # Remove source if empty
    if not source["tabs"]:
        questions.remove(source)

    save_questions(questions)
    return jsonify({"ok": True, "sourceId": source_id, "targetId": target_id,
                    "moved": len(moved), "sourceEmpty": not source.get("tabs")})


@app.route("/api/questions", methods=["GET"])
def list_questions():
    questions = load_questions()
    # Sort by createdAt descending
    questions.sort(key=lambda q: q.get("createdAt", ""), reverse=True)
    return jsonify(questions)


@app.route("/api/questions/<qid>", methods=["PUT"])
def update_question(qid):
    questions = load_questions()
    for q in questions:
        if q["id"] == qid:
            body = request.get_json()
            for field in ("title", "status"):
                if field in body:
                    q[field] = body[field]
            if "tabs" in body:
                q["tabs"] = body["tabs"]
            save_questions(questions)
            return jsonify({"ok": True, "question": q})
    return jsonify({"error": "Not found"}), 404


@app.route("/api/questions/<qid>", methods=["DELETE"])
def delete_question(qid):
    questions = load_questions()
    questions = [q for q in questions if q["id"] != qid]
    save_questions(questions)
    return jsonify({"ok": True})


@app.route("/api/questions/merge", methods=["POST"])
def merge_questions():
    body = request.get_json()
    source_ids = body.get("sourceIds", [])
    target_id = body.get("targetId", "")

    questions = load_questions()
    target = next((q for q in questions if q["id"] == target_id), None)
    if not target:
        return jsonify({"error": "Target not found"}), 404

    sources = [q for q in questions if q["id"] in source_ids]
    for s in sources:
        target["tabs"].extend(s["tabs"])
        questions.remove(s)

    save_questions(questions)
    return jsonify({"ok": True, "question": target})


@app.route("/api/config", methods=["GET"])
def get_config():
    return jsonify(load_config())


@app.route("/api/config", methods=["PUT"])
def update_config():
    body = request.get_json()
    cfg = load_config()
    if "storage_dir" in body:
        # Move existing files?
        old_dir = get_storage_dir()
        new_dir = Path(body["storage_dir"])
        cfg["storage_dir"] = str(new_dir)
        save_config(cfg)
    if "port" in body:
        cfg["port"] = int(body["port"])
        save_config(cfg)
    return jsonify(cfg)


@app.route("/api/files", methods=["GET"])
def list_files():
    d = get_storage_dir()
    files = []
    if d.exists():
        for f in sorted(d.glob("questions-*.json"), reverse=True):
            files.append({"name": f.name, "path": str(f)})
    return jsonify(files)


@app.route("/api/questions/file/<fname>", methods=["GET"])
def load_file(fname):
    filepath = get_storage_dir() / fname
    if not filepath.exists():
        return jsonify({"error": "File not found"}), 404
    questions = load_questions(filepath)
    questions.sort(key=lambda q: q.get("createdAt", ""), reverse=True)
    return jsonify(questions)


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


if __name__ == "__main__":
    cfg = load_config()
    app.run(host="127.0.0.1", port=cfg.get("port", 19901), debug=False)
