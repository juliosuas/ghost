"""Offline collector tests. HTTP, DNS, and subprocess are fakes."""

from __future__ import annotations

import hashlib
import io
from dataclasses import replace

from PIL import Image

from ghost1.collectors import (
    COLLECTOR_NAMES,
    EXPERIMENTAL_COLLECTORS,
    build_registry,
    experimental_collectors,
    list_collectors,
)
from ghost1.collectors.darkweb import DarkwebCollector
from ghost1.collectors.domain import COMMON_SUBDOMAIN_LABELS, DomainCollector
from ghost1.collectors.email import EmailCollector
from ghost1.collectors.geolocation import GeolocationCollector
from ghost1.collectors.image import ImageCollector
from ghost1.collectors.phone import PhoneCollector
from ghost1.collectors.protocol import HttpResponse
from ghost1.collectors.social import SocialCollector
from ghost1.collectors.username import USERNAME_PLATFORMS, UsernameCollector
from ghost1.config import parse_config
from tests.ghost1.collector_fakes import (
    FakeDns,
    FakeFilesystem,
    FakeHttp,
    FakeSubprocess,
    FakeTls,
    FakeWhois,
    bytes_response,
    json_response,
    make_ports,
    text_response,
)

SPEC_PLATFORM_NAMES = (
    "GitHub",
    "Twitter",
    "Instagram",
    "Reddit",
    "TikTok",
    "YouTube",
    "LinkedIn",
    "Pinterest",
    "Tumblr",
    "Medium",
    "DeviantArt",
    "Flickr",
    "Vimeo",
    "SoundCloud",
    "Spotify",
    "Steam",
    "Twitch",
    "Patreon",
    "GitLab",
    "Bitbucket",
    "HackerNews",
    "Keybase",
    "About.me",
    "Gravatar",
    "Behance",
    "Dribbble",
    "500px",
    "Fiverr",
    "ProductHunt",
    "HackerRank",
    "LeetCode",
    "Codepen",
    "Replit",
    "NPM",
    "PyPI",
    "Docker Hub",
    "Mastodon (social)",
    "Telegram",
    "Cash App",
    "Venmo",
    "Snapchat",
    "OnlyFans",
    "Fansly",
    "Linktree",
    "Substack",
    "Threads",
    "Bluesky",
    "Letterboxd",
    "Goodreads",
    "MyAnimeList",
    "Chess.com",
    "Lichess",
    "Roblox (web)",
    "NameMC",
    "Kaggle",
    "Hugging Face",
    "Hashnode",
    "Dev.to",
    "StackOverflow",
    "BuyMeACoffee",
    "Ko-fi",
    "Gumroad",
    "Notion",
    "Trello",
    "Clubhouse",
    "Imgur",
    "Giphy",
    "Wattpad",
    "AO3",
    "Disqus",
)


def _config(**overrides: str):
    environ = {
        "GHOST_SECRET_KEY": "test-secret-key-value",
        "GHOST_API_TOKEN": "test-token",
    }
    environ.update(overrides)
    return parse_config(environ)


def _tiny_jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), color=(12, 34, 56)).save(buffer, format="JPEG")
    return buffer.getvalue()


def test_registry_lists_eight_names_and_marks_experimental():
    assert list_collectors() == (
        "username",
        "email",
        "phone",
        "domain",
        "image",
        "geolocation",
        "social",
        "darkweb",
    )
    assert COLLECTOR_NAMES == list_collectors()
    assert experimental_collectors() == frozenset({"social", "darkweb"})
    assert EXPERIMENTAL_COLLECTORS == experimental_collectors()
    registry = build_registry(_config(), make_ports())
    assert tuple(registry) == COLLECTOR_NAMES
    assert registry["social"].experimental is True
    assert registry["darkweb"].experimental is True
    for name in COLLECTOR_NAMES:
        if name not in EXPERIMENTAL_COLLECTORS:
            assert registry[name].experimental is False
        assert callable(registry[name].collect)


def test_username_platform_table_matches_spec():
    names = tuple(row[0] for row in USERNAME_PLATFORMS)
    assert names == SPEC_PLATFORM_NAMES
    assert len(USERNAME_PLATFORMS) == 70
    for name, template, status, redirects in USERNAME_PLATFORMS:
        assert "{}" in template
        assert status == 200
        assert isinstance(redirects, bool)
        assert name


