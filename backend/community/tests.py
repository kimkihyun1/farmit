"""커뮤니티 게시판 API (docs/api.md 2.12, REQ-COM-001~004)."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from . import views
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


class CommunityBase(TestCase):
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


class CommunityApiTest(CommunityBase):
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


class ReviewFixTest(CommunityBase):
    """Codex 리뷰 C(2026-12-21) 지적 회귀 테스트. 번호는 리뷰 지적 번호."""

    def json_patch(self, url, body):
        return self.client.patch(url, body, content_type='application/json')

    def err(self, res):
        return res.status_code, res.json()['error']['code']

    # C-1 글 수정과 관리자 답변이 겹쳐도 양쪽이 남는다
    def test_C1_읽은_뒤_관리자가_답한_글을_글쓴이가_고쳐도_답변이_남는다(self):
        post_id = self.write(board='SUGGEST').json()['data']['id']
        stale = views._get_post(post_id)                         # 글쓴이 요청이 글을 읽은 시점
        staff = Client()
        staff.force_login(self.staff)
        staff.patch(f'{URL}/{post_id}/answer', {'status': 'DONE', 'answer': '반영했습니다'}, content_type='application/json')
        real = views._get_post
        calls = []

        def first_stale(pk):
            calls.append(pk)
            return stale if len(calls) == 1 else real(pk)
        with mock.patch('community.views._get_post', side_effect=first_stale):
            res = self.json_patch(f'{URL}/{post_id}', {'content': '고친 본문'})
        d = res.json()['data']
        self.assertEqual((d['content'], d['status'], d['answer']), ('고친 본문', 'DONE', '반영했습니다'))
        # 반대로: 관리자가 읽은 뒤 글쓴이가 고쳐도 본문이 남는다
        stale = views._get_post(post_id)
        self.json_patch(f'{URL}/{post_id}', {'title': '새 제목'})
        calls.clear()
        with mock.patch('community.views._get_post', side_effect=first_stale):
            d = staff.patch(f'{URL}/{post_id}/answer', {'answer': '다시 답함'}, content_type='application/json').json()['data']
        self.assertEqual((d['title'], d['content'], d['answer']), ('새 제목', '고친 본문', '다시 답함'))

    def test_C1_읽은_뒤_지워진_글을_고치거나_답하면_404(self):
        post_id = self.write(board='SUGGEST').json()['data']['id']
        stale = views._get_post(post_id)
        Post.objects.filter(pk=post_id).delete()
        with mock.patch('community.views._get_post', return_value=stale):
            self.assertEqual(self.json_patch(f'{URL}/{post_id}', {'title': 'x'}).status_code, 404)
            self.login(self.staff)
            self.assertEqual(self.json_patch(f'{URL}/{post_id}/answer', {'status': 'DONE'}).status_code, 404)
            self.assertEqual(self.client.post(f'{URL}/{post_id}/comments', {'content': 'a'},
                                              content_type='application/json').status_code, 404)

    # C-2 관리 화면에 올리지 않는다
    def test_C2_관리_화면에_커뮤니티_모델이_없다(self):
        from django.contrib import admin
        self.assertFalse(admin.site.is_registered(Post))
        self.assertFalse(admin.site.is_registered(Comment))
        superuser = get_user_model().objects.create_superuser('root', password='pw12345678')
        c = Client()
        c.force_login(superuser)
        self.assertEqual(c.get('/admin/community/post/').status_code, 404)

    # C-3 수정됨은 글쓴이가 원문을 바꿨을 때만
    def test_C3_수정됨은_원문을_바꿨을_때만(self):
        post_id = self.write(board='SUGGEST').json()['data']['id']
        url = f'{URL}/{post_id}'
        self.assertIsNone(self.client.get(url).json()['data']['edited_at'])          # 쓴 직후
        self.json_patch(url, {'title': '첫 글', 'content': '안녕하세요'})               # 같은 내용 다시 저장
        self.assertIsNone(self.client.get(url).json()['data']['edited_at'])
        staff = Client()
        staff.force_login(self.staff)
        staff.patch(f'{url}/answer', {'status': 'REVIEWING', 'answer': '보는 중'}, content_type='application/json')
        self.assertIsNone(self.client.get(url).json()['data']['edited_at'])          # 관리자 답변은 수정이 아니다
        self.json_patch(url, {'content': '바로 고침'})                                  # 쓴 직후 고쳐도
        self.assertIsNotNone(self.client.get(url).json()['data']['edited_at'])

    # C-5 바꿀 것이 없는 PATCH
    def test_C5_빈_PATCH와_못_바꾸는_필드만_보내면_400(self):
        post_id = self.write().json()['data']['id']
        url = f'{URL}/{post_id}'
        for body in ({}, {'board': 'SUGGEST'}, {'status': 'DONE'}, {'user': self.other.id, 'answer': 'x'}):
            self.assertEqual(self.err(self.json_patch(url, body)), (400, 'VALIDATION_ERROR'), body)
        self.assertEqual(self.json_patch(url, {'title': '제목만'}).status_code, 200)
        self.assertEqual(self.json_patch(url, {'content': '본문만', 'status': 'DONE', 'board': 'SUGGEST'}).status_code, 200)
        p = Post.objects.get(pk=post_id)
        self.assertEqual((p.title, p.content, p.board, p.status, p.answer, p.user_id),
                         ('제목만', '본문만', 'FREE', None, None, self.user.id))

    # C-6 권한·오류 코드
    def test_C6_비회원_쓰기는_401(self):
        post_id = self.write(board='SUGGEST').json()['data']['id']
        cid = self.client.post(f'{URL}/{post_id}/comments', {'content': 'a'}, content_type='application/json').json()['data']['id']
        guest = Client()
        for res in (guest.patch(f'{URL}/{post_id}', {'title': 'x'}, content_type='application/json'),
                    guest.delete(f'{URL}/{post_id}'),
                    guest.delete(f'/api/community/comments/{cid}'),
                    guest.patch(f'{URL}/{post_id}/answer', {'status': 'DONE'}, content_type='application/json')):
            self.assertEqual(self.err(res), (401, 'NOT_AUTHENTICATED'))

    def test_C6_댓글_삭제_권한과_목록_댓글_수(self):
        post_id = self.write().json()['data']['id']
        mine = self.client.post(f'{URL}/{post_id}/comments', {'content': '내 댓글'}, content_type='application/json').json()['data']['id']
        self.login(self.other)
        theirs = self.client.post(f'{URL}/{post_id}/comments', {'content': '남 댓글'}, content_type='application/json').json()['data']['id']
        self.assertEqual(self.err(self.client.delete(f'/api/community/comments/{mine}')), (403, 'FORBIDDEN'))
        self.assertEqual(self.client.get(URL, {'board': 'FREE'}).json()['data'][0]['comment_count'], 2)
        self.assertEqual(self.client.delete(f'/api/community/comments/{theirs}').status_code, 204)    # 내 댓글
        self.assertEqual(self.client.get(URL, {'board': 'FREE'}).json()['data'][0]['comment_count'], 1)
        self.login(self.staff)
        self.assertEqual(self.client.delete(f'/api/community/comments/{mine}').status_code, 204)      # 관리자: 남의 댓글
        self.assertFalse(Comment.objects.exists())
        self.assertEqual(self.err(self.client.patch(f'/api/community/comments/{mine}', {'content': 'x'},
                                                    content_type='application/json')), (405, 'METHOD_NOT_ALLOWED'))

    def test_C6_CSRF_토큰이_없으면_403(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.user)
        res = c.post(URL, {'board': 'FREE', 'title': 'a', 'content': 'b'}, content_type='application/json')
        self.assertEqual(self.err(res), (403, 'CSRF_FAILED'))

    def test_C6_입력_길이_경계와_공백(self):
        ok_post = self.write(title='가' * 100, content='나' * 5000)
        self.assertEqual(ok_post.status_code, 201)
        post_id = ok_post.json()['data']['id']
        for title, content in (('가' * 101, 'b'), ('a', '나' * 5001), ('   ', 'b'), ('a', '  \n ')):
            self.assertEqual(self.write(title=title, content=content).status_code, 400, (len(title), len(content)))
        comments = f'{URL}/{post_id}/comments'
        self.assertEqual(self.client.post(comments, {'content': '다' * 1000}, content_type='application/json').status_code, 201)
        for content in ('다' * 1001, '   '):
            self.assertEqual(self.client.post(comments, {'content': content}, content_type='application/json').status_code, 400)
        sug = self.write(board='SUGGEST').json()['data']['id']
        self.login(self.staff)
        answer = f'{URL}/{sug}/answer'
        self.assertEqual(self.json_patch(answer, {'answer': '라' * 2000}).status_code, 200)
        self.assertEqual(self.json_patch(answer, {'answer': '라' * 2001}).status_code, 400)
        self.assertIsNone(self.json_patch(answer, {'answer': ''}).json()['data']['answer'])          # 빈 답변 = 지우기

    def test_C6_목록_쿼리_수는_글_수와_상관없다(self):
        def count():
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(URL, {'board': 'FREE'}).status_code, 200)
            return len(ctx)
        post_id = self.write().json()['data']['id']
        Comment.objects.create(post_id=post_id, user=self.other, content='c')
        one = count()
        for n in range(19):
            pid = self.write(title=f'글 {n}').json()['data']['id']
            Comment.objects.create(post_id=pid, user=self.other, content='c')
        self.assertEqual(self.client.get(URL, {'board': 'FREE'}).json()['meta']['total'], 20)
        self.assertEqual(count(), one)


class ReviewFix2Test(CommunityBase):
    """Codex 2차 리뷰 C(2026-12-21): 저장 뒤 다시 읽을 때 그사이 글이 지워졌으면 500이 아니라 404."""

    def gone_after_update(self, post_id):
        """첫 조회(권한 확인)는 진짜 글, 저장 뒤 다시 읽을 때는 그사이 지워진 것처럼 None"""
        first = views._get_post(post_id)
        return mock.patch('community.views._get_post', side_effect=[first, None])

    def err(self, res):
        return res.status_code, res.json()['error']['code']

    def test_글_수정_뒤_다시_읽을_때_지워졌으면_404(self):
        post_id = self.write().json()['data']['id']
        url = f'{URL}/{post_id}'
        with self.gone_after_update(post_id):
            self.assertEqual(self.err(self.client.patch(url, {'title': '새 제목'}, content_type='application/json')),
                             (404, 'NOT_FOUND'))
        with self.gone_after_update(post_id):     # 같은 내용이라 UPDATE를 건너뛴 경우
            self.assertEqual(self.err(self.client.patch(url, {'title': '새 제목'}, content_type='application/json')),
                             (404, 'NOT_FOUND'))

    def test_관리자_답변_뒤_다시_읽을_때_지워졌으면_404(self):
        post_id = self.write(board='SUGGEST').json()['data']['id']
        self.login(self.staff)
        with self.gone_after_update(post_id):
            res = self.client.patch(f'{URL}/{post_id}/answer', {'status': 'DONE'}, content_type='application/json')
        self.assertEqual(self.err(res), (404, 'NOT_FOUND'))
