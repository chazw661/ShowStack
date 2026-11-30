"""Two label stocks: OL1502WJ (2" x 1.5", 18 per sheet, the default) and
OL3016LP (2" square, 12 per sheet).

Pins the new sheet's geometry, what the shorter label changes (logo height,
running order without the logo, a name never drawn over the logo), that the
PDF prints at Actual Size and says which stock it is for, the alignment page
for a stock whose rows nearly touch, and the print page's stock picker.

Every name here is made up. The long ones are the lengths of the longest
real labels measured when the size was chosen, not the labels themselves.

Run with::

    python manage.py test planner.tests.test_label_stocks \\
        --settings=audiopatch.test_settings
"""

import datetime
from dataclasses import replace
from io import BytesIO

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from planner.tests.test_label_branding import image_bytes, logo
from planner.utils.labels import fonts, layout as L
from planner.utils.labels.brand import Brand
from planner.utils.labels.data import ScopeData, SessionInfo, SingleItem
from planner.utils.labels.render import (
    PRINTER_EDGE, Options, alignment_is_compact, bleed, build_layouts, footer_baseline,
    footer_text, generate_labels_pdf, preview_layouts, render_alignment_pdf, render_preview_pdf,
)
from planner.utils.labels.stock import DEFAULT_STOCK, STOCKS, LabelStock, get_stock, inches, mm

NEW = STOCKS['OL1502WJ']
OLD = STOCKS['OL3016LP']
BOTH = (NEW, OLD)

NAVY = '#08274F'
ACCENTS = ('#D9006C', '#F39200', '#0096D6')

# Made up, at the lengths that matter at 12 pt bold in 105.7 pt of width:
# one line, two lines, a second word-group too long for its line, a name
# with a job title typed after it (the longest real one was 89 characters),
# and one unbroken word.
NAMES = (
    'Sam Lee',
    'Jordan Sample-Placeholder',
    'Alexandria Montgomery-Fairweather Example',
    'Pat Example - Senior Vice President, Global Placeholder Operations and Sample Strategy AB',
    'Placeholderplaceholderplaceholderx',
    'Nguyễn Đặng Thị Ánh',
)


def branded(aspect=1.6, bars=True):
    """A brand with a logo of ``aspect`` for dark backgrounds."""
    return Brand(bg=NAVY, accents=ACCENTS if bars else (),
                 accent_style='corner_bars' if bars else 'none',
                 logos=(logo('on_dark', int(100 * aspect), 100),))


def single(name, pack=1, day='Tuesday Afternoon Session'):
    return SingleItem(pack=pack, day_label=day, name=name, time='9:00a', session='Keynote')


def scope(names_by_pack):
    session = SessionInfo(id=1, day_id=1, day_label='Day 1', index=0, name='Keynote', time='9:00a')
    return ScopeData(sessions=[session],
                     packs={rf: {1: [(rf * 100 + i, name) for i, name in enumerate(names)]}
                            for rf, names in names_by_pack.items()})


def pdf_reader(pdf):
    from PyPDF2 import PdfReader     # pinned in requirements.txt; pypdf is not
    return PdfReader(BytesIO(pdf))


# ---------------------------------------------------------------- the sheet

