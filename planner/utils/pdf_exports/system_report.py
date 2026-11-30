# planner/utils/pdf_exports/system_report.py
"""
System Report PDF Export - Comprehensive report combining all module exports
Generates a complete system document suitable for sharing with crew members.

Design goals (issue #70):
  * Professional, consistent look across every section.
  * Page breaks that respect content flow - a heading never strands at the
    bottom of a page away from its table, and empty filler rows are dropped.
  * A real cover page and a table of contents with live page numbers.
"""

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph,
    Spacer, PageBreak, KeepTogether, HRFlowable, CondPageBreak,
)
from reportlab.platypus.tableofcontents import TableOfContents
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from django.http import HttpResponse
from datetime import datetime
import io
from xml.sax.saxutils import escape

from .pdf_styles import LANDSCAPE_PAGE, MARGIN
from planner.utils import pa_cable_math
from planner.utils.pdf_exports.report_kit import amp_card_table

# ---------------------------------------------------------------------------
# Palette - a restrained, professional scheme built around the ShowStack blue.
# ---------------------------------------------------------------------------
NAVY = colors.HexColor('#16304f')          # section banners + table headers
BLUE = colors.HexColor('#4a9eff')          # accent rules
INK = colors.HexColor('#1f2933')           # primary body text
MUTED = colors.HexColor('#66727f')         # secondary / captions
HAIRLINE = colors.HexColor('#d5dbe1')      # grid lines
ROW_ALT = colors.HexColor('#f3f6f9')       # zebra striping

# Amp rack-view card accents (echo the ShowStack Amp Assignment module)
AMP_NAME = colors.HexColor('#ffe066')      # amp name on the navy header
AMP_ANALOG_BG = colors.HexColor('#ffe066')  # "Analogue Input Label" header
AMP_AES_BG = colors.HexColor('#9ed87a')    # "AES Input Label" header
AMP_OUT_BG = colors.HexColor('#c03a3a')    # output block titles
AMP_PILL_BG = colors.HexColor('#fff2b8')   # IP / Preset pills
AMP_DARK_INK = colors.HexColor('#222222')  # text on the yellow/green fills

USABLE_WIDTH = LANDSCAPE_PAGE[0] - 2 * MARGIN

# Minimum space a subsection needs to *start* on the current page (heading +
# caption + table header + a couple of rows). If less remains, break first so
# the heading never orphans; if more remains, the table starts here and splits
# naturally across the page boundary.
SUBTABLE_MIN_ROOM = 1.5 * inch


