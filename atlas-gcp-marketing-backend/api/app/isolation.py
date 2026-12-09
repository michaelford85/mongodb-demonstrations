"""Country isolation enforced in the data-access layer.

"Placement decides where data is stored; access control and encryption decide
who can read it." Every request carries X-User-Country; reads and writes are
pinned to that country, and any attempt to touch another country's data is
rejected here — before MongoDB ever sees the query.
"""
from fastapi import HTTPException, Request

ALLOWED_COUNTRIES = {
    "US", "CA", "BR", "AR", "DE", "FR", "PL", "ES", "IN", "ID", "ZA", "KE",
}

REGION_BY_COUNTRY = {
    "US": "AMER", "CA": "AMER", "BR": "AMER", "AR": "AMER",
    "DE": "EU", "FR": "EU", "PL": "EU", "ES": "EU",
    "IN": "APAC", "ID": "APAC",
    "ZA": "AFRICA", "KE": "AFRICA",
}


def user_country(request: Request) -> str:
    country = request.headers.get("X-User-Country", "").upper()
    if country not in ALLOWED_COUNTRIES:
        raise HTTPException(403, "missing or unknown X-User-Country header")
    return country


def ensure_same_country(user_country: str, target_country: str) -> str:
    """The heart of the isolation story: a DE user asking for BR data stops here."""
    target = (target_country or "").upper()
    if target != user_country.upper():
        raise HTTPException(
            403,
            detail=(
                f"blocked by data-access layer: user in '{user_country.upper()}' "
                f"may not read data for '{target}'"
            ),
        )
    return target


def routing_db(country: str):
    """If the in-country cluster is enabled and this country is the regulated
    one, route to it; otherwise route to the main regional cluster."""
    from . import db as dbmod, config
    if config.IN_COUNTRY_URI and country.lower() == config.IN_COUNTRY_CODE:
        return dbmod.in_country_db()
    return dbmod.db()
