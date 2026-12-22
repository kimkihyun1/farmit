import json
from datetime import date, datetime, timedelta, timezone as dt_timezone
from io import StringIO
from unittest import mock
from urllib.parse import parse_qs, quote

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from accounts.models import UserProfile

from .models import CollectLog
from .ops import _error_text

URL = '/api/ops/collect-status'
User = get_user_model()
NOW = datetime(2026, 12, 22, 3, 0, tzinfo=dt_timezone.utc)   # 한국 12:00


class CollectStatusTest(TestCase):
    """GET /api/ops/collect-status (REQ-OPS-001)."""

    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user('admin1', password='pw12345678', is_staff=True)
        cls.member = User.objects.create_user('farmer01', password='pw12345678')

    def log(self, source, at, status='success', calls=0, error=None, minutes=1):
        return CollectLog.objects.create(source=source, target_date=date(2026, 12, 22), started_at=at,
                                         finished_at=minutes and at + timedelta(minutes=minutes), status=status, row_count=5,
                                         api_calls=calls, error_msg=error)

    def get(self):
        self.client.force_login(self.staff)
        with mock.patch('api.ops.timezone.now', return_value=NOW):
            res = self.client.get(URL)
        self.assertEqual(res.status_code, 200)
        return res.json()

    def test_only_staff(self):
        self.assertEqual(self.client.get(URL).status_code, 401)
        self.client.force_login(self.member)
        res = self.client.get(URL)
        self.assertEqual((res.status_code, res.json()['error']['code']), (403, 'FORBIDDEN'))

    def test_empty(self):
        data = self.get()['data']
        self.assertEqual((data['sources'], data['failures']), ([], []))
        self.assertEqual([u['used'] for u in data['usage']], [0, 0])

    def test_last_run_per_source_and_problem_first(self):
        self.log('at_settle', NOW - timedelta(hours=3))
        self.log('at_settle', NOW - timedelta(hours=2), 'fail', error='timeout')
        self.log('asos', NOW - timedelta(hours=1))
        self.log('new_source', NOW - timedelta(hours=4))
        s = self.get()['data']['sources']
        self.assertEqual([(x['source'], x['status']) for x in s],
                         [('at_settle', 'fail'), ('asos', 'success'), ('new_source', 'success')])
        self.assertEqual(s[0]['started_at'], '2026-12-22T10:00:00+09:00')
        self.assertEqual(s[0]['last_success_at'], '2026-12-22T09:01:00+09:00')
        self.assertEqual(s[2]['label'], 'new_source')   # 이름을 정하지 않은 출처도 빠지지 않는다

    def test_last_run_is_latest_finished_not_started_or_inserted(self):
        nine = NOW - timedelta(hours=3)
        # 늦게 끝난 실패를 먼저 넣는다: 시작 순서로도, id 순서로도 고르면 틀린다
        long_fail = self.log('press', nine, 'fail', minutes=30)
        self.log('press', nine + timedelta(minutes=10), minutes=5)
        # 다른 출처의 실패: press보다 늦게 시작했지만 먼저 끝났다
        other = self.log('asos', nine + timedelta(minutes=20), 'fail', minutes=1)
        data = self.get()['data']
        self.assertEqual([(s['source'], s['status']) for s in data['sources']], [('press', 'fail'), ('asos', 'fail')])
        self.assertEqual([f['id'] for f in data['failures']], [long_fail.id, other.id])
        self.assertEqual(data['sources'][0]['last_success_at'], '2026-12-22T09:15:00+09:00')

    def test_same_finish_time_uses_larger_id(self):
        at = NOW - timedelta(hours=1)
        first = self.log('press', at, 'fail')
        self.log('asos', at)
        last = self.log('press', at, 'partial')
        self.log('holiday', at)
        data = self.get()['data']
        self.assertEqual([(s['source'], s['status']) for s in data['sources']],
                         [('press', 'partial'), ('holiday', 'success'), ('asos', 'success')])
        self.assertEqual([f['id'] for f in data['failures']], [last.id, first.id])

    def test_last_success_uses_start_when_not_finished(self):
        old, day = NOW - timedelta(days=2), NOW - timedelta(days=1)
        self.log('only', day, minutes=None)               # 끝난 시각이 없는 성공만
        self.log('then_fail', day, minutes=None)          # 그 뒤에 실패
        self.log('then_fail', NOW - timedelta(hours=1), 'fail')
        self.log('newer', old)                            # 끝난 시각이 있는 성공보다 나중
        self.log('newer', day, minutes=None)
        self.log('older', old, minutes=None)              # 끝난 시각이 있는 성공보다 먼저
        self.log('older', day)
        self.log('never', day, 'fail')
        got = {s['source']: (s['status'], s['last_success_at']) for s in self.get()['data']['sources']}
        self.assertEqual(got, {
            'only': ('success', '2026-12-21T12:00:00+09:00'),
            'then_fail': ('fail', '2026-12-21T12:00:00+09:00'),
            'newer': ('success', '2026-12-21T12:00:00+09:00'),
            'older': ('success', '2026-12-21T12:01:00+09:00'),
            'never': ('fail', None),
        })

    def test_logs_added_between_queries(self):
        """조회 도중 기록이 들어와도 출처별 값은 한 시점 기준이고, 다음 조회에서 새 기록이 보인다."""
        self.log('a', NOW - timedelta(hours=2), calls=1)
        self.log('b', NOW - timedelta(hours=3), calls=2)
        seen = []

        def add_before_second(execute, sql, params, many, context):
            if 'collect_log' in sql and sql.startswith('SELECT'):
                seen.append(sql)
                if len(seen) == 2:
                    self.log('c', NOW - timedelta(minutes=30), calls=30)          # 처음 보는 출처
                    self.log('a', NOW - timedelta(minutes=20), 'fail', calls=10)  # 이미 있던 출처
            return execute(sql, params, many, context)

        def rows(body):
            return [(s['source'], s['status'], s['calls_today'], s['last_success_at']) for s in body['data']['sources']]
        a_success, b_success = '2026-12-22T10:01:00+09:00', '2026-12-22T09:01:00+09:00'
        with connection.execute_wrapper(add_before_second):
            first = self.get()
        self.assertGreaterEqual(len(seen), 2)
        self.assertEqual(rows(first), [('a', 'success', 1, a_success), ('b', 'success', 2, b_success)])
        self.assertEqual(rows(self.get()), [('a', 'fail', 11, a_success),
                                            ('c', 'success', 30, '2026-12-22T11:31:00+09:00'),
                                            ('b', 'success', 2, b_success)])

    def test_query_count_does_not_grow_with_sources(self):
        def queries():
            with CaptureQueriesContext(connection) as c:
                self.get()
            return sum('collect_log' in q['sql'] for q in c.captured_queries)
        self.log('press', NOW)
        one = queries()
        for i in range(10):
            self.log(f's{i}', NOW, 'fail')
        self.assertEqual((one, queries()), (3, 3))

    def test_usage_counts_korean_day_and_shared_quota(self):
        midnight = datetime(2026, 12, 21, 15, 0, tzinfo=dt_timezone.utc)   # 한국 22일 00:00
        self.log('at_settle', midnight - timedelta(seconds=1), calls=1000)   # 어제
        self.log('at_settle', midnight, calls=20)
        self.log('producing_area', NOW, calls=3)   # 정산 API를 같이 쓴다
        self.log('at_auction', NOW, calls=7)
        self.assertEqual(self.get()['data']['usage'],
                         [{'label': 'aT 실시간 경매', 'used': 7, 'limit': 10000},
                          {'label': 'aT 정산', 'used': 23, 'limit': 10000}])

    def test_failures_recent_only_and_mask_keys(self):
        self.log('press', NOW - timedelta(days=8), 'fail', error='old')
        self.log('press', NOW - timedelta(hours=2), 'partial', error='some')
        self.log('asos', NOW - timedelta(hours=1), 'fail',
                 error='HTTP 500 https://x.kr/a?serviceKey=SECRET1&page=1 api_key=SECRET2 ' + 'x' * 600)
        body = self.get()
        self.assertEqual([f['source'] for f in body['data']['failures']], ['asos', 'press'])
        msg = body['data']['failures'][0]['error_msg']
        self.assertNotIn('SECRET', msg)
        self.assertIn('serviceKey=***&page=1', msg)
        self.assertEqual(len(msg), 500)
        self.assertEqual(body['meta']['failure_total'], 2)

    def test_failures_are_limited_but_total_is_not(self):
        for i in range(25):
            self.log('press', NOW - timedelta(minutes=i), 'fail', error='e')
        body = self.get()
        self.assertEqual((len(body['data']['failures']), body['meta']['failure_total']), (20, 25))