# ===========================================================================
# Canvas + document template (footer with page numbers, TOC notifications)
# ===========================================================================
class NumberedCanvas(pdfcanvas.Canvas):
    """Canvas that stamps a 'Page X of Y' footer once the total is known."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(total)
            super().showPage()
        super().save()

    def _draw_footer(self, total):
        page = self._pageNumber
        # Cover page (page 1) stays clean - no footer chrome.
        if page < self._footer_from_page:
            return
        self.saveState()
        width = self._pagesize[0]
        y = 0.32 * inch
        self.setStrokeColor(HAIRLINE)
        self.setLineWidth(0.5)
        self.line(MARGIN, y + 10, width - MARGIN, y + 10)
        self.setFont('Helvetica', 8)
        self.setFillColor(MUTED)
        if self._report_project_name:
            self.drawString(MARGIN, y, self._report_project_name)
        self.drawCentredString(width / 2.0, y, f"Page {page} of {total}")
        self.drawRightString(width - MARGIN, y, "ShowStack • showstack.io")
        self.restoreState()

    # Defaults only. Each build passes its own subclass carrying the project
    # name; never assign to these on NumberedCanvas itself.
    _report_project_name = ''
    _footer_from_page = 2


class SystemReportDoc(SimpleDocTemplate):
    """Doc template that feeds heading flowables into the Table of Contents."""

    def afterFlowable(self, flowable):
        if not isinstance(flowable, Paragraph):
            return
        style = flowable.style.name
        if style == 'TOCSection':
            self.notify('TOCEntry', (0, flowable.getPlainText(), self.page))
        elif style == 'TOCSub':
            self.notify('TOCEntry', (1, flowable.getPlainText(), self.page))


# ===========================================================================
# Paragraph styles
# ===========================================================================
def _styles():
    return {
        'cover_title': ParagraphStyle(
            'CoverTitle', fontSize=34, textColor=NAVY, alignment=TA_CENTER,
            fontName='Helvetica-Bold', leading=38, spaceAfter=6),
        'cover_sub': ParagraphStyle(
            'CoverSub', fontSize=18, textColor=BLUE, alignment=TA_CENTER,
            fontName='Helvetica-Bold', leading=22),
        'cover_meta': ParagraphStyle(
            'CoverMeta', fontSize=11, textColor=MUTED, alignment=TA_CENTER,
            fontName='Helvetica', leading=16),
        # Section banner text (also the TOC hook)
        'section': ParagraphStyle(
            'TOCSection', fontSize=17, textColor=colors.white,
            fontName='Helvetica-Bold', leading=20),
        # Sub-heading inside a section (console/device/cable name); TOC hook
        'sub': ParagraphStyle(
            'TOCSub', fontSize=12, textColor=NAVY, fontName='Helvetica-Bold',
            spaceBefore=10, spaceAfter=4, leading=15),
        'caption': ParagraphStyle(
            'Caption', fontSize=9, textColor=MUTED, fontName='Helvetica-Bold',
            spaceBefore=4, spaceAfter=3, leading=12),
        'meta': ParagraphStyle(
            'Meta', fontSize=9, textColor=MUTED, fontName='Helvetica',
            spaceAfter=2, leading=12),
        'empty': ParagraphStyle(
            'Empty', fontSize=10, textColor=MUTED, fontName='Helvetica-Oblique',
            spaceBefore=6, leading=14),
        'toc_head': ParagraphStyle(
            'TOCHead', fontSize=20, textColor=NAVY, fontName='Helvetica-Bold',
            spaceAfter=16),
    }


# ===========================================================================
# Shared building blocks
# ===========================================================================
def _section_banner(number, title, styles):
    """A full-width navy banner: '1   Consoles' with a blue accent underline."""
    para = Paragraph(f"{number}&nbsp;&nbsp;&nbsp;{title}", styles['section'])
    banner = Table([[para]], colWidths=[USABLE_WIDTH])
    banner.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), NAVY),
        ('LINEBELOW', (0, 0), (-1, -1), 2.5, BLUE),
        ('TOPPADDING', (0, 0), (-1, -1), 9),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 9),
        ('LEFTPADDING', (0, 0), (-1, -1), 12),
        ('RIGHTPADDING', (0, 0), (-1, -1), 12),
    ]))
    return banner


def _prune_empty_columns(headers, data, col_widths, keep=()):
    """Drop columns whose every data cell is blank (keeps report tight).

    ``keep`` is a set of column indices that are never dropped.
    """
    keep = set(keep)
    used = []
    for c in range(len(headers)):
        if c in keep or any(str(row[c]).strip() for row in data):
            used.append(c)
    headers = [headers[c] for c in used]
    data = [[row[c] for c in used] for row in data]
    col_widths = [col_widths[c] for c in used]
    return headers, data, col_widths


# Column headers whose values are short codes/numbers and read better centered.
NUMERIC_HEADERS = {
    'Dante #', 'Input Ch', 'Aux', 'Matrix', 'BP #', '#', 'Qty', 'Count',
    'Length', 'Current/Unit', 'Total Current', 'Input #', 'Output #', 'Ch',
    'Output', 'CH 1', 'CH 2', 'CH 3', 'CH 4',
}


# Minimum data rows that may land on either side of a table page break, so a
# split never strands a single line before the next heading.
MIN_SPLIT_ROWS = 2


class MinRowsTable(Table):
    """A Table that refuses to split off fewer than MIN_SPLIT_ROWS data rows.

    ReportLab's default split places as many rows as fit, which can leave a
    lone row on the next page. We post-process the split: if too few rows
    would sit before the break we push the whole table to the next frame; if
    too few would carry over we re-split a row earlier so the tail keeps at
    least MIN_SPLIT_ROWS.
    """

    def _header_rows(self):
        rr = self.repeatRows
        if isinstance(rr, int):
            return rr
        return (max(rr) + 1) if rr else 0

    def split(self, availWidth, availHeight):
        parts = Table.split(self, availWidth, availHeight)
        if len(parts) < 2:
            return parts

        m = MIN_SPLIT_ROWS
        n_head = self._header_rows()
        total_data = self._nrows - n_head
        if total_data <= m:
            return []  # too small to split sensibly - move the whole table down

        first_data = parts[0]._nrows - n_head
        tail_data = parts[1]._nrows - n_head

        if first_data < m:
            return []  # would orphan the top - move the whole table to next frame

        if tail_data < m:
            k = m - tail_data                       # rows to pull down into the tail
            if first_data - k < m:
                return []                           # can't satisfy both sides here
            boundary = n_head + first_data          # original row index of the break
            row_heights = self._rowHeights or []
            trim = sum(row_heights[boundary - k:boundary])
            retry = Table.split(self, availWidth, availHeight - trim)
            return retry if len(retry) >= 2 else []

        return parts


def _data_table(headers, data, col_widths, zebra=True, extra_style=()):
    """Build a styled data table. Returns None when there is nothing to show.

    Alignment is chosen per column from the header label, so it stays correct
    even after empty columns are pruned away. ``zebra=False`` leaves out the
    row stripes and the rule under each row, for a caller that groups rows
    (``extra_style`` then sets its own backgrounds and rules).
    """
    if not data:
        return None
    table_data = [headers] + data
    table = MinRowsTable(table_data, colWidths=col_widths, repeatRows=1, hAlign='LEFT')
    style = [
        # Header row
        ('BACKGROUND', (0, 0), (-1, 0), NAVY),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 8.5),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('TOPPADDING', (0, 0), (-1, 0), 6),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
        # Body
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 8),
        ('TEXTCOLOR', (0, 1), (-1, -1), INK),
        ('ALIGN', (0, 1), (-1, -1), 'LEFT'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LINEBELOW', (0, 0), (-1, 0), 1.5, BLUE),
        ('TOPPADDING', (0, 1), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]
    if zebra:
        style += [('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, ROW_ALT]),
                  ('LINEBELOW', (0, 1), (-1, -1), 0.25, HAIRLINE)]
    for c, head in enumerate(headers):
        if head in NUMERIC_HEADERS:
            style.append(('ALIGN', (c, 1), (c, -1), 'CENTER'))
    table.setStyle(TableStyle(style + list(extra_style)))
    return table


def _num_key(value):
    """Safe numeric sort key for CharField numbers (avoids Postgres cast crash)."""
    try:
        return (0, int(str(value).strip()))
    except (TypeError, ValueError):
        return (1, 0)  # blanks / non-numeric sort last, stably


def _keep(flowables):
    """Wrap a heading + its table so the heading never orphans at a page break."""
    return KeepTogether([f for f in flowables if f is not None])


# ===========================================================================
# Main entry point
# ===========================================================================
def export_system_report(request):
    """Generate the comprehensive system report PDF for the active project."""
    from planner.models import (
        Console, Device, SystemProcessor, Amp,
        PACableSchedule, CommBeltPack,
        PowerDistributionPlan, SoundvisionPrediction,
    )

    if not hasattr(request, 'current_project') or not request.current_project:
        return _empty_project_pdf()

    project = request.current_project
    styles = _styles()

    response = HttpResponse(content_type='application/pdf')
    filename = f"{project.name.replace(' ', '_')}_Complete_System_Report.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"'

    buffer = io.BytesIO()
    doc = SystemReportDoc(
        buffer, pagesize=LANDSCAPE_PAGE,
        rightMargin=MARGIN, leftMargin=MARGIN,
        topMargin=MARGIN, bottomMargin=0.6 * inch,
        title=f"{project.name} - Complete System Report",
    )

    story = []
    story += _cover_page(project, styles)
    story += _table_of_contents(styles)

    story += _section_consoles(project, styles, Console)
    story += _section_devices(project, styles, Device)
    story += _section_processors(project, styles, SystemProcessor)
    story += _section_amplifiers(project, styles, Amp)
    story += _section_pa_cable(project, styles, PACableSchedule)
    story += _section_comm(project, styles, CommBeltPack)
    story += _section_power(project, styles, PowerDistributionPlan)
    story += _section_soundvision(project, styles, SoundvisionPrediction)

    # A canvas class per build, so the footer's project name is never shared
    # state: two reports built at once (or one after the other) cannot print
    # each other's name. Same pattern as the power-plan PDF below.
    canvas = type('SystemReportCanvas', (NumberedCanvas,),
                  {'_report_project_name': project.name})
    doc.multiBuild(story, canvasmaker=canvas)

    pdf = buffer.getvalue()
    buffer.close()
    response.write(pdf)
    return response


# ===========================================================================
# Cover + TOC
# ===========================================================================
def _cover_page(project, styles):
    story = [
        Spacer(1, 2.4 * inch),
        Paragraph("Complete System Report", styles['cover_title']),
        Spacer(1, 0.15 * inch),
        HRFlowable(width=3.2 * inch, thickness=2, color=BLUE,
                   spaceBefore=4, spaceAfter=18, hAlign='CENTER'),
        Paragraph(project.name, styles['cover_sub']),
        Spacer(1, 0.5 * inch),
        Paragraph(
            f"Generated {datetime.now().strftime('%B %d, %Y at %I:%M %p')}",
            styles['cover_meta']),
        Paragraph("Prepared with ShowStack • showstack.io", styles['cover_meta']),
        PageBreak(),
    ]
    return story


def _table_of_contents(styles):
    toc = TableOfContents()
    toc.levelStyles = [
        ParagraphStyle('TOCL0', fontSize=12, fontName='Helvetica-Bold',
                       textColor=INK, leftIndent=6, firstLineIndent=-6,
                       spaceBefore=8, leading=18),
        ParagraphStyle('TOCL1', fontSize=9.5, fontName='Helvetica',
                       textColor=MUTED, leftIndent=26, firstLineIndent=0,
                       spaceBefore=2, leading=13),
    ]
    return [
        Paragraph("Table of Contents", styles['toc_head']),
        toc,
        PageBreak(),
    ]


# ===========================================================================
# Section 1 - Consoles
# ===========================================================================
def _section_consoles(project, styles, Console):
    from django.db.models import Q
    story = [_section_banner("1", "Consoles", styles), Spacer(1, 0.12 * inch)]
    consoles = Console.objects.filter(project=project).order_by('name')

    if not consoles.exists():
        story.append(Paragraph("No consoles configured.", styles['empty']))
        story.append(PageBreak())
        return story

    for console in consoles:
        blocks = [Paragraph(f"Console: {console.name}", styles['sub'])]

        # ---- Inputs (only rows with real signal content) ----
        inputs = sorted(
            console.consoleinput_set.all(),
            key=lambda i: _num_key(i.dante_number or i.input_ch),
        )
        rows = []
        for inp in inputs:
            if not (inp.source or '').strip():
                continue  # skip empty channels - this was the page-bloat culprit
            rows.append([
                str(inp.dante_number or ''), inp.input_ch or '', inp.source or '',
                inp.source_hardware or '', inp.group or '', inp.dca or '',
                inp.mute or '', inp.direct_out or '', inp.omni_in or '',
            ])
        if rows:
            headers = ['Dante #', 'Input Ch', 'Source', 'Src Hardware', 'Group',
                       'DCA', 'Mute', 'Direct Out', 'Omni In']
            widths = [0.7, 0.7, 1.9, 1.3, 0.7, 0.6, 0.6, 0.9, 0.8]
            widths = [w * inch for w in widths]
            headers, data, widths = _prune_empty_columns(headers, rows, widths, keep={1, 2})
            story += _emit_subtable(blocks, "Inputs", headers, data, widths, styles)
            blocks = []

        # ---- Aux outputs ----
        aux = sorted(
            console.consoleauxoutput_set.all(),
            key=lambda a: _num_key(a.aux_number),
        )
        rows = []
        for a in aux:
            if not (a.name or '').strip():
                continue  # numbered-but-unnamed = empty bus, skip
            rows.append([
                str(a.dante_number or ''), a.aux_number or '', a.name or '',
                a.mono_stereo or '', getattr(a, 'bus_type', '') or '',
                getattr(a, 'omni_out', '') or '',
            ])
        if rows:
            headers = ['Dante #', 'Aux', 'Name', 'Mono/Stereo', 'Bus Type', 'Omni Out']
            widths = [w * inch for w in (0.8, 0.7, 2.8, 1.1, 1.1, 1.0)]
            headers, data, widths = _prune_empty_columns(headers, rows, widths, keep={1, 2})
            story += _emit_subtable(blocks, "Aux Outputs", headers, data, widths, styles)
            blocks = []

        # ---- Matrix outputs ----
        matrix = sorted(
            console.consolematrixoutput_set.all(),
            key=lambda m: _num_key(m.matrix_number),
        )
        rows = []
        for m in matrix:
            if not (m.name or '').strip():
                continue  # numbered-but-unnamed = empty matrix, skip
            rows.append([
                str(m.dante_number or ''), m.matrix_number or '', m.name or '',
                m.mono_stereo or '', getattr(m, 'destination', '') or '',
                getattr(m, 'omni_out', '') or '',
            ])
        if rows:
            headers = ['Dante #', 'Matrix', 'Name', 'Mono/Stereo', 'Destination', 'Omni Out']
            widths = [w * inch for w in (0.8, 0.7, 2.6, 1.1, 1.4, 0.9)]
            headers, data, widths = _prune_empty_columns(headers, rows, widths, keep={1, 2})
            story += _emit_subtable(blocks, "Matrix Outputs", headers, data, widths, styles)
            blocks = []

        # ---- Stereo outputs ----
        rows = []
        for s in console.consolestereooutput_set.all():
            buss = s.get_stereo_type_display() if s.stereo_type else ''
            if not ((s.name or '').strip() or buss):
                continue
            rows.append([
                str(s.dante_number or ''), buss,
                s.name or '', getattr(s, 'omni_out', '') or '',
            ])
        if rows:
            headers = ['Dante #', 'Buss', 'Name', 'Omni Out']
            widths = [w * inch for w in (0.9, 1.4, 3.2, 1.0)]
            headers, data, widths = _prune_empty_columns(headers, rows, widths, keep={1, 2})
            story += _emit_subtable(blocks, "Stereo Outputs", headers, data, widths, styles)
            blocks = []

        # Console had a heading but no populated tables at all.
        if blocks:
            blocks.append(Paragraph("No channel data configured for this console.", styles['empty']))
            story.append(_keep(blocks))

        story.append(Spacer(1, 0.2 * inch))

    story.append(PageBreak())
    return story


# Rough flowable heights (pt) for deciding keep-whole vs. split.
_ROW_H, _HEADER_H, _CAPTION_H, _HEADING_H = 22, 24, 18, 30
# A block estimated at or under this height is kept whole (never split, so it
# can't leave a one-row widow). Kept below "page height minus banner" so a
# kept block always still fits under a section banner - preserving the
# no-blank-gap behaviour. Taller blocks must span pages, so they split.
MAX_KEEP_HEIGHT = 470


def _table_block(flowables, n_rows, n_headings=0):
    """Lay out a heading/caption/table group.

    Short enough to fit a page -> KeepTogether so it moves as one unit and
    never splits off a lone widow row. Taller than a page -> CondPageBreak
    (guarantees room to start, no orphaned heading) then let it split with a
    repeating header row.
    """
    flowables = [f for f in flowables if f is not None]
    est = _HEADER_H + _CAPTION_H + n_rows * _ROW_H + _HEADING_H * n_headings
    if est <= MAX_KEEP_HEIGHT:
        return [_keep(flowables)]
    return [CondPageBreak(SUBTABLE_MIN_ROOM)] + flowables


def _emit_subtable(pending_blocks, caption, headers, data, widths, styles):
    """Emit a captioned table, kept whole when it fits a page and split
    (without orphaning its heading) when it doesn't. See _table_block."""
    table = _data_table(headers, data, widths)
    if table is None:
        return []
    caption_para = Paragraph(caption, styles['caption'])
    return _table_block(list(pending_blocks) + [caption_para, table],
                        len(data), n_headings=len(pending_blocks))


