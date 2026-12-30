"""Synthetic DMA-BUF producer for the ignored hardware portal tests.

No desktop or session bus. The worker communicates via the socket on stdin.
"""
import ctypes as C
import os
from pathlib import Path
import socket
import sys
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'apps/control'))
import portal
import portal_media

Gst = portal_media.plugins()
import gi
gi.require_version('GstAllocators', '1.0')
from gi.repository import GstAllocators, GstVideo

gbm = C.CDLL('libgbm.so.1')
ptr, u32, u64, integer = C.c_void_p, C.c_uint32, C.c_uint64, C.c_int
for name, result, args in (
    ('create_device', ptr, [integer]),
    ('bo_create_with_modifiers', ptr, [ptr, u32, u32, u32, ptr, u32]),
    ('bo_get_fd', integer, [ptr]),
    ('bo_get_stride', u32, [ptr]),
    ('bo_get_modifier', u64, [ptr]),
    ('bo_map', ptr, [ptr, u32, u32, u32, u32, u32, ptr, ptr]),
    ('bo_unmap', None, [ptr, ptr]),
    ('bo_destroy', None, [ptr]),
    ('device_destroy', None, [ptr]),
):
    function = getattr(gbm, 'gbm_' + name)
    function.argtypes, function.restype = args, result


def frame(device, w, h):
    # Explicit linear modifier. The only CPU writes are test pattern creation.
    bo = gbm.gbm_bo_create_with_modifiers(device, w, h, int.from_bytes(b'XR24', 'little'), C.byref(u64(0)), 1)
    assert bo and gbm.gbm_bo_get_modifier(bo) == 0
    try:
        stride, mapping = u32(), ptr()
        address = gbm.gbm_bo_map(bo, 0, 0, w, h, 2, C.byref(stride), C.byref(mapping))
        assert address and address != ptr(-1).value, 'GBM mapping failed'
        for row in range(h):
            C.memset(address + row * stride.value, 192 if row < h // 2 else 32, w * 4)
        gbm.gbm_bo_unmap(bo, mapping)
        fd = gbm.gbm_bo_get_fd(bo)
        pitch = gbm.gbm_bo_get_stride(bo)
        memory = GstAllocators.DmaBufAllocator.alloc(GstAllocators.DmaBufAllocator.new(), fd, os.fstat(fd).st_size)
        buf = Gst.Buffer.new()
        buf.append_memory(memory)
        GstVideo.buffer_add_video_meta_full(buf, GstVideo.VideoFrameFlags.NONE, GstVideo.VideoFormat.BGRX,
                                           w, h, 1, [0]*4, [pitch, 0, 0, 0])
        return buf
    finally:
        gbm.gbm_bo_destroy(bo)


def main(node, w, h, rate):
    fd = os.open(node, os.O_RDWR)
    device = gbm.gbm_create_device(fd)
    assert device, 'GBM device unavailable'
    video = portal_media.Video(Gst, source='appsrc name=source is-live=true format=time')
    try:
        video.formats = ('XR24',)
        raw = 'video/x-raw(memory:DMABuf),format=DMA_DRM,drm-format=XR24'
        video.target.set_property('caps', Gst.Caps.from_string(raw + ';' + portal_media.FORMAT))
        video.source.set_property('caps', Gst.Caps.from_string(f'{raw},width={w},height={h},framerate={rate}/1'))
        picture = frame(device, w, h)
        picture.pts = 0
        assert video.source.emit('push-buffer', picture) == Gst.FlowReturn.OK
        video.start(lambda: True)
        assert isinstance(video.last, portal_media.DmaFrame)
        assert os.fstat(video.last.fd).st_ino == os.fstat(GstAllocators.dmabuf_memory_get_fd(picture.peek_memory(0))).st_ino
        print('ready', flush=True)
        share = portal.Share(True, clipboard=True)
        share.video = video
        share.input, share.clipboard = Mock(), Mock()
        share._valid = lambda: True
        with socket.socket(fileno=0) as worker:
            share._stream(worker)
    finally:
        video.close()
        gbm.gbm_device_destroy(device)
        os.close(fd)


if __name__ == '__main__':
    main(sys.argv[1], *map(int, sys.argv[2:]))
