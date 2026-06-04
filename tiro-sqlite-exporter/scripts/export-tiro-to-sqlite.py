#!/usr/bin/env python3

import argparse
import datetime as dt
import html
import json
import os
import re
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional


DEFAULT_DB_PATH = "/meetingnote/tiro.sqlite3"
DEFAULT_HOSTNAME = "https://api.tiro.ooo"
DEFAULT_MARKDOWN_DIR = "/meetingnote"
MAX_PAGE_SIZE = 1000
KST = dt.timezone(dt.timedelta(hours=9), "KST")


def extract_tiro_token() -> Optional[str]:
    token = os.environ.get("TIRO_TOKEN")
    return token if token else None


def parse_relative_date(raw: str) -> str:
    match = re.fullmatch(r"(\d+)([smhdw])", raw.strip(), re.IGNORECASE)
    if not match:
        return raw

    value = int(match.group(1))
    unit = match.group(2).lower()
    seconds_by_unit = {
        "s": 1,
        "m": 60,
        "h": 60 * 60,
        "d": 24 * 60 * 60,
        "w": 7 * 24 * 60 * 60,
    }
    delta = dt.timedelta(seconds=value * seconds_by_unit[unit])
    timestamp = dt.datetime.now(dt.timezone.utc) - delta
    return timestamp.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def tiro_api_json(hostname: str, token: Optional[str], path: str, params: Optional[dict[str, Any]] = None) -> Any:
    if not token:
        raise RuntimeError("TIRO_TOKEN is required")

    query = ""
    if params:
        query = "?" + urllib.parse.urlencode({key: value for key, value in params.items() if value not in (None, "")})

    req = urllib.request.Request(
        f"{hostname}{path}{query}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {path}: {body}") from exc


def is_visible_note(note: dict[str, Any]) -> bool:
    return note.get("title") != "Untitled" and note.get("sourceType") != "onboarding"


def iter_note_list(hostname: str, token: str, since: str, limit: int) -> list[dict[str, Any]]:
    notes: list[dict[str, Any]] = []
    cursor: Optional[str] = None
    created_at_from = parse_relative_date(since)

    while len(notes) < limit:
        size = min(MAX_PAGE_SIZE, limit - len(notes))
        params: dict[str, Any] = {"createdAtFrom": created_at_from, "size": size}
        if cursor:
            params["cursor"] = cursor
        page = tiro_api_json(hostname, token, "/v1/external/notes", params) or {}
        for note in page.get("content", []):
            if is_visible_note(note):
                notes.append(note)
                if len(notes) >= limit:
                    break
        cursor = page.get("nextCursor")
        if not cursor:
            break

    return dedupe_notes_by_guid(notes)


def dedupe_notes_by_guid(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()

    for note in notes:
        guid = note.get("guid")
        if not isinstance(guid, str) or not guid:
            continue
        if guid in seen:
            continue
        seen.add(guid)
        deduped.append(note)

    return deduped


def strip_html(text: str) -> str:
    text = re.sub(r"<[^>]*>", "", text)
    return html.unescape(text).replace("\xa0", " ").strip()


def parse_iso_datetime(value: Optional[str]) -> Optional[dt.datetime]:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt.timezone.utc)
    return parsed


def meeting_datetime_kst(note: dict[str, Any]) -> Optional[dt.datetime]:
    raw = note.get("recordingStartAt") or note.get("createdAt")
    if not isinstance(raw, str):
        return None
    parsed = parse_iso_datetime(raw)
    return parsed.astimezone(KST) if parsed else None


def safe_filename_component(value: str, max_length: int = 160) -> str:
    cleaned = strip_html(value)
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return (cleaned or "Untitled")[:max_length].rstrip(" .")