class ErrorTextTest(SimpleTestCase):
    """실패 사유에서 비밀 값 가리기. 값은 모두 가짜다."""

    def test_masks_secret_forms(self):
        for text, expected in [
            ('serviceKey=demo&page=1', 'serviceKey=***&page=1'),
            ('SERVICEKEY=demo%2Bab%3D%3D&page=1', 'SERVICEKEY=***&page=1'),
            ('api_key=demo end', 'api_key=*** end'),
            ('key=demo&x=1', 'key=***&x=1'),
            ('apiKey = demo end', 'apiKey = *** end'),
            ("{'apiKey': 'demo', 'page': 1}", "{'apiKey': ***, 'page': 1}"),
            ('{"serviceKey": "demo x", "page": 1}', '{"serviceKey": ***, "page": 1}'),
            ('{"key": "demo"}', '{"key": ***}'),
            ('"{\\"serviceKey\\": \\"demo\\", \\"page\\": 1}"', '"{\\"serviceKey\\": ***, \\"page\\": 1}"'),
            ('{"password": "demo\\"demo", "page": 1}', '{"password": ***, "page": 1}'),
            ("{'token': 'demo demo", "{'token': ***"),   # 저장하면서 잘려 따옴표가 닫히지 않음
            ('X-API-Key: demo', 'X-API-Key: ***'),
            ('Authorization: Bearer demo 401', 'Authorization: *** 401'),
            ('authorization: Basic ZGVtbw== x', 'authorization: *** x'),
            ("{'Authorization': 'Bearer demo', 'a': 1}", "{'Authorization': ***, 'a': 1}"),
            ('sent Bearer demo.demo.demo.demo', 'sent Bearer ***'),
            ('u=x?serviceKey%3Ddemo%252B%26page%3D1', 'u=x?serviceKey%3D***%26page%3D1'),
            ('serviceKey%253Ddemo%2526page', 'serviceKey%253D***%2526page'),
            ('%7B%22apiKey%22%3A%22demo%22%7D', '%7B%22apiKey%22%3A***%7D'),
            # key만 있는 이름
            ('key = demo', 'key = ***'),
            ('key: "demo tail"', 'key: ***'),
            ("Key: 'demo'", 'Key: ***'),
            # 인증 방식과 값이 떨어져 있거나, 모르는 인증 방식
            ('Authorization: Bearer "demo"', 'Authorization: ***'),
            ('aUTHORIZATION: bEARER "demo tail" 401', 'aUTHORIZATION: *** 401'),
            ('Authorization: Digest username="demo", response="tail"\nnext', 'Authorization: ***\nnext'),
            ("{'Authorization': b'Bearer demo', 'a': 1}", "{'Authorization': ***, 'a': 1}"),
            ('apiKey: Bearer demo', 'apiKey: ***'),
            ('APIKEY: Bearer "demo tail" end', 'APIKEY: *** end'),
            # URL 인코딩: 구분자는 이름 뒤의 기호와 같은 깊이로 인코딩된 것만
            ('Authorization%3A%20Bearer%20demo', 'Authorization%3A%20***'),
            ('%7B%22Authorization%22%3A%20%22Bearer%20demo%22%7D end', '%7B%22Authorization%22%3A%20*** end'),
            ('serviceKey%3Ddemo%2526tail%26page%3D1', 'serviceKey%3D***%26page%3D1'),
            ('SERVICEKEY%3ddemo%2526tail%26page%3d1', 'SERVICEKEY%3d***%26page%3d1'),
            ('serviceKey%253Ddemo%252526tail%2526page%253D1', 'serviceKey%253D***%2526page%253D1'),
            ('%7B%22apiKey%22%3A%22demo%26tail%22%7D', '%7B%22apiKey%22%3A***%7D'),
            ('%7B%27apiKey%27%3A+%27demo%26tail%27%2C+%27page%27%3A1%7D', '%7B%27apiKey%27%3A+***%2C+%27page%27%3A1%7D'),
            ('%7B%22apiKey%22:%22demo&tail%5C%22x%22%7D', '%7B%22apiKey%22:***%7D'),   # encodeURI는 : 와 & 를 그대로 둔다
            ('%2522apiKey%2522%253A%2522demo%2526tail%2522%257D', '%2522apiKey%2522%253A***%257D'),
        ]:
            with self.subTest(text):
                self.assertEqual(_error_text(text), expected)

    def test_masks_every_secret_in_one_message(self):
        got = _error_text("a?serviceKey=demo1&authKey=demo2 {'token': 'demo3'} Authorization: Bearer demo4\npassword = demo5")
        self.assertNotIn('demo', got)
        self.assertEqual(got.count('***'), 5)

    def test_leaves_no_part_when_secrets_are_mixed(self):
        """패턴을 차례로 적용한 뒤에도 앞·뒤 조각이 남지 않는다."""
        parts = ['serviceKey=HEAD%26TAIL&page=1', 'key = HEAD', "{'token': 'HEAD & TAIL'}", 'apiKey: Bearer "HEAD TAIL"',
                 'serviceKey%3DHEAD%2526TAIL%26page%3D1', '%7B%22apiKey%22%3A%22HEAD%26TAIL%22%7D',
                 'Authorization%3A%20Bearer%20HEAD', 'password=HEAD,token="HEAD TAIL"', 'Authorization: Bearer "HEAD TAIL"']
        for glue in (' ', '&', '\n', ', '):
            for text in (glue.join(parts), glue.join(reversed(parts))):
                with self.subTest(text):
                    self.assertNotRegex(_error_text(text), 'HEAD|TAIL')

    def test_masks_lists_and_objects(self):
        """비밀 이름의 값이 배열·객체면 통째로 가리고, 끝이 분명하면 뒤의 정상 값은 남긴다."""
        parsed = parse_qs('serviceKey=HEAD%2BTAIL&page=1')
        for text, expected in [
            ("{'serviceKey': ['HEAD+TAIL']}", "{'serviceKey': ***}"),
            ('{"serviceKey": ["HEAD+TAIL"]}', '{"serviceKey": ***}'),
            ('{"token":["HEAD","TAIL"]}', '{"token":***}'),
            ('{"token":["HEAD","TAIL"],"page":1}', '{"token":***,"page":1}'),
            ('apiKey=["HEAD","TAIL"]', 'apiKey=***'),
            ('APIKEY = ("HEAD", "TAIL") retry', 'APIKEY = *** retry'),
            ('key: ["HEAD TAIL"] retry', 'key: *** retry'),
            ('{"token": ["HEAD]TAIL"], "page": 1}', '{"token": ***, "page": 1}'),   # 문자열 안의 괄호는 끝이 아니다
            ('password=[HEAD]TAIL', 'password=***'),
            (str(parsed), "{'serviceKey': ***, 'page': ['1']}"),
            (json.dumps(parsed), '{"serviceKey": ***, "page": ["1"]}'),
            (json.dumps({'token': ['HEAD', 'TAIL'], 'page': 1}, indent=2), '{\n  "token": ***,\n  "page": 1\n}'),
            ("{'Authorization': ['Bearer HEAD', 'TAIL'], 'page': 1}", "{'Authorization': ***, 'page': 1}"),
            ("{'serviceKey': ['HEAD+TAIL'], 'token': 'HEAD TAIL'} apiKey=HEADTAIL&page=1",
             "{'serviceKey': ***, 'token': ***} apiKey=***&page=1"),
        ]:
            with self.subTest(text):
                self.assertEqual(_error_text(text), expected)

    def test_masks_rest_when_structure_is_unclear(self):
        """중첩됐거나, 잘렸거나, 이스케이프가 섞여 끝을 알 수 없으면 그 줄의 나머지까지 가린다."""
        nested = {'apiKey': {'value': ['HEAD', {'x': 'TAIL'}]}}
        for text in ['{"apiKey":{"value":"HEAD-TAIL"}}', '{"token":[{"value":"HEAD-TAIL"}]}',
                     "{'serviceKey': ['HEAD+TAIL", '{"token": ["HEAD", "TAIL"', '{"token": [',
                     json.dumps(nested), json.dumps(nested, indent=2), json.dumps(json.dumps(nested)),
                     repr(json.dumps({'token': ['HEAD" ] TAIL']})),
                     quote(json.dumps({'token': ['HEAD&TAIL']})), 'token%3D' + quote('["HEAD&TAIL"]')]:
            with self.subTest(text):
                got = _error_text(text + '\nnext line')
                self.assertNotRegex(got, 'HEAD|TAIL')
                self.assertIn('***', got)
                self.assertTrue(got.endswith('\nnext line'))   # 다음 줄의 오류는 남는다

    def test_masks_quoted_value_with_backslashes(self):
        # JSON을 repr로 찍으면 값 안의 따옴표가 \\\\" 가 된다. 닫는 따옴표로 보면 TAIL이 남는다
        for text in [repr(json.dumps({'apiKey': 'HEAD" TAIL'})), json.dumps({'apiKey': 'HEAD" TAIL'}),
                     r'apiKey = "HEAD\\" retry TAIL']:
            with self.subTest(text):
                self.assertNotRegex(_error_text(text), 'HEAD|TAIL')

    def test_keeps_ordinary_messages(self):
        for text in ["KeyError: 'item_id'", "Duplicate entry '1-2' for key 'collect_log.PRIMARY'",
                     'Duplicate key: 2026-12-21', 'HTTP 500 (3번 시도) https://x.kr/a?page=1&rows=10',
                     "Access denied for user 'farmit'@'%' (using password: YES)", 'Bearer token missing',
                     'unexpected token: EOF', "unexpected token: '}'", 'SERVICE KEY IS NOT REGISTERED ERROR.',
                     '하루 호출 한도 10000건에 닿아 멈춤', '토큰 만료: 다시 시도']:
            with self.subTest(text):
                self.assertEqual(_error_text(text), text)
        self.assertIsNone(_error_text(None))

    def test_masks_before_cutting(self):
        # 먼저 자르면 page가 사라진다
        self.assertEqual(_error_text('x' * 470 + ' serviceKey=' + 'D' * 100 + '&page=1'),
                         'x' * 470 + ' serviceKey=***&page=1')
        # 가린 결과가 500자에 걸친다
        self.assertEqual(_error_text('x' * 487 + ' serviceKey=demodemo'), 'x' * 487 + ' serviceKey=*')
        self.assertEqual(_error_text('x' * 600), 'x' * 500)

    def test_unexpected_token_exception_is_narrow(self):
        for value in ['HEAD-TAIL', 'EOF-HEAD-TAIL', 'EOF.HEAD.TAIL', 'EOFHEADTAIL', '" HEAD TAIL"', "'} HEAD TAIL'",
                      '["HEAD TAIL"]', '[ "HEAD", "TAIL" ]', '}HEADTAIL']:
            with self.subTest(value):
                self.assertEqual(_error_text(f'unexpected token: {value}'), 'unexpected token: ***')
        for value in ['EOF', 'EOF at line 3', "'}'", '"]" at line 3', '}', '=>']:
            with self.subTest(value):
                self.assertEqual(_error_text(f'unexpected token: {value}'), f'unexpected token: {value}')


