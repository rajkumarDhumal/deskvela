import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { ApiError, type Api, type BrowserStatus } from './api'
import { Check } from './Fold'

const CHECK_MS = 2000
const explain = (reason: unknown) =>
  reason instanceof ApiError ? reason.message : 'The backend did not answer.'

/** Connecting Brave, and the sites that need no question. */
export function BrowserSettings({ api }: { api: Api }) {
  const [status, setStatus] = useState<BrowserStatus | null>(null)
  const [site, setSite] = useState('')
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(
    () => api.browserStatus().then(setStatus, (reason: unknown) => setError(explain(reason))),
    [api],
  )
  useEffect(() => {
    void refresh()
    const timer = setInterval(() => void refresh(), CHECK_MS) // the other half happens in Brave
    return () => clearInterval(timer)
  }, [refresh])

  const change = async (what: Promise<void>) => {
    setError(null)
    try {
      await what
      await refresh()
      return true
    } catch (reason) {
      setError(explain(reason))
      return false
    }
  }
  const trust = (sites: string[]) => change(api.setTools({ trusted_sites: sites }))
  const add = async (event: FormEvent) => {
    event.preventDefault()
    if (status && (await trust([...status.trusted_sites, site.trim()]))) setSite('')
  }

  return (
    <>
      {status && !status.set_up && (
        <>
          <p>
            She can open and read web pages in your own Brave, with your sign-ins. What
            they show is sent to ChatGPT or Claude. It can also click and type there. Paying and
            passwords are left to you, and it asks before it sends or deletes something. When it asks
            before other steps depends on the access level.
          </p>
          <button onClick={() => void change(api.setUpBrowser())}>Connect Brave</button>
        </>
      )}
      {status?.set_up && (
        <>
          {!status.connected && (
            <>
              <p role="status">Waiting for Brave. To add the extension once:</p>
              <ol>
                <li>
                  In Brave, open <code>brave://extensions</code> and turn on <b>Developer mode</b>.
                </li>
                <li>
                  Click <b>Load unpacked</b> and choose this folder: <code>{status.extension}</code>
                </li>
                <li>
                  On the page that opens, click <b>Let it reach all sites</b>.
                </li>
              </ol>
            </>
          )}
          {status.connected && (
            <p role="status">
              {status.outdated
                ? 'Connected, but with an old version. Close Brave completely and open it again, or click the round arrow on “Personal AI” in brave://extensions.'
                : status.paused
                ? 'Connected, but paused in Brave. Click the extension’s icon there to go on.'
                : status.all_sites
                  ? 'Connected.'
                  : 'Almost ready: click the extension’s icon in Brave, then “Let it reach all sites”.'}
            </p>
          )}
          <Check on={status.enabled} onChange={(browser) => void change(api.setTools({ browser }))}>
            Let her use websites
          </Check>
          <p>
            Sites you trust are opened and read without a question. A site you said yes to is added here. What they show
            is sent to ChatGPT or Claude.
          </p>
          <ul className="folders">
            {status.trusted_sites.map((each) => (
              <li key={each}>
                <span>{each}</span>
                <button
                  aria-label={`Remove ${each}`}
                  onClick={() => void trust(status.trusted_sites.filter((s) => s !== each))}
                >
                  Remove
                </button>
              </li>
            ))}
            {status.trusted_sites.length === 0 && <li>None</li>}
          </ul>
          <form onSubmit={(event) => void add(event)}>
            <input
              type="text"
              aria-label="Site to trust"
              placeholder="Such as news.example.com"
              value={site}
              onChange={(event) => setSite(event.target.value)}
            />
            <button type="submit" disabled={!site.trim()}>
              Trust site
            </button>
          </form>
          <button onClick={() => void change(api.removeBrowser())}>Disconnect Brave</button>
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </>
  )
}
