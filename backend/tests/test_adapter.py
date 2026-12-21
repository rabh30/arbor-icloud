"""to_remote_asset against icloudpd's real PhotoAsset class, fed with records shaped like iCloud's."""

import base64

from pyicloud_ipd.services.photos import PhotoAsset

from arbor_backend.icloud import to_remote_asset


def res(size, checksum="c"):
    return {"value": {"size": size, "downloadURL": "https://example.invalid/x", "fileChecksum": checksum}}


def master(name, item_type, filename, **fields):
    base = {
        "itemType": {"value": item_type},
        "resOriginalWidth": {"value": 4032},
        "resOriginalHeight": {"value": 3024},
    }
    if filename is not None:
        base["filenameEnc"] = {"value": base64.b64encode(filename.encode()).decode(), "type": "ENCRYPTED_BYTES"}
    base.update(fields)
    return {"recordName": name, "recordType": "CPLMaster", "fields": base}


def asset(name, master_name, **fields):
    base = {
        "assetDate": {"value": 1_700_000_000_000},
        "addedDate": {"value": 1_700_000_100_000},
        "masterRef": {"value": {"recordName": master_name}},
    }
    base.update(fields)
    return {"recordName": name, "recordType": "CPLAsset", "fields": base}


def test_live_photo_with_edit_and_favorite():
    m = master(
        "M1", "public.heic", "IMG_0001.HEIC",
        resOriginalRes=res(2_000_000, "orig"), resOriginalFileType={"value": "public.heic"},
        resOriginalVidComplRes=res(1_500_000, "live"),
        resOriginalVidComplFileType={"value": "com.apple.quicktime-movie"},
    )
    a = asset("A1", "M1", isFavorite={"value": 1},
              resJPEGFullRes=res(900_000, "edit"), resJPEGFullFileType={"value": "public.jpeg"})
    r = to_remote_asset(PhotoAsset(m, a))

    assert (r.id, r.asset_id, r.filename, r.kind) == ("M1", "A1", "IMG_0001.HEIC", "photo")
    assert r.is_favorite and not r.is_screenshot
    assert r.created_utc.startswith("2023-11-14")
    assert (r.width, r.height) == (4032, 3024)
    kinds = {x.kind: (x.size, x.checksum) for x in r.resources}
    assert kinds == {"original": (2_000_000, "orig"), "live": (1_500_000, "live"), "edited": (900_000, "edit")}


def test_unedited_photo_has_no_edited_part_even_if_master_has_a_full_jpeg():
    m = master("M2", "public.heic", "IMG_0002.HEIC",
               resOriginalRes=res(10), resOriginalFileType={"value": "public.heic"},
               resJPEGFullRes=res(5), resJPEGFullFileType={"value": "public.jpeg"})
    r = to_remote_asset(PhotoAsset(m, asset("A2", "M2")))
    assert [x.kind for x in r.resources] == ["original"]


def test_video_and_screenshot_and_missing_filename():
    v = to_remote_asset(PhotoAsset(
        master("M3", "com.apple.quicktime-movie", "IMG_0003.MOV",
               resOriginalRes=res(50_000_000), resOriginalFileType={"value": "com.apple.quicktime-movie"}),
        asset("A3", "M3")))
    assert v.kind == "video" and [x.kind for x in v.resources] == ["original"]

    s = to_remote_asset(PhotoAsset(
        master("M4", "public.png", None, resOriginalRes=res(300), resOriginalFileType={"value": "public.png"}),
        asset("A4", "M4", assetSubtypeV2={"value": 3})))
    assert s.is_screenshot
    assert s.filename  # falls back to a name built from the record id


def test_missing_dates_do_not_crash():
    m = master("M5", "public.jpeg", "OLD.JPG", resOriginalRes=res(1), resOriginalFileType={"value": "public.jpeg"})
    a = {"recordName": "A5", "recordType": "CPLAsset", "fields": {"masterRef": {"value": {"recordName": "M5"}}}}
    r = to_remote_asset(PhotoAsset(m, a))
    assert r.created_utc is None and r.added_utc is None
