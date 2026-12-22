import { onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

/**
 * 관리자 화면(SCR-023·024)의 요청 처리. 라우터 가드는 들어올 때만 막으므로, 보는 중에 관리자에서 해제된 경우를 맡는다.
 * @param {() => void} clear 화면에 남은 관리자용 정보를 지운다
 */
export function useStaffOnly(clear) {
  const auth = useAuthStore()
  const router = useRouter()

  let left = false
  onBeforeUnmount(() => (left = true))

  /**
   * 요청을 보내기 직전에 부른다. 돌려준 함수는 그 뒤로 화면을 떠나지 않았고 로그인한 계정도 그대로면 true다.
   * false면 늦게 온 응답이므로 화면·로그인 상태를 바꾸지 않고 버린다.
   */
  function track() {
    const session = auth.session
    return () => !left && auth.session === session
  }

  // 요청 여러 개가 함께 403이면 확인하는 중인 것을 같이 쓴다.
  // 따로 확인하면 먼저 보낸 확인이 늦게 실패해, 나중 확인이 알아낸 관리자 여부를 되돌릴 수 있다.
  let checking = null
  function confirmStaff(isCurrent) {
    if (checking?.session === auth.session) return checking.result
    const mine = { session: auth.session, result: leaveAsMember(isCurrent) }
    checking = mine
    return mine.result.finally(() => {
      if (checking === mine) checking = null // 다음 403은 새로 확인한다
    })
  }

  // 관리자에서 해제됨(403): 내 정보를 다시 받아 관리자 메뉴를 없애고 안내 화면으로 보낸다. 보냈으면 true
  async function leaveAsMember(isCurrent) {
    if (!auth.user) return false
    try {
      await auth.fetchMe()
    } catch {
      // 내 정보를 못 받아도 서버가 관리자가 아니라고 했으므로 메뉴는 없앤다
      if (isCurrent() && auth.user) auth.setUser({ ...auth.user, is_staff: false })
    }
    // 기다리는 사이 떠났거나 로그아웃했으면 보내지 않는다. 로그인 화면으로 옮기는 중일 수 있다 (화면 파일을 받는 동안은 left가 아직 false다)
    if (!isCurrent() || !auth.user || auth.user.is_staff) return false
    // 옮기는 것까지 기다려, 그 사이 온 403이 또 옮기지 않게 한다. 안내 화면을 받지 못했으면 이 화면에 오류를 안내한다
    return router.replace({ name: 'error', params: { kind: 'staff-only' } }).then(() => true, () => false)
  }

  /** 401·403 처리. isCurrent()가 true일 때만 부른다. 안내 화면으로 보냈으면 true, 아니면 화면이 오류를 안내한다 */
  async function handleDenied(e, isCurrent) {
    const { status, code } = e.apiError ?? {}
    // 더는 볼 권한이 없으므로 앞서 받은 정보도 지운다. 401은 인터셉터가 로그인 화면으로 보낸다
    if (status === 401 || code === 'FORBIDDEN') clear()
    return code === 'FORBIDDEN' && confirmStaff(isCurrent)
  }

  return { track, handleDenied }
}