class MakeAdminTest(TestCase):
    """manage.py make_admin (REQ-OPS-002)."""

    def setUp(self):
        self.user = User.objects.create_user('farmer01', password='pw12345678')
        UserProfile.objects.create(user=self.user, sido='충남', sigungu='천안시')

    def test_grant_then_login_then_revoke(self):
        call_command('make_admin', 'farmer01', stdout=StringIO())
        res = self.client.post('/api/auth/login', {'username': 'farmer01', 'password': 'pw12345678'},
                               content_type='application/json')
        self.assertEqual((res.status_code, res.json()['data']['is_staff']), (200, True))
        self.assertEqual(self.client.get(URL).status_code, 200)
        call_command('make_admin', 'farmer01', '--revoke', stdout=StringIO())
        self.assertEqual(self.client.get(URL).status_code, 403)   # 로그인해 있어도 바로 막힌다

    def reject(self, *args):
        """거절되고, 회원 정보가 하나도 바뀌지 않는다."""
        before = list(User.objects.order_by('id').values())
        with self.assertRaises(CommandError):
            call_command('make_admin', *args, stdout=StringIO())
        self.assertEqual(list(User.objects.order_by('id').values()), before)

    def test_changes_only_is_staff(self):
        before = User.objects.filter(username='farmer01').values().get()
        call_command('make_admin', 'farmer01', stdout=StringIO())
        self.assertEqual(User.objects.filter(username='farmer01').values().get(), {**before, 'is_staff': True})
        call_command('make_admin', 'farmer01', '--revoke', stdout=StringIO())
        self.assertEqual(User.objects.filter(username='farmer01').values().get(), before)

    def test_rejects_unknown_user(self):
        self.reject('nobody')
        self.reject('nobody', '--revoke')

    def test_rejects_superuser(self):
        root = User.objects.create_superuser('root01', password='pw12345678')
        UserProfile.objects.create(user=root, sido='충남', sigungu='천안시')
        self.reject('root01')
        self.reject('root01', '--revoke')

    def test_inactive_user_can_only_be_revoked(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.reject('farmer01')
        User.objects.filter(pk=self.user.pk).update(is_staff=True)
        call_command('make_admin', 'farmer01', '--revoke', stdout=StringIO())
        self.user.refresh_from_db()
        self.assertEqual((self.user.is_staff, self.user.is_active), (False, False))

    def test_rejects_user_without_profile(self):
        User.objects.create_user('noprofile', password='pw12345678')
        self.reject('noprofile')
