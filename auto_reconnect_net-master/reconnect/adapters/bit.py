"""BIT-Web (Beijing Institute of Technology) Srun portal adapter."""

import base64
import hashlib
import hmac
from html.parser import HTMLParser
import json
import platform
import re
import time
from urllib.parse import urljoin

import requests

from .base import SchoolAdapter
from ..windows_wifi import WindowsWifi


_MASK = 0xFFFFFFFF
_DELTA = 0x9E3779B9
_BASE64_STANDARD = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_BASE64_SRUN = "LVoJPiCN2R8G90yg+hmFHuacZ1OWMnrsSTXkYpUq/3dlbfKwv6xztjI7DeBE45QA"


class _PortalInputParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = {}

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "input":
            return
        attributes = dict(attrs)
        name = attributes.get("id") or attributes.get("name")
        if name in ("ac_id", "user_ip"):
            self.values[name] = attributes.get("value", "")


def _pack_string(value, include_length):
    encoded = value.encode("utf-16-le", errors="surrogatepass")
    units = [
        int.from_bytes(encoded[offset:offset + 2], "little")
        for offset in range(0, len(encoded), 2)
    ]
    words = []
    for offset in range(0, len(units), 4):
        word = 0
        for index, unit in enumerate(units[offset:offset + 4]):
            word |= unit << (index * 8)
        words.append(word & _MASK)
    if include_length:
        words.append(len(units))
    return words


def _xencode(text, key):
    """Port of the xEncode routine used by the BIT-Web Srun portal."""
    if not text:
        return b""

    values = _pack_string(text, include_length=True)
    keys = _pack_string(key, include_length=False)
    keys.extend([0] * (4 - len(keys)))

    last = len(values) - 1
    z = values[last]
    y = values[0]
    rounds = 6 + 52 // (last + 1)
    total = 0

    while rounds > 0:
        total = (total + _DELTA) & _MASK
        e = (total >> 2) & 3
        for position in range(last):
            y = values[position + 1]
            part_a = ((z >> 5) ^ (y << 2)) & _MASK
            part_b = (((y >> 3) ^ (z << 4)) & _MASK) ^ (total ^ y)
            mix = (part_a + part_b) & _MASK
            mix = (mix + (keys[(position & 3) ^ e] ^ z)) & _MASK
            values[position] = (values[position] + mix) & _MASK
            z = values[position]

        y = values[0]
        part_a = ((z >> 5) ^ (y << 2)) & _MASK
        part_b = (((y >> 3) ^ (z << 4)) & _MASK) ^ (total ^ y)
        mix = (part_a + part_b) & _MASK
        mix = (mix + (keys[(last & 3) ^ e] ^ z)) & _MASK
        values[last] = (values[last] + mix) & _MASK
        z = values[last]
        rounds -= 1

    return b"".join(value.to_bytes(4, "little") for value in values)


def _srun_info(username, password, ip, ac_id, token):
    info_data = {
        "username": username,
        "password": password,
        "ip": ip,
        "acid": ac_id,
        "enc_ver": "srun_bx1",
    }
    json_data = json.dumps(info_data, ensure_ascii=False, separators=(",", ":"))
    encrypted = _xencode(json_data, token)
    encoded = base64.b64encode(encrypted).decode("ascii")
    return "{SRBX1}" + encoded.translate(str.maketrans(_BASE64_STANDARD, _BASE64_SRUN))


def _parse_jsonp(response_text):
    text = response_text.strip()
    if not text.startswith("{"):
        wrapper = re.fullmatch(r"[\w$.]+\((.*)\)\s*;?", text, re.S)
        if not wrapper:
            raise ValueError("Invalid JSONP")
        text = wrapper.group(1)
    result = json.loads(text)
    if not isinstance(result, dict):
        raise ValueError("Expected gateway object")
    return result


class _BitPortalError(RuntimeError):
    def __init__(self, stage, reason):
        super().__init__("BIT {}阶段失败（{}）".format(stage, reason))
        self.safe_message = str(self)


