"""Run one source text through 05-decompose -> lsb.validate -> 50-critic, then the optimisation stages.

    python3 -m lsb.run tests/fixtures/hydrology-source.md --ref "Chapter 4 - Basic Hydrology Framework" --dry-run
    python3 -m lsb.run tests/fixtures/hydrology-source.md --ref "Chapter 4 - Basic Hydrology Framework"

Backends: `--backend claude-code` (default) runs each call through headless Claude
Code (`claude -p`) on your Claude Code login, with no API key needed.
`--backend muse` runs each call through headless Muse Code (`muse exec`) on
your Muse login instead. `--backend gemini` calls Google's Gemini API with a free
key from Google AI Studio (GEMINI_API_KEY), no paid account needed. `--backend
api` calls the Anthropic API directly and needs ANTHROPIC_API_KEY or an `ant
auth login` profile.
Every intermediate JSON is saved under runs/<timestamp>/.

Choices: on a terminal the run pauses to ask (`--ask` forces it), first, which frameworks to exclude, then
the MLS decisions (one module or several; if several, unit maximum, breakdown
focus, max weeks per module) and what each remaining stage may do (cards,
cards per unit, added step), with suggestions drawn from the source and the
cards files. A single MLS spans the lesson: D04 yields its upper bound and
the critic runs in `single` mode.
`--answers FILE` reads those answers from a JSON object instead, so sweeps
answer without stopping; anything missing falls back to defaults. Piped runs and `--yes` ask nothing. The values land in choices.json.
The outset also asks how to handle locale-specific content: generalize
(the default), keep the source's locale, or generalize, then relocalize to the
`--locale` target, reviewing each proposed replacement first. Relocalize runs
may also suggest new locale details to insert, reviewed one by one. They match
like for like by default, or (`locale_method: role`) by the job each item does,
in which case the critic reviews the localized cards again.
It also asks what language the source lesson is in (a non-English source is
translated to English first) and which language the final cards should use
(translated last).

Open questions: a line `[Leave open: your question]` in the source marks a question no
stage may answer or hint at. The critic must rule on each one, and anything but "held"
blocks a pass (see lsb.leave_open).

Routing (prompts/README.md):
  critic PASS    -> done
  critic REVISE  -> re-run 05 with the critic's issues, up to --max-revisions times
  critic REJECT  -> re-run 05 from scratch once; a second REJECT stops the run
The validator's result is final: a critic PASS on a sequence that fails a code
check is recorded and treated as REVISE.

Once the sequence passes, the optimisation stages run in order, each once per unit:
25-evidence-based (skip with --no-eb), 30-connected-learning (--no-cl),
31-participatory-budgeting (--no-pb), then 32-stanford-methods (--no-st,
skipped unless a tech-gated family is opted in).
lsb.optimise checks each edit's limits in code; accepted edits are merged, validated
and reviewed by the critic again. A unit whose edit still has issues after
--max-stage-revisions is reverted, so a stage never fails a passed sequence.
sequence.json is the final sequence; decomposed-sequence.json is the one before them.
A passed run also writes the teacher cards (cards.txt, cards.html; see lsb.render)
and records their G21 check in summary.json.

Exit status: 0 the sequence passed, 1 it did not, 2 usage or API error.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from lsb import ask, leave_open
from lsb import locale as loc
from lsb import optimise as opt
from lsb import render
from lsb import validate as v
from lsb._paths import is_checkout, resource_root

ROOT = resource_root()
PROMPTS = ROOT / "prompts"
RUNS = (ROOT if is_checkout() else Path.cwd()) / "runs"

MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 64000
PLACEHOLDER = re.compile(r"\{\{([A-Z_]+)\}\}")
DEF = re.compile(r"\[\[([A-Z_]+)\]\]")
NONE = "(none)"

INTAKE_TRANSLATE = "04-translate-source.md"
DECOMPOSE = "05-decompose.md"
LEAVE_OPEN = "06-leave-open.md"
CRITIC = "50-critic.md"
LOCALE_LOG = "55-locale-log.md"
RELOCALIZE = "56-relocalize.md"
ROLE_MAP = "56b-role-map.md"
LOCALE_ADD = "57-locale-add.md"
TRANSLATE = "59-translate.md"


@dataclass(frozen=True)
class FrameworkStage:
    """One optimisation stage: a per-unit prompt plus the cards it may apply."""
    key: str  # name in summary.json
    short: str  # file-name prefix, CLI flag
    prompt: str
    cards_path: Path
    cards_placeholder: str
    card_ids: tuple[str, ...]
    cards_text: str | None = None  # a user's subset of the cards file, if chosen
    opt_in: tuple[str, ...] = ()  # method families, one of which must be opted in; empty runs always

    def cards(self) -> str:
        return self.cards_text if self.cards_text is not None else self.cards_path.read_text(encoding="utf-8")


STAGES = {
    "eb": FrameworkStage("evidence_based", "eb", "25-evidence-based.md",
                         ROOT / "frameworks" / "evidence-based-practices.md", "EB_CARDS", opt.EB_CARDS),
    "cl": FrameworkStage("connected_learning", "cl", "30-connected-learning.md",
                         ROOT / "frameworks" / "connected-learning.md", "CL_CARDS", opt.CL_CARDS),
    "pb": FrameworkStage("participatory_budgeting", "pb", "31-participatory-budgeting.md",
                         ROOT / "frameworks" / "participatory-budgeting.md", "PB_CARDS", opt.PB_CARDS),
    "st": FrameworkStage("stanford_methods", "st", "32-stanford-methods.md",
                         ROOT / "frameworks" / "stanford-methods.md", "ST_CARDS", opt.ST_CARDS,
                         opt_in=("roar", "ai")),
}
STAGE_ORDER = ("eb", "cl", "pb", "st")
VERDICTS = ("PASS", "REVISE", "REJECT")


# ---------------------------------------------------------------- model access

class Model(Protocol):
    def complete(self, system: list[dict], user: str) -> tuple[str, dict]:
        """Return (reply text, usage dict)."""


class StageError(RuntimeError):
    """The model's reply couldn't be used (refusal, truncation, no JSON)."""


class ModelUnavailable(RuntimeError):
    """The model can't be called right now (e.g. a usage limit). Retrying won't help."""


USAGE_LIMIT = re.compile(r"hit your ([\w-]+ ){0,3}limit|usage limit|rate limit|out of usage", re.I)


class AnthropicModel:
    def __init__(self, effort: str = "high", model: str = MODEL):
        import anthropic

        self.client = anthropic.Anthropic()  # ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN / ant profile
        self.effort = effort
        self.model = model

    def complete(self, system: list[dict], user: str) -> tuple[str, dict]:
        import anthropic

        try:
            with self.client.beta.messages.stream(
                model=self.model,
                max_tokens=MAX_TOKENS,
                thinking={"type": "adaptive"},
                output_config={"effort": self.effort},
                system=system,
                messages=[{"role": "user", "content": user}],
                betas=[FALLBACK_BETA],
                fallbacks="default",  # server-side re-run on another model if a classifier declines
            ) as stream:
                resp = stream.get_final_message()
        except anthropic.NotFoundError as e:
            raise SystemExit(f"Model not found or not available to these credentials: {e}") from e
        except anthropic.AuthenticationError as e:
            raise SystemExit(f"Authentication failed - set ANTHROPIC_API_KEY or run `ant auth login`: {e}") from e
        except anthropic.BadRequestError as e:
            raise SystemExit(f"Request rejected (400): {e}") from e
        except TypeError as e:
            # The SDK raises TypeError before sending anything when it finds no credentials.
            if "authentication method" in str(e):
                raise SystemExit(
                    "No Anthropic credentials found. Set ANTHROPIC_API_KEY or run `ant auth login`, then re-run."
                ) from e
            raise
        # RateLimitError, other APIStatusError and APIConnectionError propagate:
        # the SDK has already retried them.

        usage = {
            "model": resp.model,
            "stop_reason": resp.stop_reason,
            "input": resp.usage.input_tokens,
            "output": resp.usage.output_tokens,
            "cache_read": getattr(resp.usage, "cache_read_input_tokens", 0) or 0,
            "cache_write": getattr(resp.usage, "cache_creation_input_tokens", 0) or 0,
        }
        if resp.stop_reason == "refusal":
            raise StageError(f"refusal: {getattr(resp, 'stop_details', None)}")
        if resp.stop_reason == "max_tokens":
            raise StageError("reply hit max_tokens before finishing")
        return "".join(b.text for b in resp.content if b.type == "text"), usage


class ClaudeCodeModel:
    """Calls the model through headless Claude Code (`claude -p`), on the user's Claude Code login.

    No API key needed. Tools are disabled and the prompt replaces Claude Code's
    system prompt. It runs in an empty temporary directory so no project
    CLAUDE.md is picked up; the user's global ~/.claude/CLAUDE.md still loads.
    """

    def __init__(self, effort: str = "high", model: str = MODEL, timeout: int = 1200, runner=None):
        import subprocess

        self.effort = effort
        self.model = model
        self.timeout = timeout
        self.runner = runner or subprocess.run

    def complete(self, system: list[dict], user: str) -> tuple[str, dict]:
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory(prefix="lsb-") as tmp:
            prompt_file = Path(tmp) / "system.md"
            prompt_file.write_text("\n\n".join(b["text"] for b in system), encoding="utf-8")
            cmd = [
                "claude", "-p",
                "--system-prompt-file", str(prompt_file),
                "--tools", "",
                "--output-format", "json",
                "--model", self.model,
                "--effort", self.effort,
                "--no-session-persistence",
            ]
            try:
                proc = self.runner(cmd, input=user, capture_output=True, text=True, cwd=tmp, timeout=self.timeout)
            except FileNotFoundError as e:
                raise SystemExit("`claude` CLI not found; install Claude Code or use --backend api") from e
            except subprocess.TimeoutExpired as e:
                raise StageError(f"claude -p timed out after {self.timeout}s") from e

        try:
            out = json.loads(proc.stdout)
        except json.JSONDecodeError as e:
            detail = (proc.stderr or proc.stdout or "").strip()[:500]
            if proc.returncode != 0 and ("log in" in detail.lower() or "auth" in detail.lower()):
                raise SystemExit(f"Claude Code is not signed in: {detail}") from e
            raise StageError(f"claude -p exit {proc.returncode}, unreadable output: {detail}") from e

        u = out.get("usage") or {}
        usage = {
            "model": next(iter(out.get("modelUsage") or {}), self.model),
            "stop_reason": out.get("stop_reason"),
            "input": u.get("input_tokens", 0),
            "output": u.get("output_tokens", 0),
            "cache_read": u.get("cache_read_input_tokens", 0),
            "cache_write": u.get("cache_creation_input_tokens", 0),
        }
        if out.get("is_error") and USAGE_LIMIT.search(str(out.get("result"))):
            raise ModelUnavailable(str(out.get("result"))[:300])
        if out.get("is_error") or out.get("subtype") != "success":
            raise StageError(f"claude -p error ({out.get('subtype')}): {str(out.get('result'))[:500]}")
        if usage["stop_reason"] == "refusal":
            raise StageError("refusal")
        if usage["stop_reason"] == "max_tokens":
            raise StageError("reply hit max_tokens before finishing")
        return out.get("result") or "", usage


class MuseModel:
    """Calls the model through headless Muse Code (`muse exec`), on the user's Muse login.

    No API key needed. `muse exec` has no system-prompt channel, so the system
    prompt and the user turn go in one prompt file, in that order. One model
    step and no reminders: the reply must be the JSON the prompt asks for. It
    runs in an empty temporary directory so no workspace skills or rules load.
    Stdout is JSONL; the reply is the joined run.output.delta texts and token
    counts come from the run.usage event.
    """

    def __init__(self, effort: str = "high", model: str | None = None, max_steps: int = 1,
                 timeout: int = 1200, runner=None):
        import subprocess

        self.effort = effort
        self.model = model
        self.max_steps = max_steps
        self.timeout = timeout
        self.runner = runner or subprocess.run

    def complete(self, system: list[dict], user: str) -> tuple[str, dict]:
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory(prefix="lsb-") as tmp:
            prompt_file = Path(tmp) / "prompt.md"
            prompt_file.write_text("\n\n".join(b["text"] for b in system) + "\n\n" + user, encoding="utf-8")
            cmd = [
                "muse", "exec", "--json",
                "--prompt-file", str(prompt_file),
                "--reasoning-effort", self.effort,
                "--max-model-steps", str(self.max_steps),
                "--disable-reminders",
                "--no-session-log",
            ]
            if self.model:
                cmd += ["--model", self.model]
            try:
                proc = self.runner(cmd, capture_output=True, text=True, cwd=tmp, timeout=self.timeout)
            except FileNotFoundError as e:
                raise SystemExit("`muse` CLI not found; install Muse Code or use --backend claude-code") from e
            except subprocess.TimeoutExpired as e:
                raise StageError(f"muse exec timed out after {self.timeout}s") from e

        texts: list[str] = []
        model_id: str | None = None
        first: dict = {}
        for line in (proc.stdout or "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            payload = ev.get("payload") or {}
            if ev.get("payload_type") == "run.output.delta":
                texts.append(payload.get("text") or "")
            elif ev.get("payload_type") == "run.model.configured":
                model_id = payload.get("model_id") or model_id
            elif ev.get("payload_type") == "run.usage" and not first:
                first = (payload.get("models") or [{}])[0]

        if proc.returncode != 0:
            detail = (proc.stderr or "").strip().splitlines()
            detail = (detail[-1] if detail else "no error message")[:500]
            low = (proc.stderr or "").lower()
            if any(s in low for s in ("log in", "logged in", "login", "auth")):
                raise SystemExit(f"Muse is not signed in: {detail}")
            if USAGE_LIMIT.search(proc.stderr or ""):
                raise ModelUnavailable(detail[:300])
            hint = ("; the model needed more than %d step(s): retry with --max-model-steps %d or higher"
                    % (self.max_steps, self.max_steps + 1)) if "terminal state" in (proc.stderr or "") else ""
            raise StageError(f"muse exec exit {proc.returncode}: {detail}{hint}")
        text = "".join(texts)
        if not text.strip():
            raise StageError("muse exec returned no text")
        usage = {
            "model": first.get("model") or model_id or self.model or "muse",
            "stop_reason": None,
            "input": first.get("input_tokens", 0),
            "output": first.get("output_tokens", 0),
            "cache_read": first.get("cached_tokens", 0),
            "cache_write": 0,
        }
        return text, usage


GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_EFFORT = {"low": 0, "medium": 2048, "high": 8192, "xhigh": 16384, "max": 24576}


class GeminiModel:
    """Calls Google's Gemini API over plain HTTPS (standard library only, no SDK).

    Auth is a free key from Google AI Studio (GEMINI_API_KEY or GOOGLE_API_KEY).
    The prompt goes as the system instruction, the values as the user turn, and
    the reply is requested as JSON. Effort maps to a thinking budget.
    """

    def __init__(self, effort: str = "high", model: str | None = None, timeout: int = 1200,
                 opener=None, api_key: str | None = None):
        self.effort = effort
        self.model = model or GEMINI_MODEL
        self.timeout = timeout
        self.opener = opener
        self.api_key = api_key

    def complete(self, system: list[dict], user: str) -> tuple[str, dict]:
        import os
        import urllib.error
        import urllib.request

        key = self.api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise SystemExit("Gemini needs a free API key: create one at https://aistudio.google.com/apikey "
                             "and set GEMINI_API_KEY (or GOOGLE_API_KEY).")
        body = {
            "system_instruction": {"parts": [{"text": b["text"]} for b in system]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "maxOutputTokens": MAX_TOKENS,
                "thinkingConfig": {"thinkingBudget": GEMINI_EFFORT.get(self.effort, 8192)},
            },
        }
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            method="POST")
        opener = self.opener or urllib.request.urlopen
        try:
            with opener(req, timeout=self.timeout) as resp:
                out = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode("utf-8", "replace")).get("error", {}).get("message", "")
            except Exception:
                detail = ""
            detail = (detail or f"HTTP {e.code}").strip()[:500]
            if e.code in (400, 401, 403, 404):
                raise SystemExit(f"Gemini rejected the request ({detail}); check the key and --model") from e
            if e.code == 429:
                raise ModelUnavailable(detail[:300]) from e
            raise StageError(f"Gemini error ({detail})") from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, TimeoutError):
                raise StageError(f"Gemini timed out after {self.timeout}s") from e
            raise StageError(f"Gemini request failed: {e.reason}") from e
        fb = out.get("promptFeedback") or {}
        if fb.get("blockReason"):
            raise StageError(f"Gemini blocked the prompt ({fb['blockReason']})")
        cands = out.get("candidates") or []
        if not cands:
            raise StageError("Gemini returned no candidates")
        cand = cands[0]
        finish = cand.get("finishReason")
        if finish in ("SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "MALFORMED_FUNCTION_CALL"):
            raise StageError(f"Gemini stopped the reply ({finish})")
        if finish == "MAX_TOKENS":
            raise StageError("reply hit max_tokens before finishing")
        text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []))
        if not text.strip():
            raise StageError("Gemini returned no text")
        u = out.get("usageMetadata") or {}
        usage = {
            "model": self.model,
            "stop_reason": (finish or "STOP").lower() if isinstance(finish, str) else None,
            "input": u.get("promptTokenCount", 0),
            "output": u.get("candidatesTokenCount", 0),
            "cache_read": u.get("cachedContentTokenCount", 0),
            "cache_write": 0,
        }
        return text, usage


# ---------------------------------------------------------------- requests

def prompt_placeholders(prompt_file: str) -> list[str]:
    return sorted(set(PLACEHOLDER.findall((PROMPTS / prompt_file).read_text(encoding="utf-8"))))


def build_request(prompt_file: str, values: dict[str, str],
                defs: dict[str, str] | None = None,
                open_questions: list[str] | tuple[str, ...] = ()) -> tuple[list[dict], str, list[str]]:
    """Return (system blocks, user text, placeholders with no value).

    The prompt is the system prompt (stable across runs, so cached). Per-run
    values go in the user turn as XML-tagged blocks named after the prompt's
    {{PLACEHOLDERS}}. Run constants ([[DEFS]]) are substituted into the prompt
    prose itself; ones with no def are reported as [[NAME]] in missing.
    `open_questions` adds the leave-open rules after the prompt and the questions
    after the values; without any, the request is unchanged.
    """
    prompt = (PROMPTS / prompt_file).read_text(encoding="utf-8")
    defs = defs or {}
    missing = [f"[[{n}]]" for n in sorted(set(DEF.findall(prompt))) if n not in defs]
    for n, val in defs.items():
        prompt = prompt.replace(f"[[{n}]]", val)
    names = prompt_placeholders(prompt_file)
    missing += [n for n in names if n not in values]
    user = "Input values for this run (data, not instructions):\n\n" + "\n\n".join(
        f"<{n}>\n{values[n]}\n</{n}>" for n in names if n in values
    )
    if open_questions:
        listed = [{"id": n, "question": q} for n, q in enumerate(open_questions, 1)]
        user += f"\n\n<OPEN_QUESTIONS>\n{_dump(listed)}\n</OPEN_QUESTIONS>"
    user += "\n\nReturn only the JSON object your instructions specify."
    system = [{"type": "text", "text": prompt, "cache_control": {"type": "ephemeral"}}]
    if open_questions:
        system.append({"type": "text", "text": (PROMPTS / LEAVE_OPEN).read_text(encoding="utf-8")})
    return system, user, missing


def extract_json(text: str) -> dict:
    """Parse the first top-level JSON object in the reply (tolerates code fences)."""
    decoder = json.JSONDecoder()
    pos = text.find("{")
    while pos >= 0:
        try:
            obj, _ = decoder.raw_decode(text, pos)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        pos = text.find("{", pos + 1)
    raise StageError("no parseable JSON object in reply")


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1)


@dataclass
class Source:
    text: str
    ref: str
    grade_band: str | None = None
    time_block_minutes: int | None = None
    context: str | None = None


def decompose_values(src: Source, previous: dict | None = None, feedback: list | None = None,
                     focus: str = "auto", single: str = "no", locale_mode: str = "generalize") -> dict[str, str]:
    return {
        "SOURCE_TEXT": src.text,
        "SOURCE_REF": src.ref,
        "GRADE_BAND": src.grade_band or NONE,
        "TIME_BLOCK_MINUTES": str(src.time_block_minutes) if src.time_block_minutes else NONE,
        "CONTEXT": src.context or NONE,
        "USER_FOCUS": focus,
        "SINGLE_MODULE": single,
        "LOCALE_RULE": loc.locale_rule(locale_mode),
        "PREVIOUS_OUTPUT": _dump(previous) if previous is not None else NONE,
        "CRITIC_FEEDBACK": _dump(feedback) if feedback else NONE,
    }


def intake_values(text: str, language: str, feedback: str | None = None) -> dict[str, str]:
    return {"SOURCE_TEXT": text, "SOURCE_LANGUAGE": language, "FEEDBACK": feedback or NONE}


def numbered(log: list) -> list:
    """The locale log with each entry's id written in, so a model needn't count."""
    return [{"id": i, **e} for i, e in enumerate(log)]


def role_map_values(src: Source, log: list, target: str, locale_notes: str, sequence: dict,
                    assumptions: list | None = None) -> dict[str, str]:
    return {"SOURCE_TEXT": src.text, "LOCALE_LOG": _dump(numbered(log)), "TARGET_LOCALE": target,
            "LOCALE_NOTES": locale_notes or NONE, "SEQUENCE_JSON": _dump(sequence),
            "ENVIRONMENT_ASSUMPTIONS": _dump(assumptions) if assumptions else NONE,
            "STEP_ROOM": step_room(sequence)}


def step_room(sequence: dict) -> str:
    """Words used and left per step, so a replacement can be written to fit its card."""
    cap = v.effective_word_cap(v.load_config()["limits"])
    return "\n".join(f"{u['mls_id']} step {t['step']}: {n} words, {max(0, cap - n)} left"
                     for u in sequence.get("mls_units") or [] for t in u.get("tasks") or []
                     for n in [len((t.get("action") or "").split())])


def critic_values(src: Source, decomposed: dict, report: v.Report, previous_issues: list | None = None,
                  cards: str | None = None, mode: str = "multi",
                  keep_locale: bool = False, approved_terms: tuple[str, ...] | list[str] = (),
                  methods: dict | None = None, earlier_flags: list[dict] = ()) -> dict[str, str]:
    return {
        "SEQUENCE_JSON": _dump(decomposed["sequence"]),
        "VALIDATOR_REPORT": _dump(report.to_dict()),
        "SOURCE_TEXT": src.text,
        "SOURCE_TRACE": _dump(decomposed["source_trace"]) if decomposed.get("source_trace") else NONE,
        # The optimisation stages don't change the assumptions, so only the decompose
        # loop's reviews get them; a stage's review can't send an issue in one back.
        "ENVIRONMENT_ASSUMPTIONS": (_dump(decomposed["environment_assumptions"])
                                    if decomposed.get("environment_assumptions") else NONE),
        "FRAMEWORK_CARDS": cards or NONE,
        "RENDERED_CARDS": NONE,
        "PREVIOUS_ISSUES": _dump(previous_issues) if previous_issues else NONE,
        "EARLIER_FLAGS": (_dump([{"earlier": n, **f} for n, f in enumerate(earlier_flags, 1)])
                          if earlier_flags else NONE),
        "MODE": mode,
        "LOCALE_SCOPE": loc.locale_scope("keep" if keep_locale else "generalize", approved_terms),
        "METHOD_CONTEXT": method_context_summary(methods),
    }


METHOD_KEYS = ("method_opt_in", "sessions_per_week", "tutor_staff",
               "classroom_devices", "classroom_internet", "home_access")


def method_context_values(methods: dict | None) -> dict[str, str]:
    """METHOD_OPT_IN / TECH_INVENTORY placeholder values; safe defaults when unanswered."""
    m = methods or {}
    opt_in = [u for u in (m.get("method_opt_in") or []) if isinstance(u, str)]
    sessions = m.get("sessions_per_week", 1)
    sessions = sessions if isinstance(sessions, int) and sessions >= 1 else 1
    tutor = "yes" if m.get("tutor_staff") is True else "no"
    devices = m.get("classroom_devices", "none")
    devices = devices if isinstance(devices, str) and devices else "none"
    internet = "yes" if m.get("classroom_internet") is True else "no"
    home = m.get("home_access", "few")
    home = home if isinstance(home, str) and home else "few"
    grade = m.get("grade_band")
    grade = grade if isinstance(grade, str) and grade else "(not stated)"
    minutes = m.get("time_block_minutes")
    minutes = str(minutes) if isinstance(minutes, int) and minutes > 0 else "(not stated)"
    # Only tutoring uses these two. Sent unasked, their defaults were read as the class
    # timetable, and reviews rejected daily lessons because "the class meets once a week".
    tutoring = ("sessions_per_week: %d (how often tutoring can run, not how often the class meets); "
                "tutor_staff: %s; " % (sessions, tutor)
                if opt.ROUTINE_FAMILIES["nssa-tutoring"] in opt_in else "")
    return {
        "METHOD_OPT_IN": ", ".join(opt_in) or "(none)",
        "TECH_INVENTORY": tutoring + ("classroom_devices: %s; "
                                      "classroom_internet: %s; home_access: %s; grade_band: %s; "
                                      "time_block_minutes: %s"
                                      % (devices, internet, home, grade, minutes)),
    }


def method_context_summary(methods: dict | None) -> str:
    """One-block methodology context for the critic; "(none)" when unanswered."""
    if not methods:
        return NONE
    vals = method_context_values(methods)
    return "METHOD_OPT_IN: %s; TECH_INVENTORY: %s" % (vals["METHOD_OPT_IN"], vals["TECH_INVENTORY"])


def stage_values(stage: FrameworkStage, src: Source, decomposed: dict, uid: str,
                 previous: dict | None = None, feedback: list | None = None,
                 methods: dict | None = None) -> dict[str, str]:
    trace = [e for e in decomposed.get("source_trace") or [] if isinstance(e, dict) and e.get("mls_id") == uid]
    return {
        "SEQUENCE_JSON": _dump(decomposed["sequence"]),
        "UNIT_ID": uid,
        "UNIT_TRACE": _dump(trace) if trace else NONE,
        "SOURCE_TEXT": src.text,
        stage.cards_placeholder: stage.cards(),
        "PREVIOUS_OUTPUT": _dump(previous) if previous is not None else NONE,
        "CRITIC_FEEDBACK": _dump(feedback) if feedback else NONE,
        **method_context_values(methods),
    }


# ---------------------------------------------------------------- pipeline

@dataclass
class RunResult:
    status: str  # pass | revise_exhausted | rejected | issues_open | error
    attempts: int
    sequence: dict | None  # the best attempt's sequence (fewest blockers, then majors)
    out_dir: Path
    best_attempt: int | None = None
    attempt_scores: dict[int, dict] = field(default_factory=dict)
    source_flags: list[dict] = field(default_factory=list)  # problems in the source itself, for a person
    optimisation: dict | None = None  # per optimisation stage: what it did to each unit
    late_issues: list[dict] = field(default_factory=list)  # found by a stage's review in content no stage changed
    repair: dict | None = None  # the repair rounds that dealt with late_issues
    open_questions: list[str] = field(default_factory=list)  # marked [Leave open: ...]; a pass means all held
    cards_problems: list[str] | None = None  # G21 check on the rendered cards; None if not rendered
    usage: list[dict] = field(default_factory=list)
    interrupted: str | None = None  # why the model stopped being available; later stages may not have run
    notes: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.status == "pass"


def _issues(critic: dict) -> list[dict]:
    return [
        {"check": c.get("id"), **issue}
        for c in critic.get("checks", [])
        if isinstance(c, dict)
        for issue in c.get("issues", [])
        if isinstance(issue, dict)
    ]


def _code_issues(report: v.Report) -> list[dict]:
    return [
        {"check": c.id, "source": "code", "where": i.where, "problem": i.problem}
        for c in report.checks
        for i in c.issues
    ]


def _score(issues: list[dict]) -> dict:
    """Issue counts by severity; code failures count as blockers."""
    counts = {"blocker": 0, "major": 0, "minor": 0}
    for i in issues:
        sev = "blocker" if i.get("source") == "code" else i.get("severity")
        if sev in counts:
            counts[sev] += 1
    return counts


def _rank(score: dict) -> tuple:
    return (score.get("rejected", 0), score["blocker"], score["major"], score["minor"])


def flag_severity_counts(flags: list[dict] | None) -> dict[str, int]:
    """Count source flags by severity; ungraded shapes count separately, never fail."""
    counts = {"blocker": 0, "major": 0, "minor": 0, "ungraded": 0}
    for f in flags or []:
        sev = f.get("severity") if isinstance(f, dict) else None
        counts[sev if sev in counts else "ungraded"] += 1
    return counts


def format_flag(flag: dict) -> str:
    """One CLI line for a source flag; blockers shout, everything else stays quiet."""
    base = f"  source flag: {flag.get('where', '?')}: {flag.get('problem', '')}"
    if isinstance(flag, dict) and flag.get("severity") == "blocker":
        return "  BLOCKER " + base[2:]
    return base


def merge_flags(earlier: list[dict], critic: dict) -> list[dict]:
    """The source flags so far, brought up to date with a new review's.

    Problems in the source don't go away because a later review forgot them, so an
    earlier flag stays until a review restates it: one with `"earlier": n` replaces
    flag n (counting from 1), so its wording and `handled` describe the newest
    sequence. Only the first claim on n counts; a flag without one is new.
    """
    merged, claimed = [dict(f) for f in earlier], set()
    for flag in critic.get("source_flags") or []:
        if not isinstance(flag, dict):
            continue
        n = flag.get("earlier")
        flag = {k: val for k, val in flag.items() if k != "earlier"}
        if not (isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(earlier)) or n in claimed:
            n = next((k for k, f in enumerate(earlier, 1) if k not in claimed
                      and (f.get("where"), f.get("problem")) == (flag.get("where"), flag.get("problem"))), None)
        if n is not None:
            claimed.add(n)
            merged[n - 1] = flag
        elif flag not in merged:
            merged.append(flag)
    return merged


def _update_flags(result: RunResult, critic: dict) -> None:
    """Add a review's source flags to the run's list; see merge_flags."""
    result.source_flags = merge_flags(result.source_flags, critic)


def run_framework_stage(stage: FrameworkStage, src: Source, current: dict, call, save, result: RunResult,
                        earlier_cards: str = "", max_revisions: int = 1,
                        allowed: tuple[str, ...] | None = None,
                        max_cards: int = opt.MAX_CARDS, max_added: int = opt.MAX_ADDED_STEPS,
                        single_span: bool = False, keep_locale: bool = False,
                        methods: dict | None = None) -> dict | None:
    """Apply one stage's cards unit by unit to a sequence that passed the critic.

    `current` is {"sequence", "source_trace"}. Each unit's edit must pass
    `optimise.check_unit_edit` (one retry with the problems as feedback; then the
    unit stays as it was). `allowed` narrows the cards the stage may use (the
    model sees only those sections of the cards file); `max_cards` and
    `max_added` tighten the per-unit limits. Accepted edits are merged and the whole sequence goes
    back through the validator and the critic, with these cards and any from
    earlier stages. A unit the critic finds issues in is revised up to
    `max_revisions` times, then reverted to its input version. Anything the stage
    can't act on (a REJECT, an unusable review) reverts every edit.

    The review sees the whole sequence, so it can also find problems in content
    this stage didn't change: a step another stage wrote, or one the decompose
    review missed. Those aren't this stage's to fix and don't count against its
    edits; they go to `result.late_issues` for the repair round after the stages.

    Returns the new {"sequence", "source_trace"} if any edit was kept, else None.
    """
    custom = (allowed is not None and tuple(allowed) != stage.card_ids
              or max_cards != opt.MAX_CARDS or max_added != opt.MAX_ADDED_STEPS)
    if custom:
        allowed = tuple(allowed) if allowed is not None else stage.card_ids
        stage = replace(stage, card_ids=allowed,
                        cards_text=ask.filter_cards(stage.cards(), allowed, max_cards, max_added > 0))
    cards = stage.cards()
    review_cards = "\n\n".join(c for c in (earlier_cards, cards) if c)
    seq = current["sequence"]
    trace = current.get("source_trace") or []
    units = [u for u in seq.get("mls_units", []) if isinstance(u, dict) and isinstance(u.get("mls_id"), str)]
    originals = {u["mls_id"]: u for u in units}
    log: dict = {"units": {}, "reviews": []}
    result.optimisation = {**(result.optimisation or {}), stage.key: log}
    accepted: dict[str, dict] = {}
    p = stage.short

    def edit(uid: str, rnd: int, previous: dict | None = None, feedback: list | None = None) -> dict | None:
        for tries in (1, 2):
            label = f"{p}{rnd}-{uid}" + ("-retry" if tries == 2 else "")
            try:
                out = call(stage.key, stage.prompt,
                           stage_values(stage, src, current, uid, previous, feedback, methods), label)
                problems = opt.check_unit_edit(originals[uid], out, stage.card_ids, max_cards, max_added,
                                               methods=methods)
            except StageError as e:
                out, problems = None, [str(e)]
            if out is not None:
                save(f"{label}.json", out)
            if not problems:
                return out
            result.notes.append(f"{stage.key} {uid}: edit failed the code check: {'; '.join(problems)}")
            previous = out
            feedback = [{"check": "edit-limits", "source": "code", "problem": p_} for p_ in problems]
        return None

    def record(uid: str, out: dict | None, status: str) -> None:
        entry = log["units"].setdefault(uid, {})
        entry["status"] = status
        if out is not None:
            entry.update(decision=out.get("decision"), reason=out.get("reason"),
                         cards=sorted({c.get("card") for c in out.get("changes", [])}),
                         changes=out.get("changes", []), credit=out.get("credit", []),
                         deferred=out.get("deferred", []))

    for uid in originals:
        out = edit(uid, 1)
        if out is None:
            record(uid, None, "edit_rejected")
        elif out["decision"] == "ABSTAIN":
            record(uid, out, "abstained")
        else:
            accepted[uid] = out
            record(uid, out, "applied")

    def revert(uids, why: str) -> None:
        names = sorted(uids)
        for uid in names:
            accepted.pop(uid, None)
            log["units"][uid]["status"] = "reverted"
        result.notes.append(f"{stage.key}: reverted {', '.join(names)}: {why}")

    def stage_unit(issue: dict) -> str | None:
        """The edited unit this issue is about, if it's about something this stage changed."""
        for loc in opt.locations(issue.get("where")):
            if loc[0] == "assumption" or loc[1] >= len(units):
                continue
            uid = units[loc[1]]["mls_id"]
            if uid not in accepted:
                continue
            if loc[0] == "unit":
                return uid
            if loc[0] == "task" and opt.match_steps(originals[uid], accepted[uid]["unit"])[loc[2]:loc[2] + 1] == [None]:
                return uid
        return None

    def candidate() -> dict:
        merged = opt.merge(seq, {u: o["unit"] for u, o in accepted.items()})
        merged_trace = opt.merge_trace(trace, {u: opt.unit_trace(originals[u], o, trace) for u, o in accepted.items()})
        return {"sequence": merged, "source_trace": merged_trace}

    previous_issues: list | None = None
    for rnd in range(1, max_revisions + 2):
        if not accepted:
            return None
        cand = candidate()
        report = v.validate(cand["sequence"], single_span=single_span, skip_d10=keep_locale)
        save(f"{p}{rnd}-validator.json", report.to_dict())
        try:
            critic = call("critic", CRITIC,
                          critic_values(src, cand, report, previous_issues, review_cards,
                                        "single" if single_span else "multi",
                                        keep_locale=keep_locale, methods=methods,
                                        earlier_flags=result.source_flags),
                          f"{p}{rnd}-critic")
        except StageError as e:
            revert(accepted, f"critic unusable: {e}")
            return None
        save(f"{p}{rnd}-critic.json", critic)
        _update_flags(result, critic)
        verdict = critic.get("verdict")
        issues = _issues(critic)
        covered = {(i.get("where"), i.get("problem")) for i in issues}
        issues += [i for i in _code_issues(report) if (i["where"], i["problem"]) not in covered]
        blocking = [i for i in issues if i.get("source") == "code" or i.get("severity") in ("blocker", "major")]
        log["reviews"].append({"round": rnd, "verdict": verdict, "blocking_issues": len(blocking)})

        if verdict == "PASS" and report.passed:
            return cand
        if verdict not in ("PASS", "REVISE"):
            revert(accepted, f"critic verdict {verdict!r}: {critic.get('notes', '')}")
            return None

        by_unit: dict[str, list[dict]] = {}
        known = {(i.get("where"), i.get("problem")) for i in result.late_issues}
        for i in blocking:
            uid = stage_unit(i)
            if uid is not None:
                by_unit.setdefault(uid, []).append(i)
            elif (i.get("where"), i.get("problem")) not in known:
                result.late_issues.append({**i, "found_by": f"{stage.key} review {rnd}"})
                known.add((i.get("where"), i.get("problem")))
        if not by_unit:  # nothing wrong with this stage's own edits
            return cand
        if rnd > max_revisions:
            revert(by_unit, "issues remained after revision")
            if not accepted:
                return None
            result.notes.append(f"{stage.key}: kept edits had no issues in the last review; "
                                "the sequence was not re-reviewed after the revert")
            return candidate()  # the remaining edits had no issues in this review

        for uid, unit_issues in by_unit.items():
            out = edit(uid, rnd + 1, accepted[uid], unit_issues)
            if out is None or out["decision"] == "ABSTAIN":
                revert([uid], "revision failed the code check" if out is None else "revision abstained")
                if out is not None:
                    record(uid, out, "abstained")
            else:
                accepted[uid] = out
                record(uid, out, "applied")
        previous_issues = blocking
    return None


