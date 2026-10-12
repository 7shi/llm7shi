import base64
import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Union

ImageSource = Union[str, Path, bytes, "Image"]

# Magic numbers for formats all supported providers accept
_SIGNATURES = [
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
]


def guess_mime_type(data: bytes, path: Optional[str] = None) -> str:
    """Guess an image MIME type from the file extension, falling back to the content."""
    if path:
        mime_type, _ = mimetypes.guess_type(path)
        if mime_type and mime_type.startswith("image/"):
            return mime_type
    for signature, mime_type in _SIGNATURES:
        if data.startswith(signature):
            return mime_type
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError(f"Unknown image format: {path or 'bytes'}")


@dataclass(frozen=True)
class Image:
    """An image attached to a user message, normalized to bytes and a MIME type."""
    data: bytes
    mime_type: str
    # Kept for display and as the reference saved by Client.to_xml
    path: Optional[str] = None

    @classmethod
    def load(cls, source: ImageSource) -> "Image":
        if isinstance(source, Image):
            return source
        if isinstance(source, bytes):
            return cls(source, guess_mime_type(source))
        if isinstance(source, (str, Path)):
            path = str(source)
            data = Path(path).read_bytes()
            return cls(data, guess_mime_type(data, path), path)
        raise TypeError(f"Unsupported image source: {type(source).__name__}")

    def to_base64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")

    def to_data_url(self) -> str:
        return f"data:{self.mime_type};base64,{self.to_base64()}"

    def describe(self) -> str:
        """Short label for parameter display, e.g. `a.png, image/png, 120 KB`."""
        size = f"{len(self.data) / 1024:,.0f} KB"
        return ", ".join(p for p in (self.path, self.mime_type, size) if p)

    def __repr__(self) -> str:
        # The default repr would dump the whole image into logs and Response repr
        return f"Image({self.describe()})"


def load_images(sources: Any) -> List[Image]:
    """Normalize a message's `images` value into a list of Image objects."""
    if sources is None:
        return []
    if isinstance(sources, (str, Path, bytes, Image)):
        raise TypeError("images must be a list")
    return [Image.load(s) for s in sources]
