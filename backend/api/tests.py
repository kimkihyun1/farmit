from django.test import TestCase, override_settings


class HealthTests(TestCase):
    def test_health_ok(self):
        res = self.client.get('/api/health')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {'status': 'ok'})


class MapConfigTests(TestCase):
    def test_client_id(self):
        with override_settings(NAVER_MAP_CLIENT_ID='test-id'):
            self.assertEqual(self.client.get('/api/map-config').json(), {'data': {'naver_map_client_id': 'test-id'}})

    def test_not_configured_is_null(self):
        with override_settings(NAVER_MAP_CLIENT_ID=''):
            self.assertEqual(self.client.get('/api/map-config').json(), {'data': {'naver_map_client_id': None}})
