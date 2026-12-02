"""Generate one instrumental WAV with a local ACE-Step 1.5 Turbo checkpoint."""

import argparse
import hashlib
import json
import os
import resource
import secrets
import tempfile
import time
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path


def read_reference(path: Path):
    import numpy as np
    import soundfile as sf
    import torch

    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
        source.seek(0)
        with sf.SoundFile(source) as audio:
            rate, channels, frames = audio.samplerate, audio.channels, len(audio)
            if rate != 48000 or channels not in (1, 2) or not frames:
                raise ValueError("Provide nonempty 48 kHz mono or stereo reference audio.")
            # Diffusers uses three ten-second excerpts for long timbre references.
            if frames > 30 * rate:
                excerpts = []
                for start in (0, frames // 3, frames - 10 * rate):
                    audio.seek(start)
                    excerpts.append(audio.read(10 * rate, dtype="float32", always_2d=True))
                samples = np.concatenate(excerpts)
            else:
                samples = audio.read(dtype="float32", always_2d=True)
    if not np.isfinite(samples).all() or not np.any(samples):
        raise ValueError("Reference audio must contain a finite, non-silent signal.")
    tensor = torch.from_numpy(samples.T.copy()).expand(2, -1)
    return tensor, {"name": path.name, "sha256": digest, "frames": frames, "sample_rate": rate}


def main() -> None:
    started = time.perf_counter()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="Description of the instrumental music")
    parser.add_argument("--seconds", type=int, default=90, metavar="60..120")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--reference-audio", type=Path, help="48 kHz timbre reference recording")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if not args.prompt.strip() or not 60 <= args.seconds <= 120:
        parser.error("Provide a prompt and a duration between 60 and 120 seconds.")
    if args.seed is not None and not 0 <= args.seed < 2**63:
        parser.error("The seed must be between 0 and 2**63 - 1.")
    if not (args.model_dir / "model_index.json").is_file():
        parser.error("The converted ACE-Step checkpoint is missing.")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    wav_file = args.output_dir / "music.wav"
    info_file = args.output_dir / "generation.json"
    if wav_file.exists() or info_file.exists():
        parser.error("Choose an output directory without a previous generation.")

    import numpy as np
    import soundfile as sf
    import torch
    from diffusers import AceStepPipeline

    reference_audio = reference_info = None
    if args.reference_audio is not None:
        try:
            reference_audio, reference_info = read_reference(args.reference_audio)
        except (OSError, RuntimeError, ValueError) as exc:
            parser.error(f"Cannot read the reference audio: {exc}")
    if not torch.cuda.is_available():
        parser.error("This prototype requires a CUDA GPU.")
    seed = args.seed if args.seed is not None else secrets.randbits(63)
    torch.cuda.reset_peak_memory_stats()
    load_started = time.perf_counter()
    pipe = AceStepPipeline.from_pretrained(
        str(args.model_dir), torch_dtype=torch.bfloat16, local_files_only=True
    )
    if not pipe.is_turbo:
        parser.error("The checkpoint must be an ACE-Step Turbo model.")
    pipe.enable_model_cpu_offload()
    pipe.vae.enable_tiling()
    pipe.set_progress_bar_config(disable=True)
    torch.cuda.synchronize()
    inference_start = time.time()
    load_seconds = time.perf_counter() - load_started
    print("Synthesizing instrumental music", flush=True)
    with torch.inference_mode():
        if reference_audio is not None:
            # The reference VAE samples with the global RNG, independently of the diffusion RNG.
            torch.manual_seed(seed)
        result = pipe(
            prompt=args.prompt,
            lyrics="[Instrumental]",
            vocal_language="unknown",
            audio_duration=float(args.seconds),
            num_inference_steps=8,
            guidance_scale=1.0,
            shift=3.0,
            reference_audio=reference_audio,
            generator=torch.Generator(device="cuda").manual_seed(seed),
            output_type="np",
        )
    torch.cuda.synchronize()
    inference_end = time.time()
    samples = result.audios[0].T
    rate = pipe.sample_rate
    duration = len(samples) / rate
    if samples.ndim != 2 or samples.shape[1] != 2 or rate != 48000:
        raise ValueError("Expected stereo audio at 48 kHz.")
    if not 60 <= duration <= 120 or abs(duration - args.seconds) > 0.5:
        raise ValueError(f"Unexpected output duration of {duration:.3f} seconds.")
    if not np.isfinite(samples).all() or not np.any(samples):
        raise ValueError("The output contains invalid samples or is silent.")

    with tempfile.TemporaryDirectory(dir=args.output_dir) as tmp:
        staged = Path(tmp)
        sf.write(staged / "music.wav", samples, rate, subtype="PCM_16")
        with (staged / "music.wav").open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        usage = resource.getrusage(resource.RUSAGE_SELF)
        info = {
            "created_utc": datetime.now(UTC).isoformat(),
            "model": "acestep-v15-turbo",
            "prompt": args.prompt,
            "lyrics": "[Instrumental]",
            "vocal_language": "unknown",
            "seed": seed,
            "requested_seconds": args.seconds,
            "duration_seconds": duration,
            "sample_rate": rate,
            "channels": samples.shape[1],
            "pcm_format": "PCM_16",
            "sha256": digest,
            "num_inference_steps": 8,
            "guidance_scale": 1.0,
            "shift": 3.0,
            "precision": "bfloat16",
            "model_cpu_offload": True,
            "vae_tiling": True,
            "gpu": torch.cuda.get_device_name(0),
            "libraries": {
                name: version(name)
                for name in ("torch", "diffusers", "transformers", "accelerate", "soundfile")
            },
            "model_load_seconds": load_seconds,
            "inference_start_unix": inference_start,
            "inference_end_unix": inference_end,
            "inference_seconds": inference_end - inference_start,
            "elapsed_seconds": time.perf_counter() - started,
            "process_cpu_seconds": usage.ru_utime + usage.ru_stime,
            "process_peak_rss_kib": usage.ru_maxrss,
            "torch_peak_allocated_bytes": torch.cuda.max_memory_allocated(),
            "torch_peak_reserved_bytes": torch.cuda.max_memory_reserved(),
        }
        if reference_info is not None:
            info["reference_audio"] = reference_info
        (staged / "generation.json").write_text(
            json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.link(staged / "music.wav", wav_file)
        try:
            os.link(staged / "generation.json", info_file)
        except OSError:
            wav_file.unlink()
            raise
    print(f"Saved {duration:.3f}s stereo WAV. Seed {seed}.", flush=True)


if __name__ == "__main__":
    main()
