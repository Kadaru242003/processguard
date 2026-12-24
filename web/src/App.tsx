import { ArrowSquareOut, ClockCounterClockwise, Compass, Database, FileArrowUp, Moon, SealCheck, Sun } from '@phosphor-icons/react'
import { useCallback, useEffect, useState } from 'react'
import { api, type CatalogInfo, type Health } from './api'
import { AnalysisPage } from './pages/Analysis'
import { HistoryPage } from './pages/History'
import { HomePage } from './pages/Home'
import { TourPage } from './pages/Tour'
import { UploadPage } from './pages/Upload'
import { headerModelLabel } from './labels'
import { FRAMED } from './frame'
import { cx, shortHash } from './ui'

export type Nav = (path: string) => void

function usePath(): [string, Nav] {
  const [path, setPath] = useState(window.location.pathname)
  useEffect(() => {
    const on = () => setPath(window.location.pathname)
    window.addEventListener('popstate', on)
    return () => window.removeEventListener('popstate', on)
  }, [])
  const nav = useCallback((p: string) => {
    window.history.pushState({}, '', p)
    setPath(p)
    window.scrollTo({ top: 0 })
  }, [])
  return [path, nav]
}

/** Light or dark. Follows the system setting until the person picks one with the header toggle; the choice is kept in
 * localStorage. index.html sets the same attribute before the first paint, so there is no flash of the other theme. */
