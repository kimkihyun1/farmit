"""커뮤니티 게시판 API (docs/api.md 2.12, REQ-COM-001~004)."""
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase

from .models import Comment, Post
from .views import author_name

URL = '/api/community/posts'


class AuthorNameTest(SimpleTestCase):
    def test_아이디_앞_일부만_남기고_가린다(self):
        User = get_user_model()
        self.assertEqual(author_name(User(username='plan_test')), 'pla******')
        self.assertEqual(author_name(User(username='abcd')), 'ab**')
        self.assertEqual(author_name(User(username='ab')), 'a*')
        self.assertEqual(author_name(User(username='a')), 'a*')   # 한 글자도 전부 드러내지 않는다
        self.assertEqual(author_name(User(username='admin', is_staff=True)), '운영자')


class CommunityApiTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user('farmer', password='pw12345678')
        cls.other = User.objects.create_user('other', password='pw12345678')
        cls.staff = User.objects.create_user('admin1', password='pw12345678', is_staff=True)

    def setUp(self):
        self.client = Client()
        self.client.force_login(self.user)

    def login(self, user):
        self.client = Client()
        self.client.force_login(user)

    def write(self, board='FREE', title='첫 글', content='안녕하세요'):
        return self.client.post(URL, {'board': board, 'title': title, 'content': content},
                                content_type='application/json')

    # 글 쓰기·보기 (REQ-COM-001)
    def test_글을_쓰면_201과_상세_모양(self):
        res = self.write(title='  사과 전정 질문  ')
        self.assertEqual(res.status_code, 201)
        d = res.json()['data']
        self.assertEqual(d['title'], '사과 전정 질문')   # 앞뒤 공백 제거
        self.assertEqual(d['author'], 'far***')
        self.assertTrue(d['is_mine'])
        self.assertFalse(d['can_answer'])
        self.assertIsNone(d['status'])
        self.assertEqual(d['comments'], [])

    def test_건의사항은_접수_상태로_시작한다(self):
        d = self.write(board='SUGGEST').json()['data']
        self.assertEqual((d['status'], d['status_label'], d['answer']), ('RECEIVED', '접수', None))

    def test_입력값이_틀리면_400(self):
        res = self.client.post(URL, {'board': 'QNA', 'title': ' ', 'content': 'x' * 5001},
                               content_type='application/json')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(set(res.json()['error']['details']), {'board', 'title', 'content'})

    def test_비회원은_쓰지_못하고_읽을_수는_있다(self):
        post_id = self.write().json()['data']['id']
        guest = Client()
        res = guest.post(URL, {'board': 'FREE', 'title': 'a', 'content': 'b'}, content_type='application/json')
        self.assertEqual(res.status_code, 401)
        self.assertEqual(guest.get(URL, {'board': 'FREE'}).json()['meta']['total'], 1)
        d = guest.get(f'{URL}/{post_id}').json()['data']
        self.assertEqual((d['is_mine'], d['can_delete']), (False, False))

    def test_목록은_게시판별_최신순_페이지와_댓글_수(self):
        first = self.write(title='하나').json()['data']['id']
        self.write(title='둘')
        self.write(board='SUGGEST', title='건의')
        Comment.objects.create(post_id=first, user=self.other, content='댓글')
        res = self.client.get(URL, {'board': 'FREE', 'size': 1, 'page': 2})
        body = res.json()
        self.assertEqual(body['meta'], {'page': 2, 'size': 1, 'total': 2})
        self.assertEqual([(p['title'], p['comment_count']) for p in body['data']], [('하나', 1)])
        self.assertEqual(self.client.get(URL, {'board': 'FREE', 'page': 9}).json()['data'], [])

    def test_목록_쿼리가_틀리면_400(self):
        for q in ({}, {'board': 'X'}, {'board': 'FREE', 'page': '0'}, {'board': 'FREE', 'size': '101'}):
            self.assertEqual(self.client.get(URL, q).status_code, 400, q)

    def test_없는_글은_404(self):
        self.assertEqual(self.client.get(f'{URL}/999').status_code, 404)

    # 수정·삭제 (REQ-COM-002)
    def test_내_글은_고치고_지울_수_있다(self):
        post_id = self.write().json()['data']['id']
        res = self.client.patch(f'{URL}/{post_id}', {'content': '고침', 'board': 'SUGGEST'},
                                content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual((res.json()['data']['content'], res.json()['data']['board']), ('고침', 'FREE'))
        self.assertEqual(self.client.delete(f'{URL}/{post_id}').status_code, 204)
        self.assertFalse(Post.objects.exists())

    def test_남의_글은_고치거나_지우면_403(self):
        post_id = self.write().json()['data']['id']
        self.login(self.other)
        self.assertEqual(self.client.patch(f'{URL}/{post_id}', {'title': 'x'},
                                           content_type='application/json').status_code, 403)
        self.assertEqual(self.client.delete(f'{URL}/{post_id}').status_code, 403)
        self.assertTrue(Post.objects.filter(pk=post_id).exists())

    def test_관리자는_남의_글을_지울_수만_있다(self):
        post_id = self.write().json()['data']['id']
        self.login(self.staff)
        self.assertTrue(self.client.get(f'{URL}/{post_id}').json()['data']['can_delete'])
        self.assertEqual(self.client.patch(f'{URL}/{post_id}', {'title': 'x'},
                                           content_type='application/json').status_code, 403)
        self.assertEqual(self.client.delete(f'{URL}/{post_id}').status_code, 204)

    # 댓글 (REQ-COM-003)
    def test_댓글을_쓰고_내_것만_지운다_글을_지우면_댓글도(self):
        post_id = self.write().json()['data']['id']
        self.login(self.other)
        res = self.client.post(f'{URL}/{post_id}/comments', {'content': '저도요'}, content_type='application/json')
        self.assertEqual(res.status_code, 201)
        cid = res.json()['data']['id']
        self.assertEqual(res.json()['data']['author'], 'ot***')
        self.login(self.user)
        self.assertEqual(self.client.delete(f'/api/community/comments/{cid}').status_code, 403)
        comments = self.client.get(f'{URL}/{post_id}').json()['data']['comments']
        self.assertEqual([(c['content'], c['is_mine']) for c in comments], [('저도요', False)])
        self.client.delete(f'{URL}/{post_id}')
        self.assertFalse(Comment.objects.exists())

    def test_댓글_오류(self):
        post_id = self.write().json()['data']['id']
        self.assertEqual(self.client.post(f'{URL}/{post_id}/comments', {'content': ''},
                                          content_type='application/json').status_code, 400)
        self.assertEqual(self.client.post(f'{URL}/999/comments', {'content': 'a'},
                                          content_type='application/json').status_code, 404)
        self.assertEqual(Client().post(f'{URL}/{post_id}/comments', {'content': 'a'},
                                       content_type='application/json').status_code, 401)
        self.assertEqual(self.client.delete('/api/community/comments/999').status_code, 404)

    # 건의사항 상태·답변 (REQ-COM-004)
    def test_관리자가_상태와_답변을_단다(self):
        post_id = self.write(board='SUGGEST').json()['data']['id']
        self.login(self.staff)
        res = self.client.patch(f'{URL}/{post_id}/answer', {'status': 'DONE', 'answer': '반영했습니다.'},
                                content_type='application/json')
        self.assertEqual(res.status_code, 200)
        d = res.json()['data']
        self.assertTrue(d['can_answer'])
        self.assertEqual((d['status_label'], d['answer']), ('반영', '반영했습니다.'))
        self.assertIsNotNone(d['answered_at'])
        row = self.client.get(URL, {'board': 'SUGGEST'}).json()['data'][0]
        self.assertEqual((row['status'], row['has_answer']), ('DONE', True))
        # 빈 답변이면 지운다
        d = self.client.patch(f'{URL}/{post_id}/answer', {'answer': ''}, content_type='application/json').json()['data']
        self.assertEqual((d['answer'], d['answered_at'], d['status']), (None, None, 'DONE'))

    def test_답변은_관리자만_건의사항에만(self):
        suggest = self.write(board='SUGGEST').json()['data']['id']
        free = self.write().json()['data']['id']
        body = {'status': 'DONE'}
        self.assertEqual(self.client.patch(f'{URL}/{suggest}/answer', body,
                                           content_type='application/json').status_code, 403)
        self.login(self.staff)
        self.assertEqual(self.client.patch(f'{URL}/{free}/answer', body,
                                           content_type='application/json').status_code, 400)
        self.assertEqual(self.client.patch(f'{URL}/{suggest}/answer', {},
                                           content_type='application/json').status_code, 400)
        self.assertEqual(self.client.patch(f'{URL}/{suggest}/answer', {'status': 'NOPE'},
                                           content_type='application/json').status_code, 400)
