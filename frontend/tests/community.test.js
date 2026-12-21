import { describe, expect, it } from 'vitest'
import { BOARD_LIST, statusClass } from '@/constants/community'
import { boardRoute, isEdited, latestOnly, pageCount, pageFromQuery, pageWindow } from '@/utils/community'

describe('커뮤니티 (SCR-020~022)', () => {
  it('게시판은 자유·건의사항 두 개, 서버 값과 주소', () => {
    expect(BOARD_LIST.map((b) => [b.code, b.slug])).toEqual([
      ['FREE', 'free'],
      ['SUGGEST', 'suggest'],
    ])
    expect(boardRoute('FREE')).toBe('community-free')
    expect(boardRoute('SUGGEST', 'post')).toBe('community-suggest-post')
  })

  it('쪽 수는 글이 없어도 1쪽', () => {
    expect(pageCount(0, 20)).toBe(1)
    expect(pageCount(20, 20)).toBe(1)
    expect(pageCount(21, 20)).toBe(2)
  })

  it('쪽 번호 버튼은 지금 쪽 앞뒤로 2개씩, 끝에서는 안쪽으로 채운다', () => {
    expect(pageWindow(1, 3)).toEqual([1, 2, 3])
    expect(pageWindow(1, 10)).toEqual([1, 2, 3, 4, 5])
    expect(pageWindow(6, 10)).toEqual([4, 5, 6, 7, 8])
    expect(pageWindow(10, 10)).toEqual([6, 7, 8, 9, 10])
  })

  it('주소의 쪽 번호가 잘못되면 1쪽', () => {
    expect(pageFromQuery('3')).toBe(3)
    for (const v of [undefined, '', '0', '-1', '1.5', 'abc']) expect(pageFromQuery(v)).toBe(1)
  })

  it('수정됨은 서버가 원문 수정 시각(edited_at)을 줄 때만 (답변으로 updated_at만 바뀐 글은 아님)', () => {
    const created_at = '2026-12-21T10:00:00+09:00'
    expect(isEdited({ created_at, updated_at: '2026-12-21T11:00:00+09:00', edited_at: null })).toBe(false)
    expect(isEdited({ created_at, updated_at: created_at, edited_at: '2026-12-21T10:00:20+09:00' })).toBe(true)
  })

  it('늦게 온 지난 요청은 반영하지 않는다', () => {
    const next = latestOnly()
    const first = next()
    expect(first()).toBe(true)
    const second = next()
    expect([first(), second()]).toEqual([false, true])
  })

  it('반영 상태만 강조 배지', () => {
    expect(statusClass('DONE')).toBe('badge badge--primary')
    expect(statusClass('RECEIVED')).toBe('badge')
  })
})
