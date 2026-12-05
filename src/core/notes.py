"""Explicit, local Markdown exports. No model, network, or clipboard access."""
from datetime import date
import os
from pathlib import Path
import re
from urllib.parse import urlsplit


def source_links(values):
    """Keep distinct web links; never include local paths or URL credentials."""
    links = []
    for value in values:
        if not isinstance(value, str) or not value or re.search(r"[\s<>]", value):
            continue
        try:
            url = urlsplit(value)
            if url.scheme in {"http", "https"} and url.hostname and "@" not in url.netloc:
                if value not in links:
                    links.append(value)
        except ValueError:
            continue
    return tuple(links)


def note_markdown(text, title, sources=(), *, today=None, sources_label="Kaynaklar"):
    stamp = (today or date.today()).isoformat()
    title = " ".join(title.split())[:100]
    links = source_links(sources)
    footer = "\n\n## " + sources_label + "\n" + "\n".join(f"- <{url}>" for url in links) if links else ""
    return f"# {title}\n\n{stamp}\n\n{text.strip()}{footer}\n"


def save_note(directory, markdown, *, today=None):
    """Create a new private filename; never overwrite or follow an existing link."""
    if not markdown.strip():
        raise ValueError("empty note")
    data = markdown.rstrip() + "\n"
    heading = markdown.lstrip().splitlines()[0].lstrip("#").strip()
    slug = re.sub(r"[^\w-]+", "-", heading.lower()).strip("-_")[:65] or "not"
    stamp = (today or date.today()).isoformat()
    for n in range(1, 1001):
        suffix = "" if n == 1 else f"-{n}"
        path = Path(directory) / f"{stamp}-{slug}{suffix}.md"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                out.write(data)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return path
    raise FileExistsError("Too many notes with the same name")
