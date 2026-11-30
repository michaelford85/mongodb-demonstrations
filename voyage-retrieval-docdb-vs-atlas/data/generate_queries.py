#!/usr/bin/env python3
"""Generate the committed evaluation query fixture (data/eval_queries.jsonl).

Deterministic (same seed as the corpus generator). Gold labels are set by
construction: every query targets specific generated document IDs with graded
relevance 0-3.

Native-script question text is machine-authored and MUST be reviewed by a
native speaker before being shown externally.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from generate_corpus import CROPS, OUT, SEED

N_QUERIES = 150

# Common crops transliterated (machine-authored) per script. Crops not listed
# stay in English (code-mixing is intentional and realistic).
CROP_NATIVE = {
    "Devanagari": {
        "Wheat": "गेहूँ",
        "Rice": "धान",
        "Maize": "मक्का",
        "Cotton": "कपास",
        "Tomato": "टमाटर",
        "Onion": "प्याज",
        "Potato": "आलू",
        "Chickpea": "चना",
        "Sugarcane": "गन्ना",
        "Groundnut": "मूंगफली",
    },
    "Kannada": {
        "Wheat": "ಗೋಧಿ",
        "Rice": "ಭತ್ತ",
        "Maize": "ಜೋಳ",
        "Cotton": "ಹತ್ತಿ",
        "Tomato": "ಟೊಮ್ಯಾಟೊ",
        "Onion": "ಈರುಳ್ಳಿ",
        "Potato": "ಆಲೂಗಡ್ಡೆ",
        "Chickpea": "ಕಡಲೆ",
        "Sugarcane": "ಕಬ್ಬು",
        "Groundnut": "ಶೇಂಗಾ",
    },
    "Telugu": {
        "Wheat": "గోధుమ",
        "Rice": "వరి",
        "Maize": "మొక్కజొన్న",
        "Cotton": "పత్తి",
        "Tomato": "టమాటా",
        "Onion": "ఉల్లి",
        "Potato": "బంగాళదుంప",
        "Chickpea": "శనగ",
        "Sugarcane": "చెరకు",
        "Groundnut": "వేరుశనగ",
    },
    "Tamil": {
        "Wheat": "கோதுமை",
        "Rice": "நெல்",
        "Maize": "மக்காச்சோளம்",
        "Cotton": "பருத்தி",
        "Tomato": "தக்காளி",
        "Onion": "வெங்காயம்",
        "Potato": "உருளைக்கிழங்கு",
        "Chickpea": "கொண்டைக்கடலை",
        "Sugarcane": "கரும்பு",
        "Groundnut": "நிலக்கடலை",
    },
    "Gujarati": {
        "Wheat": "ઘઉં",
        "Rice": "ડાંગર",
        "Maize": "મકાઈ",
        "Cotton": "કપાસ",
        "Tomato": "ટામેટાં",
        "Onion": "ડુંગળી",
        "Potato": "બટાટા",
        "Chickpea": "ચણા",
        "Sugarcane": "શેરડી",
        "Groundnut": "મગફળી",
    },
}

ROMANIZED = {
    "Devanagari": {
        "Wheat": "gehu",
        "Rice": "dhaan",
        "Maize": "makka",
        "Cotton": "kapas",
        "Tomato": "tamatar",
        "Onion": "pyaaz",
        "Potato": "aaloo",
        "Chickpea": "chana",
        "Sugarcane": "ganna",
        "Groundnut": "moongphali",
    },
    "Kannada": {
        "Wheat": "godhi",
        "Rice": "bhatta",
        "Maize": "jola",
        "Cotton": "habbatti",
        "Tomato": "tomato",
        "Onion": "eerulli",
        "Potato": "aalugadde",
        "Chickpea": "kadale",
        "Sugarcane": "kabbu",
        "Groundnut": "shengaa",
    },
    "Telugu": {
        "Wheat": "godhuma",
        "Rice": "vari",
        "Maize": "mokkajonna",
        "Cotton": "patti",
        "Tomato": "tamata",
        "Onion": "ulli",
        "Potato": "bangaladumpa",
        "Chickpea": "shanaga",
        "Sugarcane": "cheraku",
        "Groundnut": "verushanaga",
    },
    "Tamil": {
        "Wheat": "gothumai",
        "Rice": "nel",
        "Maize": "makkacholam",
        "Cotton": "paruthi",
        "Tomato": "thakkali",
        "Onion": "vengayam",
        "Potato": "uralaikkizhangu",
        "Chickpea": "kondaikadalai",
        "Sugarcane": "karumbu",
        "Groundnut": "nilakadalai",
    },
    "Gujarati": {
        "Wheat": "ghau",
        "Rice": "dangar",
        "Maize": "makai",
        "Cotton": "kapas",
        "Tomato": "tameta",
        "Onion": "dungli",
        "Potato": "batata",
        "Chickpea": "chana",
        "Sugarcane": "sherdi",
        "Groundnut": "magfali",
    },
}

# Question frames per script. {crop} may be native or romanized.
FRAMES = {
    "Roman": {
        "agronomy": "How should I manage {crop} during {stage}?",
        "product_dose": "What is the dose per acre of {product} on {crop}?",
        "product_pest": "Which product controls {pest} on {crop}?",
        "article": "What are the symptoms and treatment of {sub} in {crop}?",
    },
    "Devanagari": {
        "agronomy": "{crop} के {stage} में क्या करना चाहिए?",
        "product_dose": "{product} की खुराक प्रति एकड़ क्या है {crop} में?",
        "product_pest": "{crop} में {pest} के लिए कौन सा उत्पाद इस्तेमाल करें?",
        "article": "{crop} में {sub} के लक्षण और इलाज क्या है?",
    },
    "Kannada": {
        "agronomy": "{crop} ಬೆಳೆಯಲ್ಲಿ {stage} ಸಮಯದಲ್ಲಿ ಏನು ಮಾಡಬೇಕು?",
        "product_dose": "{product} ಔಷಧದ ಪ್ರಮಾಣ ಎಷ್ಟು ಪ್ರತಿ ಎಕರೆಗೆ {crop} ಗೆ?",
        "product_pest": "{crop} ಬೆಳೆಯಲ್ಲಿ {pest} ನಿಯಂತ್ರಿಸಲು ಯಾವ ಉತ್ಪನ್ನ ಬಳಸಬೇಕು?",
        "article": "{crop} ಬೆಳೆಯಲ್ಲಿ {sub} ರೋಗದ ಲಕ್ಷಣಗಳು ಮತ್ತು ಚಿಕಿತ್ಸೆ ಯಾವುದು?",
    },
    "Telugu": {
        "agronomy": "{crop} పంటలో {stage} దశలో ఏమి చేయాలి?",
        "product_dose": "{product} మోతాదు ఎంత ఎకరాకు {crop} లో?",
        "product_pest": "{crop} పంటలో {pest} నియంత్రణకు ఏ ఉత్పత్తి వాడాలి?",
        "article": "{crop} పంటలో {sub} వ్యాధి లక్షణాలు మరియు చికిత్స ఏమిటి?",
    },
    "Tamil": {
        "agronomy": "{crop} பயிரில் {stage} கட்டத்தில் என்ன செய்ய வேண்டும்?",
        "product_dose": "{product} அளவு எவ்வளவு ஏக்கருக்கு {crop} இல்?",
        "product_pest": "{crop} பயிரில் {pest} கட்டுப்படுத்த எந்த பொருள் பயன்படுத்த வேண்டும்?",
        "article": "{crop} பயிரில் {sub} நோயின் அறிகுறிகள் மற்றும் சிகிச்சை என்ன?",
    },
    "Gujarati": {
        "agronomy": "{crop} પાકમાં {stage} સમયે શું કરવું?",
        "product_dose": "{product} નો ડોઝ પ્રતિ એકર કેટલો {crop} માં?",
        "product_pest": "{crop} પાકમાં {pest} માટે કયું ઉત્પાદન વાપરવું?",
        "article": "{crop} પાકમાં {sub} રોગના લક્ષણો અને સારવાર શું છે?",
    },
}

PESTS = ["aphid complex", "stem borer", "whitefly", "thrips", "pod borer", "armyworm"]
DISEASES = ["powdery mildew", "leaf spot complex", "rust complex", "blight complex"]

MISSPELLS = {
    "manage": "manag",
    "during": "durin",
    "dose": "does",
    "product": "prodct",
    "control": "controll",
    "should": "shud",
    "what": "wat",
    "which": "wich",
    "symptoms": "symtoms",
    "treatment": "tretment",
    "stage": "stge",
}


def misspell(q: str, rng: random.Random) -> str:
    """Deterministically inject one misspelling into a Roman-script query."""
    for k, v in MISSPELLS.items():
        if f" {k} " in f" {q} " and rng.random() < 0.5:
            return q.replace(k, v, 1)
    return q


def main() -> None:
    rng = random.Random(SEED + 1)
    agronomy = [json.loads(l) for l in open(OUT / "agronomy.jsonl")]
    products = [json.loads(l) for l in open(OUT / "products.jsonl")]
    articles = [json.loads(l) for l in open(OUT / "articles.jsonl")]

    # product name -> list of (doc_id, crop) for near-duplicate hard cases
    by_name: dict[str, list[dict]] = {}
    for p in products:
        by_name.setdefault(p["product name"], []).append(p)
    multi_crop = [n for n, ps in by_name.items() if len(ps) >= 8]

    queries = []
    case_n = 0
    scripts = list(FRAMES.keys())
    prev_q: str | None = None
    prev_crop: str | None = None

    while len(queries) < N_QUERIES:
        case_n += 1
        script = scripts[len(queries) % len(scripts)]
        is_follow_up = prev_q is not None and rng.random() < 0.2
        kind = rng.choice(["agronomy", "product_dose", "product_pest", "article"])
        crop = rng.choice(CROPS)
        native_crop = CROP_NATIVE.get(script, {}).get(crop, crop)

        if is_follow_up and prev_crop:
            crop = prev_crop
            native_crop = CROP_NATIVE.get(script, {}).get(crop, crop)

        stage = pname = pest = disease = None

        if kind == "agronomy":
            stage = rng.choice(["Sowing", "Vegetative", "Flowering", "Harvest"])
            cands = [d for d in agronomy if d["crop"] == crop and d["stage"] == stage]
            if not cands:
                continue
            gold = rng.choice(cands)
            same_stage = [d["_id"] for d in cands if d["_id"] != gold["_id"]][:2]
            frame = FRAMES[script]["agronomy"].format(crop=native_crop, stage=stage)
            q = {
                "intent": "AGRONOMY",
                "filters": {"crop": crop},
                "relevant_doc_ids": [
                    {"doc_id": gold["_id"], "relevance": 3},
                    *[{"doc_id": i, "relevance": 1} for i in same_stage],
                ],
            }
        elif kind == "product_dose":
            # Hard case: near-duplicate product across crops. Gold = exact crop.
            pname = rng.choice(multi_crop)
            crop = rng.choice(by_name[pname])["crop name"]  # must be a crop the product covers
            native_crop = CROP_NATIVE.get(script, {}).get(crop, crop)
            exact = next(p for p in by_name[pname] if p["crop name"] == crop)
            others = [p["_id"] for p in by_name[pname] if p["_id"] != exact["_id"]][:3]
            frame = FRAMES[script]["product_dose"].format(product=pname, crop=native_crop)
            q = {
                "intent": "PRODUCTS",
                "filters": {"crop": crop} if rng.random() < 0.5 else {},
                "relevant_doc_ids": [
                    {"doc_id": exact["_id"], "relevance": 3},
                    *[{"doc_id": i, "relevance": 1} for i in others],
                ],
            }
        elif kind == "product_pest":
            pest = rng.choice(PESTS)
            cands = [
                p for p in products if p["crop name"] == crop and pest in p["textContent"].lower()
            ]
            if not cands:
                continue
            gold = rng.choice(cands)
            frame = FRAMES[script]["product_pest"].format(crop=native_crop, pest=pest)
            q = {
                "intent": "PRODUCTS",
                "filters": {"crop": crop},
                "relevant_doc_ids": [{"doc_id": gold["_id"], "relevance": 3}],
            }
        else:
            disease = rng.choice(DISEASES)
            cands = [a for a in articles if disease in a["sub-topic"]]
            if not cands:
                continue
            gold = rng.choice([a for a in cands if a["crop"] == crop] or cands)
            frame = FRAMES[script]["article"].format(crop=native_crop, sub=disease)
            q = {
                "intent": "ARTICLES" if False else "AGRONOMY",
                "filters": {},
                "relevant_doc_ids": [
                    {"doc_id": gold["_id"], "relevance": 3},
                    *[
                        {"doc_id": a["_id"], "relevance": 1}
                        for a in cands
                        if a["_id"] != gold["_id"]
                    ][:2],
                ],
            }

        original = misspell(frame, rng) if script == "Roman" else frame
        english = FRAMES["Roman"][kind].format(
            crop=crop, stage=stage, product=pname, pest=pest, sub=disease
        )

        queries.append(
            {
                "case_id": f"case_{case_n:04d}",
                "intent": q["intent"],
                "language_script": script,
                "original_question": original,
                "english_rephrase": english,
                "is_follow_up": is_follow_up,
                "previous_question": prev_q if is_follow_up else None,
                "filters": q["filters"],
                "relevant_doc_ids": q["relevant_doc_ids"],
            }
        )
        prev_q = original
        prev_crop = crop if kind in ("agronomy", "product_pest") else None

    out = HERE / "eval_queries.jsonl"
    with open(out, "w") as f:
        for q in queries:
            f.write(json.dumps(q, ensure_ascii=False) + "\n")
    print(f"wrote {len(queries)} queries -> {out}")


if __name__ == "__main__":
    main()
