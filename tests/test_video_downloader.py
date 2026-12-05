from __future__ import annotations

from http.cookiejar import Cookie, CookieJar

from src.adapters.vk.video_downloader import _mirror_vk_ru_cookies


def _make_cookie(name: str, value: str, domain: str) -> Cookie:
    return Cookie(
        version=0,
        name=name,
        value=value,
        port=None,
        port_specified=False,
        domain=domain,
        domain_specified=True,
        domain_initial_dot=domain.startswith("."),
        path="/",
        path_specified=True,
        secure=True,
        expires=None,
        discard=True,
        comment=None,
        comment_url=None,
        rest={},
    )


def test_mirror_vk_ru_cookies_clones_to_vk_com() -> None:
    jar = CookieJar()
    jar.set_cookie(_make_cookie("remixsid", "secret_token", ".vk.ru"))
    jar.set_cookie(_make_cookie("other", "val", ".example.com"))

    _mirror_vk_ru_cookies(jar)

    vk_com_cookies = {
        c.name: c.value for c in jar if c.domain == ".vk.com"
    }
    assert vk_com_cookies == {"remixsid": "secret_token"}
