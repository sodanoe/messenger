"""Filesystem scans are bounded and read only; physical blobs are managed."""
import os

import pytest

from app.services.media_orphan_scan import DAY, discover, summarize


def test_read_only_classification_and_managed_directory_boundaries(tmp_path):
    root = tmp_path / "media"
    now = 1800000000

    def file(relative, age=2*DAY):
        target = root / relative
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(b"sample")
        os.utime(target, (now-age,now-age))
        return target

    normal = file("2026/01/01/"+ "1"*32+".jpg")
    known_blob = file("blobs/2026/01/01/"+ "2"*32+".bin")
    unknown_blob = file("blobs/2026/01/01/"+ "3"*32+".bin")
    fresh = file("blobs/2026/01/01/"+ "4"*32+".jpg", age=60)
    old_trash = file(f".orphaned/{now-8*DAY}/2026/01/01/"+"5"*32+".jpg")
    referenced_trash = file(f".orphaned/{now-8*DAY}/blobs/2026/01/01/"+"6"*32+".bin")
    young_trash = file(f".orphaned/{now-DAY}/2026/01/01/"+"7"*32+".jpg")
    unknown = file("unrelated/blobs/2026/01/01/"+"8"*32+".jpg")
    hardlink = root / ("2026/01/01/"+"9"*32+".jpg")
    os.link(unknown,hardlink)
    outside = tmp_path / "private"
    outside.mkdir()
    (outside/("a"*32+".jpg")).write_bytes(b"outside")
    (root/"2026/01/02").symlink_to(outside, target_is_directory=True)
    (root/"2026/01/01"/("b"*32+".jpg")).symlink_to(outside/("a"*32+".jpg"))

    found = discover(root,now=now)
    summary = summarize(found,{known_blob.name,referenced_trash.name})
    assert not summary["partial"]
    assert summary["orphan_files"]==2 and summary["orphan_bytes"]==12
    assert summary["quarantine_files"]==3 and summary["quarantine_bytes"]==18
    assert summary["purge_eligible_files"]==1 and summary["purge_eligible_bytes"]==6
    assert summary["quarantine_referenced_files"]==1
    assert all(p.is_file() for p in (normal,known_blob,unknown_blob,fresh,old_trash,referenced_trash,young_trash,unknown,hardlink))
    partial = discover(root,now=now,max_entries=2)
    assert partial.partial and partial.examined==2
    partial = discover(root,now=now,max_candidates=1)
    assert partial.partial and len(partial.candidates)==1
    link = tmp_path/"root-link"
    link.symlink_to(root,target_is_directory=True)
    with pytest.raises(ValueError):
        discover(link)