async def test_username_collects_mocked_profiles_and_skips_missing_sherlock():
    http = FakeHttp(default=HttpResponse(status=404))
    http.add("https://github.com/demo_user", HttpResponse(status=200))
    http.add("https://gitlab.com/demo_user", HttpResponse(status=200))
    subprocess = FakeSubprocess(missing=True)
    collector = UsernameCollector(_config(), make_ports(http=http, subprocess=subprocess))

    result = await collector.collect("  demo_user  ", "username")

    assert result["username"] == "demo_user"
    assert result["platforms_checked"] == 70
    assert result["found_count"] == 2
    assert result["not_found_count"] == 68
    assert result["errors"] == []
    assert result["sherlock"] == {"available": False, "note": "sherlock not installed"}
    platforms = {item["platform"] for item in result["profiles"]}
    assert platforms == {"GitHub", "GitLab"}
    for profile in result["profiles"]:
        assert set(profile) == {"platform", "url", "status"}
        assert isinstance(profile["status"], int)
    assert len(http.urls("GET")) == 70
    assert subprocess.calls[0][0][:2] == ("sherlock", "demo_user")
    assert subprocess.calls[0][0][2:] == ("--print-found", "--timeout", "15")
    assert subprocess.calls[0][1] == 120


async def test_username_uses_email_suffix_and_records_sherlock_hits():
    http = FakeHttp(default=HttpResponse(status=404))
    subprocess = FakeSubprocess(
        missing=False,
        stdout=b"[+] GitHub: https://github.com/demo_user\nhttps://example.com/demo_user\n",
    )
    collector = UsernameCollector(_config(), make_ports(http=http, subprocess=subprocess))

    result = await collector.collect("demo_user@example.com", "email")
    assert result["username"] == "example.com"
    result = await collector.collect("demo_user", "username")
    assert result["sherlock"]["available"] is True
    assert result["sherlock"]["results"] == [
        "[+] GitHub: https://github.com/demo_user",
        "https://example.com/demo_user",
    ]


async def test_username_platform_errors_are_isolated():
    http = FakeHttp(default=HttpResponse(status=404))
    http.errors["https://github.com/demo_user"] = TimeoutError("slow")
    collector = UsernameCollector(_config(), make_ports(http=http))
    result = await collector.collect("demo_user", "username")
    assert {"platform": "GitHub", "error": "timeout"} in result["errors"]
    assert result["found_count"] == 0


async def test_email_without_optional_keys_skips_hibp_and_hunter():
    http = FakeHttp()
    http.add_prefix("https://api.twitter.com/i/users/email_available.json", json_response({"taken": True}))
    http.add_prefix("https://spclient.wg.spotify.com/signup/public/v1/account", json_response({"status": 1}))
    digest = hashlib.md5(b"demo_user@example.com").hexdigest()
    http.add(f"https://en.gravatar.com/{digest}.json", HttpResponse(status=404))
    dns = FakeDns(mx={"example.com": [(10, "mail.example.com")]})
    whois = FakeWhois(error=RuntimeError("No module named 'whois'"))
    collector = EmailCollector(_config(), make_ports(http=http, dns=dns, whois=whois))

    result = await collector.collect("Demo_User@Example.COM", "email")

    assert result["email"] == "demo_user@example.com"
    assert set(result) == {"email", "validation", "breaches", "accounts", "domain", "gravatar"}
    assert result["validation"]["valid_format"] is True
    assert result["validation"]["domain"] == "example.com"
    assert result["validation"]["has_mx"] is True
    assert result["validation"]["mx_records"] == [{"priority": 10, "host": "mail.example.com"}]
    assert result["validation"]["provider"] == "Custom/Corporate"
    assert result["validation"]["disposable"] is False
    assert result["breaches"] == {"total": 0, "breaches": [], "api_available": False}
    assert result["accounts"]["count"] == 2
    assert result["domain"]["domain"] == "example.com"
    assert "whois_error" in result["domain"]
    assert result["gravatar"]["exists"] is False
    joined = " ".join(http.urls())
    assert "haveibeenpwned.com" not in joined
    assert "api.hunter.io" not in joined