# ===========================================================================
# Section 2 - I/O Devices
# ===========================================================================
def _section_devices(project, styles, Device):
    story = [_section_banner("2", "Devices", styles), Spacer(1, 0.12 * inch)]
    devices = Device.objects.filter(project=project).order_by('name')

    if not devices.exists():
        story.append(Paragraph("No I/O devices configured.", styles['empty']))
        story.append(PageBreak())
        return story

    # Issue #240: a link on a port whose type is set and is not what the link
    # carries, as the Wiring Diagram's Warnings list it (worked out now from
    # the port types; nothing stored).
    from planner.connections import endpoints as ep
    from planner.connections.graph import PORT_TYPE_NAMES, project_graph
    type_warnings = {}
    for w in project_graph(project)['warnings']:
        if w['kind'] == 'port_type':
            type_warnings.setdefault(w['node'], []).append(w)

    for device in devices:
        header_blocks = [Paragraph(f"Device: {device.name}", styles['sub'])]
        if device.location:
            header_blocks.append(Paragraph(f"Location: {device.location.name}", styles['meta']))
        emitted = False

        # Physical port = 1-based position (ordered like the edit grid), NOT the
        # stored input_number, which can hold legacy/global values. Blank ports
        # are counted so the numbering lines up with the device's own labels.
        inputs = device.inputs.filter(input_number__isnull=False).order_by('input_number')
        rows = []
        for port, inp in enumerate(inputs, 1):
            label = (inp.signal_name or '').strip()
            console_source = ''
            if inp.console_input:
                if not label:
                    label = inp.console_input.source or ''
                if inp.console_input.console:
                    console_source = f"{inp.console_input.console.name} - Input {inp.console_input.input_ch}"
            if not (label or console_source):
                continue
            rows.append([str(port), label, console_source])
        if rows:
            headers = ['Input #', 'Signal', 'Console Source']
            widths = [w * inch for w in (0.9, 2.6, 3.6)]
            story += _emit_subtable(header_blocks, "Inputs", headers, rows, widths, styles)
            header_blocks = []
            emitted = True

        outputs = device.outputs.filter(output_number__isnull=False).order_by('output_number')
        rows = [[str(port), o.signal_name or '']
                for port, o in enumerate(outputs, 1) if (o.signal_name or '').strip()]
        if rows:
            headers = ['Output #', 'Signal Name']
            widths = [w * inch for w in (0.9, 6.2)]
            story += _emit_subtable(header_blocks, "Outputs", headers, rows, widths, styles)
            header_blocks = []
            emitted = True

        rows = [[w['port'], w['name'], PORT_TYPE_NAMES[w['port_type']],
                 PORT_TYPE_NAMES[w['transport']], w['far']]
                for w in type_warnings.get(ep.node_id(ep.DEVICE, device.pk), [])]
        if rows:
            headers = ['Port', 'Signal Name', 'Port type', 'Linked as', 'Linked to']
            widths = [w * inch for w in (0.8, 2.0, 0.9, 0.9, 2.5)]
            story += _emit_subtable(header_blocks, "Port type warnings: the port's type does "
                                    "not match the link", headers, rows, widths, styles)
            header_blocks = []
            emitted = True

        if not emitted:
            header_blocks.append(Paragraph("No input/output signals configured.", styles['empty']))
            story.append(_keep(header_blocks))

        story.append(Spacer(1, 0.2 * inch))

    story.append(PageBreak())
    return story


