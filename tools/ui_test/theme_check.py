"""Theme audit in headless Chrome.

For every page (with an answer selected) and several screen sizes:
  - every visible element's computed text, background and border
    colours are collected; any colour with a purple, violet or berry hue
    (the previous themes) is reported;
  - text contrast against the nearest opaque background is measured
    (WCAG; 4.5:1 for normal text, 3:1 for large or bold-large text);
  - horizontal overflow is checked.

python tools/ui_test/theme_check.py
"""

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import ask, nav  # noqa: E402

AUDIT_JS = r"""
(() => {
  const parse = c => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null;
    const p = m[1].split(',').map(x => parseFloat(x)); return {r:p[0], g:p[1], b:p[2], a: p.length > 3 ? p[3] : 1}; };
  const hsl = ({r,g,b}) => { r/=255; g/=255; b/=255; const max=Math.max(r,g,b), min=Math.min(r,g,b);
    let h=0, s=0; const l=(max+min)/2; const d=max-min;
    if (d) { s = l > .5 ? d/(2-max-min) : d/(max+min);
      h = max===r ? (g-b)/d + (g<b?6:0) : max===g ? (b-r)/d+2 : (r-g)/d+4; h*=60; }
    return {h, s, l}; };
  const lum = ({r,g,b}) => { const f = v => { v/=255; return v <= .03928 ? v/12.92 : Math.pow((v+.055)/1.055, 2.4); };
    return .2126*f(r) + .7152*f(g) + .0722*f(b); };
  const bgOf = el => { while (el) { const c = parse(getComputedStyle(el).backgroundColor);
      if (c && c.a > 0.9) return c; el = el.parentElement; } return {r:255,g:255,b:255,a:1}; };
  const purple = c => { if (!c || c.a < 0.05) return false; const x = hsl(c); return x.s > 0.25 && x.h >= 245 && x.h <= 345; };
  const out = {purple: [], contrast: [], checked: 0};
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect(); const st = getComputedStyle(el);
    if (!r.width || !r.height || st.visibility === 'hidden' || st.display === 'none') continue;
    if (el.closest('svg') && el.tagName !== 'svg') continue;
    out.checked++;
    for (const prop of ['color', 'backgroundColor', 'borderTopColor', 'borderLeftColor']) {
      if (prop.startsWith('border') && parseFloat(st[prop.replace('Color','Width')]) === 0) continue;
      const c = parse(st[prop]);
      if (purple(c)) out.purple.push(`${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}.${[...el.classList].join('.')} ${prop} ${st[prop]}`);
    }
    const ownText = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (ownText && !el.closest('pre, code, .check-output, .hljs')) {
      const fg = parse(st.color); const bg = bgOf(el);
      if (fg && fg.a > 0.5) {
        const L1 = lum(fg), L2 = lum(bg); const ratio = (Math.max(L1,L2)+.05)/(Math.min(L1,L2)+.05);
        const size = parseFloat(st.fontSize), bold = parseInt(st.fontWeight) >= 700;
        const large = size >= 24 || (bold && size >= 18.66);
        const need = large ? 3 : 4.5;
        if (ratio < need - 0.05) out.contrast.push(`${ratio.toFixed(2)} < ${need}: ${el.tagName.toLowerCase()}.${[...el.classList].join('.')} "${el.textContent.trim().slice(0,40)}" ${st.color} on rgb(${bg.r},${bg.g},${bg.b})`);
      }
    }
  }
  out.overflow = document.documentElement.scrollWidth > innerWidth + 1;
  return out;
})()
"""


async def main():
    server = start_server(os.path.join(tempfile.mkdtemp(), "history.db"))
    browser = Browser()
    problems = 0
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(0.8)
        await ask(page, "What is inheritance in Java?")
        await ask(page, "Solve 2x + 3 = 11.")

        for width, height, mobile in ((1400, 900, False), (1024, 768, False), (820, 1180, False), (390, 844, True)):
            await page.viewport(width, height, mobile=mobile)
            for view in ("home", "courses", "ask", "hallucination", "reliability", "history", "about"):
                if width <= 900:
                    await page.click("#menuBtn")
                    await asyncio.sleep(0.4)
                await nav(page, view)
                await asyncio.sleep(0.5)
                if view == "hallucination":
                    await page.eval("document.querySelectorAll('details').forEach(d => d.open = true)")
                    await asyncio.sleep(0.2)
                result = await page.eval(AUDIT_JS)
                bad = len(result["purple"]) + len(result["contrast"]) + int(result["overflow"])
                problems += bad
                print(f"{width}x{height} {view:13} checked {result['checked']:4} elements · "
                      f"old-theme colours {len(result['purple'])} · contrast issues {len(result['contrast'])} · "
                      f"overflow {result['overflow']}", flush=True)
                for line in (result["purple"] + result["contrast"])[:8]:
                    print("     ", line)
                await page.screenshot(os.path.join(SHOTS, f"theme-{width}-{view}.png"))

        # drawer and dialog states
        await page.click("#menuBtn")
        await asyncio.sleep(0.4)
        result = await page.eval(AUDIT_JS)
        print("390 drawer open: old-theme", len(result["purple"]), "contrast", len(result["contrast"]))
        for line in (result["purple"] + result["contrast"])[:8]:
            print("     ", line)
        problems += len(result["purple"]) + len(result["contrast"])
        await page.screenshot(os.path.join(SHOTS, "theme-390-drawer.png"))

        await page.viewport(1400, 900)
        await page.press("Escape", "Escape", 27)
        await nav(page, "history")
        await page.click("#clearHistoryBtn")
        await asyncio.sleep(0.4)
        await page.screenshot(os.path.join(SHOTS, "theme-1400-dialog.png"))
        await page.click('#confirmDialog button[value="cancel"]')

        print("JS errors:", page.errors)
        problems += len(page.errors)
    finally:
        browser.stop()
        server.terminate()

    print("\nTHEME CHECK:", "PASS" if problems == 0 else f"{problems} problems")


if __name__ == "__main__":
    asyncio.run(main())
