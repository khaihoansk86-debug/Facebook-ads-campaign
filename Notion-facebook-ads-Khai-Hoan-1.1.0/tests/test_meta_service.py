import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from ads_core.meta_service import (
    MetaApiError,
    MetaClient,
    MetaConfig,
    MetaValidationError,
    _audience_targeting,
    _placement_targeting,
    _require_messaging_capability,
    _resolve_facebook_share_link,
    _resolve_pfbid_via_embed,
    _story_id_from_embed_html,
    create_paused_meta_drafts,
    create_page_engagement_audience,
    create_website_custom_audience,
    get_meta_audiences,
    get_meta_campaigns,
    get_meta_pixels,
    get_page_client,
    get_meta_status,
    preview_meta_plan,
    resolve_existing_posts,
    story_id_from_link,
)


class FakeMetaClient:
    def __init__(self, fail_ad_once=False):
        self.get_calls = []
        self.post_calls = []
        self.next_id = 0
        self.copy_count = 0
        self.fail_ad_once = fail_ad_once

    def get(self, path, **params):
        self.get_calls.append((path, params))
        if path.startswith("act_"):
            return {
                "id": "act_1",
                "name": "Test account",
                "account_status": 1,
                "currency": "USD",
                "timezone_name": "America/Los_Angeles",
            }
        if path == "page-1_123456":
            return {
                "id": "page-1_123456",
                "permalink_url": "https://www.facebook.com/page/posts/123456",
            }
        if path == "120247593407240657":
            return {
                "id": path,
                "name": "Existing engagement campaign",
                "account_id": "1",
                "status": "PAUSED",
                "effective_status": "PAUSED",
                "objective": "OUTCOME_ENGAGEMENT",
                "buying_type": "AUCTION",
            }
        if path.startswith("source-adset-"):
            is_video = path == "source-adset-2"
            return {
                "id": path,
                "name": "Source ad set",
                "account_id": "1",
                "effective_status": "ACTIVE",
                "billing_event": "IMPRESSIONS",
                "optimization_goal": "THRUPLAY" if is_video else "POST_ENGAGEMENT",
                "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
                "targeting": {
                    "age_min": 18,
                    "age_max": 45,
                    "instagram_positions": ["stream"],
                },
                "destination_type": "ON_VIDEO" if is_video else "ON_POST",
            }
        raise AssertionError(f"Unexpected GET {path}")

    def post(self, path, **params):
        self.post_calls.append((path, params))
        self.next_id += 1
        if path.endswith("/campaigns"):
            return {"id": "campaign-1"}
        if path.endswith("/adsets"):
            self.copy_count += 1
            return {"id": f"adset-{self.copy_count}"}
        if path.startswith("adset-"):
            return {"success": True}
        if path.endswith("/adcreatives"):
            return {"id": f"creative-{self.next_id}"}
        if path.endswith("/ads"):
            if self.fail_ad_once:
                self.fail_ad_once = False
                raise RuntimeError("temporary ad failure")
            return {"id": f"ad-{self.next_id}"}
        raise AssertionError(f"Unexpected POST {path}")


class FakePageTokenClient:
    def __init__(self, page_assigned=True):
        self.page_assigned = page_assigned
        self.page_token_used = False

    def get(self, path, **params):
        if path == "me/accounts":
            data = []
            if self.page_assigned:
                data.append(
                    {
                        "id": "page-1",
                        "name": "Test Page",
                        "tasks": ["ADVERTISE", "ANALYZE"],
                        "access_token": "page-secret-token",
                    }
                )
            return {"data": data}
        if path == "page-1/published_posts" and self.page_token_used:
            return {
                "data": [
                    {
                        "id": "page-1_999",
                        "permalink_url": "https://www.facebook.com/test-page/videos/example",
                    }
                ]
            }
        raise AssertionError(f"Unexpected GET {path}")

    def with_access_token(self, access_token):
        self.asserted_page_token = access_token
        self.page_token_used = access_token == "page-secret-token"
        return self


class FakeOpaqueStoryClient(FakePageTokenClient):
    opaque_id = "pfbid0OpaquePostForTest"

    def get(self, path, **params):
        if path == "" and params.get("ids") == self.opaque_id and self.page_token_used:
            return {self.opaque_id: {"id": "page-1_777"}}
        if path == "page-1/published_posts" and self.page_token_used:
            return {"data": []}
        return super().get(path, **params)


class FakeUnresolvableOpaqueStoryClient(FakePageTokenClient):
    def get(self, path, **params):
        if path == "" and self.page_token_used:
            return {}
        if path == "page-1/published_posts" and self.page_token_used:
            return {"data": []}
        return super().get(path, **params)


class FakeShareReelClient(FakePageTokenClient):
    def get(self, path, **params):
        if path == "page-1/published_posts" and self.page_token_used:
            return {
                "data": [
                    {
                        "id": "page-1_888",
                        "permalink_url": "https://www.facebook.com/reel/123456789012345/",
                    }
                ]
            }
        return super().get(path, **params)


class FakeShareReelVideoEdgeClient(FakePageTokenClient):
    def get(self, path, **params):
        if path == "page-1/published_posts" and self.page_token_used:
            return {"data": []}
        if path == "page-1/videos" and self.page_token_used:
            return {
                "data": [
                    {
                        "id": "123456789012345",
                        "post_id": "page-1_999",
                        "permalink_url": "https://www.facebook.com/reel/123456789012345/",
                    }
                ]
            }
        return super().get(path, **params)


class FakeMultiPageTokenClient:
    def __init__(self, token="", calls=None):
        self.token = token
        self.calls = calls if calls is not None else []

    def get(self, path, **params):
        self.calls.append((self.token, path, params))
        if path == "me/accounts":
            return {
                "data": [
                    {"id": "page-1", "name": "Page A", "access_token": "token-a"},
                    {"id": "page-2", "name": "Page B", "access_token": "token-b"},
                ]
            }
        if path == "page-2/published_posts" and self.token == "token-b":
            return {
                "data": [
                    {
                        "id": "page-2_222",
                        "permalink_url": "https://www.facebook.com/page-two/videos/example",
                    }
                ]
            }
        raise AssertionError(f"Unexpected GET token={self.token!r} path={path}")

    def with_access_token(self, access_token):
        return FakeMultiPageTokenClient(access_token, self.calls)


def config():
    return MetaConfig(
        access_token="secret-token",
        api_version="v25.0",
        ad_account_id="act_1",
        page_id="page-1",
        adset_template_map={"ENG_POST_COLD": "source-adset-1"},
        default_adset_template_id="",
        allow_default_template=False,
        test_mode=True,
    )


def payload():
    return {
        "links": ["https://www.facebook.com/page/posts/123456"],
        "flows": [
            {
                "campaign_code": "ENG_BASE",
                "adset_code": "ENG_POST_COLD",
                "audience_codes": ["AUD_BROAD_PHAN_THIET"],
                "dataset_code": "DATASET_NONE",
                "budget_code": "",
                "custom_budget_values": {"Ngân sách/ngày": "50"},
                "bid_strategy": "Mức cao nhất (Highest volume)",
                "start_time": "2026-07-28T09:00:00+07:00",
                "end_time": None,
                "placement_code": "PLC_FB_MSG_MOBILE",
                "creative_mode": "existing_post",
            }
        ],
        "ad_name": "API test",
    }


