import { onScopeDispose, reactive, ref, watch } from 'vue'
import { fieldErrors } from '@/api/interceptors'
import { boardRoute, latestOnly } from '@/utils/community'

/**
 * SCR-022 글 쓰기·수정의 상태와 요청 (CommunityWriteView가 쓴다. 테스트가 응답 순서를 정해 부를 수 있게 화면에서 뺐다).
 * props: { board, id } (id가 null이면 새 글) · api: { fetchPost, createPost, updatePost } · router: replace·push
 *
 * 게시판·글 번호가 바뀔 때마다 새 화면 번호표를 받고 상태를 모두 처음으로 돌린다 (Codex 2차 리뷰 C2-1·C2-3).
 * 앞 화면의 늦은 조회·저장 응답은 새 화면의 입력·로딩·오류·이동을 바꾸지 않는다.
 */
export function useWritePage(props, { api, router }) {
  const form = reactive({ title: '', content: '' })
  const errors = ref({})
  const message = ref('')
  const loading = ref(false)
  const saving = ref(false)
  const blocked = ref('') // 수정할 수 없는 글일 때 안내

  const nextScreen = latestOnly()
  let onScreen = () => false
  // 화면(부품)이 닫히면 번호표를 한 번 더 넘겨, 진행 중인 조회·저장의 늦은 응답이 화면을 옮기지 않게 한다 (3차 리뷰 C3-1)
  onScopeDispose(() => nextScreen())

  watch(
    () => [props.board, props.id],
    async ([board, id]) => {
      const alive = nextScreen()
      onScreen = alive
      form.title = ''
      form.content = ''
      errors.value = {}
      message.value = ''
      blocked.value = ''
      saving.value = false
      loading.value = false // 수정 글을 읽는 중에 새 글쓰기로 오면 로딩이 남던 문제 (C2-3)
      if (id == null) return
      loading.value = true
      try {
        const post = await api.fetchPost(id)
        if (!alive()) return
        if (post.board !== board) {
          // 다른 게시판의 수정 주소로 들어오면 그 글의 게시판 수정 주소로 바꾼다 (리뷰 C-7, 상세 화면과 같은 방식)
          router.replace({ name: boardRoute(post.board, 'edit'), params: { id: post.id } })
          return
        }
        if (!post.is_mine) blocked.value = '내가 쓴 글만 고칠 수 있습니다.'
        form.title = post.title
        form.content = post.content
      } catch (e) {
        if (!alive()) return
        blocked.value = e.apiError?.status === 404 ? '없는 글입니다.' : '글을 불러오지 못했습니다.'
      } finally {
        if (alive()) loading.value = false
      }
    },
    { immediate: true },
  )

  async function save() {
    const alive = onScreen
    errors.value = {}
    message.value = ''
    if (!form.title.trim()) errors.value.title = ['제목을 입력해 주세요.']
    if (!form.content.trim()) errors.value.content = ['내용을 입력해 주세요.']
    if (Object.keys(errors.value).length) return
    saving.value = true
    try {
      const body = { title: form.title, content: form.content }
      const post = props.id != null ? await api.updatePost(props.id, body) : await api.createPost({ ...body, board: props.board })
      // 다른 화면으로 옮겼으면 끌고 가지 않는다. replace: 저장 뒤 뒤로 가기로 입력 화면에 돌아오지 않게
      if (alive()) router.replace({ name: boardRoute(post.board, 'post'), params: { id: post.id } })
    } catch (e) {
      if (!alive()) return
      errors.value = fieldErrors(e)
      if (!Object.keys(errors.value).length) {
        message.value = e.apiError?.status < 500 && e.apiError?.message ? e.apiError.message : '저장하지 못했습니다.'
      }
    } finally {
      if (alive()) saving.value = false
    }
  }

  function cancel() {
    if (props.id != null) router.push({ name: boardRoute(props.board, 'post'), params: { id: props.id } })
    else router.push({ name: boardRoute(props.board) })
  }

  return { form, errors, message, loading, saving, blocked, save, cancel }
}