class NewStockGeometryTests(SimpleTestCase):

    def test_the_sheet_as_the_manufacturer_draws_it(self):
        self.assertEqual((NEW.page_w, NEW.page_h), (inches('8.5'), inches(11)))
        self.assertEqual((NEW.cols, NEW.rows, NEW.count), (3, 6, 18))
        self.assertEqual((NEW.label_w, NEW.label_h), (inches(2), inches('1.5')))
        self.assertEqual(NEW.corner_r, 0)                       # square corners
        self.assertEqual((NEW.margin_left, NEW.margin_right), (inches('0.9'), inches('0.9')))
        self.assertEqual((NEW.margin_top, NEW.margin_bottom), (inches('0.5'), inches('0.5')))
        self.assertEqual((NEW.pitch_x, NEW.pitch_y), (inches('2.35'), inches('1.7')))
        self.assertEqual(NEW.pitch_x - NEW.label_w, inches('0.35'))
        self.assertEqual(NEW.pitch_y - NEW.label_h, inches('0.2'))

    def test_label_positions_are_exact(self):
        first, last = NEW.label_rect(1), NEW.label_rect(18)
        self.assertEqual((first.x, first.top), (inches('0.9'), inches('10.5')))
        self.assertEqual((last.right, last.y), (inches('7.6'), inches('0.5')))
        fourth = NEW.label_rect(4)                              # second row, first column
        self.assertEqual((fourth.x, fourth.top), (inches('0.9'), inches('8.8')))
        # Nothing rounded: three across and six down add up to the page.
        self.assertEqual(2 * NEW.margin_left + 3 * NEW.label_w + 2 * inches('0.35'), NEW.page_w)
        self.assertEqual(2 * NEW.margin_top + 6 * NEW.label_h + 5 * inches('0.2'), NEW.page_h)

    def test_order_link(self):
        self.assertEqual(NEW.order_url, 'https://www.onlinelabels.com/products/ol1502wj')

    def test_summary_is_part_size_and_count(self):
        self.assertEqual(NEW.summary, 'OL1502WJ · 2" × 1.5" · 18 per sheet')
        self.assertEqual(OLD.summary, 'OL3016LP · 2" × 2" · 12 per sheet')

    def test_new_size_is_the_default_and_the_old_one_stays(self):
        self.assertEqual(DEFAULT_STOCK, 'OL1502WJ')
        self.assertIs(get_stock(None), NEW)
        self.assertIs(get_stock(''), NEW)
        self.assertIs(get_stock('OL3016LP'), OLD)
        self.assertIsNone(get_stock('NOPE'))
        self.assertEqual(list(STOCKS), ['OL1502WJ', 'OL3016LP'])

    def test_old_stock_is_untouched(self):
        self.assertEqual((OLD.label_w, OLD.label_h, OLD.count), (inches(2), inches(2), 12))
        self.assertEqual(OLD.logo_max_mm, 18)
        self.assertAlmostEqual(L.geometry(OLD).logo_max, L.LOGO_HEIGHT, places=9)


# ---------------------------------------------------------------- one label

class ShorterLabelLayoutTests(SimpleTestCase):

    def test_text_width_is_the_same_and_only_height_is_lost(self):
        new, old = L.geometry(NEW), L.geometry(OLD)
        self.assertEqual(new.text.w, old.text.w)
        self.assertEqual(new.safe.w, old.safe.w)
        self.assertAlmostEqual(old.text.h - new.text.h, 36, places=6)     # half an inch
        self.assertEqual((new.single_name_max, new.rf, new.small), (old.single_name_max, old.rf, old.small))

    def test_logo_is_capped_at_10_mm_on_the_new_size(self):
        self.assertEqual(NEW.logo_max_mm, 10)
        for aspect in (1.6, 1.8, 3.3):
            with self.subTest(aspect=aspect):
                layout = L.layout_single(single('Sam Lee'), NEW, branded(aspect).frame())
                self.assertAlmostEqual(layout.logo[1].h, float(mm(10)), places=6)
                old = L.layout_single(single('Sam Lee'), OLD, branded(aspect).frame())
                self.assertGreater(old.logo[1].h, float(mm(10)))
        # A logo too wide for 10 mm still shrinks, and still stops at 8 mm.
        self.assertAlmostEqual(L.printed_logo_height(NEW, 5), L.geometry(NEW).safe.w / 5)
        self.assertIsNone(L.printed_logo_height(NEW, 6))

    def test_every_name_stays_in_its_box_on_both_sizes(self):
        for stock in BOTH:
            g = L.geometry(stock)
            for brand in (Brand(), branded(1.6), branded(3.3), branded(1.6, bars=False)):
                for name in NAMES:
                    with self.subTest(stock=stock.part, logo=bool(brand.logos), name=name[:20]):
                        layout = L.layout_single(single(name), stock, brand.frame())
                        names = [r for r in layout.runs if r.role == 'name']
                        self.assertTrue(names)
                        self.assertLessEqual(len(names), 2)
                        for run in layout.runs:
                            self.assertTrue(g.safe.contains(run.bbox, 0.01), run.text)
                            self.assertGreaterEqual(run.size, run.floor)
                        for run in names:
                            self.assertTrue(layout.names.contains(run.bbox, 0.01), run.text)
                        if layout.logo:
                            # The names start under the logo, never on it.
                            top = max(r.bbox.top for r in names)
                            self.assertLessEqual(top, layout.logo[1].y - g.names_gap + 0.01)
                            self.assertTrue(g.safe.contains(layout.logo[1], 0.01))

    def test_the_same_names_are_cut_short_on_both_sizes(self):
        # The width did not change, so neither does what needs an ellipsis.
        for brand in (Brand(), branded(1.6)):
            for name in NAMES:
                with self.subTest(logo=bool(brand.logos), name=name[:20]):
                    new = L.layout_single(single(name), NEW, brand.frame())
                    old = L.layout_single(single(name), OLD, brand.frame())
                    self.assertEqual(new.truncated, old.truncated)
        cut = [n for n in NAMES if L.layout_single(single(n), NEW, branded().frame()).truncated]
        self.assertEqual(cut, [NAMES[2], NAMES[3], NAMES[4]])

    def test_a_name_is_never_drawn_over_the_logo_when_two_lines_do_not_fit(self):
        # A label so short that under its logo only one 12 pt line fits: the
        # name takes one line with an ellipsis instead of two over the logo.
        short = replace(NEW, part='TEST-SHORT', label_h=inches('1.1'), pitch_y=inches('1.3'),
                        rows=7, logo_max_mm=8)
        frame = branded(1.6, bars=False).frame()
        layout = L.layout_single(single('Jordan Sample-Placeholder'), short, frame)
        names = [r for r in layout.runs if r.role == 'name']
        self.assertEqual(len(names), 1)
        self.assertTrue(layout.truncated)
        self.assertTrue(names[0].text.endswith(L.ELLIPSIS))
        self.assertEqual(names[0].size, L.SINGLE_NAME_FLOOR)
        self.assertTrue(layout.names.contains(names[0].bbox, 0.01))
        # Without the logo the same name has its two lines.
        plain = L.layout_single(single('Jordan Sample-Placeholder'), short)
        self.assertEqual((plain.name_lines, plain.truncated), (2, False))