def paragraph_segments(paragraph: dict[str, Any]) -> list[dict[str, Any]]:
    diarized = paragraph.get("diarizedSegments") or []
    if diarized:
        segments = []
        for item in diarized:
            content = strip_html(str(item.get("content") or ""))
            speaker = item.get("speaker") or {}
            if content:
                segments.append(
                    {
                        "content": content,
                        "speaker": {
                            "label": str(speaker.get("label") or "Unknown"),
                            "name": strip_html(str(speaker.get("personName") or "")) or None,
                        },
                    }
                )
        return segments

    transcript = paragraph.get("transcript") or {}
    plain = strip_html(str(transcript.get("content") or ""))
    return [{"content": plain, "speaker": None}] if plain else []


def fetch_all_paragraphs(hostname: str, token: str, guid: str) -> list[dict[str, Any]]:
    paragraphs: list[dict[str, Any]] = []
    cursor: Optional[str] = None

    while True:
        params = {"cursor": cursor} if cursor else None
        page = tiro_api_json(hostname, token, f"/v1/external/notes/{guid}/paragraphs", params) or {}
        paragraphs.extend(page.get("content", []))
        cursor = page.get("nextCursor")
        if not cursor:
            break

    return paragraphs


def build_transcript_json(note: dict[str, Any], paragraphs: list[dict[str, Any]]) -> dict[str, Any]:
    participant_names = []
    for participant in note.get("participants") or []:
        if isinstance(participant, str):
            name = participant
        else:
            name = (participant or {}).get("name") or (participant or {}).get("email") or ""
        if name:
            participant_names.append(str(name))

    return {
        "noteGuid": note.get("guid"),
        "title": note.get("title"),
        "participants": participant_names,
        "createdAt": note.get("createdAt"),
        "recordingDurationSeconds": note.get("recordingDurationSeconds"),
        "paragraphs": [
            {
                "timeFrom": paragraph.get("timeFrom"),
                "timeTo": paragraph.get("timeTo"),
                "segments": segments,
            }
            for paragraph in paragraphs
            for segments in [paragraph_segments(paragraph)]
            if segments
        ],
    }


