/**
 * The ffmpeg output arguments per codec (RECORD_VIDEO_CODEC) and accelerator (VIDEO_HWACCEL). A pair that
 * cannot encode is refused at start.
 */

const ENCODERS: Record<string, Record<string, string[] | null>> = {
  h264: {
    none:  ['-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency', '-crf', '28', '-pix_fmt', 'yuv420p'],
    nvenc: ['-c:v', 'h264_nvenc', '-preset', 'p2', '-cq', '28', '-pix_fmt', 'yuv420p'],
    vaapi: ['-vf', 'format=nv12,hwupload', '-c:v', 'h264_vaapi', '-qp', '28'],
  },
  hevc: {
    // hvc1 tag is REQUIRED for Apple/Safari HLS playback (hev1 won't play natively).
    none:  ['-c:v', 'libx265', '-preset', 'ultrafast', '-crf', '28', '-pix_fmt', 'yuv420p', '-tag:v', 'hvc1'],
    nvenc: ['-c:v', 'hevc_nvenc', '-preset', 'p2', '-cq', '28', '-pix_fmt', 'yuv420p', '-tag:v', 'hvc1'],
    vaapi: ['-vf', 'format=nv12,hwupload', '-c:v', 'hevc_vaapi', '-qp', '28', '-tag:v', 'hvc1'],
  },
  vp9: {
    none:  ['-c:v', 'libvpx-vp9', '-b:v', '0', '-crf', '32', '-deadline', 'realtime', '-cpu-used', '8', '-pix_fmt', 'yuv420p'],
    nvenc: null, // NVENC has no VP9 encoder
    vaapi: ['-vf', 'format=nv12,hwupload', '-c:v', 'vp9_vaapi', '-qp', '32'],
  },
  av1: {
    none:  ['-c:v', 'libsvtav1', '-preset', '10', '-crf', '32', '-pix_fmt', 'yuv420p'],
    nvenc: ['-c:v', 'av1_nvenc', '-preset', 'p2', '-cq', '32', '-pix_fmt', 'yuv420p'], // RTX 40-series+
    vaapi: ['-vf', 'format=nv12,hwupload', '-c:v', 'av1_vaapi', '-qp', '32'],           // Intel Arc+
  },
};

/** The arguments for a codec and an accelerator. Throws on a pair that does not exist. */
export function videoEncoderArgs(codec: string, hwaccel: string): string[] {
  const byHw = ENCODERS[codec];
  if (!byHw) throw new Error(`RECORD_VIDEO_CODEC="${codec}" not supported (h264|hevc|vp9|av1)`);
  const args = byHw[hwaccel];
  if (args === null) throw new Error(`VIDEO_HWACCEL="${hwaccel}" cannot encode ${codec}`);
  if (!args) throw new Error(`VIDEO_HWACCEL="${hwaccel}" unknown (none|nvenc|vaapi)`);
  return args;
}

