#!/usr/bin/env python3
r"""
AudioBookCreator - converts text files to audiobook WAV audio
using the VoxCPM2 TTS model running through llama.cpp's `llama-tts` tool.

The model (GGUF) is resolved from the Hugging Face hub cache using the
framework's own variables, in order: %HUGGINGFACE_HUB_CACHE%, %HF_HOME%\hub,
%USERPROFILE%\.cache\huggingface\hub (the snapshot hash is auto-detected).

Usage examples:
  python src\\tts_converter.py book.txt                        (CPU, deterministic voice)
  python src\\tts_converter.py book.txt --gpu                  (NVIDIA GPU, recommended)
  python src\\tts_converter.py book.txt -o output\\book.wav    (uses samples\\my_voice.wav if present)
  python src\\tts_converter.py book.txt --speaker other.wav   (explicit voice reference)
  python src\\tts_converter.py book.txt --random-seed         (different voice each run)
  python src\\tts_converter.py book.txt --limit 1500           (quick test: first 1500 chars)

Notes:
  * Synthesis is deterministic by default: a fixed --seed (1234) plus explicit
    --top-k/--top-p make every run produce (near-)identical audio. Pass
    --random-seed if you want varied voices between runs.
  * A voice reference in samples\\my_voice.wav is used automatically when no
    --speaker is given; this greatly improves voice consistency across chunks.
  * Text is split into chunks of --chunk-size chars (default 3000, which fits
    the model's 8192-token maximum sequence length with a wide margin:
    ~1400 text tokens + ~500 audio frames at 6.25 frames/s).
  * Interrupted runs resume automatically: finished chunks are kept in
    <output>_parts\\ and skipped on the next run (--no-resume to re-do all).
  * Paragraphs without any letters (e.g. "==========" separators) are skipped.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time
import wave

# Console output may be cp1251 (especially when redirected to a log file),
# but chunk text can contain any Unicode character - make printing robust.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ---------------------------------------------------------------------------
# Defaults (can be overridden by CLI flags or environment variables)
# ---------------------------------------------------------------------------
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_TTS_EXE = os.path.join(ROOT, "bin", "llama-tts.exe")          # static CPU build
CUDA_TTS_EXE   = os.path.join(ROOT, "bin", "cuda", "llama-tts.exe")   # dynamic-backend build + ggml-cuda
REPO_DIR_NAME = "models--ggml-org--VoxCPM2-GGUF"


def _hf_hub_cache() -> str:
    r"""Locate the Hugging Face hub cache using the framework's own variables.

    Check order (huggingface_hub standard resolution first):
      1. %HUGGINGFACE_HUB_CACHE%               (explicit hub-cache override)
      2. %HF_HOME%\hub                         (standard HF_HOME root)
      3. %USERPROFILE%\.cache\huggingface\hub  (default on Windows)
      4. last resort: any C:\Users\*\.cache\huggingface\hub that has the model
    """
    env = os.environ
    candidates = []
    if env.get("HUGGINGFACE_HUB_CACHE"):
        candidates.append(env["HUGGINGFACE_HUB_CACHE"])
    if env.get("HF_HOME"):
        candidates.append(os.path.join(env["HF_HOME"], "hub"))
    home = env.get("USERPROFILE") or os.path.expanduser("~")
    candidates.append(os.path.join(home, ".cache", "huggingface", "hub"))

    def has_model(c):
        return os.path.isdir(os.path.join(c, REPO_DIR_NAME, "snapshots"))

    for c in candidates:
        if has_model(c):
            return c
    # last resort: scan user profile dirs (no hardcoded username)
    drive = env.get("SystemDrive", "C:")
    users = os.path.join(drive + os.sep, "Users")
    if os.path.isdir(users):
        for name in sorted(os.listdir(users)):
            c = os.path.join(users, name, ".cache", "huggingface", "hub")
            if has_model(c):
                return c
    return candidates[-1]


def _find_snapshot() -> str:
    """Return the VoxCPM2 snapshot folder inside the hub cache.

    The snapshot hash changes when the repo is re-downloaded, so instead of
    hardcoding it we look for the directory that actually contains the GGUF.
    """
    snap_root = os.path.join(_hf_hub_cache(), REPO_DIR_NAME, "snapshots")
    if os.path.isdir(snap_root):
        for name in sorted(os.listdir(snap_root)):
            d = os.path.join(snap_root, name)
            if os.path.isfile(os.path.join(d, "VoxCPM2-Q8_0.gguf")):
                return d
    return snap_root  # does not exist / incomplete -> clear error at startup


DEFAULT_SNAPSHOT = _find_snapshot()
DEFAULT_MODEL = os.path.join(DEFAULT_SNAPSHOT, "VoxCPM2-Q8_0.gguf")
DEFAULT_MMPROJ = os.path.join(DEFAULT_SNAPSHOT, "mmproj-VoxCPM2-BF16.gguf")

# VoxCPM2 limits (from the model card): max sequence length 8192 tokens,
# audio tokens are produced at 6.25 frames/s. -c 8192 / -n 6000 respect them.
DEFAULT_CTX = 8192
DEFAULT_N_LIMIT = 6000   # max generated frames per chunk (~16 min of audio)

# Deterministic sampling defaults (reproducible voice across runs/chunks).
# llama.cpp's own default seed is 0xFFFFFFFF (random); we pin it instead.
DEFAULT_SEED  = 1234
DEFAULT_TOP_K = 40       # llama.cpp common default
DEFAULT_TOP_P = 0.95     # llama.cpp common default


def fmt_duration(seconds: float) -> str:
    """Format seconds as '1h 02m 03s' (or '2m 03s' / '3.4s' for short spans)."""
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m {s:02d}s"
    if m:
        return f"{m}m {s:02d}s"
    return f"{seconds}s"


def read_text(path: str) -> str:
    """Read a text file, trying UTF-8 (with/without BOM) then Windows-1251."""
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def split_chunks(text: str, max_len: int) -> list:
    """Split text into chunks of at most max_len chars, preferring sentence ends.

    Paragraph breaks always end a chunk (they become pauses in the audio).
    Paragraphs that contain no letters at all (separator lines like
    "====================") are dropped.
    """
    paragraphs = [re.sub(r"[ \t]+", " ", p).strip() for p in re.split(r"\n\s*\n|\r\n\s*\r\n", text)]
    paragraphs = [p for p in paragraphs if re.search(r"[A-Za-zА-Яа-яЁё]", p)]
    chunks = []
    for para in paragraphs:
        cur = ""
        for sent in re.split(r"(?<=[.!?\u2026\u00bb\u201d])\s+", para):
            sent = sent.strip()
            if not sent:
                continue
            if cur and len(cur) + len(sent) + 1 > max_len:
                chunks.append(cur)
                cur = sent
            else:
                cur = f"{cur} {sent}".strip() if cur else sent
            while len(cur) > max_len:  # very long sentence: hard split
                cut = cur.rfind(" ", 0, max_len)
                cut = cut if cut > max_len // 2 else max_len
                chunks.append(cur[:cut].strip())
                cur = cur[cut:].strip()
        if cur:
            chunks.append(cur)
    return chunks


def synth_chunk(exe, model, mmproj, text, out_wav, speaker=None, lang="ru",
                max_frames=0, threads=0, ngl=0, ctx=DEFAULT_CTX, extra=None,
                seed=DEFAULT_SEED, top_k=DEFAULT_TOP_K, top_p=DEFAULT_TOP_P):
    """Run llama-tts once. Returns (returncode, stdout+stderr).

    Sampling is deterministic by default: a fixed --seed plus explicit
    --top-k/--top-p make every run produce (near-)identical audio.
    Pass seed=None for a random seed each run (varied voices).
    """
    cmd = [exe, "-m", model, "--mmproj", mmproj,
           "-p", text, "-o", out_wav, "--tts-lang", lang,
           "-c", str(ctx), "-n", str(max_frames if max_frames > 0 else DEFAULT_N_LIMIT)]
    if ngl > 0:
        cmd += ["-ngl", str(ngl)]
    if speaker:
        cmd += ["--tts-speaker-file", speaker]
    if threads > 0:
        cmd += ["-t", str(threads)]
    if seed is not None:
        cmd += ["--seed", str(seed)]
    if top_k is not None:
        cmd += ["--top-k", str(top_k)]
    if top_p is not None:
        cmd += ["--top-p", str(top_p)]
    if extra:
        cmd += extra
    r = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def find_ffmpeg():
    """Locate ffmpeg: PATH, project tools\ffmpeg.exe, then the imageio-ffmpeg wheel."""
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


def stretch_wav(path: str, speed: float):
    """Time-stretch a WAV in place, preserving pitch (ffmpeg atempo).

    speed < 1 -> slower speech, speed > 1 -> faster speech.
    """
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        sys.exit("ERROR: ffmpeg not found - install it with:  python -m pip install imageio-ffmpeg")
    # atempo handles 0.5..2.0 per stage; chain stages for larger factors
    filters, s = [], speed
    while s < 0.5:
        filters.append("atempo=0.5"); s /= 0.5
    while s > 2.0:
        filters.append("atempo=2.0"); s /= 2.0
    filters.append(f"atempo={s:.6f}")
    tmp = path + ".tmp.wav"
    r = subprocess.run([ffmpeg, "-y", "-i", path, "-filter:a", ",".join(filters),
                        "-c:a", "pcm_s16le", tmp], capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 100:
        sys.exit(f"ERROR: ffmpeg stretch failed:\n{(r.stderr or '')[-1500:]}")
    os.replace(tmp, path)


def wav_params(path):
    with wave.open(path, "rb") as w:
        return w.getparams()


def main():
    ap = argparse.ArgumentParser(description="Convert text file to audiobook WAV (VoxCPM2 / llama-tts)")
    ap.add_argument("input", help="input .txt file (UTF-8 or Windows-1251)")
    ap.add_argument("-o", "--output", default=None, help="output .wav (default: output\\<input>.wav)")
    ap.add_argument("--speaker", default=None,
                    help="reference voice clip (.wav) for voice cloning "
                         "(default: samples\\my_voice.wav if it exists)")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED,
                    help=f"RNG seed for reproducible synthesis (default {DEFAULT_SEED}; "
                         f"pass a different int for a different take, --random-seed for a random one)")
    ap.add_argument("--random-seed", action="store_true",
                    help="use a random seed each run (voices will differ between runs)")
    ap.add_argument("--top-k", type=int, default=DEFAULT_TOP_K,
                    help=f"top-k sampling (default {DEFAULT_TOP_K})")
    ap.add_argument("--top-p", type=float, default=DEFAULT_TOP_P,
                    help=f"top-p / nucleus sampling (default {DEFAULT_TOP_P})")
    ap.add_argument("--lang", default="ru", help="language hint for the model (default: ru)")
    ap.add_argument("--limit", type=int, default=0, help="convert only the first N characters (test mode)")
    ap.add_argument("--chunk-size", type=int, default=3000,
                    help="max characters per synthesis call (default 3000; the model's max "
                         "sequence length is 8192 tokens, so up to ~5000 chars is safe)")
    ap.add_argument("--pause-ms", type=int, default=350, help="silence inserted between chunks, ms (default 350)")
    ap.add_argument("--speed", type=float, default=1.0,
                    help="speech tempo: 0.9 = 10%% slower, 1.1 = 10%% faster (default 1.0, pitch-preserving)")
    ap.add_argument("--max-frames", type=int, default=0, help=f"safety cap of generated frames per chunk (0 = {DEFAULT_N_LIMIT})")
    ap.add_argument("--ctx", type=int, default=DEFAULT_CTX, help=f"context size for llama-tts (default {DEFAULT_CTX})")
    ap.add_argument("--gpu", action="store_true", help="run on the NVIDIA GPU (bin\\cuda\\llama-tts.exe with -ngl 99)")
    ap.add_argument("-t", "--threads", type=int, default=0, help="CPU threads for llama-tts (0 = all)")
    ap.add_argument("--exe", default=None, help="path to llama-tts.exe (default: CPU or GPU build, see --gpu)")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="path to VoxCPM2-Q8_0.gguf")
    ap.add_argument("--mmproj", default=DEFAULT_MMPROJ, help="path to mmproj-VoxCPM2-BF16.gguf")
    ap.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True,
                    help="resume an interrupted run from <output>_parts (default: on; --no-resume to redo)")
    ap.add_argument("--keep-parts", action="store_true",
                    help="keep the per-chunk WAV files in <output>_parts after success "
                         "(default: deleted; useful for combining parts with tools\\wav_to_mp3.py)")
    args = ap.parse_args()

    exe = args.exe or (CUDA_TTS_EXE if args.gpu else DEFAULT_TTS_EXE)
    ngl = 99 if args.gpu else 0

    # --- voice reference: explicit --speaker, else samples\my_voice.wav ---
    if args.speaker is None:
        auto_speaker = os.path.join(ROOT, "samples", "my_voice.wav")
        if os.path.isfile(auto_speaker):
            args.speaker = auto_speaker
            print(f"Speaker ref: {args.speaker} (auto-detected in samples\\)")
    if args.speaker and not os.path.isfile(args.speaker):
        sys.exit(f"ERROR: speaker reference file not found: {args.speaker}")

    # --- deterministic sampling ---
    if args.random_seed:
        seed = None  # synth_chunk interprets None as "let the engine pick randomly"
    else:
        seed = args.seed

    for p, name in ((exe, "llama-tts.exe"), (args.model, "model GGUF"), (args.mmproj, "mmproj GGUF")):
        if not os.path.exists(p):
            sys.exit(f"ERROR: {name} not found: {p}")

    text = read_text(args.input)
    if args.limit > 0:
        text = text[:args.limit]
    chunks = split_chunks(text, args.chunk_size)
    if not chunks:
        sys.exit("ERROR: input text is empty")

    out = args.output or os.path.join(ROOT, "output",
                                      os.path.splitext(os.path.basename(args.input))[0] + ".wav")
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)

    # persistent per-chunk parts so interrupted runs can resume
    parts_dir = os.path.splitext(out)[0] + "_parts"
    if not args.resume and os.path.isdir(parts_dir):
        shutil.rmtree(parts_dir)
    os.makedirs(parts_dir, exist_ok=True)

    print(f"Input      : {args.input} ({len(text)} chars)")
    print(f"Chunks     : {len(chunks)} (max {args.chunk_size} chars)")
    print(f"Engine     : {exe}")
    print(f"Device     : {'NVIDIA GPU (-ngl 99)' if args.gpu else 'CPU'}")
    print(f"Language   : {args.lang}")
    print(f"Speaker ref: {args.speaker or '(none - default voice quality)'}")
    print(f"Sampling   : seed={'random' if seed is None else seed}, "
          f"top-k={args.top_k}, top-p={args.top_p}")
    print(f"Output     : {out}")
    print("-" * 70)

    t0 = time.time()
    synth_s = 0.0     # time actually spent generating audio (excludes cached chunks)
    cached_s = 0.0    # wall time of the run minus synthesis (I/O, concat, stretch)
    params = None
    n_frames_silence = None
    parts = []
    for i, ch in enumerate(chunks, 1):
        part = os.path.join(parts_dir, f"part_{i:05d}.wav")
        cached = os.path.exists(part) and os.path.getsize(part) > 100
        tc0 = time.time()
        if not cached:
            rc, log = synth_chunk(exe, args.model, args.mmproj, ch, part,
                                  speaker=args.speaker, lang=args.lang,
                                  max_frames=args.max_frames, threads=args.threads,
                                  ngl=ngl, ctx=args.ctx,
                                  seed=seed, top_k=args.top_k, top_p=args.top_p)
            dt = time.time() - tc0
            synth_s += dt
            if rc != 0 or not os.path.exists(part) or os.path.getsize(part) < 100:
                print(log[-3000:])
                sys.exit(f"ERROR: llama-tts failed on chunk {i}/{len(chunks)}:\n{ch[:120]}...\n"
                         f"(finished chunks are kept in {parts_dir} - rerun the same command to resume)")
        else:
            dt = 0.0
        try:
            p = wav_params(part)
        except Exception:
            os.remove(part)  # corrupt cached part -> re-synthesize
            rc, log = synth_chunk(exe, args.model, args.mmproj, ch, part,
                                  speaker=args.speaker, lang=args.lang,
                                  max_frames=args.max_frames, threads=args.threads,
                                  ngl=ngl, ctx=args.ctx,
                                  seed=seed, top_k=args.top_k, top_p=args.top_p)
            dt = time.time() - tc0
            synth_s += dt
            if rc != 0 or not os.path.exists(part) or os.path.getsize(part) < 100:
                print(log[-3000:])
                sys.exit(f"ERROR: llama-tts failed on chunk {i}/{len(chunks)}:\n{ch[:120]}...")
            p = wav_params(part)
        if params is None:
            params = p
            n_frames_silence = int(params.framerate * args.pause_ms / 1000)
            print(f"WAV format : {params.framerate} Hz, {params.nchannels} ch, {params.sampwidth} bytes")
        elif p[:2] != params[:2]:
            sys.exit(f"ERROR: chunk {i} produced a different WAV format ({p} vs {params})")
        with wave.open(part, "rb") as w:
            audio_s = w.getnframes() / w.getframerate()
        parts.append((part, audio_s))
        flag = " [cached]" if cached else ""
        warn = ""
        if audio_s < len(ch) / 100.0:
            warn = f"  WARNING: suspiciously short audio - possible truncation, try a smaller --chunk-size"
        rate = f"{audio_s / dt:5.2f}x" if dt > 0.1 else "  -  "
        print(f"[{i:>4}/{len(chunks)}] {audio_s:6.1f}s audio in {dt:6.1f}s ({rate} realtime){flag}{warn} | {ch[:48]}...")

    # ---- concatenate with pauses between chunks ----
    print("-" * 70)
    print("Writing final WAV ...")
    total_audio = 0.0
    with wave.open(out, "wb") as dst:
        dst.setparams(params)
        silence = b"\x00" * (params.sampwidth * params.nchannels * n_frames_silence)
        for j, (part, audio_s) in enumerate(parts):
            with wave.open(part, "rb") as w:
                dst.writeframes(w.readframes(w.getnframes()))
            if j < len(parts) - 1:
                dst.writeframes(silence)
            total_audio += audio_s

    if abs(args.speed - 1.0) > 1e-3:
        print(f"Stretching audio to {args.speed}x speed (pitch preserved) ...")
        stretch_wav(out, args.speed)

    if not args.keep_parts:
        shutil.rmtree(parts_dir, ignore_errors=True)  # success -> drop cached parts
    else:
        print(f"  parts kept   : {parts_dir}")
    total_s = time.time() - t0
    size_mb = os.path.getsize(out) / 1e6
    print(f"DONE: {out}")
    print(f"  audio length : {total_audio / 60:.1f} min ({fmt_duration(total_audio)})")
    print(f"  file size    : {size_mb:.1f} MB")
    print(f"  time spent   : synthesis {fmt_duration(synth_s)}"
          f" | other (I/O, concat, stretch) {fmt_duration(total_s - synth_s)}")
    print(f"  TOTAL TIME   : {fmt_duration(total_s)}"
          f" ({total_audio / total_s:.2f}x realtime)")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        # never swallow the real reason: show the traceback, exit non-zero
        import traceback
        traceback.print_exc()
        sys.exit(2)
    # explicit success: the bat wrapper relies on this exit code
    print("CONVERT_COMPLETE")
    sys.exit(0)