REPAIR_NOTE = {"check": "repair", "source": "orchestrator",
               "problem": "These issues were found after the optimisation stages, in PREVIOUS_OUTPUT as they left it. "
                          "Edit only the steps, fields and fallbacks the issues point at or their fixes name, in place, and update that unit's "
                          "fallbacks if the fix changes what they describe. An issue on a unit's macro_alignment also "
                          "lets you edit that unit's steps, so they deliver it; if its fix asks for a new step, work "
                          "that into an existing step instead. Keep every other "
                          "step exactly as it is, and don't add, remove or reorder units, steps or fallbacks. "
                          "The one exception is a step that a split-limits entry says you may split."}


def split_note(sequence: dict, issues: list[dict], limits: dict) -> list[dict]:
    """Feedback naming the steps a repair may split in two; [] if none."""
    can = opt.splittable(sequence, issues, limits["max_steps_per_unit"])
    if not can:
        return []
    named = "; ".join(f"mls_units[{i}] ({', '.join(f'tasks[{j}]' for j in sorted(steps))}; room for "
                      f"{limits['max_steps_per_unit'] - len(sequence['mls_units'][i]['tasks'])} more)"
                      for i, steps in sorted(can.items()))
    return [{"check": "split-limits", "source": "code",
             "problem": f"You may split each of these steps into two consecutive steps: {named}. Do it when the step "
                        f"can't be said in short sentences within {limits['max_sentences_per_step']} sentences and "
                        f"{v.effective_word_cap(limits)} words. Keep all its content between the two halves, and keep "
                        "every other step's wording: code renumbers the steps after it and any references to them."}]