class RunningOrderOnTheShorterLabelTests(SimpleTestCase):

    def test_capacity(self):
        self.assertEqual(L.running_order_capacity(NEW), 4)
        self.assertEqual(L.running_order_capacity(NEW, Brand(accents=ACCENTS, accent_style='corner_bars').frame()), 4)
        self.assertLess(L.running_order_capacity(NEW, branded().frame()), L.RUNNING_MIN_NAMES)

    def test_running_order_drops_the_logo_on_the_new_size_only(self):
        frame = branded().frame()
        self.assertTrue(L.running_drops_logo(NEW, frame))
        bare = L.running_frame(NEW, frame)
        self.assertEqual(bare.logos, ())
        self.assertEqual((bare.footer, bare.bars), (frame.footer, frame.bars))   # bars stay
        self.assertEqual(L.running_order_available(NEW, frame), (True, ''))
        # The square label holds three names under its logo: nothing changes.
        self.assertFalse(L.running_drops_logo(OLD, frame))
        self.assertIs(L.running_frame(OLD, frame), frame)
        self.assertEqual(L.running_order_available(OLD, frame), (True, ''))
        # No logo, nothing to drop.
        self.assertFalse(L.running_drops_logo(NEW, Brand().frame()))

    def test_a_stock_too_small_even_without_the_logo_is_still_refused(self):
        tiny = LabelStock(
            part='TEST-1IN', description='test', page_w=inches('8.5'), page_h=inches(11),
            label_w=inches(1), label_h=inches(1), corner_r=inches(0),
            margin_left=inches('0.25'), margin_top=inches('0.25'),
            pitch_x=inches('1.25'), pitch_y=inches('1.25'), cols=6, rows=8)
        frame = branded().frame()
        self.assertIs(L.running_frame(tiny, frame), frame)
        available, reason = L.running_order_available(tiny, frame)
        self.assertFalse(available)
        self.assertIn('TEST-1IN', reason)

    def test_built_layouts(self):
        brand = branded()
        data = scope({2: ['Ann Lee', 'Bob Ray', 'Cy Poe', 'Di Fox', 'Ed Orr', 'Flo Ito', 'Gus Yu']})
        running = build_layouts(data, 'running', NEW, brand.frame())
        # One session, so no dividers: five names a label without the logo.
        self.assertEqual([lay.name_lines for lay in running], [5, 2])
        for lay in running:
            self.assertIsNone(lay.logo)
            for run in lay.runs:
                self.assertTrue(lay.geometry.safe.contains(run.bbox, 0.01), run.text)
        # Single name labels keep the logo; so does the square label's running order.
        self.assertTrue(all(lay.logo for lay in build_layouts(data, 'single', NEW, brand.frame())))
        self.assertTrue(all(lay.logo for lay in build_layouts(data, 'running', OLD, brand.frame())))

    def test_branding_preview_follows_the_stock(self):
        running, one = preview_layouts(branded(), NEW)
        self.assertIsNone(running.logo)
        self.assertIsNotNone(one.logo)
        page = pdf_reader(render_preview_pdf(branded(), NEW)).pages[0]
        short = float(page.mediabox.height)
        tall = float(pdf_reader(render_preview_pdf(branded(), OLD)).pages[0].mediabox.height)
        self.assertAlmostEqual(tall - short, 2 * 36, places=3)   # two rows, half an inch each


