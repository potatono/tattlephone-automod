#!/usr/bin/env python3

import argparse
import configparser
import csv
import json
import logging
import subprocess
import sys
import tempfile
import re
import urllib.parse
import urllib.request
from pathlib import Path

RATINGS = ["G", "PG", "14", "MA"]
TIERS = ["S", "A", "B", "C", "D", "F"]

ANALYSIS_PROMPT = """You review transcripts of voicemail messages left on a
story phone. Rate the transcript below and reply with JSON only, using
exactly these keys:

"title": a short generated title
"summary": a one sentence summary of the content
"rating": age appropriateness, one of "G", "PG", "14", "MA"
  - G: No curse words or references to sex, violence, drugs, alcohol, or smoking
  - PG: Light curse words (hell, damn, crap) and only vague references to adult themes
  - 14: Stronger curse words and adult themes, but not in detail
  - MA: Everything else, including slurs and explicit or graphic content
  When on the line between two ratings, use the stricter one.
"craft": an object of four booleans judging the storytelling. Judge each
  honestly and independently; a rambling personal anecdote can still score
  well if it is told with skill. Do not penalize adult content.
  - "stakes": there is tension, danger, or suspense that makes the listener
    want to know how it turns out
  - "escalation": events build on each other or repeat with a rhythm
    (e.g. a series of obstacles or callbacks), rather than just one thing
    after another
  - "vivid": the telling uses specific, concrete details and dialogue
    rather than vague generalities
  - "payoff": the ending resolves the tension with a twist, punchline, or
    satisfying conclusion
"tier": story quality, one of "S", "A", "B", "C", "D", "F", derived from
  the craft flags:
  - S: a story with all four craft flags true
  - A: a story with two or three craft flags true
  - B: a story, joke, or anecdote with fewer than two craft flags true
  - C: not a story but interesting nonetheless
  - D: intelligible speech with no real content (babble, test calls, hang-ups)
  - F: nothing intelligible (noise, silence, or an empty transcript)

Transcript:
{transcript}
"""


