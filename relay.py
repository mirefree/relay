#!/usr/bin/env python3

import argparse
import base64
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional, Tuple


DEFAULT_STATE_DIR = Path.home() / ".relay"
DEFAULT_CLAUDE_ROOT = Path.home() / ".claude" / "projects"
DEFAULT_CODEX_ROOT = Path.home() / ".codex" / "sessions"

LAST_SEEN_FILENAME = "last_seen.json"
KST = timezone(timedelta(hours=9))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="relay",
        description="Relay the latest assistant response between Claude and Codex.",
    )
    recent_group = parser.add_mutually_exclusive_group()
    parser.add_argument(
        "target",
        choices=["claude", "codex", "to-claude", "to-codex"],
        help="Where to send the relay packet.",
    )
    parser.add_argument(
        "instruction",
        nargs="?",
        default="Review this and respond.",
        help="Instruction prepended before the relayed answer.",
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=Path(os.environ.get("RELAY_STATE_DIR", DEFAULT_STATE_DIR)),
        help="Directory for relay outbox files.",
    )
    parser.add_argument(
        "--claude-root",
        type=Path,
        default=Path(os.environ.get("RELAY_CLAUDE_ROOT", DEFAULT_CLAUDE_ROOT)),
        help="Claude transcript root.",
    )
    parser.add_argument(
        "--codex-root",
        type=Path,
        default=Path(os.environ.get("RELAY_CODEX_ROOT", DEFAULT_CODEX_ROOT)),
        help="Codex transcript root.",
    )
    parser.add_argument(
        "--codex-mode",
        choices=["task-complete", "response-item"],
        default="task-complete",
        help="How to extract the latest Codex response.",
    )
    parser.add_argument(
        "--no-osc52",
        action="store_true",
        help="Do not emit OSC 52 clipboard output.",
    )
    parser.add_argument(
        "--stdout-only",
        action="store_true",
        help="Do not write outbox files; print only.",
    )
    parser.add_argument(
        "--no-state",
        action="store_true",
        help="Do not update last-seen state file (read-only mode).",
    )
    recent_group.add_argument(
        "--recent-assistant",
        type=int,
        metavar="N",
        help="Relay the most recent N assistant replies with their user context.",
    )
    recent_group.add_argument(
        "--recent-pairs",
        type=int,
        metavar="N",
        help="Relay the most recent N user/assistant exchanges.",
    )
    return parser.parse_args()


def latest_jsonl(root: Path, pattern: str) -> Path:
    if not root.exists():
        raise FileNotFoundError(f"Transcript root not found: {root}")
    matches = list(root.rglob(pattern))
    if not matches:
        raise FileNotFoundError(f"No transcript files found under: {root}")
    return max(matches, key=lambda path: path.stat().st_mtime)


