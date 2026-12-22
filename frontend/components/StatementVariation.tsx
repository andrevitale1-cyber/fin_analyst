"use client";

import { type KeyboardEvent, type MouseEvent, type PointerEvent, type RefObject, useEffect, useLayoutEffect, useRef, useState } from "react";
import { type Kind, mood, type Variation, variation } from "../lib/variation";

type Spot = { col: string; row: string };
type Range = { col: string; from: string; to: string };

const spotOf = (target: EventTarget | null): Spot | null => {
  const td = target instanceof Element ? target.closest<HTMLElement>("td[data-col]") : null;
  return td ? { col: td.dataset.col!, row: td.dataset.row! } : null;
};
const cellAt = (box: HTMLElement | null, s: Spot) => box?.querySelector<HTMLElement>(`td[data-col="${s.col}"][data-row="${s.row}"]`) ?? null;

const HOLD = 220, SLOP = 8;  // ms a finger rests before its drag selects, and px it may shake meanwhile

/** A run of cells in one column, picked by dragging with the mouse, by resting a finger and then dragging it, by two
 * clicks or taps, or with Shift and the arrow keys. A finger that moves at once scrolls the page or the table, as
 * anywhere else. `rowIds` go from the oldest to the newest. */
export function useCellRange(rowIds: string[], colIds: string[]) {
  const box = useRef<HTMLDivElement>(null), pressed = useRef<Spot | null>(null);
  const [picked, setPicked] = useState<Range | null>(null), [at, setAt] = useState<Spot | null>(null);
  // A range or a focus on a row or column that left the table (another period, a hidden column) no longer counts.
  const range = picked && colIds.includes(picked.col) && rowIds.includes(picked.from) && rowIds.includes(picked.to) ? picked : null;
  const focused = at && colIds.includes(at.col) && rowIds.includes(at.row) ? at : { col: colIds[0], row: rowIds[0] };
  const span = range ? [rowIds.indexOf(range.from), rowIds.indexOf(range.to)].sort((a, b) => a - b) : null;
  const within = (s: Spot) => !!range && !!span && s.col === range.col && rowIds.indexOf(s.row) >= span[0] && rowIds.indexOf(s.row) <= span[1];

  const open = !!range;
  useEffect(() => {
    if (!open) return;
    // On touch this fires for a tap outside, never for a scroll.
    const leave = (e: Event) => { if (!box.current?.contains(e.target as Node)) setPicked(null); };
    window.addEventListener("mousedown", leave);
    return () => window.removeEventListener("mousedown", leave);
  }, [open]);

  const drawn = rowIds.length > 0;
  useEffect(() => {
    const el = box.current;
    if (!drawn || !el) return;
    let from: Spot | null = null, x = 0, y = 0, timer = 0, held = false;
    const drop = () => { window.clearTimeout(timer); from = null; held = false; };
    const start = (e: TouchEvent) => {
      drop();
      const s = e.touches.length === 1 ? spotOf(e.target) : null;
      if (!s) return;
      from = s; x = e.touches[0].clientX; y = e.touches[0].clientY;
      timer = window.setTimeout(() => { held = true; setPicked({ col: s.col, from: s.row, to: s.row }); }, HOLD);
    };
    const move = (e: TouchEvent) => {
      const t = e.touches[0];
      if (!from) return;
      if (!held) { if (Math.hypot(t.clientX - x, t.clientY - y) > SLOP) drop(); return; }
      e.preventDefault();  // the finger is selecting: the page stays still
      // By height alone, so it may wander sideways or past the last row.
      // shortcut: the page does not scroll while selecting, two taps reach a row off the screen; add edge scrolling if asked.
      const trs = [...el.querySelectorAll<HTMLElement>("tbody tr")], tr = trs.find(r => r.getBoundingClientRect().bottom > t.clientY) ?? trs[trs.length - 1];
      setPicked({ col: from.col, from: from.row, to: tr.dataset.row! });
    };
    const end = (e: TouchEvent) => { if (held) e.preventDefault(); drop(); };  // no click after a drag, or it would clear it
    // Safari only lets a listener that is not passive, and was there before the touch, hold the page.
    el.addEventListener("touchstart", start, { passive: true });
    el.addEventListener("touchmove", move, { passive: false });
    el.addEventListener("touchend", end, { passive: false });
    el.addEventListener("touchcancel", drop);
    return () => { drop(); el.removeEventListener("touchstart", start); el.removeEventListener("touchmove", move); el.removeEventListener("touchend", end); el.removeEventListener("touchcancel", drop); };
  }, [drawn]);

  const choose = (s: Spot, extend: boolean) => {
    if (range && s.col === range.col && s.row !== range.from && (extend || range.from === range.to)) setPicked({ ...range, to: s.row });
    else setPicked(within(s) ? null : { col: s.col, from: s.row, to: s.row });
  };
  const body = {
    onPointerDown: (e: PointerEvent) => {
      if (e.pointerType !== "mouse" || e.button !== 0) return;
      pressed.current = spotOf(e.target);
      window.addEventListener("pointerup", () => { pressed.current = null; }, { once: true });
    },
    onPointerOver: (e: PointerEvent) => {
      const start = pressed.current, row = e.target instanceof Element ? e.target.closest<HTMLElement>("tr")?.dataset.row : undefined;
      // The column stays the one where the drag began, even when the pointer wanders sideways.
      if (start && row && (e.buttons & 1) && (row !== start.row || (range?.from === start.row && range.col === start.col))) setPicked({ col: start.col, from: start.row, to: row });
    },
    // A drag that ends on another cell clicks no cell, so only real clicks and taps get here.
    onClick: (e: MouseEvent) => { const s = spotOf(e.target); if (s) choose(s, e.shiftKey); },
    onFocus: (e: { target: EventTarget }) => { const s = spotOf(e.target); if (s) setAt(s); },
    onKeyDown: (e: KeyboardEvent) => {
      const s = spotOf(e.target);
      if (!s) return;
      if (e.key === "Escape") return setPicked(null);
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); return choose(s, e.shiftKey); }
      const down = e.key === "ArrowUp" ? -1 : e.key === "ArrowDown" ? 1 : 0, across = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0;
      if (!down && !across) return;
      e.preventDefault();
      const next = { col: colIds[colIds.indexOf(s.col) + across] ?? s.col, row: rowIds[rowIds.indexOf(s.row) + down] ?? s.row };
      if (e.shiftKey && down) setPicked({ col: s.col, from: range?.col === s.col ? range.from : s.row, to: next.row });
      cellAt(box.current, next)?.focus();
    },
  };
  const cellProps = (row: string, col: string) => {
    const on = within({ row, col }), end = on && (row === range?.from || row === range?.to);
    return { props: { "data-row": row, "data-col": col, "aria-selected": on, tabIndex: focused.row === row && focused.col === col ? 0 : -1 },
      className: `cursor-cell select-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[#5266eb] ${on ? "bg-[#eef0fd]" : "group-hover:bg-[#fafafb]"} ${end ? "shadow-[inset_0_0_0_1px_#5266eb]" : ""}` };
  };
  return { box, range, span, body, cellProps };
}

