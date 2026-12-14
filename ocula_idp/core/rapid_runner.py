"""Run with the Python of a SEPARATE virtualenv that has rapidocr-onnxruntime installed:
    python rapid_runner.py IMAGE.png   ->  prints the recognised text, one line per text row.
Kept apart from the bench environment on purpose (it needs numpy 2 / onnxruntime / opencv)."""
import sys


def main(path):
    from rapidocr_onnxruntime import RapidOCR
    res, _ = RapidOCR()(path)
    items = []
    for box, txt, _conf in res or []:
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append((sum(ys) / 4, min(ys), max(ys), min(xs), txt))
    items.sort()
    lines, cur, cy, ch = [], [], None, None
    for yc, y0, y1, x0, t in items:
        h = y1 - y0
        if cur and abs(yc - cy) < 0.6 * max(h, ch):
            cur.append((x0, t))
        else:
            if cur:
                lines.append(cur)
            cur, cy, ch = [(x0, t)], yc, h
    if cur:
        lines.append(cur)
    print("\n".join("  ".join(t for _, t in sorted(line)) for line in lines))


if __name__ == "__main__":
    main(sys.argv[1])
