"""Raw transcript bytes, plain or zstd-compressed (D53).

Codex compresses older rollouts to `rollout-*.jsonl.zst`. The required runtime stays standard library only:
decoding uses `compression.zstd` (Python 3.14+) or the optional `zstandard` package.
"""

import io
from pathlib import Path

ZST = ".zst"
ZSTD_HINT = "reading .jsonl.zst needs Python 3.14+ or the zstandard package (pip install zstandard)"
_CHUNK = 8192  # compressed bytes per step; keeps the output of one step small


class TranscriptReadError(OSError):
    """A compressed transcript cannot be decoded completely."""


def _decoder_factory():
    try:
        from compression import zstd
    except ImportError:
        try:
            import zstandard
        except ImportError:
            return None
        return lambda: zstandard.ZstdDecompressor().decompressobj()
    return zstd.ZstdDecompressor


def zstd_available():
    return _decoder_factory() is not None


def is_compressed(path):
    return Path(path).name.lower().endswith(ZST)


def plain_name(path):
    """File name without the compression suffix."""
    name = Path(path).name
    return name[: -len(ZST)] if is_compressed(name) else name


class ZstdReader(io.RawIOBase):
    """Decompressed bytes of a binary stream. A truncated or corrupt stream raises instead of ending early, so
    missing history is never mistaken for a short session. `total` counts the bytes handed out."""

    def __init__(self, fh):
        super().__init__()
        self._factory = _decoder_factory()
        if self._factory is None:
            raise TranscriptReadError(ZSTD_HINT)
        self._fh = fh
        self._decoder = None  # None between frames
        self._pending = b""  # compressed bytes left over after a frame
        self._out = memoryview(b"")
        self._frames = 0
        self.total = 0

    def readable(self):
        return True

    def _fill(self):
        """Decode one step into _out. False at a clean end of the last frame."""
        data = self._pending or self._fh.read(_CHUNK)
        self._pending = b""
        if not data:
            if self._decoder is not None or not self._frames:
                raise TranscriptReadError("compressed transcript is truncated")
            return False
        try:
            if self._decoder is None:
                self._decoder = self._factory()
            self._out = memoryview(self._decoder.decompress(data))
            if self._decoder.eof:
                self._pending = self._decoder.unused_data
                self._decoder = None
                self._frames += 1
        except Exception as exc:  # the two decoders raise unrelated error types
            raise TranscriptReadError(f"compressed transcript is corrupt: {exc}") from None
        return True

    def readinto(self, buffer):
        while not self._out:
            if not self._fill():
                return 0
        n = min(len(buffer), len(self._out))
        buffer[:n] = self._out[:n]
        self._out = self._out[n:]
        self.total += n
        return n

    def close(self):
        if not self.closed and hasattr(self, "_fh"):
            self._fh.close()
        super().close()


def decoded(fh, path):
    """Buffered decompressed view of an open binary file, or the file itself when it is not compressed."""
    return io.BufferedReader(ZstdReader(fh)) if is_compressed(path) else fh


def open_transcript(path):
    """Open a transcript for reading as uncompressed bytes."""
    fh = open(path, "rb")
    try:
        return decoded(fh, path)
    except OSError:
        fh.close()
        raise
