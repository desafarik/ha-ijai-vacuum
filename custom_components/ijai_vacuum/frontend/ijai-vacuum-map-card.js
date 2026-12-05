/*
 * IJAI Vacuum map card — interactive map for the ijai_vacuum integration.
 *
 *   type: custom:ijai-vacuum-map-card
 *   entity: vacuum.robot
 *   height: 420        # optional, px
 *   title: Robot       # optional; false hides the header
 *
 * The map comes from the integration over the websocket (`ijai_vacuum/map/subscribe`).
 * Modes: rooms (tap rooms, cleaned in the order tapped), zone (drag a rectangle), point (tap a spot).
 */

const VERSION = '0.2.0'

const ROOM_MIN = 10, ROOM_MAX = 59, SEL_MIN = 60, SEL_MAX = 109
const PIXEL_SCAN = 1, PIXEL_NEW = 2, PIXEL_WALL = 255
const BRUSH_M = 0.25
const LIGHT = ['#9cc3e6', '#a8d5b5', '#f2cd8f', '#e9a9a4', '#c4b2e3', '#93d2cf', '#efb9d4', '#cfd59a', '#b5c4ee', '#dcb79b']
const DARK = ['#355d84', '#3d6b4c', '#7d6534', '#7a4644', '#584a7e', '#2f6d6a', '#7a4a63', '#626a35', '#46558a', '#6d5342']

const I18N = {
  en: {
    status: { cleaning: 'Cleaning', docked: 'Docked', idle: 'Idle', paused: 'Paused', returning: 'Returning', error: 'Error', unavailable: 'Unavailable' },
    clean: 'Clean', cleanN: (n) => `Clean ${n} ${n === 1 ? 'room' : 'rooms'}`, pause: 'Pause', resume: 'Resume', dock: 'Dock',
    hint: 'Tap rooms on the map to select them', clear: 'Clear', noMap: 'Waiting for the map…',
    notFound: 'Entity not found', wrongEntity: 'This entity does not belong to the IJAI Vacuum integration',
    area: 'm²', min: 'min', zoomIn: 'Zoom in', zoomOut: 'Zoom out', fit: 'Fit map', updated: 'Map',
    modes: { rooms: 'Rooms', zone: 'Zone', point: 'Point' },
    zoneHint: 'Drag on the map to draw a zone', pointHint: 'Tap the map where the robot should go',
    cleanZone: 'Clean zone', goPoint: 'Go here', zoneSize: (w, h) => `${w} × ${h} m`,
  },
  ru: {
    status: { cleaning: 'Уборка', docked: 'На базе', idle: 'Ожидание', paused: 'Пауза', returning: 'Едет на базу', error: 'Ошибка', unavailable: 'Недоступен' },
    clean: 'Убрать', cleanN: (n) => `Убрать ${n} ${plural(n, 'комнату', 'комнаты', 'комнат')}`, pause: 'Пауза', resume: 'Продолжить', dock: 'На базу',
    hint: 'Нажмите на комнаты на карте, чтобы выбрать их', clear: 'Сбросить', noMap: 'Ожидание карты…',
    notFound: 'Сущность не найдена', wrongEntity: 'Сущность не относится к интеграции IJAI Vacuum',
    area: 'м²', min: 'мин', zoomIn: 'Приблизить', zoomOut: 'Отдалить', fit: 'Вписать карту', updated: 'Карта',
    modes: { rooms: 'Комнаты', zone: 'Зона', point: 'Точка' },
    zoneHint: 'Проведите пальцем по карте, чтобы нарисовать зону', pointHint: 'Нажмите на карту, куда ехать роботу',
    cleanZone: 'Убрать зону', goPoint: 'Поехать сюда', zoneSize: (w, h) => `${w} × ${h} м`,
  },
}

function plural(n, one, few, many) {
  const m10 = n % 10, m100 = n % 100
  if (m10 === 1 && m100 !== 11) return one
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few
  return many
}

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
const hex = (c) => { const n = parseInt(c.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255] }
const SVGNS = 'http://www.w3.org/2000/svg'

async function decodeGrid(map) {
  const bin = Uint8Array.from(atob(map.grid), (c) => c.charCodeAt(0))
  const stream = new Blob([bin]).stream().pipeThrough(new DecompressionStream('deflate'))
  const data = new Uint8Array(await new Response(stream).arrayBuffer())
  const { width, height } = map.size
  let c0 = width, c1 = -1, r0 = height, r1 = -1
  for (let i = 0; i < data.length; i++) {
    if (!data[i]) continue
    const c = i % width, r = (i / width) | 0
    if (c < c0) c0 = c
    if (c > c1) c1 = c
    if (r < r0) r0 = r
    if (r > r1) r1 = r
  }
  if (c1 < 0) { c0 = 0; c1 = width - 1; r0 = 0; r1 = height - 1 }
  const b = map.bounds
  const sx = width / (b.max_x - b.min_x), sy = height / (b.max_y - b.min_y)
  const roomAtCell = (col, row) => {
    if (col < 0 || row < 0 || col >= width || row >= height) return null
    const v = data[row * width + col]
    if (v >= ROOM_MIN && v <= ROOM_MAX) return v
    if (v >= SEL_MIN && v <= SEL_MAX) return v - SEL_MIN + ROOM_MIN
    return null
  }
  return {
    data, width, height, c0, c1, r0, r1, cpm: sx,
    toScreen: (x, y) => [(x - b.min_x) * sx, height - (y - b.min_y) * sy],
    toWorld: (x, y) => [b.min_x + x / sx, b.min_y + (height - y) / sy],
    roomAt: (x, y) => roomAtCell(Math.floor(x), Math.floor(height - y)),
    // furniture and obstacles are wall pixels inside rooms: a tap on them picks the nearest room
    roomNear: (x, y, radius) => {
      const c0 = Math.floor(x), r0 = Math.floor(height - y)
      const direct = roomAtCell(c0, r0)
      if (direct != null) return direct
      const R = Math.max(1, Math.round(radius))
      let best = null, bestD = Infinity
      for (let dr = -R; dr <= R; dr++) {
        for (let dc = -R; dc <= R; dc++) {
          const d = dc * dc + dr * dr
          if (d > R * R || d >= bestD) continue
          const room = roomAtCell(c0 + dc, r0 + dr)
          if (room != null) { best = room; bestD = d }
        }
      }
      return best
    },
  }
}

