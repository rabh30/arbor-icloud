"""The only module that talks to icloudpd's library (pyicloud_ipd).

Everything else in Arbor works with the plain types defined here, so when icloudpd changes (it
does, whenever Apple changes its sign-in), the fix stays in this file. Pinned to icloudpd v1.36.2.

Nothing here stores download URLs: Apple's links expire, so they are fetched again right before
each download (a later phase).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

from icloudpd.authentication import request_2fa, request_2sa
from pyicloud_ipd.asset_version import AssetVersion
from pyicloud_ipd.base import PyiCloudService
from pyicloud_ipd.exceptions import (
    PyiCloudAPIResponseException,
    PyiCloudFailedLoginException,
    PyiCloudFailedMFAException,
)
from pyicloud_ipd.item_type import AssetItemType
from pyicloud_ipd.services.photos import PhotoAlbum, PhotoAsset, PhotoLibrary, download_asset
from pyicloud_ipd.version_size import AssetVersionSize, LivePhotoVersionSize

log = logging.getLogger("arbor.icloud")


class SignInError(Exception):
    """Apple refused the sign-in, or a code is needed and nobody is there to type it."""


class ICloudError(Exception):
    """iCloud answered, but not with what we asked for (outage, Advanced Data Protection, ...)."""


@dataclass(frozen=True)
class Resource:
    kind: str  # original | alternative | edited | live
    size: int
    file_type: str  # Apple's type id, e.g. public.heic
    checksum: str  # Apple's fileChecksum; its format is undocumented, kept for comparison only


@dataclass(frozen=True)
class RemoteAsset:
    id: str  # CPLMaster record name: the original file, stable across edits
    asset_id: str  # CPLAsset record name: this item in the library
    filename: str
    kind: str  # photo | video
    created_utc: str | None
    added_utc: str | None
    width: int | None
    height: int | None
    is_screenshot: bool
    is_favorite: bool
    resources: tuple[Resource, ...]


@dataclass(frozen=True)
class AlbumInfo:
    id: str
    path: str  # "Trips/Goa Trip - April 2023" for an album inside a folder


# What we keep of each item. Medium sizes and thumbnails are ignored on purpose.
_KEPT = (
    (AssetVersionSize.ORIGINAL, "original"),
    (AssetVersionSize.ALTERNATIVE, "alternative"),  # e.g. the RAW of a RAW+JPEG pair
    (LivePhotoVersionSize.ORIGINAL, "live"),  # the moving part of a Live Photo
)


def _field(record: dict[str, Any], name: str) -> Any:
    return (record.get("fields", {}).get(name) or {}).get("value")


def _parts(asset: PhotoAsset) -> list[tuple[Resource, str]]:
    """The parts Arbor keeps of one item, each with its (short-lived) download link."""
    asset_record: dict[str, Any] = asset._asset_record  # noqa: SLF001 - adapter boundary
    try:
        versions: dict[Any, AssetVersion] = asset.versions
    except (KeyError, ValueError) as error:
        log.warning("Item %s has unreadable versions: %s", asset.id, error)
        versions = {}

    parts = [
        (Resource(kind, v.size, v.type, v.checksum), v.url)
        for key, kind in _KEPT
        if (v := versions.get(key)) is not None
    ]
    # An edit lives on the CPLAsset record; the master may carry a full-size JPEG of its own.
    edited = versions.get(AssetVersionSize.ADJUSTED)
    if edited is not None and "resJPEGFullRes" in asset_record.get("fields", {}):
        parts.append((Resource("edited", edited.size, edited.type, edited.checksum), edited.url))
    return parts


def to_remote_asset_with_links(asset: PhotoAsset) -> tuple[RemoteAsset, dict[str, str]]:
    parts = _parts(asset)
    return _remote_asset(asset, tuple(r for r, _ in parts)), {r.kind: url for r, url in parts}


def to_remote_asset(asset: PhotoAsset) -> RemoteAsset:
    """Turn icloudpd's record wrapper into Arbor's plain type."""
    return _remote_asset(asset, tuple(r for r, _ in _parts(asset)))


def _remote_asset(asset: PhotoAsset, resources: tuple[Resource, ...]) -> RemoteAsset:
    asset_record: dict[str, Any] = asset._asset_record  # noqa: SLF001 - adapter boundary

    try:
        width, height = asset.dimensions
    except (KeyError, TypeError):
        width = height = None
    try:
        added = asset.added_date.isoformat()
    except (KeyError, TypeError, ValueError):
        added = None

    return RemoteAsset(
        id=asset.id,
        asset_id=str(asset_record.get("recordName", "")),
        filename=asset.calculate_filename() or asset.filename,
        kind="video" if asset.item_type == AssetItemType.MOVIE else "photo",
        created_utc=asset.asset_date.isoformat() if asset.has_asset_date else None,
        added_utc=added,
        width=width,
        height=height,
        is_screenshot=asset.is_screenshot,
        is_favorite=_field(asset_record, "isFavorite") == 1,
        resources=resources,
    )


class Library:
    """One iCloud Photos library (normally PrimarySync, the personal one)."""

    def __init__(self, library: PhotoLibrary) -> None:
        self._lib = library

    def iter_all(self) -> Iterator[RemoteAsset]:
        for asset in self._lib.all:
            yield to_remote_asset(asset)

    def iter_downloadable(self) -> Iterator[tuple[RemoteAsset, dict[str, str]]]:
        """Every item with fresh download links. Apple's links expire, so the downloader uses
        each page's links right away instead of storing them."""
        for asset in self._lib.all:
            yield to_remote_asset_with_links(asset)

    def open(self, url: str, start: int = 0) -> Any:
        """GET one file from Apple, from byte `start` (for resuming). Returns a streaming response."""
        return download_asset(self._lib.session, url, start)

    def user_albums(self) -> list[AlbumInfo]:
        return [AlbumInfo(record["recordName"], album_path) for album_path, record in self._lib._fetch_folders()]  # noqa: SLF001

    def iter_album_member_ids(self, album: AlbumInfo) -> Iterator[str]:
        # Same query icloudpd builds in PhotoLibrary.albums, made per album so that a user album
        # named like a smart album ("Favorites") cannot hide behind it.
        query_filter = [
            {"fieldName": "parentId", "comparator": "EQUALS", "fieldValue": {"type": "STRING", "value": album.id}}
        ]
        photo_album = PhotoAlbum(
            self._lib.params,
            self._lib.session,
            self._lib.service_endpoint,
            album.path,
            "CPLContainerRelationLiveByAssetDate",
            f"CPLContainerRelationNotDeletedByAssetDate:{album.id}",
            query_filter,
            zone_id=self._lib.zone_id,
        )
        for asset in photo_album:
            yield asset.id

    def smart_counts(self) -> dict[str, int | None]:
        """Item counts of Apple's own collections (Videos, Favorites, Hidden, Recently Deleted...)."""
        counts: dict[str, int | None] = {}
        albums: dict[str, PhotoAlbum] = {name: PhotoAlbum(
            self._lib.params, self._lib.session, self._lib.service_endpoint, name, zone_id=self._lib.zone_id, **props
        ) for name, props in PhotoLibrary.SMART_FOLDERS.items()}  # type: ignore[arg-type]
        albums["Recently Deleted"] = self._lib.recently_deleted
        for name, album in albums.items():
            try:
                counts[name] = len(album)
            except (PyiCloudAPIResponseException, KeyError, IndexError, ValueError) as error:
                log.warning("Could not count %s: %s", name, error)
                counts[name] = None
        try:
            counts["Library"] = len(self._lib.all)
        except (PyiCloudAPIResponseException, KeyError, IndexError, ValueError) as error:
            log.warning("Could not count the library: %s", error)
            counts["Library"] = None
        return counts


