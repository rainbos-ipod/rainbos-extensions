"""Writes a small library the way iOpenPod syncs one to a 4G mono, for test_album_art.py's IOpenPodLibraryInEmulator:
its iTunesDB, its ArtworkDB and F1060 .ithmb thumbnails, and MP3s, through iOpenPod's own library API.

    $IOPENPOD_PYTHON album-art/iopenpod_library.py <iOpenPod checkout> <folder>

Run it with a Python that has iOpenPod's dependencies (Pillow, mutagen). Four albums of three songs, each album's
thumbnail a black band over white whose height tells the album: band n + 1 of 6 for album n. Their files hold no
cover, as after iOpenPod's ffmpeg transcode, except Charlie's, which hold a stale cover of another band, as after an
edit in iOpenPod with Rockbox metadata support off. Prints each album and its band."""

import io
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(sys.argv[1]) / "src"))
from PIL import Image, ImageDraw  # noqa: E402
from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1  # noqa: E402
from device_registry import DEFAULT_DEVICE_REGISTRY  # noqa: E402
from iOpenPod.app.artwork_policy import application_artwork_root_value, application_cover_formats  # noqa: E402
from iPodDB.library import (  # noqa: E402
    ArtworkAsset, ArtworkPixels, AudioEncoding, FileDependency, IPodLibrary, Track, TrackMetadata, WriteResources,
    WriteTarget, content_sha256, create_empty_library, prepared_audio)

ALBUMS = ["Alpha", "Bravo", "Charlie", "Delta"]
STALE = "Charlie"


def band(n, side):
    picture = Image.new("RGB", (side, side), "white")
    ImageDraw.Draw(picture).rectangle([0, 0, side, side * (n + 1) // 6 - 1], fill="black")
    return picture


root = Path(sys.argv[2])
profile = next(p for p in DEFAULT_DEVICE_REGISTRY.profiles if p.generation == "4th Gen (mono)")
caps = profile.capabilities
target = WriteTarget(database_version=caps.database.binary_version, cover_formats=application_cover_formats(profile),
                     artwork_root_value=application_artwork_root_value(profile),
                     supports_sparse_artwork=caps.artwork.supports_sparse_artwork,
                     include_auxiliary_image_records=caps.artwork.include_auxiliary_image_records)
library = IPodLibrary.parse(create_empty_library("iPod", target, supports_podcasts=False).prepared.itunes)
(root / "iPod_Control/Music/F00").mkdir(parents=True, exist_ok=True)
tracks, media, artwork = [], [], []
for n, album in enumerate(ALBUMS):
    for t in range(3):
        i = len(tracks)
        location = f"iPod_Control/Music/F00/IO{i:02d}.mp3"
        tag = ID3()
        tag.add(TIT2(encoding=3, text=f"{album} {t + 1}"))
        tag.add(TPE1(encoding=3, text=f"Artist {album}"))
        tag.add(TALB(encoding=3, text=album))
        if album == STALE:
            cover = io.BytesIO()
            band(5, 300).save(cover, "JPEG")
            tag.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=cover.getvalue()))
        data = io.BytesIO()
        tag.save(data)
        data = data.getvalue() + b"\xff\xfb\x90\x00" * 100
        (root / location).write_bytes(data)
        tid = -(i + 1)
        pixels = band(n, 500)
        artwork.append(ArtworkAsset(tid, ArtworkPixels(pixels.width, pixels.height, pixels.tobytes())))
        tracks.append(Track(tid, f"{album} {t + 1}", f"Artist {album}", album, 1000, size_bytes=len(data),
                            bitrate_kbps=128, artwork_id=tid,
                            metadata=TrackMetadata(location=location, file_format="MPEG audio file",
                                                   sample_rate_hz=44100)))
        media.append(prepared_audio(tid, FileDependency(location, len(data), content_sha256(data)), AudioEncoding.MP3))
    print(f"{album}|Artist {album}|{n}")
result = library.prepare(library.analyze(library.begin_draft(replace(library.snapshot, tracks=tuple(tracks))), target),
                         WriteResources(media=tuple(media), artwork=tuple(artwork), file_inventory=(),
                                        pending_playback_sidecars=False))
assert result.prepared is not None, result.issues
(root / "iPod_Control/iTunes").mkdir(parents=True, exist_ok=True)
(root / "iPod_Control/iTunes/iTunesDB").write_bytes(result.prepared.itunes)
(root / "iPod_Control/Artwork").mkdir(parents=True, exist_ok=True)
(root / "iPod_Control/Artwork/ArtworkDB").write_bytes(result.prepared.artwork)
for f in result.prepared.artwork_files:
    data = f.data.read() if hasattr(f.data, "read") else bytes(f.data)
    path = root / f.relative_path.lstrip("/")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
