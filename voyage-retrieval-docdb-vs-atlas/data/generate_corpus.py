#!/usr/bin/env python3
"""Generate the synthetic multilingual agricultural-advisory corpus.

Deterministic (fixed seed). Writes JSONL files to data/generated/:
  agronomy.jsonl, products.jsonl, articles.jsonl

All names, products, and advice are synthetic and brand-neutral
("Product A-17 Insecticide" style). No real-world data.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "generated"

SEED = 42
N_AGRONOMY = 1500
N_PRODUCTS = 600
N_ARTICLES = 150

CROPS = [
    "Wheat",
    "Rice",
    "Maize",
    "Barley",
    "Sorghum",
    "Pearl Millet",
    "Cotton",
    "Sugarcane",
    "Groundnut",
    "Mustard",
    "Soybean",
    "Sunflower",
    "Sesame",
    "Chickpea",
    "Pigeon Pea",
    "Green Gram",
    "Black Gram",
    "Lentil",
    "Field Pea",
    "Tomato",
    "Onion",
    "Potato",
    "Cabbage",
    "Cauliflower",
    "Okra",
    "Brinjal",
    "Chilli",
    "Cucumber",
    "Watermelon",
    "Muskmelon",
    "Grapes",
    "Mango",
    "Banana",
    "Pomegranate",
    "Citrus",
    "Papaya",
    "Guava",
    "Sapota",
    "Rose",
    "Marigold",
    "Chrysanthemum",
    "Jasmine",
    "Coriander",
    "Fenugreek",
    "Cumin",
    "Fennel",
]

# (stage, sub-stage, start_day, end_day) relative to sowing / bud break
STAGE_TEMPLATE = [
    ("Sowing", "Seed Treatment", -5, 0),
    ("Sowing", "Land Preparation", -10, -1),
    ("Sowing", "Sowing & Germination", 0, 7),
    ("Vegetative", "Early Vegetative", 8, 25),
    ("Vegetative", "Tillering / Branching", 20, 45),
    ("Vegetative", "Nutrient Top-up", 25, 40),
    ("Flowering", "Bud Initiation", 45, 60),
    ("Flowering", "Peak Flowering", 60, 75),
    ("Fruiting", "Fruit Set", 70, 90),
    ("Fruiting", "Grain Filling", 85, 110),
    ("Harvest", "Pre-Harvest Interval", 110, 120),
    ("Harvest", "Harvest & Dry-down", 120, 135),
]

PRODUCT_CATEGORIES = [
    "Insecticide",
    "Fungicide",
    "Herbicide",
    "Seed Treatment",
    "Crop Efficiency",
]

# Synthetic brand-neutral products: letter-number codes by category
CATEGORY_PREFIX = {
    "Insecticide": "A",
    "Fungicide": "F",
    "Herbicide": "H",
    "Seed Treatment": "S",
    "Crop Efficiency": "E",
}

TECH_NAMES = [
    "compound-X1 25% SC",
    "compound-X2 75% WP",
    "compound-X3 48% EC",
    "compound-X4 20% SL",
    "compound-X5 70% WDG",
    "compound-X6 35% CS",
    "compound-X7 10% SC",
    "compound-X8 90% WDG",
    "compound-X9 15% EC",
    "compound-X10 50% WP",
]

PEST_NAMES = [
    "aphid complex",
    "stem borer",
    "leafhopper",
    "whitefly",
    "thrips",
    "pod borer",
    "armyworm",
    "mite complex",
    "leaf miner",
    "fruit fly",
]

DISEASE_NAMES = [
    "powdery mildew",
    "rust complex",
    "leaf spot complex",
    "blight complex",
    "wilt complex",
    "downy mildew",
    "smut complex",
    "root rot complex",
]

DOSES = ["100 ml", "150 ml", "200 ml", "250 g", "300 g", "400 g", "500 ml"]
DILUTIONS = ["150 L water/acre", "200 L water/acre", "500 L water/acre"]
WAITING_PERIODS = ["7 days", "10 days", "14 days", "21 days", "30 days"]

ADVICE_TEMPLATES = [
    "For {crop} at the {stage} stage ({sub_stage}), monitor the field between day {start} and day {end} and apply irrigation based on soil moisture rather than a fixed calendar. {detail}",
    "During {sub_stage} of {crop} (day {start} to day {end}), keep {detail}",
    "Scout {crop} fields weekly during {stage} / {sub_stage} (day {start}-{end}); {detail}",
    "A balanced nutrient schedule for {crop} around {sub_stage} should {detail}",
]

DETAILS = [
    "split nitrogen application so that no more than half is applied before flowering.",
    "maintain a weed-free band of fifteen centimetres around the plant base.",
    "avoid overhead irrigation in the evening to reduce foliar disease pressure.",
    "record pest counts on five randomly selected plants per hectare.",
    "retain crop residue on the surface to reduce soil evaporation.",
    "calibrate the sprayer to deliver uniform droplet coverage on the lower canopy.",
    "drain excess water within twenty-four hours of heavy rainfall.",
    "delay harvest until grain moisture falls below the target level for safe storage.",
]


def stage_list(rng: random.Random, crop: str) -> list[tuple[str, str, int, int]]:
    """Per-crop stage calendar with slight deterministic jitter on day ranges."""
    out = []
    for stage, sub, s, e in STAGE_TEMPLATE:
        jitter = rng.randint(-3, 3)
        out.append((stage, sub, s + jitter, e + jitter))
    return out


def make_products(rng: random.Random) -> list[dict]:
    """Build ~40 base products, then expand each across several crops so that
    some products are used on many crops (hard near-duplicate cases)."""
    products = []
    idx = 0
    for cat in PRODUCT_CATEGORIES:
        for n in range(1, 9):  # 8 base products per category = 40
            idx += 1
            name = f"Product {CATEGORY_PREFIX[cat]}-{n:02d} {cat}"
            base = {
                "name": name,
                "category": cat,
                "tech": TECH_NAMES[idx % len(TECH_NAMES)],
                "dose": DOSES[idx % len(DOSES)],
                "dilution": DILUTIONS[idx % len(DILUTIONS)],
                "wait": WAITING_PERIODS[idx % len(WAITING_PERIODS)],
                "pest": PEST_NAMES[idx % len(PEST_NAMES)],
            }
            # assign crops: some get many (20-40), some few (5-15)
            n_crops = rng.randint(20, 40) if idx % 3 == 1 else rng.randint(5, 15)
            crops = rng.sample(CROPS, n_crops)
            for crop in crops:
                target_pests = (
                    rng.sample(PEST_NAMES, 3)
                    if cat == "Insecticide"
                    else (
                        rng.sample(DISEASE_NAMES, 3)
                        if cat == "Fungicide"
                        else ["weeds"]
                        if cat == "Herbicide"
                        else ["soil pests", rng.choice(PEST_NAMES)]
                    )
                )
                text = "\n".join(
                    [
                        f"crop: {crop}",
                        f"product name: {base['name']}",
                        f"product type: {base['category']}",
                        f"technical name: {base['tech']}",
                        f"dose per acre: {base['dose']}",
                        f"dilution: {base['dilution']}",
                        f"target pests: {', '.join(target_pests)}",
                        f"waiting period: {base['wait']}",
                        f"alternate crop names: {', '.join(rng.sample(CROPS, 3))}",
                    ]
                )
                products.append(
                    {
                        "_id": f"product_{idx:04d}_{crop.lower().replace(' ', '-')}",
                        "textContent": text,
                        "crop name": crop,
                        "product name": base["name"],
                        "product category": cat,
                        "type": "product",
                    }
                )
    return products


def make_agronomy(rng: random.Random, products: list[dict]) -> list[dict]:
    docs = []
    for i in range(N_AGRONOMY):
        crop = rng.choice(CROPS)
        stage, sub, s, e = rng.choice(stage_list(rng, crop))
        tmpl = rng.choice(ADVICE_TEMPLATES)
        detail = rng.choice(DETAILS)
        body = tmpl.format(crop=crop, stage=stage, sub_stage=sub, start=s, end=e, detail=detail)
        meta = (
            f"(crop: {crop}, stage: {stage}, sub-stage: {sub}, "
            f"sub-stage-start-day: {s}, sub-stage-end-day: {e})"
        )
        crop_prod = [p for p in products if p["crop name"] == crop] or products
        linked = rng.choice(crop_prod)
        docs.append(
            {
                "_id": f"agronomy_{i:04d}",
                "text": f"{body} {meta}",
                "crop": crop,
                "stage": stage,
                "sub-stage": sub,
                "sub-stage-start-day": s,
                "sub-stage-end-day": e,
                "related_product_id": linked["_id"],
            }
        )
    return docs


def make_articles(rng: random.Random) -> list[dict]:
    topics = [
        ("Pest Management", PEST_NAMES),
        ("Disease Management", DISEASE_NAMES),
    ]
    articles = []
    for i in range(N_ARTICLES):
        topic, names = topics[i % 2]
        sub = rng.choice(names)
        crop = rng.choice(CROPS)
        if topic == "Pest Management":
            body = (
                f"Symptoms of {sub} on {crop} include curled leaves, sticky honeydew, "
                f"and stunted shoot growth visible from a distance. "
                f"Treatment: begin with cultural control such as yellow sticky traps and "
                f"removal of affected plant parts; if populations exceed the economic "
                f"threshold, apply a labelled insecticide at the recommended dose and "
                f"rotate the mode of action between sprays. Natural enemies such as "
                f"ladybird beetles and parasitoid wasps should be conserved by avoiding "
                f"broad-spectrum sprays during flowering."
            )
        else:
            body = (
                f"Symptoms of {sub} on {crop} appear as discoloured lesions on leaves and "
                f"stems, often with a chlorotic halo, spreading rapidly in humid weather. "
                f"Treatment: remove and destroy infected debris, improve air circulation by "
                f"adjusting plant spacing, and apply a labelled fungicide protectively before "
                f"rainfall events rather than curatively after lesions expand. "
                f"Seed treatment before sowing reduces early-season inoculum."
            )
        articles.append(
            {
                "_id": f"article_{i:04d}",
                "topic": topic,
                "sub-topic": sub,
                "crop": crop,
                "text": body,
                "type": "article",
            }
        )
    return articles


def main() -> None:
    rng = random.Random(SEED)
    OUT.mkdir(parents=True, exist_ok=True)
    products = make_products(rng)
    agronomy = make_agronomy(rng, products)
    articles = make_articles(rng)
    for name, docs in [
        ("agronomy.jsonl", agronomy),
        ("products.jsonl", products),
        ("articles.jsonl", articles),
    ]:
        with open(OUT / name, "w") as f:
            f.writelines(json.dumps(d, ensure_ascii=False) + "\n" for d in docs)
        print(f"wrote {len(docs)} docs -> {OUT / name}")


if __name__ == "__main__":
    main()
