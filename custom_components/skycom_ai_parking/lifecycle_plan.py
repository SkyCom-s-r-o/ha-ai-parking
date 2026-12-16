"""Pure update planning; never accept arbitrary HA service targets."""
import re
from urllib.parse import urlsplit

REPO_ID="1496286874"
REPO_PATH="/skycom-s-r-o/ha-ai-parking"
ADDON_SLUG="skycom_ai_parking_inference"
PROTOCOL=1

from .const import DEFAULT_INFERENCE_URLS
TRUSTED_SLUGS={url.split("://",1)[1].split(":",1)[0].replace("-","_") for url in DEFAULT_INFERENCE_URLS}

def version(value):
    m=re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)",str(value or ""))
    return tuple(map(int,m.groups())) if m else None

def repo_url(value):
    try:
        u=urlsplit(str(value or ""))
        path=u.path.lower().rstrip("/")
        return u.scheme=="https" and u.hostname=="github.com" and not u.username and not u.password and (path==REPO_PATH or path.startswith(REPO_PATH+"/releases/"))
    except ValueError:return False

def addon_slug(unique):
    m=re.fullmatch(r"((?:local|[0-9a-f]{8})_"+ADDON_SLUG+r")_(?:version_latest|update)",str(unique))
    return m.group(1) if m and m.group(1) in TRUSTED_SLUGS else None

def integration_match(platform,unique,attrs):
    return platform in ("hacs","marketplace") and (str(unique) in (REPO_ID,REPO_ID+"_update") or repo_url(attrs.get("release_url")))

def plan(integration,addon,running):
    """Both installed or advertised versions must converge on one stable release."""
    if not integration or not addon:return {"ok":False,"reason":"missing_entities"}
    if not all(x.get("available") and x.get("install") for x in (integration,addon)):
        return {"ok":False,"reason":"unavailable"}
    if any(x.get("progress") for x in (integration,addon)):return {"ok":False,"reason":"external_update"}
    iv,av=version(integration.get("installed")),version(addon.get("installed"))
    il,al=version(integration.get("latest")),version(addon.get("latest"))
    # HACS branch/commit installs cannot reliably identify a tagged pair.
    if not all((iv,av,il,al,version(running))):return {"ok":False,"reason":"unknown_version"}
    target=max(iv,av,il,al)
    if str(addon.get("slug","")).startswith("local_") and al<target:return {"ok":False,"reason":"local_addon_files_outdated","target":".".join(map(str,target))}
    if il!=target or al!=target:return {"ok":False,"reason":"different_versions"}
    if version(running)>target:return {"ok":False,"reason":"different_versions"}
    if iv!=version(running):return {"ok":False,"reason":"restart_required"}
    if iv==av==target:return {"ok":False,"reason":"up_to_date"}
    if (iv!=target and integration.get("state")!="on") or (av!=target and addon.get("state")!="on"):
        return {"ok":False,"reason":"unavailable"}
    return {"ok":True,"target":".".join(map(str,target)),"integration":iv!=target,"addon":av!=target,"reason":"ready"}

def managed_url(value,slug):
    """Blank (auto-discovery) or explicitly selected Supervisor app origin."""
    if not value:return True
    if not slug:return False
    return str(value).rstrip("/")=="http://"+slug.replace("_","-")+":8099"
