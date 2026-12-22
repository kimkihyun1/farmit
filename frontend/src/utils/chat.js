// 채팅 화면(SCR-011)의 화면 밖 로직. 컴포넌트 없이 테스트할 수 있게 여기 둔다.

/** 질문 최대 글자 수 (채팅 화면·대시보드 입력창 공통) */
export const CHAT_MAX_LENGTH = 1000

/** 사진만 보냈을 때의 질문, 대화 기록에서 사진 질문 앞에 붙는 표시 (서버 chat/prompts.py와 같은 값, REQ-CHT-010) */
export const PHOTO_QUESTION = '사진의 증상을 진단해 주세요'
export const PHOTO_PREFIX = '[사진] '

/**
 * 다른 화면에서 채팅으로 질문을 넘길 때의 이동 위치. 채팅 화면은 ?q=로 질문 칸만 채우고, 보내기는 사용자가 누른다.
 * 공백뿐이면 null (이동하지 않는다).
 */
export function chatPrefillRoute(text) {
  const q = (text ?? '').trim().slice(0, CHAT_MAX_LENGTH)
  return q ? { name: 'chat', query: { q } } : null
}

/**
 * 홈 입력창의 "질문하기": 채팅 화면으로 가자마자 그 질문을 보낸다.
 * 표시(autoSend)는 주소가 아니라 history.state에 넣는다 → 주소를 복사·즐겨찾기해도 자동으로 보내지 않는다.
 */
export function chatAskRoute(text) {
  const to = chatPrefillRoute(text)
  return to && { ...to, state: { autoSend: true } }
}

/** 답변 하나의 처음 상태. 질문을 보내자마자 화면에 넣어 진행 상태를 바로 보여 준다 (REQ-CHT-006). */
export function newReply() {
  return {
    role: 'assistant',
    state: 'streaming', // streaming → done | error
    status: '질문을 보내는 중…', // 진행 상태 문구. 답변 조각이 오기 시작하면 지운다
    intentLabel: '',
    content: '',
    sources: [],
    error: '',
  }
}

/** SSE 이벤트 하나를 답변에 반영한다 (docs/api.md 2.7). session 이벤트는 화면이 직접 처리한다. */
export function applyChatEvent(reply, name, data) {
  if (name === 'status') reply.status = data.message
  else if (name === 'intent') reply.intentLabel = data.intent_label
  else if (name === 'delta') {
    reply.status = ''
    reply.content += data.text
  } else if (name === 'reset') reply.content = '' // 지금까지 그린 글은 버려진 글이다 (에이전트가 도구를 한 번 더 불렀다)
  else if (name === 'sources') reply.sources = data.sources
  else if (name === 'done') {
    // 화면은 조각으로 그린 글을 최종 answer(면책 문구 포함)로 바꿔 쓴다
    Object.assign(reply, {
      state: 'done',
      status: '',
      content: data.answer,
      sources: data.sources,
      intentLabel: data.intent_label,
    })
  } else if (name === 'error') failReply(reply, data.message)
}

export function failReply(reply, message) {
  // 그리던 글은 지운다: 끝까지 오지 않은 답은 서버가 확인·저장하지 않은 글이다
  Object.assign(reply, { state: 'error', status: '', content: '', sources: [], error: message || '답변을 만들지 못했습니다.' })
}

// ── 올린 사진 보관 (REQ-CHT-010) ─────────────────
// 서버는 사진을 저장하지 않는다. 대화를 다시 열 때도 사진이 보이게, 보낸 사진의 작은 사본을 이 브라우저(localStorage)에만 둔다.
// 열쇠는 "대화 id:그 대화의 몇 번째 사용자 질문(0부터)". 최근 30장만 두고, 로그아웃하면 지운다. 다른 기기·브라우저에서는 보이지 않는다.
const PHOTO_STORE_KEY = 'farmit.chatPhotos'
const PHOTO_STORE_MAX = 30

function readPhotoStore() {
  try {
    const list = JSON.parse(globalThis.localStorage?.getItem(PHOTO_STORE_KEY) ?? '[]')
    return Array.isArray(list) ? list : []
  } catch {
    return []
  }
}

function putPhoto(key, dataUrl) {
  const list = [...readPhotoStore().filter(([k]) => k !== key), [key, dataUrl]].slice(-PHOTO_STORE_MAX)
  // 저장 공간이 모자라면 오래된 사진부터 버리고 다시 넣는다
  while (list.length) {
    try {
      globalThis.localStorage?.setItem(PHOTO_STORE_KEY, JSON.stringify(list))
      return
    } catch {
      list.shift()
    }
  }
}

export function saveChatPhoto(sessionId, userIndex, dataUrl) {
  putPhoto(`${sessionId}:${userIndex}`, dataUrl)
}

