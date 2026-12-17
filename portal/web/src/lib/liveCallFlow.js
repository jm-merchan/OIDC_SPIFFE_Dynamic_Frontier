import { t } from "./i18n";
import { labIdentity } from "../components/trace/types";

// Floating sequence diagram and panel positioning from the Lumen demo.
export default {
  props: {snapshot: Object, messages: Object, locale: String, panelId: String},
  data() { return {expanded: false, trace: '', calls: [], actors: [], layerId: '', bottom: 18, panelWidth: 0, panelHeight: 400, panelMax: 0, heightLimit: 700, size: {w: 0, h: 0, full: false}}; },
  computed: {
    layerCall() {
      const vault = this.calls.filter(this.inspectable);
      return vault.find(call => call.id === this.layerId) || vault.at(-1);
    },
    layerOutcome() {
      const code = this.layerCall?.http_status;
      if (code === 403) return t('Denegado · HTTP 403');
      if (code >= 200 && code < 300) return t('Permitido · HTTP {code}', {code});
      return t(this.layerCall?.active ? 'En curso…' : 'Sin dictamen');
    },
    lastDestination() {
      const call = this.calls.at(-1);
      return this.actors.find(a => a.id === call?.target)?.name || '';
    },
    // One column per actor, wide enough for its pill; with many actors the diagram scrolls sideways instead of clipping names.
    width() { return Math.max(276, this.actors.length * 124, this.panelWidth); },
    // The size dragged by the person (0 = automatic), kept inside the window. Automatic: the limits worked out by place().
    panelStyle() {
      const {w, h, full} = this.size;
      return {
        width: full ? 'calc(100vw - 36px)' : w ? Math.max(300, w) + 'px' : null,
        maxWidth: !full && !w && this.panelMax ? this.panelMax + 'px' : null,
        height: full ? this.heightLimit + 'px' : h ? Math.max(240, h) + 'px' : null,
        maxHeight: (full || h ? this.heightLimit : Math.min(this.panelHeight, this.heightLimit)) + 'px',
      };
    },
    stateLabel() { return this.snapshot.busy ? this.messages.running : this.snapshot.traceId ?
      (this.snapshot.failed ? this.messages.failed : this.messages.done) : this.messages.waiting; },
  },
  watch: {snapshot: {immediate: true, handler(value) { this.sync(value); }}},
  methods: {
    t, labIdentity,
    actorName(id) { return this.actors.find(a => a.id === id)?.name || id; },
    inspectable(call) { return call.target === 'vault' && !!call.layers && ['obo', 'agent'].includes(call.layer_mode); },
    arrowHead(from, to, y) {
      const direction = this.x(to) >= this.x(from) ? 1 : -1;
      return `translate(${this.x(to)}, ${y}) scale(${direction}, 1)`;
    },
    sync(value) {
      const reset = this.trace !== value.traceId || !value.authenticated;
      if (reset) { this.calls = []; this.actors = []; this.layerId = ''; this.trace = value.traceId || ''; }
      const seen = new Map(this.calls.map(c => [c.id, c]));
      // Retain object identity for existing arrows; a completed span updates its
      // return in place. A new trace never inherits arrows from its predecessor.
      let added = 0;
      this.calls = (value.calls || []).map(c => Object.assign(seen.get(c.id) || {delay: Math.min(added++ * 60, 240)}, c));
      this.actors = value.actors || [];
      if (!value.authenticated) this.expanded = false;
      this.$nextTick?.(() => {
        if (this.expanded && this.$refs.scroll && this.followTail !== false)
          this.$refs.scroll.scrollTop = this.$refs.scroll.scrollHeight;
        this.place();
      });
    },
    x(id) { return (this.actors.findIndex(a => a.id === id) + .5) * this.width / Math.max(1, this.actors.length); },
    ms(value) { return new Intl.NumberFormat(this.locale, {maximumFractionDigits: 1}).format(value) + ' ms'; },
    result(call) {
      if (call.active) return this.messages.pending;
      const response = call.protocol === 'mysql' && call.result_label ? t(call.result_label)
        : call.http_status ? 'HTTP ' + call.http_status
        : call.state === 'error' ? this.messages.error
        : call.response_recorded ? this.messages.finished : this.messages.noResponse;
      return Number.isFinite(call.duration_ms) ? response + ' · ' + this.ms(call.duration_ms) : response;
    },
    toggle() {
      this.expanded = !this.expanded;
      this.followTail = true;
      this.$nextTick(() => this.place());
    },
    onScroll() {
      const el = this.$refs.scroll;
      this.followTail = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
    },
    // The panel is anchored bottom-right, so it grows towards the top-left corner, where the handle is.
    saveSize() {
      try { localStorage.setItem('lumen.liveflow.size', JSON.stringify(this.size)); } catch { /* private mode */ }
    },
    resizeTo(w, h) {
      this.size = {w: Math.min(window.innerWidth - 32, Math.max(300, Math.round(w))),
                   h: Math.min(this.heightLimit, Math.max(240, Math.round(h))), full: false};
      this.$nextTick?.(() => this.place());
    },
    startResize(event) {
      if (!event.isPrimary || event.button !== 0) return;
      const panel = event.currentTarget.closest('.lcf-panel').getBoundingClientRect();
      this.drag = {id: event.pointerId, x: event.clientX, y: event.clientY, w: panel.width, h: panel.height};
      this.dragged = false;
      event.currentTarget.setPointerCapture(event.pointerId);
    },
    moveResize(event) {
      if (this.drag?.id !== event.pointerId) return;
      const {x, y, w, h} = this.drag;
      const dx = x - event.clientX, dy = y - event.clientY;
      if (!this.dragged && Math.max(Math.abs(dx), Math.abs(dy)) < 4) return;
      this.dragged = true;
      this.resizeTo(w + dx, h + dy);
    },
    endResize(event) {
      if (this.drag?.id !== event.pointerId) return;
      if (this.dragged) this.saveSize();
      this.drag = null;
    },
    toggleSize(event) {
      if (event.detail && this.dragged) return;
      this.size = {...this.size, full: !this.size.full};
      this.saveSize();
      this.$nextTick(() => this.place());
    },
    resetSize() {
      this.size = {w: 0, h: 0, full: false};
      try { localStorage.removeItem('lumen.liveflow.size'); } catch { /* private mode */ }
      this.$nextTick(() => this.place());
    },
    nudgeSize(event) {
      const step = {ArrowLeft: [24, 0], ArrowRight: [-24, 0], ArrowUp: [0, 24], ArrowDown: [0, -24]}[event.key];
      if (!step) return;
      const panel = event.currentTarget.closest('.lcf-panel').getBoundingClientRect();
      this.resizeTo(panel.width + step[0], panel.height + step[1]);
      this.saveSize();
      event.preventDefault();
    },
    place() {
      if (!this.$el?.getBoundingClientRect) return;
      if (this.$refs.scroll) this.panelWidth = this.$refs.scroll.clientWidth;
      const composer = document.querySelector('.composer');
      // Collapsed, only the chip counts: the panel may still be in the DOM while its leave transition runs, and
      // measuring it would keep the chip docked above the composer after it closes.
      const box = (this.expanded ? this.$el : this.$refs.toggle || this.$el).getBoundingClientRect();
      const input = composer?.getBoundingClientRect();
      // Reserve space above the visible composer, including mobile keyboards.
      const viewport = window.visualViewport;
      const height = viewport ? viewport.height + viewport.offsetTop : window.innerHeight;
      const keyboard = Math.max(0, window.innerHeight - height);
      this.bottom = 18 + keyboard;
      // 60 % of the viewport, but never so little on a short window that the calls are squeezed out by the heading.
      const tall = viewport?.height || window.innerHeight;
      this.heightLimit = Math.max(1, tall - (this.$refs.toggle?.offsetHeight || 44) - 44);
      this.panelHeight = Math.max(tall * .6, Math.min(tall - 110, 440));
      // Desktop: when the open panel would only clip the composer's right end and there is room beside it, narrow the
      // panel into that room and keep it at the bottom, rather than squeezing it into the strip above the composer.
      // A size chosen by the person wins over both automatic placements: the panel stays at the bottom corner.
      if (this.size.full || this.size.w || this.size.h) { if (this.panelMax) this.panelMax = 0; return; }
      const room = window.innerWidth - (input?.right ?? 0) - 18 - 12;
      const beside = !!input && this.expanded && room >= 320;
      const max = beside ? Math.min(590, Math.floor(room)) : 0;
      if (max !== this.panelMax) { this.panelMax = max; this.$nextTick?.(() => this.place()); }
      if (beside) return;
      if (input && input.top < height && input.bottom > 0 && input.right > box.left && input.left < box.right) {
        const above = input.top - (viewport?.offsetTop || 0) - 82;
        const below = height - input.bottom - 82;
        if (above >= 180 || above >= below) {
          this.bottom = Math.max(18 + keyboard, window.innerHeight - input.top + 12);
          this.panelHeight = Math.min(this.panelHeight, Math.max(100, above));
        } else {
          this.panelHeight = Math.min(this.panelHeight, Math.max(100, below));
        }
      }
    },
  },
  mounted() {
    this.followTail = true;
    try {
      const saved = JSON.parse(localStorage.getItem('lumen.liveflow.size') || 'null');
      if (saved && Number.isFinite(saved.w) && Number.isFinite(saved.h)) this.size = {w: saved.w, h: saved.h, full: saved.full === true};
    } catch { /* keep the automatic size */ }
    this.reposition = () => this.place();
    this.escape = event => { if (event.key === 'Escape' && this.expanded) { this.expanded = false; this.$refs.toggle.focus(); } };
    window.addEventListener('resize', this.reposition);
    window.addEventListener('scroll', this.reposition, {passive: true, capture: true});
    window.visualViewport?.addEventListener('resize', this.reposition);
    document.addEventListener('keydown', this.escape);
    this.resizeObserver = new ResizeObserver(this.reposition);
    this.resizeObserver.observe(document.body);
    const composer = document.querySelector('.composer');
    if (composer) this.resizeObserver.observe(composer);
    this.place();
  },
  beforeUnmount() {
    window.removeEventListener('resize', this.reposition);
    window.removeEventListener('scroll', this.reposition, true);
    window.visualViewport?.removeEventListener('resize', this.reposition);
    document.removeEventListener('keydown', this.escape);
    this.resizeObserver?.disconnect();
  },
};