async def test_email_optional_keys_enable_hibp_hunter_and_gravatar():
    http = FakeHttp()
    http.add(
        "https://haveibeenpwned.com/api/v3/breachedaccount/demo_user@example.com",
        json_response(
            [
                {
                    "Name": "ExampleBreach",
                    "BreachDate": "2020-01-02",
                    "DataClasses": ["Email addresses"],
                    "IsVerified": True,
                    "Description": "synthetic",
                }
            ]
        ),
    )
    http.add_prefix("https://api.hunter.io/v2/domain-search", json_response({"data": {"emails": []}}))
    digest = hashlib.md5(b"demo_user@example.com").hexdigest()
    http.add(
        f"https://en.gravatar.com/{digest}.json",
        json_response(
            {
                "entry": [
                    {
                        "displayName": "Demo User",
                        "profileUrl": "https://gravatar.com/demo_user",
                        "aboutMe": "synthetic",
                        "currentLocation": "Example City",
                        "accounts": [{"shortname": "twitter", "url": "https://example.com/demo_user"}],
                    }
                ]
            }
        ),
    )
    config = _config(HIBP_API_KEY="hibp-test", HUNTER_API_KEY="hunter-test")
    collector = EmailCollector(config, make_ports(http=http, dns=FakeDns(mx={"example.com": []})))

    result = await collector.collect("demo_user@example.com", "email")

    assert result["breaches"]["api_available"] is True
    assert result["breaches"]["total"] == 1
    assert result["breaches"]["breaches"][0]["name"] == "ExampleBreach"
    hunter = [item for item in result["accounts"]["accounts"] if item["service"] == "Hunter.io"]
    assert hunter and hunter[0]["related_emails"] == []
    assert result["gravatar"]["exists"] is True
    assert result["gravatar"]["display_name"] == "Demo User"


async def test_phone_parses_synthetic_number_and_mocks_public_probes():
    http = FakeHttp()
    http.add_prefix(
        "http://apilayer.net/api/validate",
        json_response({"valid": True, "line_type": "mobile", "carrier": "Example", "location": "US"}),
    )
    http.add("https://t.me/+5555550100", HttpResponse(status=200))
    http.add("https://wa.me/5555550100", HttpResponse(status=404))
    collector = PhoneCollector(_config(), make_ports(http=http))

    result = await collector.collect("555-555-0100", "phone")

    assert result["input"] == "555-555-0100"
    assert result["formatted"]["e164"] == "+15555550100"
    assert result["country_code"] == 1
    assert "spam_check" in result
    assert "social_media" in result
    assert result["spam_check"]["reports"][0]["source"] == "numverify"
    assert result["social_media"]["linked_accounts"] == [
        {"service": "Telegram", "url": "https://t.me/+5555550100", "status": "possibly_linked"}
    ]
    assert any(call[0] == "HEAD" and call[1] == "https://t.me/+5555550100" for call in http.calls)
    assert any(call[0] == "HEAD" and call[1] == "https://wa.me/5555550100" for call in http.calls)


async def test_phone_invalid_input_keeps_error_shape():
    collector = PhoneCollector(_config(), make_ports())
    result = await collector.collect("not-a-phone", "phone")
    assert "error" in result
    assert result["input"] == "not-a-phone"
    assert "spam_check" in result
    assert "social_media" in result