def elapsed_time(current_iso: Optional[str], anchor_iso: Optional[str]) -> str:
    if not current_iso or not anchor_iso:
        return ""
    try:
        current = dt.datetime.fromisoformat(current_iso.replace("Z", "+00:00"))
        anchor = dt.datetime.fromisoformat(anchor_iso.replace("Z", "+00:00"))
    except ValueError:
        return ""
    seconds = max(0, int((current - anchor).total_seconds()))
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def render_transcript_markdown(transcript: dict[str, Any]) -> str:
    paragraphs = transcript.get("paragraphs") or []
    anchor = next((item.get("timeFrom") for item in paragraphs if item.get("timeFrom")), None)
    lines = [f"# {transcript.get('title') or 'Untitled'}", ""]

    participants = transcript.get("participants") or []
    if participants:
        lines.extend([f"**Participants**: {', '.join(participants)}", ""])

    lines.extend(["## Transcript", ""])
    for paragraph in paragraphs:
        timestamp = elapsed_time(paragraph.get("timeFrom"), anchor)
        if timestamp:
            lines.extend([f"### {timestamp}", ""])
        for segment in paragraph.get("segments") or []:
            speaker = segment.get("speaker") or {}
            who = speaker.get("name") or speaker.get("label") or "Unknown"
            lines.append(f"**{who}**: {segment.get('content') or ''}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_transcript_section(transcript: dict[str, Any]) -> str:
    paragraphs = transcript.get("paragraphs") or []
    anchor = next((item.get("timeFrom") for item in paragraphs if item.get("timeFrom")), None)
    lines = ["## Transcript", ""]

    if not paragraphs:
        lines.append("_No transcript available._")
        return "\n".join(lines).rstrip() + "\n"

    for paragraph in paragraphs:
        timestamp = elapsed_time(paragraph.get("timeFrom"), anchor)
        if timestamp:
            lines.extend([f"### {timestamp}", ""])
        for segment in paragraph.get("segments") or []:
            speaker = segment.get("speaker") or {}
            who = speaker.get("name") or speaker.get("label") or "Unknown"
            lines.append(f"**{who}**: {segment.get('content') or ''}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def yaml_string(value: Any) -> str:
    return json.dumps("" if value is None else str(value), ensure_ascii=False)


def render_meeting_markdown(
    note: dict[str, Any],
    transcript_json: dict[str, Any],
    summary: Optional[str],
    participants: list[str],
) -> str:
    title = note.get("title") or "Untitled"
    frontmatter = [
        "---",
        f"guid: {yaml_string(note.get('guid'))}",
        f"title: {yaml_string(title)}",
        f"createdAt: {yaml_string(note.get('createdAt'))}",
        f"updatedAt: {yaml_string(note.get('updatedAt'))}",
        f"sourceType: {yaml_string(note.get('sourceType'))}",
        f"recordingDurationSeconds: {yaml_string(note.get('recordingDurationSeconds'))}",
        f"webUrl: {yaml_string(note.get('webUrl'))}",
        f"recordingStartAt: {yaml_string(note.get('recordingStartAt'))}",
        f"recordingEndAt: {yaml_string(note.get('recordingEndAt'))}",
        "---",
        "",
    ]

    lines = [*frontmatter, f"# {title}", ""]

    if participants:
        lines.extend(["## Participants", ""])
        lines.extend(f"- {name}" for name in participants)
        lines.append("")

    lines.extend(["## 1Pager", "", (summary or "_No 1Pager summary available._").strip(), ""])
    lines.append(render_transcript_section(transcript_json).rstrip())
    return "\n".join(lines).rstrip() + "\n"


def markdown_filename(note: dict[str, Any]) -> str:
    meeting_at = meeting_datetime_kst(note)
    if meeting_at:
        prefix = meeting_at.strftime("%Y-%m-%d-%H%M-KST")
    else:
        prefix = "undated"
    title = safe_filename_component(str(note.get("title") or "Untitled"))
    return f"{prefix}-{title}.md"


def delete_stale_markdown_for_guid(markdown_dir: Path, guid: str, keep_path: Path) -> None:
    marker = f"guid: {yaml_string(guid)}"
    for path in markdown_dir.glob("*.md"):
        if path == keep_path:
            continue
        try:
            prefix = path.read_text(encoding="utf-8")[:512]
        except OSError:
            continue
        if marker in prefix:
            path.unlink()


def write_meeting_markdown(
    markdown_dir: Path,
    note: dict[str, Any],
    transcript_json: dict[str, Any],
    summary: Optional[str],
    participants: list[str],
) -> Optional[Path]:
    guid = note.get("guid")
    if not isinstance(guid, str) or not guid:
        return None

    markdown_dir.mkdir(parents=True, exist_ok=True)
    path = markdown_dir / markdown_filename(note)
    content = render_meeting_markdown(note, transcript_json, summary, participants)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)
    delete_stale_markdown_for_guid(markdown_dir, guid, path)
    return path


def note_transcript(hostname: str, token: str, note: dict[str, Any]) -> tuple[dict[str, Any], str]:
    guid = str(note["guid"])
    detail = tiro_api_json(hostname, token, f"/v1/external/notes/{guid}") or note
    paragraphs = fetch_all_paragraphs(hostname, token, guid)
    transcript_json = build_transcript_json(detail, paragraphs)
    return transcript_json, render_transcript_markdown(transcript_json)


def strip_leading_title(text: str) -> str:
    lines = text.splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    return "\n".join(lines).strip()


def participant_names(transcript_json: dict[str, Any]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()

    for item in transcript_json.get("participants", []):
        name = item.strip() if isinstance(item, str) else ""
        if name and name not in seen:
            seen.add(name)
            names.append(name)

    return names


def summary_markdown(hostname: str, token: str, guid: str) -> Optional[str]:
    listing = tiro_api_json(hostname, token, f"/v1/external/notes/{guid}/summaries")
    if not listing:
        return None

    candidates = []
    for item in listing.get("content", []):
        summary_id = item.get("id")
        title = ((item.get("template") or {}).get("title")) or ""
        score = 0 if any(term in title.lower() for term in ("one-pager", "one pager", "onepager")) else 1
        if summary_id:
            candidates.append((score, str(summary_id)))

    if not candidates:
        return None

    _, summary_id = sorted(candidates)[0]
    detail = tiro_api_json(hostname, token, f"/v1/external/notes/{guid}/summaries/{summary_id}")
    if not detail:
        return None

    content = (((detail.get("content") or {}).get("content")) or "").strip()
    return strip_leading_title(content) or None


def document_rows(hostname: str, token: str, guid: str) -> list[dict[str, Any]]:
    listing = tiro_api_json(hostname, token, f"/v1/external/notes/{guid}/documents")
    if not listing:
        return []

    scored: list[tuple[int, str, str]] = []
    seen_doc_ids: set[str] = set()
    for item in listing.get("content", []):
        doc_id = item.get("id")
        title = ((item.get("template") or {}).get("title")) or "Document"
        title_lower = title.lower()
        score = 0 if ("meeting minutes" in title_lower or "summary" in title_lower or "회의록" in title or "요약" in title) else 1
        if doc_id:
            doc_id = str(doc_id)
            if doc_id in seen_doc_ids:
                continue
            seen_doc_ids.add(doc_id)
            scored.append((score, doc_id, title))

    rows: list[dict[str, Any]] = []
    for order_index, (_, doc_id, title) in enumerate(sorted(scored), start=1):
        detail = tiro_api_json(hostname, token, f"/v1/external/notes/{guid}/documents/{doc_id}")
        if not detail:
            continue

        pieces = []
        for section in detail.get("sections", []):
            content = (((section or {}).get("content") or {}).get("content")) or ""
            content = content.strip()
            if content:
                pieces.append(content)

        rows.append(
            {
                "document_id": doc_id,
                "title": title,
                "body_markdown": strip_leading_title("\n\n".join(pieces)),
                "raw_json": json.dumps(detail, ensure_ascii=False),
                "sort_order": order_index,
            }
        )

    return rows


def connect_db(path: str) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS notes (
          guid TEXT PRIMARY KEY,
          title TEXT,
          created_at TEXT,
          updated_at TEXT,
          source_type TEXT,
          recording_duration_seconds INTEGER,
          web_url TEXT,
          recording_start_at TEXT,
          recording_end_at TEXT,
          transcript_markdown TEXT,
          transcript_json TEXT,
          summary_markdown TEXT,
          raw_note_json TEXT NOT NULL,
          synced_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS participants (
          note_guid TEXT NOT NULL,
          participant_name TEXT NOT NULL,
          PRIMARY KEY (note_guid, participant_name),
          FOREIGN KEY (note_guid) REFERENCES notes(guid) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS documents (
          note_guid TEXT NOT NULL,
          document_id TEXT NOT NULL,
          title TEXT NOT NULL,
          body_markdown TEXT,
          raw_json TEXT NOT NULL,
          sort_order INTEGER NOT NULL,
          PRIMARY KEY (note_guid, document_id),
          FOREIGN KEY (note_guid) REFERENCES notes(guid) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_notes_updated_at ON notes(updated_at);
        CREATE INDEX IF NOT EXISTS idx_documents_note_guid ON documents(note_guid);
        CREATE INDEX IF NOT EXISTS idx_participants_note_guid ON participants(note_guid);
        """
    )
    return conn


def upsert_note(
    conn: sqlite3.Connection,
    note: dict[str, Any],
    transcript_json: dict[str, Any],
    transcript_markdown: str,
    summary: Optional[str],
    participants: list[str],
    documents: list[dict[str, Any]],
) -> None:
    guid = note.get("guid")
    if not guid:
        return

    synced_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    conn.execute(
        """
        INSERT INTO notes (
          guid, title, created_at, updated_at, source_type, recording_duration_seconds,
          web_url, recording_start_at, recording_end_at, transcript_markdown,
          transcript_json, summary_markdown, raw_note_json, synced_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(guid) DO UPDATE SET
          title=excluded.title,
          created_at=excluded.created_at,
          updated_at=excluded.updated_at,
          source_type=excluded.source_type,
          recording_duration_seconds=excluded.recording_duration_seconds,
          web_url=excluded.web_url,
          recording_start_at=excluded.recording_start_at,
          recording_end_at=excluded.recording_end_at,
          transcript_markdown=excluded.transcript_markdown,
          transcript_json=excluded.transcript_json,
          summary_markdown=excluded.summary_markdown,
          raw_note_json=excluded.raw_note_json,
          synced_at=excluded.synced_at
        """,
        (
            guid,
            note.get("title"),
            note.get("createdAt"),
            note.get("updatedAt"),
            note.get("sourceType"),
            note.get("recordingDurationSeconds"),
            note.get("webUrl"),
            note.get("recordingStartAt"),
            note.get("recordingEndAt"),
            transcript_markdown,
            json.dumps(transcript_json, ensure_ascii=False),
            summary,
            json.dumps(note, ensure_ascii=False),
            synced_at,
        ),
    )

    conn.execute("DELETE FROM participants WHERE note_guid = ?", (guid,))
    conn.executemany(
        "INSERT INTO participants (note_guid, participant_name) VALUES (?, ?)",
        [(guid, name) for name in participants],
    )

    conn.execute("DELETE FROM documents WHERE note_guid = ?", (guid,))
    conn.executemany(
        """
        INSERT INTO documents (
          note_guid, document_id, title, body_markdown, raw_json, sort_order
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (
                guid,
                row["document_id"],
                row["title"],
                row["body_markdown"],
                row["raw_json"],
                row["sort_order"],
            )
            for row in documents
        ],
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export Tiro notes into a local SQLite database.")
    parser.add_argument("--db-path", default=os.environ.get("TIRO_DB_PATH", DEFAULT_DB_PATH))
    parser.add_argument("--markdown-dir", default=os.environ.get("MARKDOWN_DIR", DEFAULT_MARKDOWN_DIR))
    parser.add_argument("--no-markdown", action="store_true", help="Skip writing Obsidian Markdown files.")
    parser.add_argument("--since", default=os.environ.get("SINCE", "30d"))
    parser.add_argument("--limit", type=int, default=int(os.environ.get("LIMIT", "200")))
    parser.add_argument("--hostname", default=os.environ.get("TIRO_HOSTNAME", DEFAULT_HOSTNAME))
    parser.add_argument("--guid", action="append", dest="guids", help="Export only the given note guid. Can be repeated.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    token = extract_tiro_token()
    if not token:
        raise RuntimeError("TIRO_TOKEN is required")

    if args.guids:
        notes = []
        for guid in args.guids:
            note = tiro_api_json(args.hostname, token, f"/v1/external/notes/{guid}")
            if note:
                notes.append(note)
    else:
        notes = iter_note_list(args.hostname, token, args.since, args.limit)

    exported = 0
    markdown_written = 0
    markdown_dir = Path(args.markdown_dir)
    conn = connect_db(args.db_path)
    with conn:
        for note in notes:
            guid = note.get("guid")
            title = note.get("title") or "Untitled"
            if not guid:
                continue

            print(f"exporting: {guid} {title}", file=sys.stderr)
            transcript_json, transcript_md = note_transcript(args.hostname, token, note)
            summary = summary_markdown(args.hostname, token, guid)
            participants = participant_names(transcript_json)
            documents = document_rows(args.hostname, token, guid)

            upsert_note(conn, note, transcript_json, transcript_md, summary, participants, documents)
            if not args.no_markdown:
                markdown_path = write_meeting_markdown(markdown_dir, note, transcript_json, summary, participants)
                if markdown_path:
                    print(f"markdown: {markdown_path}", file=sys.stderr)
                    markdown_written += 1
            exported += 1

    print(
        json.dumps(
            {
                "ok": True,
                "db_path": args.db_path,
                "markdown_dir": None if args.no_markdown else str(markdown_dir),
                "exported": exported,
                "markdown_written": markdown_written,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