function renderRaster(g, dark, selected) {
  const w = g.c1 - g.c0 + 1, h = g.r1 - g.r0 + 1
  const canvas = document.createElement('canvas')
  canvas.width = w; canvas.height = h
  const ctx = canvas.getContext('2d')
  const img = ctx.createImageData(w, h)
  const px = img.data
  const wall = dark ? hex('#c9ced8') : hex('#3c4048')
  const scan = dark ? hex('#2a2f38') : hex('#d9d8d2')
  const pal = dark ? DARK : LIGHT
  const any = selected.size > 0
  const bg = dark ? [28, 28, 30] : [240, 240, 238]
  const cache = new Map()
  const color = (room) => {
    let c = cache.get(room)
    if (!c) {
      c = hex(pal[room % pal.length])
      if (any && !selected.has(room)) c = c.map((v, i) => Math.round(v * 0.35 + bg[i] * 0.65))
      cache.set(room, c)
    }
    return c
  }
  for (let row = g.r0; row <= g.r1; row++) {
    const y = g.r1 - row
    for (let col = g.c0; col <= g.c1; col++) {
      const v = g.data[row * g.width + col]
      if (!v) continue
      let c
      if (v === PIXEL_WALL) c = wall
      else if (v === PIXEL_SCAN || v === PIXEL_NEW) c = scan
      else if (v >= ROOM_MIN && v <= ROOM_MAX) c = color(v)
      else if (v >= SEL_MIN && v <= SEL_MAX) c = color(v - SEL_MIN + ROOM_MIN)
      else c = scan
      const o = (y * w + (col - g.c0)) * 4
      px[o] = c[0]; px[o + 1] = c[1]; px[o + 2] = c[2]; px[o + 3] = 255
    }
  }
  ctx.putImageData(img, 0, 0)
  return canvas.toDataURL()
}

const STYLE = `
  :host { display: block; }
  ha-card { overflow: hidden; display: flex; flex-direction: column; }
  .head { display: flex; align-items: center; gap: 12px; padding: 14px 16px 10px; }
  .title { font-size: 16px; font-weight: 600; color: var(--primary-text-color); line-height: 1.2; }
  .sub { font-size: 13px; color: var(--secondary-text-color); display: flex; gap: 10px; flex-wrap: wrap; }
  .sub b { font-weight: 600; color: var(--primary-text-color); }
  .sub .on { color: var(--primary-color); font-weight: 600; }
  .grow { flex: 1; min-width: 0; }
  .battery { font-size: 13px; color: var(--secondary-text-color); white-space: nowrap; display: flex; align-items: center; gap: 4px; }
  .map { position: relative; margin: 0 12px; border-radius: 14px; overflow: hidden; background: var(--ijai-map-bg); touch-action: none; user-select: none; -webkit-user-select: none; }
  .map svg { display: block; width: 100%; height: 100%; cursor: grab; }
  .map svg.pointer { cursor: pointer; }
  .map svg:active { cursor: grabbing; }
  .empty { position: absolute; inset: 0; display: grid; place-items: center; color: var(--secondary-text-color); font-size: 14px; }
  .zoom { position: absolute; right: 10px; bottom: 10px; display: flex; flex-direction: column; gap: 6px; }
  .zoom button, .chip-x { width: 34px; height: 34px; border-radius: 50%; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--secondary-text-color); font-size: 18px; display: grid; place-items: center; cursor: pointer; padding: 0; box-shadow: 0 1px 3px rgba(0,0,0,.12); }
  .zoom button:hover { color: var(--primary-text-color); }
  .stamp { position: absolute; left: 10px; top: 10px; font-size: 11px; padding: 4px 9px; border-radius: 999px; background: color-mix(in srgb, var(--card-background-color) 85%, transparent); color: var(--secondary-text-color); pointer-events: none; }
  .foot { padding: 12px 16px 14px; display: flex; flex-direction: column; gap: 10px; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; min-height: 28px; }
  .chip { font-size: 13px; padding: 4px 10px; border-radius: 999px; background: color-mix(in srgb, var(--primary-color) 16%, transparent); color: var(--primary-text-color); cursor: pointer; border: none; font-family: inherit; }
  .hint { font-size: 13px; color: var(--secondary-text-color); }
  .link { font-size: 13px; color: var(--primary-color); background: none; border: none; cursor: pointer; padding: 4px; font-family: inherit; margin-left: auto; }
  .actions { display: flex; gap: 8px; }
  .btn { flex: 1; height: 42px; border-radius: 12px; border: none; font: inherit; font-size: 14px; font-weight: 600; cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 6px; transition: opacity .15s, transform .1s; }
  .btn:active:not(:disabled) { transform: scale(.98); }
  .btn.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .btn.secondary { background: var(--secondary-background-color, rgba(127,127,127,.12)); color: var(--primary-text-color); flex: 0 0 auto; padding: 0 16px; }
  .btn:disabled { opacity: .45; cursor: default; }
  .btn.busy { opacity: .7; pointer-events: none; }
  .err { color: var(--error-color); font-size: 13px; }
  .modes { display: flex; gap: 2px; padding: 2px; border-radius: 10px; background: var(--secondary-background-color, rgba(127,127,127,.12)); align-self: flex-start; }
  .modes button { border: none; background: none; font: inherit; font-size: 13px; padding: 5px 12px; border-radius: 8px; cursor: pointer; color: var(--secondary-text-color); }
  .modes button[aria-pressed="true"] { background: var(--card-background-color); color: var(--primary-text-color); font-weight: 600; box-shadow: 0 1px 2px rgba(0,0,0,.12); }
  .map svg.draw { cursor: crosshair; }
  @keyframes pulse { 0% { opacity: .45; transform: scale(1); } 100% { opacity: 0; transform: scale(2.4); } }
  .pulse { transform-box: fill-box; transform-origin: center; animation: pulse 1.8s ease-out infinite; }
  .robot { transition: transform 1.2s ease-in-out; }
  @media (prefers-reduced-motion: reduce) { .pulse { animation: none; } .robot { transition: none; } }
`

