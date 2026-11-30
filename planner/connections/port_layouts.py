"""Port-type layouts of known I/O devices (issue #240).

A layout says which of a device's ports are Analog, AES or AVB, by position
(the "In 3" / "Out 17" the device page shows). ``apply`` fills the ports
whose type is not set and never changes one that is. A device has no model
field: the engineer picks the layout on the device page, and ``match`` only
suggests one from the device's name.

Only layouts read from the manufacturer's own specifications are listed. A
card-based rack (RSio64-D, RPio622 / 222) has no fixed layout and is left
out; so is any model or generation whose port list has not been read:

  Rio3224-D     32 analog in, 16 analog out, four AES/EBU output jacks (two
                channels each: outputs 17-24).
                https://europe.yamaha.com/en/business/audio/products/interfaces/r-series-adda/
  Rio3224-D2    32 analog in, 16 analog out, AES/EBU OUT 1-8 (outputs 17-24).
                https://usa.yamaha.com/products/proaudio/interfaces/r_series_adda_2/specs.html
  Rio1608-D     16 analog in, 8 analog out. (as Rio3224-D)
  Rio1608-D2    16 analog in, 8 analog out; the AES/EBU outputs are
                "Rio3224-D2 only". (as Rio3224-D2)
  Ri8-D         8 analog in, no outputs.
  Ro8-D         8 analog out, no inputs.
                https://jp.yamaha.com/files/download/other_assets/5/328735/RioSeries_DataSheet_ja.pdf

Not listed until their specifications are read: Rio3224-D3, Rio1608-D3,
Tio1608-D / -D2.
"""
import re
from dataclasses import dataclass

from planner.models import PORT_TYPE_NAMES, DeviceInput, DeviceOutput

ANALOG, AES = 'analog', 'aes'


@dataclass(frozen=True)
class Layout:
    key: str
    label: str
    inputs: tuple       # ((first, last, type), ...) by position
    outputs: tuple
    suffixes: tuple     # the generation suffixes this layout is verified for

    @staticmethod
    def _count(ranges):
        return max((last for _, last, _ in ranges), default=0)

    @property
    def input_count(self):
        return self._count(self.inputs)

    @property
    def output_count(self):
        return self._count(self.outputs)


LAYOUTS = {layout.key: layout for layout in (
    Layout('rio3224', 'Yamaha Rio3224 (-D, -D2)',
           ((1, 32, ANALOG),), ((1, 16, ANALOG), (17, 24, AES)), ('', 'd', 'd2')),
    Layout('rio1608', 'Yamaha Rio1608 (-D, -D2)',
           ((1, 16, ANALOG),), ((1, 8, ANALOG),), ('', 'd', 'd2')),
    Layout('ri8', 'Yamaha Ri8-D', ((1, 8, ANALOG),), (), ('', 'd')),
    Layout('ro8', 'Yamaha Ro8-D', (), ((1, 8, ANALOG),), ('', 'd')),
)}
CHOICES = [(layout.key, layout.label) for layout in LAYOUTS.values()]

_SEP = r'[\s_-]*'
# "rio3224" also as "Rio 3224" / "RIO-3224": letters, separator, digits.
_MODEL = re.compile(r'(?<![a-z0-9])(?:%s)%s(?P<word>[a-z0-9]*)' % (
    '|'.join('(?P<%s>%s)' % (key, _SEP.join(re.findall(r'[a-z]+|\d+', key))) for key in LAYOUTS),
    _SEP))
_GENERATION = re.compile(r'd\d*$')


def match(name):
    """The layout a device name points at, or None. Suggests, never applies.

    "Rio3224", "RIO 3224 D2", "rio3224-d", "SL Rio3224-D2" -> rio3224. A
    generation suffix ("-D3") must be one the layout is verified for: an
    unverified one matches nothing rather than borrow its sibling's layout.
    Any other word after the model ("Rio3224 SL") is not a suffix."""
    found = _MODEL.search((name or '').casefold())
    if found is None:
        return None
    layout = next(LAYOUTS[key] for key in LAYOUTS if found.group(key))
    word = found.group('word')                  # the word after the model
    if not _GENERATION.match(word):
        word = ''
    return layout if word in layout.suffixes else None


def _span(first, last, noun):
    return f'{noun} {first}' if first == last else f'{noun}s {first}–{last}'


def _fill(layout, device, model, order, ranges, covered, noun):
    """Type one side's untyped ports. Returns (filled, kept, messages)."""
    ports = list(model.objects.filter(device=device, **{f'{order}__isnull': False})
                 .order_by(order, 'pk'))
    wanted = {n: kind for first, last, kind in ranges for n in range(first, last + 1)}
    filled = kept = 0
    for position, port in enumerate(ports, 1):
        kind = wanted.get(position)
        if kind is None:
            continue
        if port.port_type is None:
            port.port_type = kind
            port.save(update_fields=['port_type'])
            filled += 1
        elif port.port_type != kind:
            kept += 1
    messages = []
    have = len(ports)
    if have != covered:
        text = (f'The {layout.label} layout covers {covered} {noun}s; '
                f'this device has {have}')
        if have < covered:
            text += f': {_span(have + 1, covered, noun)} of the layout had no port to set.'
        elif have == covered + 1:
            text += f': {noun} {have} was left as it is.'
        else:
            text += f': {_span(covered + 1, have, noun)} were left as they are.'
        messages.append(text)
    return filled, kept, messages


@dataclass
class Result:
    layout: Layout
    filled: int = 0
    kept: int = 0           # ports already typed otherwise: never overwritten
    messages: tuple = ()    # count mismatches, in words

    @property
    def summary(self):
        text = (f'{self.layout.label}: set the type of {self.filled} '
                f'port{"" if self.filled == 1 else "s"}.')
        if self.kept:
            text += (f' {self.kept} port{"" if self.kept == 1 else "s"} already had a '
                     f'different type and {"was" if self.kept == 1 else "were"} not changed.')
        return text


def apply(device, key):
    """Fill the port types of ``device`` from layout ``key``: only ports
    whose type is not set, by position. Running it again changes nothing.
    A device with more or fewer ports than the layout gets a message saying
    which ports that left out -- none is skipped silently."""
    layout = LAYOUTS[key]
    result = Result(layout)
    messages = []
    for model, order, ranges, covered, noun in (
            (DeviceInput, 'input_number', layout.inputs, layout.input_count, 'input'),
            (DeviceOutput, 'output_number', layout.outputs, layout.output_count, 'output')):
        filled, kept, notes = _fill(layout, device, model, order, ranges, covered, noun)
        result.filled += filled
        result.kept += kept
        messages += notes
    result.messages = tuple(messages)
    return result


def type_name(port_type):
    return PORT_TYPE_NAMES.get(port_type, '')