# ===========================================================================
# Section 3 - System Processors
# ===========================================================================
# Present processor I/O grouped Analog -> AES -> AVB, then by channel.
_PROC_TYPE_ORDER = {'ANALOG': 0, 'AES': 1, 'AVB': 2}


def _proc_channel_sort(chan, type_attr):
    return (_PROC_TYPE_ORDER.get(getattr(chan, type_attr, ''), 9), chan.channel_number)


def _section_processors(project, styles, SystemProcessor):
    story = [_section_banner("3", "System Processors", styles), Spacer(1, 0.12 * inch)]
    procs = SystemProcessor.objects.filter(project=project).order_by('name')

    if not procs.exists():
        story.append(Paragraph("No system processors configured.", styles['empty']))
        story.append(PageBreak())
        return story

    for proc in procs:
        type_disp = (proc.get_device_type_display()
                     if hasattr(proc, 'get_device_type_display') else proc.device_type)
        head = [Paragraph(f"Processor: {proc.name}", styles['sub'])]
        meta_bits = [f"Type: {type_disp}"]
        if proc.location:
            meta_bits.append(f"Location: {proc.location.name}")
        if proc.ip_address:
            meta_bits.append(f"IP: {proc.ip_address}")
        head.append(Paragraph("  •  ".join(meta_bits), styles['meta']))
        if getattr(proc, 'notes', None):
            head.append(Paragraph(f"Notes: {proc.notes}", styles['meta']))

        in_rows, out_rows, out_headers, out_widths = [], [], None, None
        p1 = getattr(proc, 'p1_config', None)
        gal = getattr(proc, 'galaxy_config', None)

        if p1:
            for c in sorted(p1.inputs.all(), key=lambda c: _proc_channel_sort(c, 'input_type')):
                if (c.label or '').strip():
                    in_rows.append([c.get_input_type_display(), str(c.channel_number), c.label])
            for c in sorted(p1.outputs.all(), key=lambda c: _proc_channel_sort(c, 'output_type')):
                if (c.label or '').strip() or c.assigned_bus:
                    out_rows.append([
                        c.get_output_type_display(), str(c.channel_number), c.label or '',
                        f"Bus {c.assigned_bus}" if c.assigned_bus else '',
                    ])
            out_headers = ['Type', 'Ch', 'Label', 'Bus']
            out_widths = [w * inch for w in (1.5, 0.8, 4.2, 1.2)]
        elif gal:
            for c in sorted(gal.inputs.all(), key=lambda c: _proc_channel_sort(c, 'input_type')):
                if (c.label or '').strip():
                    in_rows.append([c.get_input_type_display(), str(c.channel_number), c.label])
            for c in sorted(gal.outputs.all(), key=lambda c: _proc_channel_sort(c, 'output_type')):
                if (c.label or '').strip() or c.assigned_bus or (c.destination or '').strip():
                    out_rows.append([
                        c.get_output_type_display(), str(c.channel_number), c.label or '',
                        f"Bus {c.assigned_bus}" if c.assigned_bus else '', c.destination or '',
                    ])
            out_headers = ['Type', 'Ch', 'Label', 'Bus', 'Destination']
            out_widths = [w * inch for w in (1.3, 0.7, 2.9, 1.0, 2.6)]

        emitted = False
        if in_rows:
            in_headers = ['Type', 'Ch', 'Label']
            in_widths = [w * inch for w in (1.7, 0.8, 5.0)]
            story += _emit_subtable(head, "Inputs", in_headers, in_rows, in_widths, styles)
            head = []
            emitted = True
        if out_rows:
            # Drop Bus / Destination columns when nothing populates them.
            out_headers, out_rows, out_widths = _prune_empty_columns(
                out_headers, out_rows, out_widths, keep={0, 1, 2})
            story += _emit_subtable(head, "Outputs", out_headers, out_rows, out_widths, styles)
            head = []
            emitted = True

        if not emitted:
            note = ("No channels labeled." if (p1 or gal)
                    else "No channel configuration for this processor.")
            head.append(Paragraph(note, styles['empty']))
            story.append(_keep(head))

        story.append(Spacer(1, 0.2 * inch))

    story.append(PageBreak())
    return story


# ===========================================================================
# Section 4 - Amplifiers (Amp Assignments)
# ===========================================================================
# Card geometry (echoes the module's 3-column front-panel: inputs | mid | outs)
_AMP_COLS = [3.4 * inch, 2.5 * inch, 4.1 * inch]

# Small paragraph styles used inside amp cards.
_AMP_P = {
    'name': ParagraphStyle('AmpName', fontSize=12, leading=14, textColor=AMP_NAME,
                           fontName='Helvetica-Bold'),
    'val': ParagraphStyle('AmpVal', fontSize=7, leading=8.5, textColor=INK),
    'hdr': ParagraphStyle('AmpHdr', fontSize=6.5, leading=8, textColor=colors.white,
                          fontName='Helvetica-Bold'),
    'hdrc': ParagraphStyle('AmpHdrC', fontSize=6.5, leading=8, textColor=colors.white,
                           fontName='Helvetica-Bold', alignment=TA_CENTER),
    'dark': ParagraphStyle('AmpDark', fontSize=6.5, leading=8, textColor=AMP_DARK_INK,
                           fontName='Helvetica-Bold', alignment=TA_CENTER),
    'pill': ParagraphStyle('AmpPill', fontSize=10, leading=11, textColor=AMP_DARK_INK,
                           alignment=TA_CENTER),
    'outc': ParagraphStyle('AmpOut', fontSize=7.5, leading=9, textColor=colors.white,
                           fontName='Helvetica-Bold', alignment=TA_CENTER),
}