class IjaiVacuumMapCard extends HTMLElement {
  constructor() {
    super()
    this.attachShadow({ mode: 'open' })
    this._selected = new Set()
    this._map = null
    this._grid = null
    this._vb = null
    this._pointers = new Map()
    this._gesture = { moved: false }
    this._mode = 'rooms'   // rooms | zone | point
    this._zone = null      // {x0, y0, x1, y1} in svg units
    this._point = null     // {x, y} in svg units
    this._drawing = null
    this._busy = null
    this._error = null
    this._built = false
  }

  static getConfigElement() { return document.createElement('ijai-vacuum-map-card-editor') }

  static getStubConfig(hass) {
    const id = Object.keys(hass.states).find((e) => e.startsWith('vacuum.') && Array.isArray(hass.states[e].attributes.rooms))
    return { entity: id || '' }
  }

  setConfig(config) {
    if (!config || !config.entity) throw new Error('entity is required (vacuum.*)')
    if (this._config && this._config.entity !== config.entity) this._unsubscribe()
    this._config = { height: 420, ...config }
    if (this._built) this._applyHeight()
  }

  getCardSize() { return Math.ceil((this._config?.height ?? 420) / 50) + 3 }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: 'auto' } }

  set hass(hass) {
    const first = !this._hass
    this._hass = hass
    if (!this._built) this._build()
    const dark = !!hass.themes?.darkMode
    if (dark !== this._dark) { this._dark = dark; this._redrawRaster(); this._drawOverlays() }
    if (first || !this._unsub) this._subscribe()
    this._renderChrome()
  }

  connectedCallback() { if (this._hass && !this._unsub) this._subscribe() }
  disconnectedCallback() { this._unsubscribe() }

  get _t() { return (this._hass?.language || 'en').startsWith('ru') ? I18N.ru : I18N.en }
  get _stateObj() { return this._hass?.states[this._config.entity] }

  // ---- websocket ------------------------------------------------------------
  async _subscribe() {
    if (!this._hass || !this._config || this._subscribing) return
    this._subscribing = true
    try {
      this._unsub = await this._hass.connection.subscribeMessage((ev) => this._onMap(ev.map), {
        type: 'ijai_vacuum/map/subscribe', entity_id: this._config.entity,
      })
      this._error = null
    } catch (e) {
      this._error = e?.code === 'not_found' || e?.code === 'unknown_command' ? this._t.wrongEntity : (e?.message || String(e))
      this._unsub = null
      this._renderChrome()
    } finally {
      this._subscribing = false
    }
  }

  _unsubscribe() {
    if (this._unsub) { try { this._unsub() } catch (_) { /* closed */ } }
    this._unsub = null
  }

  async _onMap(map) {
    if (!map) { this._map = null; this._renderChrome(); return }
    const sameMap = this._map && this._map.map_id === map.map_id
    this._map = map
    try {
      this._grid = await decodeGrid(map)
    } catch (e) {
      this._error = `map decode: ${e}`
      this._renderChrome()
      return
    }
    // drop selected rooms that no longer exist
    const ids = new Set(map.rooms.filter((r) => r.cells > 0).map((r) => r.id))
    for (const id of [...this._selected]) if (!ids.has(id)) this._selected.delete(id)
    // keep the user's zoom when the map is refreshed; refit only for a new map that was never zoomed
    if (!this._vb || (!sameMap && !this._userMoved)) this._fit()
    this._redrawRaster()
    this._drawOverlays()
    this._renderChrome()
  }

  // ---- DOM ------------------------------------------------------------------
  _build() {
    this._built = true
    const root = this.shadowRoot
    root.innerHTML = `<style>${STYLE}</style>
      <ha-card>
        <div class="head" part="header"></div>
        <div class="map">
          <svg xmlns="${SVGNS}" preserveAspectRatio="xMidYMid meet" role="img">
            <image class="raster" style="image-rendering: pixelated"></image>
            <g class="paths"></g><g class="zones"></g><g class="labels"></g><g class="target"></g><g class="charger"></g>
            <g class="robot"></g>
          </svg>
          <div class="empty"></div>
          <div class="stamp" hidden></div>
          <div class="zoom">
            <button data-z="in">+</button><button data-z="out">−</button>
            <button data-z="fit"><svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M2 6V2h4M14 6V2h-4M2 10v4h4M14 10v4h-4"/></svg></button>
          </div>
        </div>
        <div class="foot"></div>
      </ha-card>`
    this._svg = root.querySelector('.map > svg')
    this._mapBox = root.querySelector('.map')
    this._applyHeight()
    const svg = this._svg
    svg.addEventListener('pointerdown', (e) => this._down(e))
    svg.addEventListener('pointermove', (e) => this._move(e))
    svg.addEventListener('pointerup', (e) => this._up(e))
    svg.addEventListener('pointercancel', (e) => this._up(e))
    // mouse only: on phones the browser fires dblclick after quick taps and pinches, which reset the zoom
    svg.addEventListener('pointerdown', (e) => { this._lastPointerType = e.pointerType }, true)
    svg.addEventListener('dblclick', () => { if (this._lastPointerType === 'mouse') this._fit() })
    svg.addEventListener('wheel', (e) => { e.preventDefault(); this._zoomAt(e.clientX, e.clientY, Math.exp(e.deltaY * 0.0015)) }, { passive: false })
    root.querySelector('.zoom').addEventListener('click', (e) => {
      const z = e.target.closest('button')?.dataset.z
      if (z === 'fit') this._fit()
      else if (z) { const r = svg.getBoundingClientRect(); this._zoomAt(r.left + r.width / 2, r.top + r.height / 2, z === 'in' ? 0.75 : 1.33) }
    })
    this._ro = new ResizeObserver(() => { if (this._grid && !this._userMoved) this._fit() })
    this._ro.observe(this._mapBox)
    root.querySelector('.foot').addEventListener('click', (e) => this._onFootClick(e))
  }

  _applyHeight() {
    const h = Number(this._config.height) || 420
    this._mapBox.style.height = `${h}px`
    this._mapBox.style.setProperty('--ijai-map-bg', 'var(--ijai-map-background, var(--secondary-background-color, rgba(127,127,127,.08)))')
  }

  // ---- view box, gestures ---------------------------------------------------
  _setVb(vb) {
    this._vb = vb
    this._svg.setAttribute('viewBox', `${vb.x} ${vb.y} ${vb.w} ${vb.h}`)
    const k = vb.w / Math.max(1, this._svg.clientWidth || 400)
    if (Math.abs((this._k || 0) - k) / k > 0.02) { this._k = k; this._drawOverlays() }
  }

  _fit() {
    const g = this._grid
    if (!g) return
    this._userMoved = false
    const pad = 10
    const w = g.c1 - g.c0 + 1 + pad * 2, h = g.r1 - g.r0 + 1 + pad * 2
    const x = g.c0 - pad, y = g.height - g.r1 - 1 - pad
    const ar = (this._svg.clientWidth || 400) / Math.max(1, this._svg.clientHeight || 300)
    if (w / h > ar) { const nh = w / ar; this._setVb({ x, y: y - (nh - h) / 2, w, h: nh }) }
    else { const nw = h * ar; this._setVb({ x: x - (nw - w) / 2, y, w: nw, h }) }
  }

  _toSvg(cx, cy, vb = this._vb) {
    const r = this._svg.getBoundingClientRect()
    return { x: vb.x + ((cx - r.left) / r.width) * vb.w, y: vb.y + ((cy - r.top) / r.height) * vb.h }
  }

  _zoomAt(cx, cy, f) {
    const v = this._vb, g = this._grid
    if (!v || !g) return
    this._userMoved = true
    const p = this._toSvg(cx, cy)
    const nw = Math.min(Math.max(v.w * f, 20), g.width * 1.5), k = nw / v.w
    this._setVb({ x: p.x - (p.x - v.x) * k, y: p.y - (p.y - v.y) * k, w: nw, h: v.h * k })
  }

  _down(e) {
    if (e.pointerType === 'mouse' && e.button !== 0) return
    try { this._svg.setPointerCapture(e.pointerId) } catch (_) { /* pointer already gone */ }
    this._pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
    if (this._mode === 'zone' && this._pointers.size === 1 && this._grid && this._vb && this._canSelect()) {
      // one finger draws the zone; a second finger cancels the drawing and pinches instead
      const p = this._toSvg(e.clientX, e.clientY)
      this._drawing = { prev: this._zone, x: p.x, y: p.y }
      this._gesture = null
      return
    }
    if (this._drawing) { this._zone = this._drawing.prev; this._drawing = null; this._drawTarget() }
    // a second finger turns the gesture into a pinch: it can no longer be a tap
    this._startGesture(this._pointers.size > 1 || !!this._gesture?.multi)
  }

  // (Re)start the gesture from the current view and the fingers now on screen. Called whenever a
  // finger is added or lifted, so the view never jumps to a stale midpoint or a stale distance.
  _startGesture(multi) {
    const pts = [...this._pointers.values()].slice(0, 2)
    if (!pts.length) { this._gesture = null; return }
    this._gesture = {
      multi,
      moved: multi,
      startVb: this._vb,
      startDist: pts.length > 1 ? Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y) : 0,
      startMid: pts.length > 1 ? { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 } : { ...pts[0] },
    }
  }

  _move(e) {
    if (!this._pointers.has(e.pointerId)) {
      if (this._grid && this._vb) {
        const p = this._toSvg(e.clientX, e.clientY)
        const k = this._vb.w / Math.max(1, this._svg.clientWidth || 400)
        this._svg.classList.toggle('pointer', this._mode === 'rooms' && this._canSelect() && this._grid.roomNear(p.x, p.y, 14 * k) != null)
      }
      return
    }
    this._pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
    if (this._drawing) {
      const p = this._toSvg(e.clientX, e.clientY), d = this._drawing
      this._zone = { x0: Math.min(d.x, p.x), y0: Math.min(d.y, p.y), x1: Math.max(d.x, p.x), y1: Math.max(d.y, p.y) }
      this._drawTarget()
      return
    }
    const g = this._gesture, sv = g?.startVb
    if (!sv || !g.startMid || !this._grid) return
    const r = this._svg.getBoundingClientRect()
    const pts = [...this._pointers.values()].slice(0, 2)
    if (pts.length === 1) {
      const dx = pts[0].x - g.startMid.x, dy = pts[0].y - g.startMid.y
      if (Math.hypot(dx, dy) > 5) g.moved = true
      if (!g.moved) return
      this._userMoved = true
      this._setVb({ ...sv, x: sv.x - (dx / r.width) * sv.w, y: sv.y - (dy / r.height) * sv.h })
    } else if (g.startDist > 0) {
      const dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y)
      const mid = { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 }
      const nw = Math.min(Math.max(sv.w * (g.startDist / Math.max(dist, 1)), 20), this._grid.width * 1.5)
      const k = nw / sv.w
      const p = { x: sv.x + ((g.startMid.x - r.left) / r.width) * sv.w, y: sv.y + ((g.startMid.y - r.top) / r.height) * sv.h }
      const nh = sv.h * k
      this._userMoved = true
      this._setVb({ x: p.x - ((mid.x - r.left) / r.width) * nw, y: p.y - ((mid.y - r.top) / r.height) * nh, w: nw, h: nh })
    }
  }

  _up(e) {
    if (!this._pointers.has(e.pointerId)) return
    if (this._drawing) {
      this._pointers.delete(e.pointerId)
      const z = this._zone, cpm = this._grid.cpm
      // shorter than 0.3 m on a side: treat it as a mis-tap and keep the previous zone
      if (!z || (z.x1 - z.x0) / cpm < 0.3 || (z.y1 - z.y0) / cpm < 0.3) this._zone = this._drawing.prev
      this._drawing = null
      this._drawTarget()
      this._renderChrome()
      return
    }
    const g = this._gesture
    const tap = this._pointers.size === 1 && g && !g.moved && !g.multi
    this._pointers.delete(e.pointerId)
    if (this._pointers.size) {
      // one finger of a pinch lifted: continue panning from where the view is now
      this._startGesture(true)
      return
    }
    this._gesture = null
    if (!tap || e.type !== 'pointerup') return
    if (this._mode === 'point' && this._grid && this._vb && this._canSelect()) {
      const p = this._toSvg(e.clientX, e.clientY)
      this._point = { x: p.x, y: p.y }
      this._drawTarget()
      this._renderChrome()
      return
    }
    if (this._mode === 'rooms' && this._grid && this._vb && this._canSelect()) {
      const p = this._toSvg(e.clientX, e.clientY)
      const k = this._vb.w / Math.max(1, this._svg.clientWidth || 400) // cells per screen px
      const room = this._grid.roomNear(p.x, p.y, 14 * k) // ~14 px finger tolerance
      if (room != null) {
        if (this._selected.has(room)) this._selected.delete(room)
        else this._selected.add(room)
        this._redrawRaster()
        this._drawOverlays()
        this._renderChrome()
      }
    }
  }

  // ---- drawing --------------------------------------------------------------
  _redrawRaster() {
    const g = this._grid
    if (!g || !this._svg) return
    const img = this._svg.querySelector('.raster')
    img.setAttribute('href', renderRaster(g, !!this._dark, this._mode === 'rooms' ? this._selected : new Set()))
    img.setAttribute('x', g.c0)
    img.setAttribute('y', g.height - g.r1 - 1)
    img.setAttribute('width', g.c1 - g.c0 + 1)
    img.setAttribute('height', g.r1 - g.r0 + 1)
  }

  _drawOverlays() {
    const g = this._grid, m = this._map, svg = this._svg
    if (!g || !m || !svg || !this._vb) return
    const k = this._k || this._vb.w / Math.max(1, svg.clientWidth || 400)
    const S = (x, y) => g.toScreen(x, y)
    const pts = (poly) => poly.map(([x, y]) => S(x, y).map((v) => v.toFixed(2)).join(',')).join(' ')
    const accent = 'var(--primary-color)', danger = 'var(--error-color, #db4437)'

    let paths = ''
    if (m.path && m.path.length > 1) {
      const d = m.path.map(([x, y], i) => { const [a, b] = S(x, y); return `${i ? 'L' : 'M'}${a.toFixed(2)} ${b.toFixed(2)}` }).join('')
      paths = `<path d="${d}" fill="none" stroke="#fff" stroke-opacity="${this._dark ? 0.13 : 0.45}" stroke-width="${BRUSH_M * g.cpm}" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="${d}" fill="none" stroke="${accent}" stroke-opacity=".9" stroke-width="${1.4 * k}" stroke-linecap="round" stroke-linejoin="round"/>`
    }
    svg.querySelector('.paths').innerHTML = paths

    let zones = ''
    for (const z of m.no_go_zones || []) zones += `<polygon points="${pts(z)}" fill="${danger}" fill-opacity=".14" stroke="${danger}" stroke-width="${1.5 * k}" stroke-dasharray="${4 * k} ${3 * k}"/>`
    for (const z of m.no_mop_zones || []) zones += `<polygon points="${pts(z)}" fill="#3b82f6" fill-opacity=".12" stroke="#3b82f6" stroke-width="${1.5 * k}" stroke-dasharray="${4 * k} ${3 * k}"/>`
    for (const [a, b] of m.virtual_walls || []) {
      const [x1, y1] = S(a[0], a[1]), [x2, y2] = S(b[0], b[1])
      zones += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${danger}" stroke-width="${3 * k}" stroke-linecap="round"/>`
    }
    const busyState = ['cleaning', 'paused', 'returning'].includes(this._stateObj?.state)
    if (busyState) {
      for (const z of m.zones || []) zones += `<polygon points="${pts(z)}" fill="${accent}" fill-opacity=".12" stroke="${accent}" stroke-width="${1.5 * k}"/>`
      if (m.goto_point) {
        const [gx, gy] = S(m.goto_point.x, m.goto_point.y)
        zones += `<circle cx="${gx}" cy="${gy}" r="${6 * k}" fill="none" stroke="${accent}" stroke-width="${2 * k}"/>`
      }
    }
    svg.querySelector('.zones').innerHTML = zones

    let labels = ''
    for (const r of m.rooms) {
      if (!r.cells) continue
      let lx, ly
      if (r.label) [lx, ly] = S(r.label.x, r.label.y)
      else if (r.bbox) [lx, ly] = S((r.bbox.min_x + r.bbox.max_x) / 2, (r.bbox.min_y + r.bbox.max_y) / 2)
      else continue
      const sel = this._mode === 'rooms' && this._selected.has(r.id)
      const order = sel ? [...this._selected].indexOf(r.id) + 1 : 0
      const name = (order && this._selected.size > 1 ? `${order}. ` : '') + (r.name || `#${r.id}`)
      const fs = 12 * k, tw = name.length * fs * 0.58 + 14 * k
      labels += `<g transform="translate(${lx} ${ly})" style="pointer-events:none">
        <rect x="${-tw / 2}" y="${-11 * k}" width="${tw}" height="${22 * k}" rx="${11 * k}" fill="${sel ? accent : 'var(--card-background-color)'}" fill-opacity="${sel ? 1 : 0.88}" stroke="${sel ? 'none' : 'var(--divider-color)'}" stroke-width="${k}"/>
        <text text-anchor="middle" dominant-baseline="central" font-size="${fs}" font-weight="600" font-family="inherit" fill="${sel ? 'var(--text-primary-color, #fff)' : 'var(--primary-text-color)'}">${esc(name)}</text></g>`
    }
    svg.querySelector('.labels').innerHTML = labels

    let charger = ''
    if (m.charger) {
      const [cx, cy] = S(m.charger.x, m.charger.y)
      charger = `<g transform="translate(${cx} ${cy})"><rect x="${-7 * k}" y="${-7 * k}" width="${14 * k}" height="${14 * k}" rx="${4 * k}" fill="var(--card-background-color)" stroke="var(--divider-color)" stroke-width="${k}"/>
        <path d="M${k} ${-4.5 * k} L${-2.5 * k} ${0.8 * k} H${0.2 * k} L${-1 * k} ${4.5 * k} L${2.8 * k} ${-0.8 * k} H0 Z" fill="${accent}"/></g>`
    }
    svg.querySelector('.charger').innerHTML = charger

    this._drawTarget()

    const robotG = svg.querySelector('.robot')
    if (m.robot) {
      const [rx, ry] = S(m.robot.x, m.robot.y)
      const r = 0.17 * g.cpm
      const cleaning = this._stateObj?.state === 'cleaning'
      const sw = Math.max(0.6, 2 * k)
      const inner = `${cleaning ? `<circle r="${r}" fill="${accent}" class="pulse"/>` : ''}
        <circle r="${r}" fill="${this._dark ? '#f3f5f8' : '#fff'}" stroke="${accent}" stroke-width="${sw}"/>
        <circle r="${r * 0.42}" fill="none" stroke="${this._dark ? '#c5cad3' : '#d2d5db'}" stroke-width="${Math.max(0.3, k)}"/>
        <path d="M${r * 0.45} ${-r * 0.32} L${r * 0.95} 0 L${r * 0.45} ${r * 0.32} Z" fill="${accent}"/>`
      if (robotG.dataset.inner !== inner) { robotG.innerHTML = inner; robotG.dataset.inner = inner }
      // CSS transform so the robot glides between map updates
      robotG.style.transform = `translate(${rx}px, ${ry}px) rotate(${-m.robot.angle}deg)`
      robotG.style.display = ''
    } else {
      robotG.style.display = 'none'
    }
  }

  // the zone being drawn / the chosen point
  _drawTarget() {
    const svg = this._svg, g = this._grid
    if (!svg || !g || !this._vb) return
    const k = this._k || this._vb.w / Math.max(1, svg.clientWidth || 400)
    const accent = 'var(--primary-color)'
    let html = ''
    if (this._mode === 'zone' && this._zone) {
      const z = this._zone
      const w = ((z.x1 - z.x0) / g.cpm).toFixed(1), h = ((z.y1 - z.y0) / g.cpm).toFixed(1)
      html += `<rect x="${z.x0}" y="${z.y0}" width="${z.x1 - z.x0}" height="${z.y1 - z.y0}" fill="${accent}" fill-opacity=".18" stroke="${accent}" stroke-width="${2 * k}" stroke-dasharray="${5 * k} ${3 * k}"/>
        <text x="${(z.x0 + z.x1) / 2}" y="${(z.y0 + z.y1) / 2}" text-anchor="middle" dominant-baseline="central" font-size="${12 * k}" font-weight="600" fill="var(--primary-text-color)" style="pointer-events:none">${esc(this._t.zoneSize(w, h))}</text>`
    }
    if (this._mode === 'point' && this._point) {
      const p = this._point
      html += `<g transform="translate(${p.x} ${p.y})"><circle r="${10 * k}" fill="${accent}" fill-opacity=".2"/>
        <circle r="${4.5 * k}" fill="${accent}" stroke="var(--card-background-color)" stroke-width="${1.5 * k}"/></g>`
    }
    svg.querySelector('.target').innerHTML = html
    svg.classList.toggle('draw', this._mode !== 'rooms' && this._canSelect())
  }

  // ---- header / footer ------------------------------------------------------
  _canSelect() {
    const s = this._stateObj?.state
    return !!s && !['cleaning', 'returning', 'paused', 'unavailable'].includes(s)
  }

  _renderChrome() {
    if (!this._built || !this._hass) return
    const t = this._t, so = this._stateObj, root = this.shadowRoot
    const head = root.querySelector('.head'), foot = root.querySelector('.foot')
    const empty = root.querySelector('.empty'), stamp = root.querySelector('.stamp')
    const zoom = root.querySelector('.zoom')

    if (!so) {
      head.innerHTML = ''
      foot.innerHTML = `<div class="err">${esc(t.notFound)}: ${esc(this._config.entity)}</div>`
      return
    }
    const a = so.attributes
    const state = so.state
    const statusText = t.status[state] || state
    const showTitle = this._config.title !== false && this._config.show_header !== false
    const title = typeof this._config.title === 'string' && this._config.title ? this._config.title : a.friendly_name
    const bat = a.battery
    head.innerHTML = showTitle ? `
      <div class="grow">
        <div class="title">${esc(title)}</div>
        <div class="sub"><span class="${state === 'cleaning' ? 'on' : ''}">${esc(statusText)}</span>
          ${a.cleaning_area != null ? `<span><b>${a.cleaning_area}</b> ${t.area}</span>` : ''}
          ${a.cleaning_time != null ? `<span><b>${a.cleaning_time}</b> ${t.min}</span>` : ''}</div>
      </div>
      ${bat != null ? `<div class="battery">${batteryIcon(bat, state === 'docked')}<b>${bat}%</b></div>` : ''}` : ''
    head.style.display = showTitle ? '' : 'none'

    empty.textContent = this._error ? this._error : (this._map ? '' : t.noMap)
    empty.style.display = this._map && !this._error ? 'none' : ''
    zoom.style.display = this._map ? '' : 'none'
    if (this._map?.upload_time) {
      const d = new Date(this._map.upload_time * 1000)
      stamp.textContent = `${t.updated} · ${d.toLocaleTimeString(this._hass.language || undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
      stamp.hidden = false
    } else stamp.hidden = true

    const rooms = this._map ? this._map.rooms.filter((r) => r.cells > 0) : []
    const names = new Map(rooms.map((r) => [r.id, r.name || `#${r.id}`]))
    const sel = [...this._selected]
    const cleaning = state === 'cleaning', paused = state === 'paused', returning = state === 'returning'
    const unavailable = state === 'unavailable'
    const busy = (k) => (this._busy === k ? ' busy' : '')

    const idle = !(cleaning || paused || returning)
    const mode = this._mode
    const modes = idle && this._map ? `<div class="modes" role="group">${['rooms', 'zone', 'point'].map((m) =>
      `<button data-mode="${m}" aria-pressed="${m === mode}">${esc(t.modes[m])}</button>`).join('')}</div>` : ''
    let chips = ''
    if (!idle) {
      const last = (a.last_rooms || []).map((id) => names.get(id)).filter(Boolean)
      chips = last.length ? last.map((n) => `<span class="chip" style="cursor:default">${esc(n)}</span>`).join('') : ''
    } else if (mode === 'zone') {
      chips = `<span class="hint">${esc(t.zoneHint)}</span>${this._zone ? `<button class="link" data-act="clear">${esc(t.clear)}</button>` : ''}`
    } else if (mode === 'point') {
      chips = `<span class="hint">${esc(t.pointHint)}</span>${this._point ? `<button class="link" data-act="clear">${esc(t.clear)}</button>` : ''}`
    } else if (sel.length) {
      chips = sel.map((id, i) => `<button class="chip" data-room="${id}">${sel.length > 1 ? `${i + 1}. ` : ''}${esc(names.get(id) || id)} ✕</button>`).join('') +
        `<button class="link" data-act="clear">${esc(t.clear)}</button>`
    } else if (this._map) {
      chips = `<span class="hint">${esc(t.hint)}</span>`
    }

    let main = ''
    if (cleaning) main = `<button class="btn primary${busy('pause')}" data-act="pause">${icon('pause')}${esc(t.pause)}</button>`
    else if (paused) main = `<button class="btn primary${busy('resume')}" data-act="resume">${icon('play')}${esc(t.resume)}</button>`
    else if (mode === 'zone') main = `<button class="btn primary${busy('zone')}" data-act="zone" ${this._zone && !unavailable ? '' : 'disabled'}>${icon('play')}${esc(t.cleanZone)}</button>`
    else if (mode === 'point') main = `<button class="btn primary${busy('point')}" data-act="point" ${this._point && !unavailable ? '' : 'disabled'}>${icon('play')}${esc(t.goPoint)}</button>`
    else main = `<button class="btn primary${busy('clean')}" data-act="clean" ${sel.length && !unavailable ? '' : 'disabled'}>${icon('play')}${esc(sel.length ? t.cleanN(sel.length) : t.clean)}</button>`
    const dockDisabled = unavailable || state === 'docked' || returning
    foot.innerHTML = `${modes}<div class="chips">${chips}</div>
      <div class="actions">${main}<button class="btn secondary${busy('dock')}" data-act="dock" ${dockDisabled ? 'disabled' : ''}>${icon('home')}${esc(t.dock)}</button></div>
      ${this._cmdError ? `<div class="err">${esc(this._cmdError)}</div>` : ''}`
  }

  async _onFootClick(e) {
    const room = e.target.closest('[data-room]')?.dataset.room
    if (room) { this._selected.delete(Number(room)); this._redrawRaster(); this._drawOverlays(); this._renderChrome(); return }
    const mode = e.target.closest('[data-mode]')?.dataset.mode
    if (mode) {
      this._mode = mode
      this._redrawRaster(); this._drawOverlays(); this._renderChrome()
      return
    }
    const act = e.target.closest('[data-act]')?.dataset.act
    if (!act || e.target.closest('button')?.disabled) return
    if (act === 'clear') {
      if (this._mode === 'zone') this._zone = null
      else if (this._mode === 'point') this._point = null
      else this._selected.clear()
      this._redrawRaster(); this._drawOverlays(); this._renderChrome()
      return
    }
    const entity_id = this._config.entity
    const g = this._grid
    const world = (x, y) => g.toWorld(x, y).map((v) => Math.round(v * 1000) / 1000)
    const calls = {
      clean: () => this._hass.callService('ijai_vacuum', 'clean_rooms', { entity_id, rooms: [...this._selected] }),
      zone: () => {
        const [x1, y1] = world(this._zone.x0, this._zone.y0), [x2, y2] = world(this._zone.x1, this._zone.y1)
        return this._hass.callService('ijai_vacuum', 'clean_zone', { entity_id, x1, y1, x2, y2 })
      },
      point: () => { const [x, y] = world(this._point.x, this._point.y); return this._hass.callService('ijai_vacuum', 'goto', { entity_id, x, y }) },
      pause: () => this._hass.callService('vacuum', 'pause', { entity_id }),
      resume: () => this._hass.callService('vacuum', 'start', { entity_id }),
      dock: () => this._hass.callService('vacuum', 'return_to_base', { entity_id }),
    }
    this._busy = act
    this._cmdError = null
    this._renderChrome()
    try {
      await calls[act]()
      if (act === 'clean') { this._selected.clear(); this._redrawRaster(); this._drawOverlays() }
      if (act === 'zone') this._zone = null
      if (act === 'point') this._point = null
      if (act === 'zone' || act === 'point') this._drawTarget()
    } catch (err) {
      this._cmdError = err?.message || String(err)
    } finally {
      this._busy = null
      this._renderChrome()
    }
  }
}