async def test_domain_uses_mocked_dns_http_whois_and_tls():
    http = FakeHttp()
    http.add(
        "https://crt.sh/?q=%.example.com&output=json",
        json_response([{"name_value": "www.example.com\n*.example.com"}, {"name_value": "cdn.example.com"}]),
    )
    http.add(
        "https://example.com",
        text_response(
            "<html>wp-content google-analytics.com</html>",
            headers={"Server": "nginx", "X-Powered-By": "PHP"},
        ),
    )
    http.add(
        "https://archive.org/wayback/available?url=example.com",
        json_response(
            {
                "archived_snapshots": {
                    "closest": {
                        "url": "https://web.archive.org/web/20200101000000/https://example.com",
                        "timestamp": "20200101000000",
                    }
                }
            }
        ),
    )
    http.add(
        "https://web.archive.org/cdx/search/cdx?url=example.com&output=json&limit=1&fl=timestamp",
        json_response([["timestamp"], ["19990101000000"]]),
    )
    dns = FakeDns(
        records={
            ("example.com", "A"): ["203.0.113.10"],
            ("example.com", "MX"): ["10 mail.example.com."],
            ("www.example.com", "A"): ["203.0.113.10"],
        }
    )
    whois = FakeWhois(
        records={
            "example.com": {
                "registrar": "Example Registrar",
                "creation_date": "1995-08-14",
                "expiration_date": "2027-08-13",
                "updated_date": "2026-08-14",
                "name_servers": ["a.iana-servers.net"],
                "org": "Example Org",
                "name": None,
                "country": "US",
                "state": "CA",
                "emails": ["dns@example.com"],
                "dnssec": "unsigned",
            }
        }
    )
    tls = FakeTls(
        certs={
            "example.com": {
                "subject": ((("commonName", "example.com"),),),
                "issuer": ((("commonName", "Example CA"),),),
                "version": 3,
                "serialNumber": "01",
                "notBefore": "Jan  1 00:00:00 2026 GMT",
                "notAfter": "Jan  1 00:00:00 2027 GMT",
                "subjectAltName": (("DNS", "example.com"), ("DNS", "www.example.com")),
                "OCSP": [],
            }
        }
    )
    collector = DomainCollector(_config(), make_ports(http=http, dns=dns, whois=whois, tls=tls))

    result = await collector.collect("https://Example.COM/path", "domain")

    assert result["domain"] == "example.com"
    assert set(result) == {"domain", "whois", "dns", "subdomains", "tech_stack", "ssl", "wayback"}
    assert result["whois"]["registrar"] == "Example Registrar"
    assert result["dns"]["A"] == ["203.0.113.10"]
    assert "AAAA" not in result["dns"]
    assert "www.example.com" in result["subdomains"]["subdomains"]
    assert "cdn.example.com" in result["subdomains"]["subdomains"]
    assert "*.example.com" not in result["subdomains"]["subdomains"]
    assert result["tech_stack"]["server"] == "nginx"
    assert result["tech_stack"]["cms"] == "WordPress"
    assert "Google Analytics" in result["tech_stack"]["analytics"]
    assert result["ssl"]["subject"]["commonName"] == "example.com"
    assert result["wayback"]["available"] is True
    assert result["wayback"]["first_capture"] == "19990101000000"
    assert ("www.example.com", "A") in dns.lookups
    assert "www" in COMMON_SUBDOMAIN_LABELS
    assert "mobile" in COMMON_SUBDOMAIN_LABELS


async def test_geolocation_resolves_example_com_and_gates_optional_keys():
    ip = "203.0.113.10"
    http = FakeHttp()
    http.add_prefix(
        f"http://ip-api.com/json/{ip}",
        json_response(
            {
                "status": "success",
                "query": ip,
                "continent": "North America",
                "country": "United States",
                "countryCode": "US",
                "regionName": "California",
                "city": "Example City",
                "zip": "94000",
                "lat": 37.0,
                "lon": -122.0,
                "timezone": "America/Los_Angeles",
                "isp": "Example ISP",
                "org": "Example Org",
                "as": "AS64496",
                "asname": "EXAMPLE",
                "mobile": False,
                "proxy": False,
                "hosting": True,
            }
        ),
    )
    dns = FakeDns(ipv4={"example.com": ip})
    collector = GeolocationCollector(_config(), make_ports(http=http, dns=dns))

    result = await collector.collect("https://example.com/app", "domain")

    assert result["target"] == "https://example.com/app"
    assert result["resolved_ip"] == ip
    assert result["geolocation"]["ip_api"]["city"] == "Example City"
    assert result["geolocation"]["consolidated"]["ip"] == ip
    assert "ipinfo" not in result["geolocation"]
    assert result["shodan"] == {"available": False, "note": "Shodan API key not configured"}
    joined = " ".join(http.urls())
    assert "ipinfo.io" not in joined
    assert "api.shodan.io" not in joined


async def test_geolocation_optional_keys_and_unresolved_host():
    ip = "203.0.113.10"
    http = FakeHttp()
    http.add(
        f"https://ipinfo.io/{ip}?token=ipinfo-test",
        json_response(
            {
                "ip": ip,
                "city": "Example City",
                "region": "California",
                "country": "US",
                "loc": "37.0,-122.0",
                "org": "AS64496 Example",
                "postal": "94000",
                "timezone": "America/Los_Angeles",
                "hostname": "example.com",
            }
        ),
    )
    http.add_prefix(f"http://ip-api.com/json/{ip}", json_response({"status": "fail"}))
    http.add(
        f"https://api.shodan.io/shodan/host/{ip}?key=shodan-test",
        json_response(
            {
                "ip_str": ip,
                "os": None,
                "ports": [443],
                "hostnames": ["example.com"],
                "org": "Example Org",
                "isp": "Example ISP",
                "vulns": [],
                "last_update": "2026-01-01T00:00:00.000000",
                "data": [{"port": 443, "transport": "tcp", "product": "nginx", "version": "1.0", "data": "banner"}],
            }
        ),
    )
    config = _config(IPINFO_TOKEN="ipinfo-test", SHODAN_API_KEY="shodan-test")
    collector = GeolocationCollector(config, make_ports(http=http, dns=FakeDns(ipv4={"example.com": ip})))
    result = await collector.collect("example.com", "domain")
    assert result["geolocation"]["ipinfo"]["city"] == "Example City"
    assert result["geolocation"]["consolidated"]["latitude"] == "37.0"
    assert result["shodan"]["available"] is True
    assert result["shodan"]["services"][0]["port"] == 443

    missing = await GeolocationCollector(_config(), make_ports(dns=FakeDns())).collect("missing.example.com", "domain")
    assert missing["resolved_ip"] is None
    assert missing["geolocation"] == {"error": "No IP"}
    assert missing["shodan"] == {"error": "No IP"}