def _amp_inputs_table(channels):
    """Left panel: one row per channel - XLR / AVB Stream / Analogue / AES.

    The module stacks the analogue and AES blocks vertically; on a fixed page
    that doubles the height, so we place them side by side while keeping the
    module's colour cues (navy XLR/AVB, yellow Analogue header, green AES).
    """
    P = _AMP_P
    data = [[Paragraph('XLR', P['hdrc']), Paragraph('AVB Stream', P['hdr']),
             Paragraph('Analogue Input', P['dark']), Paragraph('AES Input', P['dark'])]]
    for c in channels:
        data.append([str(c.channel_number),
                     Paragraph(c.avb_stream or '', P['val']),
                     Paragraph(c.analog_input or '', P['val']),
                     Paragraph(c.aes_input or '', P['val'])])

    t = Table(data, colWidths=[0.35 * inch, 1.0 * inch, 1.05 * inch, 1.0 * inch],
              hAlign='LEFT')
    t.setStyle(TableStyle([
        ('GRID', (0, 0), (-1, -1), 0.4, HAIRLINE),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('FONTSIZE', (0, 0), (-1, -1), 7),
        ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('BACKGROUND', (0, 0), (1, 0), NAVY),           # XLR + AVB headers
        ('BACKGROUND', (2, 0), (2, 0), AMP_ANALOG_BG),  # Analogue header (yellow)
        ('BACKGROUND', (3, 0), (3, 0), AMP_AES_BG),     # AES header (green)
        ('BACKGROUND', (0, 0), (0, -1), NAVY),          # XLR / channel-number column
        ('TEXTCOLOR', (0, 0), (0, -1), colors.white),
        ('ALIGN', (0, 0), (0, -1), 'CENTER'),
    ]))
    return t


def _amp_pill(label, value):
    P = _AMP_P
    p = Paragraph(
        f'<font size="6" color="#8a7400"><b>{label}</b></font><br/>'
        f'<b>{value or "&mdash;"}</b>', P['pill'])
    t = Table([[p]], colWidths=[2.2 * inch], hAlign='LEFT')
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), AMP_PILL_BG),
        ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#c0a020')),
        ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 6), ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))
    return t


def _amp_middle(amp, channels):
    """Middle panel: IP + Preset pills, then per-channel settings."""
    P = _AMP_P
    flow = [_amp_pill('IP ADDRESS', amp.ip_address or ''), Spacer(1, 4),
            _amp_pill('PRESET', (amp.preset or '').strip())]
    setting_rows = [[str(c.channel_number),
                     c.get_channel_setting_display() if c.channel_setting else '']
                    for c in channels if c.channel_setting]
    if setting_rows:
        data = [[Paragraph('Ch', P['hdrc']), Paragraph('Setting', P['hdr'])]] + setting_rows
        t = Table(data, colWidths=[0.4 * inch, 1.8 * inch], hAlign='LEFT')
        t.setStyle(TableStyle([
            ('GRID', (0, 0), (-1, -1), 0.4, HAIRLINE),
            ('BACKGROUND', (0, 0), (-1, 0), NAVY),
            ('FONTSIZE', (0, 0), (-1, -1), 7),
            ('ALIGN', (0, 0), (0, -1), 'CENTER'),
            ('TEXTCOLOR', (0, 1), (-1, -1), INK),
            ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
            ('LEFTPADDING', (0, 0), (-1, -1), 4), ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ]))
        flow += [Spacer(1, 6), t]
    return flow