function icon(name) {
  const p = {
    play: '<path d="M8 5.5v13l10-6.5z" fill="currentColor"/>',
    pause: '<path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" fill="currentColor"/>',
    home: '<path d="M4 11.5 12 5l8 6.5M6.5 10v9h11v-9" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>',
  }[name]
  return `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">${p}</svg>`
}

function batteryIcon(v, charging) {
  const color = v <= 15 ? 'var(--error-color)' : v <= 30 ? 'var(--warning-color, #f4b400)' : 'var(--primary-color)'
  return `<svg viewBox="0 0 28 14" width="26" height="13" aria-hidden="true">
    <rect x=".75" y=".75" width="23.5" height="12.5" rx="3.2" fill="none" stroke="currentColor" stroke-opacity=".4" stroke-width="1.5"/>
    <rect x="25.5" y="4.5" width="2" height="5" rx="1" fill="currentColor" fill-opacity=".4"/>
    <rect x="2.5" y="2.5" width="${Math.max(0, (20 * v) / 100)}" height="9" rx="1.8" fill="${color}"/>
    ${charging ? '<path d="M13.5 2.5 9.5 7.5h3.2l-1.2 4 4-5h-3.2z" fill="var(--card-background-color)"/>' : ''}</svg>`
}

// ---- visual editor: pick the robot from a list, no YAML needed -------------------
const EDITOR_LABELS = {
  en: { entity: 'Robot vacuum', title: 'Title (optional)', show_header: 'Show header', height: 'Map height' },
  ru: { entity: 'Робот-пылесос', title: 'Заголовок (необязательно)', show_header: 'Показывать заголовок', height: 'Высота карты' },
}