/** What changed between the two ends of the range, always from the older period to the newer one. `annualize` allows a
 * yearly pace for a span under a year: true between a full year and the last twelve months, never between single
 * quarters, where the season of the year would pass for growth. */
export function VariationBubble({ box, range, id, name, kind, older, newer, format, annualize, en }: { box: RefObject<HTMLDivElement | null>; range: Range | null; id: string; name: string; kind: Kind;
  older: { end: string; label: string; value: number | null | undefined } | null; newer: { end: string; label: string; value: number | null | undefined } | null; format: (v: number, kind: Kind) => string; annualize: boolean; en: boolean }) {
  const bubble = useRef<HTMLDivElement>(null), single = range?.from === range?.to, ready = !!range && !!older && !!newer;
  const v = ready && !single ? variation(id, kind, older, newer) : null;

  // Beside the cell under the pointer; when neither side has room, as on a phone, above the range, where the finger does
  // not cover it. It follows the table's scroll.
  useLayoutEffect(() => {
    const outer = box.current, el = bubble.current;
    if (!outer || !el || !range) return;
    const place = () => {
      const td = cellAt(outer, { col: range.col, row: range.to }), first = cellAt(outer, { col: range.col, row: range.from });
      if (!td || !first) return;
      const o = outer.getBoundingClientRect(), c = td.getBoundingClientRect(), above = Math.min(first.getBoundingClientRect().top, c.top);
      const sticky = td.parentElement?.firstElementChild?.getBoundingClientRect().right ?? o.left, w = el.offsetWidth, h = el.offsetHeight, gap = 8;
      const beside = c.right + gap + w <= o.right ? c.right + gap : c.left - gap - w >= sticky ? c.left - gap - w : null;
      const left = beside ?? Math.min(Math.max(c.left + c.width / 2 - w / 2, o.left), Math.max(o.right - w, o.left));
      const top = beside != null ? Math.max(Math.min(c.top + c.height / 2 - h / 2, o.bottom - h), o.top) : Math.max(above - gap - h, 72);  // 72: clear of the page's own bar
      el.style.left = `${left - o.left}px`;
      el.style.top = `${top - o.top}px`;
      el.style.visibility = c.right <= sticky || c.left >= o.right ? "hidden" : "visible";
    };
    place();
    outer.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => { outer.removeEventListener("scroll", place, true); window.removeEventListener("resize", place); };
  });

  const number = (n: number, digits = 1) => new Intl.NumberFormat(en ? "en-US" : "pt-BR", { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(n);
  const some = (text: string) => /[1-9]/.test(text);  // whether anything is left after rounding: never "+0,0%" or "-0,00x"
  const signed = (text: string, n: number) => !some(text) ? text.replace("-", "") : n > 0 ? `+${text}` : text;
  const unit = kind === "m" ? (en ? "M" : " mi") : "";
  const headline = (r: Variation) => r.deeper ? `${number(Math.abs(r.change))}% ${r.change >= 0 ? (en ? "more negative" : "mais negativo") : (en ? "less negative" : "menos negativo")}`
    : signed(r.unit === "%" ? `${number(r.change)}%` : r.unit === "pp" ? `${number(r.change)} ${en ? "pp" : "p.p."}` : r.unit === "x" ? `${number(r.change, 2)}x` : `${format(r.change, kind)}${unit}`, r.change);
  const periods = ready ? (single ? older.label : `${older.label} → ${newer.label}`) : "";
  const missing = ready && !single && !v ? [older, newer].filter(p => p.value == null || !Number.isFinite(p.value)).map(p => p.label).join(en ? " and " : " e ") : "";
  const flat = !!v && !some(headline(v)), good = v && !flat ? mood(id, v.diff) : 0;
  const main = !ready ? "" : flat ? (en ? "No change" : "Sem variação") : single ? (en ? "Drag to another period, or tap it" : "Arraste até outro período ou toque nele") : v ? headline(v) : en ? `No value in ${missing}` : `Sem valor em ${missing}`;
  // Under a year it is a pace, not a CAGR, and says how many months it comes from.
  const short = !!v && v.years < 1, months = v ? Math.max(1, Math.round(v.years * 12)) : 0;
  const rate = !v || flat || v.yearly == null || (short && !annualize) ? "" : signed(v.unit === "%" ? `${number(v.yearly)}%` : v.unit === "pp" ? `${number(v.yearly)} ${en ? "pp" : "p.p."}` : `${number(v.yearly, 2)}x`, v.yearly);
  const yearly = !rate ? "" : short ? `${en ? `Annualized pace (${months} ${months === 1 ? "month" : "months"})` : `Ritmo anualizado (${months} ${months === 1 ? "mês" : "meses"})`}: ${rate}`
    : `${v?.unit === "%" ? "CAGR" : en ? "Average" : "Média"} ${rate} ${en ? "a year" : "ao ano"}`;
  const why = flat ? "" : v?.why === "zero" ? (en ? "It started at zero, so there is no percentage" : "Partiu de zero, então não há porcentagem") : v?.why === "crossed" ? (en ? "It changed sign, so a percentage would mislead" : "Trocou de sinal, então a porcentagem enganaria")
    : short && !annualize && v?.yearly != null ? (en ? "Less than a year, so no yearly rate" : "Menos de um ano, então sem taxa anual") : "";
  const values = v && older && newer ? `${format(older.value!, kind)} → ${format(newer.value!, kind)}${unit}` : "";
  return <>
    <p role="status" className="sr-only">{ready ? [`${name}, ${periods}`, main, yearly, why, values].filter(Boolean).join("; ") : ""}</p>
    {ready && <div ref={bubble} aria-hidden="true" className="pointer-events-none absolute z-[15] w-max max-w-[230px] rounded-xl border border-[#e6e6eb] bg-white px-3 py-2 text-left text-xs text-[#70707d] shadow-lg">
      <p className="font-medium text-[#4a4a57]">{name}</p>
      <p>{periods}</p>
      <p className={v ? `mt-1 text-lg font-semibold tabular-nums ${good > 0 ? "text-[#1f8a4c]" : good < 0 ? "text-[#b83535]" : "text-[#1e1e2a]"}` : "mt-1 text-sm text-[#1e1e2a]"}>{main}</p>
      {yearly && <p className="text-sm tabular-nums text-[#2c2c38]">{yearly}</p>}
      {why && <p>{why}</p>}
      {values && <p className="tabular-nums">{values}</p>}
    </div>}
  </>;
}
