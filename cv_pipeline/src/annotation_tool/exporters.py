"""Ball ground truth in original frame coordinates."""

import csv
import json
from dataclasses import asdict
from datetime import datetime, timezone

from .session import atomic_write


def export(session, path, kind, progress=lambda done, total: None):
    if kind not in ("csv", "json"):
        raise ValueError("Formato de exportação inválido.")

    metadata = {
        "annotator": session.annotator or None,
        "clip_id": session.source.sha256,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    # Only unconfirmed predictions carry `origin`; a manual point has no such field.
    origin = ("origin",) if any(m.origin == "predicted" for m in session.ball.values()) else ()

    def write(stream):
        if kind == "csv":
            fields = ("frame", "x", "y", "visibility", "masks", *metadata, *origin)
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
        else:
            stream.write("{")
            header = {"version": 1, "source": asdict(session.source), **metadata}
            for key, value in header.items():
                stream.write(f'"{key}": ')
                json.dump(value, stream, ensure_ascii=False)
                stream.write(", ")
            stream.write('"rows": [\n')
        # Advance active rectangles as frames pass, including unannotated frames.
        pending = iter(sorted(session.masks, key=lambda mask: mask.start_frame))
        upcoming = next(pending, None)
        active = {}
        first = True
        total = session.source.frame_count
        for frame in range(1, total + 1):
            while upcoming is not None and upcoming.start_frame == frame:
                active[upcoming.id] = upcoming
                upcoming = next(pending, None)
            active = {
                key: mask
                for key, mask in active.items()
                if frame < mask.start_frame + mask.duration
            }
            annotation = session.ball.get(frame)
            if annotation is not None or (kind == "csv" and active):
                points = annotation.candidates if annotation else ()
                for x, y in points or ((None, None),):
                    row = {
                        "frame": frame,
                        "x": x,
                        "y": y,
                        "visibility": annotation.visibility if annotation else None,
                    }
                    if annotation and annotation.origin == "predicted":
                        row["origin"] = annotation.origin
                    if kind == "csv":
                        writer.writerow(
                            {
                                **row,
                                **metadata,
                                "masks": json.dumps(
                                    [asdict(mask) for mask in active.values()],
                                    ensure_ascii=False,
                                ),
                            }
                        )
                    else:
                        if not first:
                            stream.write(",\n")
                        json.dump(row, stream, ensure_ascii=False)
                        first = False
            if frame == total or frame % max(1, total // 100) == 0:
                progress(frame, total)
        if kind == "json":
            stream.write('\n], "masks": ')
            json.dump([asdict(mask) for mask in session.masks], stream, ensure_ascii=False)
            stream.write("}\n")

    atomic_write(path, write)