// 사진을 줄이는 사이 대화를 지우거나 로그아웃·탈퇴하면 그 사진을 넣지 않아야 한다. 다른 탭에서 해도 마찬가지다.
// 그래서 보낼 때 빈 자리([열쇠, ''])를 먼저 만들고, 다 줄였을 때 자리가 남아 있어야만 채운다.
// 저장소는 탭끼리 함께 쓰므로 어느 탭에서 지우든 자리도 같이 없어진다 (탭 사이 알림이나 지운 대화 목록이 필요 없다).

/** 보내기 직전에 자리를 만들고 열쇠를 돌려준다. 새 대화는 아직 id가 없어 임시 열쇠를 쓴다 */
export function holdChatPhoto(sessionId, userIndex) {
  const key = `${sessionId ?? `new-${Date.now()}-${Math.random()}`}:${userIndex}`
  if (!readPhotoStore().some(([k]) => k === key)) putPhoto(key, '')
  return key
}

/** 새 대화의 id를 받으면 임시 열쇠를 바꾼다 → 그 대화를 지울 때 자리도 지워진다. 자리가 이미 없으면 그대로 둔다 */
export function nameHeldPhoto(key, sessionId, userIndex) {
  const named = `${sessionId}:${userIndex}`
  if (key === named || !readPhotoStore().some(([k]) => k === key)) return key
  dropHeldPhoto(key)
  putPhoto(named, '')
  return named
}

/** 자리가 남아 있을 때만 사진을 넣는다 */
export function fillHeldPhoto(key, dataUrl) {
  if (readPhotoStore().some(([k]) => k === key)) putPhoto(key, dataUrl)
}

/** 질문이 저장되지 않았거나 사진을 줄이지 못했으면 빈 자리를 치운다 */
export function dropHeldPhoto(key) {
  removePhotos(([k, dataUrl]) => k === key && !dataUrl)
}

export function loadChatPhoto(sessionId, userIndex) {
  return readPhotoStore().find(([k]) => k === `${sessionId}:${userIndex}`)?.[1] ?? ''
}

/** 대화를 지우면 이 브라우저에 둔 그 대화의 사진도 지운다 */
export function removeChatPhotos(sessionId) {
  removePhotos(([k]) => k.startsWith(`${sessionId}:`))
}

function removePhotos(match) {
  const list = readPhotoStore().filter((entry) => !match(entry))
  try {
    globalThis.localStorage?.setItem(PHOTO_STORE_KEY, JSON.stringify(list))
  } catch {
    // 저장소를 못 쓰는 브라우저: 넣은 것도 없다
  }
}

export function clearChatPhotos() {
  try {
    globalThis.localStorage?.removeItem(PHOTO_STORE_KEY)
  } catch {
    // 저장소를 못 쓰는 브라우저: 넣은 것도 없다
  }
}

/** 저장된 대화(GET /api/chat/sessions/{id}의 messages)를 화면 메시지 모양으로 바꾼다. sessionId를 주면 이 브라우저에 둔 사진을 붙인다. */
export function toViewMessages(messages, sessionId = null) {
  let userIndex = -1
  const photoOf = (m) => {
    userIndex += 1
    const image = sessionId && m.content.startsWith(PHOTO_PREFIX) ? loadChatPhoto(sessionId, userIndex) : ''
    return image ? { image } : {}
  }
  return messages.map((m) =>
    m.role === 'user'
      ? { role: 'user', content: m.content, ...photoOf(m) }
      : { ...newReply(), state: 'done', status: '', content: m.content, intentLabel: m.intent_label ?? '', sources: m.sources ?? [] },
  )
}

/** 답변 글의 "[근거 3]" 표시를 나눈다 → 화면이 v-html 없이 번호 배지로 그린다. */
export function splitCitations(text) {
  const parts = []
  const re = /\[근거 (\d+)\]/g
  let last = 0
  let m
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parts.push({ type: 'text', value: text.slice(last, m.index) })
    parts.push({ type: 'cite', n: Number(m[1]) })
    last = re.lastIndex
  }
  if (last < text.length) parts.push({ type: 'text', value: text.slice(last) })
  return parts
}

// 소제목 줄: 짧고(20자 이하) 목록·근거 표시가 아니고 문장 부호로 끝나지 않으며, 다음 줄이 "- " 목록인 줄
// (판매 상담의 "추천 날짜", "주별 순위", "알아 두세요" 같은 줄)
function isHeading(line, next) {
  const t = line.trim()
  return (
    t.length > 0 && t.length <= 20 && !t.startsWith('-') && !t.includes('[근거') &&
    !/[.!?:,)]$/.test(t) && next !== undefined && next.trimStart().startsWith('- ')
  )
}

/** splitCitations + 소제목 줄은 { type: 'heading' } 으로 → 화면이 굵게 그린다 (v-html 없이). */
export function splitAnswer(text) {
  const lines = text.split('\n')
  const parts = []
  lines.forEach((line, i) => {
    if (isHeading(line, lines[i + 1])) parts.push({ type: 'heading', value: line })
    else parts.push(...splitCitations(line))
    if (i < lines.length - 1) parts.push({ type: 'text', value: '\n' })
  })
  return parts
}