class TattleAutomod:
    def __init__(self):
        self.init_args()
        self.init_config()
        self.init_logging()

    def init_args(self):
        parser = argparse.ArgumentParser(prog="tattle-automod")
        parser.add_argument('-v', '--verbose', action='store_true')
        parser.add_argument('-x', '--dry-run', action='store_true',
                            help='do not write output files')
        parser.add_argument('-c', '--clean', default='PG', choices=RATINGS,
                            help='clean threshold, inclusive (default PG)')
        parser.add_argument('-g', '--good', default='B', choices=TIERS,
                            help='good threshold, inclusive (default B)')
        parser.add_argument('-T', '--force-transcribe', action='store_true',
                            help='transcribe (and analyze) even if the '
                                 'markdown file already exists')
        parser.add_argument('-A', '--force-analyze', action='store_true',
                            help='analyze the existing transcript even if the '
                                 'markdown file already exists')
        parser.add_argument('path', type=Path,
                            help='directory containing asterisk voicemail files')

        self.args = parser.parse_args()

    def init_config(self):
        self.config = configparser.ConfigParser()
        self.config.read("tattle-automod.conf")

        #self.secrets = configparser.ConfigParser()
        #self.secrets.read("app-secrets.conf")

    def init_logging(self):
        self.log = logging.getLogger(__name__)
        level = self.config.get('DEFAULT', 'log_level', fallback='INFO')

        if self.args.verbose:
            level = 'DEBUG'

        format = self.config.get('DEFAULT', 'log_format',
                                 fallback='[%(asctime)s %(levelname)s] %(message)s')

        logging.basicConfig(level=logging.getLevelName(level), format=format)

    def check_dependencies(self):
        try:
            subprocess.run(['mlx_whisper', '--help'],
                           check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError) as ex:
            self.log.error(f"mlx_whisper is not available: {ex}")
            sys.exit(1)

        model = self.config.get('ollama', 'model',
                                fallback='qwen2.5:14b-instruct-q4_K_M')
        url = self.config.get('ollama', 'url',
                              fallback='http://localhost:11434/api/generate')
        tags_url = urllib.parse.urljoin(url, '/api/tags')

        try:
            with urllib.request.urlopen(tags_url) as res:
                models = [m['name'] for m in json.load(res).get('models', [])]
        except OSError as ex:
            self.log.error(f"ollama is not running at {tags_url}: {ex}")
            sys.exit(1)

        if model not in models:
            self.log.error(f"ollama model {model} is not available "
                           f"(found: {', '.join(models) or 'none'})")
            sys.exit(1)

    def transcribe(self, wav_path):
        model = self.config.get('whisper', 'model',
                                fallback='mlx-community/whisper-large-v3-turbo')

        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                ['mlx_whisper', '--model', model, '--output-format', 'txt',
                 '--output-dir', tmp, str(wav_path)],
                check=True, capture_output=True)

            txt = Path(tmp) / (wav_path.stem + '.txt')
            return txt.read_text().strip()

    def analyze(self, transcript):
        model = self.config.get('ollama', 'model',
                                fallback='qwen2.5:14b-instruct-q4_K_M')
        url = self.config.get('ollama', 'url',
                              fallback='http://localhost:11434/api/generate')

        body = json.dumps({
            'model': model,
            'prompt': ANALYSIS_PROMPT.format(transcript=transcript),
            'format': 'json',
            'stream': False
        }).encode()

        req = urllib.request.Request(url, data=body,
                                     headers={'Content-Type': 'application/json'})

        with urllib.request.urlopen(req) as res:
            result = json.loads(json.load(res)['response'])

        if result.get('rating') not in RATINGS or result.get('tier') not in TIERS:
            raise ValueError(f"bad analysis result: {result}")

        # the craft-to-tier mapping is deterministic, so don't trust the model
        if result['tier'] in ('S', 'A', 'B'):
            craft = result.get('craft', {})
            flags = sum(bool(craft.get(k)) for k in
                        ('stakes', 'escalation', 'vivid', 'payoff'))
            result['tier'] = 'S' if flags == 4 else 'A' if flags >= 2 else 'B'

        return result

    def is_clean(self, rating):
        return RATINGS.index(rating) <= RATINGS.index(self.args.clean)

    def is_good(self, tier):
        return TIERS.index(tier) <= TIERS.index(self.args.good)

    def write_markdown(self, wav_path, result, transcript):
        md_path = wav_path.with_suffix('.md')
        content = (f"# {result['title']}\n\n"
                   f"{result['summary']}\n\n"
                   f"* Rating: {result['rating']}\n"
                   f"* Quality: {result['tier']}\n\n"
                   f"## Transcript\n\n"
                   f"{transcript}\n")

        if self.args.dry_run:
            self.log.debug(f"dry run, skipping write of {md_path}")
        else:
            md_path.write_text(content)

    def read_markdown(self, md_path):
        content = md_path.read_text()

        title = re.search(r'^# (.+)$', content, re.MULTILINE)
        rating = re.search(r'^\* Rating: (.+)$', content, re.MULTILINE)
        tier = re.search(r'^\* Quality: (.+)$', content, re.MULTILINE)
        transcript = re.search(r'^## Transcript\n\n(.*)', content,
                               re.MULTILINE | re.DOTALL)

        if not (title and rating and tier):
            raise ValueError(f"could not parse {md_path.name}")

        return {'title': title.group(1),
                'rating': rating.group(1),
                'tier': tier.group(1),
                'transcript': transcript.group(1).strip() if transcript else ''}

    def write_csv(self, path, rows):
        if self.args.dry_run:
            self.log.debug(f"dry run, skipping write of {path}")
            return

        with open(path, 'w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['filename', 'title', 'rating', 'quality'])
            writer.writerows(rows)

    def process(self, wav_path):
        md_path = wav_path.with_suffix('.md')
        transcript = None

        if md_path.exists() and not self.args.force_transcribe:
            if not self.args.force_analyze:
                self.log.debug(f"Skipping {wav_path.name}, "
                               f"markdown already exists")
                return

            transcript = self.read_markdown(md_path)['transcript']

            if not transcript:
                raise ValueError(f"no transcript in {md_path.name}")

        self.log.info(f"Processing {wav_path.name}...")

        if transcript is None:
            transcript = self.transcribe(wav_path)

        self.log.debug(f"Transcript: {transcript}")

        result = self.analyze(transcript)
        self.log.info(f"{wav_path.stem}: \"{result['title']}\" "
                      f"rating={result['rating']} tier={result['tier']}")

        self.write_markdown(wav_path, result, transcript)

    def rebuild_csvs(self):
        good = []
        good_clean = []

        for md_path in sorted(self.args.path.glob('*.md')):
            try:
                result = self.read_markdown(md_path)
            except Exception as ex:
                self.log.error(f"Failed to read {md_path.name}: {ex}")
                continue

            row = [md_path.stem, result['title'], result['rating'], result['tier']]

            if self.is_good(result['tier']):
                good.append(row)

                if self.is_clean(result['rating']):
                    good_clean.append(row)

        self.write_csv(self.args.path / '0-stories-good.csv', good)
        self.write_csv(self.args.path / '0-stories-good-clean.csv', good_clean)

        return len(good), len(good_clean)

    def start(self):
        self.log.info("TattleAutomod starting...")

        if not self.args.path.is_dir():
            self.log.error(f"{self.args.path} is not a directory")
            sys.exit(1)

        self.check_dependencies()

        for wav_path in sorted(self.args.path.glob('*.wav')):
            try:
                self.process(wav_path)
            except Exception as ex:
                self.log.error(f"Failed to process {wav_path.name}: {ex}")

        good, good_clean = self.rebuild_csvs()

        self.log.info(f"TattleAutomod completed. "
                      f"{good} good, {good_clean} good and clean.")


if __name__ == "__main__":
    app = TattleAutomod()
    app.start()
