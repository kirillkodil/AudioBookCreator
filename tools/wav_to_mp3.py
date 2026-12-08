#!/usr/bin/env python3
r"""Convert an audiobook WAV - or a folder of WAV chunk parts - to MP3.

ffmpeg is located in this order: system PATH, tools\ffmpeg.exe (bundled with
the project), or the imageio-ffmpeg pip package.

Input can be:
  * a single .wav file                       -> encoded to MP3 as-is
  * a folder of .wav parts (e.g. output\book_parts)
    -> the parts are combined in name order, with a short silence between
       chunks (--pause-ms, default 350 ms, same as the converter), and the
       result is encoded to MP3 in a single ffmpeg pass

Examples:
  python tools\wav_to_mp3.py output\mikrobiolog-4.wav
  python tools\wav_to_mp3.py output\book.wav --bitrate 96k
  python tools\wav_to_mp3.py output\book.wav --speed 0.9 --title "Book 4" --author "Author"

  # combine all parts and encode to MP3 (10% slower speech):
  python tools\wav_to_mp3.py output\mikrobiolog-4_parts --speed 0.9 ^
      --title "Микробиолог 4" --author "Ник Перумов, Валерий Гуров"

  # also save the combined (slowed) WAV:
  python tools\wav_to_mp3.py output\book_parts --speed 0.9 --save-wav output\book.wav
"""
import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_ffmpeg():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    local = os.path.join(ROOT, "tools", "ffmpeg.exe")
    if os.path.exists(local):
        return local
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def atempo_chain(speed: float):
    """ffmpeg atempo only accepts 0.5..2.0 per stage -> chain stages."""
    filters, s = [], speed
    while s < 0.5:
        filters.append("atempo=0.5"); s /= 0.5
    while s > 2.0:
        filters.append("atempo=2.0"); s /= 2.0
    filters.append(f"atempo={s:.6f}")
    return ",".join(filters)


def collect_parts(folder: str) -> list:
    """Return WAV part files in a folder, in playback order."""
    parts = sorted(glob.glob(os.path.join(folder, "part_*.wav")))
    if not parts:
        parts = sorted(glob.glob(os.path.join(folder, "*.wav")))
    return [p for p in parts if os.path.getsize(p) > 100]


def concat_list_line(path: str) -> str:
    """Format one line for the ffmpeg concat demuxer (quotes escaped)."""
    return "file '" + os.path.abspath(path).replace("'", r"'\''") + "'"


def fmt_dur(s):
    """Human-readable duration: 1h 03m 12s / 3m 12s / 12s."""
    s = int(round(s))
    h, m, sec = s // 3600, (s % 3600) // 60, s % 60
    if h:
        return f"{h}h {m:02d}m {sec:02d}s"
    if m:
        return f"{m}m {sec:02d}s"
    return f"{sec}s"


def make_silence_wav(path: str, params, pause_ms: int):
    """Write a short silence WAV matching the parts' format."""
    n = int(params.framerate * pause_ms / 1000)
    with wave.open(path, "wb") as w:
        w.setnchannels(params.nchannels)
        w.setsampwidth(params.sampwidth)
        w.setframerate(params.framerate)
        w.writeframes(b"\x00" * (n * params.nchannels * params.sampwidth))


def build_concat_list(parts: list, params, pause_ms: int, tmpdir: str) -> str:
    """Create a concat list file: part, silence, part, silence, ..."""
    lines = []
    if pause_ms > 0:
        sil = os.path.join(tmpdir, "_silence.wav")
        make_silence_wav(sil, params, pause_ms)
    for p in parts:
        lines.append(concat_list_line(p))
        if pause_ms > 0:
            lines.append(concat_list_line(sil))
    list_path = os.path.join(tmpdir, "concat.txt")
    with open(list_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return list_path


def run_ffmpeg(ffmpeg, cmd, what):
    print("Running:", " ".join(f'"{c}"' if " " in c else c for c in cmd))
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"ERROR: ffmpeg {what} failed:\n{(r.stderr or '')[-2000:]}")


