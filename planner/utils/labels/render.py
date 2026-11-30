"""Label PDFs: layouts in, bytes out. No database, no request.

Each label is painted back to front:

1. background -- the brand colour (the default is charcoal, K85), full
   bleed: BLEED_MM past the die line on every side.
2. accents    -- ACCENT_STYLES[brand.style]: angled bars in the bottom-right
   corner, in the footer the layout keeps clear of text, or a stripe along
   the bottom edge, outside the safe zone.
3. logo       -- across the top, where the layout placed it.
4. text       -- white or black by the brand's contrast rule; session
   dividers half way between the text colour and the background. In
   colour, accent 1 may take the dividers (paint_for); never the text.

In black & white everything is black toner only: the background and accents
become greys (planner.utils.labels.brand) and the logo greyscale. The default
theme is K-only in colour mode too.

ACCENT_STYLES is the extension point: a new style is a function registered
under a new key (and a footer height in brand.ACCENT_FOOTER_MM).
"""

from dataclasses import dataclass
from io import BytesIO

from reportlab.lib.colors import CMYKColor, Color, HexColor, black
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdfcanvas

from planner.utils.labels import fonts, layout as L
from planner.utils.labels.brand import ACCENT_FOOTER_MM, DEFAULT, Brand
from planner.utils.labels.data import RunningUnit, SingleItem, running_units, single_name_items
from planner.utils.labels.stock import BLEED_MM, Rect, mm, order_line, sheet_positions


@dataclass(frozen=True)
class Options:
    color: bool = True
    start: int = 1
    dx_mm: float = 0.0
    dy_mm: float = 0.0
    brand: Brand = DEFAULT


def bleed():
    return float(mm(BLEED_MM))


def K(percent):
    return CMYKColor(0, 0, 0, percent / 100)


# ---------------------------------------------------------------- colours

@dataclass(frozen=True)
class Paint:
    bg: object
    text: object            # every run, the RF strip included
    rule: object            # session dividers
    accents: tuple
    grey_logos: bool


def _mix(a, b, a_share=0.5):
    return Color(*(a_share * x + (1 - a_share) * y
                   for x, y in zip((a.red, a.green, a.blue), (b.red, b.green, b.blue))))


def paint_for(brand, color):
    """The colours one PDF is painted in. Colour mode with a brand
    background is RGB; everything else -- the default theme, and black &
    white -- is black toner only, apart from colour-mode accents.

    In colour, accent 1 colours the session dividers (60% accent, 40%
    background) when it stands out from the background by
    ACCENT_RULE_CONTRAST. Text -- names, RF strip, day -- always keeps the
    contrast text colour. Black & white never uses the accent."""
    text_k = 0 if brand.text_white else 100
    accent = brand.accent_for_rules if color else None
    if color and brand.bg:
        bg = HexColor(brand.bg)
        text = Color(1, 1, 1) if brand.text_white else Color(0, 0, 0)
        rule = _mix(HexColor(accent), bg, 0.6) if accent else _mix(bg, text)
        return Paint(bg, text, rule,
                     tuple(HexColor(a) for a in brand.accents), False)
    bg_k = brand.bg_k
    text, rule = K(text_k), K((bg_k + text_k) / 2)
    if color:
        accents = tuple(HexColor(a) for a in brand.accents)
        if accent:
            # The default charcoal is K85: as RGB, so the divider can mix.
            grey = Color(*(1 - bg_k / 100,) * 3)
            rule = _mix(HexColor(accent), grey, 0.6)
    else:
        greys, _ = brand.bw_accents()
        accents = tuple(K(k) for k in greys)
    return Paint(K(bg_k), text, rule, accents, not color)


class _Logos:
    """One ImageReader per logo per PDF: ReportLab then embeds each image
    once, however many labels print it."""

    def __init__(self, brand, grey):
        self.brand, self.grey, self.cache = brand, grey, {}

    def __getitem__(self, kind):
        if kind not in self.cache:
            from planner.utils.labels.palette import greyscale_png
            data = self.brand.logo(kind).content
            self.cache[kind] = ImageReader(BytesIO(greyscale_png(data) if self.grey else data))
        return self.cache[kind]


# ---------------------------------------------------------------- layer 2: accents