class IjaiVacuumMapCardEditor extends HTMLElement {
  setConfig(config) { this._config = { ...config }; this._render() }
  set hass(hass) { this._hass = hass; this._render() }

  _render() {
    if (!this._hass || !this._config) return
    if (!this._form) {
      this._form = document.createElement('ha-form')
      this._form.computeLabel = (s) => (EDITOR_LABELS[(this._hass.language || 'en').startsWith('ru') ? 'ru' : 'en'][s.name] || s.name)
      this._form.addEventListener('value-changed', (ev) => {
        const v = { ...ev.detail.value }
        if (!v.title) delete v.title
        if (v.show_header !== false) delete v.show_header
        this._config = { type: this._config.type, ...v }
        this.dispatchEvent(new CustomEvent('config-changed', { detail: { config: this._config }, bubbles: true, composed: true }))
      })
      this.appendChild(this._form)
    }
    this._form.hass = this._hass
    this._form.schema = [
      { name: 'entity', required: true, selector: { entity: { filter: { domain: 'vacuum', integration: 'ijai_vacuum' } } } },
      { name: 'title', selector: { text: {} } },
      { name: 'show_header', selector: { boolean: {} } },
      { name: 'height', selector: { number: { min: 240, max: 1000, step: 20, mode: 'slider', unit_of_measurement: 'px' } } },
    ]
    this._form.data = { show_header: this._config.title !== false && this._config.show_header !== false, height: 420, ...this._config,
      title: typeof this._config.title === 'string' ? this._config.title : '' }
  }
}

