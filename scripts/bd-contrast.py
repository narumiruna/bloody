"""Check all bd truecolor text against the reference terminal and panel backgrounds."""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def luminance(rgb):
    def linear(value):
        c = int(value) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return sum(w * linear(c) for w, c in zip((0.2126, 0.7152, 0.0722), rgb.split(';'), strict=True))


def contrast(fg, bg):
    low, high = sorted((luminance(fg), luminance(bg)))
    return (high + 0.05) / (low + 0.05)


colors = set()
for folder in ('apps/bd', 'pkg/tui'):
    for path in (ROOT / folder).glob('*.blood'):
        if path.name == 'theme.blood' or path.name.endswith('_tests.blood'):
            continue
        colors.update(re.findall(r'[34]8;2;\d+;\d+;\d+', path.read_text()))

palette = dict(re.findall(r'"([34]8;2;[\d;]+)" => "([34]8;2;[\d;]+)"',
                          (ROOT / 'apps/bd/theme.blood').read_text()))
# The decorative header rule is not a text label.
colors.remove('38;2;93;98;117')
assert colors == palette.keys(), colors.symmetric_difference(palette)
for mode, background, styles in [('dark', '21;23;30', colors), ('light', '255;255;255', palette.values())]:
    text = [s[5:] for s in styles if s.startswith('38;')]
    surfaces = [background] + [s[5:] for s in styles if s.startswith('48;')]
    worst = min((contrast(fg, bg), fg, bg) for fg in text for bg in surfaces)
    print(f'{mode}: minimum {worst[0]:.2f}:1 ({worst[1]} on {worst[2]})')
    assert worst[0] >= 4.5, worst
