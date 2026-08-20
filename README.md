# Automod for Tattlephone

This tool uses a local speech-to-text model to review tattlephone voicemail files.
Files are reviewed for age appropriateness and story quality.

```
tattle-automod [-v] [-x] [-c rating] [-g tier] path

path        path to a directory containing asterisk voicemail files

-v          verbose mode
-x          dry run: do not write output files
-c rating   clean threshold, inclusive (default PG)
-g tier     good threshold, inclusive (default B)
```

The tool reads wav/txt file pairs created by asterisk voicemail.  It uses a
speech-to-text model to transcribe the audio, then a language model to analyze
the transcript for appropriateness and quality.  The results are written to a
markdown file with the same base name (eg: MSG0001.md).  In addition two csv
files are created: "0-stories-good-clean.csv" (at or above both thresholds)
and "0-stories-good.csv" (at or above the good threshold).

## Output files

Each markdown file has two parts:

1. A header with:
   - A generated title
   - A one sentence summary of the content
   - The audience rating (G/PG/14/MA)
   - The quality rating (S–F)
2. The transcript of the message, as is.

Each csv file has one row per message with these columns:

- filename (eg: MSG0001)
- title
- audience rating
- quality rating

## Models

All models run locally; no network access is needed after they are copied to
the machine.

- Speech-to-text: Whisper large-v3-turbo via mlx-whisper (or whisper.cpp).
  About 1.5 GB quantized and fast on Apple silicon.
- Analysis: Qwen2.5-14B-Instruct, 4-bit quant (~9 GB) via Ollama or LM Studio.
  On a 16 GB machine use Llama-3.1-8B-Instruct 4-bit (~5 GB) instead.

Run `./install-models.sh` to install the tools and download both models
(requires Homebrew and network access; run before airgapping).

## Age appropriateness

Age appropriateness will follow approximate TV/movie guidelines:

- G: No curse words or references to sex, violence, drugs, alcohol, or smoking
- PG: Light curse words (hell, damn, crap) and only vague references to adult themes
- 14: Stronger curse words and adult themes, but not in detail
- MA: Everything else, including slurs and explicit or graphic content

When a message is on the line between two ratings, use the stricter one.

## Quality

Story quality is graded using tiers:

- S: Excellent story with good pacing and a clever or surprising ending
- A: Good story but may ramble or be uninspired
- B: OK story, or just a joke, anecdote, or other message
- C: Not a story but interesting nonetheless
- D: Intelligible speech with no real content (babble, test calls, hang-ups)
- F: Nothing intelligible (noise, silence, or an empty transcript)

Grade quality on its own; don't lower the tier for adult content.