class ICloud:
    """A signed-in Apple Account. Session cookies live in Arbor's own session folder."""

    def __init__(self, apple_id: str, session_dir: Path, domain: str = "com") -> None:
        self.apple_id = apple_id
        self._session_dir = session_dir
        self._domain = domain
        self._service: PyiCloudService | None = None

    def sign_in(
        self,
        password_provider: Callable[[], str | None],
        interactive: bool,
        adp_web_access: bool = False,
    ) -> None:
        """Reuse the saved session if Apple still accepts it, else sign in with the password.

        When Apple asks for a two-factor code, the code is typed in the terminal (interactive) or
        the sign-in stops with SignInError (non-interactive runs must never hang waiting).
        """
        asked = {"password": False, "given": False}

        def provider() -> str | None:
            asked["password"] = True
            password = password_provider()
            asked["given"] = bool(password)
            return password

        try:
            service = PyiCloudService(self._domain, self.apple_id, provider, cookie_directory=str(self._session_dir))
        except PyiCloudFailedLoginException as error:
            if asked["password"] and not asked["given"]:
                raise SignInError("You're not signed in, or Apple's sign-in has expired. Sign in again.") from error
            raise SignInError(str(error)) from error
        except PyiCloudAPIResponseException as error:
            raise SignInError(f"Apple's sign-in service answered with an error: {error}") from error

        try:
            if service.requires_2fa:
                if not interactive:
                    raise SignInError("Apple wants a two-factor code. Run `arbor login` in a terminal.")
                request_2fa(service, log, True)
            elif service.requires_2sa:
                if not interactive:
                    raise SignInError("Apple wants a verification code. Run `arbor login` in a terminal.")
                request_2sa(service, log)
            if adp_web_access:
                service.request_pcs_consent("photos")
        except PyiCloudFailedMFAException as error:
            raise SignInError(str(error)) from error
        self._service = service

    @property
    def is_trusted(self) -> bool:
        return bool(self._service and self._service.is_trusted_session)

    def library_names(self) -> list[str]:
        photos = self._require().photos
        return sorted(set(photos.private_libraries) | set(photos.shared_libraries))

    def library(self, name: str = "PrimarySync") -> Library:
        photos = self._require().photos
        try:
            if name == "PrimarySync" or not name:
                lib: PhotoLibrary = photos
            elif name in photos.private_libraries:
                lib = photos.private_libraries[name]
            elif name in photos.shared_libraries:
                lib = photos.shared_libraries[name]
            else:
                raise ICloudError(f"No library called {name!r}. Try `arbor libraries`.")
            lib.ensure_indexing_checked()
        except PyiCloudAPIResponseException as error:
            raise ICloudError(
                f"iCloud Photos refused the request: {error}. If Advanced Data Protection is on, "
                "sign in again with `arbor login --adp`."
            ) from error
        return Library(lib)

    def _require(self) -> PyiCloudService:
        if self._service is None:
            raise SignInError("Not signed in")
        return self._service
