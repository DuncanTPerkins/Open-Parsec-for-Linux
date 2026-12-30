"""Negotiate portal frames as DMA-BUF or packed SDR NV12."""
from dataclasses import dataclass
from fractions import Fraction
from math import sqrt
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import time

PLUGINS = ('pipewiresrc', 'videorate', 'videoconvert', 'videoscale', 'capsfilter', 'appsink')
FORMAT = 'video/x-raw,format=NV12,pixel-aspect-ratio=1/1,colorimetry=bt709'
# OPV2 retains the packed NV12 path for all workers. The header carries
# native rational FPS or 0/1 when PipeWire supplies neither rate nor maximum.
HEADER = struct.Struct('<4sB3xIIII')
MAX_PIXELS = 7680 * 4320
DMA_LAYOUT = struct.Struct('<4sQII')  # DRM fourcc, modifier, offset, pitch


def dma_formats():
    """Ask the Vulkan driver which single-plane formats it can import."""
    import gi
    try:
        gi.require_version('GstAllocators', '1.0')
        gi.require_version('GstVideo', '1.0')
        from gi.repository import GstAllocators, GstVideo
        if not (GstAllocators.dmabuf_memory_get_fd and GstVideo.video_dma_drm_fourcc_from_string):
            return ()
        probe = Path(__file__).resolve().parent.parent.parent / 'bin/open-parsec-probe'
        result = subprocess.run([probe, 'portal-formats'], timeout=4, check=True, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=dict(os.environ, MANGOHUD='0'))
        formats = json.loads(result.stdout)
        if isinstance(formats, list):
            return tuple(f for f in formats if re.fullmatch(r'[AX][BR]24(:0x[0-9a-f]{16})?', f))
    except (AttributeError, ImportError, OSError, subprocess.SubprocessError, ValueError, TypeError):
        pass
    return ()


class UnsupportedBuffer(ValueError):
    """Renegotiate this same portal node in system memory."""


@dataclass
class DmaFrame:
    # Keep the parent GstBuffer leased from PipeWire until the next request.
    # Duplicating the fd alone would let the producer overwrite this picture.
    sample: object
    fd: int
    layout: bytes


def send_fd(peer, data, fd):
    count = peer.sendmsg([data], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, struct.pack('i', fd))])
    if count != len(data):
        raise OSError('Incomplete frame descriptor.')


