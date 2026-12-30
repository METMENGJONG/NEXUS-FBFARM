import time
import ssl

import requests
from requests.adapters import HTTPAdapter
from urllib3.poolmanager import PoolManager


class _SSLAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
        kwargs["ssl_context"] = ctx
        return super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, *args, **kwargs):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
        kwargs["ssl_context"] = ctx
        return super().proxy_manager_for(*args, **kwargs)


BASE_URL = "https://angkorphonesms.shop"

_session = requests.Session()
_session.mount("https://", _SSLAdapter())


def _request(method, url, max_retries=3, **kwargs):
    for attempt in range(1, max_retries + 1):
        try:
            r = _session.request(method, url, **kwargs)
            r.raise_for_status()
            return r
        except (requests.exceptions.SSLError,
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout) as e:
            if attempt < max_retries:
                wait = 2 ** attempt
                time.sleep(wait)
            else:
                raise


def get_balance(api_key):
    r = _request("GET", f"{BASE_URL}/v1/api/user", params={"key": api_key}, timeout=15)
    return float(r.json()["balance"])


def check_stock(category="fb", country=None):
    params = {"category": category}
    if country:
        params["country"] = country
    r = _request("GET", f"{BASE_URL}/v1/stock", params=params, timeout=15)
    return r.json()


def rent_number(api_key, category="fb", country="kh"):
    r = _request("GET", f"{BASE_URL}/v1/api/create-order.php",
        params={"key": api_key, "category": category, "country": country},
        timeout=20)
    data = r.json()
    if isinstance(data, dict):
        if data.get("status") == "error":
            raise Exception(data.get("message", "rent failed"))
        if "error" in data:
            raise Exception(data["error"])
        if "order_id" in data and "phone" in data:
            return data["order_id"], data["phone"]
    raise Exception(f"Unexpected create-order response: {data}")


def wait_for_sms(api_key, order_id, poll_every=5, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = _request("GET", f"{BASE_URL}/v1/api/check-otp.php",
            params={"id": order_id, "key": api_key},
            timeout=15)
        data = r.json()
        status = data.get("status", "")
        if status == "success":
            otp = data.get("otp", "")
            if otp:
                return otp
        elif status in ("failed", "expired", "error", "canceled"):
            return None
        time.sleep(poll_every)
    return None