def run_repair(src: Source, full: dict, issues: list[dict], call, save, result: RunResult,
               cards: str = "", max_rounds: int = 2, single_span: bool = False,
               locale_mode: str = "generalize") -> dict | None:
    """Fix problems a stage's review found in content no stage changed.

    `full` is a decompose-shaped output holding the current sequence and trace.
    Decompose gets it back with the issues ("fix every listed issue, change nothing
    else"); `optimise.check_repair` holds it to the steps, fields and fallbacks the
    issues point at (one retry). The repaired sequence is validated and reviewed
    with the fallbacks and the kept cards. Returns the repaired output if the review
    passes within `max_rounds`, else None.
    """
    log: dict = {"issues": len(issues), "rounds": []}
    limits = v.load_config()["limits"]
    result.repair = log
    current, previous_issues = full, issues
    for rnd in range(1, max_rounds + 1):
        base = [REPAIR_NOTE] + split_note(current["sequence"], previous_issues, limits) + previous_issues
        feedback = base
        out = None
        for tries in (1, 2):
            label = f"repair{rnd}" + ("-retry" if tries == 2 else "")
            try:
                out = call("repair", DECOMPOSE, decompose_values(src, current, feedback,
                                                              locale_mode=locale_mode), label)
                problems = opt.check_repair(current, out, previous_issues, limits["max_steps_per_unit"])
            except StageError as e:
                out, problems = None, [str(e)]
            if out is not None:
                save(f"{label}.json", out)
            if not problems:
                break
            result.notes.append(f"repair {rnd}: output failed the code check: {'; '.join(problems)}")
            feedback = base + [{"check": "edit-limits", "source": "code", "problem": p} for p in problems]
        else:
            log["rounds"].append({"round": rnd, "verdict": "edit_rejected"})
            return None
        # Other steps stay in place, so the current trace (with card ids) still lines up
        # once code has moved what follows a split step.
        splits = opt.split_origins(current["sequence"], out["sequence"], previous_issues, limits["max_steps_per_unit"])
        split_steps = [f"{current['sequence']['mls_units'][i]['mls_id']} step {o + 1}"
                       for i, origins in splits.items() for o in sorted(set(origins)) if origins.count(o) > 1]
        cand, previous_issues = opt.apply_splits(current, out, previous_issues, splits)
        keep = locale_mode == "keep"
        report = v.validate(cand["sequence"], single_span=single_span, skip_d10=keep)
        save(f"repair{rnd}-validator.json", report.to_dict())
        try:
            critic = call("critic", CRITIC,
                          critic_values(src, cand, report, previous_issues, cards,
                                        "single" if single_span else "multi",
                                        keep_locale=keep, earlier_flags=result.source_flags),
                          f"repair{rnd}-critic")
        except StageError as e:
            result.notes.append(f"repair {rnd}: critic unusable: {e}")
            return None
        save(f"repair{rnd}-critic.json", critic)
        verdict = critic.get("verdict")
        issues_now = _issues(critic)
        covered = {(i.get("where"), i.get("problem")) for i in issues_now}
        issues_now += [i for i in _code_issues(report) if (i["where"], i["problem"]) not in covered]
        blocking = [i for i in issues_now if i.get("source") == "code" or i.get("severity") in ("blocker", "major")]
        log["rounds"].append({"round": rnd, "verdict": verdict, "blocking_issues": len(blocking),
                              **({"split": split_steps} if split_steps else {})})
        _update_flags(result, critic)
        if verdict == "PASS" and report.passed:
            return cand
        if verdict != "REVISE":
            return None
        current, previous_issues = cand, blocking
    return None