function uiLanguage() {
  try {
    const sel = JSON.parse(localStorage.getItem('selectedLanguage') || 'null')
    return sel || document.querySelector('home-assistant')?.hass?.language || navigator.language || 'en'
  } catch (_) { return navigator.language || 'en' }
}

if (!customElements.get('ijai-vacuum-map-card')) {
  customElements.define('ijai-vacuum-map-card', IjaiVacuumMapCard)
  customElements.define('ijai-vacuum-map-card-editor', IjaiVacuumMapCardEditor)
  const ru = String(uiLanguage()).startsWith('ru')
  window.customCards = window.customCards || []
  window.customCards.push({
    type: 'ijai-vacuum-map-card',
    name: ru ? 'Карта робота-пылесоса (IJAI)' : 'Robot vacuum map (IJAI)',
    description: ru
      ? 'Живая карта: где сейчас робот, выбор комнат нажатием и запуск уборки'
      : 'Live map: where the robot is, tap rooms and start cleaning',
    preview: true,
    // Home Assistant 2026+: offered in "Add to dashboard → Entities → Suggestions" for our robot
    getEntitySuggestion: (hass, entityId) => {
      const st = hass.states[entityId]
      if (!entityId.startsWith('vacuum.') || !st || !Array.isArray(st.attributes.rooms)) return null
      return { label: ru ? 'Карта с выбором комнат' : 'Map with room selection',
        config: { type: 'custom:ijai-vacuum-map-card', entity: entityId } }
    },
    documentationURL: 'https://github.com/desafarik/ha-ijai-vacuum',
  })
  console.info(`%c IJAI-VACUUM-MAP-CARD %c ${VERSION} `, 'background:#10967f;color:#fff;border-radius:3px 0 0 3px', 'background:#444;color:#fff;border-radius:0 3px 3px 0')
}
