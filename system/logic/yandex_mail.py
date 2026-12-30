import imaplib
import email
import re
import time
from email.header import decode_header
from email.utils import parsedate_to_datetime

IMAP_HOST = "imap.yandex.ru"
IMAP_PORT = 993
LOGIN_DOMAINS = ("yandex.com", "yandex.ru", "ya.ru")
CODE_RE = re.compile(r"\b(\d{5,8})\b")
FACEBOOK_HINTS = (
    "facebook", "confirmation", "confirm", "verification",
    "код", "подтвержд",
)


def _decode(value):
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="ignore")
    out = []
    for text, enc in decode_header(value):
        if isinstance(text, bytes):
            out.append(text.decode(enc or "utf-8", errors="ignore"))
        else:
            out.append(text)
    return "".join(out)


def _get_body(msg):
    parts = []
    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get("Content-Disposition", "")).lower()
            if "attachment" in disp:
                continue
            ctype = part.get_content_type()
            if ctype in ("text/plain", "text/html"):
                try:
                    payload = part.get_payload(decode=True)
                    if payload is None:
                        continue
                    charset = part.get_content_charset() or "utf-8"
                    parts.append(payload.decode(charset, errors="ignore"))
                except Exception:
                    continue
    else:
        try:
            payload = msg.get_payload(decode=True)
            charset = msg.get_content_charset() or "utf-8"
            parts.append(payload.decode(charset, errors="ignore"))
        except Exception:
            parts.append(str(msg.get_payload()))
    return "\n".join(parts)


def _login_candidates(username):
    username = (username or "").strip()
    if "@" in username:
        return [username]
    return [f"{username}@{d}" for d in LOGIN_DOMAINS]


def _connect(username, password, log):
    if not username or not password:
        log("Yandex: missing username/password")
        return None
    for login_user in _login_candidates(username):
        try:
            conn = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
            conn.login(login_user, password)
            log(f"Yandex IMAP login OK as {login_user}")
            return conn
        except Exception as e:
            log(f"Yandex IMAP login failed ({login_user}): {e}")
    return None


def _close(mail):
    try:
        mail.close()
    except Exception:
        pass
    try:
        mail.logout()
    except Exception:
        pass


def _search_once(mail, target_email, since, log):
    suffix = ""
    if "+" in target_email:
        suffix = target_email.split("+", 1)[1].split("@")[0]

    local_part = target_email.split("@")[0]
    if "+" in local_part:
        local_part = local_part.split("+", 1)[0]

    since_crit = ""
    if since is not None:
        try:
            day = time.localtime(since - 2 * 86400)
            since_crit = ' SINCE "%s"' % time.strftime("%d-%b-%Y", day)
        except Exception:
            since_crit = ""

    status, _ = mail.select("INBOX")
    if status != "OK":
        raise imaplib.IMAP4.error("could not open INBOX")

    ids = set()
    primary = local_part or target_email
    status, data = mail.search(None, f'(TO "{primary}"{since_crit})')
    if status == "OK" and data and data[0]:
        ids.update(data[0].split())

    if not ids:
        status, data = mail.search(None, f'(ALL{since_crit})')
        if status == "OK" and data and data[0]:
            ids.update(data[0].split()[-20:])
            log("Yandex: no direct match, scanning recent messages")

    ordered = sorted(ids, key=lambda x: int(x), reverse=True)[:6]
    if not ordered:
        return None

    header_map = {}
    if since is not None:
        seq = b",".join(ordered)
        try:
            _, hdr_parts = mail.fetch(seq, "(BODY.PEEK[HEADER.FIELDS (DATE SUBJECT TO)])")
            for part in hdr_parts:
                if not isinstance(part, tuple):
                    continue
                m = re.match(rb"(\d+)", part[0] or b"")
                if not m:
                    continue
                header_map[m.group(1).decode()] = part[1]
        except Exception as e:
            log(f"Yandex header fetch failed: {e}")

    for eid in [x.decode() for x in ordered]:
        hdr_bytes = header_map.get(eid)
        if hdr_bytes is not None:
            try:
                hmsg = email.message_from_bytes(hdr_bytes)
            except Exception:
                hmsg = None
            if hmsg is not None and since is not None:
                try:
                    d = hmsg.get("Date")
                    dt = parsedate_to_datetime(d) if d else None
                    if dt is None or dt.timestamp() < since - 60:
                        continue
                except Exception:
                    continue

        try:
            status, msg_data = mail.fetch(eid, "(RFC822)")
        except Exception as e:
            log(f"Yandex fetch failed {eid}: {e}")
            continue
        for part in msg_data:
            if not isinstance(part, tuple):
                continue
            try:
                msg = email.message_from_bytes(part[1])
            except Exception:
                continue

            if since is not None:
                msg_date = msg.get("Date")
                try:
                    dt = parsedate_to_datetime(msg_date) if msg_date else None
                    if dt is None or dt.timestamp() < since - 60:
                        continue
                except Exception:
                    continue

            subject = _decode(msg.get("Subject", ""))
            to_hdr = _decode(msg.get("To", "")).lower()
            body = _get_body(msg)
            haystack = f"{subject}\n{body}".lower()

            is_target = (bool(suffix) and suffix.lower() in to_hdr) or (
                target_email.lower() in to_hdr
            )
            is_facebook = any(h in haystack for h in FACEBOOK_HINTS)

            match = CODE_RE.search(subject) or CODE_RE.search(body)
            if match and (is_facebook or is_target):
                code = match.group(1)
                log(f"Yandex code found: {code}")
                return code
    return None


def get_code(username, password, target_email, log=None, since=None):
    log = log or (lambda m: None)
    mail = _connect(username, password, log)
    if mail is None:
        return None
    log(f"Yandex search target: {target_email}")
    try:
        return _search_once(mail, target_email, since, log)
    except Exception as e:
        log(f"Yandex error: {e}")
        return None
    finally:
        _close(mail)


def wait_for_code(username, password, target_email, log=None, since=None,
                  stop_flag=None, attempts=30, interval=4):
    log = log or (lambda m: None)
    mail = _connect(username, password, log)
    if mail is None:
        return None
    log(f"Yandex search target: {target_email}")
    try:
        for attempt in range(attempts):
            if stop_flag and stop_flag():
                break
            if attempt:
                log(f"Waiting for confirmation code... ({attempt}/{attempts})")
            try:
                code = _search_once(mail, target_email, since, log)
            except Exception as e:
                log(f"Yandex connection error: {e}; reconnecting")
                _close(mail)
                mail = _connect(username, password, log)
                if mail is None:
                    break
                continue
            if code:
                return code
            try:
                mail.noop()
            except Exception:
                log("Yandex connection lost; reconnecting")
                _close(mail)
                mail = _connect(username, password, log)
                if mail is None:
                    break
                continue
            time.sleep(interval)
    finally:
        _close(mail)
    return None