def _get_response(session, url, params, timeout, stage):
    attempts = 3 if stage in ("门户页", "challenge") else 1
    for attempt in range(attempts):
        try:
            response = session.get(url, params=params, timeout=timeout)
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            reason = "HTTP {}".format(status) if status else type(exc).__name__
            if status and status < 500:
                break
            if attempt + 1 < attempts:
                time.sleep(2)
    raise _BitPortalError(stage, reason) from None


def _get_jsonp(session, url, params, timeout, stage):
    response = _get_response(session, url, params, timeout, stage)
    try:
        return _parse_jsonp(response.text)
    except (TypeError, ValueError):
        raise _BitPortalError(stage, "响应格式无效") from None


class Adapter(SchoolAdapter):
    """Authenticate through BIT's Srun portal at 10.0.0.55."""

    requires_authentication_verification = True

    def authentication_status(self):
        portal_url = str(self.settings.get("portal_url", "http://10.0.0.55")).rstrip("/")
        with requests.Session() as session:
            session.trust_env = False
            result = _get_jsonp(
                session, portal_url + "/cgi-bin/rad_user_info",
                {"callback": "jsonp", "_": int(time.time() * 1000)},
                float(self.settings.get("timeout", 8)), "在线状态",
            )
        if result.get("error") == "ok" and result.get("user_name"):
            return True
        if result.get("error") in ("not_online", "not_online_error"):
            return False
        return None

    def connect_access_network(self):
        return WindowsWifi(self.settings).connect()

    def authenticate(self, account, password):
        portal_url = str(self.settings.get("portal_url", "http://10.0.0.55")).rstrip("/")
        portal_path = self.settings.get("portal_path", "/srun_portal_pc")
        configured_ac_id = str(self.settings.get("ac_id", "43"))
        theme = self.settings.get("theme", "bit")
        username = account.strip() + str(self.settings.get("username_suffix", ""))
        timeout = float(self.settings.get("timeout", 8))

        session = requests.Session()
        # The gateway is on the local network and should not be routed through
        # an HTTP proxy inherited from the shell or desktop environment.
        session.trust_env = False
        session.headers.update(
            {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
        )

        portal_page = _get_response(
            session,
            urljoin(portal_url + "/", portal_path.lstrip("/")),
            {"ac_id": configured_ac_id, "theme": theme},
            timeout,
            "门户页",
        )
        page = _PortalInputParser()
        page.feed(portal_page.text)
        ac_id = page.values.get("ac_id") or configured_ac_id
        user_ip = page.values.get("user_ip", "")

        challenge_data = _get_jsonp(
            session,
            urljoin(portal_url + "/", "cgi-bin/get_challenge"),
            {"callback": "jsonp", "username": username, "ip": user_ip},
            timeout,
            "challenge",
        )
        if challenge_data.get("error") != "ok":
            return False

        token = challenge_data.get("challenge")
        client_ip = user_ip or challenge_data.get("client_ip", "")
        if not token or not client_ip:
            return False

        password_md5 = hmac.new(
            token.encode("utf-8"), password.encode("utf-8"), hashlib.md5
        ).hexdigest()
        info = _srun_info(username, password, client_ip, ac_id, token)
        n = 200
        auth_type = 1
        checksum_source = (
            token + username + token + password_md5 + token + ac_id + token
            + client_ip + token + str(n) + token + str(auth_type) + token + info
        )
        checksum = hashlib.sha1(checksum_source.encode("utf-8")).hexdigest()

        result = _get_jsonp(
            session,
            urljoin(portal_url + "/", "cgi-bin/srun_portal"),
            {
                "callback": "jsonp",
                "action": "login",
                "username": username,
                "password": "{MD5}" + password_md5,
                "ac_id": ac_id,
                "ip": client_ip,
                "chksum": checksum,
                "info": info,
                "n": n,
                "type": auth_type,
                "os": platform.system(),
                "name": platform.system(),
                "double_stack": 0,
            },
            timeout,
            "认证请求",
        )
        if result.get("error") == "ok":
            return True
        code = str(result.get("ecode", ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", code):
            code = "未知错误"
        raise _BitPortalError("认证", "网关拒绝，错误码 {}；检查账号、密码、余额或账号状态".format(code))