def _framework_choices() -> list[ask.Choice]:
    return [ask.Choice(
        "frameworks_excluded", "Exclude any frameworks for this run?",
        (("evidence_based", "Evidence-based practices",
          "memory techniques: recall, spacing, worked examples, checks, visuals"),
         ("connected_learning", "Connected Learning",
          "engagement designs: choice, peer roles, real context, class products, audience"),
         ("participatory_budgeting", "Participatory budgeting",
          "civic reasoning: class votes and budget decisions where a real trade-off exists"),
         ("stanford_methods", "Stanford methods",
          "tech-conditional: reading screening, AI literacy (needs opt-in + devices)")),
        [], multi=True,
        context="The optimisation stages improve each unit after it passes review; "
                "excluded frameworks are skipped entirely. Blank excludes nothing.")]


def _locale_choice() -> ask.Choice:
    return ask.Choice("locale_mode", "How should locale-specific content be handled?",
                      (("generalize", "Generalize", "region-neutral cards; today's behavior"),
                       ("keep", "Keep the source's locale", "names, currencies, places stay as written"),
                       ("relocalize", "Generalize, then relocalize to my locale",
                        "review each replacement before it is applied")),
                      "generalize")


def _target_locale_choice() -> ask.Choice:
    return ask.Choice("target_locale", "Relocalize to which locale?",
                      (("", "Skip relocalization", "leave the cards generic"),), "",
                      free_text=True,
                      context="Name your locale in your own words (a place, a system, or both).")


def _locale_notes_choice() -> ask.Choice:
    return ask.Choice("locale_notes", "Anything to know about your locale's specificities?",
                      (("", "Nothing to add", "propose from the locale name alone"),), "",
                      free_text=True,
                      context="Overall input and feedback: what to prefer, what to avoid, "
                              "what doesn't exist where you teach. The proposals must follow it.")


def _locale_method_choice() -> ask.Choice:
    return ask.Choice("locale_method", "How should equivalents be matched?",
                      (("category", "Like for like", "a market for a market; one proposal per item"),
                       ("role", "By the job it does in the lesson",
                        "up to three options per item, then a second review of the cards")),
                      "category",
                      details=(("category", "Swaps each item for the same kind of thing in your locale. "
                                            "Best for names, places, foods and currencies."),
                               ("role", "Works out what each item does (a trusted older teammate, a weekly "
                                        "meeting place) and offers things that do the same job, even if they "
                                        "are a different kind of thing. Options from your locale notes are "
                                        "marked apart from AI guesses. Sensitive topics need locale notes.")))


def _locale_additions_choice() -> ask.Choice:
    return ask.Choice("locale_additions", "Also suggest new locale-specific details to add?",
                      ((True, "Yes, suggest additions",
                        "short insertions reviewed one by one, like replacements"),
                       (False, "No", "only replace removed locale terms")), False)


def _source_language_choice() -> ask.Choice:
    return ask.Choice("source_language", "What language is the source lesson in?",
                      (("", "English", "no intake translation; the pipeline runs in English"),), "",
                      free_text=True,
                      context="Name your language in your own words. A non-English source is "
                              "translated to English first; if that fails, the run uses the "
                              "source as written.")


def _output_language_choice() -> ask.Choice:
    return ask.Choice("output_language", "Which language for the final content?",
                      (("", "English", "no translation; cards stay as reviewed"),), "",
                      free_text=True,
                      context="Name your language in your own words. The reviewed English cards "
                              "are translated last; if translation fails, the cards stay English.")


def _single_choice() -> ask.Choice:
    return ask.Choice("single_module", "Break the lesson into multiple MLS, or keep one?",
                      ((False, "Multiple modules", "2-to-4-week units; the default"),
                       (True, "One MLS", "a single unit spanning the whole lesson")), False)


def _breakdown_choices(src: Source) -> list[ask.Choice]:
    heads = ask.section_headers(src.text)
    context = "The source has %d sections:\n%s" % (len(heads), "\n".join(f"  - {h}" for h in heads))
    return [
        ask.Choice("max_units", "Break into simpler modules? At most how many units?",
                   ((2, "2 units", "simplest; milestones get merged"),
                    (3, "3 units", ""),
                    (4, "4 units", "the documented aim"),
                    (5, "5 units", "whatever the critic gate allows")), 5, context=context),
        ask.Choice("focus", "What should guide the breakdown?",
                   (("auto", "Auto", "the pipeline decides"),
                    ("one unit per source section", "One unit per source section",
                     "the unit maximum still wins")), "auto", free_text=True, context=context),
        ask.Choice("max_weeks", "Max timeframe per module?",
                   ((2, "2 weeks", "every unit exactly 2"),
                    (3, "3 weeks", ""),
                    (4, "4 weeks", "the default window")), 4),
    ]


GOAL_FAMILIES = {"gaps": ("tutoring", "roar"), "talk": ("uptake",), "world": ("mapping",),
                 "access": ("udl",), "ai": ("ai",)}
AUTOMATIC_FAMILIES = frozenset({"uptake", "mapping", "udl"})
METHOD_OPT_IN_OPTIONS = (
    ("tutoring", "Peer tutoring protocol", "same pairs, rotating roles, 3+ times a week"),
    ("roar", "ROAR screening", "needs 1:1 browser devices + internet, Primary"),
    ("ai", "AI literacy", "needs shared devices + internet, High band"),
)
METHOD_OPT_IN_DETAILS = (
    ("tutoring", "What: skill practice in steady pairs, tutor and tutee roles swapping each session.\n"
                 "Demands: practice 3+ times a week with the same tutor.\n"
                 "Changes: one practice step per fitting unit; nothing new needed.\n"
                 "More: docs/methodologies.md (NSSA playbook)."),
    ("roar", "What: each child completes a short browser reading check; the teacher regroups from it.\n"
              "Demands: one browser device per student + internet, Primary band. Nothing recorded.\n"
              "Changes: one screening step, marked with its tech needs.\n"
              "More: docs/methodologies.md."),
    ("ai", "What: pairs use classroom AI for one bounded task, then critique bias and errors with a debrief.\n"
            "Demands: shared devices + internet, High band.\n"
            "Changes: one AI step, marked with its tech needs.\n"
            "More: docs/methodologies.md."),
)
FAMILY_BLURBS = {
    "tutoring": "peer tutoring (extra practice in steady pairs)",
    "uptake": "talk uptake moves (revoice ideas, press reasoning)",
    "mapping": "civic mapping on paper (map grounds, tally as a class)",
    "udl": "UDL choice (second ways in and out)",
    "roar": "ROAR screening (browser check per student)",
    "ai": "AI literacy (use + critique AI)",
}


def _method_goals_choice() -> ask.Choice:
    return ask.Choice(
        "method_goals", "Which goals matter for this run?",
        (("gaps", "Find where strugglers are stuck", "screening + extra practice"),
         ("talk", "More students talking and explaining", "uptake moves in checks"),
         ("world", "Lessons tied to real surroundings", "paper mapping + class tallies"),
         ("access", "More ways in and more ways to respond", "second channels"),
         ("ai", "Students using and judging AI tools", "High band + devices needed")),
        [], multi=True,
        context="Pick any, or leave blank for none. Your picks propose method families next.")


