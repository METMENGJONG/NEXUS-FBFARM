import re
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


BASE_URL = "https://yshshopmails.com"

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
    r = _request("GET", f"{BASE_URL}/v1/api/user",
        headers={"api_key": api_key}, timeout=15)
    return float(r.json()["balance"])


def check_stock(service="facebook"):
    r = _request("GET", f"{BASE_URL}/v1/stock",
        params={"service": service}, timeout=15)
    return r.json()


def rent_number(api_key, service="facebook"):
    r = _request("GET", f"{BASE_URL}/v1/api/create-order.php",
        params={"key": api_key, "service": service},
        timeout=20)
    data = r.json()
    if isinstance(data, dict):
        if data.get("status") == "error":
            raise Exception(data.get("message", "create order failed"))
        if "error" in data:
            raise Exception(data["error"])
        if "order_id" in data:
            ident = data.get("mail") or data.get("phone") or ""
            if ident:
                return data["order_id"], ident
    raise Exception(f"Unexpected create-order response: {data}")


def get_code_oath2(full_data, retry=50, poll_every=3, log=None):
    url = "https://yshshopmails.shop/v1/api/get_code_oath2"
    for attempt in range(retry):
        try:
            r = _session.get(url, params={"data": full_data}, timeout=20)
            r.raise_for_status()
            json_data = r.json()
            if log:
                log(f"get_code_oath2: {json_data}")
            messages = json_data if isinstance(json_data, list) else [json_data] if isinstance(json_data, dict) else []
            for message in messages:
                if not isinstance(message, dict):
                    continue
                sender = str(message.get("from", "")).lower()
                content = str(message.get("content", ""))
                code_value = str(message.get("code", ""))
                is_facebook = "facebook" in sender
                has_confirmation = any(
                    keyword in content.lower()
                    for keyword in ["confirmation", "code", "confirm", "verification"]
                )
                has_digits_pattern = bool(re.search(r"\b\d{5,8}\b", content))
                if code_value:
                    if log:
                        log(f"code found: {code_value}")
                    return code_value
                elif is_facebook or has_confirmation or has_digits_pattern:
                    code_match = re.search(r"\b\d{5,8}\b", content)
                    if code_match:
                        code = code_match.group(0)
                        if log:
                            log(f"Confirmation code found: {code}")
                        return code
        except Exception as e:
            if log:
                log(f"get_code_oath2 error: {e}")
        if attempt < retry - 1:
            time.sleep(poll_every)
    return None


def wait_for_sms(api_key, order_id, poll_every=5, timeout=120, log=None):
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = None
        try:
            r = _request("GET", f"{BASE_URL}/v1/api/check-otp.php",
                params={"id": order_id, "key": api_key},
                timeout=15)
            data = r.json()
        except Exception as e:
            if log:
                log(f"check-otp error: {e}")
            time.sleep(poll_every)
            continue
        status = data.get("status", "")
        otp = data.get("otp", "")
        if log:
            log(f"check-otp: {data}")
        if otp:
            return otp
        if status in ("failed", "expired", "error", "canceled"):
            return None
        time.sleep(poll_every)
    return None