def _polygon(c, points):
    p = c.beginPath()
    p.moveTo(*points[0])
    for point in points[1:]:
        p.lineTo(*point)
    p.close()
    c.drawPath(p, fill=1, stroke=0)


# Corner bars: their shape is planner.utils.labels.layout's (BAR_LEFTS and
# on), since the RF strip has to stop short of them.
STRIPE_MM = 2


def corner_bars_zone(g):
    """Everything the corner bars may cover, bleed included: from 0.50 S
    to the right bleed, from the bottom bleed to the top of the footer."""
    b = bleed()
    top = g.safe.y + float(mm(ACCENT_FOOTER_MM['corner_bars']))
    x = L.BAR_LEFTS[0] * g.size
    return Rect(x, -b, g.label.right + b - x, top + b)


def corner_bars(g, n):
    """Label-local polygons for ``n`` bars, bottom first."""
    return L.corner_bars(g, n, corner_bars_zone(g).top)


def edge_stripe(g, n):
    """Label-local rects (x, y, w, h): the full bled width split equally,
    STRIPE_MM on the label plus the bleed below."""
    b = bleed()
    width = (g.label.w + 2 * b) / n
    height = float(mm(STRIPE_MM)) + b
    return [(-b + i * width, -b, width, height) for i in range(n)]


def accent_none(c, g, paint):
    pass


def accent_corner_bars(c, g, paint):
    for colour, points in zip(paint.accents, corner_bars(g, len(paint.accents))):
        c.setFillColor(colour)
        _polygon(c, points)


def accent_edge_stripe(c, g, paint):
    for colour, (x, y, w, h) in zip(paint.accents, edge_stripe(g, len(paint.accents))):
        c.setFillColor(colour)
        # A hair wider than its share, so no paper shows between stripes.
        c.rect(x, y, w + 0.05, h, fill=1, stroke=0)


ACCENT_STYLES = {
    'none': accent_none,
    'corner_bars': accent_corner_bars,
    'edge_stripe': accent_edge_stripe,
}


# ---------------------------------------------------------------- one label

def draw_label(c, layout, options, paint=None, logos=None):
    brand = options.brand
    paint = paint or paint_for(brand, options.color)
    g = layout.geometry
    b = bleed()

    c.setFillColor(paint.bg)
    c.rect(-b, -b, g.label.w + 2 * b, g.label.h + 2 * b, fill=1, stroke=0)
    ACCENT_STYLES[brand.style](c, g, paint)

    if layout.logo:
        kind, r = layout.logo
        logos = logos or _Logos(brand, paint.grey_logos)
        c.drawImage(logos[kind], r.x, r.y, r.w, r.h, mask='auto')

    c.setFillColor(paint.text)
    for run in layout.runs:
        c.setFont(run.font, run.size)
        c.drawString(run.x, run.y, run.text)

    c.setStrokeColor(paint.rule)
    c.setLineWidth(0.5)
    for x1, y, x2 in layout.rules:
        c.line(x1, y, x2, y)


# ---------------------------------------------------------------- documents

def _canvas(buffer, stock, title):
    fonts.register_fonts()
    # initialFontName: otherwise ReportLab declares Helvetica on every page
    # before anything is drawn, and a viewer missing it may substitute.
    c = pdfcanvas.Canvas(buffer, pagesize=(float(stock.page_w), float(stock.page_h)),
                         pageCompression=1, initialFontName=fonts.REGULAR, initialFontSize=9)
    c.setTitle(title)
    c.setAuthor('ShowStack')
    c.setCreator('ShowStack')
    # Asks the viewer's print dialog to start at Actual Size instead of "Fit
    # to page". Acrobat and Preview honour it; browsers may not, which is
    # why the page, the filename and the alignment bars all still say so.
    c.setViewerPreference('PrintScaling', 'None')
    return c


def titled(title, stock):
    """A PDF title that names the stock it was laid out for: the title is
    what the viewer's window and the print queue show."""
    return '{} \u2014 {}'.format(title, stock.summary)