def main():
    t0 = time.time()
    ap = argparse.ArgumentParser(
        description="Combine WAV parts and/or convert WAV to MP3 (speech settings)")
    ap.add_argument("input", help="input .wav file OR folder of .wav parts "
                                  "(e.g. output\\mikrobiolog-4_parts)")
    ap.add_argument("-o", "--output", default=None,
                    help="output .mp3 (default: same name as input, or the book "
                         "name without the _parts suffix for a folder)")
    ap.add_argument("--bitrate", default="64k",
                    help="MP3 bitrate; 64k mono is the audiobook standard (default 64k). "
                         "Use e.g. 32k for even smaller files, 128k for music quality.")
    ap.add_argument("--speed", type=float, default=1.0,
                    help="optional tempo applied while encoding (0.9 = 10%% slower, pitch preserved)")
    ap.add_argument("--pause-ms", type=int, default=350,
                    help="silence inserted between parts when combining a folder (default 350 ms; 0 = none)")
    ap.add_argument("--save-wav", default=None, metavar="PATH",
                    help="also write the combined WAV to this path (temp WAV is "
                         "otherwise not kept)")
    ap.add_argument("--title", default=None, help="ID3 title tag")
    ap.add_argument("--author", default=None, help="ID3 artist/author tag")
    args = ap.parse_args()

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        sys.exit("ERROR: ffmpeg not found. Put ffmpeg.exe into tools\\ or run: "
                 "python -m pip install imageio-ffmpeg")

    tmpdir = tempfile.mkdtemp(prefix="wav2mp3_")
    try:
        if os.path.isdir(args.input):
            parts = collect_parts(args.input)
            if not parts:
                sys.exit(f"ERROR: no .wav files found in folder: {args.input}")
            try:
                with wave.open(parts[0], "rb") as w:
                    params = w.getparams()
            except Exception:
                sys.exit(f"ERROR: cannot read WAV header of first part: {parts[0]}")
            # check all parts share the same format
            for p in parts[1:]:
                with wave.open(p, "rb") as w:
                    if w.getparams()[:2] != params[:2]:
                        sys.exit(f"ERROR: part has different WAV format than the first: {p}")
            list_path = build_concat_list(parts, params, args.pause_ms, tmpdir)
            print(f"Combining {len(parts)} parts "
                  f"({params.framerate} Hz, {params.nchannels} ch, pause {args.pause_ms} ms)")
            src_args = ["-f", "concat", "-safe", "0", "-i", list_path]

            if args.save_wav:
                os.makedirs(os.path.dirname(os.path.abspath(args.save_wav)) or ".", exist_ok=True)
                cmd = [ffmpeg, "-y"] + src_args
                if abs(args.speed - 1.0) > 1e-3:
                    cmd += ["-filter:a", atempo_chain(args.speed)]
                cmd += ["-c:a", "pcm_s16le", args.save_wav]
                run_ffmpeg(ffmpeg, cmd, "WAV combine")
                wav_src = args.save_wav
                print(f"Combined WAV : {args.save_wav} "
                      f"({os.path.getsize(args.save_wav)/1e6:.1f} MB)")
            else:
                wav_src = None
        else:
            if not os.path.exists(args.input):
                sys.exit(f"ERROR: input not found: {args.input}")
            wav_src = args.input
            src_args = ["-i", args.input]

        # default output name
        if args.output:
            out = args.output
        elif wav_src:
            out = os.path.splitext(wav_src)[0] + ".mp3"
        else:
            base = os.path.basename(os.path.normpath(args.input))
            if base.lower().endswith("_parts"):
                base = base[:-len("_parts")]
            out = os.path.join(os.path.dirname(os.path.abspath(args.input)), base + ".mp3")

        # duration (best effort)
        dur = None
        try:
            if wav_src:
                with wave.open(wav_src, "rb") as w:
                    dur = w.getnframes() / w.getframerate()
            else:
                dur = 0.0
                for pth in parts:
                    with wave.open(pth, "rb") as w:
                        dur += w.getnframes() / w.getframerate()
                if args.pause_ms > 0:
                    dur += (len(parts) - 1) * args.pause_ms / 1000.0
        except Exception:
            dur = None

        cmd = [ffmpeg, "-y"] + src_args
        if abs(args.speed - 1.0) > 1e-3:
            cmd += ["-filter:a", atempo_chain(args.speed)]
        cmd += ["-codec:a", "libmp3lame", "-b:a", args.bitrate, "-ac", "1"]
        if args.title:
            cmd += ["-metadata", f"title={args.title}"]
        if args.author:
            cmd += ["-metadata", f"artist={args.author}"]
        cmd += [out]
        run_ffmpeg(ffmpeg, cmd, "MP3 encode")

        if not os.path.exists(out):
            sys.exit("ERROR: output file was not created")
        size_mb = os.path.getsize(out) / 1e6
        print(f"DONE: {out}")
        print(f"  size: {size_mb:.1f} MB @ {args.bitrate}" +
              (f"  (source audio {dur/3600:.2f} h)" if dur else ""))
        if abs(args.speed - 1.0) > 1e-3:
            print(f"  tempo: {args.speed}x applied (pitch preserved)")
        print(f"  encode time : {fmt_dur(time.time() - t0)}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    main()
