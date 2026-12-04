import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'
import { createPinia } from 'pinia'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'

const off = { broadcast_enabled: false, drip_enabled: false, taskiq_enabled: false }

test('drip screen renders loading, empty, failure, rules and real disabled capabilities', async (t) => {
  const vite = await createServer({ server: { middlewareMode: true, hmr: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] } })
  try {
    const { useDripNewslettersStore } = await vite.ssrLoadModule('/src/stores/dripNewsletters.js')
    const { dripNewslettersApi: api } = await vite.ssrLoadModule('/src/api/dripNewsletters.js')
    const { default: view } = await vite.ssrLoadModule('/src/views/DripNewslettersView.vue')
    const pinia = createPinia()
    const store = useDripNewslettersStore(pinia)
    const render = () => renderToString(createSSRApp(view).use(pinia))
    await t.test('loading is not empty', async () => {
      let resolve
      api.list = () => new Promise(r => { resolve = r })
      api.capabilities = async () => off
      const pending = store.fetchRules()
      assert.equal(store.listState, 'loading')
      const html = await render()
      assert.match(html, /Загрузка…/); assert.doesNotMatch(html, /Правил пока нет/)
      resolve([]); await pending
    })
    await t.test('successful empty list shows disabled banner and no creation controls', async () => {
      assert.equal(store.listState, 'empty')
      const html = await render()
      assert.match(html, /Правил пока нет/); assert.match(html, /Автоотправка отключена/)
      assert.doesNotMatch(html, /Создать правило/)
    })
    await t.test('failed load does not render false empty state or stale rules', async () => {
      store.rules = [{ id: 1, title: 'stale-rule' }]
      api.list = async () => { throw new Error('fixture failure') }
      await store.fetchRules()
      assert.equal(store.listState, 'error')
      const html = await render()
      assert.match(html, /Не удалось загрузить правила/)
      assert.doesNotMatch(html, /Правил пока нет|stale-rule/)
    })
    await t.test('nonempty read-only list has no mutation controls', async () => {
      api.list = async () => [{ id: 1, title: 'existing-rule', trigger_state: 'persona_start', days_offset: 1, send_time: '10:00', is_active: true, sent_count: 0 }]
      api.capabilities = async () => off
      await store.fetchRules()
      const html = await render()
      assert.match(html, /existing-rule/); assert.match(html, /Автоотправка отключена/)
      assert.doesNotMatch(html, /Правил пока нет|Создать правило|Удалить|>Выключить</)
    })
    await t.test('disabled state is not hardcoded and unknown fails closed', async () => {
      api.capabilities = async () => ({ broadcast_enabled: true, drip_enabled: true, taskiq_enabled: true })
      await store.fetchRules()
      assert.equal(store.deliveryEnabled, true)
      assert.doesNotMatch(await render(), /Автоотправка отключена/)
      api.capabilities = async () => { throw new Error('capability unavailable') }
      await store.fetchRules()
      assert.equal(store.deliveryEnabled, false); assert.equal(store.listState, 'error')
      assert.doesNotMatch(await render(), /Правил пока нет|Создать правило/)
    })
  } finally { await vite.close() }
})
