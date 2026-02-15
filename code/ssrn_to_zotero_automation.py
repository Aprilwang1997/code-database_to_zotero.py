import time
import argparse
from dataclasses import dataclass
from typing import List, Tuple, Optional, Set

import pyautogui as pag
from pynput import keyboard
import pyperclip


# ======================================================================
# Notes / Safety
# ======================================================================
# - Move mouse to TOP-LEFT corner to trigger PyAutoGUI FAILSAFE.
# - Make sure Chrome zoom stays constant during the whole run.
# - This script uses template matching; icon templates are captured by you.
# - SSRN may show verification/captcha pages; script will wait and/or skip.
# ======================================================================

pag.FAILSAFE = True
pag.PAUSE = 0.05


# ======================================================================
# Runtime configuration (can be overridden by CLI args)
# ======================================================================
DEFAULT_CONF_LEVELS = [0.90, 0.86, 0.82, 0.78, 0.74, 0.70, 0.66, 0.62]


@dataclass
class Config:
    start_at_page: int = 1
    total_pages: int = 9

    max_wait_verify: int = 25
    wait_step: float = 2.0

    # Zotero Connector hotkey (change if yours differs)
    zotero_hotkey: Tuple[str, str] = ("ctrl", "z")

    open_delay: float = 1.4
    save_delay: float = 1.1
    after_close_delay: float = 0.35

    conf_levels: List[float] = None
    use_grayscale: bool = True

    # click offset: icon center -> title area click
    title_dx: int = 240
    title_dy: int = -5
    fallback_offsets: List[Tuple[int, int]] = None

    scroll_key: str = "pagedown"
    render_wait: float = 0.9

    scan_rounds: int = 3
    scan_gap: float = 0.35

    dedup_dist: int = 12
    tab_switch_retry: int = 4

    # page end detection
    no_new_url_scroll_limit: int = 10
    max_empty_icon_screens: int = 10

    # internal safety
    max_loop_rounds: int = 260


def build_default_config() -> Config:
    cfg = Config()
    cfg.conf_levels = DEFAULT_CONF_LEVELS.copy()
    cfg.fallback_offsets = [
        (cfg.title_dx, cfg.title_dy),
        (cfg.title_dx - 70, cfg.title_dy - 6),
        (cfg.title_dx + 80, cfg.title_dy - 2),
        (cfg.title_dx + 120, cfg.title_dy + 6),
    ]
    return cfg


# ======================================================================
# F8 capture (user-guided)
# ======================================================================
_positions: List[Tuple[int, int]] = []
_done: bool = False


def _on_press(key):
    global _done
    try:
        if key == keyboard.Key.f8:
            x, y = pag.position()
            _positions.append((x, y))
            print(f"[CAPTURE] {len(_positions)}: (x={x}, y={y})")
        elif key == keyboard.Key.esc:
            _done = True
            return False
    except Exception:
        pass


def capture_positions(n_needed: int, tip: str) -> List[Tuple[int, int]]:
    """
    Press F8 to capture mouse positions. Press ESC to stop early.
    """
    global _positions, _done
    _positions = []
    _done = False

    print("\n" + "=" * 100)
    print(tip)
    print(f"Move your mouse to the target location(s), press F8 to record. Need {n_needed} point(s). Press ESC to abort.")
    print("=" * 100)

    with keyboard.Listener(on_press=_on_press) as listener:
        while not _done and len(_positions) < n_needed:
            time.sleep(0.05)
        listener.stop()

    if len(_positions) < n_needed:
        raise RuntimeError(f"Captured only {len(_positions)} point(s); need {n_needed}.")
    return _positions[:n_needed]


# ======================================================================
# Basic actions
# ======================================================================
def focus(x: int, y: int):
    pag.click(x, y)
    time.sleep(0.10)


def ctrl_click(x: int, y: int):
    pag.keyDown("ctrl")
    pag.click(x, y)
    pag.keyUp("ctrl")


def ctrl_double_click(x: int, y: int):
    pag.keyDown("ctrl")
    pag.doubleClick(x, y, interval=0.08)
    pag.keyUp("ctrl")


def go_top(fx: int, fy: int):
    focus(fx, fy)
    pag.hotkey("ctrl", "home")
    time.sleep(0.7)


def key_scroll(cfg: Config, fx: int, fy: int, n: int = 1):
    focus(fx, fy)
    for _ in range(n):
        pag.press(cfg.scroll_key)
        time.sleep(0.25)