def _amp_output_block(title, rows):
    """One red-titled output block: [label | value] rows."""
    P = _AMP_P
    title_tbl = Table([[Paragraph(title, P['outc'])]], colWidths=[3.9 * inch], hAlign='LEFT')
    title_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), AMP_OUT_BG),
        ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ]))
    body = [[str(lbl), Paragraph(str(val or ''), P['val'])] for lbl, val in rows]
    body_tbl = Table(body, colWidths=[0.5 * inch, 3.4 * inch], hAlign='LEFT')
    body_tbl.setStyle(TableStyle([
        ('GRID', (0, 0), (-1, -1), 0.4, HAIRLINE),
        ('BACKGROUND', (0, 0), (0, -1), NAVY),
        ('TEXTCOLOR', (0, 0), (0, -1), colors.white),
        ('ALIGN', (0, 0), (0, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('FONTSIZE', (0, 0), (-1, -1), 7),
        ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('LEFTPADDING', (0, 0), (-1, -1), 4), ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]))
    return [title_tbl, body_tbl, Spacer(1, 6)]


def _amp_outputs(amp):
    """Right panel: NL4 / CaCom / SC32 output blocks per the amp model."""
    model = amp.amp_model
    flow = []
    if model and model.nl4_connector_count:
        flow += _amp_output_block('NL4 Out', [
            (n, getattr(amp, f'output_{n}', '')) for n in (1, 2, 3, 4)])
    if model and model.cacom_output_count:
        rows = []
        for ci in range(1, min(model.cacom_output_count + 1, 5)):
            base = (ci - 1) * 4
            for n in range(1, 5):
                rows.append((base + n, getattr(amp, f'cacom_{ci}_ch{n}', '')))
        flow += _amp_output_block('CaCom Out', rows)
    if model and getattr(model, 'sc32_connector_count', 0):
        flow += _amp_output_block('SC32 Out', [
            (n, getattr(amp, f'sc32_ch{n}', '')) for n in range(1, 17)])
    if not flow:
        # No model connector info - fall back to the generic four outputs.
        generic = [(n, getattr(amp, f'output_{n}', '')) for n in (1, 2, 3, 4)]
        if any((v or '').strip() for _, v in generic):
            flow += _amp_output_block('Outputs', generic)
    return flow or [Paragraph('No outputs', _AMP_P['val'])]


def _amp_card(amp):
    """Assemble one amp front-panel card matching the rack-view module."""
    channels = sorted(amp.channels.all(), key=lambda c: c.channel_number)
    model = amp.amp_model
    model_str = f"{model.manufacturer} {model.model_name}" if model else ""
    header = Paragraph(
        f'<font color="#ffe066"><b>{amp.name}</b></font>'
        + (f'&nbsp;&nbsp;<font color="#c9d6e3" size="8">{model_str}</font>' if model_str else ''),
        _AMP_P['name'])

    return amp_card_table(header, amp, channels, _amp_inputs_table, _amp_middle,
                          _amp_outputs)


def _section_amplifiers(project, styles, Amp):
    story = [_section_banner("4", "Amplifiers", styles), Spacer(1, 0.12 * inch)]
    amps = (Amp.objects.filter(project=project)
            .select_related('location', 'amp_model__power_profile')
            .prefetch_related('channels__cabinet_section__cabinet__sections',
                              'amp_model__power_profile__load_ratings',
                              'amp_model__power_profile__drive_capacities')
            .order_by('location__sort_order', 'location__name', 'sort_order', 'name'))

    if not amps.exists():
        story.append(Paragraph("No amplifiers configured.", styles['empty']))
        story.append(PageBreak())
        return story

    current_location = object()  # sentinel so the first rack always prints
    for amp in amps:
        loc_name = amp.location.name if amp.location else 'Unassigned'
        if loc_name != current_location:
            current_location = loc_name
            story.append(CondPageBreak(SUBTABLE_MIN_ROOM))
            story.append(Paragraph(loc_name, styles['sub']))
        # Keep the whole card together so its header never splits from the body;
        # the combined input layout keeps every card well under a page tall.
        story.append(_keep([_amp_card(amp)]))
        story.append(Spacer(1, 0.14 * inch))

    story.append(PageBreak())
    return story


# ===========================================================================
# Section 5 - PA Cable Schedule
# ===========================================================================
def _section_pa_cable(project, styles, PACableSchedule):
    story = [_section_banner("5", "PA Cable Schedule", styles), Spacer(1, 0.12 * inch)]
    cables = (PACableSchedule.objects
              .filter(project=project)
              .select_related('label', 'amp', 'amp_location')
              .prefetch_related('fan_outs', 'speaker_arrays', 'links')
              .order_by('label'))

    if not cables.exists():
        story.append(Paragraph("No PA cable runs configured.", styles['empty']))
        story.append(PageBreak())
        return story

    rows = []
    for cable in cables:
        # One tidy row per cable run, with fan-outs summarised inline.
        fan_str = ", ".join(
            f"{fo.get_fan_out_type_display()} x{fo.quantity or 1}"
            for fo in cable.fan_outs.all() if fo.fan_out_type
        ) or '-'
        # Every column here reads a live field, never one of the
        # editable=False "hidden compatibility" mirrors on PACableSchedule
        # (zone / cable_type / quantity / length_per_run / service_loop /
        # from_location / to_location). Those mirrors are only refreshed by
        # save(), so anything written without it -- queryset update(),
        # bulk_create, bulk_update, an admin bulk action -- leaves them
        # holding the previous value, and the report printed history.
        #
        #   label                 -> cable_label_display     (was `label`)
        #   amp / amp_location    -> from_display
        #   destination / arrays  -> to_display              (was `to_location`)
        #   cable                 -> cable_type_label(cable) (was `cable_type`)
        #   length                -> length                  (was length_per_run)
        #   count                 -> count                   (was `quantity`)
        #
        # The label / from / to properties are the same three the PA Cable
        # changelist, its CSV and PDF use, so this cannot disagree with them.
        #
        # cable_type_label() additionally flags a value that is not a known
        # choice instead of printing it as though it were a real type.
        rows.append([
            cable.cable_label_display,
            cable.from_display,
            cable.to_display,
            pa_cable_math.cable_type_label(cable.cable),
            str(cable.length) if cable.length else '',
            str(cable.count) if cable.count else '0',
            fan_str,
        ])
        # A linked run's daisy chain: one row per link under it, with the
        # link's own type, length and quantity. Its note follows its name,
        # the table having no notes column.
        for n, link in enumerate(cable.links.all(), start=1):
            name = pa_cable_math.link_row_text(n, link)
            rows.append([
                '', '',
                f'{name} ({link.note})' if link.note else name,
                pa_cable_math.cable_type_label(link.cable),
                str(link.length) if link.length and not pa_cable_math.is_jumper(link.cable) else '',
                str(link.quantity),
                '-',
            ])
    headers = ['Cable Label', 'From', 'To', 'Cable Type', 'Length', 'Count',
               'Fan Outs']
    widths = [w * inch for w in (1.0, 1.5, 1.8, 1.2, 0.7, 0.6, 2.8)]
    table = _data_table(headers, rows, widths)
    if table:
        story.append(table)

    story.append(PageBreak())
    return story


# ===========================================================================
# Section 5 - COMM System
# ===========================================================================
def _section_comm(project, styles, CommBeltPack):
    story = [_section_banner("6", "COMM System", styles), Spacer(1, 0.12 * inch)]
    any_packs = False

    for system_type, type_name in [('WIRELESS', 'Wireless System'),
                                   ('HARDWIRED', 'Hardwired System')]:
        packs = sorted(
            CommBeltPack.objects.filter(project=project, system_type=system_type),
            key=lambda p: _num_key(p.bp_number),
        )
        if not packs:
            continue
        any_packs = True

        rows = []
        for pack in packs:
            channels = pack.channels.all().order_by('channel_number')
            ch = []
            for c in channels[:4]:
                if c.channel:
                    ch.append(str(getattr(c.channel, 'abbreviation', c.channel) or ''))
                else:
                    ch.append('')
            while len(ch) < 4:
                ch.append('')
            rows.append([
                str(pack.bp_number or ''),
                pack.position.name if pack.position else '',
                pack.name.name if pack.name else '',
                pack.unit_location.name if pack.unit_location else '',
                pack.get_headset_display() if pack.headset else '',
                ch[0], ch[1], ch[2], ch[3], pack.ip_address or '',
            ])
        headers = ['BP #', 'Position', 'Name', 'Location', 'Headset',
                   'CH 1', 'CH 2', 'CH 3', 'CH 4', 'IP']
        widths = [w * inch for w in (0.5, 1.4, 1.5, 1.1, 0.8, 0.6, 0.6, 0.6, 0.6, 1.1)]
        heading = Paragraph(type_name, styles['sub'])
        table = _data_table(headers, rows, widths)
        story += _table_block([heading, table], len(rows), n_headings=1)
        story.append(Spacer(1, 0.2 * inch))

    if not any_packs:
        story.append(Paragraph("No COMM belt packs configured.", styles['empty']))

    story.append(PageBreak())
    return story


# ===========================================================================
# Section 6 - Power Distribution
# ===========================================================================
_POWER_CELL = ParagraphStyle('PowerCell', fontName='Helvetica', fontSize=8, leading=10,
                             textColor=INK)
_POWER_NUM = ParagraphStyle('PowerNum', parent=_POWER_CELL, alignment=TA_CENTER)
_POWER_BOLD = ParagraphStyle('PowerBold', parent=_POWER_NUM, fontName='Helvetica-Bold')
_POWER_NOTE = ParagraphStyle('PowerNote', fontName='Helvetica-Oblique', fontSize=7,
                             leading=9, textColor=MUTED)


def _power_table(plan, assignments, legs, brands):
    """(table, row count) for one plan: Paragraph cells, so text wraps inside
    its column, and each amp's notes on a grey line spanning the table just
    under its row, sharing its background. The model only in the Amplifier
    column; one brand goes in the header (several are listed under the table)."""
    from planner.utils import power_plan_generator as generator

    def cell(text, style=_POWER_CELL):
        return Paragraph(escape(str(text)), style)

    data, style, stripe = [], [], 0
    for a in assignments:
        phase, notes = a.phase_assignment or '', []
        if a.generated:
            status = generator.leg_status(a, legs)
            phase += {generator.AUTO: ' (auto)', generator.SET: ' (set)',
                      generator.NOT_ON_SERVICE: ' (auto*)'}[status]
            if status == generator.NOT_ON_SERVICE:
                notes.append(f"set to {a.amp_leg} on the amp, not on this service; balanced")
            notes += generator.row_loads(a)[1]
        first = len(data) + 1  # table row of this amp (row 0 is the header)
        data.append([
            cell(phase),
            cell(a.position or ''),
            cell(a.amplifier.model if a.amplifier else ''),
            cell(a.quantity or 1, _POWER_NUM),
            cell(a.get_effective_programme_display().split(' (')[0]),
            cell(f"{a.calculated_current_per_unit:.1f}A" if a.calculated_current_per_unit else '',
                 _POWER_NUM),
            cell(f"{a.calculated_total_current:.1f}A" if a.calculated_total_current else '',
                 _POWER_BOLD),
        ])
        if notes:
            data.append(['', cell('; '.join(notes), _POWER_NOTE)] + [''] * 5)
            style += [('SPAN', (1, first + 1), (-1, first + 1)),
                      ('NOSPLIT', (0, first), (-1, first + 1)),  # never a page between
                      ('TOPPADDING', (0, first + 1), (-1, first + 1), 0),
                      ('BOTTOMPADDING', (0, first), (-1, first), 1)]
        last = len(data)
        if stripe % 2:
            style.append(('BACKGROUND', (0, first), (-1, last), ROW_ALT))
        style.append(('LINEBELOW', (0, last), (-1, last), 0.25, HAIRLINE))
        stripe += 1
    if not data:
        return None, 0
    if plan.other_electronics_watts:
        per_leg = generator.allowance(plan)[1]
        data.append([
            cell('each leg'),
            cell(f"{generator.ALLOWANCE_LABEL}: {plan.other_electronics_watts} W"),
            '', '', '',
            cell(f"{per_leg:.1f}A", _POWER_NUM), cell(f"{per_leg:.1f}A/leg", _POWER_BOLD),
        ])
        row = len(data)
        style += [('SPAN', (1, row), (4, row))]
        if stripe % 2:
            style.append(('BACKGROUND', (0, row), (-1, row), ROW_ALT))
    amplifier = f"Amplifier ({brands[0]})" if len(brands) == 1 else 'Amplifier'
    headers = ['Phase', 'Position', amplifier, 'Qty', 'Programme',
               'Current/Unit*', 'Total Current*']
    widths = [w * inch for w in (1.0, 2.8, 1.5, 0.5, 1.3, 1.3, 1.3)]
    return _data_table(headers, data, widths, zebra=False, extra_style=style), len(data)


def _section_power(project, styles, PowerDistributionPlan):
    story = [_section_banner("7", "Power Distribution", styles), Spacer(1, 0.12 * inch)]
    plans = PowerDistributionPlan.objects.filter(project=project)

    if not plans.exists():
        story.append(Paragraph("No power distribution plans configured.", styles['empty']))
        story.append(PageBreak())
        return story

    from planner.utils.amp_models import amps_without_power_profile
    excluded = amps_without_power_profile(project)
    for plan in plans:
        story += _power_plan(plan, styles, excluded)

    story.append(PageBreak())
    return story


def _power_plan(plan, styles, excluded, heading=True):
    """One plan as section 7 shows it: the table, row notes, per-leg Expected
    load / Size for, the footnote. Also the body of the standalone power plan
    PDF, which passes heading=False: its own header already gives the venue
    and service, so the "Venue:" heading and service line are left out."""
    from planner.utils.power_estimate import ESTIMATE_LABEL
    from planner.views import calculate_phase_distribution
    from planner.utils import power_plan_generator as generator
    excluded_count, excluded_models = excluded
    story = []
    assignments = list(plan.amplifier_assignments.select_related('amplifier', 'source_amp')
                       .order_by('phase_assignment', 'position'))
    legs = plan.legs
    warning = generator.three_phase_warning(plan, assignments)
    # Above the table, kept with it: the heading, the service line and any
    # 3-phase warning.
    intro = []
    if heading:
        intro += [
            Paragraph(f"Venue: {escape(plan.venue_name)}", styles['sub']),
            Paragraph(
                f"Service: {escape(plan.get_service_type_display())}"
                + (f" · generated from the amp module {plan.generated_at:%Y-%m-%d}"
                   if plan.is_generated else ''), styles['meta']),
        ]
    if warning:
        intro.append(Paragraph(f"<b>Warning: {escape(warning)}.</b>", styles['meta']))
    brands = sorted({a.amplifier.manufacturer for a in assignments if a.amplifier})
    table, n_rows = _power_table(plan, assignments, legs, brands)
    phase_loads = calculate_phase_distribution(plan)
    if table:
        if len(brands) > 1:
            models = {}
            for a in assignments:
                if a.amplifier:
                    models.setdefault(a.amplifier.manufacturer, set()).add(a.amplifier.model)
            legend = [Paragraph("Amplifiers: " + "; ".join(
                f"{escape(', '.join(sorted(models[b])))} — {escape(b)}" for b in brands),
                styles['meta'])]
        else:
            legend = []
        story += _table_block(intro + [table], n_rows, n_headings=len(intro))
        leg_items = phase_loads['phases'].items()
        story += legend + [
            Paragraph("<b>Expected load:</b> " + " · ".join(
                f"{name} {leg['expected_current']:.1f}A" for name, leg in leg_items),
                styles['meta']),
            Paragraph("<b>Size for:</b> " + " · ".join(
                f"{name} {leg['total_current']:.1f}A" for name, leg in leg_items),
                styles['meta']),
            Paragraph(escape(generator.leg_figures_note(plan)), styles['meta']),
            Paragraph(
                f"* {ESTIMATE_LABEL}: published watts / ({plan.get_phase_to_neutral_voltage()} V "
                f"phase-to-neutral × power factor {plan.power_factor}, assumed), including "
                f"{int((plan.transient_headroom - 1) * 100)}% transient headroom."
                + (" Headroom is not applied to the other-electronics allowance."
                   if plan.other_electronics_watts else ''), styles['meta']),
        ]
    else:
        story.append(_keep(intro + [Paragraph("No amplifiers.", styles['empty'])]))
    for profile in sorted({a.amplifier for a in assignments if a.amplifier.is_provisional},
                          key=str):
        story.append(Paragraph(f"{escape(str(profile))}: {escape(profile.figures_status)}.",
                               styles['meta']))
    if excluded_count:
        story.append(Paragraph(
            f"<b>{excluded_count} amp{'s' if excluded_count != 1 else ''} excluded from "
            f"totals:</b> {escape(', '.join(excluded_models))} (no power profile).",
            styles['meta']))
    story.append(Spacer(1, 0.2 * inch))
    return story


# ===========================================================================
# Standalone power plan PDF
# ===========================================================================
def export_power_plan_pdf(plan):
    """One power plan on its own: project, venue, date and service, then the
    plan exactly as the system report's power section renders it
    (_power_plan). Saved as "<Project> - Power Plan.pdf"."""
    from django.utils.http import content_disposition_header
    from planner.utils.amp_models import amps_without_power_profile
    project = plan.project
    styles = _styles()
    title = ParagraphStyle('PlanTitle', fontSize=20, textColor=NAVY, fontName='Helvetica-Bold',
                           leading=24, spaceAfter=2)
    # The show day's date; a plan with none says when it was printed.
    if plan.show_day_id and plan.show_day.date:
        date_label, date = 'Date', f"{plan.show_day.date:%B %d, %Y}"
    else:
        date_label, date = 'Printed', f"{datetime.now():%B %d, %Y}"
    story = [
        Paragraph(f"{escape(project.name)} &nbsp;·&nbsp; Power Plan", title),
        HRFlowable(width='100%', thickness=2, color=BLUE, spaceBefore=4, spaceAfter=6),
        Paragraph(f"<b>Venue:</b> {escape(plan.venue_name or project.name)}"
                  f" &nbsp;&nbsp; <b>{date_label}:</b> {date}"
                  f" &nbsp;&nbsp; <b>Service:</b> {escape(plan.get_service_type_display())}"
                  + (f" &nbsp;&nbsp; Generated from the amp module {plan.generated_at:%Y-%m-%d}"
                     if plan.is_generated else ''), styles['meta']),
        Spacer(1, 0.12 * inch),
    ]
    story += _power_plan(plan, styles, amps_without_power_profile(project), heading=False)

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=LANDSCAPE_PAGE,
        rightMargin=MARGIN, leftMargin=MARGIN,
        topMargin=MARGIN, bottomMargin=0.6 * inch,
        title=f"{project.name} - Power Plan",
    )
    # A canvas class per build: the footer carries this project's name on
    # every page (there is no cover page here).
    canvas = type('PowerPlanCanvas', (NumberedCanvas,),
                  {'_report_project_name': project.name, '_footer_from_page': 1})
    doc.build(story, canvasmaker=canvas)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = content_disposition_header(
        True, f"{project.name} - Power Plan.pdf")
    return response


# ===========================================================================
# Section 7 - Soundvision Predictions
# ===========================================================================
def _section_soundvision(project, styles, SoundvisionPrediction):
    story = [_section_banner("8", "Soundvision Predictions", styles), Spacer(1, 0.12 * inch)]
    predictions = SoundvisionPrediction.objects.filter(project=project)

    if not predictions.exists():
        story.append(Paragraph("No Soundvision predictions configured.", styles['empty']))
        return story

    array_header_style = ParagraphStyle(
        'ArrayHeader', fontSize=10.5, textColor=colors.white, backColor=NAVY,
        fontName='Helvetica-Bold', leftIndent=8, rightIndent=8,
        spaceBefore=8, spaceAfter=4, leading=18, borderPadding=(3, 4, 3, 4))
    array_info = ParagraphStyle(
        'ArrayInfo', fontSize=8, textColor=INK, leftIndent=12, leading=11)

    for prediction in predictions:
        title_parts = []
        if prediction.show_day:
            title_parts.append(str(prediction.show_day))
        title_parts.append(prediction.file_name)
        story.append(Paragraph("Prediction: " + " - ".join(title_parts), styles['sub']))

        info_parts = []
        if prediction.version:
            info_parts.append(f"Version {prediction.version}")
        if prediction.date_generated:
            info_parts.append(f"Generated {prediction.date_generated.strftime('%b %d, %Y')}")
        if info_parts:
            story.append(Paragraph("  •  ".join(info_parts), styles['meta']))

        arrays = prediction.speaker_arrays.all().order_by('source_name')
        if arrays.exists():
            total_arrays = arrays.count()
            total_cabinets = sum(a.cabinets.count() for a in arrays)
            summary = Table(
                [['TOTAL ARRAYS', 'TOTAL CABINETS'], [str(total_arrays), str(total_cabinets)]],
                colWidths=[2.2 * inch, 2.2 * inch])
            summary.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), NAVY),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, -1), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 8.5),
                ('FONTSIZE', (0, 1), (-1, 1), 13),
                ('TEXTCOLOR', (0, 1), (-1, 1), NAVY),
                ('GRID', (0, 0), (-1, -1), 0.5, HAIRLINE),
                ('TOPPADDING', (0, 0), (-1, -1), 6),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ]))
            story.append(summary)
            story.append(Spacer(1, 0.12 * inch))

            for array in arrays:
                blocks = [Paragraph(array.source_name or 'Array', array_header_style)]
                for label, val in _array_facts(array):
                    blocks.append(Paragraph(f"<b>{label}:</b> {val}", array_info))

                cabinets = array.cabinets.all().order_by('position_number')
                if cabinets.exists():
                    cab_rows = [['#', 'Model', 'Angle', 'Panflex']]
                    for idx, cab in enumerate(cabinets, 1):
                        angle = f"{cab.angle_to_next}°" if cab.angle_to_next is not None else ''
                        panflex = cab.get_panflex_setting_display() if (
                            hasattr(cab, 'get_panflex_setting_display') and cab.panflex_setting) else ''
                        cab_rows.append([str(idx), cab.speaker_model or '', angle, panflex])
                    cab_table = Table(cab_rows,
                                      colWidths=[0.5 * inch, 1.8 * inch, 0.9 * inch, 1.3 * inch])
                    cab_table.setStyle(TableStyle([
                        ('BACKGROUND', (0, 0), (-1, 0), BLUE),
                        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                        ('FONTSIZE', (0, 0), (-1, -1), 8),
                        ('TEXTCOLOR', (0, 1), (-1, -1), INK),
                        ('GRID', (0, 0), (-1, -1), 0.5, HAIRLINE),
                        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, ROW_ALT]),
                        ('TOPPADDING', (0, 0), (-1, -1), 3),
                        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                    ]))
                    blocks.append(Spacer(1, 0.04 * inch))
                    blocks.append(cab_table)

                story.append(_keep(blocks))
                story.append(Spacer(1, 0.12 * inch))

        story.append(Spacer(1, 0.2 * inch))

    return story


