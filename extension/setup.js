const ALL = { origins: ['https://*/*', 'http://*/*'] }
const all = document.getElementById('all')
const paused = document.getElementById('paused')

async function show() {
  const allowed = await chrome.permissions.contains(ALL)
  all.textContent = allowed ? 'Take this back' : 'Let it reach all sites'
  document.getElementById('sites').textContent = allowed
    ? 'It can reach all sites.'
    : 'It cannot reach any site yet.'
  paused.checked = Boolean((await chrome.storage.local.get('paused')).paused)
}
all.addEventListener('click', async () => {
  // The browser only accepts this directly after a click, so nothing may be awaited before it.
  const allowed = all.textContent === 'Take this back'
  await (allowed ? chrome.permissions.remove(ALL) : chrome.permissions.request(ALL))
  await show()
})
paused.addEventListener('change', () => chrome.storage.local.set({ paused: paused.checked }))
await show()
