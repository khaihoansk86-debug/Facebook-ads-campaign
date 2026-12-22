import json
import unittest

from ads_core import meta_service

def config():
    return meta_service.MetaConfig(access_token='SECRET', api_version='v25.0',
        ad_account_id='act_1', page_id='3', adset_template_map={},
        default_adset_template_id='', allow_default_template=False, test_mode=True)


class ConnectionAssetsTests(unittest.TestCase):
    def test_inventory_paginates_and_never_returns_tokens(self):
        class Client:
            def get(self, path, **params):
                if path == 'me/adaccounts':
                    if params.get('after'):
                        return {'data': [{'id': 'act_2', 'name': 'Other', 'account_status': 2}]}
                    return {'data': [{'id': 'act_1', 'name': 'Current', 'account_status': 1}],
                            'paging': {'next': 'ignored-secret-url', 'cursors': {'after': 'next'}}}
                return {'data': [{'id': '3', 'name': 'Page', 'access_token': 'DO-NOT-RETURN', 'tasks': ['ADVERTISE']}]}
        result = meta_service.get_meta_connection_assets(
            config(), Client())
        self.assertEqual(len(result['accounts']), 2)
        self.assertTrue(result['accounts'][0]['is_current'])
        self.assertTrue(result['pages'][0]['has_token'])
        self.assertEqual(result['pages'][0]['tasks'], ['ADVERTISE'])
        self.assertNotIn('SECRET', json.dumps(result))
        self.assertNotIn('DO-NOT-RETURN', json.dumps(result))

    def test_page_permission_failure_preserves_accounts(self):
        class Client:
            def get(self, path, **params):
                if path == 'me/accounts':
                    raise meta_service.MetaApiError('Page permission missing')
                return {'data': [{'id': 'act_1', 'name': 'Current'}]}
        result = meta_service.get_meta_connection_assets(
            config(), Client())
        self.assertEqual(len(result['accounts']), 1)
        self.assertEqual(result['pages'], [])
        self.assertIn('Page permission missing', str(result['warnings']))

    def test_mcp_read_tool_is_registered(self):
        import mcp_server
        tool = next(t for t in mcp_server.tools_for_transport() if t['name'] == 'get_meta_connection_assets')
        self.assertTrue(tool['annotations']['readOnlyHint'])
        self.assertIn(tool['name'], mcp_server.TOOL_HANDLERS)

    def test_mcp_page_selection_reaches_reader(self):
        import mcp_server
        from unittest.mock import patch
        with patch.object(mcp_server, '_load_meta_config', return_value=config()), patch.object(
            mcp_server, 'get_page_posts_by_date', return_value={'posts': []}
        ) as reader:
            mcp_server._get_page_posts({'since':'2026-10-01','until':'2026-10-02','page_id':'456'})
        self.assertEqual(reader.call_args.kwargs['page_id'], '456')

    def test_mcp_rejects_non_numeric_page_before_io(self):
        import mcp_server
        from unittest.mock import patch
        schema = next(t for t in mcp_server.tools_for_transport() if t['name'] == 'get_page_posts')
        self.assertIn('page_id', schema['inputSchema']['properties'])
        with patch.object(mcp_server, '_load_meta_config') as loader:
            with self.assertRaises(mcp_server.McpToolError):
                mcp_server._get_page_posts({'page_id':'../me'})
            loader.assert_not_called()

    def test_adaccounts_falls_back_to_assigned_and_configured_account(self):
        class Client:
            def get(self, path, **params):
                if path == 'me/adaccounts':
                    raise meta_service.MetaApiError('(#100) Requires business_management')
                if path == 'me/assigned_ad_accounts':
                    return {'data': [{'id': 'act_99', 'name': 'Other', 'account_status': 1}]}
                if path == 'act_1':
                    return {'id': 'act_1', 'name': 'Configured', 'account_status': 1, 'currency': 'USD'}
                return {'data': []}
        result = meta_service.get_meta_connection_assets(config(), Client())
        ids = [row['id'] for row in result['accounts']]
        self.assertEqual(ids, ['act_99', 'act_1'])
        self.assertTrue(result['accounts'][1]['is_current'])
        self.assertEqual(result['warnings'], [])