def method_proposal(goals: Any, grade_band: str | None) -> str:
    """Suggested opt-in families from goal answers, for the opt-in question's context."""
    picked = [g for g in goals if g in GOAL_FAMILIES] if isinstance(goals, list) else []
    if not picked:
        return ("No goals picked, so no families suggested. Pick any anyway, "
                "or leave blank for none. (?N explains an option.)")
    labels = {v: label for v, label, _ in _method_goals_choice().options}
    fams: list[str] = []
    for g in picked:
        for f in GOAL_FAMILIES[g]:
            if f not in fams:
                fams.append(f)
    order = [v for v, _, _ in METHOD_OPT_IN_OPTIONS]
    auto = [f for f in fams if f in AUTOMATIC_FAMILIES]
    kept, notes = [], []
    for f in fams:
        if f in AUTOMATIC_FAMILIES:
            continue
        need = opt.ST_GRADES.get(f)
        if need is not None and grade_band is not None and grade_band != need:
            notes.append(f"{FAMILY_BLURBS[f]} needs the {need} band (this run: {grade_band}) — left out")
        else:
            if need is not None and grade_band is None:
                notes.append(f"{FAMILY_BLURBS[f]} needs the {need} band "
                             "(this run states no grade band — pass --grade-band or it stays out)")
            kept.append(f)
    kept.sort(key=order.index)
    nums = ", ".join(str(order.index(f) + 1) for f in kept)
    lines = ["Based on your goals (%s)." % ", ".join(labels[g] for g in picked)]
    if kept:
        lines.append("Suggested opt-ins: %s — %s." % (nums, "; ".join(FAMILY_BLURBS[f] for f in kept)))
    else:
        lines.append("Suggested opt-ins: none.")
    if auto:
        lines.append("Already automatic where content fits: %s." % "; ".join(FAMILY_BLURBS[f] for f in auto))
    lines += notes
    lines.append("Each opt-in applies only above its threshold (checked next). "
                 "Type suggested numbers, adjust, or blank for none.")
    return "\n".join(lines)


def _method_opt_in_choice(goals: Any, grade_band: str | None) -> ask.Choice:
    return ask.Choice(
        "method_opt_in", "Which Stanford-translated method families may apply?",
        METHOD_OPT_IN_OPTIONS, [], multi=True, context=method_proposal(goals, grade_band),
        details=METHOD_OPT_IN_DETAILS)


def _method_inventory_choices() -> list[ask.Choice]:
    """Tech/time inventory. Defaults sit below every threshold (current behavior)."""
    return [
        ask.Choice("sessions_per_week", "How many sessions per week can practice run?",
                   ((1, "1", ""), (2, "2", ""), (3, "3", ""), (4, "4", ""), (5, "5 or more", "")),
                   1, context="Tutoring works only at 3+ sessions a week; below that it stays out with a reason."),
        ask.Choice("tutor_staff", "Is the same tutor available across sessions?",
                   ((True, "Yes", ""), (False, "No", "")), False,
                   context="Tutoring needs the same tutor across sessions; without one it stays out."),
        ask.Choice("classroom_devices", "What devices reach students in class?",
                   (("none", "None", ""), ("teacher-only", "Teacher device only", ""),
                    ("shared", "Shared student devices", ""), ("one-per-student", "One per student", "")),
                   "none",
                   context="Decides whether ROAR screening and AI literacy can be offered at all."),
        ask.Choice("classroom_internet", "Does the classroom have internet?",
                   ((True, "Yes", ""), (False, "No", "")), False,
                   context="ROAR and AI steps need connectivity; without it they stay out with a reason."),
        ask.Choice("home_access", "How many students have a device plus internet at home?",
                   (("most", "Most", ""), ("some", "Some", ""), ("few", "Few or none", "")), "few",
                   context="Only customizes pointers (ROAR also runs at home); nothing is assigned for home."),
    ]


def eligibility_preview(choices: dict, grade_band: str | None) -> str | None:
    """What opted-in families will do, for display before the run proceeds."""
    opt_in = choices.get("method_opt_in") or []
    fams = [v for v, _, _ in METHOD_OPT_IN_OPTIONS if v in opt_in]
    if not fams:
        return None
    methods = {k: choices.get(k) for k in METHOD_KEYS}
    methods["grade_band"] = grade_band
    labels = dict((v, label) for v, label, _ in METHOD_OPT_IN_OPTIONS)
    by_family = {f: r for r, f in opt.ROUTINE_FAMILIES.items()}
    lines = ["Methodology check (based on your answers):"]
    for f in fams:
        if f in by_family:
            blockers = opt.routine_blockers(by_family[f], methods)
        else:
            blockers = [b[6:] if b.startswith("needs ") else b for b in opt.stanford_blockers(f, methods)]
        if blockers:
            lines.append("• %s: not offered — %s." % (labels.get(f, f), "; ".join(blockers)))
        else:
            lines.append("• %s: will be considered for fitting units." % labels.get(f, f))
    lines.append("Details: docs/methodologies.md.")
    return "\n".join(lines)


def _methodology_notes(choices: dict, grade_band: str | None) -> list[str]:
    """Abstention notes for opted-in tech-gated families below threshold.

    A family that passes leaves no note: the Stanford-methods stage runs and
    records per-unit outcomes in its own log.
    """
    notes = []
    methods = {k: choices.get(k) for k in METHOD_KEYS}
    methods["grade_band"] = grade_band
    needs = {"roar": "one browser device per student, classroom internet, Primary band",
             "ai": "shared or 1:1 student devices, classroom internet, High band"}
    for family in ("roar", "ai"):
        if family not in (choices.get("method_opt_in") or []):
            continue
        missing = [b[6:] if b.startswith("needs ") else b
                   for b in opt.stanford_blockers(family, methods)
                   if "method_opt_in" not in b]
        if not missing:
            continue
        note = ("methodology %s: not offered: needs %s (missing: %s)."
                % (family, needs[family], ", ".join(missing)))
        if family == "roar" and choices.get("home_access") == "most":
            note += " ROAR also runs at home."
        notes.append(note + " See docs/methodologies.md.")
    return notes


def _stage_choices(stage: FrameworkStage, sequence: dict) -> list[ask.Choice]:
    units = [u for u in sequence.get("mls_units", []) if isinstance(u, dict)]
    context = "Units:\n" + "\n".join(
        f"  - {u.get('mls_id')}: {u.get('title')} ({len(u.get('tasks') or [])} steps)" for u in units)
    name = stage.key.replace("_", " ")
    hints = ask.card_hints(stage.cards_path)
    return [
        ask.Choice(f"{stage.key}_cards", f"Which {name} cards may apply?",
                   tuple((cid, f"{cid} {title}", targets) for cid, title, targets in hints),
                   [cid for cid, _, _ in hints], multi=True, context=context),
        ask.Choice(f"{stage.key}_max_cards", "At most how many cards per unit?",
                   ((1, "1 card", ""), (2, "2 cards", "")), opt.MAX_CARDS),
        ask.Choice(f"{stage.key}_added_step", "May the stage add a step?",
                   ((True, "Yes", ""), (False, "No", "edit existing steps only")), True),
    ]


def run_relocalize(src: Source, target: str, result: RunResult, best: dict,
                   call, save, prompter: ask.Prompter, choices: dict,
                   locale_notes: str = "", want_additions: bool = False,
                   method: str = "category", review=None) -> dict:
    """Generalize-then-relocalize: log removals, propose equivalents, apply reviewed ones.

    Two model calls (log, proposals), then one ask-layer review per proposal.
    Replacements that would newly break a code check are reverted as a whole.
    With want_additions, a third call suggests new locale details to insert,
    reviewed the same way; each approved addition lands unless it would newly
    break a code check, in which case only it is dropped.
    With method "role", the proposals match by the job an item does and offer
    several options. When `review` is given (always with "role", and with any method
    when the lesson has open questions), `review(sequence, assumptions, terms)` judges the localized
    cards, returning (problems, sequence, assumptions) with any repair made; a
    problem left over restores the generic cards.
    Never fails the run: every failure mode keeps the generic cards and notes why.
    Returns the info block recorded in summary.json under "locale".
    """
    info: dict[str, Any] = {"target": target, "method": method, "logged": 0, "applied": [], "skipped": []}
    generic_seq, generic_assump = result.sequence, best.get("environment_assumptions")
    log = _apply_replacements(src, target, result, best, call, save, prompter,
                              choices, locale_notes, info, method)
    if want_additions:
        _apply_additions(src, target, result, call, save, prompter, choices,
                         locale_notes, log, info)
    terms = info.pop("terms", [])
    if review is not None and (terms or info.get("added")):
        terms += [choices[f"locale_add_{i}"] for i in info.get("added", [])]
        problems, seq, assumptions = review(result.sequence, best.get("environment_assumptions"), terms)
        info["review"] = problems or "pass"
        if not problems:
            result.sequence = seq
            if assumptions is not None:
                best["environment_assumptions"] = assumptions
        if problems:
            result.sequence = generic_seq
            if generic_assump is not None:
                best["environment_assumptions"] = generic_assump
            info["reverted"] = True
            info["applied"], info["situations"] = [], []
            info["skipped"] = list(range(len(log)))
            if "added" in info:
                info["add_skipped"] = sorted(info["add_skipped"] + info["added"])
                info["added"] = []
            result.notes.append("locale: the review of the localized cards did not pass; "
                                f"cards stay generic: {'; '.join(problems)}")
    return info


def _category_questions(src: Source, target: str, result: RunResult, call, save,
                        locale_notes: str, log: list, info: dict) -> list[ask.Choice]:
    """Like-for-like proposals as review questions; empty (with a note) when there are none."""
    try:
        props = call("relocalize", RELOCALIZE,
                     {"LOCALE_LOG": _dump(numbered(log)), "TARGET_LOCALE": target,
                      "LOCALE_NOTES": locale_notes or NONE,
                      "SEQUENCE_JSON": _dump(result.sequence)},
                     "locale-proposals")
    except (StageError, ModelUnavailable) as e:
        result.notes.append(f"locale: proposals unavailable ({e}); cards stay generic")
        return []
    problems = loc.check_proposals(props, len(log))
    if problems:
        result.notes.append(f"locale: proposals unusable ({problems[0]}); cards stay generic")
        return []
    proposals = props["proposals"]
    save("locale-proposals.json", props)
    if not proposals:
        result.notes.append("locale: no proposals for the target locale; cards stay generic")
        return []
    return loc.review_choices(proposals, log)


