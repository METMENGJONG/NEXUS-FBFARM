import time

import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

_session = requests.Session()
_session.headers.update({'User-Agent': 'Mozilla/5.0'})
_session.verify = False

import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def check_uid_health(uid):
    """Return "Live", "Die" or "Unknown" for a UID.

    * "Live"    - Graph returned picture metadata with real dimensions, or a real photo
    * "Die"     - Graph explicitly rejected the UID (error payload / HTTP error)
    * "Unknown" - only the profile silhouette without dimensions was returned (a live
                  account WITHOUT a profile photo looks exactly like this - previously
                  this was mis-reported as "Die"), or the request itself failed.
                  Callers should fall back to a browser session check.
    """
    uid = str(uid or '').strip()
    if not uid:
        return 'Die'
    url = f'https://graph.facebook.com/{uid}/picture?redirect=false&width=100&height=100'
    saw_network_error = False
    for attempt in range(2):
        try:
            resp = _session.get(url, timeout=8)
        except Exception:
            saw_network_error = True
            if attempt == 0:
                time.sleep(0.6)
            continue
        try:
            payload = resp.json()
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            # Blocked / HTML error page -> ambiguous.
            return 'Unknown' if 200 <= resp.status_code < 500 else 'Die'
        if payload.get('error'):
            return 'Die'
        data = payload.get('data')
        if not isinstance(data, dict):
            return 'Unknown'
        if data.get('is_silhouette') is False:
            return 'Live'
        if data.get('height') or data.get('width'):
            return 'Live'
        return 'Unknown'
    return 'Unknown' if saw_network_error else 'Die'


def check_uid(uid):
    """Legacy two-state check used by the 'Check Live' table action."""
    return 'Live' if check_uid_health(uid) == 'Live' else 'Die'


def check_uids(uids, max_workers=500):
    results = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(check_uid, uid): uid for uid in uids if uid.strip()}
        for future in as_completed(futures):
            uid = futures[future]
            results[uid] = future.result()
    return results
