import { describe, expect, it } from 'vitest'
import { BOARD_LIST, statusClass } from '@/constants/community'
import { boardRoute, isEdited, pageCount, pageFromQuery, pageWindow } from '@/utils/community'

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

  it('저장 시각이 1분 이상 차이 나야 수정됨', () => {
    const created_at = '2026-12-21T10:00:00+09:00'
    expect(isEdited({ created_at, updated_at: '2026-12-21T10:00:00.300+09:00' })).toBe(false)
    expect(isEdited({ created_at, updated_at: '2026-12-21T10:05:00+09:00' })).toBe(true)
  })

  it('반영 상태만 강조 배지', () => {
    expect(statusClass('DONE')).toBe('badge badge--primary')
    expect(statusClass('RECEIVED')).toBe('badge')
  })
})