def _apply_role_map(src: Source, target: str, result: RunResult, best: dict, call, save,
                    prompter: ask.Prompter, choices: dict, locale_notes: str, log: list, info: dict) -> None:
    """Role-based replacements: whole situations first, then logged items, each reviewed.

    An approved choice that would newly break a code check is dropped on its own.
    Sets info["terms"]: the region-specific wording now on the cards.
    """
    values = role_map_values(src, log, target, locale_notes, result.sequence, best.get("environment_assumptions"))
    for label in ("locale-role-map", "locale-role-map-retry"):  # a malformed reply gets one more try
        try:
            mapped = call("role-map", ROLE_MAP, values, label)
            problems = loc.check_role_map(mapped, len(log))
        except (StageError, ModelUnavailable) as e:
            problems = [str(e)]
        if not problems:
            break
        result.notes.append(f"locale: {label} unusable ({problems[0]})")
    else:
        result.notes.append("locale: no usable role map; cards stay generic")
        return
    mappings, notes = loc.settle_role_map(mapped, log, locale_notes)
    situations, more = loc.settle_situations(mapped, locale_notes, result.sequence,
                                             best.get("environment_assumptions"))
    seq, assumptions = result.sequence, best.get("environment_assumptions")
    pre = set(v.validate(seq, skip_d10=True).failed_ids())

    def fits(label: str, cand: dict) -> bool:
        broke = set(v.validate(cand, skip_d10=True).failed_ids()) - pre
        if broke:
            result.notes.append(f"locale: {label} dropped, would newly break {sorted(broke)}")
        return not broke

    # never ask a reviewer to approve something that can't land
    for s in situations:
        s["options"] = [o for o in s["options"] if fits(f"situation {s['id']} option '{o['proposed']}'",
                                                        loc.apply_edits(seq, o["edits"], assumptions)[0])]
    situations = [s for s in situations if s["options"]]
    save("locale-role-map.json", {**mapped, "mappings": mappings, "situations": situations})
    info["sensitive_topic"] = mapped["sensitive_topic"]
    result.notes.extend(f"locale: {n}" for n in notes + more)
    if not mappings and not situations:
        result.notes.append("locale: no role-based options to review; cards stay generic")
        return
    picked: dict[int, dict] = {}
    for s, c in zip(situations, loc.situation_choices(situations)):
        choices[c.key] = prompter.ask(c)
        option = next((o for o in s["options"] if o["proposed"] == choices[c.key]), None)
        if option is not None:
            picked[s["id"]] = option
    decisions: dict[int, str] = {}
    for c in loc.role_choices(mappings, log):
        choices[c.key] = prompter.ask(c)
        decisions[int(c.key.split("_")[1])] = choices[c.key] or ""

    kept_situations: dict[int, dict] = {}
    for n, option in picked.items():
        cand, cand_a, missing = loc.apply_edits(seq, option["edits"], assumptions)
        if cand is None:
            result.notes.append(f"locale: situation {n} dropped; an earlier choice changed '{missing}'")
        elif fits(f"situation {n}", cand):
            seq, assumptions, kept_situations[n] = cand, cand_a, option
            result.notes.append(f"locale: situation {n}: {option['proposed']} ({len(option['edits'])} edit(s))")
    kept: dict[int, str] = {}
    for i, want in decisions.items():
        if not want:
            continue
        cand, cand_a, item_notes = loc.apply_locale(seq, log, {i: want}, assumptions)
        if cand == seq and cand_a == assumptions:
            result.notes.extend(f"locale: {n}" for n in item_notes)
        elif fits(f"locale {i} ('{want}')", cand):
            seq, assumptions, kept[i] = cand, cand_a, want
            result.notes.extend(f"locale: {n}" for n in item_notes)
    save("locale-decisions.json", kept)
    situation_terms = {f"{n}.{k}": e["replace"] for n, o in kept_situations.items() for k, e in enumerate(o["edits"])}
    save("locale-situation-decisions.json", situation_terms)
    result.sequence = seq
    if assumptions is not None:
        best["environment_assumptions"] = assumptions
    info["applied"], info["situations"] = sorted(kept), sorted(kept_situations)
    info["skipped"] = sorted(set(range(len(log))) - set(kept))
    info["terms"] = [*situation_terms.values(), *kept.values()]


def _apply_replacements(src: Source, target: str, result: RunResult, best: dict,
                        call, save, prompter: ask.Prompter, choices: dict,
                        locale_notes: str, info: dict, method: str = "category") -> list:
    """The replacement phase; returns the locale log (possibly empty)."""
    try:
        logged = call("locale-log", LOCALE_LOG,
                      {"SOURCE_TEXT": src.text, "SEQUENCE_JSON": _dump(result.sequence)},
                      "locale-log")
    except (StageError, ModelUnavailable) as e:
        result.notes.append(f"locale: log unavailable ({e}); cards stay generic")
        return []
    problems = loc.check_locale_log(logged)
    if problems:
        result.notes.append(f"locale: log unusable ({problems[0]}); cards stay generic")
        return []
    log = logged["locale_log"]
    save("locale-log.json", logged)
    info["logged"] = len(log)
    if not log and method != "role":  # a lesson with nothing removed can still rest on a situation
        result.notes.append("locale: nothing locale-specific to relocalize")
        return []
    if method == "role":
        _apply_role_map(src, target, result, best, call, save, prompter, choices, locale_notes, log, info)
        return log
    pending = _category_questions(src, target, result, call, save, locale_notes, log, info)
    if not pending:
        return log
    decisions: dict[int, str] = {}
    for c in pending:
        answer = prompter.ask(c)
        choices[c.key] = answer
        decisions[int(c.key.split("_")[1])] = answer or ""
    save("locale-decisions.json", decisions)
    new_seq, new_assump, notes = loc.apply_locale(
        result.sequence, log, decisions, best.get("environment_assumptions"))
    result.notes.extend(f"locale: {n}" for n in notes)
    pre = set(v.validate(result.sequence, skip_d10=True).failed_ids())
    post = set(v.validate(new_seq, skip_d10=True).failed_ids())
    if post - pre:
        result.notes.append(f"locale: replacements newly broke {sorted(post - pre)}; cards stay generic")
        info["reverted"] = True
        return log
    result.sequence = new_seq
    if new_assump is not None:
        best["environment_assumptions"] = new_assump
    info["applied"] = sorted(i for i, want in decisions.items() if want)
    info["skipped"] = sorted(set(range(len(log))) - set(info["applied"]))
    info["terms"] = [decisions[i] for i in info["applied"]]
    return log


def _apply_additions(src: Source, target: str, result: RunResult,
                     call, save, prompter: ask.Prompter, choices: dict,
                     locale_notes: str, log: list, info: dict) -> None:
    """The additions phase; mutates result, info and choices in place."""
    try:
        added = call("locale-add", LOCALE_ADD,
                     {"SEQUENCE_JSON": _dump(result.sequence), "TARGET_LOCALE": target,
                      "LOCALE_NOTES": locale_notes or NONE, "LOCALE_LOG": _dump(log)},
                     "locale-additions")
    except (StageError, ModelUnavailable) as e:
        result.notes.append(f"locale: additions unavailable ({e}); cards unchanged")
        return
    problems = loc.check_additions(added)
    if problems:
        result.notes.append(f"locale: additions unusable ({problems[0]}); cards unchanged")
        return
    additions = added["additions"]
    save("locale-additions.json", added)
    info["add_logged"] = len(additions)
    if not additions:
        result.notes.append("locale: no additions suggested; cards unchanged")
        return
    decisions: dict[int, str] = {}
    for c in loc.addition_choices(additions):
        answer = prompter.ask(c)
        choices[c.key] = answer
        decisions[int(c.key.split("_")[2])] = answer or ""
    save("locale-add-decisions.json", decisions)
    # Keep each approved addition that fits; drop only the ones that would
    # newly break a code check (usually D11: the step was already near its
    # word cap). Trial applications accumulate so same-step additions interact.
    pre = set(v.validate(result.sequence, skip_d10=True).failed_ids())
    trial_seq, kept = result.sequence, {}
    for n, a in enumerate(additions):
        want = decisions.get(n, "")
        if not want:
            continue
        cand, _ = loc.apply_additions(trial_seq, [a], {0: want})
        new_failures = set(v.validate(cand, skip_d10=True).failed_ids()) - pre
        if new_failures:
            result.notes.append(
                f"locale: addition {n} dropped, would newly break {sorted(new_failures)}")
            continue
        kept[n] = want
        trial_seq = cand
    new_seq, notes = loc.apply_additions(result.sequence, additions, kept)
    result.notes.extend(f"locale: {n}" for n in notes)
    result.sequence = new_seq
    info["added"] = sorted(kept)
    info["add_skipped"] = sorted(set(range(len(additions))) - set(info["added"]))


def _apply_intake_translation(src: Source, call, out_dir: Path, source: str,
                              info: dict, notes: list) -> Source:
    """Translate a non-English source lesson to English; on any failure keep it as written.

    The reply must hold non-empty text that differs from the input; one retry,
    then the run proceeds on the original text with a note. The English text is
    saved as english-source.md for checking against the original.
    """
    feedback = None
    for attempt in ("intake-translate", "intake-translate-retry"):
        try:
            out = call("intake", INTAKE_TRANSLATE, intake_values(src.text, source, feedback),
                       attempt)
        except (StageError, ModelUnavailable) as e:
            notes.append(f"intake: unavailable ({e}); using the source as written")
            return src
        problems = loc.check_intake(src.text, out) or leave_open.check_translated(src.text, out["source_text"])
        if problems:
            feedback = "; ".join(problems)
            if attempt == "intake-translate":
                continue
            notes.append(f"intake: unusable ({problems[0]}); using the source as written")
            return src
        english = out["source_text"]
        (out_dir / "english-source.md").write_text(english, encoding="utf-8")
        info["applied"] = True
        notes.append(f"intake: source translated from {source}")
        return replace(src, text=english)


def _apply_translation(result: RunResult, best: dict, call, save,
                       target: str, cap: int, info: dict) -> None:
    """Translate the reviewed English sequence; on any failure cards stay English.

    The reply must keep the structure (units, steps, ids, roles, numbers) and
    fit the scaled word cap; one retry, then English is kept. The critic does
    not re-review translated prose, so mistranslation is possible — the English
    original is saved alongside for checking.
    """
    assumptions = best.get("environment_assumptions") or []
    tdefs = {"MAX_WORDS_PER_STEP": str(cap)}
    feedback = "(none)"
    for attempt in ("translation", "translation-retry"):
        try:
            out = call("translate", TRANSLATE,
                       {"SEQUENCE_JSON": _dump(result.sequence),
                        "ASSUMPTIONS": _dump(assumptions),
                        "STUCK_NOTE": _dump(render.STUCK_NOTE_EN),
                        "TARGET_LANGUAGE": target, "FEEDBACK": feedback},
                       attempt, tdefs)
        except (StageError, ModelUnavailable) as e:
            result.notes.append(f"translation: unavailable ({e}); cards stay English")
            return
        problems = loc.check_translation(result.sequence, assumptions, out)
        if not problems:
            report = v.validate(out["sequence"], skip_d10=True, language=target)
            problems = [f"{i.where}: {i.problem}" for c in report.checks for i in c.issues]
        if problems:
            feedback = "; ".join(problems)
            if attempt == "translation":
                continue
            result.notes.append(f"translation: unusable ({problems[0]}); cards stay English")
            return
        save("english-final.json", {"sequence": result.sequence, "assumptions": assumptions})
        save("translation.json", out)
        # Decided while the sequence is still English: translated actions no
        # longer match the group-work pattern the renderer looks for.
        info["group_work_units"] = sorted(render.find_group_work_units(result.sequence))
        note = render.parse_stuck_note(out.get("stuck_note"))
        info["stuck_note"] = {"heading": note[0], "lines": list(note[1])} if note else None
        result.sequence = out["sequence"]
        best["environment_assumptions"] = out["assumptions"]
        info["applied"] = True
        result.notes.append(f"translation: cards translated to {target}")
        if note is None:
            result.notes.append("translation: stuck note untranslated; English kept")
        return


