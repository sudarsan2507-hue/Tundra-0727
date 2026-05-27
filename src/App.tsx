import React, { useEffect, useMemo, useRef, useState } from 'react'
import styles from './styles/App.module.css'

type LogLine = {
  id: string
  t: number
  level: 'INFO' | 'WARN' | 'ERROR' | 'OK'
  msg: string
}

function clamp(n: number, a: number, b: number) {
  return Math.max(a, Math.min(b, n))
}

function uid() {
  return Math.random().toString(16).slice(2) + '-' + Date.now().toString(16)
}

const WORDS = [
  'AUTH',
  'TOKEN',
  'SESSION',
  'PACKET',
  'HANDSHAKE',
  'SPOOF',
  'INJECTION',
  'DECRYPT',
  'CIPHERS',
  'JITTER',
  'OFFSET',
  'VECTOR',
  'ECHO',
  'NULL',
]

const IPS = ['10.0.0.', '172.16.0.', '192.168.1.']

function randomIp() {
  const p = IPS[Math.floor(Math.random() * IPS.length)]
  const last = Math.floor(Math.random() * 255)
  return p + last
}

export default function App() {
  const [armed, setArmed] = useState(true)
  const [running, setRunning] = useState(false)
  const [heat, setHeat] = useState(0)
  const [progress, setProgress] = useState(0)
  const [lines, setLines] = useState<LogLine[]>([])
  const [seed] = useState(() => Math.floor(Math.random() * 1e9))
  const outputRef = useRef<HTMLDivElement | null>(null)

  const now = useMemo(() => Date.now(), [])

  // Glitch pulse driver
  useEffect(() => {
    let raf = 0
    const start = performance.now()

    const tick = () => {
      const t = (performance.now() - start) / 1000
      const base = armed ? 1 : 0.2
      const pulse = 0.5 + 0.5 * Math.sin(t * 1.7 + seed)
      const chaos = 0.5 + 0.5 * Math.sin(t * 5.3 + seed * 0.01)
      const nextHeat = clamp((base * (pulse * 0.9 + chaos * 0.1)) * 100, 0, 100)
      setHeat(nextHeat)
      raf = requestAnimationFrame(tick)
    }

    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [armed, seed])

  // Scan simulation
  useEffect(() => {
    if (!running) return

    const start = performance.now()
    const duration = 11000
    let interval: number | undefined

    setProgress(0)
    setLines([
      {
        id: uid(),
        t: Date.now(),
        level: 'INFO',
        msg: `SYS/BOOT: link established • uptime=${Math.floor((Date.now() - now) / 1000)}s`,
      },
      {
        id: uid(),
        t: Date.now() + 1,
        level: 'WARN',
        msg: 'SYS/CAPTURE: jitter detected • reducing gain…',
      },
    ])

    const push = (level: LogLine['level'], msg: string) => {
      setLines((prev: LogLine[]) => {
        const next: LogLine[] = [...prev, { id: uid(), t: Date.now(), level, msg }]
        // cap
        return next.length > 60 ? next.slice(next.length - 60) : next
      })
    }

    interval = window.setInterval(() => {
      const elapsed = performance.now() - start
      const p = clamp((elapsed / duration) * 100, 0, 100)
      setProgress(p)

      const steps = Math.floor(p)
      if (steps % 7 === 0) {
        const w = WORDS[Math.floor(Math.random() * WORDS.length)]
        push('INFO', `RX: frame • ${w} • src=${randomIp()} • crc=OK`)
      }

      if (steps % 13 === 0) {
        push('WARN', `SEC/HEUR: anomaly • vector=${Math.floor(Math.random() * 255)} • offset=${Math.floor(Math.random() * 4096)}`)
      }

      if (steps % 19 === 0) {
        const risk = Math.floor(Math.random() * 100)
        push(risk > 72 ? 'ERROR' : 'OK',
          risk > 72
            ? `IDS: suspicious payload detected • score=${risk} • action=quarantine`
            : `IDS: traffic normalized • score=${risk} • action=allow`,
        )
      }

      if (p >= 100) {
        window.clearInterval(interval)
        interval = undefined
        push('OK', 'SCAN: complete • no active breach indicators under current signature set')
        setRunning(false)
        setArmed(false)
      }
    }, 420)

    return () => {
      if (interval) window.clearInterval(interval)
    }
  }, [running, now])

  useEffect(() => {
    // auto-scroll terminal
    const el = outputRef.current
    if (!el) return
    el.scrollTop = el.scrollHeight
  }, [lines])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Enter') {
        if (!running) setRunning(true)
      }
      if (e.key.toLowerCase() === 'a') {
        setArmed((v: boolean) => !v)
      }
      if (e.key === 'Escape') {
        setRunning(false)
        setProgress(0)
        setLines([])
        setArmed(true)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [running])

  const status = running ? 'ONLINE//SCANNING' : armed ? 'STANDBY//ARMED' : 'LOCKED//POST-SCAN'

  return (
    <div className={styles.page}>
      <div
        className={styles.bg}
        aria-hidden="true"
        style={
          {
            ['--heat' as any]: heat,
          } as React.CSSProperties
        }
      />

      <header className={styles.header}>
        <div className={styles.brandWrap}>
          <div className={styles.logo}>
            <span className={styles.logoMain}>CYBER</span>
            <span className={styles.logoSub}>//GLITCH</span>
          </div>
          <div className={styles.meta}>
            <div className={styles.status}>{status}</div>
            <div className={styles.hint}>Enter: start • A: arm/disarm • Esc: reset</div>
          </div>
        </div>

        <div className={styles.controls}>
          <button
            className={styles.btn}
            onClick={() => {
              if (!running) setRunning(true)
            }}
            disabled={running}
          >
            {running ? 'SCANNING…' : 'INITIATE SCAN'}
          </button>
          <button
            className={styles.btnGhost}
            onClick={() => setArmed((v: boolean) => !v)}
          >
            {armed ? 'DISARM' : 'RE-ARM'}
          </button>
        </div>
      </header>

      <main className={styles.grid}>
        <section className={styles.panelLeft}>
          <div className={styles.panelTitle}>Threat telemetry</div>
          <div className={styles.meters}>
            <div className={styles.meter}>
              <div className={styles.meterLabel}>Signal heat</div>
              <div className={styles.meterBar}>
                <div className={styles.meterFill} style={{ width: `${heat}%` }} />
              </div>
              <div className={styles.meterValue}>{Math.round(heat)}%</div>
            </div>

            <div className={styles.meter}>
              <div className={styles.meterLabel}>Scan progress</div>
              <div className={styles.meterBar}>
                <div className={styles.meterFill} style={{ width: `${progress}%` }} />
              </div>
              <div className={styles.meterValue}>{Math.round(progress)}%</div>
            </div>

            <div className={styles.waveWrap}>
              <div className={styles.waveTitle}>Spectral jitter</div>
              <div className={styles.wave} aria-hidden="true">
                {Array.from({ length: 64 }).map((_, i) => {
                  const s = (i + 1) / 64
                  const amp = 0.12 + 0.88 * (armed ? 1 : 0.35)
                  const wob = Math.sin(i * 0.42 + seed * 0.0001 + heat * 0.02)
                  const wob2 = Math.sin(i * 0.17 + seed * 0.003 + progress * 0.07)
                  const h = 10 + 54 * amp * (0.45 + 0.55 * Math.abs(wob * 0.7 + wob2 * 0.3))
                  return (
                    <span
                      key={i}
                      className={styles.waveBar}
                      style={{ height: `${h}%`, opacity: 0.55 + s * 0.45 }}
                    />
                  )
                })}
              </div>
            </div>
          </div>
        </section>

        <section className={styles.panelRight}>
          <div className={styles.panelTitle}>
            Terminal output
            <span className={styles.terminalBadge}>glitch-safe</span>
          </div>

          <div className={styles.terminal}>
            <div className={styles.terminalHeader}>
              <div className={styles.dots}>
                <span />
                <span />
                <span />
              </div>
              <div className={styles.path}>/sec-ops/{armed ? 'armed' : 'sealed'}-{seed.toString(16).slice(0, 6)}</div>
            </div>

            <div className={styles.output} ref={outputRef}>
              {lines.length === 0 ? (
                <div className={styles.empty}>
                  <div className={styles.emptyTitle}>NO SIGNAL</div>
                  <div className={styles.emptySub}>Press <b>Enter</b> to start a scan.</div>
                </div>
              ) : (
                lines.map((l) => (
                  <div key={l.id} className={styles.line}>
                    <span className={styles.ts}>
                      [{new Date(l.t).toLocaleTimeString([], { hour12: false })}]
                    </span>
                    <span className={styles.level} data-level={l.level}>
                      {l.level}
                    </span>
                    <span className={styles.msg}>{l.msg}</span>
                  </div>
                ))
              )}
            </div>

            <div className={styles.terminalFooter}>
              <div className={styles.prompt}>
                <span className={styles.cursor} />
                root@cyber:~$
              </div>
              <div className={styles.kbd}>
                <span>Enter</span>
                <span>A</span>
                <span>Esc</span>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className={styles.footer}>
        <div className={styles.footerLeft}>Build: {new Date().toISOString().slice(0, 10)}</div>
        <div className={styles.footerRight}>
          <span className={styles.glowText}>NEVER</span> trust a single signal • correlate telemetry
        </div>
      </footer>

      {/* glitch overlay */}
      <div className={styles.glitchOverlay} aria-hidden="true">
        <div className={styles.glitchText}>
          CYBER//GLITCH • {Math.round(heat)}% • {Math.round(progress)}%
        </div>
      </div>
    </div>
  )
}

