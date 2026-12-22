import { createRenderer } from 'vue'

// 새 패키지(jsdom) 없이 실제 템플릿을 그리고 이벤트를 보내기 위한 작은 DOM 흉내. 필요한 만큼만 있다.
class Node {
  constructor(tag, text = '') {
    Object.assign(this, { tag, text, props: {}, children: [], parent: null })
  }
  // v-model이 붙은 입력칸도 그려지게만 한다 (입력 이벤트는 흉내 내지 않는다)
  addEventListener() {}
  getRootNode() {
    return {} // 포커스된 칸 없음 (activeElement)
  }
  get options() {
    return this.children.filter((c) => c.tag === 'option')
  }
  get textContent() {
    return this.text + this.children.map((c) => c.textContent).join('')
  }
  // 안쪽에서 조건에 맞는 요소들
  all(match) {
    return this.children.flatMap((c) => [...(match(c) ? [c] : []), ...c.all(match)])
  }
  contains(node) {
    return node === this || this.children.some((c) => c.contains(node))
  }
}

function detach(node) {
  if (!node.parent) return
  node.parent.children = node.parent.children.filter((c) => c !== node)
  node.parent = null
}

const { createApp } = createRenderer({
  createElement: (tag) => new Node(tag),
  createText: (text) => new Node('#text', text),
  createComment: () => new Node('#comment'),
  setText: (node, text) => (node.text = text),
  setElementText: (node, text) => {
    node.children = []
    node.text = text
  },
  insert(node, parent, anchor) {
    detach(node)
    node.parent = parent
    const at = anchor ? parent.children.indexOf(anchor) : -1
    parent.children.splice(at < 0 ? parent.children.length : at, 0, node)
  },
  remove: detach,
  parentNode: (node) => node.parent,
  nextSibling: (node) => node.parent?.children[node.parent.children.indexOf(node) + 1] ?? null,
  patchProp(node, key, _, value) {
    node.props[key] = value
    if (key === 'value') node.value = value
  },
})

/** 컴포넌트를 그려 { app, root }를 돌려준다. setup(app)에서 pinia·router 등을 붙인다. */
export function mount(component, props, setup) {
  const root = new Node('root')
  const app = createApp(component, props)
  setup(app)
  app.mount(root)
  return { app, root }
}

/** 화면에 걸린 이벤트 처리기를 부른다. 걸려 있지 않으면 실패한다 (템플릿 연결 누락을 잡는다). */
export function fire(node, type) {
  if (!node) throw new Error(`${type}을 보낼 요소가 없습니다.`)
  const handler = node.props[`on${type[0].toUpperCase()}${type.slice(1)}`]
  if (!handler) throw new Error(`<${node.tag}>에 ${type} 처리기가 없습니다.`)
  for (const fn of [handler].flat()) fn({ type, target: node, currentTarget: node, preventDefault() {}, stopPropagation() {} })
}