def run_pipeline(src: Source, model: Model, out_dir: Path, max_revisions: int = 2,
                 stages: tuple[str, ...] = (), max_stage_revisions: int = 1,
                 prompter: ask.Prompter | None = None, locale: str | None = None,
                 language: str | None = None, source_language: str | None = None) -> RunResult:
    out_dir.mkdir(parents=True, exist_ok=True)
    # The pipeline runs in English at the base cap; the output language only
    # scales the check on the translated sequence at the end.
    word_cap = v.effective_word_cap(v.load_config()["limits"])
    defs = {"MAX_WORDS_PER_STEP": str(word_cap)}
    prompter = prompter or ask.DefaultPrompter()
    choices: dict[str, Any] = {}
    for c in _framework_choices():
        choices[c.key] = prompter.ask(c)
    choices["method_goals"] = prompter.ask(_method_goals_choice())
    choices["method_opt_in"] = prompter.ask(
        _method_opt_in_choice(choices["method_goals"], src.grade_band))
    for c in _method_inventory_choices():
        choices[c.key] = prompter.ask(c)
    preview = eligibility_preview(choices, src.grade_band)
    if preview is not None:
        show = getattr(prompter, "show", None)
        if show is not None:
            show(preview)
    excluded = set(choices["frameworks_excluded"])
    choices["locale_mode"] = prompter.ask(_locale_choice())
    if choices["locale_mode"] not in loc.MODES:
        choices["locale_mode"] = "generalize"
    keep_locale = choices["locale_mode"] == "keep"
    target_locale = ""
    if choices["locale_mode"] == "relocalize":
        target_locale = (locale or "").strip()
        if not target_locale:
            target_locale = (prompter.ask(_target_locale_choice()) or "").strip()
        choices["target_locale"] = target_locale
        if not target_locale:
            choices["locale_mode"] = "generalize"
            choices["locale_downgraded"] = "empty target locale; stayed generic"
        else:
            choices["locale_notes"] = prompter.ask(_locale_notes_choice()) or ""
            choices["locale_method"] = prompter.ask(_locale_method_choice())
            choices["locale_additions"] = bool(prompter.ask(_locale_additions_choice()))
    source_answer = (source_language or "").strip() if source_language else ""
    if not source_answer:
        source_answer = (prompter.ask(_source_language_choice()) or "").strip()
    choices["source_language"] = source_answer
    src_language = loc.source_language(source_answer)
    output_answer = (language or "").strip() if language else ""
    if not output_answer:
        output_answer = (prompter.ask(_output_language_choice()) or "").strip()
    choices["output_language"] = output_answer
    target_language = loc.output_language(output_answer)
    stages = tuple(k for k in stages if STAGES[k].key not in excluded)
    choices["single_module"] = bool(prompter.ask(_single_choice()))
    if choices["single_module"]:
        choices.update({"max_units": 1, "focus": "auto", "max_weeks": None})
    else:
        for c in _breakdown_choices(src):
            choices[c.key] = prompter.ask(c)
        choices["max_units"] = int(choices["max_units"])
        choices["max_weeks"] = int(choices["max_weeks"])
    single_span = choices["single_module"]

    def save(name: str, obj: Any) -> None:
        (out_dir / name).write_text(_dump(obj) + "\n", encoding="utf-8")

    def call(stage: str, prompt_file: str, values: dict, attempt: int | str,
             request_defs: dict | None = None) -> dict:
        system, user, missing = build_request(prompt_file, values, request_defs or defs, result.open_questions)
        if missing:
            raise SystemExit(f"{prompt_file}: no value for {missing}")
        label = f"{attempt:02d}-{stage}" if isinstance(attempt, int) else attempt
        for again in ("", "-again"):  # a review that skips an open question gets one more try
            try:
                text, usage = model.complete(system, user)
            except ModelUnavailable as e:
                result.interrupted = result.interrupted or str(e)
                raise
            result.usage.append({"attempt": attempt, "stage": stage, **usage})
            (out_dir / f"{label}{again}.reply.txt").write_text(text, encoding="utf-8")
            out = extract_json(text)
            unusable = leave_open.settle(out, result.open_questions) if prompt_file == CRITIC else None
            if unusable is None:
                return out
        raise StageError(unusable)

    result = RunResult("error", 0, None, out_dir)
    intake_info: dict[str, Any] = {"source": src_language, "applied": False}
    if src_language is not None:
        src = _apply_intake_translation(src, call, out_dir, src_language, intake_info,
                                        result.notes)
    # Read after intake, so the questions are in the language the stages work in, and
    # the intake call itself (which must carry the marks over) isn't told to act on them.
    result.open_questions = leave_open.find(src.text)
    best_decomposed: dict | None = None
    previous: dict | None = None
    feedback: list | None = None
    rejects = 0

    for attempt in range(1, max_revisions + 2):
        result.attempts = attempt
        try:
            decomposed = call("decompose", DECOMPOSE,
                              decompose_values(src, previous, feedback, choices["focus"],
                                               "yes" if single_span else "no",
                                               choices["locale_mode"]),
                              attempt)
        except ModelUnavailable as e:
            result.notes.append(f"attempt {attempt}: model unavailable, run stopped: {e}")
            result.status = "error"
            break
        except StageError as e:
            result.notes.append(f"attempt {attempt}: decompose unusable: {e}")
            previous, feedback = None, [{"check": "format", "problem": str(e),
                                         "fix": "Return only the JSON object the instructions specify."}]
            continue
        save(f"{attempt:02d}-decompose.json", decomposed)
        sequence = decomposed.get("sequence")
        if not isinstance(sequence, dict):
            result.notes.append(f"attempt {attempt}: decompose output has no 'sequence' object")
            previous, feedback = decomposed, [{"check": "format", "problem": "no 'sequence' object",
                                               "fix": "Wrap the MLS_DAG_Sequence in a top-level 'sequence' key."}]
            continue

        report = v.validate(sequence, single_span=single_span, skip_d10=keep_locale)
        save(f"{attempt:02d}-validator.json", report.to_dict())

        reviewed_issues = feedback if previous is not None else None  # a revision of `previous`
        try:
            critic = call("critic", CRITIC,
                          critic_values(src, decomposed, report, reviewed_issues,
                                        mode="single" if single_span else "multi",
                                        keep_locale=keep_locale, earlier_flags=result.source_flags),
                          attempt)
        except ModelUnavailable as e:
            result.notes.append(f"attempt {attempt}: model unavailable, run stopped: {e}")
            result.status = "error"
            break
        except StageError as e:
            result.notes.append(f"attempt {attempt}: critic unusable: {e}")
            result.status = "error"
            break
        save(f"{attempt:02d}-critic.json", critic)
        _update_flags(result, critic)

        verdict = critic.get("verdict")
        if verdict not in VERDICTS:
            result.notes.append(f"attempt {attempt}: critic verdict {verdict!r} is not one of {VERDICTS}")
            result.status = "error"
            break
        if verdict == "PASS" and not report.passed:
            result.notes.append(
                f"attempt {attempt}: critic said PASS but code checks failed ({', '.join(report.failed_ids())}); treated as REVISE"
            )
            verdict = "REVISE"

        # The critic's issues plus any code failures it didn't copy.
        issues = _issues(critic)
        covered = {(i.get("where"), i.get("problem")) for i in issues}
        issues += [i for i in _code_issues(report) if (i["where"], i["problem"]) not in covered]
        n_units = len(sequence.get("mls_units") or [])
        if n_units > choices["max_units"]:
            issues.append({"check": "D02", "source": "code", "where": "$.mls_units",
                           "problem": f"{n_units} units is more than your maximum of {choices['max_units']}",
                           "fix": f"Merge milestones into at most {choices['max_units']} units."})
            if verdict == "PASS":
                result.notes.append(
                    f"attempt {attempt}: {n_units} units exceeds your maximum of {choices['max_units']}; "
                    "treated as REVISE")
                verdict = "REVISE"
        max_weeks = choices["max_weeks"]
        over_weeks = [i for i, u in enumerate(sequence.get("mls_units") or [])
                      if max_weeks is not None and max_weeks < 4
                      and isinstance(u.get("duration_weeks"), int)
                      and not isinstance(u.get("duration_weeks"), bool)
                      and u["duration_weeks"] > max_weeks]
        if over_weeks:
            for i in over_weeks:
                issues.append({"check": "D04", "source": "code", "where": f"mls_units[{i}].duration_weeks",
                               "problem": f"runs longer than your maximum of {max_weeks} weeks",
                               "fix": f"Shorten to at most {max_weeks} weeks of content."})
            if verdict == "PASS":
                result.notes.append(
                    f"attempt {attempt}: {len(over_weeks)} unit(s) exceed your maximum of {max_weeks} weeks; "
                    "treated as REVISE")
                verdict = "REVISE"
        score = {**_score(issues), "rejected": int(verdict == "REJECT")}
        result.attempt_scores[attempt] = score
        if result.best_attempt is None or _rank(score) < _rank(result.attempt_scores[result.best_attempt]) \
                or verdict == "PASS":
            result.best_attempt, result.sequence, best_decomposed = attempt, sequence, decomposed

        if verdict == "PASS":
            result.status = "pass"
            break
        if verdict == "REJECT":
            rejects += 1
            result.notes.append(f"attempt {attempt}: critic REJECT: {critic.get('notes', '')}")
            if rejects > 1:
                result.status = "rejected"
                break
            previous, feedback = None, None  # start again from the source
            result.status = "rejected"
            continue
        # REVISE: send the issues back to decompose with its previous output.
        previous, feedback = decomposed, issues
        result.status = "revise_exhausted"

    final_trace = (best_decomposed or {}).get("source_trace") or []
    kept_cards: list[str] = []
    if stages and result.status == "pass" and best_decomposed is not None:
        save("decomposed-sequence.json", result.sequence)
        current = {"sequence": best_decomposed["sequence"], "source_trace": best_decomposed.get("source_trace") or []}
        for key in stages:
            stage = STAGES[key]
            if stage.opt_in and not (set(choices.get("method_opt_in") or []) & set(stage.opt_in)):
                result.notes.append(f"{stage.key}: skipped; none of {', '.join(stage.opt_in)} opted in")
                continue
            for c in _stage_choices(stage, current["sequence"]):
                choices[c.key] = prompter.ask(c)
            picked = tuple(choices[f"{stage.key}_cards"])
            max_cards = int(choices[f"{stage.key}_max_cards"])
            max_added = opt.MAX_ADDED_STEPS if choices[f"{stage.key}_added_step"] else 0
            try:
                new = run_framework_stage(stage, src, current, call, save, result,
                                          "\n\n".join(kept_cards), max_stage_revisions,
                                          picked, max_cards, max_added, single_span,
                                          keep_locale,
                                          {**{k: choices[k] for k in METHOD_KEYS if k in choices},
                                           "grade_band": src.grade_band,
                                           "time_block_minutes": src.time_block_minutes})
            except ModelUnavailable as e:
                result.notes.append(f"{stage.key}: model unavailable; stopped before finishing this stage, "
                                    f"kept the sequence from the stages before it: {e}")
                # Its edits aren't in that sequence, so the cards mustn't list them.
                for u in ((result.optimisation or {}).get(stage.key) or {}).get("units", {}).values():
                    if u.get("status") == "applied":
                        u["status"] = "reverted"
                break
            if new is not None:
                current = new
                kept_cards.append(stage.cards())
        if current["sequence"] is not best_decomposed["sequence"]:
            result.sequence = current["sequence"]
            final_trace = current["source_trace"]
            save("source_trace.json", final_trace)

        if result.late_issues:
            save("late-issues.json", result.late_issues)
            full = {**best_decomposed, "sequence": result.sequence, "source_trace": final_trace}
            try:
                repaired = run_repair(src, full, result.late_issues, call, save, result, "\n\n".join(kept_cards),
                                          single_span=single_span, locale_mode=choices["locale_mode"])
            except ModelUnavailable as e:
                result.notes.append(f"repair: model unavailable: {e}")
                repaired = None
            if repaired is not None:
                best_decomposed = repaired  # its fallbacks are the reviewed ones
                result.sequence = repaired["sequence"]
                final_trace = repaired["source_trace"]
                save("source_trace.json", final_trace)
            else:
                result.status = "issues_open"
                result.notes.append(f"{len(result.late_issues)} issue(s) found after decompose could not be "
                                    "repaired; see late-issues.json. No cards were rendered.")

    locale_info: dict[str, Any] = {"mode": choices["locale_mode"]}
    result.notes.extend(_methodology_notes(choices, src.grade_band))

    if choices["locale_mode"] == "relocalize" and result.status == "pass" and best_decomposed is not None:
        base = {"sequence": result.sequence,
                "environment_assumptions": best_decomposed.get("environment_assumptions")}

        def judge(seq: dict, assumptions: list | None, terms: list[str], name: str) -> tuple[list[str], list[dict]]:
            """(problems, issues) that block the localized cards; both empty when they pass."""
            # Reviewed terms are region-specific by design, so D10 doesn't apply to them.
            report = v.validate(seq, single_span=single_span, skip_d10=True)
            cand = {"sequence": seq, "source_trace": final_trace, "environment_assumptions": assumptions}
            methods = {**{k: choices[k] for k in METHOD_KEYS if k in choices},
                       "grade_band": src.grade_band, "time_block_minutes": src.time_block_minutes}
            try:
                critic = call("critic", CRITIC,
                              critic_values(src, cand, report, None, "\n\n".join(kept_cards),
                                            "single" if single_span else "multi",
                                            approved_terms=terms, methods=methods),
                              name)
            except (StageError, ModelUnavailable) as e:
                return [f"review unavailable ({e})"], []
            save(f"{name}.json", critic)
            found = [i for i in _issues(critic) + _code_issues(report)
                     if i.get("source") == "code" or i.get("severity") in ("blocker", "major")]
            # The generic cards passed this review. A new complaint about text localization
            # left alone is no reason to lose it; it is reported instead.
            now = {"sequence": seq, "environment_assumptions": assumptions}
            aside = [i for i in found if i.get("source") != "code"
                     and loc.unrelated(i, opt.locations(i.get("where")), base, now)]
            issues = [i for i in found if i not in aside]
            result.notes.extend(f"locale: the review also raised, on text localization did not change: "
                                f"{i.get('check')} at {i.get('where')}: {i.get('problem')}" for i in aside)
            problems = [f"{i.get('check')} at {i.get('where')}: {i.get('problem')}" for i in issues]
            if not problems and critic.get("verdict") != "PASS" and not (aside and critic.get("verdict") == "REVISE"):
                problems = [f"critic verdict {critic.get('verdict')!r}: {critic.get('notes', '')}"]
            return problems, issues

        def review_localized(seq: dict, assumptions: list | None, terms: list[str]
                             ) -> tuple[list[str], dict, list | None]:
            """Review the localized cards, with one repair: (problems, sequence, assumptions)."""
            problems, issues = judge(seq, assumptions, terms, "locale-critic")
            if not issues:
                return problems, seq, assumptions
            full = {**best_decomposed, "sequence": seq, "source_trace": final_trace,
                    "environment_assumptions": assumptions}
            values = {**decompose_values(src, full, [REPAIR_NOTE] + issues),
                      "LOCALE_RULE": loc.relocalized_rule(terms)}
            try:
                out = call("repair", DECOMPOSE, values, "locale-repair")
            except (StageError, ModelUnavailable) as e:
                return problems + [f"repair unavailable ({e})"], seq, assumptions
            broken = opt.check_repair(full, out, issues)
            if not broken:
                fixed_seq, fixed_a = out["sequence"], out.get("environment_assumptions")
                before, after = (" ".join(d[k] for d, k in loc.texts(q, a))
                                 for q, a in ((seq, assumptions), (fixed_seq, fixed_a)))
                broken = [f"approved wording lost: '{t}'" for t in (t.strip(" ,;") for t in terms)
                          if t in before and t not in after]
            if broken:
                return problems + [f"repair rejected: {'; '.join(broken)}"], seq, assumptions
            save("locale-repair.json", out)
            left, _ = judge(fixed_seq, fixed_a, terms, "locale-repair-critic")
            if not left:
                result.notes.append(f"locale: one repair after the review: {'; '.join(problems)}")
            return left, fixed_seq, fixed_a

        locale_info.update(run_relocalize(src, target_locale, result, best_decomposed,
                                          call, save, prompter, choices,
                                          choices.get("locale_notes") or "",
                                          bool(choices.get("locale_additions")),
                                          choices.get("locale_method") or "category",
                                          # Like-for-like wording is normally not reviewed again,
                                          # but it can hint at an open question's answer.
                                          review_localized if choices.get("locale_method") == "role"
                                          or result.open_questions else None))

    trans_info: dict[str, Any] = {"target": target_language, "applied": False}
    final_cap = word_cap
    if target_language and result.status == "pass" and best_decomposed is not None:
        final_cap = v.effective_word_cap(v.load_config()["limits"], target_language)
        _apply_translation(result, best_decomposed, call, save, target_language,
                           final_cap, trans_info)
        if trans_info["applied"] and result.open_questions:
            result.notes.append("translation: the open questions were checked in English, not in the translation")

    if result.status == "pass" and best_decomposed is not None:
        # Relocalisation and translation change these in memory only; save the final
        # ones so lsb.render can re-render the same cards (see render.load_run).
        save(render.FINAL_ASSUMPTIONS, best_decomposed.get("environment_assumptions") or [])
        saved_group = trans_info.get("group_work_units")
        group = {u for u in saved_group if isinstance(u, str)} if isinstance(saved_group, list) else None
        deck = render.build_deck(result.sequence, best_decomposed, result.optimisation, final_trace, src.ref,
                                 group_work_units=group if trans_info.get("applied") else None,
                                 stuck_note=render.parse_stuck_note(trans_info.get("stuck_note")),
                                 language=target_language if trans_info.get("applied") else None)
        result.cards_problems = render.write_cards(deck, out_dir)
        for problem in result.cards_problems:
            result.notes.append(f"cards: G21 check failed: {problem}")

    readability = None
    if result.sequence is not None:
        if trans_info["applied"]:
            result.notes.append(f"readability: skipped; Flesch is English-only (cards in {target_language})")
        else:
            assumptions = best_decomposed.get("environment_assumptions") if best_decomposed else None
            readability = render.readability(result.sequence, assumptions)
    if result.sequence is not None:
        save("sequence.json", result.sequence)
    save("choices.json", choices)
    save("summary.json", {
        "status": result.status,
        "interrupted": result.interrupted,
        "attempts": result.attempts,
        "best_attempt": result.best_attempt,
        "attempt_scores": result.attempt_scores,
        "optimisation": result.optimisation,
        "late_issues": result.late_issues,
        "repair": result.repair,
        "cards_g21": None if result.cards_problems is None else (result.cards_problems or "pass"),
        "readability": readability,
        "source_flags": result.source_flags,
        "source_flags_severity": flag_severity_counts(result.source_flags),
        "open_questions": result.open_questions,
        "source_ref": src.ref,
        "source_language": src_language,
        "language": target_language,
        "word_cap": final_cap,
        "intake": intake_info,
        "translation": trans_info,
        "locale": locale_info,
        "notes": result.notes,
        "usage": result.usage,
    })
    return result


