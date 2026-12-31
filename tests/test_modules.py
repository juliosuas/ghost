"""Tests for Ghost collectors, config, correlation, and heuristic analysis."""

from ghost.analyze import correlate, heuristic_analysis, heuristic_summary
from ghost.collectors.username import USERNAME_PLATFORMS, UsernameCollector, normalize_username
from ghost.config import parse_config
from ghost.domain import detect_input_type
from tests.ghost1.collector_fakes import FakeHttp, FakeSubprocess, make_ports, text_response


class TestUsernameCollector:
    """Tests for the username enumeration collector."""

    def _config(self):
        return parse_config({})

    def test_platforms_list_not_empty(self):
        """Ensure we have a meaningful number of platforms to check."""
        assert len(USERNAME_PLATFORMS) >= 50
        # Each platform should define redirect behaviour explicitly.
        for platform in USERNAME_PLATFORMS:
            assert len(platform) == 4
            name, url_template, status, allow_redirects = platform
            assert isinstance(name, str)
            assert "{}" in url_template
            assert isinstance(status, int)
            assert isinstance(allow_redirects, bool)

    def test_platform_names_unique(self):
        """Platform names should be unique."""
        names = [platform[0] for platform in USERNAME_PLATFORMS]
        assert len(names) == len(set(names)), f"Duplicate platforms: {[n for n in names if names.count(n) > 1]}"

    def test_platform_urls_contain_placeholder(self):
        """All URL templates must contain {} for username substitution."""
        for name, url, _, _ in USERNAME_PLATFORMS:
            assert "{}" in url, f"Platform {name} URL missing placeholder: {url}"

    def test_collector_init(self):
        """Collector initializes correctly with config."""
        cfg = self._config()
        collector = UsernameCollector(cfg, make_ports())
        assert collector.config is cfg

    async def test_collect_returns_expected_structure(self):
        """The collect method should return a dict with expected keys."""
        http = FakeHttp(default=text_response("", status=404))
        collector = UsernameCollector(self._config(), make_ports(http=http, subprocess=FakeSubprocess(missing=True)))
        result = await collector.collect("testuser123xyz")

        assert "username" in result
        assert result["username"] == "testuser123xyz"
        assert "platforms_checked" in result
        assert "profiles" in result
        assert "found_count" in result
        assert isinstance(result["profiles"], list)

    def test_username_normalization(self):
        """Username with @ prefix should be normalized."""
        assert normalize_username("@SomeUser") == "SomeUser"

    async def test_sherlock_not_installed(self):
        """Sherlock fallback when not installed."""
        collector = UsernameCollector(self._config(), make_ports(subprocess=FakeSubprocess(missing=True)))
        result = await collector._run_sherlock("testuser")
        assert result["available"] is False


class TestInputTypeDetection:
    """Test input type auto-detection."""

    def test_various_inputs(self):
        assert detect_input_type("user@example.com") == "email"
        assert detect_input_type("+1-555-123-4567") == "phone"
        assert detect_input_type("example.com") == "domain"
        assert detect_input_type("sub.example.co.uk") == "domain"
        assert detect_input_type("John Doe") == "name"
        assert detect_input_type("johndoe") == "username"
        assert detect_input_type("j0hn_d03") == "username"


class TestConfigModule:
    """Tests for configuration."""

    def test_default_config(self):
        cfg = parse_config({})
        assert cfg.openai_model == "gpt-4o"
        assert cfg.port == 5000
        assert cfg.host == "127.0.0.1"
        assert cfg.secret_key == ""
        assert cfg.api_token == ""
        assert cfg.request_timeout == 30
        assert cfg.max_concurrent_requests == 20
        assert "username" in cfg.enabled_modules
        assert "email" in cfg.enabled_modules
        assert "social" not in cfg.enabled_modules
        assert "darkweb" not in cfg.enabled_modules

    def test_has_api_key_empty(self):
        cfg = parse_config({"OPENAI_API_KEY": ""})
        assert cfg.has_api_key("openai_api_key") is False

    def test_has_api_key_set(self):
        cfg = parse_config({"OPENAI_API_KEY": "sk-test123"})
        assert cfg.has_api_key("openai_api_key") is True

    def test_has_api_key_missing(self):
        cfg = parse_config({})
        assert cfg.has_api_key("nonexistent_key") is False


class TestCorrelator:
    """Tests for the correlation engine."""

    def test_identity_correlation(self):
        cfg = parse_config({"OPENAI_API_KEY": ""})
        findings = {
            "username": {
                "username": "johndoe",
                "display_name": "John Doe",
                "profiles": [
                    {"username": "johndoe", "platform": "GitHub"},
                    {"username": "johndoe", "platform": "Twitter"},
                ],
            },
            "social": {
                "username": "johndoe",
                "display_name": "John Doe",
            },
        }

        identities = correlate(findings, cfg, use_ai=False)["identities"]
        name_identities = [item for item in identities if item["type"] == "name"]
        assert len(name_identities) > 0
        assert name_identities[0]["value"] == "john doe"

    def test_timeline_extraction(self):
        cfg = parse_config({})
        findings = {
            "social": {
                "created_at": "2020-01-15",
                "last_active": "2024-03-01",
            },
            "email": {
                "breaches": [
                    {"name": "BigBreach", "date": "2021-06-15"},
                ],
            },
        }

        timeline = correlate(findings, cfg, use_ai=False)["timeline"]
        assert len(timeline) >= 2
        dates = [event["date"] for event in timeline]
        assert dates == sorted(dates)

    def test_location_correlation(self):
        cfg = parse_config({})
        findings = {
            "social": {"location": "New York, NY", "country": "US"},
            "geolocation": {"lat": 40.7128, "lon": -74.006, "city": "New York"},
        }

        locations = correlate(findings, cfg, use_ai=False)["locations"]
        assert len(locations) >= 2
        coord_locs = [location for location in locations if location.get("field") == "coordinates"]
        assert len(coord_locs) == 1


class TestAIAnalyzerFallback:
    """Test analysis in no-API-key mode."""

    def test_fallback_analysis_basic(self):
        findings = {
            "username": {
                "profiles": [{"platform": f"P{i}"} for i in range(10)],
            },
            "email": {
                "breaches": {"total": 3},
            },
        }

        result = heuristic_analysis(findings)
        assert "risk_score" in result
        assert 0 <= result["risk_score"] <= 1.0
        assert result["risk_assessment"]["risk_level"] in ("low", "medium", "high")
        assert "note" in result

    def test_fallback_no_findings(self):
        result = heuristic_analysis({})
        assert result["risk_score"] == 0.1


class TestSummarizerFallback:
    """Test summarizer without API key."""

    def test_heuristic_summary(self):
        result = heuristic_summary(
            "johndoe",
            "username",
            {
                "username": {
                    "profiles": [{"platform": "GitHub"}, {"platform": "Twitter"}],
                },
            },
            0.3,
        )
        assert "johndoe" in result
        assert "username" in result
        assert "MEDIUM" in result