# ---------------------------------------------------------------- the PDF

class ActualSizePdfTests(SimpleTestCase):

    def labels(self, stock, n=20, **options):
        data = scope({rf: ['Name {}'.format(rf)] for rf in range(1, n + 1)})
        pdf, count = generate_labels_pdf(data, 'single', stock, Options(**options),
                                         title='ShowStack-labels-test')
        self.assertEqual(count, n)
        return pdf_reader(pdf)

    def test_page_is_exactly_letter_and_asks_for_no_print_scaling(self):
        for stock in BOTH:
            for reader in (self.labels(stock), pdf_reader(render_alignment_pdf(stock, Options()))):
                with self.subTest(stock=stock.part):
                    prefs = reader.trailer['/Root']['/ViewerPreferences']
                    self.assertEqual(prefs['/PrintScaling'], '/None')
                    for page in reader.pages:
                        box = [float(v) for v in page.mediabox]
                        self.assertEqual(box, [0, 0, 612, 792])
                        self.assertNotIn('/UserUnit', page)
                        self.assertEqual(page.get('/Rotate', 0), 0)

    def test_labels_are_drawn_at_their_true_positions(self):
        # The first label's background starts one bleed outside 0.9", 10.5"
        # less the label: no scale anywhere between layout and page.
        stream = self.labels(NEW, n=1).pages[0].get_contents().get_data().decode('latin-1')
        self.assertIn('1 0 0 1 64.8 648 cm', stream)             # 0.9", 9" in points
        self.assertIn('-7.086614 -7.086614 158.1732 122.1732 re', stream)
        self.assertNotRegex(stream, r'(?m)^(?!1 0 0 1 )[\d.-]+ [\d.-]+ [\d.-]+ [\d.-]+ [\d.-]+ [\d.-]+ cm')

    def test_sheets_fill_18_then_12(self):
        self.assertEqual(len(self.labels(NEW, n=18).pages), 1)
        self.assertEqual(len(self.labels(NEW, n=19).pages), 2)
        self.assertEqual(len(self.labels(OLD, n=12).pages), 1)
        self.assertEqual(len(self.labels(OLD, n=13).pages), 2)

    def test_title_and_every_page_footer_name_the_stock(self):
        for stock in BOTH:
            with self.subTest(stock=stock.part):
                reader = self.labels(stock)
                self.assertEqual(reader.metadata.title,
                                 'ShowStack-labels-test — ' + stock.summary)
                self.assertEqual(len(reader.pages), 2)
                for page in reader.pages:
                    text = page.extract_text()
                    self.assertIn(stock.part, text)
                    self.assertIn('{} per sheet'.format(stock.count), text)
                    self.assertIn('Print at Actual Size (100%)', text)
        self.assertEqual(footer_text(NEW),
                         'OL1502WJ · 2" × 1.5" · 18 per sheet · Print at Actual Size (100%) · ShowStack')

    def test_footer_is_clear_of_every_label_and_inside_the_printable_page(self):
        cap = L.CAP_HEIGHT * 7
        descent = fonts.descent(fonts.REGULAR, 7)
        for stock in BOTH:
            for dy in (-5.0, -2.0, 0.0, 2.0, 5.0):
                with self.subTest(stock=stock.part, dy=dy):
                    y = footer_baseline(stock, dy)
                    self.assertIsNotNone(y)
                    low, high = y - descent, y + cap
                    self.assertGreaterEqual(low, PRINTER_EDGE - 0.01)
                    self.assertLessEqual(high, float(stock.page_h) - PRINTER_EDGE + 0.01)
                    for position in range(1, stock.count + 1):
                        r = stock.label_rect(position, 0, dy)
                        clear = high <= float(r.y) - bleed() or low >= float(r.top) + bleed()
                        self.assertTrue(clear, position)
        # The new sheet's half-inch bottom margin takes it; the square
        # sheet's quarter inch cannot, so it goes above the last row.
        self.assertLess(footer_baseline(NEW), float(NEW.margin_bottom))
        self.assertGreater(footer_baseline(OLD), float(OLD.label_rect(12).top))