# The page footer: which stock this sheet is for, so a PDF made for one
# stock is not fed the other's sheets. In the widest clear band that a
# printer can reach: the bottom margin, else the top one, else the gap above
# the last row of labels (OL3016LP's margins are 0.25", inside most
# printers' unprintable edge).
FOOTER_SIZE = 7
PRINTER_EDGE = 12        # points from the paper's edge most printers leave blank
PRINT_AT = 'Print at Actual Size (100%)'


def footer_text(stock):
    return '{} \u00b7 {} \u00b7 ShowStack'.format(stock.summary, PRINT_AT)


def footer_baseline(stock, dy_mm=0.0):
    """Where the footer's baseline goes, or None if no band is clear of the
    labels' bleed at this calibration offset."""
    b, dy = bleed() + 1.5, float(mm(repr(dy_mm)))
    cap = L.CAP_HEIGHT * FOOTER_SIZE
    descent = fonts.descent(fonts.REGULAR, FOOTER_SIZE)
    first, last = stock.label_rect(1), stock.label_rect(stock.count)
    bands = [(PRINTER_EDGE, float(last.y) - dy - b),
             (float(first.top) - dy + b, float(stock.page_h) - PRINTER_EDGE)]
    if stock.rows > 1:
        above = stock.label_rect(stock.count - stock.cols)
        bands.append((float(last.top) - dy + b, float(above.y) - dy - b))
    for low, high in bands:
        if high - low >= cap + descent:
            return (low + high) / 2 - (cap - descent) / 2
    return None


def _footer(c, stock, dy_mm=0.0):
    y = footer_baseline(stock, dy_mm)
    if y is None:
        return
    c.setFillColor(K(100))       # black toner only, like the default theme
    c.setFont(fonts.REGULAR, FOOTER_SIZE)
    c.drawCentredString(float(stock.page_w) / 2, y, footer_text(stock))


def build_layouts(data, mode, stock, frame=L.PLAIN):
    if mode == 'running':
        # Without the logo where it would crowd the names out.
        frame = L.running_frame(stock, frame)
        pages = []
        for unit in running_units(data):
            pages.extend(L.paginate_running(unit, stock, frame))
        return [L.layout_running(p, stock, frame) for p in pages]
    return [L.layout_single(item, stock, frame) for item in single_name_items(data)]


def render_labels_pdf(layouts, stock, options, title='Beltpack labels'):
    buffer = BytesIO()
    c = _canvas(buffer, stock, titled(title, stock))
    if not layouts:
        c.setFont(fonts.REGULAR, 12)
        c.drawCentredString(float(stock.page_w) / 2, float(stock.page_h) / 2,
                            'No presenters assigned in these sessions, so there are no labels to print.')
    page = 0
    paint = paint_for(options.brand, options.color)
    logos = _Logos(options.brand, paint.grey_logos)
    for lay, (p, position) in zip(layouts, sheet_positions(stock, len(layouts), options.start)):
        while page < p:
            _footer(c, stock, options.dy_mm)
            c.showPage()
            page += 1
        r = stock.label_rect(position, options.dx_mm, options.dy_mm)
        c.saveState()
        c.translate(float(r.x), float(r.y))
        draw_label(c, lay, options, paint, logos)
        c.restoreState()
    _footer(c, stock, options.dy_mm)
    c.showPage()
    c.save()
    return buffer.getvalue()


def generate_labels_pdf(data, mode, stock, options, title='Beltpack labels'):
    """The whole pipeline from ScopeData: (pdf bytes, number of labels)."""
    layouts = build_layouts(data, mode, stock, options.brand.frame())
    return render_labels_pdf(layouts, stock, options, title), len(layouts)


# ---------------------------------------------------------------- alignment

def _scale_bar(c, x, y, length_mm, vertical=False):
    """A ruler from (x, y): 1 mm minor ticks every 10 mm, 5 mm half ticks."""
    length = float(mm(length_mm))
    c.setStrokeColor(black)
    c.setLineWidth(0.5)
    if vertical:
        c.line(x, y, x, y - length)
    else:
        c.line(x, y, x + length, y)
    for i in range(0, length_mm + 1, 5):
        tick = 6 if i % 10 == 0 else 3
        d = float(mm(i))
        if vertical:
            c.line(x, y - d, x + tick, y - d)
        else:
            c.line(x + d, y, x + d, y + tick)
    c.setFont(fonts.REGULAR, 6)
    for i in (0, 50, 100):
        d = float(mm(i))
        label = '{} mm'.format(i) if i == 100 else str(i)
        if vertical:
            c.drawString(x + 8, y - d - 2, label)
        else:
            c.drawCentredString(x + d, y + 8, label)