async def test_image_local_file_hashes_and_missing_optional_sources(tmp_path):
    jpeg = _tiny_jpeg()
    path = tmp_path / "demo.jpg"
    path.write_bytes(jpeg)
    collector = ImageCollector(_config(), make_ports(filesystem=FakeFilesystem(files={str(path): jpeg})))

    result = await collector.collect(str(path), "image")

    assert result["source"] == str(path)
    assert set(result) == {"source", "exif", "reverse_search", "faces", "geolocation", "hashes"}
    assert result["hashes"]["md5"] == hashlib.md5(jpeg).hexdigest()
    assert result["hashes"]["sha256"] == hashlib.sha256(jpeg).hexdigest()
    assert result["reverse_search"]["engines"] == []
    assert "manual_search_urls" not in result["reverse_search"]
    assert result["faces"]["face_count"] is None
    assert result["geolocation"]["found"] is False


async def test_image_url_adds_reverse_search_links_and_google_when_keyed():
    jpeg = _tiny_jpeg()
    url = "https://example.com/demo.jpg"
    http = FakeHttp()
    http.add(url, bytes_response(jpeg))
    http.add_prefix(
        "https://www.googleapis.com/customsearch/v1",
        json_response({"items": [{"title": "Demo", "link": "https://example.com/match"}]}),
    )
    config = _config(GOOGLE_API_KEY="google-test", GOOGLE_CX="cx-test")
    collector = ImageCollector(config, make_ports(http=http))

    result = await collector.collect(url, "image")

    assert result["source"] == url
    assert result["reverse_search"]["manual_search_urls"]["google"].startswith("https://lens.google.com/")
    assert result["reverse_search"]["engines"][0]["engine"] == "Google"
    assert result["reverse_search"]["engines"][0]["matches"][0]["url"] == "https://example.com/match"


async def test_image_unloadable_target_returns_error():
    collector = ImageCollector(_config(), make_ports())
    result = await collector.collect("/no/such/demo.jpg", "image")
    assert result == {"error": "Could not load image from /no/such/demo.jpg"}


async def test_social_experimental_probes_are_mocked():
    http = FakeHttp(default=HttpResponse(status=404))
    http.add("https://www.instagram.com/demo_user/", HttpResponse(status=200))
    http.add("https://x.com/demo_user", HttpResponse(status=200))
    http.add(
        "https://www.reddit.com/user/demo_user/about.json",
        json_response(
            {
                "data": {
                    "name": "demo_user",
                    "subreddit": {"title": "Demo", "public_description": "synthetic"},
                    "link_karma": 1,
                    "comment_karma": 2,
                    "created_utc": 1,
                    "verified": False,
                    "is_gold": False,
                }
            }
        ),
    )
    http.add(
        "https://api.github.com/users/demo_user",
        json_response(
            {
                "html_url": "https://github.com/demo_user",
                "login": "demo_user",
                "name": "Demo User",
                "bio": "synthetic",
                "location": None,
                "company": None,
                "blog": "",
                "followers": 0,
                "following": 0,
                "public_repos": 0,
                "created_at": "2020-01-01T00:00:00Z",
            }
        ),
    )
    collector = SocialCollector(_config(), make_ports(http=http))
    result = await collector.collect("demo_user", "username")

    assert result["username"] == "demo_user"
    assert set(result) == {"username", "platforms", "profiles", "total_found"}
    assert set(result["platforms"]) == {"instagram", "twitter", "reddit", "tiktok", "github", "linkedin"}
    assert result["platforms"]["instagram"]["found"] is True
    assert result["platforms"]["github"]["found"] is True
    assert result["platforms"]["tiktok"]["found"] is False
    assert result["total_found"] == len(result["profiles"])
    assert result["total_found"] >= 3
    joined = " ".join(http.urls())
    assert "api.twitter.com" not in joined


