import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createServer } from 'vite'
import { createPinia } from 'pinia'

test('late A load and stale A composer cannot affect B', async () => {
  const vite = await createServer({ server: { middlewareMode: true, hmr: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] } })
  try {
    const { useChatStore } = await vite.ssrLoadModule('/src/stores/chat.js')
    const { chatApi } = await vite.ssrLoadModule('/src/api/chat.js')
    const store = useChatStore(createPinia())
    const resolves = {}; const replies = []
    chatApi.getMessages = uid => new Promise(r => { resolves[uid] = r })
    chatApi.markRead = async () => {}
    chatApi.reply = async (...args) => { replies.push(args); return { id: 3 } }
    chatApi.listConversations = async () => []
    const a = store.openConversation(1); const b = store.openConversation(2)
    const fileA = new Blob(['private A']); await store.sendReply(2, 'loading', null)
    resolves[2]([{ id: 2 }]); await b; resolves[1]([{ id: 1 }]); await a
    assert.deepEqual(store.messages.map(m => m.id), [2]); assert.equal(store.activeUid, 2)
    await store.sendReply(1, 'private A', fileA); assert.deepEqual(replies, [])
    await store.sendReply(2, 'B', null); assert.deepEqual(replies, [[2, { text: 'B', file: null }]])
    store.stopAllPolling()
    const view = await readFile(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
    assert.match(view, /<ChatComposer[^>]*:key="activeUid"[^>]*:uid="activeUid"/)
  } finally { await vite.close() }
})