SWATCH_NOTE = ('Colour check: compare with the branding page. '
               'The small square is what black & white prints.')


def _swatch_entries(brand):
    entries = [('Background', brand.bg, brand.bg_k)]
    greys, _ = brand.bw_accents()
    return entries + [('Accent {}'.format(i + 1), hexv, k)
                      for i, (hexv, k) in enumerate(zip(brand.accents, greys))]


def _swatches(c, x, top, brand):
    """The brand's colours as printed: a square of each beside the grey it
    becomes in black & white, labelled with its hex. Printed on the venue's
    printer before a full sheet, it shows a colour shift while the colours
    can still be changed."""
    side, step = float(mm(8)), float(mm(45))
    c.setFont(fonts.BOLD, 7)
    c.setFillColor(black)
    c.drawString(x, top, SWATCH_NOTE)
    y = top - 5 - side
    for i, (title, hexv, k) in enumerate(_swatch_entries(brand)):
        sx = x + i * step
        c.setFillColor(HexColor(hexv) if hexv else K(k))
        c.rect(sx, y, side, side, fill=1, stroke=0)
        c.setFillColor(K(k))
        c.rect(sx + side + 2, y, side / 2, side / 2, fill=1, stroke=0)
        c.setFillColor(black)
        tx = sx + 1.5 * side + 6
        c.setFont(fonts.BOLD, 6.5)
        c.drawString(tx, y + side - 7, title)
        c.setFont(fonts.REGULAR, 6.5)
        c.drawString(tx, y + side - 15, hexv or 'K{}'.format(k))
        c.drawString(tx, y + side - 23, 'B&W K{}'.format(k))


def _swatch_column(c, x, top, brand):
    """The same swatches stacked down a side margin, each with its text
    underneath, for a stock with no room between the rows."""
    side = float(mm(7))
    for i, (title, hexv, k) in enumerate(_swatch_entries(brand)):
        y = top - side - i * (side + 30)
        c.setFillColor(HexColor(hexv) if hexv else K(k))
        c.rect(x, y, side, side, fill=1, stroke=0)
        c.setFillColor(K(k))
        c.rect(x + side + 2, y, side / 2, side / 2, fill=1, stroke=0)
        c.setFillColor(black)
        c.setFont(fonts.BOLD, 6)
        c.drawString(x, y - 7, title)
        c.setFont(fonts.REGULAR, 6)
        c.drawString(x, y - 14, hexv or 'K{}'.format(k))
        c.drawString(x, y - 21, 'B&W K{}'.format(k))


def _sideways(c, x, y, text, font, size):
    """``text`` reading up the page from (x, y), its baseline on x."""
    c.saveState()
    c.translate(x, y)
    c.rotate(90)
    c.setFont(font, size)
    c.drawString(0, 0, text)
    c.restoreState()
    return c.stringWidth(text, font, size)


def _fitted(c, text, font, size, width):
    """Set ``font`` at ``size``, or smaller if ``text`` is wider than
    ``width``."""
    wide = c.stringWidth(text, font, size)
    if wide > width:
        size = size * width / wide
    c.setFont(font, size)


# Row gaps at least this tall (bleed taken off) hold the alignment page's
# bars, notes and swatches. Tighter than that and they go in the margins and
# inside the labels, where nothing is printed over a die line.
ALIGNMENT_GAP_MIN = 40


def alignment_is_compact(stock):
    gap = float(stock.pitch_y - stock.label_h) - 2 * bleed()
    return stock.rows > 1 and gap < ALIGNMENT_GAP_MIN


def _alignment_line(stock, options):
    return ('ShowStack label alignment: {}. Offset X {:+.1f} mm, Y {:+.1f} mm. '
            'Dashed = 3.2 mm safe zone; dotted = 2.5 mm bleed.'.format(
                stock.summary, options.dx_mm, options.dy_mm))


