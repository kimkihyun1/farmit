"""내 농사 API (K65: REQ-AGT-001, REQ-AGT-002)."""
from datetime import date
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase

from codes.models import Item
from farming.models import FarmSchedule

from . import roadmap
from .models import MyFarm

URL = '/api/farms'
TODAY = date(2026, 12, 11)   # 12월 중순 = 칸 34


def row(task, kind, sm, sp, em, ep):
    return {'task_name': task, 'kind': kind, 'period': '', 'start_month': sm, 'start_period': sp,
            'end_month': em, 'end_period': ep}


class RoadmapSplitTest(SimpleTestCase):
    def test_오늘이_기간_안이면_지금_아니면_가까운_순으로_앞으로(self):
        rows = [row('수확', '농작업', 9, '상', 10, '하'),
                row('전정', '농작업', 12, '상', 2, '하'),          # 해를 넘는 기간, 오늘 포함
                row('밑거름', '농작업', 2, '하', 3, '중'),
                row('휴면', '생육 단계', 11, '하', 3, '상'),
                row('개화', '생육 단계', 4, '중', 5, '상')]         # 앞으로의 생육 단계는 넣지 않는다
        now, upcoming = roadmap.split(rows, TODAY)
        self.assertEqual([e['task'] for e in now], ['전정', '휴면'])    # 농작업이 먼저
        self.assertEqual([(e['task'], e['slots_ahead']) for e in upcoming], [('밑거름', 7), ('수확', 26)])

    def test_기간의_첫_순과_마지막_순도_지금이다(self):
        rows = [row('가', '농작업', 12, '중', 12, '중'), row('나', '농작업', 11, '상', 12, '중'),
                row('다', '농작업', 12, '하', 1, '상')]
        now, upcoming = roadmap.split(rows, TODAY)
        self.assertEqual([e['task'] for e in now], ['나', '가'])
        self.assertEqual([(e['task'], e['slots_ahead']) for e in upcoming], [('다', 1)])


class FarmApiTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user('farmer', password='pw12345678')
        cls.other = User.objects.create_user('other', password='pw12345678')
        cls.apple = Item.objects.create(at_code='0601', name='사과', category='과실류', is_forecast=True)
        cls.cabbage = Item.objects.create(at_code='1101', name='배추', category='엽경채류')
        FarmSchedule.objects.create(item=cls.apple, task_name='전정', stage='생육과정(주요농작업)',
                                    start_month=12, start_period='상', end_month=2, end_period='하')
        FarmSchedule.objects.create(item=cls.apple, task_name='수확', stage='생육과정(주요농작업)',
                                    start_month=9, start_period='상', end_month=10, end_period='하')

    def setUp(self):
        self.client = Client()
        self.client.force_login(self.user)
        patcher = mock.patch('agent.views._today_kst', return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, **body):
        return self.client.post(URL, body, content_type='application/json')

    # --- REQ-AGT-001 ---
    def test_등록하면_201과_목록에_나타난다(self):
        res = self.post(item_id=self.apple.pk, stage='SELLING', expected_volume_kg=500)
        self.assertEqual(res.status_code, 201)
        data = res.json()['data']
        self.assertEqual((data['item_name'], data['stage'], data['stage_label'], data['expected_volume_kg'],
                          data['is_forecast']), ('사과', 'SELLING', '판매 중', 500.0, True))
        self.assertEqual([f['id'] for f in self.client.get(URL).json()['data']], [data['id']])

    def test_단계와_물량을_생략하면_재배_중과_null(self):
        data = self.post(item_id=self.cabbage.pk).json()['data']
        self.assertEqual((data['stage'], data['expected_volume_kg'], data['is_forecast']), ('GROWING', None, False))

    def test_같은_품목을_두_번_등록하면_409(self):
        self.post(item_id=self.apple.pk)
        res = self.post(item_id=self.apple.pk)
        self.assertEqual((res.status_code, res.json()['error']['code']), (409, 'CONFLICT'))

    def test_다섯_개를_넘으면_400(self):
        for i in range(5):
            MyFarm.objects.create(user=self.user, item=Item.objects.create(at_code=f'9{i}', name=f'품목{i}', category='기타'))
        res = self.post(item_id=self.apple.pk)
        self.assertEqual((res.status_code, res.json()['error']['code']), (400, 'VALIDATION_ERROR'))

    def test_잘못된_입력은_400(self):
        for body in ({}, {'item_id': 999999}, {'item_id': self.apple.pk, 'stage': 'X'},
                     {'item_id': self.apple.pk, 'expected_volume_kg': 0}):
            self.assertEqual(self.post(**body).status_code, 400, body)

    def test_수정은_단계와_물량만_바뀐다(self):
        farm = MyFarm.objects.create(user=self.user, item=self.apple, expected_volume_kg=100)
        res = self.client.patch(f'{URL}/{farm.pk}', {'stage': 'SELLING', 'item_id': self.cabbage.pk},
                                content_type='application/json')
        data = res.json()['data']
        self.assertEqual((res.status_code, data['stage'], data['item_id'], data['expected_volume_kg']),
                         (200, 'SELLING', self.apple.pk, 100.0))
        res = self.client.patch(f'{URL}/{farm.pk}', {'expected_volume_kg': None}, content_type='application/json')
        self.assertEqual((res.json()['data']['expected_volume_kg'], res.json()['data']['stage']), (None, 'SELLING'))

    def test_삭제하면_204(self):
        farm = MyFarm.objects.create(user=self.user, item=self.apple)
        self.assertEqual(self.client.delete(f'{URL}/{farm.pk}').status_code, 204)
        self.assertFalse(MyFarm.objects.exists())

    def test_남의_내_농사는_404이고_목록에_없다(self):
        farm = MyFarm.objects.create(user=self.other, item=self.apple)
        self.assertEqual(self.client.get(URL).json()['data'], [])
        for res in (self.client.patch(f'{URL}/{farm.pk}', {'stage': 'SELLING'}, content_type='application/json'),
                    self.client.delete(f'{URL}/{farm.pk}'), self.client.get(f'{URL}/{farm.pk}/roadmap')):
            self.assertEqual(res.status_code, 404)

    def test_로그인하지_않으면_401(self):
        self.assertEqual(Client().get(URL).status_code, 401)

    # --- REQ-AGT-002 ---
    def test_전체_일정은_지금과_앞으로를_나눈다(self):
        farm = MyFarm.objects.create(user=self.user, item=self.apple)
        body = self.client.get(f'{URL}/{farm.pk}/roadmap').json()
        data = body['data']
        self.assertTrue(data['available'])
        self.assertEqual(data['farm']['id'], farm.pk)
        self.assertEqual(data['now'], [{'task': '전정', 'kind': '농작업', 'period': '12월 상순~2월 하순'}])
        self.assertEqual(data['upcoming'], [{'task': '수확', 'kind': '농작업', 'period': '9월 상순~10월 하순',
                                             'slots_ahead': 26}])
        self.assertEqual(body['meta']['today'], '2026-12-11')

    def test_일정이_없는_품목은_available_false와_안내(self):
        farm = MyFarm.objects.create(user=self.user, item=self.cabbage)
        body = self.client.get(f'{URL}/{farm.pk}/roadmap').json()
        self.assertEqual((body['data']['available'], body['data']['now'], body['data']['upcoming']), (False, [], []))
        self.assertIn('message', body['meta'])