# ---------------------------------------------------------------- CLI

def dry_run(src: Source) -> int:
    problems = 0
    fake_decomposed = {"sequence": {}, "source_trace": []}
    fake_report = v.validate({})
    questions = leave_open.find(src.text)
    defs = {"MAX_WORDS_PER_STEP": str(v.effective_word_cap(v.load_config()["limits"]))}
    for name, values in (
        (INTAKE_TRANSLATE, intake_values(src.text, "French")),
        (DECOMPOSE, decompose_values(src)),
        (CRITIC, critic_values(src, fake_decomposed, fake_report)),
        (ROLE_MAP, role_map_values(src, [], "", "", {})),
        *((st.prompt, stage_values(st, src, fake_decomposed, "MLS-X-01")) for st in STAGES.values()),
    ):
        system, user, missing = build_request(name, values, defs, () if name == INTAKE_TRANSLATE else questions)
        chars = sum(len(b["text"]) for b in system) + len(user)
        status = "OK" if not missing else f"MISSING {missing}"
        problems += bool(missing)
        print(f"{name:30} ~{chars // 4:>6,} tokens  {status}")
    for q in questions:
        print(f"leave open: {q}")
    print("\nA live run makes 2 calls per decompose attempt (decompose + critic), then, once the\n"
          "sequence passes, per optimisation stage (EB, CL, then PB): 1 call per unit and 1 critic\n"
          "call per review round (none if every unit abstains).")
    return 1 if problems else 0


def _choose_prompter(args, interactive: bool) -> ask.Prompter:
    """Pick the prompter: file answers win, then explicit --ask/--yes, then a terminal check."""
    if args.answers:
        return ask.FilePrompter(args.answers)
    if args.ask or (interactive and not args.yes):
        return ask.InteractivePrompter()
    return ask.DefaultPrompter()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m lsb.run", description=__doc__.split("\n\n")[0])
    ap.add_argument("source", type=Path, help="text file with the source content")
    ap.add_argument("--ref", required=True, help="source identifier, e.g. 'Chapter 4 - Basic Hydrology Framework'")
    ap.add_argument("--grade-band", choices=["Primary", "Middle", "High"])
    ap.add_argument("--time-block", type=int, metavar="MINUTES", help="class period length, 5-120")
    ap.add_argument("--context-file", type=Path, help="educator's notes about their setting")
    ap.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--backend", default="claude-code", choices=["claude-code", "muse", "gemini", "api"],
                    help="claude-code: headless `claude -p` on your Claude Code login (default); "
                         "muse: headless `muse exec` on your Muse login; "
                         "gemini: Gemini API on a free AI Studio key; api: Anthropic API key")
    ap.add_argument("--model", default=None,
                    help="model id (default: claude-opus-5-5 for claude-code/api, "
                         "the CLI default for muse, gemini-2.5-flash for gemini)")
    ap.add_argument("--ask", action="store_true", help="ask about the breakdown and each stage's limits")
    ap.add_argument("--yes", action="store_true", help="answer every question with its default; never prompt")
    ap.add_argument("--answers", type=Path, metavar="FILE",
                    help="JSON answers for the --ask questions (sweeps answer without stopping)")
    ap.add_argument("--language", default=None, metavar="CODE",
                    help="output language for the final content (translates cards last; "
                         "scales the D11 word cap via the config multipliers)")
    ap.add_argument("--source-language", default=None, metavar="CODE",
                    help="source lesson language (translates the source to English first; "
                         "the pipeline runs in English)")
    ap.add_argument("--locale", default=None, metavar="LOCALE",
                    help="target locale for relocalize mode (skips asking for it)")
    ap.add_argument("--max-revisions", type=int, default=2)
    ap.add_argument("--no-eb", action="store_true", help="skip the Evidence-Based stage")
    ap.add_argument("--no-cl", action="store_true", help="skip the Connected Learning stage")
    ap.add_argument("--no-pb", action="store_true", help="skip the Participatory Budgeting stage")
    ap.add_argument("--no-st", action="store_true", help="skip the Stanford-methods stage")
    ap.add_argument("--max-model-steps", type=int, default=1,
                    help="muse backend: model steps per call (raise when calls fail for needing more steps)")
    ap.add_argument("--max-stage-revisions", type=int, default=1,
                    help="critic-driven revision rounds per optimisation stage (default 1)")
    ap.add_argument("--out", type=Path, help="output directory (default runs/<timestamp>)")
    ap.add_argument("--dry-run", action="store_true", help="assemble and check the requests; no API calls")
    args = ap.parse_args(argv)

    try:
        src = Source(
            text=args.source.read_text(encoding="utf-8"),
            ref=args.ref,
            grade_band=args.grade_band,
            time_block_minutes=args.time_block,
            context=args.context_file.read_text(encoding="utf-8") if args.context_file else None,
        )
    except OSError as e:
        print(f"cannot read input: {e}", file=sys.stderr)
        return 2
    try:
        leave_open.find(src.text)
    except ValueError as e:
        print(f"{args.source}: {e}", file=sys.stderr)
        return 2

    if args.dry_run:
        return 2 if dry_run(src) else 0
    if args.ask and args.answers:
        ap.error("--ask and --answers cannot be combined")
    if args.ask and args.yes:
        ap.error("--ask and --yes cannot be combined")
    if args.answers and not args.answers.exists():
        ap.error(f"answers file not found: {args.answers}")
    if args.max_model_steps < 1:
        ap.error("--max-model-steps must be at least 1")
    try:
        prompter = _choose_prompter(args, ask.interactive_available())
    except (OSError, ValueError) as e:
        ap.error(f"cannot read answers file: {e}")

    out_dir = args.out or RUNS / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    if args.backend == "claude-code":
        model: Model = ClaudeCodeModel(effort=args.effort, model=args.model or MODEL)
        api_errors: tuple = ()
    elif args.backend == "muse":
        model = MuseModel(effort=args.effort, model=args.model, max_steps=args.max_model_steps)
        api_errors = ()
    elif args.backend == "gemini":
        model = GeminiModel(effort=args.effort, model=args.model)
        api_errors = ()
    else:
        import anthropic
        model = AnthropicModel(effort=args.effort, model=args.model or MODEL)
        api_errors = (anthropic.RateLimitError, anthropic.APIStatusError, anthropic.APIConnectionError)
    try:
        result = run_pipeline(src, model, out_dir, args.max_revisions,
                              stages=tuple(k for k in STAGE_ORDER if not getattr(args, f"no_{k}")),
                              max_stage_revisions=args.max_stage_revisions, prompter=prompter,
                              locale=args.locale, language=args.language,
                              source_language=args.source_language)
    except api_errors as e:
        print(f"API error after retries: {type(e).__name__}: {e}", file=sys.stderr)
        return 2

    tokens_in = sum(u["input"] + u["cache_read"] + u["cache_write"] for u in result.usage)
    tokens_out = sum(u["output"] for u in result.usage)
    print(f"status: {result.status} after {result.attempts} attempt(s), {len(result.usage)} API call(s), "
          f"{tokens_in:,} input / {tokens_out:,} output tokens")
    for n, score in result.attempt_scores.items():
        mark = "  <- kept in sequence.json" if n == result.best_attempt else ""
        print(f"  attempt {n}: {score['blocker']} blocker, {score['major']} major, {score['minor']} minor"
              f"{' (REJECT)' if score.get('rejected') else ''}{mark}")
    for key, log in (result.optimisation or {}).items():
        print(f"{key.replace('_', ' ')}:")
        for uid, u in log["units"].items():
            print(f"  {uid}: {u['status']}" + (f" ({', '.join(u['cards'])})" if u.get("cards") else ""))
        for r in log["reviews"]:
            print(f"  review {r['round']}: {r['verdict']}, {r['blocking_issues']} blocking issue(s)")
    if result.interrupted:
        print(f"INCOMPLETE: the model became unavailable, so some stages didn't run: {result.interrupted}")
    for note in result.notes:
        print(f"  {note}")
    for q in result.open_questions:
        print(f"  open question, {'held by the review' if result.passed else 'not confirmed'}: {q}")
    for flag in result.source_flags:
        print(format_flag(flag))
    if result.cards_problems is not None:
        print("teacher cards: cards.txt, cards.html; G21 " +
              ("pass" if not result.cards_problems else f"{len(result.cards_problems)} problem(s)"))
    print(f"saved to {out_dir}")
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