async def test_social_twitter_bearer_uses_api_when_keyed():
    http = FakeHttp(default=HttpResponse(status=404))
    http.add_prefix(
        "https://api.twitter.com/2/users/by/username/demo_user",
        json_response(
            {
                "data": {
                    "username": "demo_user",
                    "name": "Demo User",
                    "description": "synthetic",
                    "location": "Example City",
                    "public_metrics": {"followers_count": 1, "following_count": 2, "tweet_count": 3},
                    "verified": False,
                    "created_at": "2020-01-01T00:00:00.000Z",
                    "profile_image_url": "https://example.com/avatar.png",
                }
            }
        ),
    )
    collector = SocialCollector(_config(TWITTER_BEARER_TOKEN="twitter-test"), make_ports(http=http))
    result = await collector.collect("demo_user", "username")
    assert result["platforms"]["twitter"]["found"] is True
    assert result["platforms"]["twitter"]["followers"] == 1
    assert any(url.startswith("https://api.twitter.com/2/users/by/username/demo_user") for url in http.urls())


async def test_darkweb_without_keys_uses_ahmia_and_dehashed_stub():
    http = FakeHttp()
    http.add(
        "https://ahmia.fi/search/?q=demo_user",
        text_response(
            """
            <html><body>
              <li class="result"><h4>Demo hit</h4><a href="http://examplehiddenservice.onion/demo">link</a><p>synthetic</p></li>
            </body></html>
            """
        ),
    )
    collector = DarkwebCollector(_config(), make_ports(http=http))
    result = await collector.collect("demo_user", "username")

    assert result["target"] == "demo_user"
    assert result["input_type"] == "username"
    assert set(result) == {"target", "input_type", "ahmia", "breaches", "pastes", "dehashed"}
    assert result["ahmia"]["count"] == 1
    assert result["ahmia"]["results"][0]["title"] == "Demo hit"
    assert result["breaches"]["api_available"] is False
    assert result["breaches"]["breaches"] == []
    assert result["pastes"] == {"pastes": [], "count": 0}
    assert result["dehashed"]["available"] is False
    joined = " ".join(http.urls())
    assert "haveibeenpwned.com" not in joined
    assert "googleapis.com" not in joined


async def test_darkweb_optional_keys_query_hibp_and_google_cse():
    http = FakeHttp()
    http.add("https://ahmia.fi/search/?q=demo_user@example.com", text_response("<html></html>"))
    http.add(
        "https://haveibeenpwned.com/api/v3/breachedaccount/demo_user@example.com",
        json_response(
            [
                {
                    "Name": "ExampleBreach",
                    "Title": "Example",
                    "BreachDate": "2020-01-02",
                    "PwnCount": 10,
                    "DataClasses": ["Email addresses"],
                    "IsVerified": True,
                }
            ]
        ),
    )
    http.add(
        "https://haveibeenpwned.com/api/v3/pasteaccount/demo_user@example.com",
        json_response([{"Source": "Pastebin", "Title": "demo", "Date": "2020-01-03", "EmailCount": 1}]),
    )
    http.add_prefix(
        "https://www.googleapis.com/customsearch/v1",
        json_response({"items": [{"title": "paste", "link": "https://example.com/paste", "snippet": "demo_user"}]}),
    )
    config = _config(HIBP_API_KEY="hibp-test", GOOGLE_API_KEY="google-test", GOOGLE_CX="cx-test")
    collector = DarkwebCollector(config, make_ports(http=http))
    result = await collector.collect("demo_user@example.com", "email")

    assert result["breaches"]["total_breaches"] == 1
    assert result["breaches"]["pastes_from_hibp"][0]["source"] == "Pastebin"
    assert result["pastes"]["count"] == 3
    assert result["dehashed"]["available"] is False


def test_config_optional_keys_are_empty_by_default():
    config = _config()
    assert config.has_api_key("hibp_api_key") is False
    assert config.has_api_key("hunter_api_key") is False
    assert config.has_api_key("shodan_api_key") is False
    assert config.has_api_key("ipinfo_token") is False
    assert config.has_api_key("google_api_key") is False
    assert config.has_api_key("twitter_bearer_token") is False
    keyed = replace(config, hibp_api_key="x")
    assert keyed.has_api_key("hibp_api_key") is True