def read_jsonl(path: Path) -> Iterable[dict]:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def normalize_timestamp(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    timespec = "microseconds" if dt.microsecond else "seconds"
    return dt.astimezone(KST).isoformat(timespec=timespec)


def build_message_id(
    timestamp: Optional[str], native_id: Optional[str], ordinal: Optional[int]
) -> Optional[str]:
    parts = []
    if timestamp:
        parts.append(timestamp)
    if native_id:
        parts.append(native_id)
    elif ordinal is not None:
        parts.append(f"seq{ordinal}")
    if not parts:
        return None
    return "#".join(parts)


def extract_text_content(content: object) -> str:
    if isinstance(content, str):
        return content.strip()

    parts = []
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text" and item.get("text"):
                parts.append(item["text"].rstrip())
            elif item.get("type") in {"input_text", "output_text"} and item.get("text"):
                parts.append(item["text"].rstrip())
    return "\n\n".join(parts).strip()


def collect_claude_messages(path: Path) -> list[dict]:
    messages = []
    ordinals = {"user": 0, "assistant": 0}

    for item in read_jsonl(path):
        if item.get("type") not in {"user", "assistant"}:
            continue

        message = item.get("message") or {}
        if not isinstance(message, dict):
            continue

        role = message.get("role")
        if role not in {"user", "assistant"}:
            continue

        text = extract_text_content(message.get("content"))
        if not text:
            continue

        ordinals[role] += 1
        messages.append(
            {
                "role": role,
                "text": text,
                "msg_id": build_message_id(
                    normalize_timestamp(item.get("timestamp")),
                    message.get("id") or item.get("uuid"),
                    ordinals[role],
                ),
            }
        )

    return messages


def collect_codex_response_messages(path: Path) -> list[dict]:
    messages = []
    ordinals = {"user": 0, "assistant": 0}

    for item in read_jsonl(path):
        if item.get("type") != "response_item":
            continue

        payload = item.get("payload") or {}
        role = payload.get("role")
        if payload.get("type") != "message" or role not in {"user", "assistant"}:
            continue

        text = extract_text_content(payload.get("content"))
        if not text:
            continue

        ordinals[role] += 1
        messages.append(
            {
                "role": role,
                "text": text,
                "msg_id": build_message_id(
                    normalize_timestamp(item.get("timestamp")),
                    payload.get("id"),
                    ordinals[role],
                ),
            }
        )

    return messages


def build_exchanges(messages: list[dict]) -> list[dict]:
    exchanges = []
    current = {"users": [], "assistants": []}

    for message in messages:
        if message["role"] == "user":
            if current["assistants"]:
                exchanges.append(current)
                current = {"users": [message], "assistants": []}
            else:
                current["users"].append(message)
            continue

        current["assistants"].append(message)

    if current["users"] or current["assistants"]:
        exchanges.append(current)

    return exchanges


def format_message_block(role: str, text: str, msg_id: Optional[str] = None) -> str:
    header = role
    if msg_id:
        header = f"{role} msg-id: {msg_id}"
    return f"[{header}]\n{text}"


def render_recent_assistant(source_name: str, exchanges: list[dict]) -> str:
    lines = [f"--- {source_name} recent assistant replies ({len(exchanges)}) ---"]

    for index, exchange in enumerate(exchanges, start=1):
        lines.append(f"[reply {index}]")
        if exchange["users"]:
            user = exchange["users"][-1]
            lines.append(format_message_block("user", user["text"], user["msg_id"]))
        for assistant in exchange["assistants"]:
            msg_id = (
                f"{source_name}@{assistant['msg_id']}" if assistant.get("msg_id") else None
            )
            lines.append(format_message_block("assistant", assistant["text"], msg_id))

    return "\n\n".join(lines)


def render_recent_pairs(source_name: str, exchanges: list[dict]) -> str:
    lines = [f"--- {source_name} recent exchanges ({len(exchanges)} pairs) ---"]

    for index, exchange in enumerate(exchanges, start=1):
        lines.append(f"[pair {index}]")
        for user in exchange["users"]:
            lines.append(format_message_block("user", user["text"], user["msg_id"]))
        for assistant in exchange["assistants"]:
            msg_id = (
                f"{source_name}@{assistant['msg_id']}" if assistant.get("msg_id") else None
            )
            lines.append(format_message_block("assistant", assistant["text"], msg_id))

    return "\n\n".join(lines)


def extract_recent_context(
    source_name: str,
    messages: list[dict],
    recent_assistant: Optional[int],
    recent_pairs: Optional[int],
) -> Tuple[str, Optional[str]]:
    exchanges = [exchange for exchange in build_exchanges(messages) if exchange["assistants"]]
    if not exchanges:
        raise RuntimeError(f"No {source_name} exchanges found in transcript")

    if recent_assistant:
        count = max(1, recent_assistant)
        selected = exchanges[-count:]
        source_id = selected[-1]["assistants"][-1].get("msg_id")
        return render_recent_assistant(source_name, selected), source_id

    if recent_pairs:
        count = max(1, recent_pairs)
        selected = exchanges[-count:]
        source_id = selected[-1]["assistants"][-1].get("msg_id")
        return render_recent_pairs(source_name, selected), source_id

    raise RuntimeError("recent context requested without a recent selection option")


def extract_claude_text(path: Path) -> Tuple[str, Optional[str]]:
    last_text: Optional[str] = None
    last_id: Optional[str] = None
    match_count = 0
    for item in read_jsonl(path):
        if item.get("type") != "assistant":
            continue
        message = item.get("message") or {}
        if message.get("role") != "assistant":
            continue
        text = extract_text_content(message.get("content"))
        if text:
            match_count += 1
            last_text = text
            last_id = build_message_id(
                normalize_timestamp(item.get("timestamp")),
                message.get("id") or item.get("uuid"),
                match_count,
            )
    if not last_text:
        raise RuntimeError(f"No Claude assistant text found in: {path}")
    return last_text, last_id


def extract_codex_task_complete(path: Path) -> Tuple[str, Optional[str]]:
    last_text: Optional[str] = None
    last_id: Optional[str] = None
    match_count = 0
    for item in read_jsonl(path):
        if item.get("type") != "event_msg":
            continue
        payload = item.get("payload") or {}
        if payload.get("type") != "task_complete":
            continue
        text = (payload.get("last_agent_message") or "").strip()
        if text:
            match_count += 1
            last_text = text
            last_id = build_message_id(
                normalize_timestamp(item.get("timestamp")),
                payload.get("turn_id"),
                match_count,
            )
    if not last_text:
        raise RuntimeError(f"No Codex task_complete message found in: {path}")
    return last_text, last_id


def extract_codex_response_item(path: Path) -> Tuple[str, Optional[str]]:
    last_text: Optional[str] = None
    last_id: Optional[str] = None
    match_count = 0
    for item in read_jsonl(path):
        if item.get("type") != "response_item":
            continue
        payload = item.get("payload") or {}
        if payload.get("type") != "message" or payload.get("role") != "assistant":
            continue
        text = extract_text_content(payload.get("content"))
        if text:
            match_count += 1
            last_text = text
            last_id = build_message_id(
                normalize_timestamp(item.get("timestamp")),
                payload.get("id"),
                match_count,
            )
    if not last_text:
        raise RuntimeError(f"No Codex response_item message found in: {path}")
    return last_text, last_id


def load_last_seen(state_dir: Path) -> dict:
    path = state_dir / LAST_SEEN_FILENAME
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_last_seen(state_dir: Path, side: str, msg_id: str) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_dir / LAST_SEEN_FILENAME
    data = load_last_seen(state_dir)
    data[side] = msg_id
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def build_packet(
    target: str,
    instruction: str,
    source_text: str,
    source_id: Optional[str],
    last_seen_from: Optional[str],
) -> str:
    source_name = "claude" if target in {"codex", "to-codex"} else "codex"
    header_lines = []
    if source_id:
        header_lines.append(f"[msg-id: {source_name}@{source_id}]")
    if last_seen_from:
        header_lines.append(f"[last-seen-from: {last_seen_from}]")
    header = ("\n".join(header_lines) + "\n") if header_lines else ""
    return f"{instruction}\n\n--- {source_name} answer ---\n{header}{source_text}\n"


def write_outbox(state_dir: Path, target: str, packet: str) -> Path:
    outbox_dir = state_dir / "outbox"
    outbox_dir.mkdir(parents=True, exist_ok=True)
    filename = "to_claude.md" if target in {"claude", "to-claude"} else "to_codex.md"
    outbox_path = outbox_dir / filename
    outbox_path.write_text(packet, encoding="utf-8")
    return outbox_path


def emit_osc52(packet: str) -> None:
    encoded = base64.b64encode(packet.encode("utf-8")).decode("ascii")
    sys.stdout.write(f"\033]52;c;{encoded}\a")


def main() -> int:
    args = parse_args()

    try:
        if args.target in {"claude", "to-claude"}:
            source_name = "codex"
            source_file = latest_jsonl(args.codex_root, "rollout-*.jsonl")
            if args.recent_assistant or args.recent_pairs:
                source_text, source_id = extract_recent_context(
                    source_name,
                    collect_codex_response_messages(source_file),
                    args.recent_assistant,
                    args.recent_pairs,
                )
            elif args.codex_mode == "response-item":
                source_text, source_id = extract_codex_response_item(source_file)
            else:
                source_text, source_id = extract_codex_task_complete(source_file)
        else:
            source_name = "claude"
            source_file = latest_jsonl(args.claude_root, "*.jsonl")
            if args.recent_assistant or args.recent_pairs:
                source_text, source_id = extract_recent_context(
                    source_name,
                    collect_claude_messages(source_file),
                    args.recent_assistant,
                    args.recent_pairs,
                )
            else:
                source_text, source_id = extract_claude_text(source_file)
    except Exception as exc:
        print(f"relay: {exc}", file=sys.stderr)
        return 1

    last_seen = load_last_seen(args.state_dir)
    opposite_side = "claude" if source_name == "codex" else "codex"
    opposite_id = last_seen.get(opposite_side)
    last_seen_from = f"{opposite_side}@{opposite_id}" if opposite_id else None

    packet = build_packet(
        args.target, args.instruction, source_text, source_id, last_seen_from
    )

    if source_id and not args.no_state:
        try:
            save_last_seen(args.state_dir, source_name, source_id)
        except OSError as exc:
            print(f"relay: failed to update last-seen: {exc}", file=sys.stderr)

    outbox_path = None
    if not args.stdout_only:
        try:
            outbox_path = write_outbox(args.state_dir, args.target, packet)
        except Exception as exc:
            print(f"relay: failed to write outbox: {exc}", file=sys.stderr)
            return 1

    sys.stdout.write(packet)
    if not args.no_osc52:
        emit_osc52(packet)
    if outbox_path:
        sys.stdout.write(f"\n[relay] wrote {outbox_path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
