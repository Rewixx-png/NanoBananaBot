"""Authenticated social-profile & SSRF-pinned cookie fetch tools for the agent."""

import asyncio
import ipaddress
import json
import os
import re
import socket
from typing import Optional, Tuple
from urllib.parse import urlparse

from config import get_cookie_path
from services.security_utils import is_safe_url

_DEFAULT_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"


async def run_exec(cmd: list[str], timeout: float) -> Tuple[int, str, str]:
    """Run external binary asynchronously with a hard timeout and clean process reaping."""
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return (
            proc.returncode if proc.returncode is not None else -1,
            stdout_b.decode(errors="replace"),
            stderr_b.decode(errors="replace"),
        )
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        await proc.wait()
        raise


def resolve_safe_host(url: str) -> Optional[Tuple[str, int, str]]:
    """Validate URL via central SSRF policy and return (host, port, ip) for pinning."""
    if not is_safe_url(url):
        return None
    parsed = urlparse(url)
    host = parsed.hostname
    if not host:
        return None
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return None
    for *_, sockaddr in infos:
        ip_str = sockaddr[0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return (host, port, str(ip))
    return None


async def tool_fetch_tiktok_profile(username_raw: str) -> str:
    username = (username_raw or "").lstrip("@").strip()
    if not username or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", username):
        return "Укажи корректный TikTok username."
    cookie_path = get_cookie_path("tiktok.com")
    cookie_args = ["--cookies", cookie_path] if cookie_path and os.path.exists(cookie_path) else []
    try:
        rc, stdout, stderr = await run_exec(
            [
                "yt-dlp", *cookie_args, "--dump-json", "--flat-playlist",
                "--playlist-end", "1", f"https://www.tiktok.com/@{username}",
            ],
            timeout=180,
        )
        if rc == 0 and stdout.strip():
            first = json.loads(stdout.strip().splitlines()[0])
            channel = first.get("channel") or first.get("uploader", username)
            count = first.get("channel_follower_count") or "?"
            return (
                f"TikTok @{username}:\n"
                f"Имя: {channel}\n"
                f"Подписчиков: {count}\n"
                f"Видео: {first.get('playlist_count', '?')}\n"
                f"Bio: {first.get('description', '—')}"
            )
        curl_cmd = ["curl", "-s"]
        if cookie_path and os.path.exists(cookie_path):
            curl_cmd += ["-b", cookie_path]
        curl_cmd += [
            "--user-agent", _DEFAULT_USER_AGENT,
            f"https://www.tiktok.com/api/user/detail/?uniqueId={username}&aid=1988",
        ]
        c_rc, c_out, _ = await run_exec(curl_cmd, timeout=15)
        if c_rc == 0 and c_out.strip():
            data = json.loads(c_out)
            user = data.get("userInfo", {}).get("user", {})
            stats = data.get("userInfo", {}).get("stats", {})
            return (
                f"TikTok @{username} (через API):\n"
                f"Имя: {user.get('nickname', '?')}\n"
                f"Подписчиков: {stats.get('followerCount', '?')}\n"
                f"Лайки: {stats.get('heartCount', '?')}\n"
                f"Видео: {stats.get('videoCount', '?')}\n"
                f"Bio: {user.get('signature', '—')}"
            )
        return f"Не смог получить данные профиля @{username}: {stderr[:200]}"
    except asyncio.TimeoutError:
        return f"Таймаут при получении профиля @{username}."
    except Exception as e:
        return f"Ошибка fetch_tiktok_profile: {e}"


async def tool_fetch_with_cookies(url: str, output_format: str = "") -> str:
    if not url:
        return "Укажи URL."
    resolved = resolve_safe_host(url)
    if not resolved:
        return "Запрос к этому адресу запрещён (SSRF защита)."
    cookie_file = get_cookie_path(url)
    host, port, safe_ip = resolved
    cmd = [
        "curl", "-s", "--max-time", "15", "--max-redirs", "0",
        "--resolve", f"{host}:{port}:{safe_ip}",
        "--user-agent", _DEFAULT_USER_AGENT,
    ]
    if cookie_file and os.path.exists(cookie_file):
        cmd += ["-b", cookie_file]
    cmd.append(url)
    try:
        _, stdout, _ = await run_exec(cmd, timeout=20)
        out = stdout[:6000]
        if output_format == "json":
            try:
                json.loads(out)
            except Exception:
                pass
        return out or "Пустой ответ."
    except asyncio.TimeoutError:
        return "fetch_with_cookies error: timeout"
    except Exception as e:
        return f"fetch_with_cookies error: {e}"