BARS_LINE = ('Each bar should measure exactly 100 mm. If it does not, '
             'print at Actual Size (100%), not "Fit to page".')


def _alignment_in_gaps(c, stock, options, dx, dy):
    """Bars, notes and swatches in the gaps between the rows."""
    b = bleed()
    first, below = stock.label_rect(1), stock.label_rect(min(stock.count, 1 + stock.cols))
    gap_mid = float(below.top + first.y) / 2
    bar_x = float(first.x) + dx
    _scale_bar(c, bar_x, gap_mid - 4 - dy, 100)

    # The vertical bar runs down the LAST column gap, clear of the
    # horizontal one (which starts at the left margin and is 100 mm long).
    left = stock.label_rect(stock.cols - 1) if stock.cols > 1 else first
    vx = float(left.right + stock.label_rect(stock.cols).x) / 2 - 6 + dx \
        if stock.cols > 1 else float(first.right) + 6 + dx
    _scale_bar(c, vx, float(first.top) - dy, 100, vertical=True)

    third = stock.label_rect(1 + 2 * stock.cols) if stock.rows > 2 else None
    order = order_line(stock)
    # The text block sits centred in the row gap; the order line makes it a
    # line taller, so it starts half a line higher.
    y = (float(below.y + third.top) / 2 if third else float(below.y) - 12) + (10 if order else 4) - dy
    c.setFont(fonts.BOLD, 8)
    c.drawString(bar_x, y, BARS_LINE)
    line = _alignment_line(stock, options)
    _fitted(c, line, fonts.REGULAR, 8, float(stock.page_w) - bar_x - PRINTER_EDGE)
    c.drawString(bar_x, y - 12, line)
    c.setFont(fonts.REGULAR, 8)
    if order:
        c.drawString(bar_x, y - 24, order)
        width = c.stringWidth(order, fonts.REGULAR, 8)
        c.linkURL(stock.order_url, (bar_x, y - 26, bar_x + width, y - 16), relative=0)

    # The swatches go in the gap above the bottom row of labels.
    if stock.rows > 1:
        above = stock.label_rect(1 + (stock.rows - 2) * stock.cols)
        _swatches(c, bar_x, float(above.y) - b - 9 - dy, options.brand)


def _alignment_in_margins(c, stock, options, g, dx, dy):
    """For a stock whose rows nearly touch (OL1502WJ: 0.2" apart, less than
    the bleed twice over). The bars run inside the labels and move with the
    calibration offset like the outlines do; the notes and the swatches sit
    in the page margins and stay where they are."""
    first, last = stock.label_rect(1), stock.label_rect(stock.count)
    page_w, page_h = float(stock.page_w), float(stock.page_h)

    # Horizontal bar: across the first row, above the crosshairs. Vertical
    # bar: down the last column, left of them.
    _scale_bar(c, float(first.x) + g.safe.x + dx, float(first.top) - 26 - dy, 100)
    column = stock.label_rect(stock.cols)
    _scale_bar(c, float(column.x) + g.safe.x + 4 + dx, float(first.top) - dy, 100, vertical=True)

    c.setFillColor(black)
    wide = page_w - 2 * PRINTER_EDGE
    _fitted(c, BARS_LINE, fonts.BOLD, 8, wide)
    c.drawCentredString(page_w / 2, page_h - 21, BARS_LINE)
    line = _alignment_line(stock, options)
    _fitted(c, line, fonts.REGULAR, 7, wide)
    c.drawCentredString(page_w / 2, 14, line)

    # Up the left margin: where to buy the stock, then the swatch note.
    y0 = float(last.y)
    order = order_line(stock)
    if order:
        width = _sideways(c, 22, y0, order, fonts.REGULAR, 8)
        c.linkURL(stock.order_url, (14, y0, 25, y0 + width), relative=0)
    _sideways(c, 34, y0, SWATCH_NOTE, fonts.BOLD, 7)
    _swatch_column(c, page_w - PRINTER_EDGE - 38, float(first.top), options.brand)


