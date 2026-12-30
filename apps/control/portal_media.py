"""Resolve an attended monitor's physical pixel geometry from GStreamer caps."""
from fractions import Fraction
from math import sqrt
import struct
import time

PLUGINS = ('pipewiresrc', 'videorate', 'videoconvert', 'videoscale', 'capsfilter', 'appsink')
FORMAT = 'video/x-raw,format=NV12,pixel-aspect-ratio=1/1,colorimetry=bt709'
# v2 is always tightly packed, limited-range BT.709 NV12. The socket carries
# native rational FPS or 0/1 when PipeWire supplies neither rate nor maximum.
HEADER = struct.Struct('<4sB3xIIII')
MAX_PIXELS = 7680 * 4320


def plugins():
    import gi
    for name in ('Gst', 'GstApp', 'GstVideo'):
        gi.require_version(name, '1.0')
    from gi.repository import Gst, GstApp, GstVideo
    Gst.init(None)
    if not GstApp.AppSink or not GstVideo.VideoInfo or not all(Gst.ElementFactory.find(name) for name in PLUGINS):
        raise ValueError('Install the GStreamer PipeWire and base plugins.')
    return Gst


def geometry(width, height, software=False):
    """Scale both dimensions together, then align to complete NV12 chroma pairs."""
    if min(width, height) < 64 or max(width, height) > 32768:
        raise ValueError('Invalid portal monitor size.')
    scale = min(1, 8192 / max(width, height), sqrt(MAX_PIXELS / (width * height)))
    if software:
        scale = min(scale, 3840 / max(width, height), 2160 / min(width, height))
    target = (int(width * scale) & ~1, int(height * scale) & ~1)
    if min(target) < 64:
        raise ValueError('The selected monitor is too narrow for the encoder.')
    return target


def rate(structure):
    for name in ('framerate', 'max-framerate'):
        success, numerator, denominator = structure.get_fraction(name)
        if success and 0 < numerator <= 1_000_000_000 and 0 < denominator <= 1_000_000:
            return Fraction(numerator, denominator)
    return Fraction(0)


def packed(buffer, layout, width, height):
    """GStreamer may align each row or the beginning of the chroma plane."""
    size = width * height * 3 // 2
    strides = layout.stride[:2]
    offsets = layout.offset[:2]
    length = buffer.get_size()
    if list(strides) == [width, width] and list(offsets) == [0, width * height] and length >= size:
        return buffer.extract_dup(0, size)
    if length < size or length > size * 4:
        raise ValueError('Invalid PipeWire frame size.')
    pixels = memoryview(buffer.extract_dup(0, length))
    result = bytearray(size)
    dest = 0
    for offset, stride, rows in zip(offsets, strides, (height, height // 2)):
        if stride < width or offset < 0 or offset + (rows - 1) * stride + width > length:
            raise ValueError('Invalid PipeWire plane layout.')
        for row in range(offset, offset + rows * stride, stride):
            result[dest:dest + width] = pixels[row:row + width]
            dest += width
    if dest != size:
        raise ValueError('Missing PipeWire plane.')
    return result


class Video:
    """One immutable stream format per guest. Resize ends the grant."""
    def __init__(self, gst, fps=0, encoder='auto', source='pipewiresrc name=source'):
        self.gst = gst
        self.software = encoder == 'software'
        self.limit = min(fps or 60, 60) if self.software else fps
        speed = f' ! videorate drop-only=true max-rate={self.limit}' if self.limit else ''
        self.pipeline = gst.parse_launch(
            source + speed + ' ! videoconvert ! videoscale add-borders=false'
            ' ! capsfilter name=target caps=' + FORMAT +
            ' ! appsink name=frames max-buffers=1 sync=false drop=true wait-on-eos=false enable-last-sample=false')
        self.source = self.pipeline.get_by_name('source')
        self.sink = self.pipeline.get_by_name('frames')
        self.target = self.pipeline.get_by_name('target')
        self.expected = self.error = self.last = None
        self.source_rate = self.fps = Fraction(0)
        self.width = self.height = 0
        self.pad = self.source.get_static_pad('src')
        self.probe = self.pad.add_probe(gst.PadProbeType.EVENT_DOWNSTREAM, self._caps)

    def configure(self, fd, node, properties):
        # A multi-monitor remote can see unselected portal nodes. Never let
        # the session manager substitute one if the chosen output goes away.
        props = self.gst.Structure.new_empty('props')
        props.set_value('node.dont-fallback', True)
        props.set_value('node.dont-reconnect', True)
        self.source.set_property('stream-properties', props)
        self.source.set_property('fd', fd)
        if properties.get('pipewire-serial') and self.source.find_property('target-object'):
            self.source.set_property('target-object', str(properties['pipewire-serial']))
        else:
            self.source.set_property('path', str(node))

    def _caps(self, _pad, info):
        event = info.get_event()
        if event.type == self.gst.EventType.CAPS:
            try:
                # Portal "size" is in compositor coordinates. HiDPI and
                # rotation make that unsuitable for the encoder.
                caps = event.parse_caps().get_structure(0)
                dimensions = geometry(caps.get_int('width')[1], caps.get_int('height')[1], self.software)
                if self.expected and dimensions != self.expected:
                    raise ValueError('Display size changed. Start a new share.')
                if not self.expected:
                    self.expected = dimensions
                    self.source_rate = rate(caps)
                    w, h = dimensions
                    self.target.set_property('caps', self.gst.Caps.from_string(f'{FORMAT},width={w},height={h}'))
            except (TypeError, ValueError, RuntimeError) as error:
                self.error = str(error)
                return self.gst.PadProbeReturn.DROP
        return self.gst.PadProbeReturn.OK

    def start(self, valid):
        if self.pipeline.set_state(self.gst.State.PLAYING) == self.gst.StateChangeReturn.FAILURE:
            raise ValueError('The PipeWire stream could not start.')
        deadline = time.monotonic() + 5
        while valid() and time.monotonic() < deadline:
            if self.pull(timeout=self.gst.SECOND // 10) is not None:
                return
        raise ValueError('PipeWire did not deliver the first frame.')

    def header(self, flags):
        if self.last is None:
            raise ValueError('No negotiated image available.')
        return HEADER.pack(b'OPV2', flags, self.width, self.height, self.fps.numerator, self.fps.denominator)

    def check(self):
        if self.error:
            raise ValueError(self.error)
        messages = self.gst.MessageType
        if self.pipeline.get_bus().pop_filtered(messages.ERROR | messages.EOS):
            raise ValueError('The desktop ended the PipeWire stream.')

    def pull(self, force=False, timeout=0):
        from gi.repository import GstVideo
        sample = self.sink.try_pull_sample(timeout)
        self.check()
        if not sample:
            return self.last if force else None
        caps = sample.get_caps()
        image = GstVideo.VideoInfo.new_from_caps(caps)
        if (image.width, image.height) != self.expected or image.finfo.name != 'NV12':
            raise ValueError('Unexpected negotiated video format.')
        if self.last is None:
            self.width, self.height = self.expected
            self.fps = rate(caps.get_structure(0)) or self.source_rate
            if self.limit and self.fps > self.limit:
                self.fps = Fraction(self.limit)
        buffer = sample.get_buffer()
        layout = GstVideo.buffer_get_video_meta(buffer) or image
        self.last = packed(buffer, layout, self.width, self.height)
        return self.last

    def close(self):
        self.pipeline.set_state(self.gst.State.NULL)
        self.pad.remove_probe(self.probe)
        self.last = None