class AlignmentPageTests(SimpleTestCase):

    def page(self, stock, **options):
        reader = pdf_reader(render_alignment_pdf(stock, Options(**options)))
        self.assertEqual(len(reader.pages), 1)
        return reader, reader.pages[0]

    def test_one_page_per_stock_naming_it(self):
        for stock in BOTH:
            with self.subTest(stock=stock.part):
                reader, page = self.page(stock, dx_mm=0.5, dy_mm=-1.0)
                self.assertEqual(reader.metadata.title, 'Label alignment test — ' + stock.summary)
                text = page.extract_text()
                self.assertIn('ShowStack label alignment: {}.'.format(stock.summary), text)
                self.assertIn('Offset X +0.5 mm, Y -1.0 mm', text)
                self.assertIn('Each bar should measure exactly 100 mm.', text)
                self.assertIn('print at Actual Size (100%), not "Fit to page"', text)
                self.assertIn('100 mm', text)
                self.assertIn('Colour check', text)
                self.assertIn('Labels: OnlineLabels {}'.format(stock.part), text)
                uris = [a.get_object()['/A']['/URI'] for a in page.get('/Annots', [])]
                self.assertEqual(uris, [stock.order_url])

    def test_new_stock_keeps_its_notes_out_of_the_row_gaps(self):
        self.assertTrue(alignment_is_compact(NEW))
        self.assertFalse(alignment_is_compact(OLD))
        _, page = self.page(NEW)
        stream = page.get_contents().get_data().decode('latin-1')
        # Text is placed with "1 0 0 1 x y Tm" (level) or after a rotation
        # (up the left margin). No level text may start in a gap between
        # two rows: 0.2" is less than the bleed twice over.
        import re
        gaps = [(float(NEW.label_rect(1 + row * 3).y) - 14.4, float(NEW.label_rect(1 + row * 3).y))
                for row in range(NEW.rows - 1)]
        baselines = [float(y) for y in re.findall(r'BT 1 0 0 1 [\d.-]+ ([\d.-]+) Tm', stream)]
        self.assertGreater(len(baselines), 18)                   # the position numbers at least
        for y in baselines:
            self.assertFalse(any(low - 6 < y < high for low, high in gaps), y)
        # The swatch note and the order line read up the left margin.
        self.assertEqual(re.findall(r'(?m)^0 1 -1 0 ([\d.]+) [\d.]+ cm', stream), ['22', '34'])

    def test_outlines_are_the_labels(self):
        _, page = self.page(NEW, dx_mm=1.0, dy_mm=2.0)
        stream = page.get_contents().get_data().decode('latin-1')
        for position in (1, 9, 18):
            r = NEW.label_rect(position, 1.0, 2.0)
            self.assertRegex(stream, r'{:.4g}[\d.]* {:.4g}[\d.]* 144 108 re'.format(float(r.x), float(r.y)))
        text = page.extract_text()
        for position in range(1, 19):
            self.assertIn(str(position), text)


# ---------------------------------------------------------------- the print page

class StockPickerViewTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        from planner.models import (
            MicAssignment, MicSession, Presenter, PresenterSlot, Project, ShowDay, UserProfile,
        )
        cls.owner = User.objects.create_user('owner', 'o@example.com', 'pw', is_staff=True)
        UserProfile.objects.update_or_create(user=cls.owner, defaults={'account_type': 'paid'})
        cls.project = Project.objects.create(name='Main Show', owner=cls.owner)
        cls.day = ShowDay.objects.create(project=cls.project, date=datetime.date(2026, 11, 3))
        cls.keynote = MicSession.objects.create(day=cls.day, name='Keynote', num_mics=6, order=0)
        cls.panel = MicSession.objects.create(day=cls.day, name='Panel', num_mics=6, order=1)
        a = MicAssignment.objects.get(session=cls.keynote, rf_number=2)
        for i, name in enumerate(('Ann Lee', 'Bob Ray', 'Cy Poe', 'Di Fox', 'Ed Orr')):
            PresenterSlot.objects.create(
                assignment=a, presenter=Presenter.objects.create(project=cls.project, name=name),
                order=i)
        other = User.objects.create_user('other', 'x@example.com', 'pw', is_staff=True)
        theirs = Project.objects.create(name='Other', owner=other)
        their_day = ShowDay.objects.create(project=theirs, date=datetime.date(2026, 11, 3))
        cls.their_session = MicSession.objects.create(day=their_day, name='Theirs', num_mics=2)

    def setUp(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session['current_project_id'] = self.project.pk
        session.save()

    def page(self, query=''):
        r = self.client.get(reverse('planner:mic_tracker_print') + query)
        self.assertEqual(r.status_code, 200)
        return r

    def add_logo(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        f = SimpleUploadedFile('logo.png', image_bytes(320, 200), content_type='image/png')
        r = self.client.post(reverse('planner:branding_logo_upload'), {'kind': 'on_dark', 'logo': f})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.project.logos.count(), 1)

    def test_default_page_is_the_new_stock_and_says_so_beside_download(self):
        r = self.page()
        self.assertIs(r.context['stock'], NEW)
        self.assertEqual(len(r.context['start_positions']), 18)
        html = r.content.decode()
        self.assertIn('data-stock="OL1502WJ"', html)
        self.assertInHTML(
            '<span class="mtp-stock-chip" id="mtp-stock-chip"><small>Prints on</small>'
            'OL1502WJ · 2&quot; × 1.5&quot; · 18 per sheet</span>', html)
        # The chip is the element just before the Download button.
        self.assertRegex(html, r'(?s)id="mtp-stock-chip".*?</span>\s*<a class="mtp-btn primary" id="mtp-download"')
        self.assertInHTML('<option value="OL1502WJ" selected>OL1502WJ · 2&quot; × 1.5&quot; · 18 per sheet</option>', html)
        self.assertInHTML('<option value="OL3016LP">OL3016LP · 2&quot; × 2&quot; · 12 per sheet</option>', html)
        self.assertEqual(html.count('data-start="'), 18)
        self.assertIn('<strong>Print at Actual Size</strong>', html)
        self.assertNotIn('Print at 100%', html)

    def test_order_link_opens_the_new_stock_in_a_new_tab(self):
        self.assertInHTML(
            '<a class="mtp-order" id="mtp-order" href="https://www.onlinelabels.com/products/ol1502wj" '
            'target="_blank" rel="noopener">Order labels ↗</a>', self.page().content.decode())
        self.assertIn('href="https://www.onlinelabels.com/products/ol3016lp" target="_blank" rel="noopener"',
                      self.page('?stock=OL3016LP').content.decode())

    def test_old_stock_is_one_query_parameter_away(self):
        r = self.page('?stock=OL3016LP')
        self.assertIs(r.context['stock'], OLD)
        html = r.content.decode()
        self.assertIn('data-stock="OL3016LP"', html)
        self.assertIn('<small>Prints on</small>OL3016LP · 2&quot; × 2&quot; · 12 per sheet', html)
        self.assertInHTML('<option value="OL3016LP" selected>OL3016LP · 2&quot; × 2&quot; · 12 per sheet</option>', html)
        self.assertEqual(html.count('data-start="'), 12)

    def test_unknown_stock_on_the_page_falls_back_and_is_never_echoed(self):
        r = self.page('?stock=%22%3E%3Cscript%3Ealert(1)%3C/script%3E')
        self.assertIs(r.context['stock'], NEW)
        self.assertNotIn('alert(1)', r.content.decode())
        # The PDFs refuse it outright.
        for name in ('planner:mic_labels_pdf', 'planner:mic_labels_alignment_pdf', 'planner:mic_labels_summary'):
            r = self.client.get(reverse(name) + f'?stock=NOPE&sessions={self.keynote.pk}')
            self.assertEqual(r.status_code, 400, name)

    def test_ticked_sessions_survive_a_stock_change(self):
        both = f'{self.keynote.pk},{self.panel.pk}'
        r = self.page(f'?stock=OL3016LP&sessions={both},{self.their_session.pk},x,²')
        self.assertEqual(r.context['selected_sessions'], {self.keynote.pk, self.panel.pk})
        box = '<input type="checkbox" name="sessions" value="{}" data-day="{}" checked>'
        for session in (self.keynote, self.panel):
            self.assertContains(r, box.format(session.pk, self.day.pk))
        self.assertNotContains(r, 'Theirs')
        self.assertEqual(self.page().context['selected_sessions'], set())

    def test_pdfs_follow_the_stock(self):
        url = reverse('planner:mic_labels_pdf') + f'?sessions={self.keynote.pk}&mode=single'
        for part, per_sheet in (('OL1502WJ', 18), ('OL3016LP', 12)):
            with self.subTest(part=part):
                r = self.client.get(url + '&stock=' + part)
                self.assertEqual(r.status_code, 200)
                self.assertIn(f'-single-{part}-PRINT-AT-ACTUAL-SIZE.pdf', r['Content-Disposition'])
                reader = pdf_reader(r.content)
                self.assertTrue(reader.metadata.title.endswith(STOCKS[part].summary))
                self.assertIn(f'{part} ', reader.pages[0].extract_text())
                r = self.client.get(reverse('planner:mic_labels_alignment_pdf') + '?stock=' + part)
                self.assertEqual(r.status_code, 200)
                self.assertIn(f'ShowStack-label-alignment-{part}-PRINT-AT-ACTUAL-SIZE.pdf',
                              r['Content-Disposition'])
                self.assertIn('ShowStack label alignment: {}.'.format(STOCKS[part].summary),
                              pdf_reader(r.content).pages[0].extract_text())
        # No stock given is the default.
        self.assertIn('-OL1502WJ-', self.client.get(url)['Content-Disposition'])

    def test_running_order_without_the_logo_is_said_on_the_page(self):
        note = 'id="mtp-running-no-logo"'
        self.assertNotContains(self.page(), note)                # no logo, nothing to say
        self.add_logo()
        r = self.page()
        self.assertTrue(r.context['running_available'])
        self.assertTrue(r.context['running_no_logo'])
        self.assertContains(r, note)
        self.assertContains(r, 'Running order prints without the logo on OL1502WJ')
        self.assertNotContains(r, 'name="mode" value="running" disabled')
        old = self.page('?stock=OL3016LP')
        self.assertFalse(old.context['running_no_logo'])
        self.assertNotContains(old, note)

        summary = reverse('planner:mic_labels_summary') + f'?sessions={self.keynote.pk}&mode=running'
        # Five names in one session: one label on the new size, which has
        # no logo to make room for; two under the square label's 18 mm logo.
        self.assertEqual(self.client.get(summary).json()['labels'], 1)
        self.assertEqual(self.client.get(summary + '&stock=OL3016LP').json()['labels'], 2)
        pdf = self.client.get(reverse('planner:mic_labels_pdf')
                              + f'?sessions={self.keynote.pk}&mode=running')
        page = pdf_reader(pdf.content).pages[0]
        self.assertFalse(page['/Resources'].get('/XObject'))     # no logo image
        pdf = self.client.get(reverse('planner:mic_labels_pdf')
                              + f'?sessions={self.keynote.pk}&mode=single')
        self.assertTrue(pdf_reader(pdf.content).pages[0]['/Resources'].get('/XObject'))

    def test_branding_page_speaks_for_the_default_stock(self):
        self.add_logo()
        r = self.client.get(reverse('planner:project_branding'))
        self.assertContains(r, 'up to 10 mm high on OL1502WJ')
        self.assertContains(r, '18 mm on OL3016LP')
        self.assertContains(r, 'Prints across the top of the label, 10 mm high.')
        self.assertContains(r, 'id="pb-running-no-logo"')

    def test_help_says_actual_size_and_links_the_new_stock(self):
        from django.template.loader import render_to_string
        html = render_to_string('help/topics/mic-labels.html')
        self.assertIn('print at <em>Actual Size</em>', html)
        self.assertNotIn('100% /', html)
        self.assertIn('<a href="https://www.onlinelabels.com/products/ol1502wj" target="_blank" '
                      'rel="noopener">Order labels ↗</a>', html)
        self.assertIn('OL1502WJ (2" × 1.5", 18 per sheet)', html)
