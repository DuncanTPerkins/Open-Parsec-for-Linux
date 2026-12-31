# Video encoding in Parallax

## Direct capture

Parallax captures displays through DRM/KMS. Select displays and set the codec, frame rate and bitrate under **Stream → Screens**. Choose **Native** to follow the display refresh rate. Check **Home → Details** during streaming for encoder timing and buffer transport. See [hardware requirements](DISTRIBUTION.md#runtime-and-optional-features).

## Legacy portal implementation

The sections below document the previous capture backend and its regression tests. Current packages use direct capture exclusively. See [migration instructions](PORTAL.md).

Choose **Native** to follow the selected monitor. Each of the two possible streams has independent FPS, bitrate and codec settings. The companion reads the physical pixel dimensions and frame rate from the PipeWire stream. This matters on a scaled desktop where the monitor's logical dimensions can be much smaller. The host receives the negotiated format before advertising the picture size or mapping pointer coordinates.

A numeric FPS setting limits the requested pace. Native uses the source rate rounded to the nearest whole frame per second. If PipeWire supplies no fixed or maximum rate, Native uses 60 FPS and a numeric setting uses the requested rate. Hardware pacing tops out at 240 FPS. Capture, memory copies, encoding, network conditions and the receiving device all affect delivered FPS. An idle desktop can send fewer frames.

| Encoder choice | Portal behavior |
| --- | --- |
| Auto | Tries NVENC when the NVIDIA device is present, then VA-API render nodes. If hardware cannot serve HEVC, the host retries H.264. CPU H.264 is the final fallback. |
| NVENC | Uses the NVIDIA encoder for H.264 or HEVC. Requires a compatible GPU and access to its driver libraries and devices. |
| VA-API | Uses a render node offering encode support for the codec. On hybrid systems a global `LIBVA_DRIVER_NAME=nvidia` override can hide the other GPU's encoder. |
| Software | Uses OpenH264 at up to 60 FPS and 3840 × 2160 or the rotated equivalent. CPU performance can limit the result well below that pace. |

Choosing an encoder explicitly keeps that choice. A client that only accepts H.264 can still use a hardware encoder. The selected monitor is converted to limited-range BT.709 SDR NV12 with 8-bit 4:2:0 chroma. Portal sharing currently carries neither HDR metadata nor 10-bit or 4:4:4 samples.

The companion preserves the source size where possible, aligns to even pixel pairs and scales larger sources down proportionally. It never enlarges a smaller picture to meet a preset. The transport accepts at least 64 pixels per side, at most 8192 per side and at most 7680 × 4320 pixels in total. Actual codec, GPU and client limits can be lower. For a monitor wider than 3840 pixels on a machine that needs CPU encoding, choose **Software** before starting the share. An automatic fallback cannot change the dimensions already announced to the guest.

### Client resolution requests

On KDE Plasma, the owner can request a supported monitor size when keyboard and mouse access is enabled and the portal stream matches one physical output. The request specifies width and height in the screen's displayed orientation. The host prefers the original refresh rate in Hz, then the highest supported rate at that size. The stream FPS limit is independent of this choice. View-only sessions and GNOME portal sharing keep the current display mode.

The host checks the connector, monitor UUID and expected current mode before applying a change. It attempts to restore the original mode on disconnect, cancellation or desktop revocation. If that fails, sharing ends and the status retains the monitor name and original size and refresh. Check **Display Settings** before sharing again. The host avoids automatically writing a second time after a failed restore.

## DMA-BUF

Portal capture tries DMA-BUF on each monitor. PipeWire must supply a single-plane SDR image in XR24, AR24, XB24 or AB24 with a supported DRM modifier. Vulkan samples the buffer and writes NV12 directly into surfaces registered with NVENC or VA-API. This removes full-frame CPU copies and uploads. The GPU still converts RGB to NV12.

During a stream, check **DMA-BUF active** or **DMA-BUF off · System memory** on the dashboard. Run `open-parsec-probe portal-formats` to list the formats that local Vulkan render devices support. A compatible encoder and compositor are also required.

Software encoding, scaling and unsupported imports use packed NV12 from the same selected monitor. No additional desktop permissions are required.

## Local transport

Each selected screen has its own sender and bounded socket writes. A slow secondary receiver can no longer hold up the main sender's write or frame pull. Each appsink keeps the newest pending frame. The current DMA-BUF sample remains leased through conversion. KWin changes are serialized, both senders stop together on disconnect, and restoration waits until both have stopped.

The worker reserves one share with the byte `S` over the per-user Unix socket. The companion replies with a 24-byte little-endian header in Python struct format `<4sB3xIIII`.

| Bytes | Meaning |
| --- | --- |
| 0–3 | `OPV2` identifies the version and pixel format |
| 4 | Input bit 0, audio bit 1, clipboard bit 2, second monitor bit 3 and mode control bit 4. |
| 5–7 | Reserved, all zero |
| 8–15 | Unsigned 32-bit width and height |
| 16–23 | Unsigned 32-bit FPS numerator and denominator. `0/1` means unknown. |

For a monitor with mode control, the worker can send `M` followed by a little-endian 32-bit value with width in the high 16 bits and height in the low 16 bits. The reply contains a new header with the actual dimensions.

When the monitor supports DMA-BUF, the header includes a Unix seqpacket socket via `SCM_RIGHTS`. The worker requests the first picture with `D` and later pictures with `d` on the control socket. The reply on the separate socket contains `D`, a `<4sQII` layout (fourcc, modifier, offset and pitch) and one buffer descriptor. The worker waits for the producer fence before reading the image. It completes the conversion before requesting another picture. The companion holds the GStreamer sample until that request. A repeat uses `=`. A `C` reply requests a switch to packed NV12.

Older workers ignore the optional socket. For packed NV12, the first request and each encoder rebuild use `K` for a complete image. Subsequent requests use `F`. A complete response starts with `F` and carries exactly `width × height` luma bytes followed by half as many interleaved UV bytes. Each row has exactly `width` bytes. A repeat response `=` is valid only after a full image on the current encoder. Audio and clipboard remain gated until a valid image arrives. Invalid headers, short reads, revoked access and disconnects end the grant. The host never opens a physical display or generates replacement pictures in this path.

VA-API requires host-supplied sequence parameters. The portal path selects picture and sample-rate levels using the H.264 macroblock and HEVC coded luma limits. The level tables can be checked against FFmpeg's [H.264](https://github.com/FFmpeg/FFmpeg/blob/master/libavcodec/h264_levels.c) and [HEVC](https://github.com/FFmpeg/FFmpeg/blob/master/libavcodec/h265_profile_level.c) implementations.

## Synthetic checks

Run `python3 -B tests/portal-latency.py` to measure the main sender with and without an 80 ms delay on a second screen. It compares packed 1080p and ultrawide frames with a descriptor-only path using a dummy file descriptor. Each case reports the median and p95 of 20 socket round trips and how often the 120 FPS frame interval was exceeded. The test isolates socket scheduling. It does not measure real GPU execution, frame drops or network latency.

The default tests use socket pairs, generated NV12 pixels and OpenH264. They check bounds, native and capped pacing, revocation, full frames after rebuild, guest metadata and interrupted reads.

```sh
cargo test --locked -p lowlat-capture -p lowlat-encode -p lowlat-host --lib -- frame_tests software::tests portal
```

The optional tests exercise 4K CPU encoding and both hardware backends. Each GPU test checks H.264 and HEVC at 2560 × 1440 with a 120 FPS target and 3840 × 2160 with a 60 FPS target. Set `OPEN_PARSEC_TEST_FFPROBE=1` to independently decode the synthetic frames and check their codec, pixel format, dimensions and count. Run only the tests for hardware available on the machine.

```sh
OPEN_PARSEC_TEST_FFPROBE=1 cargo test --locked -p lowlat-host --lib -- portal_software_4k --ignored
OPEN_PARSEC_TEST_FFPROBE=1 cargo test --locked -p lowlat-host --lib -- portal_nvenc --ignored
env -u LIBVA_DRIVER_NAME OPEN_PARSEC_TEST_FFPROBE=1 cargo test --locked -p lowlat-host --lib -- portal_vaapi_upload --ignored
```

The DMA-BUF check uses a generated two-tone image, GBM, GStreamer and the real encoder. FFmpeg checks the decoded pixels. Set the render node to the GPU that runs the encoder. Use `vaapi` or `nvenc`.

```sh
OPEN_PARSEC_TEST_DMA_NODE=/dev/dri/renderD128 OPEN_PARSEC_TEST_DMA_ENCODER=nvenc \
  OPEN_PARSEC_TEST_FFPROBE=1 cargo test --locked --release -p lowlat-host --lib -- portal_dmabuf_hardware --ignored
```

To verify automatic fallback on a machine with both GPU families, hide the drivers from this test process. It starts in Auto with HEVC and must produce decodable H.264 on the CPU at both 1080p and 4K.

```sh
env CUDA_VISIBLE_DEVICES=-1 LIBVA_DRIVER_NAME=disabled \
  OPEN_PARSEC_TEST_AUTO_FALLBACK=1 OPEN_PARSEC_TEST_FFPROBE=1 \
  cargo test --locked -p lowlat-host --lib -- portal_software --include-ignored --test-threads=1
```

These checks never open a desktop share. They verify encoded pictures and target pacing. Sustained end-to-end performance still requires a real client and a consenting host.