def planner_preview():
    link = payload()["links"][0]
    return {
        "links": [link],
        "items": [{"link": link}],
        "summary": {"links_count": 1, "flows_count": 1, "items_count": 1},
        "flows": [
            {
                "position": 1,
                "campaign_code": "ENG_BASE",
                "campaign_name": "Lượt tương tác (Engagement)",
                "campaign_mode": "new",
                "meta_campaign_id": None,
                "adset_code": "ENG_POST_COLD",
                "adset_name": "Lượt tương tác với bài viết (Post Engagement)",
                "conversion_location": "Trên quảng cáo của bạn",
                "performance_goal": "Tối đa hóa lượt tương tác với bài viết",
                "custom_budget_values": {"Ngân sách/ngày": "50"},
                "budget_level": "Ad set",
                "bid_strategy": "Mức cao nhất (Highest volume)",
                "frequency_count": None,
                "frequency_window_days": None,
                "placement_note": "",
                "audience_note": "",
                "notion_values": {
                    "Nền tảng quảng cáo": "Facebook",
                    "Vị trí Facebook": "feed",
                    "Thiết bị": "Di động",
                },
                "start_time": "2026-07-28T09:00+07:00",
                "end_time": None,
                "links": [link],
            }
        ],
    }


class MetaServiceTests(unittest.TestCase):
    def test_messenger_publish_is_blocked_before_writes_when_token_lacks_pages_messaging(self):
        class TokenDebugClient:
            def __init__(self):
                self.get_calls = []

            def get(self, path, **params):
                self.get_calls.append((path, params))
                return {"data": {"scopes": ["ads_management", "pages_manage_ads"]}}

        client = TokenDebugClient()
        flows = [{"source_adset": {"create_spec": {"destination_type": "MESSENGER"}}}]

        with self.assertRaisesRegex(MetaValidationError, "pages_messaging"):
            _require_messaging_capability(flows, config(), client)

        self.assertEqual(client.get_calls[0][0], "debug_token")

    def test_non_messenger_publish_does_not_request_token_debug(self):
        client = MagicMock()
        flows = [{"source_adset": {"create_spec": {"destination_type": "ON_POST"}}}]

        _require_messaging_capability(flows, config(), client)

        client.get.assert_not_called()

    def test_network_error_explains_env_reload_and_network_checks(self):
        client = MetaClient(config())

        with patch("ads_core.meta_service.urlopen", side_effect=URLError("blocked")):
            with self.assertRaises(MetaApiError) as context:
                client.get("me")

        message = str(context.exception)
        self.assertIn("Nếu vừa sửa .env, hãy khởi động lại server", message)
        self.assertIn("kiểm tra mạng/proxy", message)

    def test_network_socket_blocked_has_machine_code_and_vietnamese_action(self):
        client = MetaClient(config())
        blocked = PermissionError(10013, "An attempt was made to access a socket in a way forbidden")

        with patch("ads_core.meta_service.urlopen", side_effect=URLError(blocked)):
            with self.assertRaises(MetaApiError) as context:
                client.get("me")

        error = context.exception
        self.assertEqual(error.category, "META_SOCKET_BLOCKED")
        self.assertTrue(error.retryable)
        self.assertIn("Windows Firewall", str(error))
        self.assertIn("TCP 443", error.user_action)

    def test_meta_client_gives_write_requests_more_time_than_reads(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"id":"1"}'
        client = MetaClient(config(), timeout=30, write_timeout=90)

        with patch("ads_core.meta_service.urlopen", return_value=response) as open_mock:
            client.get("me")
            client.post("act_1/campaigns", name="Campaign PAUSED", status="PAUSED")

        self.assertEqual(open_mock.call_args_list[0].kwargs["timeout"], 30)
        self.assertEqual(open_mock.call_args_list[1].kwargs["timeout"], 90)

    def test_lists_only_reusable_meta_campaigns(self):
        client = MagicMock()
        client.get.return_value = {
            "data": [
                {
                    "id": "2",
                    "name": "Paused campaign",
                    "status": "PAUSED",
                    "effective_status": "PAUSED",
                    "objective": "OUTCOME_ENGAGEMENT",
                },
                {
                    "id": "1",
                    "name": "Active campaign",
                    "status": "ACTIVE",
                    "effective_status": "ACTIVE",
                    "objective": "OUTCOME_ENGAGEMENT",
                },
                {"id": "3", "name": "Old", "effective_status": "ARCHIVED"},
            ]
        }

        result = get_meta_campaigns(config(), client)

        self.assertEqual([item["id"] for item in result["campaigns"]], ["1", "2"])
        client.get.assert_called_once_with(
            "act_1/campaigns",
            fields="id,name,status,effective_status,objective,buying_type,updated_time",
            limit=200,
        )

    def test_existing_campaign_is_reused_without_campaign_post(self):
        request = payload()
        request["flows"][0].update(
            {"campaign_mode": "existing", "meta_campaign_id": "120247593407240657"}
        )
        client = FakeMetaClient()

        with self.subTest("preview validates the selected campaign"):
            preview = preview_meta_plan(request, config(), client)
            self.assertEqual(preview["flows"][0]["existing_campaign"]["id"], "120247593407240657")

        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as directory:
            create_paused_meta_drafts(request, config(), client, Path(directory) / "ledger.json")

        self.assertFalse(any(path.endswith("/campaigns") for path, _ in client.post_calls))
        adset_call = next(params for path, params in client.post_calls if path.endswith("/adsets"))
        self.assertEqual(adset_call["campaign_id"], "120247593407240657")

    def test_existing_campaign_must_match_account_objective_and_reusable_status(self):
        request = payload()
        request["flows"][0].update(
            {"campaign_mode": "existing", "meta_campaign_id": "120247593407240657"}
        )
        invalid_cases = (
            ({"account_id": "999"}, "không thuộc tài khoản"),
            ({"objective": "OUTCOME_AWARENESS"}, "không cùng mục tiêu"),
            ({"effective_status": "ARCHIVED"}, "không còn sử dụng"),
        )
        for overrides, message in invalid_cases:
            with self.subTest(overrides=overrides):
                client = FakeMetaClient()
                original_get = client.get

                def get(path, **params):
                    result = original_get(path, **params)
                    if path == "120247593407240657":
                        result.update(overrides)
                    return result

                client.get = get
                with self.assertRaisesRegex(MetaValidationError, message):
                    preview_meta_plan(request, config(), client)
    def test_reel_permalink_must_be_resolved_to_page_story_id(self):
        self.assertIsNone(
            story_id_from_link("https://www.facebook.com/reel/1435481921725713/", "page-1")
        )

    def test_vanity_page_pfbid_is_recognized_as_opaque_story_reference(self):
        self.assertEqual(
            story_id_from_link(
                "https://www.facebook.com/khsk.chamsocdachuyenkhoaphanthiet/posts/"
                "pfbid0OpaquePostForTest",
                "page-1",
            ),
            "pfbid0OpaquePostForTest",
        )

    def test_pfbid_is_canonicalized_before_meta_ad_creation(self):
        link = (
            "https://www.facebook.com/khsk.chamsocdachuyenkhoaphanthiet/posts/"
            f"{FakeOpaqueStoryClient.opaque_id}"
        )
        resolved = resolve_existing_posts([link], config(), FakeOpaqueStoryClient())

        self.assertEqual(resolved[link], "page-1_777")

    def test_embed_html_extracts_numeric_post_permalink(self):
        html = """
        <a href="https://www.facebook.com/test-page/posts/777?ref=embed_post">
          vào Thứ Ba
        </a>
        """

        self.assertEqual(_story_id_from_embed_html(html, "page-1"), "page-1_777")

    def test_pfbid_falls_back_to_public_embed_permalink(self):
        link = (
            "https://www.facebook.com/khsk.chamsocdachuyenkhoaphanthiet/posts/"
            "pfbid0OpaquePostForTest"
        )
        client = FakeUnresolvableOpaqueStoryClient()

        with patch(
            "ads_core.meta_service._resolve_pfbid_via_embed",
            return_value="page-1_777",
        ) as embed_resolver:
            resolved = resolve_existing_posts([link], config(), client)

        self.assertEqual(resolved[link], "page-1_777")
        embed_resolver.assert_called_once_with(link, "page-1")

    def test_share_reel_redirect_is_resolved_before_permalink_matching(self):
        share_link = "https://www.facebook.com/share/r/1HfUr493oi/"
        response = MagicMock()
        response.geturl.return_value = "https://www.facebook.com/reel/123456789012345/"
        response.read.return_value = b""
        response.__enter__.return_value = response

        with patch("ads_core.meta_service.urlopen", return_value=response):
            resolved = resolve_existing_posts([share_link], config(), FakeShareReelClient())

        self.assertEqual(resolved[share_link], "page-1_888")

    def test_share_reel_falls_back_to_page_videos_when_missing_from_published_posts(self):
        share_link = "https://www.facebook.com/share/r/1HfUr493oi/"
        response = MagicMock()
        response.geturl.return_value = "https://www.facebook.com/reel/123456789012345/"
        response.read.return_value = b""
        response.__enter__.return_value = response

        with patch("ads_core.meta_service.urlopen", return_value=response):
            resolved = resolve_existing_posts(
                [share_link],
                config(),
                FakeShareReelVideoEdgeClient(),
            )

        self.assertEqual(resolved[share_link], "page-1_999")

    def test_share_reel_uses_html_canonical_instead_of_login_redirect(self):
        share_link = "https://www.facebook.com/share/r/CanonicalLinkTest/"
        response = MagicMock()
        response.geturl.return_value = "https://www.facebook.com/login/?next=share"
        response.read.return_value = (
            '<meta property="og:url" content="https://www.facebook.com/reel/987654321/">'
        ).encode()
        response.__enter__.return_value = response
        _resolve_facebook_share_link.cache_clear()

        with patch("ads_core.meta_service.urlopen", return_value=response):
            canonical = _resolve_facebook_share_link(share_link)

        self.assertEqual(canonical, "https://www.facebook.com/reel/987654321/")
        _resolve_facebook_share_link.cache_clear()

    def test_unresolved_share_reel_error_explains_how_to_copy_a_canonical_link(self):
        share_link = "https://www.facebook.com/share/r/UnresolvableLinkTest/"
        _resolve_facebook_share_link.cache_clear()

        with patch("ads_core.meta_service.urlopen", side_effect=URLError("offline")):
            with self.assertRaisesRegex(MetaValidationError, "link chia sẻ.*Reel"):
                resolve_existing_posts([share_link], config(), FakePageTokenClient())

        _resolve_facebook_share_link.cache_clear()

    def test_embed_resolver_rejects_non_facebook_and_non_pfbid_urls(self):
        with patch("ads_core.meta_service.urlopen") as urlopen_mock:
            self.assertIsNone(
                _resolve_pfbid_via_embed(
                    "https://example.com/page/posts/pfbid0OpaquePostForTest",
                    "page-1",
                )
            )
            self.assertIsNone(
                _resolve_pfbid_via_embed(
                    "https://www.facebook.com/page/posts/777",
                    "page-1",
                )
            )

        urlopen_mock.assert_not_called()

    def test_embed_resolver_uses_windows_http_identity_and_parses_permalink(self):
        link = (
            "https://www.facebook.com/khsk.chamsocdachuanykhoaphanthiet/posts/"
            "pfbid0LivePublicPostForTest?__cft__[0]=tracking&__tn__=test"
        )
        response = MagicMock()
        response.geturl.return_value = "https://www.facebook.com/plugins/post.php"
        response.read.return_value = (
            '<a href="https://www.facebook.com/test-page/posts/777?ref=embed_post">'
            "Thứ Ba</a>"
        ).encode()
        response.__enter__.return_value = response
        _resolve_pfbid_via_embed.cache_clear()

        with patch("ads_core.meta_service.urlopen", return_value=response) as urlopen_mock:
            story_id = _resolve_pfbid_via_embed(link, "page-1")

        request = urlopen_mock.call_args.args[0]
        self.assertIn("WindowsPowerShell", request.get_header("User-agent"))
        self.assertNotIn("__cft__", request.full_url)
        self.assertEqual(story_id, "page-1_777")
        _resolve_pfbid_via_embed.cache_clear()

    def test_status_is_safe_and_never_returns_token(self):
        safe_config = replace(config(), page_access_token="separate-page-secret")
        status = get_meta_status(safe_config, FakeMetaClient(), verify=True)
        self.assertTrue(status["connected"])
        self.assertEqual(status["account"]["currency"], "USD")
        self.assertTrue(status["page_read_token_configured"])
        self.assertNotIn("access_token", status)
        self.assertNotIn("secret-token", str(status))
        self.assertNotIn("separate-page-secret", str(status))
        self.assertNotIn("separate-page-secret", repr(safe_config))

    def test_separate_page_token_bypasses_system_user_page_discovery(self):
        client = MagicMock()
        safe_config = replace(config(), page_access_token="separate-page-secret")

        page_client = get_page_client(safe_config, client)

        client.get.assert_not_called()
        client.with_access_token.assert_called_once_with("separate-page-secret")
        self.assertIs(page_client, client.with_access_token.return_value)

    def test_page_client_keeps_me_accounts_fallback_without_separate_token(self):
        client = FakePageTokenClient()

        page_client = get_page_client(config(), client)

        self.assertIs(page_client, client)
        self.assertTrue(client.page_token_used)
        self.assertEqual(client.asserted_page_token, "page-secret-token")

    def test_placement_targeting_supports_all_selectable_platforms(self):
        targeting = _placement_targeting(
            {
                "Nền tảng quảng cáo": "Facebook + Instagram + Messenger + Audience Network",
                "Vị trí Facebook": "feed, facebook_reels, search",
                "Vị trí Instagram": "stream, reels, story",
                "Vị trí Messenger": "messenger_home, story",
                "Vị trí Audience Network": "classic, rewarded_video",
                "Thiết bị": "Tất cả",
            }
        )

        self.assertEqual(
            targeting["publisher_platforms"],
            ["facebook", "instagram", "messenger", "audience_network"],
        )
        self.assertEqual(targeting["instagram_positions"], ["stream", "reels", "story"])
        self.assertEqual(
            targeting["audience_network_positions"],
            ["classic", "rewarded_video"],
        )
        self.assertEqual(targeting["device_platforms"], ["mobile", "desktop"])

    def test_audience_targeting_maps_custom_lookalike_and_exclusion_ids(self):
        custom = _audience_targeting(
            {
                "Loại tệp đối tượng": "Đối tượng tùy chỉnh",
                "Đối tượng tuỳ chỉnh": "120246010546010657:Đã tương tác trang",
                "Loại trừ đối tượng": "120246011914780657:Đã gửi tin nhắn",
            }
        )
        lookalike = _audience_targeting(
            {
                "Loại tệp đối tượng": "Đối tượng tương tự",
                "Đối tượng tương tự": "120299999999999999:Lookalike 1%",
            }
        )

        self.assertEqual(custom["custom_audiences"], [{"id": "120246010546010657"}])
        self.assertEqual(
            custom["excluded_custom_audiences"],
            [{"id": "120246011914780657"}],
        )
        self.assertEqual(
            lookalike["custom_audiences"],
            [{"id": "120299999999999999"}],
        )

    def test_audience_targeting_supports_multiple_deduplicated_exclusions(self):
        targeting = _audience_targeting(
            {
                "Loại trừ đối tượng": (
                    "120246011914780657:Đã gửi tin nhắn\n"
                    "120246022225890657:Đã mua; 120246011914780657:Trùng"
                )
            }
        )
        self.assertEqual(
            targeting["excluded_custom_audiences"],
            [{"id": "120246011914780657"}, {"id": "120246022225890657"}],
        )

    def test_audience_exclusion_ids_must_start_each_delimited_part(self):
        cases = [
            (
                "120241583371660657:Đã tương tác bài viết và nhắn tin",
                [{"id": "120241583371660657"}],
            ),
            (
                "120241583371660657:Khách 2024, chiến dịch 9988776655443",
                [{"id": "120241583371660657"}],
            ),
            (
                "111111111111:A, 222222222222:B",
                [{"id": "111111111111"}, {"id": "222222222222"}],
            ),
            (
                "111111111111:A; 111111111111:A",
                [{"id": "111111111111"}],
            ),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                targeting = _audience_targeting({"Loại trừ đối tượng": raw})
                self.assertEqual(targeting["excluded_custom_audiences"], expected)

    def test_meta_audience_assets_are_classified_without_exposing_tokens(self):
        client = MagicMock()
        client.get.return_value = {
            "data": [
                {"id": "2", "name": "Tương tự 1%", "subtype": "LOOKALIKE", "lookalike_spec": {"ratio": 0.01}},
                {"id": "1", "name": "Đã tương tác Page", "subtype": "ENGAGEMENT"},
            ]
        }

        result = get_meta_audiences(config(), client)

        self.assertEqual([item["kind"] for item in result["audiences"]], ["custom", "lookalike"])
        self.assertNotIn("access_token", str(result))
        client.get.assert_called_once_with(
            "act_1/customaudiences",
            fields=unittest.mock.ANY,
            limit=200,
        )

    def test_meta_pixels_are_safe_and_unavailable_assets_sort_last(self):
        client = MagicMock()
        client.get.return_value = {
            "data": [
                {"id": "2", "name": "Pixel cũ", "is_unavailable": True},
                {"id": "1", "name": "Khải Hoàn Pixel", "last_fired_time": "2026-08-20T00:00:00+0000"},
            ]
        }

        result = get_meta_pixels(config(), client)

        self.assertEqual([item["id"] for item in result["pixels"]], ["1", "2"])
        self.assertNotIn("access_token", str(result))
        client.get.assert_called_once_with(
            "act_1/adspixels",
            fields=unittest.mock.ANY,
            limit=200,
        )

    def test_create_website_audience_verifies_pixel_belongs_to_ad_account(self):
        client = MagicMock()
        client.get.return_value = {
            "data": [{"id": "123456789", "name": "Khải Hoàn Pixel", "is_unavailable": False}]
        }
        client.post.return_value = {"id": "987654321"}

        result = create_website_custom_audience(
            {
                "name": "Website 180 ngày",
                "description": "Remarketing website",
                "pixel_id": "123456789",
                "event": "PageView",
                "retention_days": 180,
                "terms_accepted": True,
            },
            config(),
            client,
        )

        self.assertEqual(result["id"], "987654321")
        self.assertEqual(result["pixel_name"], "Khải Hoàn Pixel")
        _, params = client.post.call_args.args[0], client.post.call_args.kwargs
        self.assertEqual(params["subtype"], "WEBSITE")
        self.assertEqual(
            params["rule"]["inclusions"]["rules"][0]["event_sources"],
            [{"id": "123456789", "type": "pixel"}],
        )

    def test_create_page_engagement_audience_uses_configured_page_and_safe_rule(self):
        client = MagicMock()
        client.post.return_value = {"id": "123456789"}

        result = create_page_engagement_audience(
            {
                "name": "Đã nhắn tin 365 ngày",
                "description": "Tầng 3",
                "event": "page_messaged",
                "retention_days": 365,
                "terms_accepted": True,
                "page_id": "attacker-controlled-page",
            },
            config(),
            client,
        )

        self.assertEqual(result["id"], "123456789")
        path, params = client.post.call_args.args[0], client.post.call_args.kwargs
        self.assertEqual(path, "act_1/customaudiences")
        rule = params["rule"]["inclusions"]["rules"][0]
        self.assertEqual(rule["event_sources"], [{"id": "page-1", "type": "page"}])
        self.assertEqual(rule["filter"]["filters"][0]["value"], "page_messaged")
        self.assertEqual(rule["retention_seconds"], 365 * 24 * 60 * 60)
        self.assertTrue(params["prefilling"])
        self.assertNotIn("secret-token", str(result))

    def test_create_page_engagement_audience_rejects_arbitrary_rules_and_terms(self):
        client = MagicMock()
        with self.assertRaises(MetaValidationError):
            create_page_engagement_audience(
                {
                    "name": "Unsafe",
                    "event": "arbitrary_event",
                    "retention_days": 365,
                    "terms_accepted": True,
                },
                config(),
                client,
            )
        with self.assertRaises(MetaValidationError):
            create_page_engagement_audience(
                {"name": "No terms", "event": "page_engaged", "retention_days": 365},
                config(),
                client,
            )
        client.post.assert_not_called()

    def test_preview_is_read_only_and_converts_budget_to_minor_units(self):
        client = FakeMetaClient()
        with patch("ads_core.meta_service.preview_plan", return_value=planner_preview()):
            result = preview_meta_plan(payload(), config(), client)
        self.assertEqual(result["write_mode"], "PAUSED_ONLY")
        self.assertEqual(result["summary"]["ads_count"], 1)
        self.assertEqual(result["links"][0]["object_story_id"], "page-1_123456")
        self.assertEqual(result["flows"][0]["budget_minor"], 5000)
        self.assertEqual(result["compiler"]["status"], "READY_FOR_META_REVIEW")
        self.assertEqual(result["compiler"]["version"], "1.0.0")
        self.assertEqual(client.post_calls, [])

    def test_notion_source_is_blocked_before_any_meta_request(self):
        client = FakeMetaClient()
        request = payload()
        request["links"] = []
        request["content_refs"] = [
            {"type": "notion_view", "id": "notion-warm", "url": "https://notion.so/warm"}
        ]

        with self.assertRaisesRegex(MetaValidationError, "Nguồn Notion"):
            preview_meta_plan(request, config(), client)

        self.assertEqual(client.get_calls, [])
        self.assertEqual(client.post_calls, [])

    def test_compiler_hands_off_post_engagement_mapped_to_thruplay_template(self):
        client = FakeMetaClient()
        original_get = client.get

        def get(path, **params):
            result = original_get(path, **params)
            if path == "source-adset-1":
                result["optimization_goal"] = "THRUPLAY"
                result["destination_type"] = "ON_VIDEO"
            return result

        client.get = get
        with patch("ads_core.meta_service.preview_plan", return_value=planner_preview()):
            result = preview_meta_plan(payload(), config(), client)
        self.assertEqual(result["flows"], [])
        self.assertEqual(result["blocked_flows"][0]["publish_level"], "campaign")
        self.assertEqual(
            result["blocked_flows"][0]["issues"][0]["code"],
            "TEMPLATE_OPTIMIZATION_GOAL_MISMATCH",
        )
        self.assertEqual(client.post_calls, [])

    def test_unresolved_link_uses_in_memory_page_access_token(self):
        client = FakePageTokenClient()
        link = "https://www.facebook.com/test-page/videos/example"

        resolved = resolve_existing_posts([link], config(), client)

        self.assertEqual(resolved[link], "page-1_999")
        self.assertTrue(client.page_token_used)

    def test_non_default_page_hint_uses_that_page_token_and_story_prefix(self):
        client = FakeMultiPageTokenClient()
        link = "https://www.facebook.com/page-two/videos/example"

        resolved = resolve_existing_posts(
            [link],
            config(),
            client,
            page_hints={link: "page-2"},
        )

        self.assertEqual(resolved[link], "page-2_222")
        self.assertIn(
            ("token-b", "page-2/published_posts"),
            [(token, path) for token, path, _params in client.calls],
        )

    def test_page_hint_rejects_story_id_from_another_page(self):
        link = "https://www.facebook.com/111_333"

        with self.assertRaisesRegex(MetaValidationError, "Page.*page-2"):
            resolve_existing_posts(
                [link],
                config(),
                FakeMultiPageTokenClient(),
                page_hints={link: "page-2"},
            )

    def test_unassigned_page_is_rejected_before_reading_posts(self):
        client = FakePageTokenClient(page_assigned=False)
        with self.assertRaisesRegex(MetaValidationError, "chưa được gán quyền"):
            resolve_existing_posts(
                ["https://www.facebook.com/test-page/videos/example"],
                config(),
                client,
            )

    def test_missing_exact_template_mapping_is_handed_off_at_campaign_level(self):
        bad_config = MetaConfig(
            access_token="token",
            api_version="v25.0",
            ad_account_id="act_1",
            page_id="page-1",
            adset_template_map={},
            default_adset_template_id="source-default",
            allow_default_template=False,
            test_mode=True,
        )
        result = preview_meta_plan(payload(), bad_config, FakeMetaClient())
        self.assertEqual(result["flows"], [])
        self.assertEqual(result["blocked_flows"][0]["publish_level"], "campaign")
        self.assertEqual(result["blocked_flows"][0]["issues"][0]["code"], "TEMPLATE_MAPPING_MISSING")

    def test_missing_pages_messaging_marks_only_messenger_ads_for_handoff(self):
        class MissingMessagingClient(FakeMetaClient):
            def get(self, path, **params):
                if path == "debug_token":
                    self.get_calls.append((path, params))
                    return {"data": {"scopes": ["ads_management", "pages_manage_ads"]}}
                if path == "source-adset-message":
                    self.get_calls.append((path, params))
                    return {
                        "id": path,
                        "name": "Messenger source ad set",
                        "account_id": "1",
                        "effective_status": "ACTIVE",
                        "billing_event": "IMPRESSIONS",
                        "optimization_goal": "CONVERSATIONS",
                        "destination_type": "MESSENGER",
                        "targeting": {"age_min": 18},
                    }
                return super().get(path, **params)

        request = payload()
        request["flows"].append({
            **request["flows"][0],
            "adset_code": "ENG_MESSAGE_CONVERSATIONS",
        })
        plan = planner_preview()
        message_flow = {
            **plan["flows"][0],
            "position": 2,
            "adset_code": "ENG_MESSAGE_CONVERSATIONS",
            "adset_name": "Tin nhắn Messenger",
            "conversion_location": "Đích đến của tin nhắn",
            "performance_goal": "Tối đa hóa số cuộc trò chuyện",
        }
        plan["flows"].append(message_flow)
        plan["summary"] = {"links_count": 1, "flows_count": 2, "items_count": 2}
        plan["items"].append({"link": request["links"][0]})
        messenger_config = replace(
            config(),
            adset_template_map={
                "ENG_POST_COLD": "source-adset-1",
                "ENG_MESSAGE_CONVERSATIONS": "source-adset-message",
            },
        )

        with patch("ads_core.meta_service.preview_plan", return_value=plan):
            result = preview_meta_plan(request, messenger_config, MissingMessagingClient())

        self.assertEqual(len(result["flows"]), 2)
        self.assertTrue(result["flows"][0]["ads_publishable"])
        self.assertFalse(result["flows"][1]["ads_publishable"])
        self.assertEqual(result["flows"][1]["handoff_issues"][0]["code"], "PAGES_MESSAGING_MISSING")
        self.assertEqual(result["compiler"]["status"], "READY_WITH_HANDOFF")

    def test_create_is_paused_and_idempotent(self):
        client = FakeMetaClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            ledger_path = Path(temp_dir) / "meta-ledger.json"
            created = create_paused_meta_drafts(payload(), config(), client, ledger_path)
            get_count_after_create = len(client.get_calls)
            repeated = create_paused_meta_drafts(payload(), config(), client, ledger_path)

        self.assertEqual(created["status"], "created")
        self.assertEqual(created["created"], 1)
        self.assertEqual(repeated["status"], "skipped")
        self.assertEqual(repeated["skipped"], 1)
        self.assertEqual(len(client.get_calls), get_count_after_create)

        campaign_call = next(params for path, params in client.post_calls if path.endswith("/campaigns"))
        self.assertEqual(campaign_call["status"], "PAUSED")
        self.assertFalse(campaign_call["is_adset_budget_sharing_enabled"])
        adset_call = next(params for path, params in client.post_calls if path.endswith("/adsets"))
        self.assertEqual(adset_call["status"], "PAUSED")
        self.assertEqual(adset_call["daily_budget"], 5000)
        self.assertEqual(adset_call["start_time"], "2026-07-28T09:00+07:00")
        self.assertEqual(adset_call["targeting"]["age_min"], 18)
        self.assertEqual(
            adset_call["targeting"]["publisher_platforms"],
            ["facebook", "messenger"],
        )
        self.assertEqual(adset_call["targeting"]["device_platforms"], ["mobile"])
        self.assertEqual(
            adset_call["targeting"]["facebook_positions"],
            ["feed", "story", "search", "facebook_reels"],
        )
        self.assertEqual(adset_call["targeting"]["messenger_positions"], ["story"])
        self.assertNotIn("instagram_positions", adset_call["targeting"])
        ad_call = next(params for path, params in client.post_calls if path.endswith("/ads"))
        self.assertEqual(ad_call["status"], "PAUSED")

    def test_preview_and_created_ad_keep_page_identity(self):
        request = payload()
        link = request["links"][0]
        request["link_metadata"] = {
            link: {"page_id": "page-1", "page_name": "Khai Hoan Skincare"}
        }
        client = FakeMetaClient()
        with patch("ads_core.meta_service.preview_plan", return_value=planner_preview()):
            preview = preview_meta_plan(request, config(), client)
        self.assertEqual(preview["links"][0]["page_name"], "Khai Hoan Skincare")
        self.assertEqual(preview["flows"][0]["links"][0]["page_id"], "page-1")

        client = FakeMetaClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            create_paused_meta_drafts(
                request,
                config(),
                client,
                Path(temp_dir) / "meta-ledger.json",
            )
        ad_call = next(params for path, params in client.post_calls if path.endswith("/ads"))
        self.assertTrue(ad_call["name"].startswith("[Khai Hoan Skincare]"))

    def test_adset_create_strips_template_pacing_for_automatic_bidding_at_final_post(self):
        client = FakeMetaClient()
        link = payload()["links"][0]
        preview = {
            "account": {"id": "act_1", "name": "Test account", "currency": "USD"},
            "links": [{"url": link, "object_story_id": "page-1_123456"}],
            "flows": [
                {
                    "position": 1,
                    "campaign_code": "ENG_BASE",
                    "campaign_name": "LÆ°á»£t tÆ°Æ¡ng tÃ¡c",
                    "campaign_mode": "new",
                    "meta_campaign_id": None,
                    "objective": "OUTCOME_ENGAGEMENT",
                    "adset_name": "NhÃ³m cháº¡y thá»­",
                    "status": "PAUSED",
                    "start_time": "2026-07-28T09:00+07:00",
                    "end_time": None,
                    "budget_level": "Ad set",
                    "budget_field": "daily_budget",
                    "budget_minor": 5000,
                    "targeting_overrides": {},
                    "source_adset": {
                        "create_spec": {
                            "optimization_goal": "POST_ENGAGEMENT",
                            "billing_event": "IMPRESSIONS",
                            "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
                            "bid_amount": 25,
                            "pacing_type": ["standard", "accelerated"],
                            "targeting": {"age_min": 18},
                        }
                    },
                    "links": [{"url": link, "object_story_id": "page-1_123456"}],
                }
            ],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("ads_core.meta_service.preview_meta_plan", return_value=preview):
                result = create_paused_meta_drafts(
                    payload(),
                    config(),
                    client,
                    Path(temp_dir) / "meta-ledger.json",
                )

        self.assertEqual(result["status"], "created")
        adset_call = next(params for path, params in client.post_calls if path.endswith("/adsets"))
        self.assertEqual(adset_call["bid_strategy"], "LOWEST_COST_WITHOUT_CAP")
        self.assertNotIn("bid_amount", adset_call)
        self.assertNotIn("pacing_type", adset_call)

    def test_campaign_budget_is_sent_once_on_campaign_not_adset(self):
        client = FakeMetaClient()
        data = payload()
        data["flows"][0].update(
            {
                "budget_level": "Campaign",
                "custom_budget_values": {"Ngân sách/ngày": "50"},
            }
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            result = create_paused_meta_drafts(data, config(), client, Path(temp_dir) / "ledger.json")
        self.assertEqual(result["status"], "created")
        campaign_call = next(params for path, params in client.post_calls if path.endswith("/campaigns"))
        adset_call = next(params for path, params in client.post_calls if path.endswith("/adsets"))
        self.assertEqual(campaign_call["daily_budget"], 5000)
        self.assertNotIn("daily_budget", adset_call)

    def test_handoff_notes_do_not_change_meta_idempotency_key(self):
        first_payload = payload()
        first_payload["plan_note"] = "Bàn giao lần đầu"
        first_payload["flows"][0].update(
            {"content_note": "Creative A", "handoff_status": "READY_FOR_REVIEW"}
        )
        second_payload = payload()
        second_payload["plan_note"] = "Đổi cách diễn đạt ghi chú"
        second_payload["flows"][0].update(
            {"content_note": "Creative A đã kiểm tra", "handoff_status": "CONFIRMED"}
        )
        client = FakeMetaClient()

        with tempfile.TemporaryDirectory() as temp_dir:
            ledger_path = Path(temp_dir) / "meta-ledger.json"
            created = create_paused_meta_drafts(first_payload, config(), client, ledger_path)
            repeated = create_paused_meta_drafts(second_payload, config(), client, ledger_path)

        self.assertEqual(created["status"], "created")
        self.assertEqual(repeated["status"], "skipped")

    def test_active_publish_is_rejected_even_when_server_is_not_in_test_mode(self):
        request = payload()
        request["publish_status"] = "ACTIVE"
        client = FakeMetaClient()
        with tempfile.TemporaryDirectory() as temp_dir, self.assertRaisesRegex(
            MetaValidationError, "chỉ được tạo.*PAUSED"
        ):
            create_paused_meta_drafts(
                request,
                replace(config(), test_mode=False),
                client,
                Path(temp_dir) / "meta-ledger.json",
            )
        self.assertEqual(client.post_calls, [])

    def test_active_publish_is_rejected_before_existing_campaign_lookup(self):
        request = payload()
        request["publish_status"] = "ACTIVE"
        request["flows"][0].update(
            {
                "campaign_mode": "existing",
                "meta_campaign_id": "120247593407240657",
            }
        )
        client = FakeMetaClient()

        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(MetaValidationError, "chỉ được tạo.*PAUSED"):
                create_paused_meta_drafts(
                    request,
                    replace(config(), test_mode=False),
                    client,
                    Path(temp_dir) / "meta-ledger.json",
                )

        self.assertEqual(client.post_calls, [])

    def test_retry_after_ad_failure_reuses_campaign_adset_and_creative(self):
        client = FakeMetaClient(fail_ad_once=True)
        with tempfile.TemporaryDirectory() as temp_dir:
            ledger_path = Path(temp_dir) / "meta-ledger.json"
            partial = create_paused_meta_drafts(payload(), config(), client, ledger_path)
            result = create_paused_meta_drafts(payload(), config(), client, ledger_path)

        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["created"], 0)
        self.assertEqual(partial["failed"], 1)
        self.assertEqual(partial["failures"][0]["stage"], "ad")
        self.assertEqual(result["status"], "created")
        self.assertEqual(result["failed"], 0)
        self.assertEqual(sum(path.endswith("/campaigns") for path, _ in client.post_calls), 1)
        self.assertEqual(sum(path.endswith("/adsets") for path, _ in client.post_calls), 1)
        self.assertEqual(sum(path.endswith("/adcreatives") for path, _ in client.post_calls), 1)
        self.assertEqual(sum(path.endswith("/ads") for path, _ in client.post_calls), 2)

    def test_network_failure_keeps_machine_code_action_and_created_object_counts(self):
        class CreativeTimeoutClient(FakeMetaClient):
            def post(self, path, **params):
                if path.endswith("/adcreatives"):
                    self.post_calls.append((path, params))
                    raise MetaApiError(
                        "[META_NETWORK_TIMEOUT] Meta không phản hồi sau 90 giây.",
                        category="META_NETWORK_TIMEOUT",
                        user_action=(
                            "Tool đã giữ Campaign và nhóm quảng cáo trong ledger. "
                            "Bấm thử lại để tiếp tục phần còn thiếu."
                        ),
                        retryable=True,
                    )
                return super().post(path, **params)

        client = CreativeTimeoutClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            result = create_paused_meta_drafts(
                payload(), config(), client, Path(temp_dir) / "meta-ledger.json"
            )

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["failures"][0]["code"], "META_NETWORK_TIMEOUT")
        self.assertTrue(result["failures"][0]["retryable"])
        self.assertIn("ledger", result["failures"][0]["user_action"])
        self.assertEqual(
            result["object_counts"],
            {"campaigns": 1, "adsets": 1, "creatives": 0, "ads": 0},
        )

    def test_retry_after_incompatible_creative_creates_fresh_creative(self):
        class IncompatibleCreativeOnceClient(FakeMetaClient):
            def __init__(self):
                super().__init__()
                self.failed_incompatible_creative = False

            def post(self, path, **params):
                if path.endswith("/ads") and not self.failed_incompatible_creative:
                    self.post_calls.append((path, params))
                    self.next_id += 1
                    self.failed_incompatible_creative = True
                    raise MetaApiError(
                        "The ad's creative is incompatible with the objective of the campaign that the ad belongs to.",
                        code=100,
                        subcode=1487891,
                    )
                return super().post(path, **params)

        client = IncompatibleCreativeOnceClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            ledger_path = Path(temp_dir) / "meta-ledger.json"
            partial = create_paused_meta_drafts(payload(), config(), client, ledger_path)
            result = create_paused_meta_drafts(payload(), config(), client, ledger_path)

        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["failures"][0]["subcode"], 1487891)
        self.assertEqual(result["status"], "created")
        self.assertEqual(sum(path.endswith("/campaigns") for path, _ in client.post_calls), 1)
        self.assertEqual(sum(path.endswith("/adsets") for path, _ in client.post_calls), 1)
        self.assertEqual(sum(path.endswith("/adcreatives") for path, _ in client.post_calls), 2)
        self.assertEqual(sum(path.endswith("/ads") for path, _ in client.post_calls), 2)

    def test_messenger_flow_creates_message_page_creative(self):
        request = payload()
        request["flows"][0]["adset_code"] = "ENG_MESSAGE_CONVERSATIONS"
        messenger_config = MetaConfig(
            **{
                **config().__dict__,
                "adset_template_map": {"ENG_MESSAGE_CONVERSATIONS": "source-adset-message"},
            }
        )
        client = FakeMetaClient()

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch(
                "ads_core.meta_service.preview_meta_plan",
                return_value={
                    "account": {"id": "act_1", "currency": "USD"},
                    "links": [{"url": request["links"][0], "object_story_id": "page-1_123456"}],
                    "flows": [{
                        "position": 1,
                        "campaign_code": "ENG_BASE",
                        "campaign_name": "Lượt tương tác",
                        "campaign_mode": "new",
                        "meta_campaign_id": None,
                        "objective": "OUTCOME_ENGAGEMENT",
                        "adset_code": "ENG_MESSAGE_CONVERSATIONS",
                        "adset_name": "Tin nhắn",
                        "status": "PAUSED",
                        "start_time": "2026-07-28T09:00+07:00",
                        "end_time": None,
                        "budget_level": "Ad set",
                        "budget_field": "daily_budget",
                        "budget_minor": 5000,
                        "targeting_overrides": {},
                        "source_adset": {"create_spec": {}},
                        "links": [{"url": request["links"][0], "object_story_id": "page-1_123456"}],
                    }],
                },
            ):
                create_paused_meta_drafts(
                    request,
                    messenger_config,
                    client,
                    Path(temp_dir) / "meta-ledger.json",
                )

        creative_call = next(params for path, params in client.post_calls if path.endswith("/adcreatives"))
        self.assertEqual(creative_call["object_story_id"], "page-1_123456")
        self.assertEqual(creative_call["call_to_action_type"], "MESSAGE_PAGE")

    def test_one_ad_failure_does_not_stop_independent_flows(self):
        request = payload()
        request["flows"].append({**request["flows"][0], "adset_code": "ENG_VIDEO_COLD"})
        multi_config = MetaConfig(
            **{
                **config().__dict__,
                "adset_template_map": {
                    "ENG_POST_COLD": "source-adset-1",
                    "ENG_VIDEO_COLD": "source-adset-2",
                },
            }
        )
        client = FakeMetaClient(fail_ad_once=True)

        with tempfile.TemporaryDirectory() as temp_dir:
            result = create_paused_meta_drafts(
                request,
                multi_config,
                client,
                Path(temp_dir) / "meta-ledger.json",
            )

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["created"], 1)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(sum(path.endswith("/ads") for path, _ in client.post_calls), 2)

    def test_compiler_handoff_creates_campaign_and_keeps_valid_flow_running(self):
        request = payload()
        request["flows"].append({**request["flows"][0], "adset_code": "UNKNOWN"})
        link = request["links"][0]
        ready_flow = {
            "position": 1,
            "campaign_code": "ENG_BASE",
            "campaign_name": "Lượt tương tác",
            "campaign_mode": "new",
            "meta_campaign_id": None,
            "objective": "OUTCOME_ENGAGEMENT",
            "adset_code": "ENG_POST_COLD",
            "adset_name": "Tương tác bài viết",
            "status": "PAUSED",
            "start_time": "2026-07-28T09:00+07:00",
            "end_time": None,
            "budget_level": "Ad set",
            "budget_field": "daily_budget",
            "budget_minor": 5000,
            "targeting_overrides": {},
            "source_adset": {"create_spec": {}},
            "links": [{"url": link, "object_story_id": "page-1_123456"}],
        }
        blocked_flow = {
            "position": 2,
            "campaign_code": "ENG_BASE",
            "campaign_name": "Lượt tương tác",
            "campaign_mode": "new",
            "meta_campaign_id": None,
            "objective": "OUTCOME_ENGAGEMENT",
            "adset_code": "UNKNOWN",
            "adset_name": "Nhóm cần Ads thủ hoàn thiện",
            "status": "PAUSED",
            "publish_level": "campaign",
            "issues": [{
                "code": "ADSET_CONTRACT_MISSING",
                "message": "Nhóm chưa có hợp đồng Meta đã duyệt.",
            }],
            "links": [{"url": link, "object_story_id": "page-1_123456"}],
        }
        preview = {
            "account": {"id": "act_1", "currency": "USD"},
            "links": [{"url": link, "object_story_id": "page-1_123456"}],
            "flows": [ready_flow],
            "blocked_flows": [blocked_flow],
        }
        client = FakeMetaClient()

        with tempfile.TemporaryDirectory() as temp_dir, patch(
            "ads_core.meta_service.preview_meta_plan", return_value=preview
        ):
            result = create_paused_meta_drafts(
                request, config(), client, Path(temp_dir) / "meta-ledger.json"
            )

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["created"], 1)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["failures"][0]["code"], "ADSET_CONTRACT_MISSING")
        self.assertEqual(sum(path.endswith("/campaigns") for path, _ in client.post_calls), 1)
        self.assertEqual(sum(path.endswith("/adsets") for path, _ in client.post_calls), 1)
        self.assertEqual(sum(path.endswith("/ads") for path, _ in client.post_calls), 1)
        self.assertEqual(
            result["objects"]["2"]["campaign_id"],
            result["objects"]["1"]["campaign_id"],
        )

    def test_messaging_capability_handoff_still_creates_adset_and_other_ads(self):
        request = payload()
        request["flows"].append({
            **request["flows"][0],
            "adset_code": "ENG_MESSAGE_CONVERSATIONS",
        })
        link = request["links"][0]
        base = {
            "campaign_code": "ENG_BASE",
            "campaign_name": "Lượt tương tác",
            "campaign_mode": "new",
            "meta_campaign_id": None,
            "objective": "OUTCOME_ENGAGEMENT",
            "status": "PAUSED",
            "start_time": "2026-07-28T09:00+07:00",
            "end_time": None,
            "budget_level": "Ad set",
            "budget_field": "daily_budget",
            "budget_minor": 5000,
            "targeting_overrides": {},
            "links": [{"url": link, "object_story_id": "page-1_123456"}],
        }
        preview = {
            "account": {"id": "act_1", "currency": "USD"},
            "links": [{"url": link, "object_story_id": "page-1_123456"}],
            "blocked_flows": [],
            "flows": [
                {
                    **base,
                    "position": 1,
                    "adset_code": "ENG_POST_COLD",
                    "adset_name": "Tương tác bài viết",
                    "source_adset": {"create_spec": {}},
                    "ads_publishable": True,
                },
                {
                    **base,
                    "position": 2,
                    "adset_code": "ENG_MESSAGE_CONVERSATIONS",
                    "adset_name": "Tin nhắn Messenger",
                    "source_adset": {"create_spec": {"destination_type": "MESSENGER"}},
                    "ads_publishable": False,
                    "handoff_issues": [{
                        "code": "PAGES_MESSAGING_MISSING",
                        "message": "Token thiếu pages_messaging; Ads thủ hoàn thiện Ads trong Meta.",
                    }],
                },
            ],
        }
        client = FakeMetaClient()

        with tempfile.TemporaryDirectory() as temp_dir, patch(
            "ads_core.meta_service.preview_meta_plan", return_value=preview
        ):
            result = create_paused_meta_drafts(
                request, config(), client, Path(temp_dir) / "meta-ledger.json"
            )

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["created"], 1)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["failures"][0]["code"], "PAGES_MESSAGING_MISSING")
        self.assertEqual(sum(path.endswith("/campaigns") for path, _ in client.post_calls), 1)
        self.assertEqual(sum(path.endswith("/adsets") for path, _ in client.post_calls), 2)
        self.assertEqual(sum(path.endswith("/ads") for path, _ in client.post_calls), 1)
        self.assertTrue(result["objects"]["2"]["adset_id"])
        self.assertTrue(result["objects"]["2"]["handoff_required"])

    def test_multiple_formats_share_one_campaign(self):
        multi_payload = payload()
        second_flow = {
            **multi_payload["flows"][0],
            "adset_code": "ENG_VIDEO_COLD",
            "budget_code": "",
            "custom_budget_values": {"Ngân sách/ngày": "10"},
            "end_time": None,
        }
        multi_payload["flows"].append(second_flow)
        multi_config = MetaConfig(
            **{
                **config().__dict__,
                "adset_template_map": {
                    "ENG_POST_COLD": "source-adset-1",
                    "ENG_VIDEO_COLD": "source-adset-2",
                },
            }
        )
        client = FakeMetaClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            result = create_paused_meta_drafts(
                multi_payload,
                multi_config,
                client,
                Path(temp_dir) / "meta-ledger.json",
            )

        self.assertEqual(result["created"], 2)
        self.assertEqual(sum(path.endswith("/campaigns") for path, _ in client.post_calls), 1)
        self.assertEqual(sum(path.endswith("/adsets") for path, _ in client.post_calls), 2)
        self.assertEqual(sum(path.endswith("/adcreatives") for path, _ in client.post_calls), 2)
        self.assertEqual(sum(path.endswith("/ads") for path, _ in client.post_calls), 2)
        ad_calls = [params for path, params in client.post_calls if path.endswith("/ads")]
        self.assertNotEqual(ad_calls[0]["creative"], ad_calls[1]["creative"])

    def test_meta_create_respects_links_assigned_to_each_flow(self):
        multi_payload = payload()
        first_link = multi_payload["links"][0]
        second_link = "https://www.facebook.com/page/posts/654321"
        multi_payload["links"].append(second_link)
        multi_payload["flows"][0]["link_urls"] = [first_link, second_link]
        multi_payload["flows"].append(
            {
                **multi_payload["flows"][0],
                "link_urls": [first_link],
            }
        )
        client = FakeMetaClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            result = create_paused_meta_drafts(
                multi_payload,
                config(),
                client,
                Path(temp_dir) / "meta-ledger.json",
            )

        self.assertEqual(result["created"], 3)
        self.assertEqual(sum(path.endswith("/campaigns") for path, _ in client.post_calls), 1)
        self.assertEqual(sum(path.endswith("/adsets") for path, _ in client.post_calls), 2)
        self.assertEqual(sum(path.endswith("/adcreatives") for path, _ in client.post_calls), 3)
        self.assertEqual(sum(path.endswith("/ads") for path, _ in client.post_calls), 3)


    def test_get_meta_pages(self):
        from ads_core.meta_service import get_meta_pages
        client = FakePageTokenClient()
        res = get_meta_pages(config(), client)
        self.assertEqual(res["account_id"], "act_1")
        self.assertEqual(res["default_page_id"], "page-1")
        self.assertEqual(len(res["pages"]), 1)
        self.assertEqual(res["pages"][0]["id"], "page-1")
        self.assertTrue(res["pages"][0]["is_default"])


if __name__ == "__main__":
    unittest.main()