def dma_frame(sample, formats):
    from gi.repository import GstAllocators, GstVideo
    caps = sample.get_caps()
    structure = caps.get_structure(0)
    buffer = sample.get_buffer()
    if (structure.get_string('drm-format') not in formats or buffer.n_memory() != 1
            or structure.get_string('colorimetry') not in (None, 'sRGB', 'bt709')):
        raise UnsupportedBuffer('Unsupported DMA-BUF layout or color space.')
    fourcc, modifier = GstVideo.video_dma_drm_fourcc_from_string(structure.get_string('drm-format'))
    meta = GstVideo.buffer_get_video_meta(buffer)
    memory = buffer.peek_memory(0)
    if (not meta or meta.n_planes != 1 or not GstAllocators.is_dmabuf_memory(memory)
            or (meta.width, meta.height) != (structure.get_int('width')[1], structure.get_int('height')[1])):
        raise UnsupportedBuffer('Missing DMA-BUF plane metadata.')
    fd = GstAllocators.dmabuf_memory_get_fd(memory)
    pitch = meta.stride[0]
    offset = memory.get_sizes().offset + meta.offset[0]
    if fd < 0 or not 0 <= offset <= 0xffffffff or not 4 * meta.width <= pitch <= 1 << 20:
        raise UnsupportedBuffer('Invalid DMA-BUF plane.')
    return DmaFrame(sample, fd, DMA_LAYOUT.pack(fourcc.to_bytes(4, 'little'), modifier, offset, pitch))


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
    """One capture pipeline per negotiated mode on a selected portal node."""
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
        self.formats = ()
        self.scaled = False
        self.expected = self.error = self.last = None
        self.source_rate = self.fps = Fraction(0)
        self.width = self.height = 0
        self.pad = self.source.get_static_pad('src')
        self.probe = self.pad.add_probe(gst.PadProbeType.EVENT_DOWNSTREAM, self._caps)

    def configure(self, fd, node, properties, formats=()):
        if formats and not self.software:
            # The conversion elements pass identical DMA_DRM caps through.
            # Keep NV12 as a separate system-memory alternative.
            self.formats = formats
            drm = 'video/x-raw(memory:DMABuf),format=DMA_DRM,drm-format=(string){' + ','.join(formats) + '}'
            self.target.set_property('caps', self.gst.Caps.from_string(drm + ';' + FORMAT))
            self.source.set_property('always-copy', False)
            # One buffer may be leased to the worker while appsink holds
            # another. Leave the producer a free slot for the next frame.
            self.source.set_property('min-buffers', 3)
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
                source = event.parse_caps()
                caps = source.get_structure(0)
                size = caps.get_int('width')[1], caps.get_int('height')[1]
                dimensions = geometry(*size, self.software)
                self.scaled = dimensions != size
                dma = source.get_features(0).contains('memory:DMABuf')
                if dma and (dimensions != size or caps.get_string('drm-format') not in self.formats):
                    self.error = UnsupportedBuffer('The monitor needs scaling or a different format.')
                    return self.gst.PadProbeReturn.DROP
                if self.expected and dimensions != self.expected:
                    raise ValueError('Display size changed. Start a new share.')
                if not self.expected:
                    self.expected = dimensions
                    self.source_rate = rate(caps)
                    w, h = dimensions
                    if not dma:
                        self.target.set_property('caps', self.gst.Caps.from_string(f'{FORMAT},width={w},height={h}'))
            except (TypeError, ValueError, RuntimeError) as error:
                self.error = ValueError(str(error))
                return self.gst.PadProbeReturn.DROP
        return self.gst.PadProbeReturn.OK

    def start(self, valid):
        if self.pipeline.set_state(self.gst.State.PLAYING) == self.gst.StateChangeReturn.FAILURE:
            if self.formats and valid():
                raise UnsupportedBuffer('PipeWire could not negotiate DMA-BUF.')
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
            raise self.error
        messages = self.gst.MessageType
        message = self.pipeline.get_bus().pop_filtered(messages.ERROR | messages.EOS)
        if message:
            if self.formats and self.last is None and message.type == messages.ERROR:
                raise UnsupportedBuffer('PipeWire could not negotiate DMA-BUF.')
            raise ValueError('The desktop ended the PipeWire stream.')

    def pull(self, force=False, timeout=0):
        from gi.repository import GstVideo
        sample = self.sink.try_pull_sample(timeout)
        self.check()
        if not sample:
            return self.last if force else None
        caps = sample.get_caps()
        structure = caps.get_structure(0)
        if (structure.get_int('width')[1], structure.get_int('height')[1]) != self.expected:
            raise ValueError('Unexpected negotiated video size.')
        dma = caps.get_features(0).contains('memory:DMABuf')
        if self.last is not None and dma != isinstance(self.last, DmaFrame):
            raise UnsupportedBuffer('PipeWire changed the negotiated memory type.')
        if self.last is None:
            self.width, self.height = self.expected
            self.fps = rate(caps.get_structure(0)) or self.source_rate
            if self.limit and self.fps > self.limit:
                self.fps = Fraction(self.limit)
        if dma:
            self.last = dma_frame(sample, self.formats)
            return self.last
        image = GstVideo.VideoInfo.new_from_caps(caps)
        if image.finfo.name != 'NV12':
            raise ValueError('Unexpected negotiated video format.')
        buffer = sample.get_buffer()
        layout = GstVideo.buffer_get_video_meta(buffer) or image
        self.last = packed(buffer, layout, self.width, self.height)
        return self.last

    def close(self):
        self.last = None
        self.pipeline.set_state(self.gst.State.NULL)
        self.pad.remove_probe(self.probe)