def render_alignment_pdf(stock, options):
    """The fit test, for one stock: every label outline, its 3.2 mm safe
    zone and 2.5 mm bleed, centre crosshairs, a horizontal and a vertical
    100 mm bar -- printers can scale the two axes differently, and either is
    enough to ruin a sheet -- and a swatch of each brand colour. Printed on
    plain paper and held against a sheet of the stock."""
    buffer = BytesIO()
    c = _canvas(buffer, stock, titled('Label alignment test', stock))
    g = L.geometry(stock)
    b = bleed()
    for position in range(1, stock.count + 1):
        r = stock.label_rect(position, options.dx_mm, options.dy_mm)
        x, y = float(r.x), float(r.y)
        c.setStrokeColor(black)
        c.setLineWidth(0.25)
        c.setDash()
        if g.corner_r:
            c.roundRect(x, y, g.label.w, g.label.h, g.corner_r, fill=0, stroke=1)
        else:
            c.rect(x, y, g.label.w, g.label.h, fill=0, stroke=1)
        c.setDash(2, 2)
        c.rect(x + g.safe.x, y + g.safe.y, g.safe.w, g.safe.h, fill=0, stroke=1)
        c.setDash(0.5, 1.5)
        c.rect(x - b, y - b, g.label.w + 2 * b, g.label.h + 2 * b, fill=0, stroke=1)
        c.setDash()
        cx, cy, arm = x + g.label.w / 2, y + g.label.h / 2, g.size * 0.1
        c.line(cx - arm, cy, cx + arm, cy)
        c.line(cx, cy - arm, cx, cy + arm)
        c.setFont(fonts.REGULAR, 7)
        c.drawCentredString(cx, cy - arm - 9, str(position))

    dx, dy = float(mm(repr(options.dx_mm))), float(mm(repr(options.dy_mm)))
    if alignment_is_compact(stock):
        _alignment_in_margins(c, stock, options, g, dx, dy)
    else:
        _alignment_in_gaps(c, stock, options, dx, dy)
    c.showPage()
    c.save()
    return buffer.getvalue()


# ---------------------------------------------------------------- branding preview

# Made-up sample content for the branding page: never a project's own names.
PREVIEW_RUNNING = RunningUnit(
    pack=2, header=('Day 1', '9:00a', 'General Session'),
    groups=(('Mark Phezan', 'Amanda Phillen'), ('Phil Jacobs', 'Nguyễn Đặng')),
    compact=('Day 1', '9:00a'))
PREVIEW_SINGLE = SingleItem(pack=1, day_label='Day 1', name='Sarah McMillan',
                            time='9:00a', session='Session 1 +2')


def preview_layouts(brand, stock):
    frame = brand.frame()
    bare = L.running_frame(stock, frame)
    running = L.paginate_running(PREVIEW_RUNNING, stock, bare)[0]
    return (L.layout_running(running, stock, bare),
            L.layout_single(PREVIEW_SINGLE, stock, frame))


def render_preview_pdf(brand, stock):
    """One page: a running-order and a single-name label, in colour and in
    black & white, each clipped to its die line as it will look peeled."""
    s, tall = float(stock.label_w), float(stock.label_h)
    gap, caption = 0.35 * 72, 14
    width = 2 * s + 3 * gap
    height = 2 * (tall + caption) + 3 * gap
    buffer = BytesIO()
    fonts.register_fonts()
    c = pdfcanvas.Canvas(buffer, pagesize=(width, height), pageCompression=1,
                         initialFontName=fonts.REGULAR, initialFontSize=9)
    c.setTitle('Label branding preview')
    running, single = preview_layouts(brand, stock)
    for row, (lay, name) in enumerate(((running, 'Running order'), (single, 'Single name'))):
        for col, color in enumerate((True, False)):
            x = gap + col * (s + gap)
            y = height - (row + 1) * (tall + caption + gap)
            options = Options(color=color, brand=brand)
            c.saveState()
            c.translate(x, y + caption)
            p = c.beginPath()
            p.roundRect(0, 0, s, tall, float(stock.corner_r))
            c.clipPath(p, stroke=0, fill=0)
            draw_label(c, lay, options)
            c.restoreState()
            c.setFillColor(black)
            c.setFont(fonts.REGULAR, 7)
            c.drawCentredString(x + s / 2, y + 3, '{} · {}'.format(name, 'colour' if color else 'black & white'))
    c.showPage()
    c.save()
    return buffer.getvalue()
