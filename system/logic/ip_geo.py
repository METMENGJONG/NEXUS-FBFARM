import json
import threading
import time

import requests

TIMEOUT = 8
CACHE_TTL = 600

COUNTRY_LOCALES = {
    "KH": "km-KH",
    "TH": "th-TH",
    "VN": "vi-VN",
    "ID": "id-ID",
    "MY": "ms-MY",
    "SG": "en-SG",
    "PH": "en-PH",
    "JP": "ja-JP",
    "KR": "ko-KR",
    "CN": "zh-CN",
    "TW": "zh-TW",
    "HK": "zh-HK",
    "IN": "en-IN",
    "US": "en-US",
    "CA": "en-CA",
    "GB": "en-GB",
    "AU": "en-AU",
    "NZ": "en-NZ",
    "DE": "de-DE",
    "FR": "fr-FR",
    "ES": "es-ES",
    "IT": "it-IT",
    "PT": "pt-PT",
    "BR": "pt-BR",
    "RU": "ru-RU",
    "TR": "tr-TR",
    "AE": "ar-AE",
    "SA": "ar-SA",
    "NL": "nl-NL",
    "PL": "pl-PL",
    "SE": "sv-SE",
    "UA": "uk-UA",
}

_CACHE = {"data": None, "ts": 0}
_LOCK = threading.Lock()


def _fetch():
    try:
        r = requests.get("https://ipwho.is/", timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
        if data.get("success") and data.get("latitude") is not None and data.get("longitude") is not None:
            cc = str(data.get("country_code") or "").upper()
            return {
                "ip": str(data.get("ip") or ""),
                "latitude": float(data["latitude"]),
                "longitude": float(data["longitude"]),
                "accuracy": 50,
                "timezone": str((data.get("timezone") or {}).get("id") or ""),
                "locale": COUNTRY_LOCALES.get(cc, "en-US"),
                "country_code": cc,
                "country": str(data.get("country") or ""),
                "city": str(data.get("city") or ""),
            }
    except Exception:
        pass
    try:
        r = requests.get("https://ipinfo.io/json", timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
        lat, lon = [float(x) for x in str(data.get("loc") or "").split(",")[:2]]
        cc = str(data.get("country") or "").upper()
        return {
            "ip": str(data.get("ip") or ""),
            "latitude": lat,
            "longitude": lon,
            "accuracy": 50,
            "timezone": str(data.get("timezone") or ""),
            "locale": COUNTRY_LOCALES.get(cc, "en-US"),
            "country_code": cc,
            "country": "",
            "city": str(data.get("city") or ""),
        }
    except Exception:
        return None


def get_ip_geo(force=False):
    now = time.time()
    with _LOCK:
        if not force and _CACHE["data"] is not None and now - _CACHE["ts"] < CACHE_TTL:
            return _CACHE["data"]
    data = _fetch()
    if data is not None:
        with _LOCK:
            _CACHE["data"] = data
            _CACHE["ts"] = time.time()
    return data


def apply_ip_geo_cdp(driver, geo=None):
    geo = get_ip_geo() if geo is None else geo
    if not geo:
        return None
    if geo.get("latitude") is not None and geo.get("longitude") is not None:
        try:
            driver.execute_cdp_cmd("Emulation.setGeolocationOverride", {
                "latitude": geo["latitude"],
                "longitude": geo["longitude"],
                "accuracy": geo.get("accuracy", 50),
            })
        except Exception:
            pass
        try:
            driver.execute_cdp_cmd("Browser.grantPermissions", {
                "permissions": ["geolocation"],
                "origin": "https://www.facebook.com",
            })
        except Exception:
            pass
    if geo.get("timezone"):
        try:
            driver.execute_cdp_cmd("Emulation.setTimezoneOverride", {
                "timezoneId": geo["timezone"],
            })
        except Exception:
            pass
    if geo.get("locale"):
        try:
            driver.execute_cdp_cmd("Emulation.setLocaleOverride", {
                "locale": geo["locale"],
            })
        except Exception:
            pass
        try:
            driver.execute_cdp_cmd("Network.setExtraHTTPHeaders", {
                "headers": {"Accept-Language": geo["locale"]},
            })
        except Exception:
            pass
    return geo


def get_ip_geo_from_browser(driver, timeout=8):
    """Read the browser's own public IP/location (respects VPN/proxy)."""
    def _parse_ipwho(data):
        if isinstance(data, dict) and data.get("success") and data.get("ip"):
            cc = str(data.get("country_code") or "").upper()
            tz = (data.get("timezone") or {})
            return {
                "ip": str(data.get("ip") or ""),
                "latitude": data.get("latitude"),
                "longitude": data.get("longitude"),
                "accuracy": 50,
                "timezone": str(tz.get("id") or ""),
                "locale": COUNTRY_LOCALES.get(cc, "en-US"),
                "country_code": cc,
                "country": str(data.get("country") or ""),
                "city": str(data.get("city") or ""),
            }
        return None

    def _parse_ipinfo(data):
        if not isinstance(data, dict) or not data.get("ip"):
            return None
        loc = str(data.get("loc") or "")
        lat, lon = (loc.split(",") + [None, None])[:2]
        cc = str(data.get("country") or "").upper()
        return {
            "ip": str(data.get("ip") or ""),
            "latitude": float(lat) if lat else None,
            "longitude": float(lon) if lon else None,
            "accuracy": 50,
            "timezone": str(data.get("timezone") or ""),
            "locale": COUNTRY_LOCALES.get(cc, "en-US"),
            "country_code": cc,
            "country": "",
            "city": str(data.get("city") or ""),
        }

    prev = None
    try:
        prev = driver.current_url
    except Exception:
        prev = None
    # Remember the page-load timeout: we shorten it for the geo endpoints and MUST
    # restore it afterwards, otherwise later driver.get() calls time out intermittently.
    prev_timeout = None
    try:
        t = driver.timeouts
        if t is not None and t.page_load is not None:
            prev_timeout = max(5.0, float(t.page_load) / 1000.0)
    except Exception:
        prev_timeout = None

    result = None
    # Navigate to API endpoints so result comes from browser network (VPN), not PC.
    for url, parser in (
        ("https://ipwho.is/?fields=success,ip,latitude,longitude,timezone,country_code,country,city", _parse_ipwho),
        ("https://ipinfo.io/json", _parse_ipinfo),
    ):
        try:
            driver.set_page_load_timeout(timeout)
            driver.get(url)
            time.sleep(1)
            body = ""
            try:
                body = driver.find_element("tag name", "body").text or ""
            except Exception:
                body = driver.page_source or ""
            start = body.find("{")
            end = body.rfind("}")
            if start != -1 and end > start:
                data = json.loads(body[start:end + 1])
                parsed = parser(data)
                if parsed:
                    result = parsed
                    break
        except Exception:
            continue

    if prev and str(prev).startswith("http"):
        try:
            driver.set_page_load_timeout(prev_timeout or 45)
        except Exception:
            pass
        try:
            driver.get(prev)
            time.sleep(1)
        except Exception:
            try:
                driver.execute_script("window.stop();")
            except Exception:
                pass
    try:
        driver.set_page_load_timeout(prev_timeout or 45)
    except Exception:
        pass
    return result