type Theme = 'light' | 'dark'
function useTheme(): [Theme, () => void] {
  const media = typeof window !== 'undefined' ? window.matchMedia('(prefers-color-scheme: dark)') : null
  const read = (): Theme => {
    try {
      const t = localStorage.getItem('pg-theme')
      if (t === 'light' || t === 'dark') return t
    } catch { /* storage unavailable: follow the system */ }
    return media?.matches ? 'dark' : 'light'
  }
  const [theme, setTheme] = useState<Theme>(read)
  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])
  useEffect(() => {
    if (!media) return
    const on = () => setTheme(read())
    media.addEventListener('change', on)
    return () => media.removeEventListener('change', on)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  const toggle = useCallback(() => {
    setTheme((t) => {
      const next: Theme = t === 'dark' ? 'light' : 'dark'
      try { localStorage.setItem('pg-theme', next) } catch { /* not kept */ }
      return next
    })
  }, [])
  return [theme, toggle]
}

export default function App() {
  const [path, nav] = usePath()
  const [theme, toggleTheme] = useTheme()
  const [health, setHealth] = useState<Health | null>(null)
  const [catalog, setCatalog] = useState<CatalogInfo | null>(null)
  const [apiDown, setApiDown] = useState(false)

  useEffect(() => {
    api.health().then(setHealth).catch(() => setApiDown(true))
    api.catalog().then(setCatalog).catch(() => setApiDown(true))
  }, [])

  // the link printed where a local server was started carries the sign-in code; it is taken out of the address at once
  const [signedIn, setSignedIn] = useState(0)
  useEffect(() => {
    const key = window.location.hash.match(/^#approve=([\w-]+)$/)?.[1]
    if (!key) return
    window.history.replaceState({}, '', window.location.pathname + window.location.search)
    api.signIn(key).then(() => setSignedIn((n) => n + 1)).catch(() => undefined)   // the page asks for the code when it is needed
  }, [])

  const m = path.match(/^\/a\/(an_[0-9a-f]{16})$/)
  return (
    <div className="min-h-[100dvh]">
      <TopBar health={health} nav={nav} path={path} theme={theme} toggleTheme={toggleTheme} />
      {health?.test_label && (
        <div className="border-b border-sens-line bg-sens-soft px-6 py-2 text-sm font-semibold text-sens">
          {health.test_label}: responses are deliberately faulty for testing.
        </div>
      )}
      {apiDown && (
        <div role="alert" className="mx-auto mt-6 max-w-[1400px] px-4 sm:px-6">
          <div className="rounded-[var(--radius-panel)] border border-fail-line bg-fail-soft px-4 py-3 text-fail">
            The ProcessGuard API is not reachable. Start it with <span className="num">python3.11 -m processguard.server.api</span>.
          </div>
        </div>
      )}
      <main className="mx-auto max-w-[1400px] px-4 pb-16 sm:px-6">
        {m ? (
          <AnalysisPage key={`${m[1]}-${signedIn}`} id={m[1]} catalog={catalog} nav={nav} />
        ) : path === '/history' ? (
          <HistoryPage nav={nav} health={health} />
        ) : path === '/tour' ? (
          <TourPage nav={nav} />
        ) : path === '/upload' ? (
          <UploadPage nav={nav} health={health} />
        ) : (
          <HomePage nav={nav} catalog={catalog} health={health} />
        )}
      </main>
    </div>
  )
}

function TopBar({ health, nav, path, theme, toggleTheme }: { health: Health | null; nav: Nav; path: string; theme: Theme; toggleTheme: () => void }) {
  const durable = health?.persistence.mode === 'durable'
  const model = health ? headerModelLabel(health) : { label: '', title: '', tone: 'neutral' as const }
  return (
    <header className="sticky top-0 z-20 border-b border-line bg-surface/95 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-[1400px] items-center gap-1 px-2 min-[375px]:gap-2 min-[375px]:px-3 sm:gap-6 sm:px-6">
        <button onClick={() => nav('/')} className="flex shrink-0 items-center gap-1.5 min-[375px]:gap-2.5" aria-label="ProcessGuard home">
          <span className="grid size-8 place-items-center rounded-[var(--radius-control)] bg-accent text-on-accent">
            <SealCheck size={20} weight="bold" />
          </span>
          <span className="text-[17px] font-semibold tracking-tight">ProcessGuard</span>
        </button>
        <span className="hidden whitespace-nowrap text-sm text-muted 2xl:block">Aeration scenario screening with verified claims</span>
        <div className="ml-auto flex min-w-0 items-center gap-0.5 whitespace-nowrap text-[13px] min-[375px]:gap-1.5 sm:gap-2">
          {health && (
            <>
              <span
                data-testid="model-mode"
                className={cx(
                  'hidden min-w-0 max-w-[18rem] items-center gap-1.5 rounded-full border px-3 py-1 lg:inline-flex',
                  model.tone === 'sens' ? 'border-sens-line bg-sens-soft text-sens' : 'border-line text-ink-2',
                )}
                title={`${model.label}. ${model.title}`}
              >
                Model: <b className="truncate font-semibold">{model.label}</b>
              </span>
              <span
                data-testid="storage-mode"
                title={health.persistence.reasons.join('; ') || 'Data directory is a mounted volume with a consistent instance marker.'}
                className={cx(
                  'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 max-sm:hidden sm:px-3',
                  durable ? 'border-pass-line bg-pass-soft text-pass' : 'border-sens-line bg-sens-soft text-sens',
                )}
              >
                <Database size={14} weight="bold" /> <span className="hidden sm:inline">Storage:</span> <b className="font-semibold">{health.persistence.mode}</b>
              </span>
              <span className="hidden rounded-full border border-line px-3 py-1 text-ink-2 xl:inline-flex" title="SHA-256 of the evidence catalog content">
                Catalog <span className="num ml-1">{shortHash(health.catalog.content_sha256)}</span>
              </span>
            </>
          )}
          <button
            onClick={() => nav('/tour')}
            data-testid="nav-tour"
            className={cx('inline-flex items-center gap-1.5 rounded-[var(--radius-control)] px-2 py-1.5 font-medium hover:bg-sunken sm:px-3', path === '/tour' && 'bg-sunken text-accent-ink')}
          >
            <Compass size={16} /> <span><span className="max-[479px]:sr-only">Judge </span>tour</span>
          </button>
          <button
            onClick={() => nav('/upload')}
            data-testid="nav-upload"
            className={cx('inline-flex items-center gap-1.5 rounded-[var(--radius-control)] px-2 py-1.5 font-medium hover:bg-sunken sm:px-3', path === '/upload' && 'bg-sunken text-accent-ink')}
            aria-label="Your own results"
          >
            <FileArrowUp size={16} /> <span className="hidden md:inline">Your results</span>
          </button>
          <button
            onClick={() => nav('/history')}
            className={cx('inline-flex items-center gap-1.5 rounded-[var(--radius-control)] px-2 py-1.5 font-medium hover:bg-sunken sm:px-3', path === '/history' && 'bg-sunken text-accent-ink')}
            aria-label="History"
          >
            <ClockCounterClockwise size={16} /> <span className="hidden sm:inline">History</span>
          </button>
          <button
            onClick={toggleTheme}
            data-testid="theme-toggle"
            aria-label={theme === 'dark' ? 'Switch to the light theme' : 'Switch to the dark theme'}
            title={theme === 'dark' ? 'Switch to the light theme' : 'Switch to the dark theme'}
            className="grid size-8 place-items-center rounded-[var(--radius-control)] text-ink-2 hover:bg-sunken hover:text-ink"
          >
            {theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
          </button>
        </div>
      </div>
      {FRAMED && (
        <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-2 border-t border-accent bg-accent-soft px-3 py-2.5 text-sm text-accent-ink" data-testid="framed">
          <span>You are looking at ProcessGuard inside another site. Questions cannot be run here, because your browser keeps no session for it.</span>
          <a href={window.location.href} target="_blank" rel="noopener" className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-accent px-3.5 py-2 font-semibold text-on-accent" data-testid="open-full-app">
            Open the full app <ArrowSquareOut size={16} weight="bold" />
          </a>
        </div>
      )}
    </header>
  )
}
