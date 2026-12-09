"""Chapter 2: country isolation and data placement."""
from fastapi import APIRouter, HTTPException, Request

from .. import db as dbmod, config, crypto, isolation

router = APIRouter(prefix="/chapters/2", tags=["isolation"])


@router.get("/leads/{country}")
async def read_leads(request: Request, country: str):
    """A user requesting leads for a country. Cross-country reads are blocked
    by the data-access layer (isolation.ensure_same_country)."""
    uc = isolation.user_country(request)
    target = isolation.ensure_same_country(uc, country)  # raises 403 if != uc
    db = isolation.routing_db(target)
    leads = []
    async for lead in db["leads"].find({"country": target}).limit(5):
        contact = lead.get("contact", {})
        lead["_id"] = str(lead["_id"])
        # never ship raw ciphertext: report that contact fields are encrypted
        lead["contact"] = {
            "email": f"<encrypted:{'yes' if contact.get('email') else 'no'}>",
            "phone": f"<encrypted:{'yes' if contact.get('phone') else 'no'}>",
        }
        lead["farm"] = lead.get("farm", {})
        if isinstance(lead["farm"].get("location"), dict):
            lead["farm"]["location"] = "GeoJSON Point"
        lead["updated_at"] = str(lead.get("updated_at"))
        leads.append(lead)
    return {"user_country": uc, "data_country": target, "leads": leads}


@router.get("/analyst-check/{user}/{view_country}")
async def analyst_check(user: str, view_country: str):
    """Connect as e.g. analyst_de and try to read leads_view_br.

    The custom role only grants find on the home country's view, so the base
    collection and other countries' views fail with an authorization error.
    """
    import os
    uri = os.environ.get(f"ANALYST_URI_{user.upper()}", "")
    if not uri:
        return {"user": user, "error": f"no connection string for {user}; "
                "create per-country analyst users in Atlas (see terraform/00-foundation)"}
    from pymongo import MongoClient
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        base_attempt = "read base collection: ALLOWED"
        try:
            client["marketing"]["leads"].find_one()
        except Exception as exc:
            base_attempt = f"read base collection: BLOCKED ({type(exc).__name__})"
        other_attempt = f"read leads_view_{view_country}: ALLOWED"
        try:
            client["marketing"][f"leads_view_{view_country}"].find_one()
        except Exception as exc:
            other_attempt = f"read leads_view_{view_country}: BLOCKED ({type(exc).__name__})"
        return {"user": user, "base_attempt": base_attempt,
                "cross_view_attempt": other_attempt}
    except Exception as exc:
        return {"user": user, "error": str(exc)}


@router.get("/decrypt-check/{lead_country}/{key_country}")
async def decrypt_check(lead_country: str, key_country: str):
    """Decrypt a lead's contact fields with one country's data key.

    BR fields + BR key -> works. BR fields + DE key -> fails.
    """
    db = isolation.routing_db(lead_country.lower())
    lead = await db["leads"].find_one({"country": lead_country.upper(),
                                       "contact.email": {"$exists": True}})
    if not lead:
        raise HTTPException(404, "no encrypted lead found for this country; run seed")
    email = crypto.try_decrypt(key_country.upper(), lead["contact"]["email"])
    phone = crypto.try_decrypt(key_country.upper(), lead["contact"]["phone"])
    return {
        "lead_country": lead_country.upper(), "key_country": key_country.upper(),
        "decrypted_email": email, "decrypted_phone": phone,
        "works": not email.startswith("<"),
    }


@router.get("/placement")
async def placement():
    """Which countries live where. Placement decides where data is stored."""
    main = sorted(isolation.ALLOWED_COUNTRIES - {config.IN_COUNTRY_CODE.upper()})
    return {
        "main_cluster_countries": main,
        "main_cluster_region": os_env("GCP_REGION", "us-central1"),
        "in_country_enabled": bool(config.IN_COUNTRY_URI),
        "in_country": {
            "country": config.IN_COUNTRY_CODE.upper(),
            "region": os_env("IN_COUNTRY_REGION", "europe-west3"),
            "note": "regulated jurisdiction isolated on a separate cluster in its own region",
        } if config.IN_COUNTRY_URI else None,
        "message": ("placement decides where data is stored; access control and "
                    "encryption decide who can read it"),
    }


def os_env(key, default):
    import os
    return os.environ.get(key, default)