def _array_facts(array):
    """Yield (label, value) pairs for an array's attributes, skipping blanks."""
    facts = []
    if array.array_base_name:
        facts.append(("Base Name", array.array_base_name))
    if array.group_context:
        facts.append(("Group", array.group_context))
    if array.configuration:
        facts.append(("Configuration",
                      array.get_configuration_display()
                      if hasattr(array, 'get_configuration_display') else array.configuration))
    if array.bumper_type and array.bumper_type != 'NONE':
        facts.append(("Bumper",
                      array.get_bumper_type_display()
                      if hasattr(array, 'get_bumper_type_display') else array.bumper_type))
    if array.mbar_hole:
        facts.append(("MBAR Hole", array.mbar_hole))
    pos = []
    if array.position_x is not None:
        pos.append(f"X: {array.position_x}")
    if array.position_y is not None:
        pos.append(f"Y: {array.position_y}")
    if array.position_z is not None:
        pos.append(f"Z: {array.position_z}")
    if pos:
        facts.append(("Position", ", ".join(pos)))
    if getattr(array, 'bottom_elevation', None) is not None:
        feet = int(array.bottom_elevation)
        inches = int((float(array.bottom_elevation) - feet) * 12)
        facts.append(("Bottom Trim Height", f"{feet}' {inches}\""))
    return facts


# ===========================================================================
# Fallback: no project selected
# ===========================================================================
def _empty_project_pdf():
    """Return a PDF with a 'No project selected' message."""
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="No_Project_Selected.pdf"'

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter)

    style = ParagraphStyle('Error', fontSize=16, textColor=INK, alignment=TA_CENTER)
    sub = ParagraphStyle('ErrorSub', fontSize=11, textColor=MUTED, alignment=TA_CENTER)
    story = [
        Spacer(1, 2 * inch),
        Paragraph("No project selected", style),
        Spacer(1, 0.2 * inch),
        Paragraph("Please select a project from the dropdown menu.", sub),
    ]
    doc.build(story)

    pdf = buffer.getvalue()
    buffer.close()
    response.write(pdf)
    return response