# ======================================================================
# Template capture (two icons)
# ======================================================================
def capture_icon_template(save_path: str, tip: str) -> str:
    (x1, y1), (x2, y2) = capture_positions(
        2,
        tip=tip + "\nCapture TOP-LEFT with F8, then BOTTOM-RIGHT with F8. Crop tightly around the icon (avoid too much white margin)."
    )

    left = min(x1, x2)
    top = min(y1, y2)
    w = abs(x2 - x1)
    h = abs(y2 - y1)

    # avoid too tiny templates
    min_w, min_h = 38, 38
    if w < min_w:
        left = max(0, left - (min_w - w) // 2)
        w = min_w
    if h < min_h:
        top = max(0, top - (min_h - h) // 2)
        h = min_h

    img = pag.screenshot(region=(left, top, w, h))
    img.save(save_path)
    print(f"[INFO] Template saved: {save_path} (region={left},{top},{w},{h})")
    return save_path


# ======================================================================
# Icon detection (never throws)
# ======================================================================
def _dist(a: Tuple[int, int], b: Tuple[int, int]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def dedup_points(cfg: Config, pts: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    for p in sorted(pts, key=lambda x: (x[1], x[0])):
        if all(_dist(p, q) > cfg.dedup_dist for q in out):
            out.append(p)
    return out


def safe_locate_all(template_path: str, region: Tuple[int, int, int, int], conf: float, use_grayscale: bool):
    try:
        locs = list(
            pag.locateAllOnScreen(
                template_path,
                confidence=conf,
                grayscale=use_grayscale,
                region=region,
            )
        )
        return locs
    except Exception:
        return []


def find_icons_for_template(cfg: Config, template_path: str, region: Tuple[int, int, int, int]) -> Tuple[List[Tuple[int, int]], Optional[float]]:
    for conf in cfg.conf_levels:
        locs = safe_locate_all(template_path, region, conf, cfg.use_grayscale)
        if locs:
            centers = [pag.center(l) for l in locs]
            centers = dedup_points(cfg, centers)
            centers.sort(key=lambda x: x[1])  # top to bottom
            return centers, conf
    return [], None


def find_all_icons_multi(
    cfg: Config,
    doc_tpl: str,
    minus_tpl: str,
    region: Tuple[int, int, int, int],
) -> Tuple[List[Tuple[int, int]], Optional[float]]:
    all_pts: List[Tuple[int, int]] = []
    used_conf: Optional[float] = None

    for _ in range(cfg.scan_rounds):
        pts1, c1 = find_icons_for_template(cfg, doc_tpl, region)
        pts2, c2 = find_icons_for_template(cfg, minus_tpl, region)

        if c1 is not None:
            used_conf = c1 if used_conf is None else min(used_conf, c1)
        if c2 is not None:
            used_conf = c2 if used_conf is None else min(used_conf, c2)

        all_pts.extend(pts1)
        all_pts.extend(pts2)
        time.sleep(cfg.scan_gap)

    all_pts = dedup_points(cfg, all_pts)
    all_pts.sort(key=lambda x: x[1])
    return all_pts, used_conf


# ======================================================================
# URL / Tab / Verify detection
# ======================================================================
def get_current_url() -> str:
    pag.hotkey("ctrl", "l")
    time.sleep(0.05)
    pag.hotkey("ctrl", "c")
    time.sleep(0.06)
    return pyperclip.paste().strip()


def switch_to_new_tab(cfg: Config) -> Optional[str]:
    """
    Switch to the newly opened tab (Ctrl+Tab), and return its URL.
    If we are still on the search results tab after retries, return None.
    """
    for _ in range(cfg.tab_switch_retry):
        pag.hotkey("ctrl", "tab")
        time.sleep(cfg.open_delay)
        url = get_current_url()
        if "searchresults.cfm" not in url.lower():
            return url
    return None


def page_looks_like_verify_or_hold(url: str) -> bool:
    u = (url or "").lower()
    keys = ["captcha", "verify", "robot", "challenge", "cloudflare", "areyouahuman"]
    return any(k in u for k in keys)


def wait_until_not_verify(cfg: Config) -> Tuple[bool, str]:
    """
    Wait until the page is not a verification/captcha page.
    Returns (ok, url). ok=False means failed / timed out / bounced back.
    """
    start = time.time()
    while True:
        url = get_current_url()

        # if we got bounced back to search results, treat as failure
        if "searchresults.cfm" in (url or "").lower():
            return False, url

        # if verification-like URL, wait up to max_wait_verify
        if page_looks_like_verify_or_hold(url):
            if time.time() - start > cfg.max_wait_verify:
                return False, url
            time.sleep(cfg.wait_step)
            continue

        # small stabilization window
        if time.time() - start < 2.0:
            time.sleep(0.4)
            continue

        return True, url


def save_and_close_tab(cfg: Config):
    pag.hotkey(*cfg.zotero_hotkey)
    time.sleep(cfg.save_delay)
    pag.hotkey("ctrl", "w")
    time.sleep(cfg.after_close_delay)


# ======================================================================
# Open item (URL dedup + verify waiting)
# ======================================================================
def open_item_from_icon(
    cfg: Config,
    ix: int,
    iy: int,
    list_fx: int,
    list_fy: int,
    seen_urls: Set[str],
) -> Tuple[str, Optional[str]]:
    """
    Try multiple offsets to click the title area (Ctrl+click) to open in new tab.
    Returns: ("OK"|"DUPLICATE"|"FAIL", url or None)
    """
    focus(list_fx, list_fy)

    for (dx, dy) in cfg.fallback_offsets:
        tx, ty = ix + dx, iy + dy
        ctrl_click(tx, ty)
        time.sleep(0.20)

        url = switch_to_new_tab(cfg)
        if url is None:
            focus(list_fx, list_fy)
            continue

        ok, final_url = wait_until_not_verify(cfg)
        if not ok:
            pag.hotkey("ctrl", "w")
            time.sleep(0.2)
            focus(list_fx, list_fy)
            continue

        if final_url in seen_urls:
            pag.hotkey("ctrl", "w")
            time.sleep(0.2)
            focus(list_fx, list_fy)
            return "DUPLICATE", final_url

        return "OK", final_url

    # final fallback: Ctrl+double click
    tx, ty = ix + cfg.title_dx, iy + cfg.title_dy
    ctrl_double_click(tx, ty)
    time.sleep(0.25)

    url = switch_to_new_tab(cfg)
    if url is None:
        return "FAIL", None

    ok, final_url = wait_until_not_verify(cfg)
    if not ok:
        pag.hotkey("ctrl", "w")
        time.sleep(0.2)
        focus(list_fx, list_fy)
        return "FAIL", None

    if final_url in seen_urls:
        pag.hotkey("ctrl", "w")
        time.sleep(0.2)
        focus(list_fx, list_fy)
        return "DUPLICATE", final_url

    return "OK", final_url


# ======================================================================
# Main
# ======================================================================
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Automate SSRN search results -> open each item -> save to Zotero via hotkey -> close tab."
    )

    p.add_argument("--start-at-page", type=int, default=1, help="Start page index (1-based).")
    p.add_argument("--total-pages", type=int, default=9, help="Total pages to process (1-based).")

    p.add_argument("--zotero-hotkey", type=str, default="ctrl+z", help="Zotero save hotkey, e.g., 'ctrl+z' or 'ctrl+shift+s'.")
    p.add_argument("--max-wait-verify", type=int, default=25, help="Max seconds to wait on verification/captcha pages.")
    p.add_argument("--sleep-between-scroll", type=float, default=0.9, help="Wait seconds after each scroll for rendering.")

    return p.parse_args()


def parse_hotkey(h: str) -> Tuple[str, ...]:
    parts = [x.strip().lower() for x in h.split("+") if x.strip()]
    if not parts:
        raise ValueError("Invalid hotkey format.")
    return tuple(parts)


def main():
    args = parse_args()
    cfg = build_default_config()
    cfg.start_at_page = args.start_at_page
    cfg.total_pages = args.total_pages
    cfg.zotero_hotkey = parse_hotkey(args.zotero_hotkey)  # type: ignore
    cfg.max_wait_verify = args.max_wait_verify
    cfg.render_wait = args.sleep_between_scroll

    print("Preparation checklist:")
    print("1) Chrome maximized, zoom fixed (recommended 100%).")
    print("2) SSRN results page opened at the top of page 1.")
    print("3) Zotero Connector installed and works on paper pages.")
    print("4) Zotero save hotkey is set to:", "+".join(cfg.zotero_hotkey))
    print("5) Emergency stop: move mouse to TOP-LEFT corner.")
    time.sleep(2)

    # 4 points: focus point, next button, region top-left, region bottom-right
    (list_fx, list_fy), (next_x, next_y), (rx1, ry1), (rx2, ry2) = capture_positions(
        4,
        tip=(
            "Capture 4 points in order:\n"
            "① a blank area inside the results list (for focus/scroll)\n"
            "② the 'Next' (or page navigation) button you can click\n"
            "③ TOP-LEFT corner of the list region (must include icons)\n"
            "④ BOTTOM-RIGHT corner of the list region (must include icons)"
        ),
    )

    region_left = min(rx1, rx2)
    region_top = min(ry1, ry2)
    region_w = abs(rx2 - rx1)
    region_h = abs(ry2 - ry1)
    search_region = (region_left, region_top, region_w, region_h)
    print(f"[INFO] Search region = {search_region}")

    doc_tpl = capture_icon_template(
        "icon_doc.png",
        tip="Template 1/2: capture the DOCUMENT/PAPER icon (left-side small icon for a paper).",
    )
    minus_tpl = capture_icon_template(
        "icon_minus.png",
        tip="Template 2/2: capture the CIRCLE-MINUS icon (the '—' style icon you mentioned).",
    )

    print("\n[INFO] Automation starts in 5 seconds...")
    print("[INFO] Emergency stop: move mouse to TOP-LEFT corner.")
    time.sleep(5)

    seen_urls: Set[str] = set()

    for p in range(cfg.start_at_page, cfg.total_pages + 1):
        print(f"\n===== PAGE {p}/{cfg.total_pages} =====")
        go_top(list_fx, list_fy)

        saved = 0
        empty_icon_screens = 0
        no_new_url_scrolls = 0
        last_seen_count = len(seen_urls)

        log_path = f"ssrn_saved_urls_page{p}.txt"
        with open(log_path, "w", encoding="utf-8") as logf:
            loop_round = 0

            while True:
                loop_round += 1
                if loop_round > cfg.max_loop_rounds:
                    print("[STOP] Safety stop: too many loop rounds (likely stuck).")
                    break

                focus(list_fx, list_fy)
                icons, used_conf = find_all_icons_multi(cfg, doc_tpl, minus_tpl, search_region)

                if not icons:
                    empty_icon_screens += 1
                    print(f"[WARN] No icons detected on this screen (empty={empty_icon_screens}/{cfg.max_empty_icon_screens}). Scrolling...")
                    if empty_icon_screens >= cfg.max_empty_icon_screens:
                        print("[STOP] Too many empty screens. Usually due to template/zoom/region mismatch. Re-capture templates and confirm Chrome zoom.")
                        break
                    key_scroll(cfg, list_fx, list_fy, 1)
                    time.sleep(cfg.render_wait)
                    continue
                else:
                    empty_icon_screens = 0
                    if used_conf is not None:
                        print(f"[INFO] icons_found={len(icons)} | confidence≈{used_conf}")

                for (ix, iy) in icons:
                    status, url = open_item_from_icon(cfg, ix, iy, list_fx, list_fy, seen_urls)

                    if status == "FAIL":
                        continue
                    if status == "DUPLICATE":
                        continue

                    # OK
                    assert url is not None
                    seen_urls.add(url)
                    logf.write(url + "\n")
                    logf.flush()

                    save_and_close_tab(cfg)
                    saved += 1
                    print(f"  saved {saved} (page {p})")

                # Detect whether new URLs were added this scroll
                if len(seen_urls) > last_seen_count:
                    last_seen_count = len(seen_urls)
                    no_new_url_scrolls = 0
                else:
                    no_new_url_scrolls += 1

                # Stop if multiple scrolls in a row add no new URLs
                if no_new_url_scrolls >= cfg.no_new_url_scroll_limit:
                    print(f"[INFO] Likely end of page: {cfg.no_new_url_scroll_limit} consecutive scrolls with no new items. page {p} saved={saved}")
                    break

                # Scroll next screen
                key_scroll(cfg, list_fx, list_fy, 1)
                time.sleep(cfg.render_wait)

        # Go to next page
        if p < cfg.total_pages:
            go_top(list_fx, list_fy)
            focus(list_fx, list_fy)
            pag.click(next_x, next_y)
            time.sleep(2.2)

    print("\nDone. Per-page URL logs: ssrn_saved_urls_page*.txt")


if __name__ == "__main__":
    main()
